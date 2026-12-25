package auth

import (
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"testing"
)

func TestPolicyHierarchy(t *testing.T) {
	ps := &PolicyStore{
		path:  filepath.Join(t.TempDir(), "policy.json"),
		Users: make(map[string]ConsolePolicyEntry),
		Roles: make(map[string]ConsolePolicyEntry),
	}
	if err := ps.SetPolicy("role", "editor", ConsolePolicyEntry{
		Default:   ModeHTML5,
		Protocols: map[string]Mode{"vnc": ModeNative},
	}, "admin"); err != nil {
		t.Fatalf("SetPolicy role failed: %v", err)
	}
	if err := ps.SetPolicy("user", "alice", ConsolePolicyEntry{
		Default:   ModeAny,
		Protocols: map[string]Mode{"telnet": ModeHTML5},
	}, "admin"); err != nil {
		t.Fatalf("SetPolicy user failed: %v", err)
	}

	eff := ps.EffectivePolicy("alice", "editor")
	if eff.ModeForProtocol("telnet") != ModeHTML5 {
		t.Fatalf("expected telnet=html5, got %s", eff.ModeForProtocol("telnet"))
	}
	if eff.ModeForProtocol("vnc") != ModeNative {
		t.Fatalf("expected inherited role rule vnc=native, got %s", eff.ModeForProtocol("vnc"))
	}
	if ps.SetPolicy("user", "alice", ConsolePolicyEntry{
		Default:   ModeAny,
		Protocols: map[string]Mode{"badproto": ModeHTML5},
	}, "admin") == nil {
		t.Fatal("expected unsupported protocol rejection")
	}
}

func TestAuthenticateTTLAndBoundedCache(t *testing.T) {
	hits := 0
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits++
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"code":200,"data":{"username":"admin","role":"admin","pod":0,"html5":1}}`))
	}))
	defer srv.Close()

	c := NewClient(srv.URL, filepath.Join(t.TempDir(), "policy.json"))
	req := httptest.NewRequest(http.MethodGet, "/api/ext/configsets", nil)
	req.Header.Set("Cookie", "token=abc123")

	for i := 0; i < 3; i++ {
		u, err := c.Authenticate(req)
		if err != nil || u.Username != "admin" {
			t.Fatalf("Authenticate attempt %d failed: %v", i, err)
		}
	}
	if !IsAdmin(&UserInfo{Username: "admin", Role: "0"}) || !CanEdit(&UserInfo{Username: "admin", Role: "0"}) {
		t.Fatal("expected PNETLab 8.4.1 role '0' to have admin and edit privileges")
	}
	if IsAdmin(&UserInfo{Username: "guest", Role: "readonly"}) || CanEdit(&UserInfo{Username: "guest", Role: "readonly"}) {
		t.Fatal("readonly user must not have admin/edit privileges")
	}
	if hits != 1 {
		t.Fatalf("expected cached /api/auth lookup (1 upstream hit), got %d", hits)
	}
}
