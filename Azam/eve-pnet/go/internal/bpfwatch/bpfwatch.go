package bpfwatch

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

const (
	MaxFilterLen    = 256
	MaxBPFInsns     = 128
	MaxActivePerLab = 8
	MinTimeoutMs    = 1000
	MaxTimeoutMs    = 300000
)

var (
	// Strictly allow safe classic-BPF expression tokens (letters, digits, spaces, parens, dot, colon, slash, dash, underscore, brackets).
	allowedExprRe = regexp.MustCompile(`^[a-zA-Z0-9 .:/_\-\[\]()=!<>]+$`)
	ifaceNameRe   = regexp.MustCompile(`^vunl[0-9]+_[0-9]+$`)
	hexColorRe    = regexp.MustCompile(`^#[0-9a-fA-F]{6}$`)
	filterIDSeq   uint64
)

// SockFilter represents Linux struct sock_filter (8 bytes).
type SockFilter struct {
	Code uint16
	Jt   uint8
	Jf   uint8
	K    uint32
}

// ActiveFilter describes a running zero-copy kernel BPF tap counter.
type ActiveFilter struct {
	ID         string    `json:"id"`
	LabID      string    `json:"lab_id"`
	Interface  string    `json:"interface"`
	LinkKey    string    `json:"link_key"`
	Expression string    `json:"expression"`
	Color      string    `json:"color"`
	Packets    uint64    `json:"packets"`
	Drops      uint64    `json:"drops"`
	ExpiresAt  time.Time `json:"expires_at"`
	handle     socketHandle
}

type socketHandle interface {
	ReadStats() (packets uint64, drops uint64, err error)
	Close() error
}

// Manager tracks active kernel cBPF sockets per lab without continuous polling threads
// (stats are read via getsockopt(PACKET_STATISTICS) only when requested by the UI).
type Manager struct {
	mu      sync.Mutex
	filters map[string]*ActiveFilter
	stopCh  chan struct{}
	once    sync.Once
}

// NewManager initializes the kernel BPF watch registry with an idle expiry reaper.
func NewManager() *Manager {
	m := &Manager{
		filters: make(map[string]*ActiveFilter),
		stopCh:  make(chan struct{}),
	}
	go m.reapLoop()
	return m
}

func (m *Manager) reapLoop() {
	ticker := time.NewTicker(15 * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-m.stopCh:
			return
		case now := <-ticker.C:
			m.mu.Lock()
			m.reapExpiredLocked(now)
			m.mu.Unlock()
		}
	}
}

// ValidateExpression checks syntax safety and disallows shell metacharacters.
func ValidateExpression(expr string) (string, error) {
	expr = strings.TrimSpace(expr)
	if expr == "" {
		return "", errors.New("BPF expression is required")
	}
	if len(expr) > MaxFilterLen {
		return "", fmt.Errorf("BPF expression exceeds %d characters", MaxFilterLen)
	}
	if strings.ContainsAny(expr, ";|&`$\\\n\r\t\"'") {
		return "", errors.New("disallowed shell metacharacter in BPF expression")
	}
	if !allowedExprRe.MatchString(expr) {
		return "", errors.New("unsupported character in BPF expression")
	}
	return expr, nil
}

// CompileClassicBPF uses `tcpdump -i lo -ddd` (or Ethernet DLT_EN10MB `-y EN10MB -ddd` with offline pcap dead compile via `-r` not needed: `tcpdump -s 262144 -y EN10MB -d`? No: `tcpdump -s 262144 -ddd -y EN10MB` fails on `-ddd` without interface; `tcpdump -i vunlX -ddd` or `pnet_bpfcompile.py`!).
// Wait: we use PNETLab's own installed `/usr/sbin/tcpdump -nn -y EN10MB -ddd` if available or `pnet_bpfcompile.py` JSON/decimal helper — calling `/usr/bin/python3 -c`? Even cleaner: `tcpdump -s 262144 -ddd -i <iface>` OR direct libpcap? On Linux with tcpdump: `tcpdump -s 262144 -ddd -i <iface> <expr>` takes ~4ms directly against the target TAP interface with zero shell (`exec.Command` argv array)!
func CompileClassicBPF(ctx context.Context, iface, expr string) ([]SockFilter, error) {
	if !ifaceNameRe.MatchString(iface) {
		return nil, errors.New("invalid TAP interface name")
	}
	cleanExpr, err := ValidateExpression(expr)
	if err != nil {
		return nil, err
	}
	// Validate tokens against tcpdump option injection (e.g., -w, -r, -z) before passing after `--`.
	tokens := strings.Fields(cleanExpr)
	for _, tok := range tokens {
		if strings.HasPrefix(tok, "-") {
			return nil, errors.New("BPF expression tokens cannot start with '-'")
		}
	}
	args := append([]string{"-s", "262144", "-nn", "-ddd", "-i", iface, "--"}, tokens...)
	cctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	cmd := exec.CommandContext(cctx, "tcpdump", args...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		return nil, fmt.Errorf("bpf compile failed: %s", strings.TrimSpace(string(out)))
	}
	return ParseTcpdumpDDD(string(out))
}

