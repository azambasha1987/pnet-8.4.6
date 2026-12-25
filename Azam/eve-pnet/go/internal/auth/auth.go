package auth

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/common"
)

const (
	cacheTTL     = 4 * time.Second
	maxCacheSize = 256
)

// Mode represents allowed console mode policy for a user, role, or protocol.
type Mode string

const (
	ModeAny    Mode = "any"
	ModeNative Mode = "native"
	ModeHTML5  Mode = "html5"
)

// ValidMode checks whether m is an allowed forced-console policy value.
func ValidMode(m Mode) bool {
	return m == ModeAny || m == ModeNative || m == ModeHTML5
}

// ConsolePolicyEntry holds forced console rules for a user or role.
type ConsolePolicyEntry struct {
	Default   Mode            `json:"default"`
	Protocols map[string]Mode `json:"protocols,omitempty"` // telnet, ssh, vnc, rdp, spice
	UpdatedBy string          `json:"updated_by,omitempty"`
	UpdatedAt string          `json:"updated_at,omitempty"`
}

// PolicyStore persists per-user and per-role console policies (GAP-02).
type PolicyStore struct {
	mu    sync.RWMutex
	path  string
	Users map[string]ConsolePolicyEntry `json:"users"`
	Roles map[string]ConsolePolicyEntry `json:"roles"`
}

// UserInfo represents an authenticated PNETLab session returned by /api/auth.
type UserInfo struct {
	Username string `json:"username"`
	Role     string `json:"role"`
	Pod      int    `json:"pod"`
	HTML5    int    `json:"html5"`
	Folder   string `json:"folder"`
}

// LabSession holds key fields from /api/labs/session/info.
type LabSession struct {
	ID       string `json:"id"`
	Name     string `json:"name"`
	Filename string `json:"filename"`
	Path     string `json:"path"`
	Lock     int    `json:"lock"`
	Session  int    `json:"session"`
}

// FlexID unmarshals either JSON number or JSON string node IDs cleanly.
type FlexID string

func (f *FlexID) UnmarshalJSON(b []byte) error {
	b = []byte(strings.TrimSpace(string(b)))
	if len(b) == 0 || string(b) == "null" {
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

type cacheItem struct {
	user      UserInfo
	expiresAt time.Time
}

// Client verifies caller sessions against upstream pnetlab-webd (127.0.0.1:8024)
// using a strictly bounded in-memory cache (zero SQLite dependency, zero DB locking).
type Client struct {
	upstreamBase string
	httpClient   *http.Client
	mu           sync.Mutex
	cache        map[string]cacheItem
	Policies     *PolicyStore
}

// NewClient initializes an auth verifier pointing at loopback webd (e.g. http://127.0.0.1:8024).
func NewClient(upstreamBase, policyPath string) *Client {
	if upstreamBase == "" {
		upstreamBase = "http://127.0.0.1:8024"
	}
	if policyPath == "" {
		policyPath = filepath.Join(common.DataRoot, "console-policy.json")
	}
	ps := &PolicyStore{
		path:  policyPath,
		Users: make(map[string]ConsolePolicyEntry),
		Roles: make(map[string]ConsolePolicyEntry),
	}
	_ = ps.Load()
	return &Client{
		upstreamBase: strings.TrimRight(upstreamBase, "/"),
		httpClient: &http.Client{
			Timeout: 4 * time.Second,
			Transport: &http.Transport{
				MaxIdleConns:        16,
				MaxIdleConnsPerHost: 16,
				IdleConnTimeout:     30 * time.Second,
			},
		},
		cache:    make(map[string]cacheItem, 64),
		Policies: ps,
	}
}

// Load reads persisted GAP-02 policy rules from disk if present.
func (p *PolicyStore) Load() error {
	p.mu.Lock()
	defer p.mu.Unlock()
	var disk struct {
		Users map[string]ConsolePolicyEntry `json:"users"`
		Roles map[string]ConsolePolicyEntry `json:"roles"`
	}
	if err := common.ReadJSONFile(p.path, &disk); err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return nil
		}
		return err
	}
	if disk.Users != nil {
		p.Users = disk.Users
	}
	if disk.Roles != nil {
		p.Roles = disk.Roles
	}
	return nil
}

func clonePolicyMap(src map[string]ConsolePolicyEntry) map[string]ConsolePolicyEntry {
	dst := make(map[string]ConsolePolicyEntry, len(src))
	for k, v := range src {
		pc := make(map[string]Mode, len(v.Protocols))
		for pk, pv := range v.Protocols {
			pc[pk] = pv
		}
		v.Protocols = pc
		dst[k] = v
	}
	return dst
}

