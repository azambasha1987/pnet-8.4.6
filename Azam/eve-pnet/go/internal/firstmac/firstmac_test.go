package firstmac

import (
	"strings"
	"testing"
)

func TestValidateAndGenerateMAC(t *testing.T) {
	m := GenerateVendorMAC("cisco")
	if _, err := NormalizeAndValidateMAC(m); err != nil {
		t.Fatalf("generated OUI MAC rejected: %s (%v)", m, err)
	}
	if norm, err := NormalizeAndValidateMAC("000C.29AB.CD01"); err != nil || norm != "00:0c:29:ab:cd:01" {
		t.Fatalf("Cisco dot notation failed: %s err=%v", norm, err)
	}
	if _, err := NormalizeAndValidateMAC("01:00:5e:00:00:01"); err == nil {
		t.Fatal("expected multicast MAC rejection")
	}
	if _, err := NormalizeAndValidateMAC("ff:ff:ff:ff:ff:ff"); err == nil {
		t.Fatal("expected broadcast MAC rejection")
	}
}

func TestRewriteQEMUArgsMultiNIC(t *testing.T) {
	args := []string{
		"qemu-system-x86_64",
		"-netdev", "tap,id=net0,vhost=on",
		"-device", "virtio-net-pci,netdev=net0,mac=50:00:00:01:00:00,mq=on",
		"-netdev", "tap,id=net1,vhost=on",
		"-device", "e1000,netdev=net1,mac=50:00:00:01:00:01",
	}
	rewritten := RewriteQEMUArgs(args, NodeMACs{
		Interfaces: map[string]string{
			"0": "00:0c:29:11:22:33",
			"1": "00:1b:17:44:55:66",
		},
	})
	if !strings.Contains(rewritten[4], "mac=00:0c:29:11:22:33") || !strings.Contains(rewritten[4], "mq=on") {
		t.Fatalf("net0 rewrite broke flags: %s", rewritten[4])
	}
	if !strings.Contains(rewritten[8], "mac=00:1b:17:44:55:66") {
		t.Fatalf("net1 rewrite failed: %s", rewritten[8])
	}
}

func TestHasLabAndSessionClear(t *testing.T) {
	st := NewStore(t.TempDir())
	labID := "11111111-2222-3333-4444-555555555555"
	if st.HasLab(labID) {
		t.Fatal("expected HasLab false before SetNode")
	}
	if _, err := st.SetNode(labID, "1", "00:0c:29:11:22:33", nil); err != nil {
		t.Fatal(err)
	}
	if !st.HasLab(labID) {
		t.Fatal("expected HasLab true after SetNode")
	}
	if err := st.WriteSessionMap("4022", map[string]NodeMACs{}); err != nil {
		t.Fatalf("clearing empty session map failed: %v", err)
	}
}
