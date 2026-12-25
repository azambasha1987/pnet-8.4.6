package configsets

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/auth"
	"eve-pnet/internal/common"
)

// Manifest tracks named config sets and per-node selections for a lab UUID.
type Manifest struct {
	ActiveSet           string            `json:"active_set"`
	PerNodeSet          map[string]string `json:"per_node_set"`
	ConfigScriptTimeout int               `json:"config_script_timeout"` // seconds; 0 = engine default
	UpdatedAt           string            `json:"updated_at"`
}

// FlexID unmarshals either JSON number or JSON string node IDs cleanly.
type FlexID string

func (f *FlexID) UnmarshalJSON(b []byte) error {
	b = bytes.TrimSpace(b)
	if len(b) == 0 || bytes.Equal(b, []byte("null")) {
		*f = ""
		return nil
	}
	if b[0] == '"' {
		var s string
		if err := json.Unmarshal(b, &s); err != nil {
			return err
		}
		*f = FlexID(s)
		return nil
	}
	*f = FlexID(string(b))
	return nil
}

// NodeSummary holds minimal node metadata fetched from /api/labs/session/nodes.
type NodeSummary struct {
	ID       FlexID   `json:"id"`
	Name     string   `json:"name"`
	Type     string   `json:"type"`
	Template string   `json:"template"`
	Console  string   `json:"console"`
	URL      string   `json:"url"`
	Status   int      `json:"status"`
	Session  int      `json:"session"`
	UUID     string   `json:"uuid"`
	Tags     []string `json:"tags"`
}

// Store manages Multi-Configuration Sets under /opt/unetlab/data/eve-pnet/configsets/<lab-uuid>.
type Store struct {
	baseDir    string
	authClient *auth.Client
	mu         sync.Mutex
}

// NewStore creates a configsets manager backed by baseDir.
func NewStore(baseDir string, ac *auth.Client) *Store {
	if baseDir == "" {
		baseDir = filepath.Join(common.DataRoot, "configsets")
	}
	return &Store{baseDir: baseDir, authClient: ac}
}

func (s *Store) labDir(labID string) (string, error) {
	if !common.ValidUUID(labID) {
		return "", errors.New("invalid lab UUID")
	}
	return common.SafeJoin(s.baseDir, strings.ToLower(strings.TrimSpace(labID)))
}

func (s *Store) manifestPath(labID string) (string, error) {
	ld, err := s.labDir(labID)
	if err != nil {
		return "", err
	}
	return filepath.Join(ld, "manifest.json"), nil
}

func (s *Store) loadManifest(labID string) (Manifest, error) {
	mp, err := s.manifestPath(labID)
	if err != nil {
		return Manifest{}, err
	}
	var m Manifest
	if err := common.ReadJSONFile(mp, &m); err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return Manifest{
				ActiveSet:  "default",
				PerNodeSet: make(map[string]string),
			}, nil
		}
		return Manifest{}, err
	}
	if m.PerNodeSet == nil {
		m.PerNodeSet = make(map[string]string)
	}
	if m.ActiveSet == "" {
		m.ActiveSet = "default"
	}
	return m, nil
}

func (s *Store) saveManifest(labID string, m Manifest) error {
	mp, err := s.manifestPath(labID)
	if err != nil {
		return err
	}
	m.UpdatedAt = time.Now().UTC().Format(time.RFC3339)
	return common.AtomicWriteJSON(mp, m, 0o640)
}

func (s *Store) setDir(labID, setName string) (string, error) {
	if !common.ValidSafeName(setName) {
		return "", errors.New("invalid config set name")
	}
	ld, err := s.labDir(labID)
	if err != nil {
		return "", err
	}
	return common.SafeJoin(ld, setName)
}

// List returns the lab manifest, available set names, and per-set node counts.
func (s *Store) List(labID string) (map[string]any, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	ld, err := s.labDir(labID)
	if err != nil {
		return nil, err
	}
	m, err := s.loadManifest(labID)
	if err != nil {
		return nil, err
	}
	sets := make([]map[string]any, 0)
	entries, err := os.ReadDir(ld)
	if err == nil {
		for _, ent := range entries {
			if !ent.IsDir() || strings.HasPrefix(ent.Name(), ".") {
				continue
			}
			sd := filepath.Join(ld, ent.Name())
			cfgs, _ := filepath.Glob(filepath.Join(sd, "*.cfg"))
			nodeIDs := make([]string, 0, len(cfgs))
			for _, cp := range cfgs {
				nodeIDs = append(nodeIDs, strings.TrimSuffix(filepath.Base(cp), ".cfg"))
			}
			sort.Strings(nodeIDs)
			sets = append(sets, map[string]any{
				"name":       ent.Name(),
				"node_count": len(nodeIDs),
				"nodes":      nodeIDs,
			})
		}
	}
	return map[string]any{
		"lab_id":   labID,
		"manifest": m,
		"sets":     sets,
	}, nil
}

