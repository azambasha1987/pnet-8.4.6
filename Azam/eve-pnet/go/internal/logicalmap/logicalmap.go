package logicalmap

import (
	"bytes"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/common"
)

const MaxImageBytes = 10 << 20 // 10 MiB hard limit

var (
	allowedSchemes = map[string]bool{
		"telnet": true,
		"ssh":    true,
		"rdp":    true,
		"vnc":    true,
		"spice":  true,
		"http":   true,
		"https":  true,
	}
	blockedSVGTags = map[string]bool{
		"script": true, "foreignobject": true, "iframe": true, "object": true,
		"embed": true, "animate": true, "animatemotion": true, "animatetransform": true,
		"set": true, "style": true, "link": true, "meta": true, "base": true,
	}
)

func stripControlAndSpace(s string) string {
	var b strings.Builder
	b.Grow(len(s))
	for i := 0; i < len(s); i++ {
		c := s[i]
		if c > 0x20 && c != 0x7f {
			b.WriteByte(c)
		}
	}
	return strings.ToLower(b.String())
}

// Hotspot defines an interactive node or custom-URL region placed over a logical map image.
type Hotspot struct {
	ID      string  `json:"id"`
	Kind    string  `json:"kind"`              // "node" | "custom"
	NodeID  string  `json:"node_id,omitempty"` // PNETLab node ID when Kind=="node"
	Label   string  `json:"label"`
	URL     string  `json:"url,omitempty"` // External link when Kind=="custom"
	X       float64 `json:"x"`             // Normalized 0..100 percentage
	Y       float64 `json:"y"`
	Width   float64 `json:"width"`
	Height  float64 `json:"height"`
	Color   string  `json:"color,omitempty"`
}

// DiagramTab represents one named diagram page (e.g. "Physical", "L3 Routing").
type DiagramTab struct {
	TabID       string    `json:"tab_id"`
	Title       string    `json:"title"`
	ImageFile   string    `json:"image_file"`
	ContentType string    `json:"content_type"` // "image/svg+xml" | "image/png" | "image/jpeg"
	Hotspots    []Hotspot `json:"hotspots"`
	UpdatedAt   string    `json:"updated_at"`
}

// LabDiagrams stores all logical topology tabs for a lab UUID.
type LabDiagrams struct {
	LabID     string       `json:"lab_id"`
	ActiveTab string       `json:"active_tab"`
	Tabs      []DiagramTab `json:"tabs"`
}

// Store manages logical topology diagrams & hotspots per lab.
type Store struct {
	baseDir string
	mu      sync.Mutex
}

// NewStore creates a logicalmap store backed by baseDir.
func NewStore(baseDir string) *Store {
	if baseDir == "" {
		baseDir = filepath.Join(common.DataRoot, "logicalmap")
	}
	return &Store{baseDir: baseDir}
}

func (s *Store) labDir(labID string) (string, error) {
	if !common.ValidUUID(labID) {
		return "", errors.New("invalid lab UUID")
	}
	return common.SafeJoin(s.baseDir, strings.ToLower(strings.TrimSpace(labID)))
}

// DetectAndSanitizeImage validates magic bytes (PNG/JPEG) or strictly sanitizes SVG markup.
func DetectAndSanitizeImage(raw []byte) ([]byte, string, string, error) {
	if len(raw) == 0 || len(raw) > MaxImageBytes {
		return nil, "", "", errors.New("image empty or exceeds 10 MiB limit")
	}
	if len(raw) >= 8 && bytes.Equal(raw[:8], []byte{0x89, 'P', 'N', 'G', 0x0d, 0x0a, 0x1a, 0x0a}) {
		return raw, "image/png", ".png", nil
	}
	if len(raw) >= 3 && raw[0] == 0xFF && raw[1] == 0xD8 && raw[2] == 0xFF {
		return raw, "image/jpeg", ".jpg", nil
	}
	trimmed := bytes.TrimSpace(raw)
	low := bytes.ToLower(trimmed)
	if bytes.Contains(low, []byte("<svg")) {
		clean, err := SanitizeSVG(trimmed)
		if err != nil {
			return nil, "", "", err
		}
		return clean, "image/svg+xml", ".svg", nil
	}
	return nil, "", "", errors.New("unsupported image format (only sanitized SVG, PNG, and JPEG accepted)")
}

