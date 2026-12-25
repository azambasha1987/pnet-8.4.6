package main

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"eve-pnet/internal/auth"
	"eve-pnet/internal/dockerext"
	"eve-pnet/internal/linkprobe"
)

func newTestLinkServer(upstreamURL string) *server {
	ac := auth.NewClient(upstreamURL, "")
	return &server{
		auth:    ac,
		linkMgr: linkprobe.NewManager(),
		docker:  dockerext.NewClient("/nonexistent/docker.sock"),
	}
}

func TestHandleLinkInfoSecurityGuards(t *testing.T) {
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/auth":
			cookie, _ := r.Cookie("token")
			if cookie == nil || cookie.Value != "valid-tok" {
				w.WriteHeader(http.StatusUnauthorized)
				return
			}
			w.Write([]byte(`{"code":200,"status":"success","data":{"username":"admin","role":"0","pod":0,"lab":"11111111-2222-3333-4444-555555555555","session":"4022"}}`))
		case "/api/labs/session/info":
			w.Write([]byte(`{"code":200,"status":"success","data":{"id":"11111111-2222-3333-4444-555555555555","session":4022,"lock":0}}`))
		case "/api/labs/session/nodes":
			w.Write([]byte(`{"code":200,"status":"success","data":{"1":{"id":1,"session":4022,"name":"R1","console":"telnet"}}}`))
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer up.Close()

	srv := newTestLinkServer(up.URL)

	// 1. Unauthenticated -> 401
	req1 := httptest.NewRequest(http.MethodGet, "/api/ext/link-info?iface=vunl4022_0", nil)
	rec1 := httptest.NewRecorder()
	srv.handleLinkInfo(rec1, req1)
	if rec1.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401 unauthenticated, got %d", rec1.Code)
	}

	// 2. Traversal in iface -> 400
	req2 := httptest.NewRequest(http.MethodGet, "/api/ext/link-info?iface=../../etc/passwd", nil)
	req2.AddCookie(&http.Cookie{Name: "token", Value: "valid-tok"})
	rec2 := httptest.NewRecorder()
	srv.handleLinkInfo(rec2, req2)
	if rec2.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 on invalid iface, got %d (%s)", rec2.Code, rec2.Body.String())
	}

	// 3. Invalid sat_ip -> 400
	req3 := httptest.NewRequest(http.MethodGet, "/api/ext/link-info?iface=vunl4022_0&sat_ip=1.2.3.4%3Brm", nil)
	req3.AddCookie(&http.Cookie{Name: "token", Value: "valid-tok"})
	rec3 := httptest.NewRecorder()
	srv.handleLinkInfo(rec3, req3)
	if rec3.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 on invalid sat_ip, got %d", rec3.Code)
	}

	// 4. Valid local iface -> 200
	req4 := httptest.NewRequest(http.MethodGet, "/api/ext/link-info?iface=vunl4022_0", nil)
	req4.AddCookie(&http.Cookie{Name: "token", Value: "valid-tok"})
	rec4 := httptest.NewRecorder()
	srv.handleLinkInfo(rec4, req4)
	if rec4.Code != http.StatusOK {
		t.Fatalf("expected 200 on valid iface, got %d (%s)", rec4.Code, rec4.Body.String())
	}

	// 5. Cross-lab session iface -> 403
	req5 := httptest.NewRequest(http.MethodGet, "/api/ext/link-info?iface=vunl9999_0", nil)
	req5.AddCookie(&http.Cookie{Name: "token", Value: "valid-tok"})
	rec5 := httptest.NewRecorder()
	srv.handleLinkInfo(rec5, req5)
	if rec5.Code != http.StatusForbidden {
		t.Fatalf("expected 403 on cross-lab iface, got %d (%s)", rec5.Code, rec5.Body.String())
	}
}
