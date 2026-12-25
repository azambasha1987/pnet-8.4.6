//go:build !linux

package main

import (
	"os"
	"os/exec"
)

func execQEMUProcess(realQEMU string, argv []string) error {
	cmd := exec.Command(realQEMU, argv[1:]...)
	cmd.Stdin = os.Stdin
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}
