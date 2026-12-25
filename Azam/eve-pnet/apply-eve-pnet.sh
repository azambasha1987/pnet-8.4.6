#!/usr/bin/env bash
# Wrapper for apply-eve-pnet.py supporting Master, Satellite, Dry-Run, Check, Quiesce, Reconcile & Rollback
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:${PATH:-}"

IS_CHECK_OR_DRY=0
for arg in "$@"; do
    case "$arg" in
        --dry-run|--check) IS_CHECK_OR_DRY=1 ;;
    esac
done

if [ "$IS_CHECK_OR_DRY" -eq 0 ] && [ "$(id -u)" -ne 0 ] && [[ "$*" != *"--root"* ]]; then
    echo "[-] Error: apply-eve-pnet.sh must run as root (unless using --dry-run, --check, or --root <sandbox>)." >&2
    exit 1
fi

exec python3 "$SCRIPT_DIR/apply-eve-pnet.py" "$@"
