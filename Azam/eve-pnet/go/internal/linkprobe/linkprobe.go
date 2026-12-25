package linkprobe

import (
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/dockerext"
)

const (
	MaxConcurrentProbes = 2
	DefaultProbeTimeout = 600 * time.Millisecond
	HeaderBufSize       = 2048
)

var (
	ifaceRe   = regexp.MustCompile(`^vunl[0-9]+_[0-9]+$`)
	nodeKeyRe = regexp.MustCompile(`^[A-Za-z0-9._-]{1,96}$`)
)

// ProbeResult describes runtime link metrics & discovered endpoint IPs for one TAP or Docker link.
type ProbeResult struct {
	Interface  string `json:"interface"`
	MTU        int    `json:"mtu,omitempty"`
	Carrier    *bool  `json:"carrier,omitempty"`
	LocalIP    string `json:"local_ip,omitempty"`
	PeerIP     string `json:"peer_ip,omitempty"`
	LocalMAC   string `json:"local_mac,omitempty"`
	PeerMAC    string `json:"peer_mac,omitempty"`
	PeerSystem string `json:"peer_system,omitempty"`
	Source     string `json:"source,omitempty"`
	SatIP      string `json:"sat_ip,omitempty"`
}

// FrameInfo represents parsed addressing extracted from one captured Ethernet header.
type FrameInfo struct {
	SrcMAC     string
	DstMAC     string
	SrcIP      string
	DstIP      string
	PeerSystem string
	Kind       string // "arp" | "packet" | "lldp"
}

// Manager caps concurrent raw packet probes and reuses small 2 KB header buffers.
type Manager struct {
	sem  chan struct{}
	pool sync.Pool
}

// NewManager initializes the bounded linkprobe coordinator.
func NewManager() *Manager {
	return &Manager{
		sem: make(chan struct{}, MaxConcurrentProbes),
		pool: sync.Pool{
			New: func() any {
				return make([]byte, HeaderBufSize)
			},
		},
	}
}

