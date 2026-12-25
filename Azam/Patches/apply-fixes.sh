#!/bin/bash
# Auto-sanitize Windows CRLF line endings if writable
if grep -q $'\r' "$0" 2>/dev/null; then
    if [ -w "$0" ]; then
        sed -i 's/\r$//' "$0" 2>/dev/null && exec /bin/bash "$0" "$@"
    fi
fi
# apply-fixes.sh — Unified Orchestrator for Azam Personal Lab Patches & Optimizations.
# Delegates software/bundle patches to apply-fixes.py and OS/hypervisor optimizations to apply-optimizations.sh.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
if [ -d "$SCRIPT_DIR/../../pnetlab-debs" ] || ls "$SCRIPT_DIR"/../../install-pnetlab-*-resolute.sh >/dev/null 2>&1; then
    ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
fi

echo "================================================================="
echo "  PNETLab 8.4.6 Upstream-Compatible Hotfix & Patch Manager (Linux)"
echo "  Root Directory: $ROOT_DIR"
echo "================================================================="

IS_ROLLBACK=0
IS_DRYRUN=0
IS_CHECK=0
NO_APT=0
HOST_ONLY=0
VERIFY_ALL=0
for arg in "$@"; do
    case "$arg" in
        --rollback)   IS_ROLLBACK=1 ;;
        --dry-run)    IS_DRYRUN=1 ;;
        --check)      IS_CHECK=1; IS_DRYRUN=1 ;;
        --no-apt)     NO_APT=1 ;;
        --host-only)  HOST_ONLY=1 ;;
        --verify-all) VERIFY_ALL=1; IS_CHECK=1; IS_DRYRUN=1; HOST_ONLY=1 ;;
    esac
done

# Auto-enable --host-only when executed from system stage dir (/usr/local/lib/pnet-azam-patches)
if [ "$HOST_ONLY" -eq 0 ] && [ ! -d "$ROOT_DIR/pnetlab-debs" ]; then
    if ! ls "$ROOT_DIR"/install-pnetlab-*-resolute.sh >/dev/null 2>&1; then
        HOST_ONLY=1
    fi
fi

PY_ARGS=()
for arg in "$@"; do
    [ "$arg" = "--verify-all" ] && continue
    PY_ARGS+=("$arg")
done
if [ "$VERIFY_ALL" -eq 1 ]; then
    PY_ARGS=("--check" "--host-only")
fi
if [ "$HOST_ONLY" -eq 1 ]; then
    has_ho=0
    for a in ${PY_ARGS[@]+"${PY_ARGS[@]}"}; do [ "$a" = "--host-only" ] && has_ho=1; done
    [ "$has_ho" -eq 0 ] && PY_ARGS+=("--host-only")
fi

OPT_ARGS=()
[ "$IS_DRYRUN" -eq 1 ] && OPT_ARGS+=("--dry-run")
[ "$IS_CHECK" -eq 1 ] && OPT_ARGS+=("--check")
[ "$NO_APT" -eq 1 ] && OPT_ARGS+=("--no-apt")
[ "$HOST_ONLY" -eq 1 ] && OPT_ARGS+=("--host-only")

OVERALL_RC=0

if command -v python3 >/dev/null 2>&1; then
    set +e
    python3 "$SCRIPT_DIR/apply-fixes.py" ${PY_ARGS[@]+"${PY_ARGS[@]}"}
    PY_RC=$?
    set -e
    [ "$PY_RC" -ne 0 ] && OVERALL_RC=$PY_RC
else
    echo "[ERROR] python3 is required for Azam/Patches apply-fixes.py." >&2
    exit 1
fi

if [ "$IS_ROLLBACK" -eq 0 ]; then
    if [ -f "$SCRIPT_DIR/apply-optimizations.sh" ]; then
        echo ""
        set +e
        bash "$SCRIPT_DIR/apply-optimizations.sh" ${OPT_ARGS[@]+"${OPT_ARGS[@]}"}
        OPT_RC=$?
        set -e
        [ "$OPT_RC" -ne 0 ] && OVERALL_RC=$OPT_RC
    fi
    if [ "$VERIFY_ALL" -eq 1 ]; then
        echo ""
        echo "[*] Running unified 3-layer stack verification..."
        AZAM_BASE="$(cd "$SCRIPT_DIR/.." && pwd)"
        if [ -f "$SCRIPT_DIR/scripts/test-suite.py" ] && [ -d /opt/unetlab ]; then
            set +e
            python3 "$SCRIPT_DIR/scripts/test-suite.py"
            TS_RC=$?
            set -e
            [ "$TS_RC" -ne 0 ] && OVERALL_RC=$TS_RC
        fi
        if [ -f "$AZAM_BASE/Customization/scripts/install-azam-skins.py" ] && [ -d /opt/unetlab/html ]; then
            set +e
            python3 "$AZAM_BASE/Customization/scripts/install-azam-skins.py" --check
            SK_RC=$?
            set -e
            [ "$SK_RC" -ne 0 ] && OVERALL_RC=$SK_RC
        fi
        if [ -f "$AZAM_BASE/eve-pnet/apply-eve-pnet.sh" ] && { [ -f /etc/systemd/system/pnet-extd.service ] || [ -f /etc/eve-pnet/satellite.mode ]; }; then
            set +e
            bash "$AZAM_BASE/eve-pnet/apply-eve-pnet.sh" --check
            EP_RC=$?
            set -e
            [ "$EP_RC" -ne 0 ] && OVERALL_RC=$EP_RC
            if [ -f "$AZAM_BASE/eve-pnet/test-eve-pnet.py" ]; then
                set +e
                python3 "$AZAM_BASE/eve-pnet/test-eve-pnet.py" --live
                EPL_RC=$?
                set -e
                [ "$EPL_RC" -ne 0 ] && OVERALL_RC=$EPL_RC
            fi
        fi
    fi
elif [ "$IS_ROLLBACK" -eq 1 ]; then
    echo "[*] Rollback finished via apply-fixes.py."
fi

echo "================================================================="
echo "  Execution complete (exit=${OVERALL_RC})."
echo "================================================================="
exit "$OVERALL_RC"
