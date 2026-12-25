package logicalmap

import (
	"bytes"
	"testing"
)

const testUUID = "11111111-2222-3333-4444-555555555555"

func TestSVGSanitizerStripsScriptsAndHandlers(t *testing.T) {
	dirty := []byte(`<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script><rect width="10" height="10" onclick="evil()"/><a href="javascript:alert(2)"><text>X</text></a></svg>`)
	clean, err := SanitizeSVG(dirty)
	if err != nil {
		t.Fatalf("SanitizeSVG failed: %v", err)
	}
	if bytes.Contains(bytes.ToLower(clean), []byte("<script")) ||
		bytes.Contains(bytes.ToLower(clean), []byte("onclick")) ||
		bytes.Contains(bytes.ToLower(clean), []byte("javascript:")) ||
		bytes.Contains(clean, []byte("_xmlns")) ||
		!bytes.Contains(clean, []byte(`xmlns="http://www.w3.org/2000/svg"`)) {
		t.Fatalf("SVG sanitization or xmlns integrity failed: %s", string(clean))
	}
}

func TestHotspotsAndImageRoundTrip(t *testing.T) {
	st := NewStore(t.TempDir())
	pngHdr := []byte{0x89, 'P', 'N', 'G', 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 1}
	tab, err := st.SaveTabImage(testUUID, "phys", "Physical", pngHdr)
	if err != nil || tab.ContentType != "image/png" {
		t.Fatalf("SaveTabImage failed: %+v err=%v", tab, err)
	}
	_, err = st.SaveHotspots(testUUID, "phys", "Physical", []Hotspot{
		{Kind: "node", NodeID: "1", Label: "R1", X: 10, Y: 20, Width: 5, Height: 5},
		{Kind: "custom", URL: "telnet://10.0.0.1:3001", Label: "OOB", X: 30, Y: 40, Width: 5, Height: 5},
	})
	if err != nil {
		t.Fatalf("SaveHotspots failed: %v", err)
	}
	if _, err := ValidateHotspots([]Hotspot{{Kind: "custom", URL: "javascript:alert(1)", X: 1, Y: 1, Width: 5, Height: 5}}); err == nil {
		t.Fatal("expected javascript: scheme rejection")
	}
}
