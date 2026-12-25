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
	InterfacesPath      = "/etc/network/interfaces"
	IPv6DropInPath      = "/etc/network/interfaces.d/90-eve-pnet-ipv6"
	IPv6SysctlPath      = "/etc/sysctl.d/98-eve-pnet-ipv6.conf"
	DefaultNetStatePath = common.DataRoot + "/network-state.json"
)

// SubnetsConfig holds customizable internal PNETLab infrastructure subnets (GAP-06).
type SubnetsConfig struct {
	Nat0CIDR      string   `json:"nat0_cidr"`   // e.g. "10.0.137.0/24" (gateway .254)
	Nat0DNS       string   `json:"nat0_dns"`    // e.g. "8.8.8.8"
	Docker0BIP    string   `json:"docker0_bip"` // e.g. "172.17.0.1/16"
	DockerPool    string   `json:"docker_pool"` // e.g. "10.177.0.0/16"
	Wg0CIDR       string   `json:"wg0_cidr"`    // e.g. "10.250.250.0/24"
	SatelliteIPs  []string `json:"satellite_ips,omitempty"`
}

// IPv6Config holds pnet0 dual-stack management settings (GAP-07).
type IPv6Config struct {
	Mode       string `json:"mode"` // "disabled" | "slaac" | "dhcpv6" | "static"
	Address    string `json:"address,omitempty"` // CIDR e.g. "2001:db8::10/64"
	Gateway    string `json:"gateway,omitempty"`
	DNS        string `json:"dns,omitempty"`
	UpdatedAt  string `json:"updated_at,omitempty"`
}

