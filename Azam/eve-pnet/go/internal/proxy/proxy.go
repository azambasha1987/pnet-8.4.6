package proxy

import (
	"bytes"
	"context"
	"encoding/json"
	"hash/fnv"
	"io"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"os/exec"
	"path"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"eve-pnet/internal/auth"
)

const LoaderTag = `<script type="module" src="/ext/loader.js?v=evepnet128"></script>`

var copyBufPool = sync.Pool{
	New: func() any {
		b := make([]byte, 32*1024)
		return &b
	},
}

// LifecycleHooks allows pnet-extd to reconcile Bugs 17 & 22 synchronously/immediately
// without binary-patching webd/execd concurrency paths.
type LifecycleHooks struct {
	OnNodeEditSync func(targetPath string)
	OnLabTeardown  func()
}

type flightCall struct {
	wg     sync.WaitGroup
	status int
	hdr    http.Header
	body   []byte
}

type memResponseWriter struct {
	hdr    http.Header
	status int
	buf    bytes.Buffer
}

func newMemResponseWriter() *memResponseWriter {
	return &memResponseWriter{
		hdr:    make(http.Header),
		status: http.StatusOK,
	}
}

func (m *memResponseWriter) Header() http.Header { return m.hdr }
func (m *memResponseWriter) WriteHeader(code int) {
	if code > 0 {
		m.status = code
	}
}
func (m *memResponseWriter) Write(p []byte) (int, error) { return m.buf.Write(p) }

// Handler wraps httputil.ReverseProxy to 127.0.0.1:8024 with:
// 1. Raw net.Conn bidirectional WebSocket splicing (zero Go frame parsing overhead).
// 2. In-memory HTML <script type="module" src="/ext/loader.js"> injection (zero disk edits).
// 3. GAP-02 forced console policy enforcement on /api/auth, /users/api.php, /console/.
// 4. Per-session write lock serialization, polling singleflight, and Bug 17/22 hooks.
type Handler struct {
	upstreamURL  *url.URL
	upstreamAddr string
	rp           *httputil.ReverseProxy
	authClient   *auth.Client
	Hooks        LifecycleHooks
	writeLocks   [64]sync.Mutex
	sfMu         sync.Mutex
	sfInFlight   map[string]*flightCall
	teardownBusy atomic.Bool
	teardownMore atomic.Bool
}

const labsRoot = "/opt/unetlab/labs"

func validateLabTargetPath(raw string) string {
	cand := strings.TrimSpace(raw)
	if cand == "" || strings.ContainsAny(cand, "\x00\\") {
		return ""
	}
	for _, seg := range strings.Split(cand, "/") {
		if seg == ".." {
			return ""
		}
	}
	cleaned := path.Clean(cand)
	if !strings.HasPrefix(cleaned, labsRoot+"/") || !strings.HasSuffix(strings.ToLower(cleaned), ".unl") {
		return ""
	}
	return cleaned
}

func resolveLabUNLPath(sess *auth.LabSession) string {
	if sess == nil {
		return ""
	}
	p := strings.TrimSpace(sess.Path)
	fn := strings.TrimSpace(sess.Filename)
	if p == "" && fn == "" {
		return ""
	}
	var candidate string
	switch {
	case p != "" && strings.HasSuffix(strings.ToLower(p), ".unl"):
		candidate = p
	case p != "" && fn != "":
		if !strings.HasSuffix(strings.ToLower(fn), ".unl") {
			fn += ".unl"
		}
		candidate = strings.TrimRight(p, "/") + "/" + strings.TrimLeft(fn, "/")
	case fn != "":
		if !strings.HasSuffix(strings.ToLower(fn), ".unl") {
			fn += ".unl"
		}
		candidate = fn
	default:
		return ""
	}
	if strings.ContainsAny(candidate, "\x00\\") {
		return ""
	}
	for _, seg := range strings.Split(candidate, "/") {
		if seg == ".." {
			return ""
		}
	}
	if strings.HasPrefix(candidate, labsRoot+"/") {
		return validateLabTargetPath(candidate)
	}
	rel := strings.TrimLeft(candidate, "/")
	if rel == "" {
		return ""
	}
	return validateLabTargetPath(labsRoot + "/" + rel)
}

