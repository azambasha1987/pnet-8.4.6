package netadmin

import (
	"context"
	"encoding/json"
	"fmt"
	"net/netip"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"eve-pnet/internal/common"
)

const (
	DaemonJSONPath      = "/etc/docker/daemon.json"
	UdhcpdConfPath      = "/etc/udhcpd-pnet.conf"
	DefaultNetStatePath = common.DataRoot + "/network-state.json"
)

// SubnetsConfig holds customizable nat0 subnet & satellite collision targets (GAP-06).
type SubnetsConfig struct {
	Nat0CIDR     string   `json:"nat0_cidr"` // e.g. "10.0.137.0/24" (gateway .254)
	Nat0DNS      string   `json:"nat0_dns"`  // e.g. "8.8.8.8"
	SatelliteIPs []string `json:"satellite_ips,omitempty"`
}

// NetworkState is persisted on disk so boot/docker reconciliation restores custom nat0 config safely.
type NetworkState struct {
	Subnets SubnetsConfig `json:"subnets"`
}

// RouteEntry describes an existing route or bridge CIDR used for collision detection.
type RouteEntry struct {
	Source string `json:"source"`
	CIDR   string `json:"cidr"`
}

// CollisionResult reports whether a proposed CIDR collides with existing routes/bridges.
type CollisionResult struct {
	Proposed  string       `json:"proposed"`
	Collides  bool         `json:"collides"`
	Conflicts []RouteEntry `json:"conflicts,omitempty"`
}

var cidrExtractRe = regexp.MustCompile(`\b(?:\d{1,3}\.){3}\d{1,3}/\d{1,2}\b`)

// LoadState reads persisted network customization state (returns sensible defaults if absent).
func LoadState(path string) NetworkState {
	if path == "" {
		path = DefaultNetStatePath
	}
	var st NetworkState
	if err := common.ReadJSONFile(path, &st); err != nil {
		return NetworkState{
			Subnets: SubnetsConfig{
				Nat0CIDR: "10.0.137.0/24",
				Nat0DNS:  "8.8.8.8",
			},
		}
	}
	if st.Subnets.Nat0CIDR == "" {
		st.Subnets.Nat0CIDR = "10.0.137.0/24"
	}
	return st
}

// SaveState persists network customization state atomically.
func SaveState(path string, st NetworkState) error {
	if path == "" {
		path = DefaultNetStatePath
	}
	return common.AtomicWriteJSON(path, st, 0o640)
}

// CheckCollisions detects overlaps between proposedCIDR and activeRoutes (ignoring ignoreSources).
func CheckCollisions(proposedCIDR string, activeRoutes []RouteEntry, ignoreSources ...string) (CollisionResult, error) {
	prop, err := netip.ParsePrefix(strings.TrimSpace(proposedCIDR))
	if err != nil {
		return CollisionResult{}, fmt.Errorf("invalid CIDR '%s': %w", proposedCIDR, err)
	}
	propNet := prop.Masked()
	ignore := make(map[string]bool, len(ignoreSources))
	for _, s := range ignoreSources {
		ignore[s] = true
	}

	res := CollisionResult{Proposed: propNet.String()}
	for _, r := range activeRoutes {
		if ignore[r.Source] {
			continue
		}
		existing, err := netip.ParsePrefix(strings.TrimSpace(r.CIDR))
		if err != nil {
			continue
		}
		exNet := existing.Masked()
		if propNet.Overlaps(exNet) {
			res.Collides = true
			res.Conflicts = append(res.Conflicts, r)
		}
	}
	return res, nil
}

// DiscoverHostRoutes inspects live Linux routing table, Docker address pools, and Satellite IPs.
func DiscoverHostRoutes(ctx context.Context, daemonJSONPath string, satIPs []string) []RouteEntry {
	var routes []RouteEntry
	if out, err := exec.CommandContext(ctx, "ip", "-4", "-o", "route", "show").Output(); err == nil {
		for _, line := range strings.Split(string(out), "\n") {
			fields := strings.Fields(line)
			if len(fields) < 3 {
				continue
			}
			dest := fields[0]
			if dest == "default" || !strings.Contains(dest, "/") {
				continue
			}
			dev := "kernel"
			for i := 0; i < len(fields)-1; i++ {
				if fields[i] == "dev" {
					dev = fields[i+1]
					break
				}
			}
			routes = append(routes, RouteEntry{Source: dev, CIDR: dest})
		}
	}
	if daemonJSONPath == "" {
		daemonJSONPath = DaemonJSONPath
	}
	if b, err := os.ReadFile(daemonJSONPath); err == nil {
		var dj map[string]any
		if json.Unmarshal(b, &dj) == nil {
			if bip, ok := dj["bip"].(string); ok && bip != "" {
				if p, err := netip.ParsePrefix(bip); err == nil {
					routes = append(routes, RouteEntry{Source: "docker0", CIDR: p.Masked().String()})
				}
			}
			if pools, ok := dj["default-address-pools"].([]any); ok {
				for _, item := range pools {
					if mp, ok := item.(map[string]any); ok {
						if base, ok := mp["base"].(string); ok && base != "" {
							routes = append(routes, RouteEntry{Source: "docker-pool", CIDR: base})
						}
					}
				}
			}
		}
	}
	for _, sip := range satIPs {
		if addr, err := netip.ParseAddr(strings.TrimSpace(sip)); err == nil {
			bits := 32
			if addr.Is6() {
				bits = 128
			}
			routes = append(routes, RouteEntry{
				Source: "satellite",
				CIDR:   netip.PrefixFrom(addr, bits).String(),
			})
		}
	}
	return routes
}