// SanitizeSVG parses XML tokens and writes sanitized XML directly (preserving standard xmlns
// without encoding/xml's _xmlns mangling) while stripping dangerous tags, on* handlers, and javascript: URIs.
func SanitizeSVG(raw []byte) ([]byte, error) {
	dec := xml.NewDecoder(bytes.NewReader(raw))
	var out bytes.Buffer

	skipDepth := 0
	sawSVG := false
	for {
		tok, err := dec.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, fmt.Errorf("invalid SVG XML: %w", err)
		}
		switch t := tok.(type) {
		case xml.Directive:
			continue
		case xml.ProcInst:
			continue
		case xml.StartElement:
			name := strings.ToLower(t.Name.Local)
			if skipDepth > 0 || blockedSVGTags[name] {
				skipDepth++
				continue
			}
			if name == "svg" {
				sawSVG = true
			}
			out.WriteByte('<')
			out.WriteString(t.Name.Local)
			hasXMLNS := false
			for _, a := range t.Attr {
				al := strings.ToLower(a.Name.Local)
				sp := strings.ToLower(a.Name.Space)
				if strings.HasPrefix(al, "on") || sp == "_xmlns" || al == "_xmlns" {
					continue
				}
				valNorm := stripControlAndSpace(a.Value)
				if al == "href" || al == "xlink:href" || al == "src" {
					if strings.HasPrefix(valNorm, "javascript:") || strings.HasPrefix(valNorm, "vbscript:") ||
						(strings.HasPrefix(valNorm, "data:") &&
							!strings.HasPrefix(valNorm, "data:image/png;base64,") &&
							!strings.HasPrefix(valNorm, "data:image/jpeg;base64,") &&
							!strings.HasPrefix(valNorm, "data:image/gif;base64,") &&
							!strings.HasPrefix(valNorm, "data:image/webp;base64,")) {
						continue
					}
				}
				if al == "style" && (strings.Contains(valNorm, "javascript:") || strings.Contains(valNorm, "expression(") || strings.Contains(valNorm, "@import") || strings.Contains(valNorm, "url(")) {
					continue
				}
				if al == "xmlns" && a.Name.Space == "" {
					hasXMLNS = true
				}
				attrName := a.Name.Local
				if a.Name.Space == "xlink" || strings.HasSuffix(a.Name.Space, "xlink") {
					attrName = "xlink:" + a.Name.Local
				} else if a.Name.Space == "xmlns" {
					attrName = "xmlns:" + a.Name.Local
				}
				out.WriteByte(' ')
				out.WriteString(attrName)
				out.WriteString(`="`)
				_ = xml.EscapeText(&out, []byte(a.Value))
				out.WriteByte('"')
			}
			if name == "svg" && !hasXMLNS {
				out.WriteString(` xmlns="http://www.w3.org/2000/svg"`)
			}
			out.WriteByte('>')
		case xml.EndElement:
			name := strings.ToLower(t.Name.Local)
			if skipDepth > 0 {
				skipDepth--
				continue
			}
			if blockedSVGTags[name] {
				continue
			}
			out.WriteString("</")
			out.WriteString(t.Name.Local)
			out.WriteByte('>')
		case xml.CharData:
			if skipDepth == 0 {
				_ = xml.EscapeText(&out, t)
			}
		}
	}
	if !sawSVG {
		return nil, errors.New("SVG payload missing root <svg> element")
	}
	return out.Bytes(), nil
}

