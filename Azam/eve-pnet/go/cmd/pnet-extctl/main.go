package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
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
	fmt.Println("  pnet-extctl net subnets-apply|subnets-confirm|reconcile|revert-pending")
	fmt.Println("  pnet-extctl mac sync <lab-uuid> [sat1,sat2,...] [lab-session]")
	fmt.Println("  pnet-extctl mac exec <real-qemu> <mac-json> <node-key> <node-uuid> -- [qemu-args...]")
	fmt.Println("  pnet-extctl docker images|export|import|sync")
	fmt.Println("  pnet-extctl link probe <iface|-> [local_mac] [docker_key] [if_idx] [raw]")
}

func handleNet(ctx context.Context, cmd string, args []string) error {
	switch cmd {
	case "reconcile":
		return netadmin.ReconcileNat(ctx, "")

	case "subnets-confirm":
		if err := netadmin.CancelDeadManRevert(ctx, deadManUnit); err != nil {
			return err
		}
		_ = os.Remove(filepath.Join(common.BackupRoot, "nat0-pending-cidr.txt"))
		fmt.Println(`{"confirmed":true}`)
		return nil

	case "revert-pending":
		bakNet := filepath.Join(common.BackupRoot, "network-state.pre-pending.json")
		bakUdhcp := filepath.Join(common.BackupRoot, "udhcpd-pnet.pre-pending.conf")
		var prev netadmin.NetworkState
		if err := common.ReadJSONFile(bakNet, &prev); err == nil {
			_ = netadmin.SaveState("", prev)
			if rawU, errU := os.ReadFile(bakUdhcp); errU == nil {
				_ = common.AtomicWriteFile(netadmin.UdhcpdConfPath, rawU, 0o644)
			}
			_ = netadmin.ReconcileNat(ctx, "")
		}
		natPend := filepath.Join(common.BackupRoot, "nat0-pending-cidr.txt")
		prevMasked := ""
		if prev.Subnets.Nat0CIDR != "" {
			if _, _, pm, rerr := netadmin.RenderUdhcpdConf("", prev.Subnets.Nat0CIDR, prev.Subnets.Nat0DNS); rerr == nil {
				prevMasked = pm
			}
		}
		if rawC, errC := os.ReadFile(natPend); errC == nil {
			cidr := strings.TrimSpace(string(rawC))
			if cidr != "" && cidr != "10.0.137.0/24" && cidr != prevMasked {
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
		routes := netadmin.DiscoverHostRoutes(ctx, "", sub.SatelliteIPs)
		if strings.TrimSpace(sub.Nat0CIDR) != "" {
			res, err := netadmin.CheckCollisions(sub.Nat0CIDR, routes, "nat0")
			if err != nil {
				return err
			}
			if res.Collides {
				return fmt.Errorf("subnet %s overlaps existing route %+v", sub.Nat0CIDR, res.Conflicts)
			}
		}

		oldMasked := ""
		if st.Subnets.Nat0CIDR != "" && st.Subnets.Nat0CIDR != "10.0.137.0/24" {
			if _, _, om, oerr := netadmin.RenderUdhcpdConf("", st.Subnets.Nat0CIDR, st.Subnets.Nat0DNS); oerr == nil {
				oldMasked = om
			}
		}
		newMasked := ""
		if sub.Nat0CIDR != "" {
			if _, _, nm, rerr := netadmin.RenderUdhcpdConf("", sub.Nat0CIDR, sub.Nat0DNS); rerr != nil {
				return rerr
			} else if sub.Nat0CIDR != "10.0.137.0/24" {
				newMasked = nm
			}
		}
		// Save original pre-pending backup only after all validation succeeds (and preserve if already armed).
		preStatePath := filepath.Join(common.BackupRoot, "network-state.pre-pending.json")
		preUdhcpPath := filepath.Join(common.BackupRoot, "udhcpd-pnet.pre-pending.conf")
		if _, statErr := os.Stat(preStatePath); os.IsNotExist(statErr) {
			_ = common.AtomicWriteJSON(preStatePath, st, 0o640)
			if bU, eU := os.ReadFile(netadmin.UdhcpdConfPath); eU == nil {
				_ = common.AtomicWriteFile(preUdhcpPath, bU, 0o640)
			}
		}
		if newMasked != "" {
			_ = common.AtomicWriteFile(filepath.Join(common.BackupRoot, "nat0-pending-cidr.txt"), []byte(newMasked+"\n"), 0o640)
		}
		prevState := st
		st.Subnets = sub
		if err := netadmin.SaveState("", st); err != nil {
			return err
		}
		if err := netadmin.ReconcileNat(ctx, ""); err != nil {
			_ = netadmin.SaveState("", prevState)
			_ = netadmin.ReconcileNat(ctx, "")
			return err
		}
		if oldMasked != "" && oldMasked != newMasked {
			netadmin.RemoveNatRulesForCIDR(ctx, oldMasked)
		}
		if err := netadmin.ArmDeadManRevert(ctx, deadManUnit); err != nil {
			_ = netadmin.SaveState("", prevState)
			_ = netadmin.ReconcileNat(ctx, "")
			if newMasked != "" && newMasked != oldMasked {
				netadmin.RemoveNatRulesForCIDR(ctx, newMasked)
			}
			return fmt.Errorf("arm dead-man revert timer failed (reverted): %w", err)
		}
		b, _ := json.Marshal(st.Subnets)
		fmt.Println(string(b))
		return nil
	}
	return fmt.Errorf("unknown net subcommand '%s'", cmd)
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
		if sat == "" || strings.ContainsAny(sat, ";|&`$\\\"' \t\r\n@:") || strings.HasPrefix(sat, "-") {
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
