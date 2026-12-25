#!/usr/bin/env bash
# ==============================================================================
# Setup ZRAM Compressed In-Memory Swap Tier (zstd) for PNET-GO
# Idempotent, DPkg-hook safe (--install-deps opt-in), and OOM-safe (never drops active swap unnecessarily)
# ==============================================================================
set -euo pipefail

export PATH="/usr/sbin:/sbin:/usr/bin:/bin:${PATH:-}"

INSTALL_DEPS=0
DRY_RUN=0
CHECK_MODE=0
for arg in "$@"; do
    case "$arg" in
        --install-deps) INSTALL_DEPS=1 ;;
        --dry-run) DRY_RUN=1 ;;
        --check) DRY_RUN=1; CHECK_MODE=1 ;;
    esac
done

if [ "$DRY_RUN" -eq 0 ] && [ "$(id -u)" -ne 0 ]; then
    echo "[-] Error: setup-zram.sh must run as root." >&2
    exit 1
fi

echo "[*] Configuring ZRAM in-memory swap tier..."

# Respect containers without kernel swap/zram support
if command -v systemd-detect-virt >/dev/null 2>&1 && systemd-detect-virt --container --quiet 2>/dev/null; then
    echo "[INFO] Container environment detected; skipping kernel ZRAM configuration."
    exit 0
fi

# Persist vm.page-cluster = 0 for low-latency single-page zram swap-in
ZRAM_SYSCTL="/etc/sysctl.d/zz-pnetlab-zram.conf"
DESIRED_SYSCTL=$'# Single-page swap-in optimization for compressed ZRAM\nvm.page-cluster = 0\n'

# Cap swap at <= 32 GiB even on large-RAM hosts while defaulting to 50% RAM
MEM_TOTAL_KB=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null || echo "0")
MEM_TOTAL_MB=$((MEM_TOTAL_KB / 1024))
ZRAM_PCT=50
if [ "$MEM_TOTAL_MB" -gt 65536 ]; then
    ZRAM_PCT=$(( (32768 * 100) / MEM_TOTAL_MB ))
    [ "$ZRAM_PCT" -lt 1 ] && ZRAM_PCT=1
fi

# Support systemd-zram-generator if active/installed cleanly
if grep -q 'systemd-zram-setup@' < <(systemctl list-unit-files 'systemd-zram-setup@*' --no-legend 2>/dev/null); then
    GEN_CONF="/etc/systemd/zram-generator.conf"
    MAX_MB=$((MEM_TOTAL_MB / 2))
    [ "$MAX_MB" -gt 32768 ] && MAX_MB=32768
    DESIRED_GEN="[zram0]
zram-size = min(ram / 2, 32768)
compression-algorithm = zstd
swap-priority = 100
"
    _tmp_gen="$(mktemp)"
    printf '%s' "$DESIRED_GEN" > "$_tmp_gen"
    GEN_DRIFT=0
    if [ ! -f "$GEN_CONF" ] || ! cmp -s "$_tmp_gen" "$GEN_CONF" 2>/dev/null; then
        GEN_DRIFT=1
        if [ "$DRY_RUN" -eq 1 ]; then
            echo "[DRY-RUN] Would update $GEN_CONF for systemd-zram-generator."
        else
            chmod 0644 "$_tmp_gen"
            mv -f "$_tmp_gen" "$GEN_CONF"
            _tmp_gen=""
            systemctl daemon-reload
            systemctl restart systemd-zram-setup@zram0.service || {
                echo "[WARN] Failed to restart systemd-zram-setup@zram0.service" >&2
                exit 1
            }
        fi
    fi
    [ -n "${_tmp_gen:-}" ] && rm -f "$_tmp_gen"
    _tmp_sys="$(mktemp)"
    printf '%s' "$DESIRED_SYSCTL" > "$_tmp_sys"
    SYS_DRIFT=0
    if [ ! -f "$ZRAM_SYSCTL" ] || ! cmp -s "$_tmp_sys" "$ZRAM_SYSCTL" 2>/dev/null; then
        SYS_DRIFT=1
        if [ "$DRY_RUN" -eq 0 ]; then
            chmod 0644 "$_tmp_sys"
            mv -f "$_tmp_sys" "$ZRAM_SYSCTL"
            _tmp_sys=""
            sysctl -p "$ZRAM_SYSCTL" >/dev/null 2>&1 || true
        else
            echo "[DRY-RUN] Would update $ZRAM_SYSCTL."
        fi
    fi
    [ -n "${_tmp_sys:-}" ] && rm -f "$_tmp_sys"
    if [ "$CHECK_MODE" -eq 1 ] && { [ "$GEN_DRIFT" -eq 1 ] || [ "$SYS_DRIFT" -eq 1 ]; }; then
        exit 1
    fi
    echo "[+] ZRAM managed via systemd-zram-generator (${MAX_MB} MB max, zstd)."
    exit 0