// ValidateHotspots validates node references and external custom URL schemes.
func ValidateHotspots(items []Hotspot) ([]Hotspot, error) {
	out := make([]Hotspot, 0, len(items))
	for _, h := range items {
		if h.Kind != "node" && h.Kind != "custom" {
			return nil, errors.New("hotspot kind must be 'node' or 'custom'")
		}
		if h.Kind == "node" {
			if !common.ValidNodeID(h.NodeID) {
				return nil, errors.New("invalid node_id on node hotspot")
			}
		} else {
			scheme, _, found := strings.Cut(strings.ToLower(strings.TrimSpace(h.URL)), ":")
			if !found || !allowedSchemes[scheme] {
				return nil, errors.New("custom URL scheme rejected")
			}
		}
		if h.X < 0 || h.X > 100 || h.Y < 0 || h.Y > 100 || h.Width <= 0 || h.Width > 100 || h.Height <= 0 || h.Height > 100 {
			return nil, errors.New("hotspot coordinates must be normalized percentages 0..100")
		}
		if h.ID == "" {
			h.ID = "hs_" + common.RandomHex(4)
		}
		out = append(out, h)
	}
	return out, nil
}

func (s *Store) indexPath(labID string) (string, error) {
	ld, err := s.labDir(labID)
	if err != nil {
		return "", err
	}
	return filepath.Join(ld, "diagrams.json"), nil
}

// Get returns all diagram tabs & hotspots for a lab.
func (s *Store) Get(labID string) (LabDiagrams, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	ip, err := s.indexPath(labID)
	if err != nil {
		return LabDiagrams{}, err
	}
	var doc LabDiagrams
	if err := common.ReadJSONFile(ip, &doc); err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return LabDiagrams{LabID: labID, Tabs: []DiagramTab{}}, nil
		}
		return LabDiagrams{}, err
	}
	if doc.Tabs == nil {
		doc.Tabs = []DiagramTab{}
	}
	return doc, nil
}

// SaveTabImage stores a sanitized SVG/PNG/JPEG for tabID (creating the tab if absent).
func (s *Store) SaveTabImage(labID, tabID, title string, raw []byte) (DiagramTab, error) {
	cleanBytes, ctype, ext, err := DetectAndSanitizeImage(raw)
	if err != nil {
		return DiagramTab{}, err
	}
	if tabID == "" {
		tabID = "tab_" + common.RandomHex(4)
	}
	if !common.ValidSafeName(tabID) {
		return DiagramTab{}, errors.New("invalid tab_id")
	}
	if strings.TrimSpace(title) == "" {
		title = "Logical Map"
	}

	s.mu.Lock()
	defer s.mu.Unlock()
	ld, err := s.labDir(labID)
	if err != nil {
		return DiagramTab{}, err
	}
	fname := tabID + ext
	imgPath, err := common.SafeJoin(ld, fname)
	if err != nil {
		return DiagramTab{}, err
	}
	if err := common.AtomicWriteFile(imgPath, cleanBytes, 0o640); err != nil {
		return DiagramTab{}, err
	}

	ip := filepath.Join(ld, "diagrams.json")
	var doc LabDiagrams
	if err := common.ReadJSONFile(ip, &doc); err != nil {
		doc = LabDiagrams{LabID: labID, Tabs: []DiagramTab{}}
	}
	updated := DiagramTab{
		TabID:       tabID,
		Title:       title,
		ImageFile:   fname,
		ContentType: ctype,
		Hotspots:    []Hotspot{},
		UpdatedAt:   time.Now().UTC().Format(time.RFC3339),
	}
	replaced := false
	for i, t := range doc.Tabs {
		if t.TabID == tabID {
			if t.ImageFile != "" && t.ImageFile != fname {
				if oldP, oerr := common.SafeJoin(ld, t.ImageFile); oerr == nil {
					_ = os.Remove(oldP)
				}
			}
			updated.Hotspots = t.Hotspots
			doc.Tabs[i] = updated
			replaced = true
			break
		}
	}
	if !replaced {
		doc.Tabs = append(doc.Tabs, updated)
	}
	if doc.ActiveTab == "" {
		doc.ActiveTab = tabID
	}
	if err := common.AtomicWriteJSON(ip, doc, 0o640); err != nil {
		return DiagramTab{}, err
	}
	return updated, nil
}

