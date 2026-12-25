package proxy

import (
	"bytes"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"eve-pnet/internal/auth"
)

func TestInjectLoaderIntoHTML(t *testing.T) {
	orig := []byte("<html><body><h1>PNETLab</h1></body></html>")
	once := InjectLoaderIntoHTML(orig)
	if !bytes.Contains(once, []byte(LoaderTag)) {
		t.Fatal("expected loader tag injected")
	}
	twice := InjectLoaderIntoHTML(once)
	if !bytes.Equal(once, twice) {
		t.Fatal("injection must be idempotent")
	}
}

func TestEnrichAuthPayloadLocksHTML5(t *testing.T) {
	ps := auth.NewClient("", filepath.Join(t.TempDir(), "policy.json")).Policies
	_ = ps.SetPolicy("user", "labuser", auth.ConsolePolicyEntry{Default: auth.ModeNative}, "admin")
	in := []byte(`{"code":200,"data":{"username":"labuser","role":"editor","html5":1}}`)
	out := EnrichAuthPayload(in, ps)
	var doc map[string]any
	if err := json.Unmarshal(out, &doc); err != nil {
		t.Fatalf("unmarshal failed: %v", err)
	}
	data := doc["data"].(map[string]any)
	if int(data["html5"].(float64)) != 0 {
		t.Fatalf("expected forced native html5=0, got %v", data["html5"])
	}
}

func TestWebSocketSpliceRoundTrip(t *testing.T) {
	upLn, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer upLn.Close()

	go func() {
		conn, err := upLn.Accept()
		if err != nil {
			return
		}
		defer conn.Close()
		buf := make([]byte, 512)
		_, _ = conn.Read(buf)
		_, _ = io.WriteString(conn, "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\nPING")
		n, _ := conn.Read(buf)
		if n > 0 {
			_, _ = conn.Write(buf[:n])
		}
	}()

	prx, err := New("http://"+upLn.Addr().String(), nil)
	if err != nil {
		t.Fatal(err)
	}
	front := httptest.NewServer(prx)
	defer front.Close()

	rawConn, err := net.Dial("tcp", strings.TrimPrefix(front.URL, "http://"))
	if err != nil {
		t.Fatal(err)
	}
	defer rawConn.Close()

	_, _ = io.WriteString(rawConn, "GET /telnet/ HTTP/1.1\r\nHost: localhost\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n")
	resp := make([]byte, 512)
	n, err := rawConn.Read(resp)
	if err != nil || !strings.Contains(string(resp[:n]), "101 Switching Protocols") {
		t.Fatalf("expected 101 upgrade, got %q err=%v", string(resp[:n]), err)
	}
	_, _ = io.WriteString(rawConn, "HELLO")
	n2, _ := rawConn.Read(resp)
	if !strings.Contains(string(resp[:n2]), "HELLO") {
		t.Fatalf("expected echoed WS payload, got %q", string(resp[:n2]))
	}
}

func TestReverseProxyPreservesForwardedHost(t *testing.T) {
	var seenHost, seenXFH string
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenHost = r.Host
		seenXFH = r.Header.Get("X-Forwarded-Host")
		w.WriteHeader(http.StatusOK)
	}))
	defer up.Close()

	prx, err := New(up.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	req := httptest.NewRequest(http.MethodGet, "https://192.168.1.23/api/labs/session/nodes", nil)
	req.Host = "192.168.1.23"
	rec := httptest.NewRecorder()
	prx.ServeHTTP(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("unexpected status: %d", rec.Code)
	}
	if seenHost != "192.168.1.23" || seenXFH != "192.168.1.23" {
		t.Fatalf("expected upstream Host and X-Forwarded-Host 192.168.1.23, got Host=%q X-Forwarded-Host=%q", seenHost, seenXFH)
	}
}

