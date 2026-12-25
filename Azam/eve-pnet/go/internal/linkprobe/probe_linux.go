//go:build linux

package linkprobe

import (
	"context"
	"net"
	"os"
	"syscall"
	"time"
	"unsafe"
)

const (
	soAttachFilter = 26
	soRcvBufForce  = 33
	ethPAll        = 0x0003
)

type sockFilter struct {
	Code uint16
	Jt   uint8
	Jf   uint8
	K    uint32
}

type sockFprog struct {
	Len    uint16
	Pad    [6]byte
	Filter *sockFilter
}

// Classic BPF matching ARP (0x0806), IPv4 (0x0800), LLDP (0x88cc), and single-tagged 802.1Q wrapping ARP/IPv4/LLDP.
var probeBPF = []sockFilter{
	{0x28, 0, 0, 12},     // idx 0: ldh [12] (EtherType)
	{0x15, 7, 0, 0x0806}, // idx 1: jeq #0x0806 -> idx 9 (accept)
	{0x15, 6, 0, 0x0800}, // idx 2: jeq #0x0800 -> idx 9 (accept)
	{0x15, 5, 0, 0x88cc}, // idx 3: jeq #0x88cc -> idx 9 (accept)
	{0x15, 0, 5, 0x8100}, // idx 4: jeq #0x8100 -> idx 5 else idx 10 (drop)
	{0x28, 0, 0, 16},     // idx 5: ldh [16] (inner EtherType)
	{0x15, 2, 0, 0x0806}, // idx 6: jeq #0x0806 -> idx 9 (accept)
	{0x15, 1, 0, 0x0800}, // idx 7: jeq #0x0800 -> idx 9 (accept)
	{0x15, 0, 1, 0x88cc}, // idx 8: jeq #0x88cc -> idx 9 (accept) else idx 10 (drop)
	{0x06, 0, 0, 2048},   // idx 9: ret #2048
	{0x06, 0, 0, 0},      // idx 10: ret #0
}

func readHostState(iface string) (mtu int, carrier *bool, arpIP, arpMAC string) {
	if b, err := os.ReadFile("/sys/class/net/" + iface + "/mtu"); err == nil {
		mtu = ParseSysfsInt(string(b))
	}
	if b, err := os.ReadFile("/sys/class/net/" + iface + "/carrier"); err == nil {
		carrier = ParseSysfsCarrier(string(b))
	}
	if b, err := os.ReadFile("/proc/net/arp"); err == nil {
		arpIP, arpMAC = ParseARPTable(string(b), iface)
	}
	return mtu, carrier, arpIP, arpMAC
}

func probeRawFrames(ctx context.Context, iface string, buf []byte) ([]FrameInfo, error) {
	ifc, err := net.InterfaceByName(iface)
	if err != nil {
		return nil, err
	}
	fd, err := syscall.Socket(syscall.AF_PACKET, syscall.SOCK_RAW, int((uint16(ethPAll)<<8)|(uint16(ethPAll)>>8)))
	if err != nil {
		return nil, err
	}
	defer syscall.Close(fd)

	rcvBuf := int32(4096)
	_, _, _ = syscall.Syscall6(
		syscall.SYS_SETSOCKOPT,
		uintptr(fd), uintptr(syscall.SOL_SOCKET), uintptr(soRcvBufForce),
		uintptr(unsafe.Pointer(&rcvBuf)), uintptr(unsafe.Sizeof(rcvBuf)), 0,
	)

	tv := syscall.Timeval{Sec: 0, Usec: 120000} // 120ms poll slice so ctx cancellation returns promptly
	_ = syscall.SetsockoptTimeval(fd, syscall.SOL_SOCKET, syscall.SO_RCVTIMEO, &tv)

	prog := sockFprog{Len: uint16(len(probeBPF)), Filter: &probeBPF[0]}
	if _, _, errno := syscall.Syscall6(
		syscall.SYS_SETSOCKOPT,
		uintptr(fd), uintptr(syscall.SOL_SOCKET), uintptr(soAttachFilter),
		uintptr(unsafe.Pointer(&prog)), uintptr(unsafe.Sizeof(prog)), 0,
	); errno != 0 {
		return nil, errno
	}

	sll := syscall.SockaddrLinklayer{
		Protocol: (uint16(ethPAll) << 8) | (uint16(ethPAll) >> 8),
		Ifindex:  ifc.Index,
	}
	if err := syscall.Bind(fd, &sll); err != nil {
		return nil, err
	}

	var results []FrameInfo
	seenIP := false
	deadline := time.Now().Add(DefaultProbeTimeout)
	for time.Now().Before(deadline) {
		if ctx.Err() != nil {
			break
		}
		n, _, rerr := syscall.Recvfrom(fd, buf, 0)
		if rerr != nil {
			if rerr == syscall.EAGAIN || rerr == syscall.EWOULDBLOCK || rerr == syscall.EINTR {
				continue
			}
			break
		}
		if fi, ok := ParseEthernetFrame(buf[:n]); ok {
			results = append(results, fi)
			if fi.SrcIP != "" || fi.DstIP != "" {
				seenIP = true
			}
			if seenIP && len(results) >= 2 {
				break
			}
		}
	}
	return results, nil
}
