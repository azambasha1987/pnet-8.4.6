//go:build !linux

package bpfwatch

import "errors"

type stubHandle struct{}

func openZeroCopyPacketSocket(_ string, _ []SockFilter) (socketHandle, error) {
	return nil, errors.New("AF_PACKET kernel BPF supported on Linux hosts only")
}

func (stubHandle) ReadStats() (uint64, uint64, error) { return 0, 0, nil }
func (stubHandle) Close() error                       { return nil }