// ParseTcpdumpDDD parses `tcpdump -ddd` output (`<count>\n<code> <jt> <jf> <k>\n...`).
func ParseTcpdumpDDD(raw string) ([]SockFilter, error) {
	lines := strings.Split(strings.TrimSpace(raw), "\n")
	if len(lines) < 2 {
		return nil, errors.New("empty BPF instruction stream")
	}
	n, err := strconv.Atoi(strings.TrimSpace(lines[0]))
	if err != nil || n <= 0 || n > MaxBPFInsns {
		return nil, fmt.Errorf("BPF program length %d outside 1..%d", n, MaxBPFInsns)
	}
	if len(lines)-1 < n {
		return nil, errors.New("truncated BPF output")
	}
	insns := make([]SockFilter, 0, n)
	for i := 1; i <= n; i++ {
		fields := strings.Fields(lines[i])
		if len(fields) != 4 {
			return nil, fmt.Errorf("malformed BPF instruction line %d", i)
		}
		code, e1 := strconv.ParseUint(fields[0], 10, 16)
		jt, e2 := strconv.ParseUint(fields[1], 10, 8)
		jf, e3 := strconv.ParseUint(fields[2], 10, 8)
		k, e4 := strconv.ParseUint(fields[3], 10, 32)
		if e1 != nil || e2 != nil || e3 != nil || e4 != nil {
			return nil, fmt.Errorf("invalid integer in BPF line %d", i)
		}
		insns = append(insns, SockFilter{Code: uint16(code), Jt: uint8(jt), Jf: uint8(jf), K: uint32(k)})
	}
	return insns, nil
}

// Start attaches a zero-copy filtered AF_PACKET socket on iface for labID.
func (m *Manager) Start(ctx context.Context, labID, linkKey, iface, expr, color string, timeoutMs int) (*ActiveFilter, error) {
	if !ifaceNameRe.MatchString(iface) {
		return nil, errors.New("interface must be a valid lab TAP (vunl<pod>_<if>)")
	}
	cleanExpr, err := ValidateExpression(expr)
	if err != nil {
		return nil, err
	}
	if color == "" || !hexColorRe.MatchString(color) {
		color = "#22c55e"
	}
	if timeoutMs < MinTimeoutMs || timeoutMs > MaxTimeoutMs {
		timeoutMs = 60000
	}

	insns, err := CompileClassicBPF(ctx, iface, cleanExpr)
	if err != nil {
		return nil, err
	}

	m.mu.Lock()
	m.reapExpiredLocked(time.Now())
	labCount := 0
	for _, f := range m.filters {
		if f.LabID == labID {
			labCount++
		}
	}
	if labCount >= MaxActivePerLab {
		m.mu.Unlock()
		return nil, fmt.Errorf("limit of %d active BPF filters reached for lab", MaxActivePerLab)
	}
	m.mu.Unlock()

	h, err := openZeroCopyPacketSocket(iface, insns)
	if err != nil {
		return nil, err
	}

	var rb [4]byte
	_, _ = rand.Read(rb[:])
	idSeq := atomic.AddUint64(&filterIDSeq, 1)
	af := &ActiveFilter{
		ID:         fmt.Sprintf("bpf_%d_%d_%s", time.Now().UnixNano(), idSeq, hex.EncodeToString(rb[:])),
		LabID:      labID,
		Interface:  iface,
		LinkKey:    linkKey,
		Expression: cleanExpr,
		Color:      color,
		ExpiresAt:  time.Now().Add(time.Duration(timeoutMs) * time.Millisecond),
		handle:     h,
	}

	m.mu.Lock()
	m.reapExpiredLocked(time.Now())
	labCount = 0
	for _, f := range m.filters {
		if f.LabID == labID {
			labCount++
		}
	}
	if labCount >= MaxActivePerLab {
		m.mu.Unlock()
		_ = h.Close()
		return nil, fmt.Errorf("limit of %d active BPF filters reached for lab", MaxActivePerLab)
	}
	m.filters[af.ID] = af
	retCopy := *af
	retCopy.handle = nil
	m.mu.Unlock()
	return &retCopy, nil
}

// PollLab reads zero-copy kernel counters (16 bytes via getsockopt PACKET_STATISTICS)
// for all non-expired filters in labID and closes expired sockets automatically.
func (m *Manager) PollLab(labID string) []*ActiveFilter {
	m.mu.Lock()
	defer m.mu.Unlock()
	now := time.Now()
	m.reapExpiredLocked(now)

	out := make([]*ActiveFilter, 0)
	for _, f := range m.filters {
		if f.LabID != labID {
			continue
		}
		if pkts, drops, err := f.handle.ReadStats(); err == nil {
			f.Packets += pkts
			f.Drops += drops
		}
		copyItem := *f
		copyItem.handle = nil
		out = append(out, &copyItem)
	}
	return out
}

// Stop closes and removes a single BPF filter or all filters for labID if id == "".
func (m *Manager) Stop(labID, id string) int {
	m.mu.Lock()
	defer m.mu.Unlock()
	closed := 0
	for k, f := range m.filters {
		if f.LabID == labID && (id == "" || k == id) {
			_ = f.handle.Close()
			delete(m.filters, k)
			closed++
		}
	}
	return closed
}

// CloseAll shuts down every open BPF socket cleanly on daemon stop.
func (m *Manager) CloseAll() {
	if m.stopCh != nil {
		m.once.Do(func() { close(m.stopCh) })
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	for k, f := range m.filters {
		_ = f.handle.Close()
		delete(m.filters, k)
	}
}

func (m *Manager) reapExpiredLocked(now time.Time) {
	for k, f := range m.filters {
		if now.After(f.ExpiresAt) {
			_ = f.handle.Close()
			delete(m.filters, k)
		}
	}
}
