package netadmin

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCollisionCheckDetectsOverlap(t *testing.T) {
	routes := []RouteEntry{
		{Source: "docker-pool", CIDR: "10.177.0.0/16"},
		{Source: "pnet0", CIDR: "192.168.1.0/24"},
	}
	res, err := CheckCollisions("10.177.5.0/24", routes, "nat0")
	if err != nil || !res.Collides {
		t.Fatalf("expected collision with docker-pool 10.177.0.0/16, got %+v err=%v", res, err)
	}
	res2, err := CheckCollisions("10.178.5.0/24", routes, "nat0")
	if err != nil || res2.Collides {
		t.Fatalf("expected non-overlapping subnet, got %+v err=%v", res2, err)
	}
}

func TestMergeDockerDaemonJSONPreservesAzamSettings(t *testing.T) {
	p := filepath.Join(t.TempDir(), "daemon.json")
	seed := `{"log-driver":"local","storage-driver":"overlay2","live-restore":true,"default-address-pools":[{"base":"10.177.0.0/16","size":24}]}`
	if err := os.WriteFile(p, []byte(seed), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := MergeDockerDaemonJSON(p, "172.22.0.0/16", ""); err != nil {
		t.Fatalf("MergeDockerDaemonJSON failed: %v", err)
	}
	b, _ := os.ReadFile(p)
	var doc map[string]any
	_ = json.Unmarshal(b, &doc)
	if doc["log-driver"] != "local" || doc["storage-driver"] != "overlay2" || doc["bip"] != "172.22.0.1/16" {
		t.Fatalf("unexpected merged daemon.json: %s", string(b))
	}
}

func TestRenderUdhcpdAndIPv6DropIn(t *testing.T) {
	conf, gw, masked, err := RenderUdhcpdConf("", "10.0.138.0/24", "1.1.1.1")
	if err != nil || gw != "10.0.138.254/24" || masked != "10.0.138.0/24" {
		t.Fatalf("RenderUdhcpdConf failed: gw=%s masked=%s err=%v", gw, masked, err)
	}
	if !strings.Contains(conf, "opt router 10.0.138.254") || !strings.Contains(conf, "start 10.0.138.10") {
		t.Fatalf("unexpected udhcpd conf:\n%s", conf)
	}

	dropIn, sysctlTxt, err := RenderIPv6DropIn(IPv6Config{
		Mode:    "static",
		Address: "2001:db8:10::5/64",
		Gateway: "2001:db8:10::1",
	})
	if err != nil {
		t.Fatalf("RenderIPv6DropIn failed: %v", err)
	}
	if !strings.Contains(dropIn, "iface pnet0 inet6 static") || !strings.Contains(sysctlTxt, "disable_ipv6 = 0") {
		t.Fatalf("unexpected IPv6 dropIn/sysctl:\n%s\n%s", dropIn, sysctlTxt)
	}
}
