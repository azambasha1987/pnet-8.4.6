package common

import (
	"path/filepath"
	"testing"
)

func TestSafeJoinPreventsTraversal(t *testing.T) {
	base := filepath.Join(t.TempDir(), "root")
	if _, err := SafeJoin(base, "..", "etc", "passwd"); err == nil {
		t.Fatal("expected traversal error")
	}
	if _, err := SafeJoin(base, "sub/../ok"); err != nil {
		t.Fatalf("unexpected error on normalized child: %v", err)
	}
}

func TestValidators(t *testing.T) {
	if !ValidUUID("11111111-2222-3333-4444-555555555555") {
		t.Fatal("expected valid UUID")
	}
	if ValidUUID("not-a-uuid") {
		t.Fatal("rejected invalid UUID failed")
	}
	if !ValidSafeName("BGP-Fault_01") || ValidSafeName("../evil") || ValidSafeName("bad/name") {
		t.Fatal("ValidSafeName behaved unexpectedly")
	}
	if !ValidNodeID("12") || ValidNodeID("12abc") {
		t.Fatal("ValidNodeID behaved unexpectedly")
	}
}

func TestAtomicJSONRoundTrip(t *testing.T) {
	p := filepath.Join(t.TempDir(), "nested", "state.json")
	in := map[string]int{"timeout": 90}
	if err := AtomicWriteJSON(p, in, 0o640); err != nil {
		t.Fatalf("AtomicWriteJSON failed: %v", err)
	}
	var out map[string]int
	if err := ReadJSONFile(p, &out); err != nil {
		t.Fatalf("ReadJSONFile failed: %v", err)
	}
	if out["timeout"] != 90 {
		t.Fatalf("unexpected value: %v", out)
	}
}
