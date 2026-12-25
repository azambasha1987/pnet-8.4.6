package firstmac

import (
	"crypto/rand"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/common"
)

var (
	macHexRe   = regexp.MustCompile(`^[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}$`)
	netdevIDRe = regexp.MustCompile(`netdev=net([0-9]+)`)
	macPropRe  = regexp.MustCompile(`mac=([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}`)
)

// VendorOUIs maps human-readable network vendor presets to IEEE 24-bit OUIs.
var VendorOUIs = map[string][3]byte{
	"cisco":    {0x00, 0x0C, 0x29},
	"cisco-nx": {0x00, 0x2A, 0x6A},
	"paloalto": {0x00, 0x1B, 0x17},
	"f5":       {0x00, 0x01, 0xD7},
	"fortinet": {0x00, 0x09, 0x0F},
	"juniper":  {0x00, 0x05, 0x85},
	"vmware":   {0x00, 0x50, 0x56},
	"eve-laa":  {0x02, 0x50, 0x00}, // Locally administered unicast
}

// NodeMACs holds pinned interface MACs keyed by interface index ("0" -> eth0, "1" -> eth1...).
type NodeMACs struct {
	FirstMAC   string            `json:"first_mac,omitempty"` // backward-compatible eth0 alias
	Interfaces map[string]string `json:"interfaces,omitempty"`
	UpdatedAt  string            `json:"updated_at,omitempty"`
}

// LabMACFile stores pinned MACs for a single lab UUID outside .unl XML
// (safe from pnet-sanitize-labs.py XML rewrites).
type LabMACFile struct {
	LabID string              `json:"lab_id"`
	Nodes map[string]NodeMACs `json:"nodes"`
}

// Store manages per-lab custom MAC assignments.
type Store struct {
	baseDir string
	mu      sync.Mutex
}

// NewStore creates a MAC override store backed by baseDir.
func NewStore(baseDir string) *Store {
	if baseDir == "" {
		baseDir = filepath.Join(common.DataRoot, "first-mac")
	}
	return &Store{baseDir: baseDir}
}

// NormalizeAndValidateMAC validates IEEE 802.3 syntax and enforces unicast bit (octet0 & 1 == 0)
// and rejects all-zero / broadcast addresses.
func NormalizeAndValidateMAC(raw string) (string, error) {
	cleaned := strings.ToLower(strings.TrimSpace(raw))
	cleaned = strings.ReplaceAll(cleaned, "-", ":")
	if len(cleaned) == 14 && cleaned[4] == '.' && cleaned[9] == '.' {
		// Accept Cisco xxxx.xxxx.xxxx notation gracefully.
		hexOnly := strings.ReplaceAll(cleaned, ".", "")
		cleaned = fmt.Sprintf("%s:%s:%s:%s:%s:%s", hexOnly[0:2], hexOnly[2:4], hexOnly[4:6], hexOnly[6:8], hexOnly[8:10], hexOnly[10:12])
	}
	if !macHexRe.MatchString(cleaned) {
		return "", errors.New("invalid MAC format (expected xx:xx:xx:xx:xx:xx)")
	}
	if cleaned == "00:00:00:00:00:00" || cleaned == "ff:ff:ff:ff:ff:ff" {
		return "", errors.New("reserved all-zero or broadcast MAC rejected")
	}
	b0, err := strconv.ParseUint(cleaned[0:2], 16, 8)
	if err != nil {
		return "", err
	}
	if (b0 & 1) != 0 {
		return "", errors.New("multicast MAC address rejected (LSB of first octet must be 0)")
	}
	return cleaned, nil
}

// GenerateVendorMAC creates a valid unicast IEEE MAC using a preset vendor OUI (or locally administered).
func GenerateVendorMAC(vendor string) string {
	oui, ok := VendorOUIs[strings.ToLower(strings.TrimSpace(vendor))]
	if !ok {
		oui = VendorOUIs["eve-laa"]
	}
	var tail [3]byte
	_, _ = rand.Read(tail[:])
	// Force unicast bit 0 clear.
	oui[0] &^= 1
	return fmt.Sprintf("%02x:%02x:%02x:%02x:%02x:%02x", oui[0], oui[1], oui[2], tail[0], tail[1], tail[2])
}

func (s *Store) filePath(labID string) (string, error) {
	if !common.ValidUUID(labID) {
		return "", errors.New("invalid lab UUID")
	}
	return common.SafeJoin(s.baseDir, strings.ToLower(strings.TrimSpace(labID))+".json")
}

// HasLab performs a cheap stat check to see if labID has custom pinned MACs configured.
func (s *Store) HasLab(labID string) bool {
	fp, err := s.filePath(labID)
	if err != nil {
		return false
	}
	_, err = os.Stat(fp)
	return err == nil
}