// CreateSet creates a named set, optionally seeded from a map of nodeID -> cfg text.
func (s *Store) CreateSet(labID, setName string, configs map[string]string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	sd, err := s.setDir(labID, setName)
	if err != nil {
		return err
	}
	if _, err := os.Stat(sd); err == nil {
		return errors.New("config set already exists")
	}
	if err := os.MkdirAll(sd, 0o750); err != nil {
		return err
	}
	for nid, cfg := range configs {
		if !common.ValidNodeID(nid) {
			continue
		}
		if err := common.AtomicWriteFile(filepath.Join(sd, nid+".cfg"), []byte(cfg), 0o640); err != nil {
			return err
		}
	}
	m, err := s.loadManifest(labID)
	if err != nil {
		return err
	}
	if m.ActiveSet == "" {
		m.ActiveSet = setName
	}
	return s.saveManifest(labID, m)
}

// RenameSet renames an existing set and updates manifest references.
func (s *Store) RenameSet(labID, oldName, newName string) error {
	if oldName == "_pre_apply" || newName == "_pre_apply" {
		return errors.New("_pre_apply is reserved for automatic snapshots")
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	oldDir, err := s.setDir(labID, oldName)
	if err != nil {
		return err
	}
	newDir, err := s.setDir(labID, newName)
	if err != nil {
		return err
	}
	if _, err := os.Stat(oldDir); err != nil {
		return errors.New("source set not found")
	}
	if _, err := os.Stat(newDir); err == nil {
		return errors.New("target set already exists")
	}
	if err := os.Rename(oldDir, newDir); err != nil {
		return err
	}
	m, err := s.loadManifest(labID)
	if err != nil {
		return err
	}
	if m.ActiveSet == oldName {
		m.ActiveSet = newName
	}
	for nid, assigned := range m.PerNodeSet {
		if assigned == oldName {
			m.PerNodeSet[nid] = newName
		}
	}
	return s.saveManifest(labID, m)
}

// DeleteSet removes a non-empty or empty config set cleanly.
func (s *Store) DeleteSet(labID, setName string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	sd, err := s.setDir(labID, setName)
	if err != nil {
		return err
	}
	if _, err := os.Stat(sd); err != nil {
		return errors.New("config set not found")
	}
	if err := os.RemoveAll(sd); err != nil {
		return err
	}
	m, err := s.loadManifest(labID)
	if err != nil {
		return err
	}
	if m.ActiveSet == setName {
		m.ActiveSet = "default"
	}
	for nid, assigned := range m.PerNodeSet {
		if assigned == setName {
			delete(m.PerNodeSet, nid)
		}
	}
	return s.saveManifest(labID, m)
}

// SetNodeAssignment maps a single node to a specific config set (mixed-set mode).
func (s *Store) SetNodeAssignment(labID, nodeID, setName string) error {
	if !common.ValidNodeID(nodeID) {
		return errors.New("invalid node id")
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if setName != "" {
		if _, err := s.setDir(labID, setName); err != nil {
			return err
		}
	}
	m, err := s.loadManifest(labID)
	if err != nil {
		return err
	}
	if setName == "" {
		delete(m.PerNodeSet, nodeID)
	} else {
		m.PerNodeSet[nodeID] = setName
	}
	return s.saveManifest(labID, m)
}

// SetScriptTimeout updates config_script_timeout (bounded 0..1800s).
func (s *Store) SetScriptTimeout(labID string, timeoutSec int) error {
	if timeoutSec < 0 || timeoutSec > 1800 {
		return errors.New("timeout must be 0..1800 seconds")
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	m, err := s.loadManifest(labID)
	if err != nil {
		return err
	}
	m.ConfigScriptTimeout = timeoutSec
	return s.saveManifest(labID, m)
}

// SnapshotConfigs writes current live node configs into a named snapshot set (e.g. "_pre_apply").
func (s *Store) SnapshotConfigs(labID, snapshotName string, current map[string]string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	sd, err := s.setDir(labID, snapshotName)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(sd, 0o750); err != nil {
		return err
	}
	for nid, cfg := range current {
		if !common.ValidNodeID(nid) {
			continue
		}
		if err := common.AtomicWriteFile(filepath.Join(sd, nid+".cfg"), []byte(cfg), 0o640); err != nil {
			return err
		}
	}
	return nil
}

// ReadSetConfigs loads all nodeID -> config text entries in setName.
func (s *Store) ReadSetConfigs(labID, setName string) (map[string]string, error) {
	sd, err := s.setDir(labID, setName)
	if err != nil {
		return nil, err
	}
	cfgs, err := filepath.Glob(filepath.Join(sd, "*.cfg"))
	if err != nil {
		return nil, err
	}
	out := make(map[string]string, len(cfgs))
	for _, p := range cfgs {
		nid := strings.TrimSuffix(filepath.Base(p), ".cfg")
		if !common.ValidNodeID(nid) {
			continue
		}
		b, err := os.ReadFile(p)
		if err == nil {
			out[nid] = string(b)
		}
	}
	return out, nil
}

// DiffLine represents a single line in a line-oriented config diff.
type DiffLine struct {
	Op   string `json:"op"` // "=", "+", "-"
	Text string `json:"text"`
}

// DiffConfigs computes a minimal LCS line diff between two config strings without spawning diff(1).
func DiffConfigs(aText, bText string) []DiffLine {
	a := strings.Split(strings.ReplaceAll(aText, "\r\n", "\n"), "\n")
	b := strings.Split(strings.ReplaceAll(bText, "\r\n", "\n"), "\n")
	n, m := len(a), len(b)
	// Bound matrix size for unusually huge files.
	if n*m > 4_000_000 {
		out := make([]DiffLine, 0, len(a)+len(b))
		for _, ln := range a {
			out = append(out, DiffLine{Op: "-", Text: ln})
		}
		for _, ln := range b {
			out = append(out, DiffLine{Op: "+", Text: ln})
		}
		return out
	}
	dp := make([][]int, n+1)
	for i := range dp {
		dp[i] = make([]int, m+1)
	}
	for i := n - 1; i >= 0; i-- {
		for j := m - 1; j >= 0; j-- {
			if a[i] == b[j] {
				dp[i][j] = dp[i+1][j+1] + 1
			} else if dp[i+1][j] >= dp[i][j+1] {
				dp[i][j] = dp[i+1][j]
			} else {
				dp[i][j] = dp[i][j+1]
			}
		}
	}
	var out []DiffLine
	i, j := 0, 0
	for i < n && j < m {
		if a[i] == b[j] {
			out = append(out, DiffLine{Op: "=", Text: a[i]})
			i++
			j++
		} else if dp[i+1][j] >= dp[i][j+1] {
			out = append(out, DiffLine{Op: "-", Text: a[i]})
			i++
		} else {
			out = append(out, DiffLine{Op: "+", Text: b[j]})
			j++
		}
	}
	for ; i < n; i++ {
		out = append(out, DiffLine{Op: "-", Text: a[i]})
	}
	for ; j < m; j++ {
		out = append(out, DiffLine{Op: "+", Text: b[j]})
	}
	return out
}

// ExportPackZip writes a lightweight .zip archive of a config set (<node-name-or-id>.cfg + manifest.json)
// without touching heavy 1GB+ lab qcow2 exports.
func (s *Store) ExportPackZip(labID, setName string, nodes map[string]NodeSummary) ([]byte, error) {
	cfgs, err := s.ReadSetConfigs(labID, setName)
	if err != nil {
		return nil, err
	}
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	metaBytes, _ := json.MarshalIndent(map[string]any{
		"lab_id":     labID,
		"set_name":   setName,
		"exported":   time.Now().UTC().Format(time.RFC3339),
		"node_count": len(cfgs),
	}, "", "  ")
	mw, err := zw.Create("pack-manifest.json")
	if err != nil {
		return nil, err
	}
	_, _ = mw.Write(metaBytes)

	nids := make([]string, 0, len(cfgs))
	for nid := range cfgs {
		nids = append(nids, nid)
	}
	sort.Strings(nids)
	for _, nid := range nids {
		fname := nid + ".cfg"
		if n, ok := nodes[nid]; ok && common.ValidSafeName(n.Name) {
			fname = fmt.Sprintf("%s_%s.cfg", nid, strings.ReplaceAll(n.Name, " ", "_"))
		}
		fw, err := zw.Create(fname)
		if err != nil {
			return nil, err
		}
		if _, err := fw.Write([]byte(cfgs[nid])); err != nil {
			return nil, err
		}
	}
	if err := zw.Close(); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

// ImportPackZip validates and imports a .zip Config-Set Pack against known lab nodes.
func (s *Store) ImportPackZip(labID, setName string, zipData []byte, nodes map[string]NodeSummary) ([]string, error) {
	if !common.ValidSafeName(setName) {
		return nil, errors.New("invalid target config set name")
	}
	r, err := zip.NewReader(bytes.NewReader(zipData), int64(len(zipData)))
	if err != nil {
		return nil, fmt.Errorf("invalid zip archive: %w", err)
	}
	nameToID := make(map[string]string, len(nodes))
	for nid, n := range nodes {
		nameToID[strings.ToLower(strings.TrimSpace(n.Name))] = nid
	}

	imported := make(map[string]string)
	warnings := make([]string, 0)
	var totalUnpacked int64
	for _, f := range r.File {
		if f.FileInfo().IsDir() || strings.Contains(f.Name, "..") {
			continue
		}
		base := filepath.Base(f.Name)
		if !strings.HasSuffix(strings.ToLower(base), ".cfg") && !strings.HasSuffix(strings.ToLower(base), ".txt") {
			continue
		}
		totalUnpacked += int64(f.UncompressedSize64)
		if totalUnpacked > 16<<20 {
			return warnings, errors.New("config pack exceeds 16 MiB unpacked limit")
		}
		rc, err := f.Open()
		if err != nil {
			continue
		}
		b, rerr := io.ReadAll(io.LimitReader(rc, 2<<20))
		_ = rc.Close()
		if rerr != nil {
			continue
		}
		stem := strings.TrimSuffix(strings.TrimSuffix(base, ".cfg"), ".txt")
		targetID := ""
		if common.ValidNodeID(stem) {
			targetID = stem
		} else if parts := strings.SplitN(stem, "_", 2); len(parts) == 2 && common.ValidNodeID(parts[0]) {
			targetID = parts[0]
		} else if nid, ok := nameToID[strings.ToLower(stem)]; ok {
			targetID = nid
		}
		if targetID == "" {
			warnings = append(warnings, fmt.Sprintf("unmatched config file '%s' skipped", base))
			continue
		}
		imported[targetID] = string(b)
	}
	if len(imported) == 0 {
		return warnings, errors.New("no matching node .cfg/.txt files found in pack")
	}
	sd, err := s.setDir(labID, setName)
	if err != nil {
		return warnings, err
	}
	if err := os.MkdirAll(sd, 0o750); err != nil {
		return warnings, err
	}
	for nid, txt := range imported {
		if err := common.AtomicWriteFile(filepath.Join(sd, nid+".cfg"), []byte(txt), 0o640); err != nil {
			return warnings, err
		}
	}
	return warnings, nil
}

// MatchTag checks whether a node carries targetTag (case-insensitive).
func MatchTag(n NodeSummary, targetTag string) bool {
	targetTag = strings.TrimSpace(targetTag)
	if targetTag == "" {
		return true
	}
	for _, t := range n.Tags {
		if strings.EqualFold(strings.TrimSpace(t), targetTag) {
			return true
		}
	}
	return false
}

// LivePushResult reports the outcome of a single opt-in 2-worker console push.
type LivePushResult struct {
	NodeID string `json:"node_id"`
	Name   string `json:"name"`
	OK     bool   `json:"ok"`
	Detail string `json:"detail"`
}

// PushLiveTelnet runs /opt/unetlab/scripts/pnet-pushconfig.py bounded by a 2-worker semaphore
// so heavy VMs are never rebooted or flooded concurrently.
func PushLiveTelnet(ctx context.Context, targets []NodeSummary, cfgs map[string]string, saveNVRAM bool) []LivePushResult {
	sem := make(chan struct{}, 2)
	results := make([]LivePushResult, len(targets))
	var wg sync.WaitGroup
	for idx, n := range targets {
		wg.Add(1)
		go func(i int, node NodeSummary) {
			defer wg.Done()
			nid := string(node.ID)
			cfg, hasCfg := cfgs[nid]
			if !hasCfg || strings.TrimSpace(cfg) == "" {
				results[i] = LivePushResult{NodeID: nid, Name: node.Name, OK: false, Detail: "no config in selected set"}
				return
			}
			host, port, perr := parseTelnetHostPort(node.URL)
			if perr != nil {
				results[i] = LivePushResult{NodeID: nid, Name: node.Name, OK: false, Detail: perr.Error()}
				return
			}
			sem <- struct{}{}
			defer func() { <-sem }()

			args := []string{"/opt/unetlab/scripts/pnet-pushconfig.py", "--host", host, "--port", strconv.Itoa(port), "--boot-timeout", "30"}
			if saveNVRAM {
				args = append(args, "--save")
			}
			cmd := exec.CommandContext(ctx, "python3", args...)
			cmd.Stdin = strings.NewReader(cfg)
			out, err := cmd.CombinedOutput()
			if err != nil {
				results[i] = LivePushResult{NodeID: nid, Name: node.Name, OK: false, Detail: strings.TrimSpace(string(out))}
				return
			}
			outStr := strings.TrimSpace(string(out))
			okFlag := true
			var parsed struct {
				OK *bool `json:"ok"`
			}
			if jerr := json.Unmarshal([]byte(outStr), &parsed); jerr == nil && parsed.OK != nil && !*parsed.OK {
				okFlag = false
			}
			results[i] = LivePushResult{NodeID: nid, Name: node.Name, OK: okFlag, Detail: outStr}
		}(idx, n)
	}
	wg.Wait()
	return results
}

func parseTelnetHostPort(rawURL string) (string, int, error) {
	rawURL = strings.TrimSpace(rawURL)
	if rawURL == "" {
		return "", 0, errors.New("node console URL unavailable (is node running?)")
	}
	u, err := url.Parse(rawURL)
	if err != nil || !strings.EqualFold(u.Scheme, "telnet") {
		return "", 0, errors.New("live push currently supports telnet console nodes only")
	}
	p, err := strconv.Atoi(u.Port())
	if err != nil || p <= 0 || p > 65535 {
		return "", 0, errors.New("invalid telnet console port")
	}
	host := u.Hostname()
	if host == "" {
		host = "127.0.0.1"
	}
	return host, p, nil
}

// FetchSessionNodes queries /api/labs/session/nodes on upstream webd.
func (s *Store) FetchSessionNodes(r *http.Request) (map[string]NodeSummary, error) {
	ptr, err := auth.FetchUpstreamJSON[map[string]NodeSummary](s.authClient, r, "/api/labs/session/nodes")
	if err != nil {
		return nil, err
	}
	if ptr == nil {
		return map[string]NodeSummary{}, nil
	}
	for id, n := range *ptr {
		if n.ID == "" {
			n.ID = FlexID(id)
			(*ptr)[id] = n
		}
	}
	return *ptr, nil
}

// FetchSessionConfigs queries /api/labs/session/configs on upstream webd, fetching per-node bodies via
// ?id=<nid> when PNetLab returns list-only metadata ({len: N, config: ""}).
func (s *Store) FetchSessionConfigs(r *http.Request) (map[string]string, error) {
	ptr, err := auth.FetchUpstreamJSON[map[string]any](s.authClient, r, "/api/labs/session/configs")
	if err != nil {
		return nil, err
	}
	out := make(map[string]string)
	if ptr == nil {
		return out, nil
	}
	var fetchIDs []string
	for nid, val := range *ptr {
		switch v := val.(type) {
		case string:
			if v != "" {
				out[nid] = v
			}
		case map[string]any:
			if d, ok := v["data"].(string); ok && d != "" {
				out[nid] = d
			} else if c, ok := v["config"].(string); ok && c != "" {
				out[nid] = c
			} else if common.ValidNodeID(nid) {
				// PNetLab 8.4.1 list returns {len: 1, config: ""} without body; fetch ?id=<nid> when len > 0 or unannotated.
				ln, hasLen := v["len"].(float64)
				if !hasLen || ln > 0 {
					fetchIDs = append(fetchIDs, nid)
				}
			}
		}
	}
	for _, nid := range fetchIDs {
		nodePtr, nerr := auth.FetchUpstreamJSON[map[string]any](s.authClient, r, "/api/labs/session/configs?id="+url.QueryEscape(nid))
		if nerr != nil || nodePtr == nil {
			continue
		}
		if d, ok := (*nodePtr)["data"].(string); ok && d != "" {
			out[nid] = d
		} else if c, ok := (*nodePtr)["config"].(string); ok && c != "" {
			out[nid] = c
		}
	}
	return out, nil
}
