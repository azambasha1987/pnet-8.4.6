#!/usr/bin/env python3
"""apply-fixes.py — Master Hotfix, Web/Binary Patcher & Bundle Engine for PNETLab 8.4.6.
Maintained in Azam/Patches/ for personal lab environments.

Usage:
  python3 Azam/Patches/apply-fixes.py             # Apply bundle + host software patches
  python3 Azam/Patches/apply-fixes.py --dry-run   # Preview status without modifying files
  python3 Azam/Patches/apply-fixes.py --check     # Strict verify (exits non-zero if unpatched)
  python3 Azam/Patches/apply-fixes.py --host-only # Skip repo bundle manifest checks
  python3 Azam/Patches/apply-fixes.py --rollback  # Rollback bundle and host UI/binary patches
"""

import ast
import email.utils
import glob
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tokenize
import warnings

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def _resolve_root_dir():
    """Return the PNETLab bundle root whether invoked from Azam/Patches/ or staged dir."""
    parent_1 = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
    parent_2 = os.path.abspath(os.path.join(SCRIPT_DIR, "..", ".."))
    for cand in (parent_2, parent_1):
        if os.path.isdir(os.path.join(cand, "pnetlab-debs")) or glob.glob(
            os.path.join(cand, "install-pnetlab-*-resolute.sh")
        ):
            return cand
    if os.path.basename(parent_1).lower() == "azam":
        return parent_2
    return parent_1


ROOT_DIR = _resolve_root_dir()
MANIFEST_PATH = os.path.join(SCRIPT_DIR, "patch-manifest.json")

HOST_PATCH_SCRIPTS = (
    ("patch-console-names.py", "console tab names patch"),
    ("patch-canvas-fitview.py", "canvas Fit View centering patch"),
    ("patch-deco-styles.py", "canvas decoration style preservation patch"),
    ("patch-network-watcher.py", "Network Watcher UI/ECMP/telemetry patch"),
    ("patch-protocol-inspector.py", "Protocol Inspector UI/ECMP/IPv6/VLAN patch"),
    ("patch-topology-overlays.py", "Topology Overlays UI/ECMP/EOS/FRR/IPv6 patch"),
    ("patch-bgp-waterfall.py", "BGP Waterfall IPv6/EOS/FRR/Confed/UI patch"),
    ("patch-rack-view.py", "Rack View z-index/Light SVG/per-lab/multi-vendor patch"),
    ("patch-native-panels.py", "Remaining native panels UI/Validation dual-stack/Captures patch"),
)
BIN_PATCH_SCRIPTS = (
    ("patch-path-validator.py", "path validator patch"),
    ("patch-export-limits.py", "workspace export limits patch"),
    ("patch-webd-sqlite.py", "SQLite WAL writer pool patch"),
)
DOCKER_PATCH_SCRIPTS = (
    ("patch-netdevops-proxy.py", "NetDevOps code-server proxy/WS patch"),
)


def log(msg, tag="INFO"):
    colors = {
        "INFO": "\033[94m[INFO]\033[0m",
        "FIXED": "\033[92m[UPSTREAM RESOLVED]\033[0m",
        "RESOLVED": "\033[92m[UPSTREAM RESOLVED]\033[0m",
        "APPLIED": "\033[93m[APPLIED FIX]\033[0m",
        "WARN": "\033[91m[WARN]\033[0m",
        "BACKUP": "\033[96m[BACKUP]\033[0m",
    }
    prefix = colors.get(tag, f"[{tag}]")
    print(f"{prefix} {msg}")


def load_manifest():
    if not os.path.isfile(MANIFEST_PATH):
        log(f"Manifest not found at {MANIFEST_PATH}", "WARN")
        sys.exit(1)
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _atomic_write_text(path, text, mode=0o644):
    tmp_path = f"{path}.tmp.{os.getpid()}"
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text.replace("\r\n", "\n"))
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def find_target_file(glob_pattern):
    excluded_parts = {"azam", "azam-patches", "pnet-azam-patches", "azam-docs", ".git", "__pycache__"}

    def _keep(path):
        if path.endswith((".orig", ".tmp", ".bak")):
            return False
        parts = {p.lower() for p in os.path.normpath(path).split(os.sep)}
        return not (parts & excluded_parts)

    direct = sorted(p for p in glob.glob(os.path.join(ROOT_DIR, glob_pattern)) if os.path.isfile(p) and _keep(p))
    if direct:
        return direct[-1]

    sub = sorted(p for p in glob.glob(os.path.join(ROOT_DIR, "**", glob_pattern), recursive=True) if os.path.isfile(p) and _keep(p))
    return sub[-1] if sub else None


def _bundle_present():
    if os.path.isdir(os.path.join(ROOT_DIR, "pnetlab-debs")):
        return True
    if glob.glob(os.path.join(ROOT_DIR, "install-pnetlab-*-resolute.sh")):
        return True
    return False