// DefaultRuntimeHooks wires host pnet-sanitize-labs.py (Bug 17) and pnet-sat-orphan-cleanup.py (Bug 22)
// when deployed on a Linux PNETLab host.
func DefaultRuntimeHooks() LifecycleHooks {
	return LifecycleHooks{
		OnNodeEditSync: func(targetPath string) {
			cleanTarget := validateLabTargetPath(targetPath)
			if cleanTarget == "" {
				return
			}
			const sanitizer = "/usr/local/bin/pnet-sanitize-labs.py"
			if _, err := os.Stat(sanitizer); err != nil {
				return
			}
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			_ = exec.CommandContext(ctx, "python3", sanitizer, cleanTarget).Run()
		},
		OnLabTeardown: func() {
			const reaper = "/usr/local/bin/pnet-sat-orphan-cleanup.py"
			if _, err := os.Stat(reaper); err != nil {
				return
			}
			ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
			defer cancel()
			_ = exec.CommandContext(ctx, "python3", reaper, "--master-safe", "--immediate").Run()
		},
	}
}

// New creates the ultra-lean reverse proxy forwarding to upstreamBase (e.g. http://127.0.0.1:8024).
func New(upstreamBase string, ac *auth.Client) (*Handler, error) {
	u, err := url.Parse(upstreamBase)
	if err != nil {
		return nil, err
	}
	rp := &httputil.ReverseProxy{
		Rewrite: func(pr *httputil.ProxyRequest) {
			inHost := pr.In.Host
			trustProxy := os.Getenv("EVE_PNET_NO_TLS") == "1"
			inXFH := pr.In.Header.Get("X-Forwarded-Host")
			inXFP := pr.In.Header.Get("X-Forwarded-Proto")
			pr.SetURL(u)
			if trustProxy {
				pr.SetXForwarded()
			} else if clientIP := auth.ClientIP(pr.In); clientIP != "" {
				pr.Out.Header.Set("X-Forwarded-For", clientIP)
			}
			effHost := inHost
			if trustProxy && inXFH != "" {
				effHost = inXFH
			}
			if effHost != "" {
				pr.Out.Host = effHost
				pr.Out.Header.Set("X-Forwarded-Host", effHost)
			}
			if trustProxy && inXFP != "" {
				pr.Out.Header.Set("X-Forwarded-Proto", inXFP)
			} else if pr.In.TLS != nil {
				pr.Out.Header.Set("X-Forwarded-Proto", "https")
			} else {
				pr.Out.Header.Set("X-Forwarded-Proto", "http")
			}
			// Ensure HTML entrypoint responses arrive uncompressed and never 304-bypass
			// in-memory loader injection after an upgrade or page reload.
			if isInjectableHTMLPath(pr.In.URL.Path) || isAuthGet(pr.In) {
				pr.Out.Header.Del("Accept-Encoding")
				pr.Out.Header.Del("If-Modified-Since")
				pr.Out.Header.Del("If-None-Match")
			}
		},
		FlushInterval: -1,
		BufferPool:    byteSlicePool{},
		Transport: &http.Transport{
			Proxy:                 http.ProxyFromEnvironment,
			MaxIdleConns:          128,
			MaxIdleConnsPerHost:   64,
			IdleConnTimeout:       90 * time.Second,
			ExpectContinueTimeout: 1 * time.Second,
		},
	}

	h := &Handler{
		upstreamURL:  u,
		upstreamAddr: u.Host,
		rp:           rp,
		authClient:   ac,
		sfInFlight:   make(map[string]*flightCall),
	}
	rp.ModifyResponse = h.modifyResponse
	return h, nil
}

type byteSlicePool struct{}

func (byteSlicePool) Get() []byte  { return *copyBufPool.Get().(*[]byte) }
func (byteSlicePool) Put(b []byte) { copyBufPool.Put(&b) }

func isWebSocketUpgrade(r *http.Request) bool {
	return strings.EqualFold(r.Header.Get("Upgrade"), "websocket") &&
		strings.Contains(strings.ToLower(r.Header.Get("Connection")), "upgrade")
}

