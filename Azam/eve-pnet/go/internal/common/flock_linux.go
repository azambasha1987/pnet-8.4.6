//go:build linux

package common

import (
	"fmt"
	"os"
	"syscall"
	"time"
)

// LabFlock holds an advisory exclusive flock on <lab.unl>.lock.flock,
// matching pnetlab-webd and Azam/Patches/scripts/sanitize-labs.py.
type LabFlock struct {
	f *os.File
}

// AcquireLabFlock attempts bounded non-blocking LOCK_EX acquisition on <unlPath>.lock.flock.
func AcquireLabFlock(unlPath string, timeout time.Duration) (*LabFlock, error) {
	if unlPath == "" {
		return nil, nil
	}
	lockPath := unlPath + ".lock.flock"
	f, err := os.OpenFile(lockPath, os.O_CREATE|os.O_RDWR, 0o664)
	if err != nil {
		return nil, err
	}
	deadline := time.Now().Add(timeout)
	for {
		err = syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB)
		if err == nil {
			return &LabFlock{f: f}, nil
		}
		if time.Now().After(deadline) {
			_ = f.Close()
			return nil, fmt.Errorf("lab lock busy on %s: %w", lockPath, err)
		}
		time.Sleep(40 * time.Millisecond)
	}
}

// Release releases the advisory flock and closes the underlying descriptor.
func (l *LabFlock) Release() {
	if l == nil || l.f == nil {
		return
	}
	_ = syscall.Flock(int(l.f.Fd()), syscall.LOCK_UN)
	_ = l.f.Close()
	l.f = nil
}
