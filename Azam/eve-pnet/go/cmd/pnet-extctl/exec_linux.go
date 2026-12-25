//go:build linux

package main

import (
	"os"
	"syscall"
)

func execQEMUProcess(realQEMU string, argv []string) error {
	return syscall.Exec(realQEMU, argv, os.Environ())
}