func isInjectableHTMLPath(p string) bool {
	if p == "/" || p == "/index.html" {
		return true
	}
	for _, skip := range []string{
		"/api/", "/ext/", "/labstate/", "/telnet/", "/capture/",
		"/console/http/", "/guacamole/", "/assets-common/", "/images/",
		"/uploads/", "/ws/", "/status/", "/branding/", "/node-errors/",
		"/cluster/", "/users/",
	} {
		if strings.HasPrefix(p, skip) {
			return false
		}
	}
	base := path.Base(strings.TrimSuffix(p, "/"))
	if base != "." && base != "/" && strings.Contains(base, ".") && !strings.HasSuffix(p, ".html") {
		return false
	}
	switch {
	case p == "/main", strings.HasPrefix(p, "/main/"):
		return true
	case p == "/lab", strings.HasPrefix(p, "/lab/"):
		return true
	case strings.HasPrefix(p, "/themes/"):
		return true
	case p == "/console", p == "/console/", p == "/console/console.html", p == "/console/index.html":
		return true
	}
	return false
}

func isAuthGet(r *http.Request) bool {
	return r.Method == http.MethodGet && r.URL.Path == "/api/auth"
}

func isCoalesceableReadPoll(r *http.Request) bool {
	if r.Method != http.MethodGet {
		return false
	}
	switch r.URL.Path {
	case "/api/labs/session/linkstats",
		"/api/labs/session/placements",
		"/api/labs/session/wifi",
		"/api/labs/session/annotations",
		"/api/labs/session/nodes",
		"/api/labs/session/networks",
		"/api/labs/session/links":
		return true
	}
	return false
}

func isSessionWritePath(r *http.Request) bool {
	if !strings.HasPrefix(r.URL.Path, "/api/labs/session/") {
		return false
	}
	switch r.Method {
	case http.MethodPost, http.MethodPut, http.MethodDelete, http.MethodPatch:
		return true
	}
	return false
}

func isNodeEditSyncPath(p string) bool {
	return p == "/api/labs/session/nodes/edit" || strings.HasPrefix(p, "/api/labs/session/cluster/")
}

func isTeardownTriggerPath(p string) bool {
	switch p {
	case "/api/labs/session/nodes/stop",
		"/api/labs/session/nodes/wipe",
		"/api/labs/session/nodes/delete",
		"/api/labs/session/factory/create":
		return true
	}
	return false
}

func sessionShardIndex(r *http.Request) int {
	h := fnv.New32a()
	_, _ = io.WriteString(h, r.Header.Get("Cookie"))
	return int(h.Sum32() % 64)
}

func writeCapturedResponse(w http.ResponseWriter, status int, hdr http.Header, body []byte) {
	for k, vals := range hdr {
		for _, v := range vals {
			w.Header().Add(k, v)
		}
	}
	w.WriteHeader(status)
	if len(body) > 0 && status != http.StatusNoContent && status != http.StatusNotModified {
		_, _ = w.Write(body)
	}
}

func (h *Handler) triggerAsyncTeardown() {
	fn := h.Hooks.OnLabTeardown
	if fn == nil {
		return
	}
	if !h.teardownBusy.CompareAndSwap(false, true) {
		h.teardownMore.Store(true)
		return
	}
	go func() {
		defer h.teardownBusy.Store(false)
		for {
			h.teardownMore.Store(false)
			fn()
			if !h.teardownMore.Load() {
				break
			}
		}
	}()
}