fi

if ! command -v zramswap >/dev/null 2>&1; then
    if [ "$INSTALL_DEPS" -eq 1 ] && [ "$DRY_RUN" -eq 0 ]; then
        echo "[*] Attempting to install zram-tools..."
        apt-get -o Acquire::http::Timeout=5 -o Acquire::Retries=0 update -qq 2>/dev/null || true
        DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::http::Timeout=5 install -y -qq zram-tools 2>/dev/null || true
    fi
fi

if ! command -v zramswap >/dev/null 2>&1; then
    if grep -q 'zram' < <(swapon --show=NAME --noheadings 2>/dev/null); then
        echo "[+] External ZRAM swap device already active."
        exit 0
    fi
    echo "[INFO] zram-tools not installed (offline / no-apt mode). Skipping ZRAM tier."
    exit 0
fi

if [ "$DRY_RUN" -eq 0 ]; then
    modprobe zram >/dev/null 2>&1 || {
        echo "[WARN] Unable to load zram kernel module; skipping ZRAM tier."
        exit 0
    }
fi

COMP_ALGO="zstd"
if [ -r /sys/block/zram0/comp_algorithm ] && ! grep -qw 'zstd' /sys/block/zram0/comp_algorithm 2>/dev/null; then
    COMP_ALGO="lz4"
fi

DESIRED_CFG="# /etc/default/zramswap - Configured for PNET-GO High-Density Virtual Lab
ALGO=${COMP_ALGO}
PERCENT=${ZRAM_PCT}
PRIORITY=100
"

CFG_CHANGED=0
_tmp_cfg="$(mktemp)"
printf '%s' "$DESIRED_CFG" > "$_tmp_cfg"
if [ ! -f /etc/default/zramswap ] || ! cmp -s "$_tmp_cfg" /etc/default/zramswap 2>/dev/null; then
    CFG_CHANGED=1
fi
rm -f "$_tmp_cfg"

SYSCTL_CHANGED=0
_tmp_sys2="$(mktemp)"
printf '%s' "$DESIRED_SYSCTL" > "$_tmp_sys2"
if [ ! -f "$ZRAM_SYSCTL" ] || ! cmp -s "$_tmp_sys2" "$ZRAM_SYSCTL" 2>/dev/null; then
    SYSCTL_CHANGED=1
fi
rm -f "$_tmp_sys2"

if [ "$DRY_RUN" -eq 1 ]; then
    [ "$CFG_CHANGED" -eq 1 ] && echo "[DRY-RUN] Would update /etc/default/zramswap (${ZRAM_PCT}% RAM, ${COMP_ALGO})." || echo "[UPSTREAM RESOLVED] /etc/default/zramswap already optimal."
    [ "$SYSCTL_CHANGED" -eq 1 ] && echo "[DRY-RUN] Would update $ZRAM_SYSCTL." || true
    if [ "$CHECK_MODE" -eq 1 ] && { [ "$CFG_CHANGED" -eq 1 ] || [ "$SYSCTL_CHANGED" -eq 1 ]; }; then
        exit 1
    fi
    exit 0
fi

if [ "$SYSCTL_CHANGED" -eq 1 ]; then
    printf '%s' "$DESIRED_SYSCTL" > "$ZRAM_SYSCTL"
    chmod 0644 "$ZRAM_SYSCTL"
    sysctl -p "$ZRAM_SYSCTL" >/dev/null 2>&1 || true
fi

if [ "$CFG_CHANGED" -eq 1 ]; then
    printf '%s' "$DESIRED_CFG" > /etc/default/zramswap
    chmod 0644 /etc/default/zramswap
    systemctl enable zramswap >/dev/null 2>&1 || true
    systemctl restart zramswap
elif ! systemctl is-active --quiet zramswap 2>/dev/null; then
    systemctl enable zramswap >/dev/null 2>&1 || true
    systemctl start zramswap
fi

if grep -q 'zram' < <(swapon --show=NAME --noheadings 2>/dev/null); then
    echo "[+] ZRAM in-memory swap tier active (${ZRAM_PCT}% RAM, ${COMP_ALGO} compression)."
else
    echo "[WARN] zramswap configured, but no active zram swap device reported by swapon." >&2
    exit 1
fi
