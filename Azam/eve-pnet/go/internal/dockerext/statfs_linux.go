//go:build linux

package dockerext

import (
	"fmt"
	"syscall"
)

// CheckFreeDisk verifies at least minFreeBytes are available on dir before image streaming.
func CheckFreeDisk(dir string, minFreeBytes uint64) error {
	var st syscall.Statfs_t
	if err := syscall.Statfs(dir, &st); err != nil {
		return err
	}
	avail := st.Bavail * uint64(st.Bsize)
	if avail < minFreeBytes {
		return fmt.Errorf("insufficient disk space on %s: %d MiB free, need %d MiB", dir, avail/(1<<20), minFreeBytes/(1<<20))
	}
	return nil
}
