//go:build !linux

package common

import "time"

// LabFlock is a no-op lock stub on non-Linux hosts for cross-platform unit testing.
type LabFlock struct{}

// AcquireLabFlock returns a stub lock on non-Linux platforms.
func AcquireLabFlock(_ string, _ time.Duration) (*LabFlock, error) {
	return &LabFlock{}, nil
}

// Release is a no-op on non-Linux platforms.
func (l *LabFlock) Release() {}
