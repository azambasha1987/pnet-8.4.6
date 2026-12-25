package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/netip"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"eve-pnet/internal/common"
	"eve-pnet/internal/dockerext"
	"eve-pnet/internal/firstmac"
	"eve-pnet/internal/linkprobe"
	"eve-pnet/internal/netadmin"
)

const deadManUnit = "eve-pnet-netrevert"

func main() {
	if len(os.Args) < 3 {
		usage()
		os.Exit(2)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()

	area := os.Args[1]
	cmd := os.Args[2]
	args := os.Args[3:]

	var err error
	switch area {
	case "net":
		err = handleNet(ctx, cmd, args)
	case "mac":
		err = handleMAC(ctx, cmd, args)
	case "docker":
		err = handleDocker(ctx, cmd, args)
	case "link":
		err = handleLink(ctx, cmd, args)
	default:
		usage()
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintf(os.Stderr, "pnet-extctl error: %v\n", err)
		os.Exit(1)
	}
}

func usage() {
	fmt.Println("Usage:")
	fmt.Println("  pnet-extctl net subnets-apply|subnets-confirm|ipv6-apply|ipv6-confirm|ipv6-tls-san|reconcile|revert-pending")
	fmt.Println("  pnet-extctl mac sync <lab-uuid> [sat1,sat2,...] [lab-session]")
	fmt.Println("  pnet-extctl mac exec <real-qemu> <mac-json> <node-key> <node-uuid> -- [qemu-args...]")
	fmt.Println("  pnet-extctl docker images|export|import|sync")
	fmt.Println("  pnet-extctl link probe <iface|-> [local_mac] [docker_key] [if_idx] [raw]")
}

func handleNet(ctx context.Context, cmd string, args []string) error {
	switch cmd {
	case "reconcile":
		return netadmin.ReconcileNatAndIPv6(ctx, "")

	case "subnets-confirm", "ipv6-confirm":
		if err := netadmin.CancelDeadManRevert(ctx, deadManUnit); err != nil {
			return err
		}
		_ = os.Remove(filepath.Join(common.BackupRoot, "nat0-pending-cidr.txt"))
		fmt.Println(`{"confirmed":true}`)
		return nil

	case "revert-pending":
		bakNet := filepath.Join(common.BackupRoot, "network-state.pre-pending.json")
		bakUdhcp := filepath.Join(common.BackupRoot, "udhcpd-pnet.pre-pending.conf")
		bakDocker := filepath.Join(common.BackupRoot, "daemon.pre-pending.json")
		var prev netadmin.NetworkState
		if err := common.ReadJSONFile(bakNet, &prev); err == nil {
			_ = netadmin.SaveState("", prev)
			if rawU, errU := os.ReadFile(bakUdhcp); errU == nil {
				_ = common.AtomicWriteFile(netadmin.UdhcpdConfPath, rawU, 0o644)
			}
			if rawD, errD := os.ReadFile(bakDocker); errD == nil {
				curD, _ := os.ReadFile(netadmin.DaemonJSONPath)
				if string(curD) != string(rawD) {
					_ = common.AtomicWriteFile(netadmin.DaemonJSONPath, rawD, 0o644)
					_ = exec.CommandContext(ctx, "systemctl", "restart", "docker").Run()
				}
			}
			if prev.IPv6.Mode == "" || prev.IPv6.Mode == "disabled" {
				_ = exec.CommandContext(ctx, "ip", "-6", "addr", "flush", "dev", "pnet0", "scope", "global").Run()
			}
			dropIn, sysctlTxt, derr := netadmin.RenderIPv6DropIn(prev.IPv6)
			if derr == nil {
				_ = common.AtomicWriteFile(netadmin.IPv6DropInPath, []byte(dropIn), 0o644)
				_ = common.AtomicWriteFile(netadmin.IPv6SysctlPath, []byte(sysctlTxt), 0o644)
				_ = exec.CommandContext(ctx, "sysctl", "-p", netadmin.IPv6SysctlPath).Run()
			}
			_ = netadmin.ReconcileNatAndIPv6(ctx, "")
		}
		natPend := filepath.Join(common.BackupRoot, "nat0-pending-cidr.txt")
		if rawC, errC := os.ReadFile(natPend); errC == nil {
			cidr := strings.TrimSpace(string(rawC))
			if cidr != "" && cidr != "10.0.137.0/24" {
				netadmin.RemoveNatRulesForCIDR(ctx, cidr)
			}
			_ = os.Remove(natPend)
		}
		return nil

	case "subnets-apply":
		raw, err := io.ReadAll(io.LimitReader(os.Stdin, 64<<10))
		if err != nil {
			return err
		}
		var sub netadmin.SubnetsConfig
		if err := json.Unmarshal(raw, &sub); err != nil {
			return err
		}
		st := netadmin.LoadState("")
		_ = common.AtomicWriteJSON(filepath.Join(common.BackupRoot, "network-state.pre-pending.json"), st, 0o640)
		if bU, eU := os.ReadFile(netadmin.UdhcpdConfPath); eU == nil {
			_ = common.AtomicWriteFile(filepath.Join(common.BackupRoot, "udhcpd-pnet.pre-pending.conf"), bU, 0o640)
		}
		if bD, eD := os.ReadFile(netadmin.DaemonJSONPath); eD == nil {
			_ = common.AtomicWriteFile(filepath.Join(common.BackupRoot, "daemon.pre-pending.json"), bD, 0o640)
		}

		routes := netadmin.DiscoverHostRoutes(ctx, "", sub.SatelliteIPs)
		checks := []struct {
			cidr   string
			ignore string
		}{
			{sub.Nat0CIDR, "nat0"},
			{sub.Docker0BIP, "docker0"},
			{sub.DockerPool, "docker-pool"},
			{sub.Wg0CIDR, "pnwg0"},
		}
		for _, chk := range checks {
			if strings.TrimSpace(chk.cidr) == "" {
				continue
			}
			res, err := netadmin.CheckCollisions(chk.cidr, routes, chk.ignore)
			if err != nil {
				return err
			}
			if res.Collides {
				return fmt.Errorf("subnet %s overlaps existing route %+v", chk.cidr, res.Conflicts)
			}
		}

		if sub.Nat0CIDR != "" && sub.Nat0CIDR != "10.0.137.0/24" {
			if _, _, maskedNet, rerr := netadmin.RenderUdhcpdConf("", sub.Nat0CIDR, sub.Nat0DNS); rerr == nil {
				_ = common.AtomicWriteFile(filepath.Join(common.BackupRoot, "nat0-pending-cidr.txt"), []byte(maskedNet+"\n"), 0o640)
			}
		}
		if sub.Docker0BIP != "" || sub.DockerPool != "" {
			if err := netadmin.MergeDockerDaemonJSON("", sub.Docker0BIP, sub.DockerPool); err != nil {
				return err
			}
		}
		st.Subnets = sub
		if err := netadmin.SaveState("", st); err != nil {
			return err
		}
		if err := netadmin.ReconcileNatAndIPv6(ctx, ""); err != nil {
			return err
		}
		if sub.Docker0BIP != "" || sub.DockerPool != "" {
			_ = exec.CommandContext(ctx, "systemctl", "restart", "docker").Run()
		}
		if err := netadmin.ArmDeadManRevert(ctx, deadManUnit); err != nil {
			return fmt.Errorf("arm dead-man revert timer failed: %w", err)
		}
		b, _ := json.Marshal(st.Subnets)
		fmt.Println(string(b))
		return nil

	case "ipv6-apply":
		raw, err := io.ReadAll(io.LimitReader(os.Stdin, 64<<10))
		if err != nil {
			return err
		}
		var cfg netadmin.IPv6Config
		if err := json.Unmarshal(raw, &cfg); err != nil {
			return err
		}
		cfg.UpdatedAt = time.Now().UTC().Format(time.RFC3339)

		st := netadmin.LoadState("")
		_ = common.AtomicWriteJSON(filepath.Join(common.BackupRoot, "network-state.pre-pending.json"), st, 0o640)

		dropIn, sysctlTxt, err := netadmin.RenderIPv6DropIn(cfg)
		if err != nil {
			return err
		}
		if err := netadmin.EnsureInterfacesIncludesD(""); err != nil {
			return err
		}
		if err := common.AtomicWriteFile(netadmin.IPv6DropInPath, []byte(dropIn), 0o644); err != nil {
			return err
		}
		if err := common.AtomicWriteFile(netadmin.IPv6SysctlPath, []byte(sysctlTxt), 0o644); err != nil {
			return err
		}
		st.IPv6 = cfg
		if err := netadmin.SaveState("", st); err != nil {
			return err
		}
		_ = exec.CommandContext(ctx, "sysctl", "-p", netadmin.IPv6SysctlPath).Run()
		if err := netadmin.ReconcileNatAndIPv6(ctx, ""); err != nil {
			return err
		}
		if err := netadmin.ArmDeadManRevert(ctx, deadManUnit); err != nil {
			return fmt.Errorf("arm dead-man revert timer failed: %w", err)
		}
		b, _ := json.Marshal(netadmin.LiveIPv6Status(ctx))
		fmt.Println(string(b))
		return nil

	case "ipv6-tls-san":
		var sanList []string
		if len(args) > 0 && strings.TrimSpace(args[0]) != "" {
			for _, part := range strings.Split(args[0], ",") {
				clean := strings.SplitN(strings.TrimSpace(part), "/", 2)[0]
				if addr, err := netip.ParseAddr(clean); err == nil {
					sanList = append(sanList, "IP:"+addr.String())
				}
			}
		}
		if len(sanList) == 0 {
			st := netadmin.LoadState("")
			if st.IPv6.Address != "" {
				if pfx, err := netip.ParsePrefix(st.IPv6.Address); err == nil {
					sanList = append(sanList, "IP:"+pfx.Addr().String())
				}
			}
		}
		if len(sanList) == 0 {
			return fmt.Errorf("no valid IPv6 addresses supplied for SAN update")
		}
		if err := updatePnetTLSSAN(ctx, sanList); err != nil {
			return err
		}
		fmt.Printf("updated SANs: %s\n", strings.Join(sanList, ", "))
		return nil
	}
	return fmt.Errorf("unknown net subcommand '%s'", cmd)
}

func updatePnetTLSSAN(ctx context.Context, extraSANs []string) error {
	certPath := "/etc/pnetlab/tls/pnetlab.crt"
	keyPath := "/etc/pnetlab/tls/pnetlab.key"
	bakCrt := filepath.Join(common.BackupRoot, "pnetlab.crt.pre-san")
	bakKey := filepath.Join(common.BackupRoot, "pnetlab.key.pre-san")
	if _, err := os.Stat(bakCrt); os.IsNotExist(err) {
		if b, rerr := os.ReadFile(certPath); rerr == nil {
			_ = common.AtomicWriteFile(bakCrt, b, 0o644)
		}
		if b, rerr := os.ReadFile(keyPath); rerr == nil {
			_ = common.AtomicWriteFile(bakKey, b, 0o640)
			_ = exec.CommandContext(ctx, "chgrp", "ssl-cert", bakKey).Run()
		}
	}
	sanCSV := "DNS:localhost,IP:127.0.0.1," + strings.Join(extraSANs, ",")
	if out, err := exec.CommandContext(ctx, "ip", "-4", "-o", "addr", "show", "dev", "pnet0").Output(); err == nil {
		for _, f := range strings.Fields(string(out)) {
			if strings.Contains(f, ".") && strings.Contains(f, "/") {
				ip4 := strings.SplitN(f, "/", 2)[0]
				sanCSV += ",IP:" + ip4
			}
		}
	}
	tmpKey := keyPath + ".eve.new"
	tmpCrt := certPath + ".eve.new"
	gen := exec.CommandContext(ctx, "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
		"-keyout", tmpKey, "-out", tmpCrt, "-days", "3650",
		"-subj", "/CN=pnetlab", "-addext", "subjectAltName="+sanCSV)
	if out, err := gen.CombinedOutput(); err != nil {
		_ = os.Remove(tmpKey)
		_ = os.Remove(tmpCrt)
		return fmt.Errorf("openssl SAN cert failed: %w (%s)", err, string(out))
	}
	_ = os.Chmod(tmpCrt, 0o644)
	_ = os.Chmod(tmpKey, 0o640)
	if err := os.Rename(tmpCrt, certPath); err != nil {
		return err
	}
	if err := os.Rename(tmpKey, keyPath); err != nil {
		return err
	}
	_ = exec.CommandContext(ctx, "chgrp", "ssl-cert", keyPath).Run()
	// pnet-extd reloads cert/key on the next TLS handshake via mtime check; SIGHUP (--kill-whom=main) logs without killing child pnet-extctl or active sessions.
	_ = exec.CommandContext(ctx, "systemctl", "kill", "--kill-whom=main", "-s", "HUP", "pnet-extd").Run()
	return nil
}

func handleMAC(ctx context.Context, cmd string, args []string) error {
	if cmd == "exec" {
		return handleMACExec(args)
	}
	if cmd != "sync" || len(args) < 1 {
		return fmt.Errorf("usage: pnet-extctl mac <sync|exec> ...")
	}
	labID := args[0]
	if !common.ValidUUID(labID) {
		return fmt.Errorf("invalid lab UUID '%s'", labID)
	}
	src := filepath.Join(common.DataRoot, "first-mac", strings.ToLower(labID)+".json")
	if _, err := os.Stat(src); err != nil {
		fmt.Println("no local first-mac file to sync")
		return nil
	}
	var sessFile string
	if len(args) > 2 && strings.TrimSpace(args[2]) != "" && common.ValidSafeName(args[2]) {
		cand := filepath.Join(common.DataRoot, "first-mac", "by-session", strings.TrimSpace(args[2])+".json")
		if _, err := os.Stat(cand); err == nil {
			sessFile = cand
		}
	}
	var sats []string
	if len(args) > 1 && strings.TrimSpace(args[1]) != "" {
		sats = strings.Split(args[1], ",")
	}
	for _, sat := range sats {
		sat = strings.TrimSpace(sat)
		if sat == "" || strings.ContainsAny(sat, ";|&`$\\\"' ") {
			continue
		}
		_ = exec.CommandContext(ctx, "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "root@"+sat,
			"mkdir -p "+common.DataRoot+"/first-mac/by-session && chmod -R 0755 "+common.DataRoot+"/first-mac").Run()
		if out, err := exec.CommandContext(ctx, "scp", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
			src, fmt.Sprintf("root@%s:%s", sat, src)).CombinedOutput(); err != nil {
			return fmt.Errorf("sync to %s failed: %w (%s)", sat, err, string(out))
		}
		if sessFile != "" {
			if out, err := exec.CommandContext(ctx, "scp", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
				sessFile, fmt.Sprintf("root@%s:%s", sat, sessFile)).CombinedOutput(); err != nil {
				return fmt.Errorf("sync session map to %s failed: %w (%s)", sat, err, string(out))
			}
		}
	}
	fmt.Printf("synced %s\n", src)
	return nil
}

func handleMACExec(args []string) error {
	// Usage: pnet-extctl mac exec <real-qemu> <mac-json> <node-key> <node-uuid> -- [qemu-args...]
	dash := -1
	for i, a := range args {
		if a == "--" {
			dash = i
			break
		}
	}
	if dash < 3 || dash+1 > len(args) {
		return fmt.Errorf("usage: pnet-extctl mac exec <real-qemu> <mac-json> <node-key> [node-uuid] -- [qemu-args...]")
	}
	realQEMU := args[0]
	macJSON := args[1]
	nodeKey := args[2]
	nodeUUID := ""
	if dash >= 4 {
		nodeUUID = strings.ToLower(strings.TrimSpace(args[3]))
	}
	qemuArgs := args[dash+1:]
	outArgs := qemuArgs

	var doc struct {
		Nodes map[string]firstmac.NodeMACs `json:"nodes"`
	}
	if common.ReadJSONFile(macJSON, &doc) == nil && doc.Nodes != nil {
		nm, ok := doc.Nodes[nodeKey]
		if !ok && nodeUUID != "" {
			nm, ok = doc.Nodes[nodeUUID]
		}
		if ok {
			outArgs = firstmac.RewriteQEMUArgs(qemuArgs, nm)
		}
	}
	argv := append([]string{realQEMU}, outArgs...)
	return execQEMUProcess(realQEMU, argv)
}

func handleDocker(ctx context.Context, cmd string, args []string) error {
	dc := dockerext.NewClient("")
	switch cmd {
	case "images":
		imgs, err := dc.ListImages(ctx)
		if err != nil {
			return err
		}
		b, _ := json.MarshalIndent(imgs, "", "  ")
		fmt.Println(string(b))
		natPend := filepath.Join(common.BackupRoot, "nat0-pending-cidr.txt")
		if rawC, errC := os.ReadFile(natPend); errC == nil {
			cidr := strings.TrimSpace(string(rawC))
			if cidr != "" && cidr != "10.0.137.0/24" {
				netadmin.RemoveNatRulesForCIDR(ctx, cidr)
			}
			_ = os.Remove(natPend)
		}
		return nil
	case "export":
		if len(args) < 2 {
			return fmt.Errorf("usage: pnet-extctl docker export <image:tag> <out.tar[.zst]>")
		}
		f, err := os.Create(args[1])
		if err != nil {
			return err
		}
		defer f.Close()
		return dc.StreamExport(ctx, args[0], strings.HasSuffix(args[1], ".zst"), f)
	case "import":
		if len(args) < 1 {
			return fmt.Errorf("usage: pnet-extctl docker import <in.tar[.zst]>")
		}
		f, err := os.Open(args[0])
		if err != nil {
			return err
		}
		defer f.Close()
		return dc.StreamImport(ctx, strings.HasSuffix(args[0], ".zst"), f)
	case "sync":
		if len(args) < 2 {
			return fmt.Errorf("usage: pnet-extctl docker sync <image:tag> <sat-ip>")
		}
		return dc.SyncToSatellite(ctx, args[0], args[1])
	}
	return fmt.Errorf("unknown docker subcommand '%s'", cmd)
}

func handleLink(ctx context.Context, cmd string, args []string) error {
	if cmd != "probe" || len(args) < 1 {
		return fmt.Errorf("usage: pnet-extctl link probe <iface|-> [local_mac] [docker_key] [if_idx] [raw]")
	}
	rawIf := strings.TrimSpace(args[0])
	localMAC := ""
	if len(args) > 1 && strings.TrimSpace(args[1]) != "-" {
		localMAC = args[1]
	}
	dockerKey := ""
	if len(args) > 2 && strings.TrimSpace(args[2]) != "" && strings.TrimSpace(args[2]) != "-" {
		var err error
		dockerKey, err = linkprobe.ValidateDockerKey(args[2])
		if err != nil {
			return err
		}
	}
	ifIdx := 0
	if len(args) > 3 && args[3] != "" {
		_, _ = fmt.Sscanf(args[3], "%d", &ifIdx)
	}
	forceRaw := len(args) > 4 && args[4] == "1"

	if dockerKey != "" && (rawIf == "" || rawIf == "-") {
		dc := dockerext.NewClient("")
		if res, ok := linkprobe.InspectDocker(ctx, dc, dockerKey, ifIdx); ok {
			b, _ := json.Marshal(res)
			fmt.Println(string(b))
			return nil
		}
		if rawIf == "" || rawIf == "-" {
			b, _ := json.Marshal(linkprobe.ProbeResult{Interface: fmt.Sprintf("eth%d", ifIdx), Source: "docker"})
			fmt.Println(string(b))
			return nil
		}
	}

	mgr := linkprobe.NewManager()
	res, err := mgr.ProbeLocal(ctx, rawIf, localMAC, forceRaw)
	if err != nil {
		return err
	}
	b, _ := json.Marshal(res)
	fmt.Println(string(b))
	return nil
}