// NetworkState is persisted on disk so boot/docker reconciliation restores user config safely.
type NetworkState struct {
	Subnets SubnetsConfig `json:"subnets"`
	IPv6    IPv6Config    `json:"ipv6"`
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
				Nat0CIDR:   "10.0.137.0/24",
				Nat0DNS:    "8.8.8.8",
				Docker0BIP: "172.17.0.1/16",
				DockerPool: "10.177.0.0/16",
				Wg0CIDR:    "10.250.250.0/24",
			},
			IPv6: IPv6Config{Mode: "disabled"},
		}
	}
	if st.Subnets.Nat0CIDR == "" {
		st.Subnets.Nat0CIDR = "10.0.137.0/24"
	}
	if st.IPv6.Mode == "" {
		st.IPv6.Mode = "disabled"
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

// MergeDockerDaemonJSON safely merges bip and default-address-pools into daemon.json
// without clobbering Azam-Patches log-driver ("local"), storage-driver ("overlay2"), or live-restore.
func MergeDockerDaemonJSON(path, bipCIDR, poolBaseCIDR string) error {
	if path == "" {
		path = DaemonJSONPath
	}
	doc := make(map[string]any)
	if b, err := os.ReadFile(path); err == nil && len(b) > 0 {
		if err := json.Unmarshal(b, &doc); err != nil {
			return fmt.Errorf("parse %s: %w", path, err)
		}
	}
	if bipCIDR != "" {
		p, err := netip.ParsePrefix(strings.TrimSpace(bipCIDR))
		if err != nil || !p.Addr().Is4() {
			return fmt.Errorf("invalid IPv4 docker0 bip '%s'", bipCIDR)
		}
		// If user passed network address (e.g. 172.18.0.0/16), automatically promote .1 gateway for Docker bip.
		addr := p.Addr()
		netAddr := p.Masked().Addr()
		if addr == netAddr {
			raw := netAddr.As4()
			raw[3] = 1
			addr = netip.AddrFrom4(raw)
		}
		doc["bip"] = fmt.Sprintf("%s/%d", addr.String(), p.Bits())
	}
	if poolBaseCIDR != "" {
		pp, err := netip.ParsePrefix(strings.TrimSpace(poolBaseCIDR))
		if err != nil || !pp.Addr().Is4() || pp.Bits() > 22 {
			return fmt.Errorf("invalid docker address-pool base '%s' (must be IPv4 prefix <= /22)", poolBaseCIDR)
		}
		doc["default-address-pools"] = []map[string]any{
			{"base": pp.Masked().String(), "size": 24},
		}
	}
	return common.AtomicWriteJSON(path, doc, 0o644)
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

// RenderIPv6DropIn generates /etc/network/interfaces.d/90-eve-pnet-ipv6 safely WITHOUT
// touching /etc/network/interfaces pnet0 IPv4 stanza (so pnetlab-netcfg.sh single-stanza check never fails).
func RenderIPv6DropIn(cfg IPv6Config) (string, string, error) {
	mode := strings.ToLower(strings.TrimSpace(cfg.Mode))
	if mode == "" {
		mode = "disabled"
	}
	var stanza strings.Builder
	var sysctl strings.Builder

	stanza.WriteString("# Managed by eve-pnet (GAP-07). Placed in interfaces.d to preserve pnetlab-netcfg compatibility.\n")
	sysctl.WriteString("# Managed by eve-pnet (GAP-07). Never modifies zz-pnetlab-qemu.conf.\n")

	switch mode {
	case "disabled":
		sysctl.WriteString("net.ipv6.conf.all.disable_ipv6 = 1\n")
		sysctl.WriteString("net.ipv6.conf.default.disable_ipv6 = 1\n")
		return stanza.String(), sysctl.String(), nil
	case "slaac":
		stanza.WriteString("iface pnet0 inet6 auto\n    accept_ra 1\n")
		sysctl.WriteString("net.ipv6.conf.all.disable_ipv6 = 0\n")
		sysctl.WriteString("net.ipv6.conf.default.disable_ipv6 = 0\n")
		sysctl.WriteString("net.ipv6.conf.pnet0.accept_ra = 2\n")
		return stanza.String(), sysctl.String(), nil
	case "dhcpv6":
		stanza.WriteString("iface pnet0 inet6 dhcp\n")
		sysctl.WriteString("net.ipv6.conf.all.disable_ipv6 = 0\n")
		sysctl.WriteString("net.ipv6.conf.default.disable_ipv6 = 0\n")
		return stanza.String(), sysctl.String(), nil
	case "static":
		pfx, err := netip.ParsePrefix(strings.TrimSpace(cfg.Address))
		if err != nil || !pfx.Addr().Is6() {
			return "", "", fmt.Errorf("invalid IPv6 CIDR address '%s'", cfg.Address)
		}
		stanza.WriteString("iface pnet0 inet6 static\n")
		stanza.WriteString(fmt.Sprintf("    address %s/%d\n", pfx.Addr().String(), pfx.Bits()))
		if strings.TrimSpace(cfg.Gateway) != "" {
			gw, err := netip.ParseAddr(strings.TrimSpace(cfg.Gateway))
			if err != nil || !gw.Is6() {
				return "", "", fmt.Errorf("invalid IPv6 gateway '%s'", cfg.Gateway)
			}
			stanza.WriteString(fmt.Sprintf("    gateway %s\n", gw.String()))
		}
		if strings.TrimSpace(cfg.DNS) != "" {
			stanza.WriteString(fmt.Sprintf("    dns-nameservers %s\n", strings.TrimSpace(cfg.DNS)))
		}
		sysctl.WriteString("net.ipv6.conf.all.disable_ipv6 = 0\n")
		sysctl.WriteString("net.ipv6.conf.default.disable_ipv6 = 0\n")
		return stanza.String(), sysctl.String(), nil
	default:
		return "", "", fmt.Errorf("unsupported IPv6 mode '%s'", mode)
	}
}

// LiveIPv6Status inspects live pnet0 IPv6 addresses from the kernel for UI mismatch banners.
func LiveIPv6Status(ctx context.Context) map[string]any {
	out, _ := exec.CommandContext(ctx, "ip", "-6", "-o", "addr", "show", "dev", "pnet0").Output()
	var global []string
	var linkLocal []string
	for _, ln := range strings.Split(string(out), "\n") {
		fields := strings.Fields(ln)
		for i := 0; i < len(fields)-1; i++ {
			if fields[i] == "inet6" {
				addr := fields[i+1]
				if strings.HasPrefix(addr, "fe80:") {
					linkLocal = append(linkLocal, addr)
				} else {
					global = append(global, addr)
				}
			}
		}
	}
	return map[string]any{
		"global":     global,
		"link_local": linkLocal,
		"state":      LoadState(""),
	}
}

// EnsureInterfacesIncludesD verifies `/etc/network/interfaces` includes `/etc/network/interfaces.d/*`
// without adding any `iface pnet0` stanza to the main file.
func EnsureInterfacesIncludesD(interfacesPath string) error {
	if interfacesPath == "" {
		interfacesPath = InterfacesPath
	}
	b, err := os.ReadFile(interfacesPath)
	if err != nil {
		return err
	}
	txt := string(b)
	if strings.Contains(txt, "/etc/network/interfaces.d") {
		return nil
	}
	updated := strings.TrimRight(txt, "\n") + "\n\nsource /etc/network/interfaces.d/*\n"
	return common.AtomicWriteFile(interfacesPath, []byte(updated), 0o644)
}

// ArmDeadManRevert schedules a 60s transient systemd timer that automatically runs
// rollbackCmd if the browser does not confirm connectivity within 60 seconds.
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

// ReconcileNatAndIPv6 re-applies persisted custom nat0 / pnet0 IPv6 rules cleanly after
// pnetlab-ovfstartup.service or docker.service Restart / pnet-fwd-reconcile.sh.
func ReconcileNatAndIPv6(ctx context.Context, statePath string) error {
	st := LoadState(statePath)

	// Re-assert IPv6 sysctl after ovfstartup.sh (which may have forced disable_ipv6=1).
	if st.IPv6.Mode != "" && st.IPv6.Mode != "disabled" {
		_ = exec.CommandContext(ctx, "sysctl", "-p", IPv6SysctlPath).Run()
		if st.IPv6.Mode == "static" && st.IPv6.Address != "" {
			if pfx, perr := netip.ParsePrefix(strings.TrimSpace(st.IPv6.Address)); perr == nil && pfx.Addr().Is6() {
				_ = exec.CommandContext(ctx, "ip", "-6", "addr", "replace", pfx.String(), "dev", "pnet0").Run()
				if strings.TrimSpace(st.IPv6.Gateway) != "" {
					_ = exec.CommandContext(ctx, "ip", "-6", "route", "replace", "default", "via", strings.TrimSpace(st.IPv6.Gateway), "dev", "pnet0").Run()
				}
			}
		} else if _, err := os.Stat(IPv6DropInPath); err == nil {
			_ = exec.CommandContext(ctx, "sysctl", "-w", "net.ipv6.conf.pnet0.accept_ra=2").Run()
		}
	}

	// Re-assert nat0 subnet & MASQUERADE/PNETLAB-FWD rules when configured or reverting to stock.
	if st.Subnets.Nat0CIDR != "" {
		origUdhcp, _ := os.ReadFile(UdhcpdConfPath)
		rendered, gwCIDR, maskedNet, err := RenderUdhcpdConf(string(origUdhcp), st.Subnets.Nat0CIDR, st.Subnets.Nat0DNS)
		if err == nil {
			if st.Subnets.Nat0CIDR != "10.0.137.0/24" || string(origUdhcp) != rendered {
				_ = common.AtomicWriteFile(UdhcpdConfPath, []byte(rendered), 0o644)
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
				_ = exec.CommandContext(ctx, "ip", "addr", "replace", gwCIDR, "dev", "nat0").Run()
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