// ServeHTTP handles WebSocket upgrades, GAP-02 policy gates, polling singleflight,
// per-session write serialization, Bug 17/22 hooks, and upstream reverse proxy.
func (h *Handler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if h.enforceConsolePolicyRequest(w, r) {
		return
	}
	if isWebSocketUpgrade(r) {
		h.spliceWebSocket(w, r)
		return
	}
	if isCoalesceableReadPoll(r) {
		key := r.Method + "|" + r.URL.RequestURI() + "|" + r.Header.Get("Cookie") + "|" + r.Header.Get("Accept-Encoding")
		h.sfMu.Lock()
		if call, ok := h.sfInFlight[key]; ok {
			h.sfMu.Unlock()
			call.wg.Wait()
			writeCapturedResponse(w, call.status, call.hdr, call.body)
			return
		}
		call := &flightCall{status: http.StatusBadGateway}
		call.wg.Add(1)
		h.sfInFlight[key] = call
		h.sfMu.Unlock()

		func() {
			defer func() {
				if recErr := recover(); recErr != nil {
					call.status = http.StatusBadGateway
					call.hdr = make(http.Header)
					call.body = nil
				}
				h.sfMu.Lock()
				delete(h.sfInFlight, key)
				h.sfMu.Unlock()
				call.wg.Done()
			}()
			pctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
			defer cancel()
			rec := newMemResponseWriter()
			h.rp.ServeHTTP(rec, r.Clone(pctx))
			call.status = rec.status
			call.hdr = rec.hdr.Clone()
			call.body = append([]byte(nil), rec.buf.Bytes()...)
		}()

		writeCapturedResponse(w, call.status, call.hdr, call.body)
		return
	}

	if isSessionWritePath(r) {
		mu := &h.writeLocks[sessionShardIndex(r)]
		mu.Lock()
		defer mu.Unlock()

		reqPath := r.URL.Path
		if h.Hooks.OnNodeEditSync != nil && isNodeEditSyncPath(reqPath) {
			rec := newMemResponseWriter()
			h.rp.ServeHTTP(rec, r)
			if rec.status >= 200 && rec.status < 300 {
				targetPath := ""
				if h.authClient != nil {
					fctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
					if sess, err := h.authClient.FetchLabSession(r.Clone(fctx)); err == nil {
						targetPath = resolveLabUNLPath(sess)
					}
					cancel()
				}
				if targetPath != "" {
					h.Hooks.OnNodeEditSync(targetPath)
				}
			}
			writeCapturedResponse(w, rec.status, rec.hdr, rec.buf.Bytes())
			return
		}
		if h.Hooks.OnLabTeardown != nil && isTeardownTriggerPath(reqPath) {
			rec := newMemResponseWriter()
			h.rp.ServeHTTP(rec, r)
			if rec.status >= 200 && rec.status < 300 {
				h.triggerAsyncTeardown()
			}
			writeCapturedResponse(w, rec.status, rec.hdr, rec.buf.Bytes())
			return
		}
	}

	h.rp.ServeHTTP(w, r)
}

func (h *Handler) enforceConsolePolicyRequest(w http.ResponseWriter, r *http.Request) bool {
	if h.authClient == nil || h.authClient.Policies == nil {
		return false
	}
	path := r.URL.Path

	// Block self-service console switch when user/role is locked by admin.
	if path == "/users/api.php" && r.URL.Query().Get("action") == "set_html5" && r.Method == http.MethodPost {
		u, err := h.authClient.Authenticate(r)
		if err == nil && u != nil {
			pol := h.authClient.Policies.EffectivePolicy(u.Username, u.Role)
			if pol.Default != auth.ModeAny {
				w.Header().Set("Content-Type", "application/json")
				w.WriteHeader(http.StatusForbidden)
				_, _ = io.WriteString(w, `{"result":false,"message":"Console mode is locked by administrator policy (`+string(pol.Default)+`)"}`)
				return true
			}
		}
	}

	// Block HTML5 console shell & token minting when effective policy is forced native.
	isTokenMint := strings.HasPrefix(path, "/console/token_mint.php")
	isConsoleShell := path == "/console" || path == "/console/" || strings.HasPrefix(path, "/console/index.html") || strings.HasPrefix(path, "/console/console.html")
	if isConsoleShell || isTokenMint {
		u, err := h.authClient.Authenticate(r)
		if err == nil && u != nil {
			pol := h.authClient.Policies.EffectivePolicy(u.Username, u.Role)
			effective := pol.Default
			rawNodes := strings.TrimSpace(r.URL.Query().Get("nodes"))
			if rawNodes == "" {
				rawNodes = strings.TrimSpace(r.URL.Query().Get("node"))
			}
			if rawNodes != "" {
				if forcedNative, resolved := h.anyRequestedNodeForcedNative(r, rawNodes, pol); resolved {
					if forcedNative {
						effective = auth.ModeNative
					} else {
						effective = auth.ModeAny
					}
				}
			} else if proto := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("type"))); proto != "" {
				effective = pol.ModeForProtocol(proto)
			}
			if effective == auth.ModeNative {
				if isTokenMint {
					w.Header().Set("Content-Type", "application/json")
					w.WriteHeader(http.StatusForbidden)
					_, _ = io.WriteString(w, `{"result":false,"message":"HTML5 console is disabled by administrator policy (forced Native Console)."}`)
				} else {
					w.Header().Set("Content-Type", "text/html; charset=utf-8")
					w.WriteHeader(http.StatusForbidden)
					_, _ = io.WriteString(w, "<!doctype html><html><body><h3>HTML5 console is disabled by administrator policy (forced Native Console).</h3></body></html>")
				}
				return true
			}
		}
	}
	return false
}