func TestIsInjectableHTMLPath(t *testing.T) {
	for _, yes := range []string{
		"/", "/index.html", "/main", "/main/", "/main/index.html", "/main/workspace",
		"/lab", "/lab/", "/lab/topology", "/lab/topology/", "/lab/view",
		"/themes/default/", "/themes/default/index.html", "/themes/custom/",
		"/console", "/console/", "/console/console.html",
	} {
		if !isInjectableHTMLPath(yes) {
			t.Fatalf("expected %q to be injectable", yes)
		}
	}
	for _, no := range []string{
		"/api/labs", "/lab/api.php", "/themes/default/css/style.css", "/ext/loader.js",
		"/console/http/index.html", "/console/captures.html", "/status/api.php", "/images/logo.png",
	} {
		if isInjectableHTMLPath(no) {
			t.Fatalf("expected %q NOT to be injectable", no)
		}
	}
}

func TestProxyInjectsLabTopologyAndStripsConditionalHeaders(t *testing.T) {
	var seenIMS, seenINM string
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenIMS = r.Header.Get("If-Modified-Since")
		seenINM = r.Header.Get("If-None-Match")
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("ETag", `"stale"`)
		_, _ = io.WriteString(w, "<html><body><div id='pnq-lab-page'></div></body></html>")
	}))
	defer up.Close()

	prx, err := New(up.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	req := httptest.NewRequest(http.MethodGet, "https://192.168.1.23/lab/topology", nil)
	req.Header.Set("If-Modified-Since", "Thu, 01 Jan 2099 00:00:00 GMT")
	req.Header.Set("If-None-Match", `"stale"`)
	rec := httptest.NewRecorder()
	prx.ServeHTTP(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("unexpected status: %d", rec.Code)
	}
	if seenIMS != "" || seenINM != "" {
		t.Fatalf("expected conditional headers stripped, got IMS=%q INM=%q", seenIMS, seenINM)
	}
	if !strings.Contains(rec.Header().Get("Cache-Control"), "no-store") {
		t.Fatalf("expected Cache-Control no-store, got %q", rec.Header().Get("Cache-Control"))
	}
	if !strings.Contains(rec.Body.String(), LoaderTag) {
		t.Fatalf("expected LoaderTag injected on /lab/topology, got %q", rec.Body.String())
	}
}

func TestProxySingleflightCoalescesReadPolls(t *testing.T) {
	var hits atomic.Int32
	gate := make(chan struct{})
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		<-gate
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, `{"code":200,"status":"success"}`)
	}))
	defer up.Close()

	prx, err := New(up.URL, nil)
	if err != nil {
		t.Fatal(err)
	}

	var wg sync.WaitGroup
	for i := 0; i < 4; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			req := httptest.NewRequest(http.MethodGet, "https://localhost/api/labs/session/linkstats", nil)
			req.Header.Set("Cookie", "pnetlab_session=abc")
			rec := httptest.NewRecorder()
			prx.ServeHTTP(rec, req)
			if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), `"success"`) {
				t.Errorf("unexpected response: code=%d body=%q", rec.Code, rec.Body.String())
			}
		}()
	}
	time.Sleep(40 * time.Millisecond)
	close(gate)
	wg.Wait()
	if hits.Load() != 1 {
		t.Fatalf("expected singleflight to coalesce 4 simultaneous polls into 1 upstream call, got %d", hits.Load())
	}
}