// Save atomically writes policy rules to disk from a deep-cloned snapshot.
func (p *PolicyStore) Save() error {
	p.mu.RLock()
	snap := map[string]any{
		"users": clonePolicyMap(p.Users),
		"roles": clonePolicyMap(p.Roles),
	}
	p.mu.RUnlock()
	return common.AtomicWriteJSON(p.path, snap, 0o640)
}

// EffectivePolicy resolves user override -> role default -> ModeAny.
func (p *PolicyStore) EffectivePolicy(username, role string) ConsolePolicyEntry {
	p.mu.RLock()
	defer p.mu.RUnlock()
	res := ConsolePolicyEntry{
		Default:   ModeAny,
		Protocols: make(map[string]Mode),
	}
	if rp, ok := p.Roles[strings.ToLower(strings.TrimSpace(role))]; ok {
		if ValidMode(rp.Default) {
			res.Default = rp.Default
		}
		for k, v := range rp.Protocols {
			if ValidMode(v) {
				res.Protocols[strings.ToLower(k)] = v
			}
		}
	}
	if up, ok := p.Users[strings.TrimSpace(username)]; ok {
		if ValidMode(up.Default) {
			res.Default = up.Default
		}
		for k, v := range up.Protocols {
			if ValidMode(v) {
				res.Protocols[strings.ToLower(k)] = v
			}
		}
		res.UpdatedBy = up.UpdatedBy
		res.UpdatedAt = up.UpdatedAt
	}
	return res
}

// ModeForProtocol computes the effective mode for a specific console protocol.
func (e ConsolePolicyEntry) ModeForProtocol(proto string) Mode {
	if e.Protocols != nil {
		if m, ok := e.Protocols[strings.ToLower(strings.TrimSpace(proto))]; ok && ValidMode(m) && m != ModeAny {
			return m
		}
	}
	if ValidMode(e.Default) {
		return e.Default
	}
	return ModeAny
}

// SetPolicy stores either a user or role policy entry.
func (p *PolicyStore) SetPolicy(scope, target string, entry ConsolePolicyEntry, actor string) error {
	target = strings.TrimSpace(target)
	if target == "" || len(target) > 64 {
		return errors.New("invalid policy target")
	}
	if !ValidMode(entry.Default) {
		return errors.New("invalid default mode")
	}
	cleanProtos := make(map[string]Mode)
	for k, v := range entry.Protocols {
		kl := strings.ToLower(strings.TrimSpace(k))
		switch kl {
		case "telnet", "ssh", "vnc", "rdp", "spice":
		default:
			return errors.New("unsupported protocol rule: " + kl)
		}
		if !ValidMode(v) {
			return errors.New("invalid mode for protocol: " + kl)
		}
		if v != ModeAny {
			cleanProtos[kl] = v
		}
	}
	entry.Protocols = cleanProtos
	entry.UpdatedBy = actor
	entry.UpdatedAt = time.Now().UTC().Format(time.RFC3339)

	if scope != "role" && scope != "user" {
		return errors.New("policy scope must be 'user' or 'role'")
	}
	p.mu.Lock()
	usersClone := clonePolicyMap(p.Users)
	rolesClone := clonePolicyMap(p.Roles)
	if scope == "role" {
		rolesClone[strings.ToLower(target)] = entry
	} else {
		usersClone[target] = entry
	}
	snap := map[string]any{"users": usersClone, "roles": rolesClone}
	if err := common.AtomicWriteJSON(p.path, snap, 0o640); err != nil {
		p.mu.Unlock()
		return err
	}
	p.Users = usersClone
	p.Roles = rolesClone
	p.mu.Unlock()
	return nil
}

// Snapshot returns a deep copy of all configured policies for admin inspection.
func (p *PolicyStore) Snapshot() map[string]any {
	p.mu.RLock()
	defer p.mu.RUnlock()
	return map[string]any{
		"users": clonePolicyMap(p.Users),
		"roles": clonePolicyMap(p.Roles),
	}
}

func cookieCacheKey(r *http.Request) (string, string) {
	cookieHeader := strings.TrimSpace(r.Header.Get("Cookie"))
	if cookieHeader == "" {
		return "", ""
	}
	if c, err := r.Cookie("token"); err == nil && c.Value != "" {
		sum := sha256.Sum256([]byte(c.Value))
		return hex.EncodeToString(sum[:16]), cookieHeader
	}
	sum := sha256.Sum256([]byte(cookieHeader))
	return hex.EncodeToString(sum[:16]), cookieHeader
}

// ClientIP extracts a normalized client IP string for forwarded requests.
func ClientIP(r *http.Request) string {
	host, _, err := net.SplitHostPort(r.RemoteAddr)
	if err != nil {
		return r.RemoteAddr
	}
	return host
}