func (h *Handler) anyRequestedNodeForcedNative(r *http.Request, rawNodes string, pol auth.ConsolePolicyEntry) (bool, bool) {
	type minNode struct {
		Console string `json:"console"`
	}
	nodes, err := auth.FetchUpstreamJSON[map[string]minNode](h.authClient, r, "/api/labs/session/nodes")
	if err != nil || nodes == nil {
		return false, false
	}
	checked := 0
	for _, id := range strings.Split(rawNodes, ",") {
		id = strings.TrimSpace(id)
		if id == "" {
			continue
		}
		n, ok := (*nodes)[id]
		if !ok {
			continue
		}
		checked++
		proto := strings.ToLower(strings.TrimSpace(n.Console))
		if proto == "" {
			proto = "telnet"
		}
		if pol.ModeForProtocol(proto) == auth.ModeNative {
			return true, true
		}
	}
	return false, checked > 0
}

func (h *Handler) modifyResponse(resp *http.Response) error {
	if resp == nil || resp.Request == nil {
		return nil
	}
	reqPath := resp.Request.URL.Path

	// Inject /ext/loader.js in-memory into HTML shells without altering disk files.
	if resp.StatusCode == http.StatusOK &&
		isInjectableHTMLPath(reqPath) &&
		strings.Contains(strings.ToLower(resp.Header.Get("Content-Type")), "text/html") &&
		resp.Header.Get("Content-Encoding") == "" {
		body, err := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
		_ = resp.Body.Close()
		if err != nil {
			return err
		}
		modified := InjectLoaderIntoHTML(body)
		resp.Body = io.NopCloser(bytes.NewReader(modified))
		resp.ContentLength = int64(len(modified))
		resp.Header.Set("Content-Length", strconv.Itoa(len(modified)))
		resp.Header.Del("ETag")
		resp.Header.Del("Last-Modified")
		resp.Header.Set("Cache-Control", "no-store, no-cache, must-revalidate")
		resp.Header.Set("Pragma", "no-cache")
		return nil
	}

	// Enrich /api/auth GET payload with enforced html5 value + console_policy metadata.
	if resp.StatusCode == http.StatusOK &&
		isAuthGet(resp.Request) &&
		h.authClient != nil &&
		h.authClient.Policies != nil &&
		strings.Contains(strings.ToLower(resp.Header.Get("Content-Type")), "application/json") &&
		resp.Header.Get("Content-Encoding") == "" {
		body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
		_ = resp.Body.Close()
		if err != nil {
			return err
		}
		modified := EnrichAuthPayload(body, h.authClient.Policies)
		resp.Body = io.NopCloser(bytes.NewReader(modified))
		resp.ContentLength = int64(len(modified))
		resp.Header.Set("Content-Length", strconv.Itoa(len(modified)))
		return nil
	}

	return nil
}

// InjectLoaderIntoHTML inserts the same-origin /ext/loader.js module tag cleanly before </body>
// (or </head> fallback) without duplicating on repeated calls.
func InjectLoaderIntoHTML(html []byte) []byte {
	if bytes.Contains(html, []byte("/ext/loader.js")) {
		return html
	}
	tag := []byte("\n\t" + LoaderTag + "\n")
	if idx := bytes.LastIndex(bytes.ToLower(html), []byte("</body>")); idx >= 0 {
		out := make([]byte, 0, len(html)+len(tag))
		out = append(out, html[:idx]...)
		out = append(out, tag...)
		out = append(out, html[idx:]...)
		return out
	}
	if idx := bytes.LastIndex(bytes.ToLower(html), []byte("</head>")); idx >= 0 {
		out := make([]byte, 0, len(html)+len(tag))
		out = append(out, html[:idx]...)
		out = append(out, tag...)
		out = append(out, html[idx:]...)
		return out
	}
	return append(html, tag...)
}

