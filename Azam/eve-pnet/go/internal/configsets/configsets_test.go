package configsets

import (
	"testing"
)

const testLabUUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

func TestConfigSetCRUDAndPackRoundTrip(t *testing.T) {
	st := NewStore(t.TempDir(), nil)
	if err := st.CreateSet(testLabUUID, "Base-BGP", map[string]string{
		"1": "hostname R1\nrouter bgp 65001\n",
		"2": "hostname R2\nrouter bgp 65002\n",
	}); err != nil {
		t.Fatalf("CreateSet failed: %v", err)
	}
	if err := st.RenameSet(testLabUUID, "Base-BGP", "OSPF-Base"); err != nil {
		t.Fatalf("RenameSet failed: %v", err)
	}
	nodes := map[string]NodeSummary{
		"1": {ID: "1", Name: "R1", Tags: []string{"core"}},
		"2": {ID: "2", Name: "R2", Tags: []string{"edge"}},
	}
	if !MatchTag(nodes["1"], "CORE") || MatchTag(nodes["2"], "core") {
		t.Fatal("tag matching mismatch")
	}

	zipBytes, err := st.ExportPackZip(testLabUUID, "OSPF-Base", nodes)
	if err != nil {
		t.Fatalf("ExportPackZip failed: %v", err)
	}
	warnings, err := st.ImportPackZip(testLabUUID, "Imported-Set", zipBytes, nodes)
	if err != nil || len(warnings) != 0 {
		t.Fatalf("ImportPackZip failed: %v warnings=%v", err, warnings)
	}
	got, err := st.ReadSetConfigs(testLabUUID, "Imported-Set")
	if err != nil || got["1"] == "" || got["2"] == "" {
		t.Fatalf("expected imported configs for nodes 1 and 2, got %+v err=%v", got, err)
	}

	diff := DiffConfigs("hostname R1\nno shutdown\n", "hostname R1\nshutdown\n")
	if len(diff) < 3 {
		t.Fatalf("expected non-empty LCS diff, got %+v", diff)
	}
}