// GetLab reads all pinned node MACs for labID.
func (s *Store) GetLab(labID string) (LabMACFile, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	fp, err := s.filePath(labID)
	if err != nil {
		return LabMACFile{}, err
	}
	var doc LabMACFile
	if err := common.ReadJSONFile(fp, &doc); err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return LabMACFile{LabID: labID, Nodes: make(map[string]NodeMACs)}, nil
		}
		return LabMACFile{}, err
	}
	if doc.Nodes == nil {
		doc.Nodes = make(map[string]NodeMACs)
	}
	return doc, nil
}

// SetNode updates or clears custom NIC MACs for one node in a lab.
func (s *Store) SetNode(labID, nodeID, firstMAC string, extra map[string]string) (LabMACFile, error) {
	if !common.ValidNodeID(nodeID) {
		return LabMACFile{}, errors.New("invalid node id")
	}
	ifaces := make(map[string]string)
	if strings.TrimSpace(firstMAC) != "" {
		norm, err := NormalizeAndValidateMAC(firstMAC)
		if err != nil {
			return LabMACFile{}, fmt.Errorf("eth0: %w", err)
		}
		firstMAC = norm
		ifaces["0"] = norm
	}
	for k, v := range extra {
		idx := strings.TrimPrefix(strings.TrimSpace(strings.ToLower(k)), "eth")
		nIdx, err := strconv.Atoi(idx)
		if err != nil || nIdx < 0 || nIdx > 64 {
			return LabMACFile{}, fmt.Errorf("invalid interface index '%s'", k)
		}
		if strings.TrimSpace(v) == "" {
			continue
		}
		norm, err := NormalizeAndValidateMAC(v)
		if err != nil {
			return LabMACFile{}, fmt.Errorf("eth%d: %w", nIdx, err)
		}
		key := strconv.Itoa(nIdx)
		ifaces[key] = norm
		if key == "0" {
			firstMAC = norm
		}
	}

	s.mu.Lock()
	defer s.mu.Unlock()
	fp, err := s.filePath(labID)
	if err != nil {
		return LabMACFile{}, err
	}
	var doc LabMACFile
	if err := common.ReadJSONFile(fp, &doc); err != nil {
		if !errors.Is(err, os.ErrNotExist) {
			return LabMACFile{}, err
		}
		doc = LabMACFile{LabID: labID, Nodes: make(map[string]NodeMACs)}
	}
	if doc.Nodes == nil {
		doc.Nodes = make(map[string]NodeMACs)
	}
	if len(ifaces) == 0 {
		delete(doc.Nodes, nodeID)
	} else {
		doc.Nodes[nodeID] = NodeMACs{
			FirstMAC:   firstMAC,
			Interfaces: ifaces,
			UpdatedAt:  time.Now().UTC().Format(time.RFC3339),
		}
	}
	if err := common.AtomicWriteJSON(fp, doc, 0o644); err != nil {
		return LabMACFile{}, err
	}
	return doc, nil
}

// WriteSessionMap writes a world-readable (0644) by-session/<labSessionID>.json file
// keyed by node_session_id and node UUID so QEMU processes running as unprivileged `unl<ns>`
// UIDs on Master or Satellites can resolve pinned MACs cleanly without reading pnetlab.db.
func (s *Store) WriteSessionMap(labSessionID string, entries map[string]NodeMACs) error {
	labSessionID = strings.TrimSpace(labSessionID)
	if labSessionID == "" || !common.ValidSafeName(labSessionID) {
		return errors.New("invalid lab_session_id")
	}
	fp, err := common.SafeJoin(s.baseDir, "by-session", labSessionID+".json")
	if err != nil {
		return err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	_ = os.MkdirAll(filepath.Dir(fp), 0o755)
	_ = os.MkdirAll(s.baseDir, 0o755)
	return common.AtomicWriteJSON(fp, map[string]any{
		"lab_session": labSessionID,
		"nodes":       entries,
	}, 0o644)
}

// RewriteQEMUArgs updates matching -device ...,netdev=net<idx>,mac=<old> arguments
// using pinned MACs while keeping virtio-net-pci/e1000/vmxnet3 and vhost/mq flags intact.
func RewriteQEMUArgs(args []string, macs NodeMACs) []string {
	out := make([]string, len(args))
	copy(out, args)
	if len(macs.Interfaces) == 0 && macs.FirstMAC == "" {
		return out
	}
	resolved := make(map[string]string, len(macs.Interfaces)+1)
	for k, v := range macs.Interfaces {
		resolved[k] = v
	}
	if macs.FirstMAC != "" {
		if _, ok := resolved["0"]; !ok {
			resolved["0"] = macs.FirstMAC
		}
	}

	for i := 0; i < len(out)-1; i++ {
		if out[i] != "-device" {
			continue
		}
		devArg := out[i+1]
		m := netdevIDRe.FindStringSubmatch(devArg)
		if len(m) != 2 {
			continue
		}
		targetMAC, ok := resolved[m[1]]
		if !ok || targetMAC == "" {
			continue
		}
		if macPropRe.MatchString(devArg) {
			out[i+1] = macPropRe.ReplaceAllString(devArg, "mac="+targetMAC)
		} else {
			out[i+1] = devArg + ",mac=" + targetMAC
		}
	}
	return out
}
