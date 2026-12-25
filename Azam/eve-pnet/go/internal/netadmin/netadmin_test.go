package netadmin

import (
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

func TestRenderUdhcpdConf(t *testing.T) {
	conf, gw, masked, err := RenderUdhcpdConf("", "10.0.138.0/24", "1.1.1.1")
	if err != nil || gw != "10.0.138.254/24" || masked != "10.0.138.0/24" {
		t.Fatalf("RenderUdhcpdConf failed: gw=%s masked=%s err=%v", gw, masked, err)
	}
	if !strings.Contains(conf, "opt router 10.0.138.254") || !strings.Contains(conf, "start 10.0.138.10") {
		t.Fatalf("unexpected udhcpd conf:\n%s", conf)
	}
}
