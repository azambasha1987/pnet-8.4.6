#!/usr/bin/env bash
# Reproducible static Pure-Go builder + SHA-256 manifest generator for eve-pnet/
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GO_DIR="$SCRIPT_DIR/go"
BIN_DIR="$SCRIPT_DIR/bin"
MANIFEST="$SCRIPT_DIR/eve-pnet-manifest.json"

mkdir -p "$BIN_DIR"

echo "[*] Running Go unit tests (Stage 1 D0)..."
(cd "$GO_DIR" && go vet ./... && go test -v ./...)

echo "[*] Cross-compiling static Linux amd64 binaries (CGO_ENABLED=0)..."
for cmd in pnet-extd pnet-extctl dc; do
    (cd "$GO_DIR" && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \
        go build -trimpath -ldflags="-s -w" -o "$BIN_DIR/$cmd" "./cmd/$cmd")
    chmod 0755 "$BIN_DIR/$cmd"
    echo "[+] Built $BIN_DIR/$cmd ($(du -h "$BIN_DIR/$cmd" | awk '{print $1}'))"
done

echo "[*] Generating $MANIFEST SHA-256 inventory..."
python3 - "$SCRIPT_DIR" "$MANIFEST" <<'PYEOF'
import hashlib, json, os, sys

root = sys.argv[1]
out_path = sys.argv[2]
entries = {}
for sub in ("bin", "ui", "overlays", "services", "system", "apply-eve-pnet.py", "apply-eve-pnet.sh"):
    p = os.path.join(root, sub)
    if os.path.isfile(p):
        h = hashlib.sha256(open(p, "rb").read()).hexdigest()
        entries[sub] = h
    elif os.path.isdir(p):
        for dp, _, fns in sorted(os.walk(p)):
            for fn in sorted(fns):
                fp = os.path.join(dp, fn)
                rel = os.path.relpath(fp, root).replace("\\", "/")
                entries[rel] = hashlib.sha256(open(fp, "rb").read()).hexdigest()

with open(out_path, "w", encoding="utf-8") as f:
    json.dump({"version": "1.3.0-8.4.6", "sha256": entries}, f, indent=2)
    f.write("\n")
print(f"[+] Wrote {len(entries)} SHA-256 entries to {out_path}")
PYEOF
