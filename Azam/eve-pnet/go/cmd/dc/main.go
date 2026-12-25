package main

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"eve-pnet/internal/dockerext"
)

// dc is the fast Go replacement CLI for EVE-NG's `dc` Docker helper (GAP-09):
// supports `dc commit`, `dc save`, `dc load`, `dc sync`, `dc images`, `dc ps`, `dc shell`.
func main() {
	if len(os.Args) < 2 {
		printHelp()
		os.Exit(2)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Minute)
	defer cancel()

	client := dockerext.NewClient("")
	sub := os.Args[1]
	args := os.Args[2:]

	var err error
	switch sub {
	case "ps", "list":
		ctrs, cerr := client.ListContainers(ctx)
		if cerr != nil {
			err = cerr
			break
		}
		for _, c := range ctrs {
			fmt.Printf("%-24v %-32v %v\n", c["Names"], c["Image"], c["Status"])
		}
	case "images":
		imgs, ierr := client.ListImages(ctx)
		if ierr != nil {
			err = ierr
			break
		}
		for _, im := range imgs {
			fmt.Printf("%-45v %v\n", im["RepoTags"], im["Size"])
		}
	case "commit":
		if len(args) < 2 {
			err = fmt.Errorf("usage: dc commit <container> <repo[:tag]> [standard|privileged|dind]")
			break
		}
		repo, tag, _ := strings.Cut(args[1], ":")
		if tag == "" {
			tag = "latest"
		}
		tier := ""
		if len(args) >= 3 {
			tier = args[2]
		}
		var id string
		id, err = client.Commit(ctx, args[0], repo, tag, "eve-pnet dc commit", tier)
		if err == nil {
			fmt.Printf("Committed %s:%s -> %s\n", repo, tag, id)
		}
	case "save", "export":
		if len(args) < 2 {
			err = fmt.Errorf("usage: dc save <image:tag> <output.tar|output.tar.zst>")
			break
		}
		f, ferr := os.Create(args[1])
		if ferr != nil {
			err = ferr
			break
		}
		err = client.StreamExport(ctx, args[0], strings.HasSuffix(args[1], ".zst"), f)
		_ = f.Close()
	case "load", "import":
		if len(args) < 1 {
			err = fmt.Errorf("usage: dc load <input.tar|input.tar.zst>")
			break
		}
		if derr := dockerext.CheckFreeDisk(filepath.Dir(args[0]), 512<<20); derr != nil {
			err = derr
			break
		}
		if derr := dockerext.CheckFreeDisk("/var/lib/docker", 2<<30); derr != nil {
			err = derr
			break
		}
		f, ferr := os.Open(args[0])
		if ferr != nil {
			err = ferr
			break
		}
		err = client.StreamImport(ctx, strings.HasSuffix(args[0], ".zst"), f)
		_ = f.Close()
	case "sync":
		if len(args) < 2 {
			err = fmt.Errorf("usage: dc sync <image:tag> <satellite-host>")
			break
		}
		err = client.SyncToSatellite(ctx, args[0], args[1])
	case "shell":
		if len(args) < 1 {
			err = fmt.Errorf("usage: dc shell <container>")
			break
		}
		shellCmd := exec.CommandContext(ctx, "docker", "exec", "-it", args[0], "/bin/sh", "-c", "command -v bash >/dev/null && exec bash || exec sh")
		shellCmd.Stdin = os.Stdin
		shellCmd.Stdout = os.Stdout
		shellCmd.Stderr = os.Stderr
		err = shellCmd.Run()
	default:
		printHelp()
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintf(os.Stderr, "dc error: %v\n", err)
		os.Exit(1)
	}
}

func printHelp() {
	fmt.Println("eve-pnet dc — Zero-overhead Go Docker lab CLI (GAP-09)")
	fmt.Println("Commands:")
	fmt.Println("  dc ps")
	fmt.Println("  dc images")
	fmt.Println("  dc commit <container> <repo[:tag]> [standard|privileged|dind]")
	fmt.Println("  dc save <image:tag> <out.tar|out.tar.zst>")
	fmt.Println("  dc load <in.tar|in.tar.zst>")
	fmt.Println("  dc sync <image:tag> <satellite-ip>")
	fmt.Println("  dc shell <container>")
}