// EnrichAuthPayload injects effective console_policy and enforces html5=0/1 on GET /api/auth responses.
func EnrichAuthPayload(raw []byte, ps *auth.PolicyStore) []byte {
	var doc map[string]any
	if err := json.Unmarshal(raw, &doc); err != nil {
		return raw
	}
	data, ok := doc["data"].(map[string]any)
	if !ok {
		return raw
	}
	uname, _ := data["username"].(string)
	role, _ := data["role"].(string)
	if uname == "" {
		return raw
	}
	pol := ps.EffectivePolicy(uname, role)
	if pol.Default == auth.ModeHTML5 {
		data["html5"] = 1
	} else if pol.Default == auth.ModeNative {
		data["html5"] = 0
	}
	data["console_policy"] = map[string]any{
		"default":   pol.Default,
		"protocols": pol.Protocols,
		"locked":    pol.Default != auth.ModeAny || len(pol.Protocols) > 0,
	}
	doc["data"] = data
	out, err := json.Marshal(doc)
	if err != nil {
		return raw
	}
	return out
}

func (h *Handler) spliceWebSocket(w http.ResponseWriter, r *http.Request) {
	upConn, err := net.DialTimeout("tcp", h.upstreamAddr, 5*time.Second)
	if err != nil {
		http.Error(w, "upstream websocket unavailable", http.StatusBadGateway)
		return
	}

	hj, ok := w.(http.Hijacker)
	if !ok {
		_ = upConn.Close()
		http.Error(w, "hijack unsupported", http.StatusInternalServerError)
		return
	}
	clientConn, clientRW, err := hj.Hijack()
	if err != nil {
		_ = upConn.Close()
		return
	}

	// Preserve client IP & Host for webd console links, origin checks, and throttle logic.
	trustProxy := os.Getenv("EVE_PNET_NO_TLS") == "1"
	if clientIP := auth.ClientIP(r); clientIP != "" && (!trustProxy || r.Header.Get("X-Forwarded-For") == "") {
		r.Header.Set("X-Forwarded-For", clientIP)
	}
	if r.Host != "" && (!trustProxy || r.Header.Get("X-Forwarded-Host") == "") {
		r.Header.Set("X-Forwarded-Host", r.Host)
	}
	if !trustProxy || r.Header.Get("X-Forwarded-Proto") == "" {
		if r.TLS != nil {
			r.Header.Set("X-Forwarded-Proto", "https")
		} else {
			r.Header.Set("X-Forwarded-Proto", "http")
		}
	}
	if r.Host == "" {
		r.Host = h.upstreamAddr
	}
	if err := r.Write(upConn); err != nil {
		_ = upConn.Close()
		_ = clientConn.Close()
		return
	}

	// Flush any buffered bytes received after HTTP headers on client side before splicing.
	if n := clientRW.Reader.Buffered(); n > 0 {
		buf := make([]byte, n)
		if _, rerr := io.ReadFull(clientRW.Reader, buf); rerr == nil {
			_, _ = upConn.Write(buf)
		}
	}

	var wg sync.WaitGroup
	wg.Add(2)
	type closeWriter interface {
		CloseWrite() error
	}
	splice := func(dst net.Conn, src net.Conn) {
		defer wg.Done()
		bufPtr := copyBufPool.Get().(*[]byte)
		defer copyBufPool.Put(bufPtr)
		_, _ = io.CopyBuffer(dst, src, *bufPtr)
		if cw, ok := dst.(closeWriter); ok {
			_ = cw.CloseWrite()
		} else {
			_ = dst.Close()
		}
	}
	go splice(upConn, clientConn)
	go splice(clientConn, upConn)
	wg.Wait()
	_ = upConn.Close()
	_ = clientConn.Close()
}