// RenderUdhcpdConf rewrites /etc/udhcpd-pnet.conf for a custom IPv4 nat0 subnet (e.g. 10.0.138.0/24 -> gw .254, pool .10-.240).
func RenderUdhcpdConf(existing string, cidr, dnsServer string) (string, string, string, error) {
	p, err := netip.ParsePrefix(strings.TrimSpace(cidr))
	if err != nil || !p.Addr().Is4() || p.Bits() < 16 || p.Bits() > 29 {
		return "", "", "", fmt.Errorf("nat0 CIDR '%s' must be an IPv4 prefix between /16 and /29", cidr)
	}
	masked := p.Masked()
	netBytes := masked.Addr().As4()
	gwBytes := netBytes
	// Use .254 for /24 or .1 for smaller subnets
	if p.Bits() == 24 {
		gwBytes[3] = 254
	} else {
		gwBytes[3] = 1
	}
	gwIP := netip.AddrFrom4(gwBytes)
	startBytes := netBytes
	startBytes[3] = 10
	endBytes := netBytes
	endBytes[3] = 240
	if p.Bits() > 24 {
		hostMask := ^uint32(0) >> p.Bits()
		baseU32 := uint32(netBytes[0])<<24 | uint32(netBytes[1])<<16 | uint32(netBytes[2])<<8 | uint32(netBytes[3])
		bcastU32 := baseU32 | hostMask
		sU32 := baseU32 + 2
		eU32 := bcastU32 - 1
		startBytes = [4]byte{byte(sU32 >> 24), byte(sU32 >> 16), byte(sU32 >> 8), byte(sU32)}
		endBytes = [4]byte{byte(eU32 >> 24), byte(eU32 >> 16), byte(eU32 >> 8), byte(eU32)}
	}
	maskU32 := ^uint32(0) << (32 - p.Bits())
	subnetMask := fmt.Sprintf("%d.%d.%d.%d", byte(maskU32>>24), byte(maskU32>>16), byte(maskU32>>8), byte(maskU32))
	if strings.TrimSpace(dnsServer) == "" {
		dnsServer = "8.8.8.8"
	} else {
		dnsAddr, derr := netip.ParseAddr(strings.TrimSpace(dnsServer))
		if derr != nil || !dnsAddr.Is4() {
			return "", "", "", fmt.Errorf("invalid IPv4 DNS server: %q", dnsServer)
		}
		dnsServer = dnsAddr.String()
	}

	startStr := netip.AddrFrom4(startBytes).String()
	endStr := netip.AddrFrom4(endBytes).String()
	gwCIDR := fmt.Sprintf("%s/%d", gwIP.String(), p.Bits())

	lines := strings.Split(strings.ReplaceAll(existing, "\r\n", "\n"), "\n")
	if strings.TrimSpace(existing) == "" {
		lines = []string{
			"interface nat0",
			"pidfile /run/udhcpd-pnet.pid",
			"lease_file /var/lib/misc/udhcpd-pnet.leases",
			"remaining yes",
		}
	}
	out := make([]string, 0, len(lines)+6)
	seen := map[string]bool{}
	for _, ln := range lines {
		trim := strings.TrimSpace(ln)
		switch {
		case strings.HasPrefix(trim, "start "):
			out = append(out, "start "+startStr)
			seen["start"] = true
		case strings.HasPrefix(trim, "end "):
			out = append(out, "end "+endStr)
			seen["end"] = true
		case strings.HasPrefix(trim, "opt router "):
			out = append(out, "opt router "+gwIP.String())
			seen["router"] = true
		case strings.HasPrefix(trim, "option subnet "):
			out = append(out, "option subnet "+subnetMask)
			seen["subnet"] = true
		case strings.HasPrefix(trim, "opt dns "):
			out = append(out, "opt dns "+dnsServer)
			seen["dns"] = true
		default:
			out = append(out, ln)
		}
	}
	if !seen["start"] {
		out = append(out, "start "+startStr)
	}
	if !seen["end"] {
		out = append(out, "end "+endStr)
	}
	if !seen["router"] {
		out = append(out, "opt router "+gwIP.String())
	}
	if !seen["subnet"] {
		out = append(out, "option subnet "+subnetMask)
	}
	if !seen["dns"] {
		out = append(out, "opt dns "+dnsServer)
	}
	return strings.TrimRight(strings.Join(out, "\n"), "\n") + "\n", gwCIDR, masked.String(), nil
}