// AcquireSlot reserves one probe slot (max 2 concurrent) while honoring ctx cancellation.
func (m *Manager) AcquireSlot(ctx context.Context) error {
	select {
	case m.sem <- struct{}{}:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}

// ReleaseSlot frees a previously acquired probe slot.
func (m *Manager) ReleaseSlot() {
	select {
	case <-m.sem:
	default:
	}
}

// ValidateIface strictly permits PNETLab TAP names (`vunl<session>_<if>`).
func ValidateIface(raw string) (string, error) {
	v := strings.TrimSpace(raw)
	if !ifaceRe.MatchString(v) {
		return "", errors.New("invalid interface name (expected vunl<session>_<idx>)")
	}
	return v, nil
}

// ValidateSatIP validates an optional satellite host IP address.
func ValidateSatIP(raw string) (string, error) {
	v := strings.TrimSpace(raw)
	if v == "" {
		return "", nil
	}
	addr, err := netip.ParseAddr(v)
	if err != nil || !addr.IsValid() || addr.IsUnspecified() {
		return "", errors.New("invalid satellite IP address")
	}
	return addr.String(), nil
}

// ValidateDockerKey validates an optional container identifier/prefix for Docker node lookup.
func ValidateDockerKey(raw string) (string, error) {
	v := strings.TrimSpace(raw)
	if v == "" {
		return "", nil
	}
	if !nodeKeyRe.MatchString(v) || strings.Contains(v, "..") {
		return "", errors.New("invalid docker key")
	}
	return v, nil
}

// NormalizeMAC normalizes a MAC address string to lowercase aa:bb:cc:dd:ee:ff.
func NormalizeMAC(raw string) string {
	hw, err := net.ParseMAC(strings.TrimSpace(raw))
	if err != nil || len(hw) < 6 {
		return ""
	}
	return fmt.Sprintf("%02x:%02x:%02x:%02x:%02x:%02x", hw[0], hw[1], hw[2], hw[3], hw[4], hw[5])
}

// IsUsableIP reports whether ip is a routable/lab unicast IP (rejects 0.0.0.0, APIPA 169.254/16, fe80::, loopback, multicast).
func IsUsableIP(ip net.IP) bool {
	if ip == nil {
		return false
	}
	if v4 := ip.To4(); v4 != nil {
		if v4.IsUnspecified() || v4.IsLoopback() || v4.IsMulticast() || v4.IsLinkLocalUnicast() || v4.IsLinkLocalMulticast() {
			return false
		}
		if v4[0] == 255 && v4[1] == 255 && v4[2] == 255 && v4[3] == 255 {
			return false
		}
		return true
	}
	if ip.IsUnspecified() || ip.IsLoopback() || ip.IsMulticast() || ip.IsLinkLocalUnicast() || ip.IsLinkLocalMulticast() {
		return false
	}
	return true
}

// ParseEthernetFrame decodes Ethernet II (with optional 802.1Q/QinQ tags) ARP, IPv4, or LLDP frames.
func ParseEthernetFrame(pkt []byte) (FrameInfo, bool) {
	var out FrameInfo
	if len(pkt) < 14 {
		return out, false
	}
	out.DstMAC = fmt.Sprintf("%02x:%02x:%02x:%02x:%02x:%02x", pkt[0], pkt[1], pkt[2], pkt[3], pkt[4], pkt[5])
	out.SrcMAC = fmt.Sprintf("%02x:%02x:%02x:%02x:%02x:%02x", pkt[6], pkt[7], pkt[8], pkt[9], pkt[10], pkt[11])

	ethType := binary.BigEndian.Uint16(pkt[12:14])
	off := 14
	for (ethType == 0x8100 || ethType == 0x88a8) && len(pkt) >= off+4 {
		ethType = binary.BigEndian.Uint16(pkt[off+2 : off+4])
		off += 4
	}
	payload := pkt[off:]

	switch ethType {
	case 0x0806: // ARP
		if len(payload) < 28 {
			return out, false
		}
		if binary.BigEndian.Uint16(payload[0:2]) != 1 || binary.BigEndian.Uint16(payload[2:4]) != 0x0800 {
			return out, false
		}
		sip := net.IPv4(payload[14], payload[15], payload[16], payload[17])
		tip := net.IPv4(payload[24], payload[25], payload[26], payload[27])
		if IsUsableIP(sip) {
			out.SrcIP = sip.String()
		}
		if IsUsableIP(tip) {
			out.DstIP = tip.String()
		}
		if out.SrcIP == "" && out.DstIP == "" {
			return out, false
		}
		out.Kind = "arp"
		return out, true

	case 0x0800: // IPv4
		if len(payload) < 20 || (payload[0]>>4) != 4 {
			return out, false
		}
		sip := net.IPv4(payload[12], payload[13], payload[14], payload[15])
		dip := net.IPv4(payload[16], payload[17], payload[18], payload[19])
		if IsUsableIP(sip) {
			out.SrcIP = sip.String()
		}
		if IsUsableIP(dip) {
			out.DstIP = dip.String()
		}
		if out.SrcIP == "" {
			return out, false
		}
		out.Kind = "packet"
		return out, true

	case 0x88cc: // LLDP
		if parseLLDP(payload, &out) {
			out.Kind = "lldp"
			return out, true
		}
	}
	return out, false
}

func parseLLDP(payload []byte, out *FrameInfo) bool {
	i := 0
	for i+2 <= len(payload) {
		hdr := binary.BigEndian.Uint16(payload[i : i+2])
		tlvType := hdr >> 9
		tlvLen := int(hdr & 0x01ff)
		i += 2
		if tlvType == 0 {
			break
		}
		if i+tlvLen > len(payload) {
			break
		}
		val := payload[i : i+tlvLen]
		i += tlvLen

		switch tlvType {
		case 5: // System Name
			name := strings.TrimSpace(string(val))
			if name != "" {
				out.PeerSystem = name
			}
		case 8: // Management Address
			if len(val) >= 6 {
				alen := int(val[0])
				if alen >= 5 && 1+alen <= len(val) {
					sub := val[1]
					addr := val[2 : 1+alen]
					if sub == 1 && len(addr) == 4 {
						ip := net.IPv4(addr[0], addr[1], addr[2], addr[3])
						if IsUsableIP(ip) {
							out.SrcIP = ip.String()
						}
					} else if sub == 2 && len(addr) == 16 {
						ip := net.IP(addr)
						if IsUsableIP(ip) {
							out.SrcIP = ip.String()
						}
					}
				}
			}
		}
	}
	return out.PeerSystem != "" || out.SrcIP != ""
}

// ParseARPTable returns the first usable IPv4 & MAC learned on wantIface from /proc/net/arp content.
func ParseARPTable(raw, wantIface string) (ipOut, macOut string) {
	lines := strings.Split(raw, "\n")
	for _, ln := range lines[1:] {
		fields := strings.Fields(ln)
		if len(fields) < 6 {
			continue
		}
		if fields[5] != wantIface {
			continue
		}
		if fields[2] == "0x0" {
			continue
		}
		ip := net.ParseIP(fields[0])
		mac := NormalizeMAC(fields[3])
		if !IsUsableIP(ip) || mac == "" || mac == "00:00:00:00:00:00" {
			continue
		}
		return ip.String(), mac
	}
	return "", ""
}

// ParseSysfsInt parses positive integer sysfs values such as MTU.
func ParseSysfsInt(raw string) int {
	v, err := strconv.Atoi(strings.TrimSpace(raw))
	if err != nil || v <= 0 {
		return 0
	}
	return v
}

// ParseSysfsCarrier parses /sys/class/net/<iface>/carrier ("0" or "1").
func ParseSysfsCarrier(raw string) *bool {
	s := strings.TrimSpace(raw)
	if s == "1" {
		b := true
		return &b
	}
	if s == "0" {
		b := false
		return &b
	}
	return nil
}

// AttributeFrame maps a captured frame's addresses onto local vs peer fields using localMAC when provided.
func AttributeFrame(fi FrameInfo, localMAC string, res *ProbeResult) {
	normLocal := NormalizeMAC(localMAC)
	res.LocalMAC = normLocal

	if fi.Kind == "lldp" {
		if fi.PeerSystem != "" {
			res.PeerSystem = fi.PeerSystem
		}
		if fi.SrcMAC != "" && fi.SrcMAC != normLocal {
			res.PeerMAC = fi.SrcMAC
		}
		if fi.SrcIP != "" && res.PeerIP == "" {
			res.PeerIP = fi.SrcIP
		}
		if res.Source == "" {
			res.Source = "lldp"
		}
		return
	}

	if normLocal != "" {
		if fi.SrcMAC == normLocal {
			if fi.SrcIP != "" && res.LocalIP == "" {
				res.LocalIP = fi.SrcIP
			}
			if fi.DstIP != "" && res.PeerIP == "" && fi.DstIP != fi.SrcIP {
				res.PeerIP = fi.DstIP
			}
			if fi.DstMAC != "" && fi.DstMAC != "ff:ff:ff:ff:ff:ff" && fi.DstMAC != normLocal {
				res.PeerMAC = fi.DstMAC
			}
		} else {
			if fi.SrcIP != "" && res.PeerIP == "" {
				res.PeerIP = fi.SrcIP
			}
			if fi.SrcMAC != "" {
				res.PeerMAC = fi.SrcMAC
			}
			if fi.DstIP != "" && res.LocalIP == "" && fi.DstIP != fi.SrcIP {
				res.LocalIP = fi.DstIP
			}
		}
	} else {
		// Without localMAC we cannot determine frame direction; expose the sender only as peer_ip
		// so link-hover.js renders "peer <ip>" instead of misattributing a peer IP as local_ip.
		if fi.SrcIP != "" && res.PeerIP == "" {
			res.PeerIP = fi.SrcIP
		}
		if fi.SrcMAC != "" && fi.SrcMAC != "ff:ff:ff:ff:ff:ff" && res.PeerMAC == "" {
			res.PeerMAC = fi.SrcMAC
		}
	}
	res.Source = fi.Kind
}

// ProbeLocal gathers sysfs MTU/carrier, kernel ARP, and (when needed) a short bounded AF_PACKET peek.
func (m *Manager) ProbeLocal(ctx context.Context, iface, localMAC string, forceRaw bool) (ProbeResult, error) {
	cleanIf, err := ValidateIface(iface)
	if err != nil {
		return ProbeResult{}, err
	}
	res := ProbeResult{Interface: cleanIf, LocalMAC: NormalizeMAC(localMAC)}

	mtu, carrier, arpIP, arpMAC := readHostState(cleanIf)
	res.MTU = mtu
	res.Carrier = carrier
	if arpIP != "" && !forceRaw {
		res.PeerIP = arpIP
		res.PeerMAC = arpMAC
		res.Source = "arp"
		return res, nil
	}

	// Skip raw packet capture when kernel TAP explicitly reports no carrier (powered off / link down).
	if carrier != nil && !*carrier {
		res.Source = "sysfs"
		return res, nil
	}

	probeCtx, cancel := context.WithTimeout(ctx, DefaultProbeTimeout)
	defer cancel()
	if err := m.AcquireSlot(probeCtx); err != nil {
		if res.Source == "" {
			res.Source = "sysfs"
		}
		return res, nil
	}
	defer m.ReleaseSlot()

	buf := m.pool.Get().([]byte)
	defer m.pool.Put(buf)

	frames, perr := probeRawFrames(probeCtx, cleanIf, buf)
	if perr == nil {
		for _, fi := range frames {
			AttributeFrame(fi, res.LocalMAC, &res)
		}
	}
	if res.Source == "" && (res.MTU > 0 || res.Carrier != nil) {
		res.Source = "sysfs"
	}
	return res, nil
}

// InspectDocker queries /var/run/docker.sock for container interface IPs matching containerKey & ifIdx.
func InspectDocker(ctx context.Context, cli *dockerext.Client, containerKey string, ifIdx int) (ProbeResult, bool) {
	var res ProbeResult
	if cli == nil || containerKey == "" {
		return res, false
	}
	ctrs, err := cli.ListContainers(ctx)
	if err != nil {
		return res, false
	}
	wantIf := fmt.Sprintf("eth%d", ifIdx)
	for _, c := range ctrs {
		id, _ := c["Id"].(string)
		names, _ := c["Names"].([]any)
		matched := strings.HasPrefix(id, containerKey)
		if !matched {
			for _, n := range names {
				s, _ := n.(string)
				s = strings.TrimPrefix(s, "/")
				if s == containerKey {
					matched = true
					break
				}
			}
		}
		if !matched {
			continue
		}
		ns, _ := c["NetworkSettings"].(map[string]any)
		nets, _ := ns["Networks"].(map[string]any)
		for netName, rawCfg := range nets {
			cfg, _ := rawCfg.(map[string]any)
			ipStr, _ := cfg["IPAddress"].(string)
			plen, _ := cfg["IPPrefixLen"].(float64)
			mac, _ := cfg["MacAddress"].(string)
			if ip := net.ParseIP(ipStr); IsUsableIP(ip) {
				if int(plen) > 0 {
					res.LocalIP = fmt.Sprintf("%s/%d", ip.String(), int(plen))
				} else {
					res.LocalIP = ip.String()
				}
				res.LocalMAC = NormalizeMAC(mac)
				res.Interface = wantIf + " (" + netName + ")"
				res.Source = "docker"
				return res, true
			}
		}
	}
	return res, false
}