def apply_regex_patch(target_file, patch_info, dry_run=False, check_mode=False):
    with open(target_file, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    if re.search(patch_info["already_fixed_regex"], content):
        log(f"{patch_info['id']} on {os.path.basename(target_file)}: Already fixed or present.", "FIXED")
        return True, False

    find_re = patch_info["find_regex"]
    if not re.search(find_re, content):
        log(f"{patch_info['id']} on {os.path.basename(target_file)}: Pattern not matched.", "WARN")
        return False, True

    if check_mode or dry_run:
        tag = "WARN" if check_mode else "APPLIED"
        log(f"{patch_info['id']} on {os.path.basename(target_file)}: Needs fix ({'Check' if check_mode else 'Dry Run'}).", tag)
        return (False if check_mode else True), True

    backup_file = target_file + ".orig"
    if not os.path.exists(backup_file):
        shutil.copy2(target_file, backup_file)
        log(f"Created backup: {os.path.basename(backup_file)}", "BACKUP")

    replace_str = patch_info["replace_with"].replace("\\n", "\n")
    new_content = re.sub(find_re, lambda _m: replace_str, content)
    mode = os.stat(target_file).st_mode & 0o777
    _atomic_write_text(target_file, new_content, mode or 0o644)
    log(f"{patch_info['id']} on {os.path.basename(target_file)}: Successfully patched.", "APPLIED")
    return True, True


def apply_overlay_patch(target_file, patch_info, dry_run=False, check_mode=False):
    source_overlay = os.path.join(SCRIPT_DIR, patch_info["source_overlay"])
    if not os.path.isfile(source_overlay):
        log(f"Overlay source not found: {source_overlay}", "WARN")
        return False, True

    with open(source_overlay, "r", encoding="utf-8", errors="replace") as f:
        src_norm = f.read().replace("\r\n", "\n").replace("\r", "\n")
    with open(target_file, "r", encoding="utf-8", errors="replace") as f:
        cur_norm = f.read().replace("\r\n", "\n").replace("\r", "\n")

    if cur_norm == src_norm:
        log(f"{patch_info['id']} on {os.path.basename(target_file)}: Synchronized with hardened overlay.", "FIXED")
        return True, False

    if check_mode or dry_run:
        log(f"{patch_info['id']} on {os.path.basename(target_file)}: Overlay update needed ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
        return (False if check_mode else True), True

    backup_file = target_file + ".orig"
    if not os.path.exists(backup_file):
        shutil.copy2(target_file, backup_file)
        log(f"Created backup: {os.path.basename(backup_file)}", "BACKUP")

    mode = os.stat(source_overlay).st_mode & 0o777
    _atomic_write_text(target_file, src_norm, mode or 0o755)
    log(f"{patch_info['id']} on {os.path.basename(target_file)}: Updated with hardened overlay.", "APPLIED")
    return True, True


def patch_preserve_static_ip(target_file, patch_info, dry_run=False, check_mode=False):
    with open(target_file, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    if "Network Introspection: Preserve Static IP if configured on host" in content:
        log(f"{patch_info['id']} on {os.path.basename(target_file)}: Already preserving static IP configurations.", "FIXED")
        return True, False

    pattern = r"cat > /etc/network/interfaces <<'IFACES'\n# PNetLab bridges \(OVF-on-boot\)\. eth0 == primary NIC after net\.ifnames=0\..*?bridge_stp off\nIFACES"
    if not re.search(pattern, content, re.DOTALL):
        log(f"{patch_info['id']} on {os.path.basename(target_file)}: Vendor interfaces block not matched.", "WARN")
        return False, True

    if check_mode or dry_run:
        log(f"{patch_info['id']} on {os.path.basename(target_file)}: Needs static IP preservation patch.", "WARN" if check_mode else "APPLIED")
        return (False if check_mode else True), True

    backup_file = target_file + ".orig"
    if not os.path.exists(backup_file):
        shutil.copy2(target_file, backup_file)
        log(f"Created backup: {os.path.basename(backup_file)}", "BACKUP")

    replacement = r'''# ── Network Introspection: Preserve Static IP if configured on host ─────────
_DETECTED_IP=""
_PREFIX="24"
_DEF_GW=""
_DEF_DEV=""
_DETECTED_DNS=""
_IS_STATIC=0

while read -r _t1 _t2 _t3 _t4 _t5 _rest; do
    if [ "$_t1" = "default" ]; then
        _prev=""
        for _arg in "$_t1" "$_t2" "$_t3" "$_t4" "$_t5" $_rest; do
            if [ "$_prev" = "via" ]; then _DEF_GW="$_arg"; fi
            if [ "$_prev" = "dev" ]; then _DEF_DEV="$_arg"; fi
            _prev="$_arg"
        done
        break
    fi
done < <(ip -4 route show default 2>/dev/null || true)

if [ -n "${_DEF_DEV:-}" ]; then
    _ADDR_LINE=$(ip -4 -o addr show dev "$_DEF_DEV" 2>/dev/null | head -n1 || true)
    if [ -n "$_ADDR_LINE" ]; then
        _CIDR=$(echo "$_ADDR_LINE" | awk '{print $4}')
        _DETECTED_IP="${_CIDR%/*}"
        _PREFIX="${_CIDR#*/}"
        if echo "$_ADDR_LINE" | grep -qv "dynamic"; then
            _IS_STATIC=1
        fi
    fi
fi

# Prefer active netplan YAML scoped to primary uplink (skip commented lines & secondary NICs)
for _np in /etc/netplan/*.yaml; do
    [ -f "$_np" ] || continue
    _NP_INFO=$(python3 - "$_np" "${_DEF_DEV:-}" <<'PYNP' 2>/dev/null || true
import re, sys
p, def_dev = sys.argv[1], sys.argv[2]
raw_lines = [ln for ln in open(p, encoding="utf-8", errors="ignore") if not ln.lstrip().startswith("#")]
txt = "".join(raw_lines)
if def_dev:
    m_dev = re.search(r"(?m)^([ \t]*)" + re.escape(def_dev) + r"[ \t]*:[ \t]*\r?$", txt)
    if not m_dev:
        sys.exit(0)
    dev_indent = len(m_dev.group(1))
    blk = []
    for ln in txt[m_dev.end():].splitlines():
        if not ln.strip():
            continue
        cur_indent = len(ln) - len(ln.lstrip(" \t"))
        if cur_indent <= dev_indent:
            break
        blk.append(ln)
    txt = "\n".join(blk)
ip_m = re.search(r'addresses\s*:\s*(?:\n\s*-\s*["\']?|\[[^\]]*?["\']?)([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/[0-9]+)', txt)
gw_m = re.search(r"(?:via|gateway4)\s*:\s*([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)", txt)
if ip_m:
    print(f"{ip_m.group(1)}|{gw_m.group(1) if gw_m else ''}")
PYNP
    )
    if [ -n "${_NP_INFO:-}" ]; then
        _NP_IP="${_NP_INFO%%|*}"
        _NP_GW="${_NP_INFO#*|}"
        if [ -n "$_NP_IP" ]; then
            _DETECTED_IP="${_NP_IP%/*}"
            _PREFIX="${_NP_IP#*/}"
            _IS_STATIC=1
        fi
        [ -n "$_NP_GW" ] && _DEF_GW="$_NP_GW"
        _NP_DNS=$(grep -v '^[[:space:]]*#' "$_np" 2>/dev/null | grep -A3 "nameservers:" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' | grep -vE '^(127\.0\.0\.53|127\.0\.0\.1)$' | head -n1 || true)
        [ -n "$_NP_DNS" ] && _DETECTED_DNS="$_NP_DNS"
    fi
done

if [ -z "$_DETECTED_DNS" ]; then
    _DETECTED_DNS=$(grep '^nameserver' /etc/resolv.conf 2>/dev/null | awk '{print $2}' | grep -vE '^(127\.0\.0\.53|127\.0\.0\.1)$' | head -n1 || true)
    _DETECTED_DNS="${_DETECTED_DNS:-8.8.8.8}"
fi

cidr2netmask() {
    local cidr="$((10#${1:-24}))" i
    [ "$cidr" -lt 0 ] 2>/dev/null && cidr=24
    [ "$cidr" -gt 32 ] 2>/dev/null && cidr=32
    local mask=""
    local full_octets=$((cidr / 8))
    local partial_octet=$((cidr % 8))
    for i in 0 1 2 3; do
        if [ "$i" -lt "$full_octets" ]; then
            mask="${mask}255"
        elif [ "$i" -eq "$full_octets" ] && [ "$partial_octet" -gt 0 ]; then
            mask="${mask}$((256 - (1 << (8 - partial_octet))))"
        else
            mask="${mask}0"
        fi
        [ "$i" -lt 3 ] && mask="${mask}."
    done
    echo "$mask"
}

_DETECTED_NETMASK=$(cidr2netmask "${_PREFIX:-24}")

if [ "$_IS_STATIC" -eq 1 ] && [ -n "$_DETECTED_IP" ] && [ -n "$_DEF_GW" ]; then
    cat > /etc/network/interfaces <<IFACES
# PNetLab bridges (OVF-on-boot). eth0 == primary NIC after net.ifnames=0.
auto lo
iface lo inet loopback

iface eth0 inet manual

# Static management bridge (Preserved from host network configuration)
allow-hotplug pnet0
iface pnet0 inet static
    address $_DETECTED_IP
    netmask $_DETECTED_NETMASK
    gateway $_DEF_GW
    dns-nameservers $_DETECTED_DNS
    pre-up ip link set dev eth0 up
    bridge_ports eth0
    bridge_stp off
IFACES
else
    cat > /etc/network/interfaces <<'IFACES'
# PNetLab bridges (OVF-on-boot). eth0 == primary NIC after net.ifnames=0.
auto lo
iface lo inet loopback

iface eth0 inet manual

# Dynamic DHCP management bridge
allow-hotplug pnet0
iface pnet0 inet manual
    up dhcpcd -b pnet0
    down dhcpcd -k pnet0 || true
    pre-up ip link set dev eth0 up
    bridge_ports eth0
    bridge_stp off
IFACES
fi'''

    new_content = re.sub(pattern, lambda _m: replacement, content, flags=re.DOTALL)
    mode = os.stat(target_file).st_mode & 0o777
    _atomic_write_text(target_file, new_content, mode or 0o755)
    log(f"{patch_info['id']} on {os.path.basename(target_file)}: Successfully patched with static IP preservation.", "APPLIED")
    return True, True


def patch_installer_verify_bundle_exclude(target_file, patch_info, dry_run=False, check_mode=False):
    with open(target_file, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    fname = os.path.basename(target_file)
    if "verify_bundle()" not in content:
        log(f"{patch_info['id']} on {fname}: verify_bundle() not present in this installer version.", "FIXED")
        return True, False

    if "./Azam/*" in content and "./.git/*" in content:
        log(f"{patch_info['id']} on {fname}: verify_bundle() already excludes Azam/.git.", "FIXED")
        return True, False

    odd_orig = 'odd="$(cd "$SCRIPT_DIR" && find . -mindepth 1 ! -type f ! -type d -printf \'%P\\n\' | head -n 1)"'
    act_orig = 'actual="$(cd "$SCRIPT_DIR" && find . -type f -printf \'%P\\n\' | grep -vxF -e SHA256SUMS -e SHA256SUMS.sig | LC_ALL=C sort)"'
    if odd_orig not in content or act_orig not in content:
        log(f"{patch_info['id']} on {fname}: verify_bundle() find commands not matched.", "WARN")
        return False, True

    if check_mode or dry_run:
        log(f"{patch_info['id']} on {fname}: Needs verify_bundle() exclusion patch.", "WARN" if check_mode else "APPLIED")
        return (False if check_mode else True), True

    backup_file = target_file + ".orig"
    if not os.path.exists(backup_file):
        shutil.copy2(target_file, backup_file)
        log(f"Created backup: {os.path.basename(backup_file)}", "BACKUP")

    odd_new = 'odd="$(cd "$SCRIPT_DIR" && find . -mindepth 1 -not -path \'./.git\' -not -path \'./.git/*\' -not -path \'./Azam\' -not -path \'./Azam/*\' ! -type f ! -type d -printf \'%P\\n\' | head -n 1)"'
    act_new = 'actual="$(cd "$SCRIPT_DIR" && find . -type f -not -path \'./.git/*\' -not -path \'./Azam/*\' -printf \'%P\\n\' | grep -vxF -e SHA256SUMS -e SHA256SUMS.sig -e .gitignore -e .gitattributes | LC_ALL=C sort)"'
    new_content = content.replace(odd_orig, odd_new, 1).replace(act_orig, act_new, 1)
    mode = os.stat(target_file).st_mode & 0o777
    _atomic_write_text(target_file, new_content, mode or 0o755)
    log(f"{patch_info['id']} on {fname}: Excluded repo/Azam from verify_bundle().", "APPLIED")
    return True, True


def reconcile_bundle_sha256sums(dry_run=False, check_mode=False):
    sums_path = os.path.join(ROOT_DIR, "SHA256SUMS")
    if not os.path.isfile(sums_path):
        return True

    with open(sums_path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.read().splitlines()

    updatable = re.compile(r"^(?:install-pnetlab-.*-resolute\.sh|iol-cmd\.py|pnetlab-debs/(?:Packages|Packages\.gz|Release))$")
    new_lines = []
    dirty_updatable = []
    bad_immutable = []

    for ln in lines:
        m = re.match(r"^([0-9a-f]{64})  (.+)$", ln)
        if not m:
            new_lines.append(ln)
            continue
        old_hash, rel = m.group(1), m.group(2)
        fpath = os.path.join(ROOT_DIR, rel.replace("/", os.sep))
        if not os.path.isfile(fpath):
            bad_immutable.append(f"{rel} (missing)")
            new_lines.append(ln)
            continue
        h = hashlib.sha256()
        with open(fpath, "rb") as fp:
            while True:
                b = fp.read(65536)
                if not b:
                    break
                h.update(b)
        cur_hash = h.hexdigest()
        if cur_hash != old_hash:
            if updatable.match(rel):
                dirty_updatable.append(rel)
                new_lines.append(f"{cur_hash}  {rel}")
            else:
                bad_immutable.append(f"{rel} (hash mismatch)")
                new_lines.append(ln)
        else:
            new_lines.append(ln)

    if bad_immutable:
        log(f"SHA256SUMS integrity mismatch on immutable bundle file(s): {', '.join(bad_immutable)}", "WARN")
        return False

    if not dirty_updatable:
        log("SHA256SUMS bundle checksums: Already synchronized.", "FIXED")
        return True

    if check_mode or dry_run:
        log(f"SHA256SUMS needs update for patched file(s): {', '.join(dirty_updatable)}", "WARN" if check_mode else "APPLIED")
        return False if check_mode else True

    _atomic_write_text(sums_path, "\n".join(new_lines) + "\n", 0o644)
    log(f"SHA256SUMS updated cleanly for patched file(s): {', '.join(dirty_updatable)}", "APPLIED")
    return True


def _check_bundle_markers(target_file, patch_info, markers, desc):
    with open(target_file, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()
    fname = os.path.basename(target_file)
    if any(m in content for m in markers):
        log(f"{patch_info['id']} on {fname}: {desc} hooks present.", "FIXED")
        return True, False
    log(f"{patch_info['id']} on {fname}: {desc} hook not found.", "WARN")
    return False, True


def patch_installer_qemu_optimizations(target_file, patch_info, dry_run=False, check_mode=False):
    with open(target_file, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()
    fname = os.path.basename(target_file)
    has_patches = "Azam/Patches/apply-fixes.sh" in content
    has_custom = "Azam/Customization/scripts/install-azam-skins.py" in content
    has_evepnet = "Azam/eve-pnet/apply-eve-pnet.sh" in content
    if has_patches and has_custom and has_evepnet:
        log(f"{patch_info['id']} on {fname}: Azam Patches, Customization & eve-pnet hooks already present.", "FIXED")
        return True, False

    pre_anchor = re.search(
        r'(^log "=== Verification ==="|^# ── Verification ──|step 14 "Checking the engine database\.\.\."[\s\S]*?fi)',
        content,
        re.MULTILINE,
    )
    post_anchor = re.search(
        r'^apt-get clean >> "\$LOG" 2>&1 \|\| warn "apt-get clean failed"',
        content,
        re.MULTILINE,
    )
    if not pre_anchor or not post_anchor:
        log(f"{patch_info['id']} on {fname}: Installer pre/post-verification anchors not found.", "WARN")
        return False, True
    if check_mode or dry_run:
        log(
            f"{patch_info['id']} on {fname}: Needs Azam/Patches, Azam/Customization & Azam/eve-pnet installer hooks.",
            "WARN" if check_mode else "APPLIED",
        )
        return (False if check_mode else True), True

    backup_file = target_file + ".orig"
    if not os.path.exists(backup_file):
        shutil.copy2(target_file, backup_file)

    new_content = content
    if not has_patches:
        pre_hook = (
            '\nif [ -f "$SCRIPT_DIR/Azam/Patches/apply-fixes.sh" ]; then\n'
            '    bash "$SCRIPT_DIR/Azam/Patches/apply-fixes.sh" >> "$LOG" 2>&1 || warn "Azam/Patches/apply-fixes.sh reported warnings"\n'
            'fi\n\n'
        )
        pre_m = re.search(
            r'(^log "=== Verification ==="|^# ── Verification ──|step 14 "Checking the engine database\.\.\."[\s\S]*?fi)',
            new_content,
            re.MULTILINE,
        )
        new_content = new_content[:pre_m.start()] + pre_hook + new_content[pre_m.start():]

    if not has_custom or not has_evepnet:
        post_hooks = []
        if not has_custom:
            post_hooks.append(
                'if [ -f "$SCRIPT_DIR/Azam/Customization/scripts/install-azam-skins.py" ]; then\n'
                '    python3 "$SCRIPT_DIR/Azam/Customization/scripts/install-azam-skins.py" --apply >> "$LOG" 2>&1 || warn "Azam/Customization/scripts/install-azam-skins.py reported warnings"\n'
                'fi'
            )
        if not has_evepnet:
            post_hooks.append(
                'if [ -f "$SCRIPT_DIR/Azam/eve-pnet/apply-eve-pnet.sh" ]; then\n'
                '    bash "$SCRIPT_DIR/Azam/eve-pnet/apply-eve-pnet.sh" >> "$LOG" 2>&1 || warn "Azam/eve-pnet/apply-eve-pnet.sh reported warnings"\n'
                'fi'
            )
        post_block = "\n" + "\n".join(post_hooks) + "\n\n"
        post_m = re.search(
            r'^apt-get clean >> "\$LOG" 2>&1 \|\| warn "apt-get clean failed"',
            new_content,
            re.MULTILINE,
        )
        new_content = new_content[:post_m.start()] + post_block + new_content[post_m.start():]

    mode = os.stat(target_file).st_mode & 0o777
    _atomic_write_text(target_file, new_content, mode or 0o755)
    log(f"{patch_info['id']} on {fname}: Injected Azam Patches (pre-verify) + Customization & eve-pnet (post-verify) hooks.", "APPLIED")
    return True, True


def reconcile_pnetlab_debs(dry_run=False, check_mode=False):
    import gzip
    debs_dir = os.path.join(ROOT_DIR, "pnetlab-debs")
    pkg_path = os.path.join(debs_dir, "Packages")
    pkg_gz_path = os.path.join(debs_dir, "Packages.gz")
    rel_path = os.path.join(debs_dir, "Release")

    if not os.path.isdir(debs_dir) or not os.path.isfile(pkg_path):
        return True

    with open(pkg_path, "rb") as f:
        pkg_raw = f.read()

    needs_lf_fix = b"\r" in pkg_raw
    normalized_pkg = pkg_raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")

    needs_gz_sync = False
    gz_sha256_cur = None
    if not os.path.isfile(pkg_gz_path):
        needs_gz_sync = True
    else:
        try:
            with gzip.open(pkg_gz_path, "rb") as f:
                if f.read() != normalized_pkg:
                    needs_gz_sync = True
            with open(pkg_gz_path, "rb") as f:
                gz_sha256_cur = hashlib.sha256(f.read()).hexdigest()
        except Exception:
            needs_gz_sync = True

    p_sha256 = hashlib.sha256(normalized_pkg).hexdigest()

    needs_rel_sync = False
    existing_headers = []
    if not os.path.isfile(rel_path):
        needs_rel_sync = True
    else:
        with open(rel_path, "r", encoding="utf-8", errors="ignore") as f:
            rel_txt = f.read()
        for ln in rel_txt.splitlines():
            if ln.startswith(("Origin:", "Label:", "Suite:", "Codename:", "Architectures:", "Components:")):
                existing_headers.append(ln)
            elif ln.startswith("MD5Sum:"):
                break
        if p_sha256 not in rel_txt or (gz_sha256_cur and gz_sha256_cur not in rel_txt):
            needs_rel_sync = True

    if not (needs_lf_fix or needs_gz_sync or needs_rel_sync):
        log("pnetlab-debs repository index and checksums: Already synchronized.", "FIXED")
        return True

    if check_mode or dry_run:
        log("pnetlab-debs repository index and checksums: Needs reconciliation.", "WARN" if check_mode else "APPLIED")
        return False if check_mode else True

    if needs_lf_fix:
        tmp_pkg = f"{pkg_path}.tmp.{os.getpid()}"
        with open(tmp_pkg, "wb") as f:
            f.write(normalized_pkg)
        os.replace(tmp_pkg, pkg_path)

    tmp_gz = f"{pkg_gz_path}.tmp.{os.getpid()}"
    with gzip.GzipFile(tmp_gz, "wb", mtime=0) as f_out:
        f_out.write(normalized_pkg)
    os.replace(tmp_gz, pkg_gz_path)

    with open(pkg_gz_path, "rb") as f:
        gz_bytes = f.read()

    p_len = len(normalized_pkg)
    gz_len = len(gz_bytes)
    lines = list(existing_headers) + [
        f"Date: {email.utils.formatdate(usegmt=True)}",
        "MD5Sum:",
        f" {hashlib.md5(normalized_pkg).hexdigest()} {p_len:>16} Packages",
        f" {hashlib.md5(gz_bytes).hexdigest()} {gz_len:>16} Packages.gz",
        "SHA1:",
        f" {hashlib.sha1(normalized_pkg).hexdigest()} {p_len:>16} Packages",
        f" {hashlib.sha1(gz_bytes).hexdigest()} {gz_len:>16} Packages.gz",
        "SHA256:",
        f" {p_sha256} {p_len:>16} Packages",
        f" {hashlib.sha256(gz_bytes).hexdigest()} {gz_len:>16} Packages.gz",
        "SHA512:",
        f" {hashlib.sha512(normalized_pkg).hexdigest()} {p_len:>16} Packages",
        f" {hashlib.sha512(gz_bytes).hexdigest()} {gz_len:>16} Packages.gz",
        "",
    ]
    tmp_rel = f"{rel_path}.tmp.{os.getpid()}"
    with open(tmp_rel, "wb") as f:
        f.write("\n".join(lines).encode("utf-8"))
    os.replace(tmp_rel, rel_path)

    log("pnetlab-debs repository index and checksums: Normalized to LF and updated Release checksums.", "APPLIED")
    return True


def _is_apache_reverse_proxy():
    """Return True if Apache is present AND actively proxying to 127.0.0.1:8024/8029."""
    try:
        r_act = subprocess.run(["systemctl", "is-active", "apache2"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5)
        r_ena = subprocess.run(["systemctl", "is-enabled", "apache2"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5)
        apache_present = (r_act.stdout.strip() == "active") or (r_ena.stdout.strip() in ("enabled", "enabled-runtime", "static"))
    except Exception:
        apache_present = False
    if not apache_present:
        return False

    proxy_re = re.compile(r"(?m)^[ \t]*[^#\s].*(?:127\.0\.0\.1|localhost|\[::1\]):(?:8024|8029)\b")
    for pat in ("/etc/apache2/sites-enabled/*.conf", "/etc/apache2/conf-enabled/*.conf"):
        for cfg in glob.glob(pat):
            try:
                with open(cfg, "r", encoding="utf-8", errors="ignore") as f:
                    if proxy_re.search(f.read()):
                        return True
            except Exception:
                pass
    log("apache2 is active/enabled without a PNetLab loopback ProxyPass (:8024/:8029); Pure Go pnetlab-webd.socket on :80/:443 may hit EADDRINUSE.", "WARN")
    return False


def _run_host_script(script_path, extra_args=None, dry_run=False, check_mode=False):
    cmd = [sys.executable, script_path]
    if extra_args:
        cmd.extend(extra_args)
    if check_mode:
        cmd.append("--check")
    elif dry_run:
        cmd.append("--dry-run")
    res = subprocess.run(cmd)
    if res.returncode != 0:
        log(f"{os.path.basename(script_path)} exited with code {res.returncode}.", "WARN")
        return False
    return True


def _is_satellite_role():
    """Return True when /etc/pnetlab/role.conf configures this node as role = satellite."""
    role_conf = "/etc/pnetlab/role.conf"
    if os.path.isfile(role_conf):
        try:
            with open(role_conf, "r", encoding="utf-8", errors="ignore") as f:
                return bool(re.search(r"(?im)^[ \t]*role[ \t]*=[ \t]*satellite\b", f.read()))
        except Exception:
            pass
    return False


def _is_pnet_extd_reverse_proxy():
    """Return True when eve-pnet's local pnet-extd TLS reverse proxy is active."""
    if os.name != "posix" or not os.path.isfile("/etc/systemd/system/pnet-extd.service"):
        return False
    try:
        r = subprocess.run(["systemctl", "is-active", "--quiet", "pnet-extd"], timeout=5)
        return r.returncode == 0
    except Exception:
        return False


def _reconcile_web_ingress(dry_run=False, check_mode=False):
    """Reconcile /etc/pnetlab/webd.conf and /etc/systemd/system/pnetlab-webd.socket cleanly."""
    if not os.path.isdir("/opt/unetlab") or os.name != "posix":
        return True, False

    need_webd_restart = False
    ok = True
    drifted = False

    if _is_satellite_role():
        try:
            r_act = subprocess.run(["systemctl", "is-active", "apache2"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5)
            r_ena = subprocess.run(["systemctl", "is-enabled", "apache2"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5)
            sat_apache = (r_act.stdout.strip() == "active") or (r_ena.stdout.strip() in ("enabled", "enabled-runtime", "static"))
        except Exception:
            sat_apache = False
        if sat_apache:
            drifted = True
            if check_mode:
                log("Unused apache2 service is active/enabled on satellite role (--check failed).", "WARN")
                ok = False
            elif dry_run:
                log("Would disable/stop unused apache2 on satellite role (Dry Run).", "APPLIED")
            else:
                subprocess.run(["systemctl", "disable", "--now", "apache2"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                log("Disabled unused apache2 on satellite role; switching pnetlab-webd to Pure Go health listener.", "APPLIED")

    is_apache = _is_apache_reverse_proxy()
    has_reverse_proxy = is_apache or _is_pnet_extd_reverse_proxy()

    # 1. /etc/pnetlab/webd.conf trust_forwarded policy
    webd_conf = "/etc/pnetlab/webd.conf"
    if os.path.isfile(webd_conf):
        with open(webd_conf, "r", encoding="utf-8", errors="replace") as fp:
            webd_content = fp.read()

        if has_reverse_proxy:
            proxy_name = "Apache" if is_apache else "pnet-extd"
            m_no = re.search(r"(?m)^[ \t]*#?[ \t]*trust_forwarded[ \t]*=[ \t]*no\b", webd_content)
            if m_no:
                drifted = True
                if check_mode:
                    log(f"trust_forwarded = no in /etc/pnetlab/webd.conf behind {proxy_name} (--check failed).", "WARN")
                    ok = False
                elif dry_run:
                    log("Would enable trust_forwarded = yes in /etc/pnetlab/webd.conf (Dry Run).", "APPLIED")
                else:
                    new_webd = re.sub(r"(?m)^[ \t]*#?[ \t]*trust_forwarded[ \t]*=[ \t]*no\b", "trust_forwarded = yes", webd_content)
                    _atomic_write_text(webd_conf, new_webd, 0o640)
                    try:
                        import grp
                        gid = grp.getgrnam("www-data").gr_gid
                        os.chown(webd_conf, 0, gid)
                    except Exception:
                        pass
                    need_webd_restart = True
                    log(f"Enabled trust_forwarded = yes in /etc/pnetlab/webd.conf for {proxy_name} reverse proxy.", "APPLIED")
        else:
            m_yes = re.search(r"(?m)^[ \t]*trust_forwarded[ \t]*=[ \t]*yes\b", webd_content)
            if m_yes:
                drifted = True
                if check_mode:
                    log("trust_forwarded = yes enabled in Pure Go mode without reverse proxy (--check failed).", "WARN")
                    ok = False
                elif dry_run:
                    log("Would disable trust_forwarded = no for Pure Go mode (Dry Run).", "APPLIED")
                else:
                    new_webd = re.sub(r"(?m)^[ \t]*trust_forwarded[ \t]*=[ \t]*yes\b", "trust_forwarded = no", webd_content)
                    _atomic_write_text(webd_conf, new_webd, 0o640)
                    try:
                        import grp
                        gid = grp.getgrnam("www-data").gr_gid
                        os.chown(webd_conf, 0, gid)
                    except Exception:
                        pass
                    need_webd_restart = True
                    log("Set trust_forwarded = no in /etc/pnetlab/webd.conf for Pure Go :443 mode (prevents header spoofing).", "APPLIED")

    # 2. pnetlab-webd.socket reconciliation
    socket_unit = "/etc/systemd/system/pnetlab-webd.socket"
    pkg_socket_exists = os.path.exists("/lib/systemd/system/pnetlab-webd.socket") or os.path.exists("/usr/lib/systemd/system/pnetlab-webd.socket")
    if pkg_socket_exists:
        is_masked = os.path.islink(socket_unit) and os.readlink(socket_unit) == "/dev/null"
        r_sock_act = subprocess.run(["systemctl", "is-active", "--quiet", "pnetlab-webd.socket"], timeout=5).returncode == 0
        r_sock_ena = subprocess.run(["systemctl", "is-enabled", "--quiet", "pnetlab-webd.socket"], timeout=5).returncode == 0

        if is_apache:
            desired_sock = (
                "[Unit]\n"
                "Description=PNetLab web daemon socket (internal loopback behind Apache)\n\n"
                "[Socket]\n"
                "ListenStream=127.0.0.1:8029\n"
                "NoDelay=true\n"
                "Service=pnetlab-webd.service\n\n"
                "[Install]\n"
                "WantedBy=sockets.target\n"
            )
            cur_sock = ""
            if os.path.isfile(socket_unit) and not is_masked:
                with open(socket_unit, "r", encoding="utf-8", errors="replace") as fp:
                    cur_sock = fp.read()
            if is_masked or cur_sock != desired_sock or not r_sock_act or not r_sock_ena:
                drifted = True
                if check_mode:
                    log("Apache-fronted pnetlab-webd.socket is not configured on 127.0.0.1:8029 or not active (--check failed).", "WARN")
                    ok = False
                elif dry_run:
                    log("Would configure and enable pnetlab-webd.socket on 127.0.0.1:8029 (Dry Run).", "APPLIED")
                else:
                    subprocess.run(["systemctl", "stop", "pnetlab-webd.service"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    subprocess.run(["systemctl", "unmask", "pnetlab-webd.socket"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if os.path.islink(socket_unit):
                        os.remove(socket_unit)
                    os.makedirs("/etc/systemd/system", exist_ok=True)
                    _atomic_write_text(socket_unit, desired_sock, 0o644)
                    subprocess.run(["systemctl", "daemon-reload"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    subprocess.run(["systemctl", "reset-failed", "pnetlab-webd.socket"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    r1 = subprocess.run(["systemctl", "enable", "pnetlab-webd.socket"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    r2 = subprocess.run(["systemctl", "restart", "pnetlab-webd.socket"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    r3 = subprocess.run(["systemctl", "start", "pnetlab-webd.service"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if r1.returncode != 0 or r2.returncode != 0 or r3.returncode != 0:
                        log("Failed to reload/restart Apache-mode pnetlab-webd.socket.", "WARN")
                        ok = False
                    else:
                        log("Configured loopback listener (127.0.0.1:8029) for Apache-fronted pnetlab-webd.socket.", "APPLIED")
                    need_webd_restart = False
        else:
            stale_override = is_masked
            extd_active = _is_pnet_extd_reverse_proxy()
            extd_override = os.path.isfile("/etc/systemd/system/pnetlab-webd.socket.d/override.conf")
            if extd_active or extd_override:
                # eve-pnet's pnet-extd owns :443/:80 and forwards to 127.0.0.1:8024 while
                # pnetlab-webd.socket uses drop-in override.conf (127.0.0.1:8443/8080); do not reclaim :443/:80.
                pass
            else:
                if os.path.isfile(socket_unit) and not is_masked:
                    with open(socket_unit, "r", encoding="utf-8", errors="replace") as fp:
                        if "127.0.0.1:8029" in fp.read():
                            stale_override = True
                if stale_override or not r_sock_act or not r_sock_ena:
                    drifted = True
                    if check_mode:
                        log("Pure Go pnetlab-webd.socket is stale/masked or inactive (--check failed).", "WARN")
                        ok = False
                    elif dry_run:
                        log("Would restore/enable Pure Go :443/:80 pnetlab-webd.socket (Dry Run).", "APPLIED")
                    else:
                        subprocess.run(["systemctl", "stop", "pnetlab-webd.service"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        if os.path.lexists(socket_unit):
                            if is_masked:
                                subprocess.run(["systemctl", "unmask", "pnetlab-webd.socket"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                            if os.path.lexists(socket_unit):
                                os.remove(socket_unit)
                        subprocess.run(["systemctl", "daemon-reload"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        subprocess.run(["systemctl", "reset-failed", "pnetlab-webd.socket"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        r1 = subprocess.run(["systemctl", "enable", "pnetlab-webd.socket"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        r2 = subprocess.run(["systemctl", "restart", "pnetlab-webd.socket"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        r3 = subprocess.run(["systemctl", "start", "pnetlab-webd.service"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        if r1.returncode != 0 or r2.returncode != 0 or r3.returncode != 0:
                            log("Failed to restore/start Pure Go pnetlab-webd.socket.", "WARN")
                            ok = False
                        else:
                            log("Activated native Pure Go :443/:80 pnetlab-webd.socket cleanly.", "APPLIED")
                        need_webd_restart = False

    if need_webd_restart and not dry_run and not check_mode:
        subprocess.run(["systemctl", "restart", "pnetlab-webd.service"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    return ok, drifted


def _normalize_config_script_escapes(script_name, src):
    """Escape Python 3.12+ invalid regex escapes ONLY inside non-raw string literals."""
    bad_chars = {
        "config_ceos.py": ("$", "("),
        "config_junosvex.py": ("w",),
    }.get(script_name, ())
    if not bad_chars:
        return src
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except tokenize.TokenError:
        return src
    new_tokens = []
    changed = False
    for tok in tokens:
        if tok.type == tokenize.STRING:
            sval = tok.string
            q_idx = min([i for i in (sval.find("'"), sval.find('"')) if i != -1])
            prefix = sval[:q_idx]
            if "r" not in prefix.lower():
                quote = sval[q_idx:q_idx + 3] if sval[q_idx:q_idx + 3] in ("'''", '"""') else sval[q_idx]
                body = sval[q_idx + len(quote):-len(quote)]
                out_chars = []
                i = 0
                mod = False
                while i < len(body):
                    if body[i] == "\\" and i + 1 < len(body):
                        nxt = body[i + 1]
                        if nxt in bad_chars:
                            out_chars.append("\\\\" + nxt)
                            mod = True
                        else:
                            out_chars.append("\\" + nxt)
                        i += 2
                    else:
                        out_chars.append(body[i])
                        i += 1
                if mod:
                    changed = True
                    tok = tokenize.TokenInfo(tok.type, prefix + quote + "".join(out_chars) + quote, tok.start, tok.end, tok.line)
        new_tokens.append(tok)
    if not changed:
        return src
    return tokenize.untokenize(new_tokens)


def _harden_config_script_eof(src):
    """AST-guided pexpect.EOF spin-loop hardener (preserves existing EOF handlers & scope)."""
    if "pexpect" not in src:
        return src
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return src
    has_time_module = any(
        isinstance(n, ast.Import) and any((a.asname or a.name) == "time" for a in n.names)
        for n in ast.walk(tree)
    )
    lines = src.splitlines(keepends=True)
    # List of (insert_line_idx_0based, text) applied bottom-up so line numbers remain valid
    edits = []

    def _is_eof_handler(h):
        if h.type is None:
            return False
        txt = ast.unparse(h.type)
        return "EOF" in txt

    def _is_timeout_handler(h):
        if h.type is None:
            return False
        return "TIMEOUT" in ast.unparse(h.type)

    def _visit_stmt_list(stmts, in_func):
        for st in stmts:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _visit_stmt_list(st.body, True)
            elif isinstance(st, ast.ClassDef):
                _visit_stmt_list(st.body, False)
            elif isinstance(st, ast.While) and in_func:
                if isinstance(st.test, ast.Compare) and any(
                    isinstance(c, ast.UnaryOp) and isinstance(c.op, ast.USub) and isinstance(c.operand, ast.Constant) and c.operand.value == 1
                    for c in ast.walk(st.test)
                ):
                    for body_st in st.body:
                        if isinstance(body_st, ast.Try) and body_st.handlers:
                            if any(_is_eof_handler(h) for h in body_st.handlers):
                                continue
                            # Pick bare except or TIMEOUT handler (never widen TIMEOUT to Exception)
                            target_h = None
                            for h in body_st.handlers:
                                if h.type is None or _is_timeout_handler(h):
                                    target_h = h
                                    break
                            if target_h is None or not target_h.body:
                                continue
                            h_ind = " " * target_h.col_offset
                            b_ind = " " * (target_h.col_offset + 4)
                            edits.append((target_h.lineno - 1, f"{h_ind}except pexpect.EOF:\n{b_ind}return False\n"))
                            last_st = target_h.body[-1]
                            if has_time_module and not isinstance(last_st, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                                ins_after = getattr(last_st, "end_lineno", last_st.lineno)
                                if ins_after <= len(lines) and lines[ins_after - 1] and not lines[ins_after - 1].endswith("\n"):
                                    edits.append((ins_after, f"\n{b_ind}time.sleep(0.2)\n"))
                                else:
                                    edits.append((ins_after, f"{b_ind}time.sleep(0.2)\n"))
                            break
                _visit_stmt_list(st.body, in_func)
            else:
                for child_attr in ("body", "orelse", "finalbody"):
                    sub = getattr(st, child_attr, None)
                    if isinstance(sub, list) and sub and isinstance(sub[0], ast.stmt):
                        _visit_stmt_list(sub, in_func)

    _visit_stmt_list(tree.body, False)
    if not edits:
        return src
    for idx, text in sorted(edits, key=lambda item: item[0], reverse=True):
        lines.insert(idx, text)
    return "".join(lines)


def _apply_host_app_hardening(dry_run=False, check_mode=False):
    if not os.path.isdir("/opt/unetlab") or os.name != "posix":
        return True, 0, 0

    ok_count = 0
    fail_count = 0

    # 1. Auxiliary scripts shebangs (pnet_bgpparse.py etc.)
    scripts_dir = "/opt/unetlab/scripts"
    if os.path.isdir(scripts_dir):
        for script_name in ("pnet_bgpparse.py", "pnet_enginedb.py", "pnet_protodecode.py", "pnet_validation_transport.py"):
            sp = os.path.join(scripts_dir, script_name)
            if os.path.isfile(sp):
                with open(sp, "r", encoding="utf-8", errors="replace") as fp:
                    s_content = fp.read()
                if not s_content.startswith("#!"):
                    if check_mode:
                        log(f"{sp} missing python3 shebang (--check failed).", "WARN")
                        fail_count += 1
                    elif dry_run:
                        log(f"Would add python3 shebang to {sp} (Dry Run).", "APPLIED")
                        ok_count += 1
                    else:
                        _atomic_write_text(sp, "#!/usr/bin/env python3\n" + s_content, 0o755)
                        log(f"Added python3 shebang to {sp}.", "APPLIED")
                        ok_count += 1

    # 3. Cluster SSH ED25519 keypair
    ssh_dir = "/root/.ssh"
    key_file = os.path.join(ssh_dir, "id_ed25519")
    if not os.path.exists(key_file):
        if check_mode:
            log(f"Missing {key_file} (--check failed).", "WARN")
            fail_count += 1
        elif not dry_run:
            os.makedirs(ssh_dir, mode=0o700, exist_ok=True)
            subprocess.run(["ssh-keygen", "-t", "ed25519", "-N", "", "-f", key_file], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if os.path.exists(key_file):
                os.chmod(key_file, 0o600)
                log("Generated node cluster ED25519 SSH keypair.", "APPLIED")
                ok_count += 1

    # 4. Guard legacy cgroup v1 release_agent writes in /opt/ovf/ovfstartup.sh (fail on cgroup v2)
    ovf_script = "/opt/ovf/ovfstartup.sh"
    if os.path.isfile(ovf_script):
        with open(ovf_script, "r", encoding="utf-8", errors="replace") as fp:
            ovf_content = fp.read()
        ovf_cpu_re = re.compile(r'(?m)^echo "/opt/unetlab/scripts/remove-empty-cpu-cgroup\.sh" > /sys/fs/cgroup/cpu/release_agent[ \t]*$')
        ovf_mem_re = re.compile(r'(?m)^echo "/opt/unetlab/scripts/remove-empty-memory-cgroup\.sh" > /?sys/fs/cgroup/memory/release_agent[ \t]*$')
        if ovf_cpu_re.search(ovf_content) or ovf_mem_re.search(ovf_content):
            if check_mode:
                log(f"{ovf_script} has unguarded cgroup v1 release_agent writes (--check failed).", "WARN")
                fail_count += 1
            elif dry_run:
                log(f"Would guard cgroup v1 release_agent writes in {ovf_script} (Dry Run).", "APPLIED")
                ok_count += 1
            else:
                ovf_backup = ovf_script + ".orig"
                if not os.path.exists(ovf_backup):
                    shutil.copy2(ovf_script, ovf_backup)
                new_ovf = ovf_cpu_re.sub(
                    '[ -w /sys/fs/cgroup/cpu/release_agent ] && echo "/opt/unetlab/scripts/remove-empty-cpu-cgroup.sh" > /sys/fs/cgroup/cpu/release_agent || true',
                    ovf_content,
                )
                new_ovf = ovf_mem_re.sub(
                    '[ -w /sys/fs/cgroup/memory/release_agent ] && echo "/opt/unetlab/scripts/remove-empty-memory-cgroup.sh" > /sys/fs/cgroup/memory/release_agent || true',
                    new_ovf,
                )
                _atomic_write_text(ovf_script, new_ovf, 0o755)
                log(f"Guarded cgroup v1 release_agent writes in {ovf_script}.", "APPLIED")
                ok_count += 1

    # 9. Wire pnet-satellite-join to flock-serializing /usr/local/sbin/pnet-rrsync wrapper and post-join self-heal
    sat_join = "/opt/unetlab/scripts/pnet-satellite-join"
    if os.path.isfile(sat_join):
        with open(sat_join, "r", encoding="utf-8", errors="replace") as fp:
            sj_content = fp.read()
        need_rrsync = bool(re.search(r'(?m)^RRSYNC\s*=\s*"/usr/bin/rrsync"', sj_content))
        webd_re = re.compile(r'(?m)^([ \t]*)subprocess\.run\(\["systemctl", "restart", "pnetlab-webd"\]\)[ \t]*$')
        azam_call_re = re.compile(
            r'(?m)^([ \t]*)subprocess\.run\(\["/usr/local/sbin/pnet-azam-selfheal", "--force"\], check=False\)[ \t]*$'
        )
        need_azam_sh = ("pnet-azam-selfheal" not in sj_content) and bool(webd_re.search(sj_content))
        need_eve_sh = ("eve-pnet-selfheal" not in sj_content) and (bool(azam_call_re.search(sj_content)) or need_azam_sh)
        if need_rrsync or need_azam_sh or need_eve_sh:
            if check_mode:
                if need_rrsync:
                    log(f"{sat_join} still references non-blocking /usr/bin/rrsync (--check failed).", "WARN")
                if need_azam_sh:
                    log(f"{sat_join} missing post-join pnet-azam-selfheal --force hook (--check failed).", "WARN")
                if need_eve_sh:
                    log(f"{sat_join} missing post-join eve-pnet-selfheal hook (--check failed).", "WARN")
                fail_count += 1
            elif dry_run:
                log(f"Would harden {sat_join} (rrsync={need_rrsync}, azam_selfheal={need_azam_sh}, eve_selfheal={need_eve_sh}) (Dry Run).", "APPLIED")
                ok_count += 1
            else:
                sj_backup = sat_join + ".orig"
                if not os.path.exists(sj_backup):
                    shutil.copy2(sat_join, sj_backup)
                new_sj = sj_content
                if need_rrsync:
                    new_sj = re.sub(
                        r'(?m)^RRSYNC\s*=\s*"/usr/bin/rrsync"',
                        'RRSYNC = "/usr/local/sbin/pnet-rrsync"',
                        new_sj,
                    )
                if need_azam_sh:
                    new_sj = webd_re.sub(
                        lambda m: (
                            f'{m.group(0)}\n'
                            f'{m.group(1)}if os.path.isfile("/usr/local/sbin/pnet-azam-selfheal"):\n'
                            f'{m.group(1)}    subprocess.run(["/usr/local/sbin/pnet-azam-selfheal", "--force"], check=False)'
                        ),
                        new_sj,
                        count=1,
                    )
                if need_eve_sh:
                    azam_call_re = re.compile(
                        r'(?m)^([ \t]*)subprocess\.run\(\["/usr/local/sbin/pnet-azam-selfheal", "--force"\], check=False\)[ \t]*$'
                    )
                    if azam_call_re.search(new_sj):
                        new_sj = azam_call_re.sub(
                            lambda m: (
                                f'{m.group(0)}\n'
                                f'{m.group(1)}if os.path.isfile("/usr/local/sbin/eve-pnet-selfheal"):\n'
                                f'{m.group(1)}    subprocess.run(["/usr/local/sbin/eve-pnet-selfheal"], check=False)'
                            ),
                            new_sj,
                            count=1,
                        )
                if new_sj != sj_content:
                    _atomic_write_text(sat_join, new_sj, 0o755)
                    log(f"Hardened {sat_join} (rrsync={need_rrsync}, azam_selfheal={need_azam_sh}, eve_selfheal={need_eve_sh}).", "APPLIED")
                ok_count += 1

    # 10. Harden all /opt/unetlab/config_scripts/{config,wrconf}_*.py against 100% CPU pexpect.EOF spin loops
    cfg_dir = "/opt/unetlab/config_scripts"
    if os.path.isdir(cfg_dir):
        patched_cfgs = []
        dirty_cfgs = []
        cfg_targets = sorted(
            glob.glob(os.path.join(cfg_dir, "config_*.py"))
            + glob.glob(os.path.join(cfg_dir, "wrconf_*.py"))
        )
        for cfg_path in cfg_targets:
            try:
                with open(cfg_path, "r", encoding="utf-8", errors="ignore") as fp:
                    src = fp.read()
            except OSError:
                continue
            if "pexpect" not in src:
                continue
            new_src = _harden_config_script_eof(src)
            if new_src != src:
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", SyntaxWarning)
                        compile(new_src, cfg_path, "exec")
                except SyntaxError as se:
                    log(f"Skipping config script harden due to syntax guard in {cfg_path}: {se}", "WARN")
                    fail_count += 1
                    continue
                if check_mode or dry_run:
                    dirty_cfgs.append(os.path.basename(cfg_path))
                else:
                    mode = os.stat(cfg_path).st_mode & 0o777
                    _atomic_write_text(cfg_path, new_src, mode or 0o755)
                    patched_cfgs.append(os.path.basename(cfg_path))

        if dirty_cfgs:
            msg = f"{len(dirty_cfgs)} config_*/wrconf_* script(s) still contain unbounded EOF spin loops ({', '.join(dirty_cfgs[:5])})"
            if check_mode:
                log(f"{msg} (--check failed).", "WARN")
                fail_count += 1
            else:
                log(f"Would harden {msg} (Dry Run).", "APPLIED")
                ok_count += 1
        elif patched_cfgs:
            log(f"Hardened {len(patched_cfgs)} upstream config_*.py script(s) against pexpect.EOF CPU spin.", "APPLIED")
            ok_count += 1
        else:
            ok_count += 1

        # Fix Python 3.12+ SyntaxWarning invalid escape sequences in config_ceos.py & config_junosvex.py
        sw_fixed = []
        sw_dirty = []
        for sw_name in ("config_ceos.py", "config_junosvex.py"):
            sw_p = os.path.join(cfg_dir, sw_name)
            if not os.path.isfile(sw_p):
                continue
            try:
                sw_src = open(sw_p, "r", encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            sw_new = _normalize_config_script_escapes(sw_name, sw_src)
            if sw_new != sw_src:
                try:
                    compile(sw_new, sw_p, "exec")
                except SyntaxError:
                    continue
                if check_mode or dry_run:
                    sw_dirty.append(sw_name)
                else:
                    mode = os.stat(sw_p).st_mode & 0o777
                    _atomic_write_text(sw_p, sw_new, mode or 0o755)
                    sw_fixed.append(sw_name)
        if sw_dirty:
            msg = f"Invalid regex escape SyntaxWarning in {', '.join(sw_dirty)}"
            if check_mode:
                log(f"{msg} (--check failed).", "WARN")
                fail_count += 1
            else:
                log(f"Would fix {msg} (Dry Run).", "APPLIED")
                ok_count += 1
        elif sw_fixed:
            log(f"Normalized regex escape sequences in {', '.join(sw_fixed)} (zero Python 3.12+ SyntaxWarnings).", "APPLIED")
            ok_count += 1

        # 11. Enforce overlay parity for hardened config_* scripts (Bug 16: config_cat9kv.py, config_asav.py, etc.)
        overlay_dir = os.path.join(SCRIPT_DIR, "overlays")
        managed_cfg_overlays = (
            "config_vios.py", "config_viosl2.py", "config_asav.py",
            "config_vtedge.py", "config_c8000vcm.py", "config_csr1000v.py", "config_cat9kv.py",
        )
        drifted_overlays = []
        synced_overlays = []
        for ov_name in managed_cfg_overlays:
            src_ov = os.path.join(overlay_dir, ov_name)
            dst_ov = os.path.join(cfg_dir, ov_name)
            if not os.path.isfile(src_ov):
                continue
            src_bytes = open(src_ov, "rb").read()
            dst_bytes = open(dst_ov, "rb").read() if os.path.isfile(dst_ov) else b""
            if src_bytes != dst_bytes:
                if check_mode or dry_run:
                    drifted_overlays.append(ov_name)
                else:
                    shutil.copy2(src_ov, dst_ov + f".tmp.{os.getpid()}")
                    os.chmod(dst_ov + f".tmp.{os.getpid()}", 0o755)
                    os.replace(dst_ov + f".tmp.{os.getpid()}", dst_ov)
                    synced_overlays.append(ov_name)
        if drifted_overlays:
            msg = f"Config script overlay drift detected ({', '.join(drifted_overlays)})"
            if check_mode:
                log(f"{msg} (--check failed).", "WARN")
                fail_count += 1
            else:
                log(f"Would sync {msg} (Dry Run).", "APPLIED")
                ok_count += 1
        elif synced_overlays:
            log(f"Synchronized config script overlay(s): {', '.join(synced_overlays)}.", "APPLIED")
            ok_count += 1
        else:
            ok_count += 1

    # 12. Fix ALL 6 Cat9Kv Doppler XML <port_count> mismatches with `seq 1 25` (Bug 23)
    cat9k_prep_fixed = 0
    cat9k_prep_dirty = []
    for c9_name in ("prep_cat9kv.sh", "init_cat9kv.sh", "prep_cat9kvuadp.sh", "init_cat9kvuadp.sh", "prep_cat9kvq200.sh", "init_cat9kvq200.sh"):
        c9_p = os.path.join("/opt/unetlab/config_scripts", c9_name)
        if not os.path.isfile(c9_p):
            continue
        c9_src = open(c9_p, "r", encoding="utf-8", errors="replace").read()
        if "$(seq 1 25)" in c9_src and re.search(r"<port_count>(?:8|24)</port_count>", c9_src):
            if check_mode or dry_run:
                cat9k_prep_dirty.append(c9_name)
            else:
                if not os.path.exists(c9_p + ".orig"):
                    shutil.copy2(c9_p, c9_p + ".orig")
                new_c9 = re.sub(r"<port_count>(?:8|24)</port_count>", "<port_count>25</port_count>", c9_src)
                _atomic_write_text(c9_p, new_c9, 0o755)
                cat9k_prep_fixed += 1
    if cat9k_prep_dirty:
        msg = f"Cat9Kv Doppler XML <port_count> mismatch in {', '.join(cat9k_prep_dirty)}"
        if check_mode:
            log(f"{msg} (Bug 23 --check failed).", "WARN")
            fail_count += 1
        else:
            log(f"Would fix {msg} (Dry Run).", "APPLIED")
            ok_count += 1
    elif cat9k_prep_fixed:
        log(f"Fixed Doppler XML <port_count>25</port_count> in {cat9k_prep_fixed} Cat9Kv script(s).", "APPLIED")
        ok_count += 1
    else:
        ok_count += 1

    # 13. Fix fix_iol_nvram.sh & recover_iol_nvram.sh 8.4.x path handling (Bug 26)
    fix_iol_script = (
        "#!/bin/bash\n"
        "# Hardened by Azam/Patches (Bug 26): supports 8.4.x /opt/unetlab/tmp/<session>/<node_session>/nvram_%05d\n"
        "# as well as legacy /opt/unetlab/tmp/<pod>/<uuid>/<node_id>/nvram_%05d.\n"
        "if [ ${#} -ne 1 ]; then\n"
        "    echo 'ERROR: Must need a NVRAM file as argument.'\n"
        "    exit 1\n"
        "fi\n"
        "if ! printf '%s\\n' \"$1\" | grep -qE '^/opt/unetlab/tmp/([0-9]+/[0-9]+|[0-9]+/[0-9a-f-]{36}/[0-9]+)/nvram_[0-9]{5}$'; then\n"
        "    echo 'ERROR: File is not valid.'\n"
        "    exit 2\n"
        "fi\n"
        "if [ ! -f \"$1\" ]; then\n"
        "    echo 'ERROR: File does not exist.'\n"
        "    exit 3\n"
        "fi\n"
        "NVRAM_FILE=$(basename -- \"$1\")\n"
        "NVRAM_ID=$((10#${NVRAM_FILE#nvram_}))\n"
        "NODE_DIR=$(dirname -- \"$1\")\n"
        "NODE_ID=$((10#$(basename -- \"$NODE_DIR\")))\n"
        "if printf '%s\\n' \"$1\" | grep -qE '^/opt/unetlab/tmp/[0-9]+/[0-9a-f-]{36}/[0-9]+/nvram_[0-9]{5}$'; then\n"
        "    POD_DIR=$((10#$(basename -- \"$(dirname -- \"$(dirname -- \"$NODE_DIR\")\")\")))\n"
        "    EXPECTED_ID=$(( (NODE_ID << 4) + POD_DIR ))\n"
        "else\n"
        "    EXPECTED_ID=\"$NODE_ID\"\n"
        "fi\n"
        "if [ \"$EXPECTED_ID\" -ne \"$NVRAM_ID\" ] 2>/dev/null; then\n"
        "    mv -f -- \"$1\" \"${NODE_DIR}/nvram_$(printf '%05d' \"$EXPECTED_ID\")\"\n"
        "fi\n"
        "exit 0\n"
    )
    rec_iol_script = (
        "#!/bin/bash\n"
        "# Hardened by Azam/Patches (Bug 26): supports 8.4.x numeric session paths and legacy UUID paths.\n"
        "while IFS= read -r -d '' NVRAM; do\n"
        "    [ -f \"$NVRAM\" ] || continue\n"
        "    NVRAM_FILE=$(basename -- \"$NVRAM\")\n"
        "    case \"$NVRAM_FILE\" in\n"
        "        nvram_[0-9][0-9][0-9][0-9][0-9]) ;;\n"
        "        *) continue ;;\n"
        "    esac\n"
        "    NODE_DIR=$(dirname -- \"$NVRAM\")\n"
        "    NODE_ID=$((10#$(basename -- \"$NODE_DIR\")))\n"
        "    NVRAM_ID=$((10#${NVRAM_FILE#nvram_}))\n"
        "    if printf '%s\\n' \"$NVRAM\" | grep -qE '^/opt/unetlab/tmp/[0-9]+/[0-9]+/nvram_[0-9]{5}$'; then\n"
        "        NEW_ID=\"$NODE_ID\"\n"
        "    elif printf '%s\\n' \"$NVRAM\" | grep -qE '^/opt/unetlab/tmp/[0-9]+/[0-9a-f-]{36}/[0-9]+/nvram_[0-9]{5}$'; then\n"
        "        POD_DIR=$((10#$(basename -- \"$(dirname -- \"$(dirname -- \"$NODE_DIR\")\")\")))\n"
        "        NEW_ID=$(( (NODE_ID << 4) + POD_DIR ))\n"
        "    else\n"
        "        continue\n"
        "    fi\n"
        "    if [ \"$NVRAM_ID\" -ne \"$NEW_ID\" ] 2>/dev/null; then\n"
        "        mv -f -- \"$NVRAM\" \"${NODE_DIR}/nvram_$(printf '%05d' \"$NEW_ID\")\"\n"
        "    fi\n"
        "done < <(find /opt/unetlab/tmp -name 'nvram_[0-9]*' -print0 2>/dev/null)\n"
        "exit 0\n"
    )
    for iol_sp, iol_desired in (
        ("/opt/unetlab/scripts/fix_iol_nvram.sh", fix_iol_script),
        ("/opt/unetlab/scripts/recover_iol_nvram.sh", rec_iol_script),
    ):
        if os.path.isfile(iol_sp):
            cur_iol = open(iol_sp, "r", encoding="utf-8", errors="replace").read()
            if cur_iol != iol_desired:
                if check_mode:
                    log(f"{iol_sp} uses legacy UUID-only tmp regex (Bug 26 --check failed).", "WARN")
                    fail_count += 1
                elif dry_run:
                    log(f"Would update {iol_sp} for 8.4.x numeric session paths (Dry Run).", "APPLIED")
                    ok_count += 1
                else:
                    if not os.path.exists(iol_sp + ".orig"):
                        shutil.copy2(iol_sp, iol_sp + ".orig")
                    _atomic_write_text(iol_sp, iol_desired, 0o755)
                    log(f"Updated {iol_sp} for PNetLab 8.4.x numeric session paths.", "APPLIED")
                    ok_count += 1
            else:
                ok_count += 1

    # 14. Ensure host IOL license file (/opt/unetlab/addons/iol/bin/iourc) exists (Bug 7)
    iol_iourc = "/opt/unetlab/addons/iol/bin/iourc"
    iol_keygen = "/opt/unetlab/addons/iol/bin/CiscoIOUKeygen3.py"
    if os.path.isfile(iol_keygen):
        need_iourc = (not os.path.isfile(iol_iourc)) or (os.path.getsize(iol_iourc) == 0)
        if not need_iourc:
            with open(iol_iourc, "r", encoding="utf-8", errors="ignore") as _ipf:
                need_iourc = ("[license]" not in _ipf.read())
        if need_iourc:
            if check_mode:
                log(f"{iol_iourc} missing or invalid (Bug 7 --check failed).", "WARN")
                fail_count += 1
            elif dry_run:
                log(f"Would generate {iol_iourc} via {iol_keygen} (Dry Run).", "APPLIED")
                ok_count += 1
            else:
                res_k = subprocess.run([sys.executable, iol_keygen], cwd=os.path.dirname(iol_keygen), timeout=30, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                if res_k.returncode == 0 and os.path.isfile(iol_iourc):
                    os.chmod(iol_iourc, 0o644)
                    log(f"Generated Cisco IOL license {iol_iourc} via CiscoIOUKeygen3.py.", "APPLIED")
                    ok_count += 1
                else:
                    log(f"Failed generating {iol_iourc}: {res_k.stderr.strip() or res_k.stdout.strip()}", "WARN")
                    fail_count += 1
        else:
            ok_count += 1

    # 15. Fix stock 8.4.6resolute1 script, logrotate, and systemd defects (Bugs 39-43)
    # 15a. Executable 0o755 prep_*.sh scripts missing #!/bin/bash shebang (Bug 43)
    missing_sb_fixed = []
    missing_sb_dirty = []
    for sb_name in ("prep_cat9kvq200.sh", "prep_cat9kvuadp.sh", "prep_isrv.sh"):
        sb_p = os.path.join("/opt/unetlab/config_scripts", sb_name)
        if not os.path.isfile(sb_p):
            continue
        sb_src = open(sb_p, "r", encoding="utf-8", errors="replace").read()
        if not sb_src.startswith("#!"):
            if check_mode or dry_run:
                missing_sb_dirty.append(sb_name)
            else:
                if not os.path.exists(sb_p + ".orig"):
                    shutil.copy2(sb_p, sb_p + ".orig")
                _atomic_write_text(sb_p, "#!/bin/bash\n" + sb_src, 0o755)
                missing_sb_fixed.append(sb_name)
    if missing_sb_dirty:
        msg = f"Executable script(s) missing shebang: {', '.join(missing_sb_dirty)}"
        if check_mode:
            log(f"{msg} (Bug 43 --check failed).", "WARN")
            fail_count += 1
        else:
            log(f"Would prepend #!/bin/bash to {msg} (Dry Run).", "APPLIED")
            ok_count += 1
    elif missing_sb_fixed:
        log(f"Prepended #!/bin/bash to {', '.join(missing_sb_fixed)}.", "APPLIED")
        ok_count += 1

    # 15b. init_ceos.sh: dead tcp://127.0.0.1:4243 & legacy 3-segment Docker name (Bug 39)
    init_ceos_p = "/opt/unetlab/config_scripts/init_ceos.sh"
    if os.path.isfile(init_ceos_p):
        ic_src = open(init_ceos_p, "r", encoding="utf-8", errors="replace").read()
        if 'tcp://127.0.0.1:4243' in ic_src or 'DOCKER="$(basename "$(dirname "$path")")-$(basename "$(dirname "$(dirname "$path")")")-$(basename "$path")"' in ic_src:
            if check_mode or dry_run:
                if check_mode:
                    log("init_ceos.sh uses retired tcp://127.0.0.1:4243 or legacy container name (Bug 39 --check failed).", "WARN")
                    fail_count += 1
                else:
                    log("Would patch init_ceos.sh for Unix socket Docker & 8.4.x container name (Dry Run).", "APPLIED")
                    ok_count += 1
            else:
                if not os.path.exists(init_ceos_p + ".orig"):
                    shutil.copy2(init_ceos_p, init_ceos_p + ".orig")
                ic_new = ic_src.replace(
                    'DOCKER="$(basename "$(dirname "$path")")-$(basename "$(dirname "$(dirname "$path")")")-$(basename "$path")"',
                    '_P_NODE="$(basename "$path")"\n'
                    '_P_PARENT="$(basename "$(dirname "$path")")"\n'
                    'if [[ "$_P_NODE" =~ ^[0-9]+$ && "$_P_PARENT" =~ ^[0-9]+$ ]]; then\n'
                    '\tDOCKER="docker${_P_NODE}"\n'
                    'else\n'
                    '\tDOCKER="${_P_PARENT}-$(basename "$(dirname "$(dirname "$path")")")-${_P_NODE}"\n'
                    'fi',
                ).replace('DOCKER_CMD=(docker -H "tcp://127.0.0.1:4243")', 'DOCKER_CMD=(docker)')
                _atomic_write_text(init_ceos_p, ic_new, 0o755)
                log("Patched init_ceos.sh for local Unix socket Docker & 8.4.x container naming.", "APPLIED")
                ok_count += 1
        else:
            ok_count += 1

    # 15c. prep_c8000vcm.sh: insert startup-config BEFORE closing MIME boundary without mutating startup-config (Bug 40)
    c8k_p = "/opt/unetlab/config_scripts/prep_c8000vcm.sh"
    if os.path.isfile(c8k_p):
        c8k_src = open(c8k_p, "r", encoding="utf-8", errors="replace").read()
        if r'\$e cat ${1}/startup-config' in c8k_src or r"\$e cat ${1}/startup-config" in c8k_src:
            if check_mode or dry_run:
                if check_mode:
                    log("prep_c8000vcm.sh appends startup-config after MIME closing boundary (Bug 40 --check failed).", "WARN")
                    fail_count += 1
                else:
                    log("Would patch prep_c8000vcm.sh MIME insertion and quoting (Dry Run).", "APPLIED")
                    ok_count += 1
            else:
                if not os.path.exists(c8k_p + ".orig"):
                    shutil.copy2(c8k_p, c8k_p + ".orig")
                c8k_new = (
                    "#!/bin/bash\n"
                    "# Hardened by Azam/Patches (Bug 40): safe quoting, non-destructive startup-config indent,\n"
                    "# and insertion BEFORE the closing MIME boundary.\n"
                    "set -euo pipefail\n"
                    'NODE_DIR="${1:?usage: $0 <node_dir>}"\n'
                    'if ! grep -q "username eveconfigscraper" "${NODE_DIR}/startup-config"; then\n'
                    '\tsed -i \'0,/username \\w/s//username eveconfigscraper privilege 15 secret eveconfigscraper\\n&/\' "${NODE_DIR}/startup-config"\n'
                    "fi\n"
                    'if grep -q "MIME-Version:" "${NODE_DIR}/startup-config"; then\n'
                    '\tcp -f -- "${NODE_DIR}/startup-config" "${NODE_DIR}/ciscosdwan_cloud_init.cfg"\n'
                    "else\n"
                    '\tcat > "${NODE_DIR}/ciscosdwan_cloud_init.cfg" << \'ENDOFMIME\'\n'
                    'Content-Type: multipart/mixed; boundary="===================================="\n'
                    'MIME-Version: 1.0\n'
                    '--====================================\n'
                    '#cloud-config\n'
                    'vinitparam:\n'
                    ' - uuid : C8K-00000000-0000-0000-0000-000000000000\n'
                    ' - otp : 00000000000000000000000000000000\n'
                    ' - vbond : 203.0.113.1\n'
                    ' - org : eve-lab\n'
                    ' - rcc : true\n'
                    'ca-certs:\n'
                    '  remove-defaults: false\n'
                    '--====================================\n'
                    '#cloud-boothook\n'
                    'config-transaction\n'
                    '!\n'
                    'logging discriminator GO-AWAY mnemonic drops PLATFORM_ERROR\n'
                    'logging console discriminator GO-AWAY\n'
                    '!\n'
                    'line con 0\n'
                    ' exec-timeout 0 0\n'
                    ' logging synchronous\n'
                    ' stopbits 1\n'
                    'platform console serial\n'
                    'commit\n'
                    'ENDOFMIME\n'
                    '\tsed \'s/^/  /\' "${NODE_DIR}/startup-config" >> "${NODE_DIR}/ciscosdwan_cloud_init.cfg"\n'
                    '\tprintf \'\\n--====================================--\\n\' >> "${NODE_DIR}/ciscosdwan_cloud_init.cfg"\n'
                    "fi\n"
                    'mkisofs -o "${NODE_DIR}/config.iso" -l --iso-level 2 "${NODE_DIR}/ciscosdwan_cloud_init.cfg"\n'
                )
                _atomic_write_text(c8k_p, c8k_new, 0o755)
                log("Patched prep_c8000vcm.sh MIME boundary insertion and quoting.", "APPLIED")
                ok_count += 1
        else:
            ok_count += 1

    # 15d. prep_junosvex.sh: prevent cleanup_failed from running `rm -rfv /virtiob.qcow2` (Bug 41)
    jv_p = "/opt/unetlab/config_scripts/prep_junosvex.sh"
    if os.path.isfile(jv_p):
        jv_src = open(jv_p, "r", encoding="utf-8", errors="replace").read()
        if "rm -rfv $1/virtiob.qcow2" in jv_src or re.search(r"^\s*cleanup_failed\s*;?\s*$", jv_src, re.M):
            if check_mode or dry_run:
                if check_mode:
                    log("prep_junosvex.sh calls cleanup_failed without $1 (risks rm -rfv /virtiob.qcow2) (Bug 41 --check failed).", "WARN")
                    fail_count += 1
                else:
                    log("Would harden prep_junosvex.sh cleanup_failed quoting (Dry Run).", "APPLIED")
                    ok_count += 1
            else:
                if not os.path.exists(jv_p + ".orig"):
                    shutil.copy2(jv_p, jv_p + ".orig")
                jv_new = (
                    "#!/bin/bash\n"
                    "# Hardened by Azam/Patches (Bug 41): safe quoting & never deletes /virtiob.qcow2\n"
                    'NODE_DIR="${1:?usage: $0 <node_dir>}"\n'
                    'LOOPDEV=""\n'
                    'cleanup () {\n'
                    '\techo "Cleaning up..."\n'
                    '\tumount -f -q "$MNTDIR" 2>/dev/null || true\n'
                    '\t[ -n "$LOOPDEV" ] && losetup -d "$LOOPDEV" 2>/dev/null || true\n'
                    '\t[ -n "$STAGING" ] && rm -rfv -- "$STAGING"\n'
                    '\t[ -n "$MNTDIR" ] && rm -rfv -- "$MNTDIR"\n'
                    '}\n'
                    'cleanup_failed () {\n'
                    '\tcleanup\n'
                    '\t[ -n "$NODE_DIR" ] && rm -rfv -- "${NODE_DIR}/virtiob.qcow2"\n'
                    '\texit 1\n'
                    '}\n'
                    'STAGING="$(mktemp -d -p /var/tmp)"\n'
                    'MNTDIR="$(mktemp -d -p /var/tmp)"\n'
                    'mkdir -p "${STAGING}/config"\n'
                    'cp -v -- "${NODE_DIR}/startup-config" "${STAGING}/config/juniper.conf" || cleanup_failed\n'
                    'qemu-img create -f raw "${NODE_DIR}/virtiob.qcow2" 1M || cleanup_failed\n'
                    'LOOPDEV="$(losetup --show -f "${NODE_DIR}/virtiob.qcow2")" || cleanup_failed\n'
                    'mkfs.vfat -v -n "vmm-data" "$LOOPDEV" || { echo "Failed to format disk $LOOPDEV; exiting"; cleanup_failed; }\n'
                    'mount -t vfat "$LOOPDEV" "$MNTDIR" || { echo "Failed to mount metadisk $LOOPDEV; exiting"; cleanup_failed; }\n'
                    '(cd "$STAGING" && tar cvzf "${MNTDIR}/vmm-config.tgz" .) || cleanup_failed\n'
                    'cleanup\n'
                    'echo "Config disk ${NODE_DIR}/virtiob.qcow2 created"\n'
                    'exit 0\n'
                )
                _atomic_write_text(jv_p, jv_new, 0o755)
                log("Hardened prep_junosvex.sh cleanup_failed and quoting.", "APPLIED")
                ok_count += 1
        else:
            ok_count += 1

    # 15e. opt/ovf/ovfstartup.sh: fix relative sys/fs/cgroup path, protect Exports/*, guard globs & rm -f (Bug 42)
    ovf_p = "/opt/ovf/ovfstartup.sh"
    if os.path.isfile(ovf_p):
        ovf_src = open(ovf_p, "r", encoding="utf-8", errors="replace").read()
        ovf_new = ovf_src.replace(
            'rm -f /opt/unetlab/data/Logs/* /opt/unetlab/data/Exports/*',
            'rm -f /opt/unetlab/data/Logs/*',
        ).replace(
            '> sys/fs/cgroup/memory/release_agent',
            '> /sys/fs/cgroup/memory/release_agent',
        ).replace(
            'for i in /sys/class/net/pnet*/bridge/group_fwd_mask  ; do echo 8 > $i ; done',
            'for i in /sys/class/net/pnet*/bridge/group_fwd_mask ; do [ -e "$i" ] && echo 8 > "$i"; done',
        ).replace(
            '\nrm /opt/unetlab/ipv6\n',
            '\nrm -f /opt/unetlab/ipv6\n',
        )
        if ovf_new != ovf_src:
            if check_mode or dry_run:
                if check_mode:
                    log("ovfstartup.sh contains relative release_agent path / Exports wipe / unquoted glob (Bug 42 --check failed).", "WARN")
                    fail_count += 1
                else:
                    log("Would patch ovfstartup.sh Exports protection, release_agent leading '/', and glob guards (Dry Run).", "APPLIED")
                    ok_count += 1
            else:
                if not os.path.exists(ovf_p + ".orig"):
                    shutil.copy2(ovf_p, ovf_p + ".orig")
                mode = os.stat(ovf_p).st_mode & 0o777
                _atomic_write_text(ovf_p, ovf_new, mode or 0o755)
                log("Patched ovfstartup.sh (Exports preserved, release_agent leading '/', rm -f & glob guard).", "APPLIED")
                ok_count += 1
        else:
            ok_count += 1

    # 15f. /etc/logrotate.d/unetlab: add su www-data www-data and keep Exports/*.zip (rotate 4, not 0) (Bug 42)
    lr_p = "/etc/logrotate.d/unetlab"
    if os.path.isfile(lr_p):
        lr_src = open(lr_p, "r", encoding="utf-8", errors="replace").read()
        old_lr_blk = (
            "/opt/unetlab/data/Exports/*.zip {\n"
            "    weekly\n"
            "    missingok\n"
            "    rotate 0\n"
            "}"
        )
        new_lr_blk = (
            "/opt/unetlab/data/Exports/*.zip {\n"
            "    su www-data www-data\n"
            "    weekly\n"
            "    maxsize 500M\n"
            "    missingok\n"
            "    notifempty\n"
            "    rotate 4\n"
            "    nocompress\n"
            "}"
        )
        if old_lr_blk in lr_src:
            if check_mode or dry_run:
                if check_mode:
                    log(f"{lr_p} deletes Exports/*.zip weekly with rotate 0 and no su directive (Bug 42 --check failed).", "WARN")
                    fail_count += 1
                else:
                    log(f"Would harden {lr_p} Exports rotation (Dry Run).", "APPLIED")
                    ok_count += 1
            else:
                if not os.path.exists(lr_p + ".orig"):
                    shutil.copy2(lr_p, lr_p + ".orig")
                _atomic_write_text(lr_p, lr_src.replace(old_lr_blk, new_lr_blk, 1), 0o644)
                log(f"Hardened {lr_p} with su www-data www-data and rotate 4 on Exports/*.zip.", "APPLIED")
                ok_count += 1
        else:
            ok_count += 1

    # 15g. prep_xrd.sh idempotency, nicorder.sh empty guard, pnet-host-tuning *.tar.xz
    xrd_p = "/opt/unetlab/config_scripts/prep_xrd.sh"
    if os.path.isfile(xrd_p):
        xs = open(xrd_p, "r", encoding="utf-8", errors="replace").read()
        if 'echo "XR_FIRST_BOOT_CONFIG=/firstboot.cfg" >> $envfile' in xs:
            if check_mode or dry_run:
                if check_mode:
                    log("prep_xrd.sh appends duplicate XR_FIRST_BOOT_CONFIG lines (--check failed).", "WARN")
                    fail_count += 1
                else:
                    log("Would make prep_xrd.sh XR_FIRST_BOOT_CONFIG idempotent (Dry Run).", "APPLIED")
                    ok_count += 1
            else:
                if not os.path.exists(xrd_p + ".orig"):
                    shutil.copy2(xrd_p, xrd_p + ".orig")
                xn = xs.replace(
                    'echo "XR_FIRST_BOOT_CONFIG=/firstboot.cfg" >> $envfile\n',
                    '',
                ).replace(
                    "grep -v '^XR_INTERFACES=' \"$envfile\" | grep -v '^XR_MGMT_INTERFACES=' > \"$tmp\"",
                    "grep -v '^XR_INTERFACES=' \"$envfile\" | grep -v '^XR_MGMT_INTERFACES=' | grep -v '^XR_FIRST_BOOT_CONFIG=' > \"$tmp\"\n"
                    "printf 'XR_FIRST_BOOT_CONFIG=/firstboot.cfg\\n' >> \"$tmp\"",
                )
                _atomic_write_text(xrd_p, xn, 0o755)
                log("Made prep_xrd.sh XR_FIRST_BOOT_CONFIG idempotent.", "APPLIED")
                ok_count += 1

    nic_p = "/opt/unetlab/scripts/nicorder.sh"
    if os.path.isfile(nic_p):
        ns = open(nic_p, "r", encoding="utf-8", errors="replace").read()
        if "LIVE_ID_NET_NAME_MAC=$(cat /sys/class/net/${!ID_NET_NAME_MAC}/address" in ns and 'if [ -z "${ID_NET_NAME_MAC:-}" ]' not in ns:
            if check_mode or dry_run:
                if check_mode:
                    log("nicorder.sh lacks empty ID_NET_NAME_MAC guard (--check failed).", "WARN")
                    fail_count += 1
                else:
                    log("Would guard nicorder.sh indirect expansion (Dry Run).", "APPLIED")
                    ok_count += 1
            else:
                if not os.path.exists(nic_p + ".orig"):
                    shutil.copy2(nic_p, nic_p + ".orig")
                nn = ns.replace(
                    "LIVE_ID_NET_NAME_MAC=$(cat /sys/class/net/${!ID_NET_NAME_MAC}/address | sed -e 's/://g' -e 's/^/enx/')",
                    '[ -n "${ID_NET_NAME_MAC:-}" ] && [ -n "${!ID_NET_NAME_MAC:-}" ] && [ -r "/sys/class/net/${!ID_NET_NAME_MAC}/address" ] || exit 0\n'
                    "LIVE_ID_NET_NAME_MAC=$(sed -e 's/://g' -e 's/^/enx/' \"/sys/class/net/${!ID_NET_NAME_MAC}/address\")",
                ).replace(
                    "if [ $LIVE_ID_NET_NAME_MAC = $ID_NET_NAME_MAC ] ; then exit 0 ; fi",
                    'if [ "$LIVE_ID_NET_NAME_MAC" = "$ID_NET_NAME_MAC" ] ; then exit 0 ; fi',
                )
                _atomic_write_text(nic_p, nn, 0o755)
                log("Guarded nicorder.sh indirect variable expansion.", "APPLIED")
                ok_count += 1

    pht_p = "/opt/unetlab/scripts/pnet-host-tuning"
    if os.path.isfile(pht_p):
        ps = open(pht_p, "r", encoding="utf-8", errors="replace").read()
        old_find = "-name '*.tar.gz' -o -name '*.tar' -o -name '*.tgz'"
        new_find = "-name '*.tar.gz' -o -name '*.tar' -o -name '*.tgz' -o -name '*.tar.xz'"
        if old_find in ps and "*.tar.xz" not in ps:
            if check_mode or dry_run:
                if check_mode:
                    log("pnet-host-tuning docker_load() omits *.tar.xz (--check failed).", "WARN")
                    fail_count += 1
                else:
                    log("Would add *.tar.xz to pnet-host-tuning docker_load() (Dry Run).", "APPLIED")
                    ok_count += 1
            else:
                if not os.path.exists(pht_p + ".orig"):
                    shutil.copy2(pht_p, pht_p + ".orig")
                _atomic_write_text(pht_p, ps.replace(old_find, new_find, 1), 0o755)
                log("Added *.tar.xz support to pnet-host-tuning docker_load().", "APPLIED")
                ok_count += 1

    # 15h. Systemd drop-ins for pnetlab-netcfg-firstboot.service & pnet-token-janitor.service
    for unit_name, drop_name, desired in (
        ("pnetlab-netcfg-firstboot.service", "99-after-pnetlab-ovfstartup.conf",
         "[Unit]\nAfter=pnetlab-ovfstartup.service network.target\n"),
        ("pnet-token-janitor.service", "99-no-skip-http-tokens.conf",
         "[Unit]\nConditionPathExists=\n"),
    ):
        if not os.path.isfile(f"/lib/systemd/system/{unit_name}"):
            continue
        dp_dir = f"/etc/systemd/system/{unit_name}.d"
        dp_file = os.path.join(dp_dir, drop_name)
        cur_d = open(dp_file, "r", encoding="utf-8", errors="ignore").read() if os.path.isfile(dp_file) else None
        if cur_d != desired:
            if check_mode:
                log(f"Systemd drop-in missing/stale: {dp_file} (--check failed).", "WARN")
                fail_count += 1
            elif dry_run:
                log(f"Would write systemd drop-in {dp_file} (Dry Run).", "APPLIED")
                ok_count += 1
            else:
                os.makedirs(dp_dir, exist_ok=True)
                _atomic_write_text(dp_file, desired, 0o644)
                subprocess.run(["systemctl", "daemon-reload"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
                log(f"Installed systemd drop-in {dp_file}.", "APPLIED")
                ok_count += 1

    # 15i. config_ceos.py 2-segment 8.4.x Docker name & -i docker_id in config_get (Bug 39)
    cfg_ceos_p = "/opt/unetlab/config_scripts/config_ceos.py"
    if os.path.isfile(cfg_ceos_p):
        cc_src = open(cfg_ceos_p, "r", encoding="utf-8", errors="replace").read()
        old_cc_call = "rc = config_get(handler, filename, satellite_ip)"
        old_cc_sig = "def config_get(handler, filename, satellite_ip=None):"
        old_cc_body = "    docker_name = get_docker_name()"
        if old_cc_call in cc_src and old_cc_sig in cc_src and "docker_id if docker_id else" not in cc_src:
            if check_mode:
                log("config_ceos.py config_get ignores -i docker_id / legacy 3-segment name (Bug 39 --check failed).", "WARN")
                fail_count += 1
            elif dry_run:
                log("Would patch config_ceos.py for 8.4.x 2-segment Docker naming and -i docker_id (Dry Run).", "APPLIED")
                ok_count += 1
            else:
                if not os.path.exists(cfg_ceos_p + ".orig"):
                    shutil.copy2(cfg_ceos_p, cfg_ceos_p + ".orig")
                cc_new = cc_src.replace(
                    "    docker_name = f\"{uuid}-{lab_id}-{node_id}\"",
                    "    if lab_id == \"tmp\" and node_id.isdigit() and uuid.isdigit():\n"
                    "        return f\"docker{node_id}\"\n"
                    "    docker_name = f\"{uuid}-{lab_id}-{node_id}\"",
                    1,
                ).replace(
                    old_cc_sig,
                    "def config_get(handler, filename, satellite_ip=None, docker_id=None):",
                    1,
                ).replace(
                    old_cc_body,
                    "    docker_name = docker_id if docker_id else get_docker_name()",
                    1,
                ).replace(
                    old_cc_call,
                    "rc = config_get(handler, filename, satellite_ip, docker_id)",
                    1,
                )
                try:
                    compile(cc_new, cfg_ceos_p, "exec")
                    _atomic_write_text(cfg_ceos_p, cc_new, 0o755)
                    log("Patched config_ceos.py for 8.4.x docker<session> naming and -i docker_id.", "APPLIED")
                    ok_count += 1
                except SyntaxError:
                    log("config_ceos.py patch failed compile check; skipped cleanly.", "WARN")
                    fail_count += 1

    # 15j. createjundisk.sh: checked nbd connect, partprobe/settle, and cleanup trap (Bug 44)
    cjd_p = "/opt/unetlab/scripts/createjundisk.sh"
    if os.path.isfile(cjd_p):
        cjd_src = open(cjd_p, "r", encoding="utf-8", errors="replace").read()
        if "trap cleanup EXIT" not in cjd_src and "qemu-nbd -f raw -c /dev/nbd${i} minidisk" in cjd_src:
            if check_mode:
                log("createjundisk.sh lacks nbd error check, partition wait, and cleanup trap (--check failed).", "WARN")
                fail_count += 1
            elif dry_run:
                log("Would harden createjundisk.sh nbd loop and trap cleanup (Dry Run).", "APPLIED")
                ok_count += 1
            else:
                if not os.path.exists(cjd_p + ".orig"):
                    shutil.copy2(cjd_p, cjd_p + ".orig")
                cjd_new = (
                    "#!/bin/bash\n"
                    "# Hardened by Azam/Patches: safe quoting, checked nbd attach, partprobe wait, EXIT trap\n"
                    "set -euo pipefail\n"
                    'NODE_DIR="${1:?usage: $0 <node_dir>}"\n'
                    'cd -- "$NODE_DIR"\n'
                    'NBD_DEV=""\n'
                    'cleanup() {\n'
                    '    if mountpoint -q disk 2>/dev/null; then umount disk || true; fi\n'
                    '    if [ -n "$NBD_DEV" ]; then /opt/qemu/bin/qemu-nbd -d "$NBD_DEV" >/dev/null 2>&1 || true; fi\n'
                    '    rm -rf -- disk\n'
                    '}\n'
                    "trap cleanup EXIT\n"
                    "dd if=/dev/zero of=minidisk bs=1M count=64\n"
                    "printf 'n\\np\\n1\\n\\n\\nt\\nb\\nw\\n\\n' | fdisk minidisk\n"
                    "modprobe nbd max_part=8\n"
                    "for i in $(seq 0 15); do\n"
                    '    if /opt/qemu/bin/qemu-nbd -f raw -c "/dev/nbd${i}" minidisk 2>/dev/null; then\n'
                    '        NBD_DEV="/dev/nbd${i}"\n'
                    "        break\n"
                    "    fi\n"
                    "done\n"
                    '[ -n "$NBD_DEV" ] || { echo "ERROR: no free /dev/nbd device" >&2; exit 1; }\n'
                    'command -v partprobe >/dev/null 2>&1 && partprobe "$NBD_DEV" || true\n'
                    "command -v udevadm >/dev/null 2>&1 && udevadm settle || true\n"
                    'for _w in 1 2 3 4 5; do [ -b "${NBD_DEV}p1" ] && break; sleep 0.2; done\n'
                    '[ -b "${NBD_DEV}p1" ] || { echo "ERROR: ${NBD_DEV}p1 did not appear" >&2; exit 1; }\n'
                    'mkdosfs "${NBD_DEV}p1"\n'
                    "mkdir -p disk\n"
                    'mount "${NBD_DEV}p1" disk\n'
                    "cp -- startup-config disk/startup-config\n"
                    "sync\n"
                )
                _atomic_write_text(cjd_p, cjd_new, 0o755)
                log("Hardened createjundisk.sh (nbd check, partprobe wait, EXIT trap).", "APPLIED")
                ok_count += 1

    return fail_count == 0, ok_count, fail_count


def rollback(host_only=False):
    log("Rolling back files to .orig backups...", "INFO")
    count = 0
    ok = True
    if not host_only:
        for root, dirs, files in os.walk(ROOT_DIR):
            rel_parts = {p.lower() for p in os.path.relpath(root, ROOT_DIR).split(os.sep) if p != "."}
            dirs[:] = [d for d in dirs if d.lower() not in ("azam", "azam-patches", "pnet-azam-patches", "azam-docs", ".git")]
            if rel_parts & {"azam", "azam-patches", "pnet-azam-patches", "azam-docs"}:
                continue
            for f in files:
                if f.endswith(".orig"):
                    orig_path = os.path.join(root, f)
                    target_path = orig_path[:-5]
                    tmp_t = f"{target_path}.tmp.{os.getpid()}"
                    shutil.copy2(orig_path, tmp_t)
                    os.replace(tmp_t, target_path)
                    os.remove(orig_path)
                    log(f"Restored bundle file: {os.path.relpath(target_path, ROOT_DIR)}", "INFO")
                    count += 1

    if os.path.isdir("/opt/unetlab"):
        host_origs = [
            "/opt/ovf/ovfstartup.sh",
            "/etc/logrotate.d/unetlab",
            "/opt/unetlab/scripts/pnet-satellite-join",
            "/opt/unetlab/scripts/fix_iol_nvram.sh",
            "/opt/unetlab/scripts/recover_iol_nvram.sh",
            "/opt/unetlab/scripts/nicorder.sh",
            "/opt/unetlab/scripts/pnet-host-tuning",
            "/opt/unetlab/scripts/createjundisk.sh",
            "/opt/unetlab/config_scripts/config_ceos.py",
            "/opt/unetlab/config_scripts/prep_cat9kv.sh",
            "/opt/unetlab/config_scripts/init_cat9kv.sh",
            "/opt/unetlab/config_scripts/prep_cat9kvuadp.sh",
            "/opt/unetlab/config_scripts/init_cat9kvuadp.sh",
            "/opt/unetlab/config_scripts/prep_cat9kvq200.sh",
            "/opt/unetlab/config_scripts/init_cat9kvq200.sh",
            "/opt/unetlab/config_scripts/prep_isrv.sh",
            "/opt/unetlab/config_scripts/init_ceos.sh",
            "/opt/unetlab/config_scripts/prep_c8000vcm.sh",
            "/opt/unetlab/config_scripts/prep_junosvex.sh",
            "/opt/unetlab/config_scripts/prep_xrd.sh",
        ]
        for drop_p in (
            "/etc/systemd/system/pnetlab-netcfg-firstboot.service.d/99-after-pnetlab-ovfstartup.conf",
            "/etc/systemd/system/pnet-token-janitor.service.d/99-no-skip-http-tokens.conf",
        ):
            if os.path.isfile(drop_p):
                os.remove(drop_p)
                try:
                    os.rmdir(os.path.dirname(drop_p))
                except OSError:
                    pass
                log(f"Removed systemd drop-in: {drop_p}", "INFO")
                count += 1
        subprocess.run(["systemctl", "daemon-reload"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        for hp in host_origs:
            orig_hp = hp + ".orig"
            if os.path.isfile(orig_hp):
                tmp_hp = f"{hp}.tmp.{os.getpid()}"
                shutil.copy2(orig_hp, tmp_hp)
                os.replace(tmp_hp, hp)
                os.remove(orig_hp)
                log(f"Restored host file: {hp}", "INFO")
                count += 1
        for fname, _ in HOST_PATCH_SCRIPTS + BIN_PATCH_SCRIPTS + DOCKER_PATCH_SCRIPTS:
            sp = os.path.join(SCRIPT_DIR, "scripts", fname)
            if os.path.isfile(sp):
                rc = subprocess.run([sys.executable, sp, "--rollback"], check=False).returncode
                if rc != 0:
                    ok = False
                count += 1

    log(f"Rollback complete ({count} target action(s), ok={ok}).", "INFO")
    return ok


def main():
    check_mode = "--check" in sys.argv
    dry_run = check_mode or ("--dry-run" in sys.argv)
    host_only = ("--host-only" in sys.argv) or (not _bundle_present())

    if "--rollback" in sys.argv:
        ok = rollback(host_only=host_only)
        sys.exit(0 if ok else 1)

    print("=" * 65)
    print("  PNETLab 8.4.6 Upstream-Compatible Hotfix & Patch Manager")
    print(f"  Working Directory: {ROOT_DIR} (host_only={host_only})")
    if check_mode:
        print("  MODE: Strict Check (Exits non-zero if any patch is missing)")
    elif dry_run:
        print("  MODE: Dry Run (No files will be modified)")
    print("=" * 65)

    manifest = {} if host_only else load_manifest()
    applied_count = 0
    failed_count = 0

    if not host_only:
        for patch in manifest.get("patches", []):
            target_file = find_target_file(patch["target_glob"])
            if not target_file:
                if patch.get("optional"):
                    log(f"Optional legacy target '{patch['target_glob']}' not present in this bundle; skipping.", "INFO")
                    applied_count += 1
                    continue
                log(f"Target matching '{patch['target_glob']}' not found in bundle.", "WARN")
                failed_count += 1
                continue

            action = patch.get("action", "regex")
            if action == "overlay":
                ok, _ = apply_overlay_patch(target_file, patch, dry_run=dry_run, check_mode=check_mode)
            elif action == "installer_verify_bundle_exclude":
                ok, _ = patch_installer_verify_bundle_exclude(target_file, patch, dry_run=dry_run, check_mode=check_mode)
            elif action == "preserve_static_ip":
                ok, _ = patch_preserve_static_ip(target_file, patch, dry_run=dry_run, check_mode=check_mode)
            elif action == "installer_qemu_optimizations":
                ok, _ = patch_installer_qemu_optimizations(target_file, patch, dry_run=dry_run, check_mode=check_mode)
            elif action == "bundle_hook_check":
                ok, _ = _check_bundle_markers(target_file, patch, patch.get("markers", ()), patch.get("label", patch["id"]))
            else:
                ok, _ = apply_regex_patch(target_file, patch, dry_run=dry_run, check_mode=check_mode)

            if ok:
                applied_count += 1
            else:
                failed_count += 1

        if not reconcile_pnetlab_debs(dry_run=dry_run, check_mode=check_mode):
            failed_count += 1

        if not reconcile_bundle_sha256sums(dry_run=dry_run, check_mode=check_mode):
            failed_count += 1

    # Reconcile webd ingress BEFORE binary sanity checks so Apache/Pure Go listeners are valid
    ing_ok, _ = _reconcile_web_ingress(dry_run=dry_run, check_mode=check_mode)
    if ing_ok:
        applied_count += 1
    else:
        failed_count += 1

    if os.path.isdir("/opt/unetlab/html"):
        for fname, label in HOST_PATCH_SCRIPTS:
            sp = os.path.join(SCRIPT_DIR, "scripts", fname)
            if os.path.isfile(sp):
                log(f"Executing {label}...", "INFO")
                if _run_host_script(sp, dry_run=dry_run, check_mode=check_mode):
                    applied_count += 1
                else:
                    failed_count += 1

    if os.path.isfile("/usr/sbin/pnetlab-webd"):
        for fname, label in BIN_PATCH_SCRIPTS:
            sp = os.path.join(SCRIPT_DIR, "scripts", fname)
            if os.path.isfile(sp):
                log(f"Executing {label}...", "INFO")
                if _run_host_script(sp, dry_run=dry_run, check_mode=check_mode):
                    applied_count += 1
                else:
                    failed_count += 1

    if shutil.which("docker"):
        for fname, label in DOCKER_PATCH_SCRIPTS:
            sp = os.path.join(SCRIPT_DIR, "scripts", fname)
            if os.path.isfile(sp):
                log(f"Executing {label}...", "INFO")
                if _run_host_script(sp, dry_run=dry_run, check_mode=check_mode):
                    applied_count += 1
                else:
                    failed_count += 1

    app_ok, app_ok_n, app_fail_n = _apply_host_app_hardening(dry_run=dry_run, check_mode=check_mode)
    applied_count += app_ok_n
    failed_count += app_fail_n

    print("-" * 65)
    log(f"Summary: {applied_count} active/checked, {failed_count} failed/warning.", "INFO")
    print("=" * 65)
    sys.exit(1 if failed_count > 0 else 0)


if __name__ == "__main__":
    main()