// ArmDeadManRevert schedules a 60s transient systemd timer that automatically runs
// revert-pending if the browser does not confirm connectivity within 60 seconds.
func ArmDeadManRevert(ctx context.Context, unitName string) error {
	_ = CancelDeadManRevert(ctx, unitName)
	cmd := exec.CommandContext(ctx, "systemd-run",
		"--unit="+unitName,
		"--on-active=60s",
		"--timer-property=AccuracySec=1s",
		"/usr/local/sbin/pnet-extctl", "net", "revert-pending")
	return cmd.Run()
}

// CancelDeadManRevert stops the pending 60s revert timer after confirmation.
func CancelDeadManRevert(ctx context.Context, unitName string) error {
	_ = exec.CommandContext(ctx, "systemctl", "stop", unitName+".timer", unitName+".service").Run()
	return nil
}

// EnsureParentDir creates parent dir of p if missing (used by tests & netapply).
func EnsureParentDir(p string) error {
	return os.MkdirAll(filepath.Dir(p), 0o755)
}

// ReconcileNat re-applies persisted custom nat0 rules cleanly after pnetlab-ovfstartup.service or docker.service Restart.
func ReconcileNat(ctx context.Context, statePath string) error {
	st := LoadState(statePath)

	// Re-assert nat0 subnet & MASQUERADE/PNETLAB-FWD rules when configured or reverting to stock.
	if st.Subnets.Nat0CIDR != "" {
		origUdhcp, _ := os.ReadFile(UdhcpdConfPath)
		rendered, gwCIDR, maskedNet, err := RenderUdhcpdConf(string(origUdhcp), st.Subnets.Nat0CIDR, st.Subnets.Nat0DNS)
		if err != nil {
			return err
		}
		if st.Subnets.Nat0CIDR != "10.0.137.0/24" || string(origUdhcp) != rendered {
			if werr := common.AtomicWriteFile(UdhcpdConfPath, []byte(rendered), 0o644); werr != nil {
				return werr
			}
			_ = exec.CommandContext(ctx, "systemctl", "try-restart", "udhcpd.service").Run()
		}
		curOut, _ := exec.CommandContext(ctx, "ip", "-4", "-o", "addr", "show", "dev", "nat0").Output()
		hasTarget := false
		var staleCIDRs []string
		for _, f := range strings.Fields(string(curOut)) {
			if strings.Contains(f, "/") {
				if f == gwCIDR {
					hasTarget = true
				} else if strings.Contains(f, ".") {
					staleCIDRs = append(staleCIDRs, f)
				}
			}
		}
		if !hasTarget || len(staleCIDRs) > 0 {
			if out, ierr := exec.CommandContext(ctx, "ip", "addr", "replace", gwCIDR, "dev", "nat0").CombinedOutput(); ierr != nil {
				return fmt.Errorf("ip addr replace %s on nat0: %w (%s)", gwCIDR, ierr, strings.TrimSpace(string(out)))
			}
			for _, old := range staleCIDRs {
				_ = exec.CommandContext(ctx, "ip", "addr", "del", old, "dev", "nat0").Run()
			}
		}
		if st.Subnets.Nat0CIDR != "10.0.137.0/24" {
			_ = exec.CommandContext(ctx, "sh", "-c",
				fmt.Sprintf("iptables -t nat -C POSTROUTING -s %s -o pnet0 -j MASQUERADE 2>/dev/null || iptables -t nat -A POSTROUTING -s %s -o pnet0 -j MASQUERADE", maskedNet, maskedNet)).Run()
			_ = exec.CommandContext(ctx, "sh", "-c",
				fmt.Sprintf("if iptables -L PNETLAB-FWD -n >/dev/null 2>&1; then iptables -C PNETLAB-FWD -s %s -o pnet0 -j ACCEPT 2>/dev/null || iptables -A PNETLAB-FWD -s %s -o pnet0 -j ACCEPT; iptables -C PNETLAB-FWD -d %s -i pnet0 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT 2>/dev/null || iptables -A PNETLAB-FWD -d %s -i pnet0 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT; fi", maskedNet, maskedNet, maskedNet, maskedNet)).Run()
		}
	}
	_ = time.Now()
	return nil
}

// RemoveNatRulesForCIDR cleans up temporary MASQUERADE and PNETLAB-FWD iptables rules for maskedNet.
func RemoveNatRulesForCIDR(ctx context.Context, maskedNet string) {
	maskedNet = strings.TrimSpace(maskedNet)
	if maskedNet == "" {
		return
	}
	_ = exec.CommandContext(ctx, "iptables", "-t", "nat", "-D", "POSTROUTING", "-s", maskedNet, "-o", "pnet0", "-j", "MASQUERADE").Run()
	_ = exec.CommandContext(ctx, "iptables", "-D", "PNETLAB-FWD", "-s", maskedNet, "-o", "pnet0", "-j", "ACCEPT").Run()
	_ = exec.CommandContext(ctx, "iptables", "-D", "PNETLAB-FWD", "-d", maskedNet, "-i", "pnet0", "-m", "conntrack", "--ctstate", "RELATED,ESTABLISHED", "-j", "ACCEPT").Run()
}
