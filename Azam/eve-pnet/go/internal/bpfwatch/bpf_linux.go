//go:build linux

package bpfwatch

import (
	"fmt"
	"net"
	"os"
	"strconv"
	"strings"
	"syscall"
	"unsafe"
)

const (
	soAttachFilter   = 26
	soRcvBufForce    = 33
	solPacket        = 263
	packetStatistics = 6
	ethPAll          = 0x0003
)

type sockFprog struct {
	len    uint16
	pad    [6]byte
	filter *SockFilter
}

type tpacketStats struct {
	Packets uint32
	Drops   uint32
}

type linuxPacketHandle struct {
	fd int
}

func htons(v uint16) uint16 {
	return (v << 8) | (v >> 8)
}

func ifaceIndex(iface string) (int, error) {
	if b, err := os.ReadFile("/sys/class/net/" + iface + "/ifindex"); err == nil {
		if idx, perr := strconv.Atoi(strings.TrimSpace(string(b))); perr == nil && idx > 0 {
			return idx, nil
		}
	}
	ifc, err := net.InterfaceByName(iface)
	if err != nil {
		return 0, err
	}
	return ifc.Index, nil
}

func openZeroCopyPacketSocket(iface string, insns []SockFilter) (socketHandle, error) {
	ifIdx, err := ifaceIndex(iface)
	if err != nil {
		return nil, fmt.Errorf("interface %s not found: %w", iface, err)
	}
	fd, err := syscall.Socket(syscall.AF_PACKET, syscall.SOCK_RAW, int(htons(ethPAll)))
	if err != nil {
		return nil, fmt.Errorf("AF_PACKET socket failed: %w", err)
	}

	// Minimize kernel ring buffer so we do zero payload copying; we only consume
	// 16-byte getsockopt(PACKET_STATISTICS) counters per UI poll.
	rcvBuf := int32(4096)
	_, _, _ = syscall.Syscall6(
		syscall.SYS_SETSOCKOPT,
		uintptr(fd),
		uintptr(syscall.SOL_SOCKET),
		uintptr(soRcvBufForce),
		uintptr(unsafe.Pointer(&rcvBuf)),
		uintptr(unsafe.Sizeof(rcvBuf)),
		0,
	)

	prog := sockFprog{
		len:    uint16(len(insns)),
		filter: &insns[0],
	}
	_, _, errno := syscall.Syscall6(
		syscall.SYS_SETSOCKOPT,
		uintptr(fd),
		uintptr(syscall.SOL_SOCKET),
		uintptr(soAttachFilter),
		uintptr(unsafe.Pointer(&prog)),
		uintptr(unsafe.Sizeof(prog)),
		0,
	)
	if errno != 0 {
		_ = syscall.Close(fd)
		return nil, fmt.Errorf("SO_ATTACH_FILTER failed: %w", errno)
	}

	sll := syscall.SockaddrLinklayer{
		Protocol: htons(ethPAll),
		Ifindex:  ifIdx,
	}
	if err := syscall.Bind(fd, &sll); err != nil {
		_ = syscall.Close(fd)
		return nil, fmt.Errorf("bind(%s) failed: %w", iface, err)
	}

	return &linuxPacketHandle{fd: fd}, nil
}

func (h *linuxPacketHandle) ReadStats() (uint64, uint64, error) {
	var st tpacketStats
	stLen := uint32(unsafe.Sizeof(st))
	_, _, errno := syscall.Syscall6(
		syscall.SYS_GETSOCKOPT,
		uintptr(h.fd),
		uintptr(solPacket),
		uintptr(packetStatistics),
		uintptr(unsafe.Pointer(&st)),
		uintptr(unsafe.Pointer(&stLen)),
		0,
	)
	if errno != 0 {
		return 0, 0, errno
	}
	return uint64(st.Packets), uint64(st.Drops), nil
}

func (h *linuxPacketHandle) Close() error {
	if h.fd >= 0 {
		err := syscall.Close(h.fd)
		h.fd = -1
		return err
	}
	return nil
}