func TestProxyNodeEditSyncHookAndWriteSerialization(t *testing.T) {
	var inFlight, maxConcurrent atomic.Int32
	var events []string
	var evMu sync.Mutex
	record := func(ev string) {
		evMu.Lock()
		events = append(events, ev)
		evMu.Unlock()
	}

	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/labs/session/info" {
			w.WriteHeader(http.StatusOK)
			_, _ = io.WriteString(w, `{"code":200,"data":{"path":"/Folder/demo.unl"}}`)
			return
		}
		cur := inFlight.Add(1)
		for {
			prev := maxConcurrent.Load()
			if cur <= prev || maxConcurrent.CompareAndSwap(prev, cur) {
				break
			}
		}
		time.Sleep(25 * time.Millisecond)
		inFlight.Add(-1)
		w.WriteHeader(http.StatusOK)
		_, _ = io.WriteString(w, `{"code":200}`)
	}))
	defer up.Close()

	prx, err := New(up.URL, auth.NewClient(up.URL, ""))
	if err != nil {
		t.Fatal(err)
	}
	var syncedPaths []string
	prx.Hooks.OnNodeEditSync = func(targetPath string) {
		evMu.Lock()
		syncedPaths = append(syncedPaths, targetPath)
		evMu.Unlock()
		record("sync-hook-done")
	}
	teardownDone := make(chan struct{}, 1)
	prx.Hooks.OnLabTeardown = func() {
		record("teardown-hook-done")
		select {
		case teardownDone <- struct{}{}:
		default:
		}
	}

	// Sequential write serialization check + synchronous hook before returning to caller
	var wg sync.WaitGroup
	for _, p := range []string{"/api/labs/session/nodes/edit", "/api/labs/session/nodes/edit"} {
		wg.Add(1)
		go func(path string) {
			defer wg.Done()
			req := httptest.NewRequest(http.MethodPost, "https://localhost"+path, strings.NewReader(`{}`))
			req.Header.Set("Cookie", "pnetlab_session=lab1")
			rec := httptest.NewRecorder()
			prx.ServeHTTP(rec, req)
			record("http-returned")
		}(p)
	}
	wg.Wait()
	if maxConcurrent.Load() != 1 {
		t.Fatalf("expected session writes serialized to concurrency 1, got %d", maxConcurrent.Load())
	}
	if len(events) < 4 || events[0] != "sync-hook-done" || events[1] != "http-returned" {
		t.Fatalf("expected sync hook before HTTP return, got %v", events)
	}
	if len(syncedPaths) != 2 || syncedPaths[0] != "/opt/unetlab/labs/Folder/demo.unl" || syncedPaths[1] != "/opt/unetlab/labs/Folder/demo.unl" {
		t.Fatalf("expected targeted lab path passed to OnNodeEditSync, got %v", syncedPaths)
	}

	// Teardown trigger check
	reqStop := httptest.NewRequest(http.MethodPost, "https://localhost/api/labs/session/nodes/stop", strings.NewReader(`{}`))
	recStop := httptest.NewRecorder()
	prx.ServeHTTP(recStop, reqStop)
	select {
	case <-teardownDone:
	case <-time.After(1 * time.Second):
		t.Fatal("expected async teardown hook on nodes/stop")
	}
}

func TestResolveLabUNLPath(t *testing.T) {
	cases := []struct {
		name string
		sess *auth.LabSession
		want string
	}{
		{"nil session", nil, ""},
		{"empty session", &auth.LabSession{}, ""},
		{"relative unl path", &auth.LabSession{Path: "/Folder/demo.unl"}, "/opt/unetlab/labs/Folder/demo.unl"},
		{"dir plus filename", &auth.LabSession{Path: "/Folder", Filename: "demo.unl"}, "/opt/unetlab/labs/Folder/demo.unl"},
		{"dir plus bare filename", &auth.LabSession{Path: "Folder", Filename: "demo"}, "/opt/unetlab/labs/Folder/demo.unl"},
		{"filename only", &auth.LabSession{Filename: "demo.unl"}, "/opt/unetlab/labs/demo.unl"},
		{"absolute under labs", &auth.LabSession{Path: "/opt/unetlab/labs/A/B.unl"}, "/opt/unetlab/labs/A/B.unl"},
		{"traversal rejected", &auth.LabSession{Path: "../../etc/passwd.unl"}, ""},
		{"mid traversal rejected", &auth.LabSession{Path: "/A/../B.unl"}, ""},
		{"backslash rejected", &auth.LabSession{Path: `/Folder\demo.unl`}, ""},
		{"non unl rejected", &auth.LabSession{Path: "/Folder/notlab.txt"}, ""},
	}
	for _, tc := range cases {
		if got := resolveLabUNLPath(tc.sess); got != tc.want {
			t.Errorf("%s: resolveLabUNLPath(%+v) = %q, want %q", tc.name, tc.sess, got, tc.want)
		}
	}
}
