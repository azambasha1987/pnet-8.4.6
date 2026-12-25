package common

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

// Core paths aligned with pnetlab-go 8.4.6resolute1 + Azam/Patches isolation rules.
const (
	DataRoot       = "/opt/unetlab/data/eve-pnet"
	LabsRoot       = "/opt/unetlab/labs"
	BackupRoot     = "/var/lib/eve-pnet/backups"
	TemplatesIntel = "/opt/unetlab/html/templates/intel"
	TemplatesAmd   = "/opt/unetlab/html/templates/amd"
	MaxJSONBody    = 2 << 20 // 2 MiB hard cap for API payloads
)

var (
	uuidRe     = regexp.MustCompile(`^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$`)
	safeNameRe = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}$`)
	nodeIDRe   = regexp.MustCompile(`^[0-9]{1,6}$`)
)

// ValidUUID checks whether a lab UUID or identifier is strictly well-formed.
func ValidUUID(s string) bool {
	return uuidRe.MatchString(strings.TrimSpace(s))
}

// ValidSafeName validates user-supplied set/diagram/profile names without path traversal.
func ValidSafeName(s string) bool {
	s = strings.TrimSpace(s)
	if s == "" || s == "." || s == ".." || strings.Contains(s, "..") || strings.ContainsAny(s, `/\`) {
		return false
	}
	return safeNameRe.MatchString(s)
}

// ValidNodeID ensures a node identifier is strictly numeric.
func ValidNodeID(s string) bool {
	return nodeIDRe.MatchString(strings.TrimSpace(s))
}

// SafeJoin resolves a subpath beneath base and rejects any path escaping base.
func SafeJoin(base string, elems ...string) (string, error) {
	absBase, err := filepath.Abs(base)
	if err != nil {
		return "", err
	}
	parts := append([]string{absBase}, elems...)
	target := filepath.Clean(filepath.Join(parts...))
	rel, err := filepath.Rel(absBase, target)
	if err != nil {
		return "", err
	}
	if rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		return "", errors.New("path escapes base directory")
	}
	return target, nil
}

// RandomHex generates n random bytes formatted as lowercase hex.
func RandomHex(n int) string {
	buf := make([]byte, n)
	if _, err := rand.Read(buf); err != nil {
		return "fallback"
	}
	return hex.EncodeToString(buf)
}

// AtomicWriteFile writes data via a same-directory temp file and atomic rename.
func AtomicWriteFile(path string, data []byte, mode os.FileMode) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	tmp := filepath.Join(dir, fmt.Sprintf(".%s.tmp.%s", filepath.Base(path), RandomHex(6)))
	if err := os.WriteFile(tmp, data, mode); err != nil {
		_ = os.Remove(tmp)
		return err
	}
	if err := os.Chmod(tmp, mode); err != nil {
		_ = os.Remove(tmp)
		return err
	}
	if err := os.Rename(tmp, path); err != nil {
		_ = os.Remove(tmp)
		return err
	}
	return nil
}

// AtomicWriteJSON marshals v and atomically writes it to path.
func AtomicWriteJSON(path string, v any, mode os.FileMode) error {
	b, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		return err
	}
	b = append(b, '\n')
	return AtomicWriteFile(path, b, mode)
}

// ReadFileLimit reads up to maxBytes from path safely.
func ReadFileLimit(path string, maxBytes int64) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	buf := make([]byte, 0, 4096)
	tmp := make([]byte, 4096)
	for int64(len(buf)) < maxBytes {
		n, err := f.Read(tmp)
		if n > 0 {
			rem := maxBytes - int64(len(buf))
			if int64(n) > rem {
				n = int(rem)
			}
			buf = append(buf, tmp[:n]...)
		}
		if err != nil {
			break
		}
	}
	return buf, nil
}

// ReadJSONFile reads and unmarshals JSON from path; returns os.ErrNotExist if absent.
func ReadJSONFile(path string, dst any) error {
	b, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	return json.Unmarshal(b, dst)
}

// WriteJSON sends a standard JSend-compatible response matching PNETLab API style.
func WriteJSON(w http.ResponseWriter, code int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(payload)
}

// WriteOK sends a 200 status=success JSON payload.
func WriteOK(w http.ResponseWriter, msg string, data any) {
	WriteJSON(w, http.StatusOK, map[string]any{
		"code":    http.StatusOK,
		"status":  "success",
		"message": msg,
		"data":    data,
	})
}

// WriteErr sends an error JSON payload with HTTP status code.
func WriteErr(w http.ResponseWriter, code int, msg string) {
	WriteJSON(w, code, map[string]any{
		"code":    code,
		"status":  "error",
		"message": msg,
	})
}

// DecodeJSONBody decodes bounded JSON requests with unknown fields tolerance.
func DecodeJSONBody(w http.ResponseWriter, r *http.Request, dst any) error {
	return DecodeJSONBodyLimit(w, r, MaxJSONBody, dst)
}

// DecodeJSONBodyLimit decodes JSON with an explicit byte limit attached to w.
func DecodeJSONBodyLimit(w http.ResponseWriter, r *http.Request, maxBytes int64, dst any) error {
	limited := http.MaxBytesReader(w, r.Body, maxBytes)
	dec := json.NewDecoder(limited)
	return dec.Decode(dst)
}