// SaveHotspots replaces the hotspot array for tabID.
func (s *Store) SaveHotspots(labID, tabID, title string, hotspots []Hotspot) (LabDiagrams, error) {
	if !common.ValidSafeName(tabID) {
		return LabDiagrams{}, errors.New("invalid tab_id")
	}
	validHS, err := ValidateHotspots(hotspots)
	if err != nil {
		return LabDiagrams{}, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	ip, err := s.indexPath(labID)
	if err != nil {
		return LabDiagrams{}, err
	}
	var doc LabDiagrams
	if err := common.ReadJSONFile(ip, &doc); err != nil {
		return LabDiagrams{}, errors.New("diagram tab not found")
	}
	found := false
	for i, t := range doc.Tabs {
		if t.TabID == tabID {
			if strings.TrimSpace(title) != "" {
				t.Title = title
			}
			t.Hotspots = validHS
			t.UpdatedAt = time.Now().UTC().Format(time.RFC3339)
			doc.Tabs[i] = t
			found = true
			break
		}
	}
	if !found {
		return LabDiagrams{}, errors.New("diagram tab not found")
	}
	if err := common.AtomicWriteJSON(ip, doc, 0o640); err != nil {
		return LabDiagrams{}, err
	}
	return doc, nil
}

// DeleteTab removes a diagram tab and its backing image file.
func (s *Store) DeleteTab(labID, tabID string) error {
	if !common.ValidSafeName(tabID) {
		return errors.New("invalid tab_id")
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	ld, err := s.labDir(labID)
	if err != nil {
		return err
	}
	ip := filepath.Join(ld, "diagrams.json")
	var doc LabDiagrams
	if err := common.ReadJSONFile(ip, &doc); err != nil {
		return errors.New("diagram not found")
	}
	kept := make([]DiagramTab, 0, len(doc.Tabs))
	for _, t := range doc.Tabs {
		if t.TabID == tabID {
			if t.ImageFile != "" {
				if p, err := common.SafeJoin(ld, t.ImageFile); err == nil {
					_ = os.Remove(p)
				}
			}
			continue
		}
		kept = append(kept, t)
	}
	doc.Tabs = kept
	if doc.ActiveTab == tabID {
		if len(kept) > 0 {
			doc.ActiveTab = kept[0].TabID
		} else {
			doc.ActiveTab = ""
		}
	}
	return common.AtomicWriteJSON(ip, doc, 0o640)
}

// ReadImage reads the image bytes and safe Content-Type for same-origin serving.
func (s *Store) ReadImage(labID, tabID string) ([]byte, string, error) {
	if !common.ValidSafeName(tabID) {
		return nil, "", errors.New("invalid tab_id")
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	ld, err := s.labDir(labID)
	if err != nil {
		return nil, "", err
	}
	ip := filepath.Join(ld, "diagrams.json")
	var doc LabDiagrams
	if err := common.ReadJSONFile(ip, &doc); err != nil {
		return nil, "", errors.New("diagram not found")
	}
	for _, t := range doc.Tabs {
		if t.TabID == tabID && t.ImageFile != "" {
			imgPath, err := common.SafeJoin(ld, t.ImageFile)
			if err != nil {
				return nil, "", err
			}
			b, err := os.ReadFile(imgPath)
			if err != nil {
				return nil, "", err
			}
			return b, t.ContentType, nil
		}
	}
	return nil, "", errors.New("tab image not found")
}