// Authenticate validates the incoming session cookie against 127.0.0.1:8024/api/auth.
func (c *Client) Authenticate(r *http.Request) (*UserInfo, error) {
	key, rawCookie := cookieCacheKey(r)
	if key == "" {
		return nil, errors.New("missing session cookie")
	}
	now := time.Now()
	c.mu.Lock()
	if item, ok := c.cache[key]; ok && now.Before(item.expiresAt) {
		u := item.user
		c.mu.Unlock()
		return &u, nil
	}
	c.mu.Unlock()

	req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, c.upstreamBase+"/api/auth", nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Cookie", rawCookie)
	req.Header.Set("X-Forwarded-For", ClientIP(r))

	resp, err := c.httpClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, errors.New("unauthorized session")
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 256<<10))
	if err != nil {
		return nil, err
	}
	var env struct {
		Data UserInfo `json:"data"`
	}
	if err := json.Unmarshal(body, &env); err != nil || env.Data.Username == "" {
		return nil, errors.New("invalid auth payload")
	}

	c.mu.Lock()
	if len(c.cache) >= maxCacheSize {
		for k, v := range c.cache {
			if now.After(v.expiresAt) || len(c.cache) >= maxCacheSize {
				delete(c.cache, k)
				if len(c.cache) < maxCacheSize {
					break
				}
			}
		}
	}
	c.cache[key] = cacheItem{
		user:      env.Data,
		expiresAt: now.Add(cacheTTL),
	}
	c.mu.Unlock()

	return &env.Data, nil
}

// FetchLabSession queries upstream /api/labs/session/info on behalf of caller r.
func (c *Client) FetchLabSession(r *http.Request) (*LabSession, error) {
	return FetchUpstreamJSON[LabSession](c, r, "/api/labs/session/info")
}

// FetchSessionNodes queries upstream /api/labs/session/nodes on behalf of caller r.
func (c *Client) FetchSessionNodes(r *http.Request) (map[string]NodeSummary, error) {
	ptr, err := FetchUpstreamJSON[map[string]NodeSummary](c, r, "/api/labs/session/nodes")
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

// FetchUpstreamJSON performs an authenticated GET to upstream pnetlab-webd and decodes data.
func FetchUpstreamJSON[T any](c *Client, r *http.Request, path string) (*T, error) {
	req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, c.upstreamBase+path, nil)
	if err != nil {
		return nil, err
	}
	if ck := r.Header.Get("Cookie"); ck != "" {
		req.Header.Set("Cookie", ck)
	}
	req.Header.Set("X-Forwarded-For", ClientIP(r))
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, errors.New("upstream session request failed")
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
	if err != nil {
		return nil, err
	}
	var env struct {
		Data T `json:"data"`
	}
	if err := json.Unmarshal(body, &env); err != nil {
		return nil, err
	}
	return &env.Data, nil
}

// PostUpstreamJSON relays an authenticated JSON POST to upstream pnetlab-webd.
func (c *Client) PostUpstreamJSON(r *http.Request, path string, payload any) (int, []byte, error) {
	b, err := json.Marshal(payload)
	if err != nil {
		return 0, nil, err
	}
	req, err := http.NewRequestWithContext(r.Context(), http.MethodPost, c.upstreamBase+path, strings.NewReader(string(b)))
	if err != nil {
		return 0, nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	if ck := r.Header.Get("Cookie"); ck != "" {
		req.Header.Set("Cookie", ck)
	}
	req.Header.Set("X-Forwarded-For", ClientIP(r))
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return 0, nil, err
	}
	defer resp.Body.Close()
	respBytes, err := io.ReadAll(io.LimitReader(resp.Body, 2<<20))
	return resp.StatusCode, respBytes, err
}

// IsAdmin checks administrative privilege (in PNETLab 8.4.6 role "0" is Administrator).
func IsAdmin(u *UserInfo) bool {
	if u == nil {
		return false
	}
	role := strings.ToLower(strings.TrimSpace(u.Role))
	return role == "0" || role == "admin" || role == "administrator"
}

// CanEdit checks write permission (admin or editor role).
func CanEdit(u *UserInfo) bool {
	if IsAdmin(u) {
		return true
	}
	if u == nil {
		return false
	}
	role := strings.ToLower(strings.TrimSpace(u.Role))
	return role == "editor"
}

// CanEditSession checks upstream /api/labs/session/permissions edit_lab for non-admin roles.
func (c *Client) CanEditSession(r *http.Request, u *UserInfo) bool {
	if CanEdit(u) {
		return true
	}
	if u == nil {
		return false
	}
	type permData struct {
		EditLab bool `json:"edit_lab"`
	}
	perm, err := FetchUpstreamJSON[permData](c, r, "/api/labs/session/permissions")
	return err == nil && perm != nil && perm.EditLab
}
