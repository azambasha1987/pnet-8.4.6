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
	"testing"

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
