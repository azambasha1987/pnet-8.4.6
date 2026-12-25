//go:build !linux

package dockerext

// CheckFreeDisk is a no-op stub on non-Linux hosts.
func CheckFreeDisk(_ string, _ uint64) error { return nil }
