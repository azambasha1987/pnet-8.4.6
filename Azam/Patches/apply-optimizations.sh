#!/usr/bin/env bash
# apply-optimizations.sh — Idempotent OS, Hypervisor, Storage, Network, DB & Self-Heal Hardening
# Supports --dry-run, --check, --no-apt, and --host-only cleanly.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

IS_DRYRUN=0
IS_CHECK=0
NO_APT=0
for arg in "$@"; do
    case "$arg" in
        --dry-run)   IS_DRYRUN=1 ;;
        --check)     IS_CHECK=1; IS_DRYRUN=1 ;;
        --no-apt)    NO_APT=1 ;;
        --host-only) ;;
    esac
done

FAIL_COUNT=0
DRIFT_COUNT=0
REBUILD_INITRAMFS=0
SYSTEMD_RELOAD=0
CHANGED=0

log_ok()   { echo "[+] $*"; }
log_info() { echo "[*] $*"; }
log_warn() { echo "[WARN] $*" >&2; FAIL_COUNT=$((FAIL_COUNT + 1)); }
log_drift() {
    if [ "$IS_CHECK" -eq 1 ]; then
        echo "[CHECK FAIL] $*"
        DRIFT_COUNT=$((DRIFT_COUNT + 1))
    else
        echo "[DRY-RUN] $*"
    fi
}

sync_file() {
    local src="$1" dst="$2" mode="$3"
    CHANGED=0
    if [ ! -f "$src" ]; then
        log_warn "Missing source file: $src"
        return 0
    fi
    if [ -f "$dst" ] && cmp -s "$src" "$dst"; then
        if [ "$IS_DRYRUN" -eq 0 ]; then
            chmod "$mode" "$dst" 2>/dev/null || true
        fi
        return 0
    fi
    CHANGED=1
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "Would install/update $dst (mode $mode)"
        return 0
    fi
    mkdir -p "$(dirname "$dst")"
    local tmp="${dst}.tmp.$$"
    cp -f "$src" "$tmp"
    chmod "$mode" "$tmp"
    mv -f "$tmp" "$dst"
}

sync_content() {
    local dst="$1" mode="$2" content="$3"
    CHANGED=0
    local tmp_cmp
    tmp_cmp="$(mktemp)"
    printf '%s' "$content" > "$tmp_cmp"
    if [ -f "$dst" ] && cmp -s "$tmp_cmp" "$dst"; then
        rm -f "$tmp_cmp"
        if [ "$IS_DRYRUN" -eq 0 ]; then
            chmod "$mode" "$dst" 2>/dev/null || true
        fi
        return 0
    fi
    CHANGED=1
    if [ "$IS_DRYRUN" -eq 1 ]; then
        rm -f "$tmp_cmp"
        log_drift "Would update $dst (mode $mode)"
        return 0
    fi
    mkdir -p "$(dirname "$dst")"
    chmod "$mode" "$tmp_cmp"
    mv -f "$tmp_cmp" "$dst"
}

ensure_unit_masked() {
    local unit="$1"
    local unit_link="/etc/systemd/system/${unit}"
    if [ ! -e "/usr/lib/systemd/system/${unit}" ] && [ ! -e "/lib/systemd/system/${unit}" ]; then
        return 0
    fi
    if [ -L "$unit_link" ] && [ "$(readlink "$unit_link" 2>/dev/null || true)" = "/dev/null" ]; then
        return 0
    fi
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "Unit $unit is not masked at $unit_link"
        return 0
    fi
    systemctl disable --now "$unit" >/dev/null 2>&1 || true
    systemctl mask "$unit" >/dev/null 2>&1 || true
    REBUILD_INITRAMFS=1
    SYSTEMD_RELOAD=1
}

ensure_runtime_unit_masked() {
    local unit="$1"
    local unit_link="/etc/systemd/system/${unit}"
    if [ ! -e "/usr/lib/systemd/system/${unit}" ] && [ ! -e "/lib/systemd/system/${unit}" ]; then
        return 0
    fi
    if [ -L "$unit_link" ] && [ "$(readlink "$unit_link" 2>/dev/null || true)" = "/dev/null" ]; then
        return 0
    fi
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "Runtime unit $unit is not masked at $unit_link"
        return 0
    fi
    systemctl disable --now "$unit" >/dev/null 2>&1 || true
    systemctl mask "$unit" >/dev/null 2>&1 || true
    SYSTEMD_RELOAD=1
}

# Authoritative cluster role resolution: /etc/pnetlab/role.conf takes precedence over legacy files
HOST_ROLE="master"
if [ -f /etc/pnetlab/role.conf ]; then
    if grep -qiE '^[[:space:]]*role[[:space:]]*=[[:space:]]*satellite' /etc/pnetlab/role.conf 2>/dev/null; then
        HOST_ROLE="satellite"
    elif grep -qiE '^[[:space:]]*role[[:space:]]*=[[:space:]]*master' /etc/pnetlab/role.conf 2>/dev/null; then
        HOST_ROLE="master"
    fi
elif [ -f /etc/pnetlab-satellite/satd.conf ] || { [ -f /etc/pnetlab-role ] && grep -qi 'satellite' /etc/pnetlab-role 2>/dev/null; }; then
    HOST_ROLE="satellite"
fi

echo "=== Applying PNETLab 8.4.6 OS & Hypervisor Optimizations (role=${HOST_ROLE}) ==="

# ----------------------------------------------------------------------------
# [1/10] pnet-host-tuning RAM Threshold & tmpfs Tuning
# ----------------------------------------------------------------------------
HOST_TUNING="/opt/unetlab/scripts/pnet-host-tuning"
if [ -f "$HOST_TUNING" ]; then
    log_info "[1/10] Checking $HOST_TUNING RAM threshold..."
    if grep -qE '33554432|size=30%' "$HOST_TUNING" 2>/dev/null; then
        if [ "$IS_DRYRUN" -eq 1 ]; then
            log_drift "$HOST_TUNING still uses legacy 33554432/30% tmpfs threshold"
        else
            [ -f "${HOST_TUNING}.orig" ] || cp -p "$HOST_TUNING" "${HOST_TUNING}.orig"
            sed -i -e 's/33554432/16777216/g' -e 's/size=30%/size=25%/g' "$HOST_TUNING"
            log_ok "Patched $HOST_TUNING (<=32 GiB tmpfs + size=25%)."
        fi
    else
        log_ok "$HOST_TUNING RAM threshold already optimal."
    fi
    if [ "$IS_DRYRUN" -eq 0 ]; then
        bash "$HOST_TUNING" tmpfs >/dev/null 2>&1 || log_warn "$HOST_TUNING tmpfs returned non-zero"
    fi
fi

# ----------------------------------------------------------------------------
# [2/10] Sysctl Precedence, Boot Coredump/Apport Hygiene & THP=never for KSM
# ----------------------------------------------------------------------------
log_info "[2/10] Tuning sysctl, boot coredump/apport hygiene, and THP=never..."
if [ -e /etc/sysctl.d/99-pnetlab-qemu.conf ]; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "Stale /etc/sysctl.d/99-pnetlab-qemu.conf exists"
    else
        rm -f /etc/sysctl.d/99-pnetlab-qemu.conf
    fi
fi

# Ensure fs.suid_dumpable=0 before 10-coredump-debian.conf sets kernel.core_pattern=core
sync_file "$SCRIPT_DIR/system/05-pnetlab-coredump.conf" /etc/sysctl.d/05-pnetlab-coredump.conf 0644
COREDUMP_SYSCTL_CHANGED=$CHANGED

if [ -f /etc/default/apport ] && grep -qE '^[[:space:]]*enabled[[:space:]]*=[[:space:]]*1\b' /etc/default/apport 2>/dev/null; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "/etc/default/apport still has enabled=1 (conflicts with sysctl core_pattern)"
    else
        sed -i -E 's/^[[:space:]]*enabled[[:space:]]*=[[:space:]]*1\b/enabled=0/' /etc/default/apport
        log_ok "Disabled Apport auto-start in /etc/default/apport."
    fi
fi
for _ap_unit in apport.service apport-autoreport.path apport-autoreport.timer apport-forward.socket; do
    ensure_runtime_unit_masked "$_ap_unit"
done

SUID_DUMP_VAL="$(sysctl -n fs.suid_dumpable 2>/dev/null || echo 0)"
if [ "$SUID_DUMP_VAL" != "0" ]; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "Live fs.suid_dumpable=$SUID_DUMP_VAL (expected 0)"
    else
        sysctl -p /etc/sysctl.d/05-pnetlab-coredump.conf >/dev/null 2>&1 || true
        sysctl -p /usr/lib/sysctl.d/10-coredump-debian.conf >/dev/null 2>&1 || true
    fi
fi

sync_file "$SCRIPT_DIR/system/99-pnetlab-qemu.conf" /etc/sysctl.d/zz-pnetlab-qemu.conf 0644
SYSCTL_CHANGED=$CHANGED
if { [ "$SYSCTL_CHANGED" -eq 1 ] || [ "$COREDUMP_SYSCTL_CHANGED" -eq 1 ]; } && [ "$IS_DRYRUN" -eq 0 ]; then
    sysctl -p /etc/sysctl.d/05-pnetlab-coredump.conf >/dev/null 2>&1 || true
    sysctl -p /etc/sysctl.d/zz-pnetlab-qemu.conf >/dev/null 2>&1 || true
    sysctl --system >/dev/null 2>&1 || true
fi

sync_file "$SCRIPT_DIR/system/transparent-hugepage.conf" /etc/tmpfiles.d/transparent-hugepage.conf 0644
THP_CHANGED=$CHANGED
sync_content /etc/systemd/system/pnetlab-perf.service.d/99-thp-never.conf 0644 $'[Service]\nExecStartPost=/usr/bin/systemd-tmpfiles --create /etc/tmpfiles.d/transparent-hugepage.conf\n'
if [ "$CHANGED" -eq 1 ]; then
    SYSTEMD_RELOAD=1
    THP_CHANGED=1
fi
THP_LIVE_OK=1
if [ -r /sys/kernel/mm/transparent_hugepage/enabled ] && ! grep -q '\[never\]' /sys/kernel/mm/transparent_hugepage/enabled 2>/dev/null; then
    THP_LIVE_OK=0
fi
if [ "$THP_CHANGED" -eq 1 ] || [ "$THP_LIVE_OK" -eq 0 ]; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        [ "$THP_LIVE_OK" -eq 0 ] && log_drift "THP enabled is not [never]"
    else
        systemd-tmpfiles --create /etc/tmpfiles.d/transparent-hugepage.conf >/dev/null 2>&1 || true
    fi
fi

# ----------------------------------------------------------------------------
# [3/10] netdev, host-tune Ownership of 80-ifupdown.rules, udev & Initramfs
# ----------------------------------------------------------------------------
log_info "[3/10] Ensuring netdev group, host-tune udev ownership, and initramfs cleanliness..."
if ! getent group netdev >/dev/null 2>&1; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "System group 'netdev' missing"
    else
        groupadd --system netdev >/dev/null 2>&1 || log_warn "Failed creating netdev group"
    fi
fi

# Never edit 80-ifupdown.rules outside pnetlab-host-tune (it tracks its SHA-256).
# Dracut module 99pnetlabclean + initramfs-tools hook strip 80-ifupdown.rules inside initrd only.
NEED_HOSTTUNE_REPAIR=0
if [ -f /etc/udev/rules.d/80-ifupdown.rules ] && grep -q 'TEST=="/usr/lib/udev/ifupdown-hotplug"' /etc/udev/rules.d/80-ifupdown.rules 2>/dev/null; then
    NEED_HOSTTUNE_REPAIR=1
fi
if command -v pnetlab-host-tune >/dev/null 2>&1; then
    HT_PLAN="$(pnetlab-host-tune plan 2>&1 || true)"
    if grep -q 'changed outside host-tune' <<< "$HT_PLAN"; then
        NEED_HOSTTUNE_REPAIR=1
    fi
    if [ "$NEED_HOSTTUNE_REPAIR" -eq 1 ]; then
        if [ "$IS_DRYRUN" -eq 1 ]; then
            log_drift "pnetlab-host-tune udev-ifupdown-taps drifted outside host-tune ownership"
        else
            pnetlab-host-tune revert udev-ifupdown-taps >/dev/null 2>&1 || true
            if ! pnetlab-host-tune apply >/dev/null 2>&1; then
                log_warn "pnetlab-host-tune apply reported errors after revert"
            fi
            REBUILD_INITRAMFS=1
            log_ok "Restored pnetlab-host-tune ownership of /etc/udev/rules.d/80-ifupdown.rules."
        fi
    fi
fi

for _eve_rule in /etc/udev/rules.d/70-eve-nicorder-net.rules /etc/udev/rules.d/70-eve-primary-net.rules; do
    _eve_divert="${_eve_rule}.disabled"
    _need_eve_fix=0
    if [ -e "$_eve_rule" ]; then
        _need_eve_fix=1
    elif ! grep -qF "$_eve_divert" < <(dpkg-divert --list "$_eve_rule" 2>/dev/null); then
        _need_eve_fix=1
    fi
    if [ "$_need_eve_fix" -eq 1 ]; then
        if [ "$IS_DRYRUN" -eq 1 ]; then
            log_drift "Legacy udev rule $_eve_rule not cleanly removed/diverted"
        else
            if ! grep -qF "$_eve_divert" < <(dpkg-divert --list "$_eve_rule" 2>/dev/null); then
                dpkg-divert --local --add --rename --divert "$_eve_divert" "$_eve_rule" >/dev/null 2>&1 || true
            fi
            if [ -e "$_eve_rule" ]; then
                rm -f "$_eve_rule"
            fi
            udevadm control --reload >/dev/null 2>&1 || true
            REBUILD_INITRAMFS=1
        fi
    fi
done

for _nd_unit in systemd-networkd.socket systemd-networkd-resolve-hook.socket systemd-networkd-varlink.socket systemd-networkd.service; do
    ensure_unit_masked "$_nd_unit"
done

if [ -d /usr/lib/dracut/modules.d ]; then
    sync_file "$SCRIPT_DIR/system/99pnetlabclean/module-setup.sh" /usr/lib/dracut/modules.d/99pnetlabclean/module-setup.sh 0755
    if [ "$CHANGED" -eq 1 ]; then
        REBUILD_INITRAMFS=1
    fi
fi
if [ -d /etc/dracut.conf.d ] || command -v dracut >/dev/null 2>&1; then
    DRACUT_CONF_BODY=$'# Omit unnecessary network and deprecated modules from initramfs for local VM boot\nomit_dracutmodules+=" network network-manager net-lib systemd-networkd systemd-network-management copymods dyn-netconf kernel-network-modules kernel-modules-export "\n'
    sync_content /etc/dracut.conf.d/10-pnetlab-local-boot.conf 0644 "$DRACUT_CONF_BODY"
    if [ "$CHANGED" -eq 1 ]; then
        REBUILD_INITRAMFS=1
    fi
fi
if [ -d /etc/initramfs-tools/hooks ]; then
    INITRAMFS_HOOK_BODY='#!/bin/sh
PREREQ=""
prereqs() { echo "$PREREQ"; }
case "${1:-}" in prereqs) prereqs; exit 0 ;; esac
[ -n "${DESTDIR:-}" ] || exit 0
rm -f "${DESTDIR}/etc/udev/rules.d/80-ifupdown.rules" \
      "${DESTDIR}/usr/lib/udev/rules.d/80-ifupdown.rules" \
      "${DESTDIR}/lib/udev/rules.d/80-ifupdown.rules" \
      "${DESTDIR}/etc/udev/rules.d/70-eve-nicorder-net.rules" \
      "${DESTDIR}/etc/udev/rules.d/70-eve-primary-net.rules" \
      "${DESTDIR}/usr/lib/udev/rules.d/70-eve-nicorder-net.rules" \
      "${DESTDIR}/usr/lib/udev/rules.d/70-eve-primary-net.rules" \
      "${DESTDIR}/lib/udev/rules.d/70-eve-nicorder-net.rules" \
      "${DESTDIR}/lib/udev/rules.d/70-eve-primary-net.rules"
exit 0
'
    sync_content /etc/initramfs-tools/hooks/pnetlabclean 0755 "$INITRAMFS_HOOK_BODY"
    if [ "$CHANGED" -eq 1 ]; then
        REBUILD_INITRAMFS=1
    fi
fi

if command -v lsinitramfs >/dev/null 2>&1 && [ -d /boot ]; then
    for img in /boot/initrd.img-*; do
        [ -f "$img" ] || continue
        _kver="$(basename "$img" | sed 's/^initrd\.img-//')"
        [ -d "/lib/modules/$_kver" ] || continue
        if grep -qE '70-eve-nicorder-net\.rules|70-eve-primary-net\.rules|80-ifupdown\.rules|systemd-networkd-resolve-hook\.socket|parse-copymods\.sh' < <(lsinitramfs "$img" 2>/dev/null); then
            if [ "$IS_DRYRUN" -eq 1 ]; then
                log_drift "Initramfs $img contains forbidden udev/networkd/copymods artifacts"
            else
                REBUILD_INITRAMFS=1
            fi
            break
        fi
    done
fi

# Reject /dev/nbd* in LVM global_filter so host LVM never activates guest qcow2 LVs (or collides on ubuntu-vg)
if [ -f /etc/lvm/lvm.conf ] && command -v python3 >/dev/null 2>&1; then
    LVM_RC=$(python3 - /etc/lvm/lvm.conf "$IS_DRYRUN" <<'PYLVM'
import os, re, sys
p, dry = sys.argv[1], (sys.argv[2] == "1")
with open(p, "r", encoding="utf-8", errors="replace") as f:
    txt = f.read()
lines = txt.splitlines(keepends=True)
in_dev = False
depth = 0
active_idx = None
comment_idx = None
close_idx = None
for i, ln in enumerate(lines):
    st = ln.strip()
    if not in_dev:
        if re.match(r"^devices\s*\{", st):
            in_dev = True
            depth = st.count("{") - st.count("}")
            continue
    else:
        depth += st.count("{") - st.count("}")
        if re.match(r"^global_filter\s*=", st):
            active_idx = i
        elif comment_idx is None and re.match(r"^#\s*global_filter\s*=", st):
            comment_idx = i
        if depth <= 0:
            close_idx = i
            break
accept_all_re = re.compile(r'"a([^A-Za-z0-9])\.\*\1"')
if active_idx is not None:
    end_idx = active_idx
    if "[" in lines[active_idx] and "]" not in lines[active_idx]:
        for k in range(active_idx + 1, len(lines)):
            end_idx = k
            if "]" in lines[k]:
                break
    span_txt = "".join(lines[active_idx:end_idx + 1])
    if re.search(r"r\|\^?/dev/nbd", span_txt) and not accept_all_re.search(span_txt):
        print("clean")
        sys.exit(0)
if dry:
    print("dirty")
    sys.exit(0)
# Never append an accept-all pattern after rejecting /dev/nbd*: in LVM2 any accept pattern re-accepts udev aliases like /dev/disk/by-diskseq/*
new_line = '\tglobal_filter = [ "r|^/dev/nbd.*|" ]\n'
if active_idx is not None:
    end_idx = active_idx
    if "[" in lines[active_idx] and "]" not in lines[active_idx]:
        for k in range(active_idx + 1, len(lines)):
            end_idx = k
            if "]" in lines[k]:
                break
    span_txt = "".join(lines[active_idx:end_idx + 1])
    m = re.match(r"^(\s*global_filter\s*=\s*\[)(.*)(\]\s*)$", span_txt.strip("\r\n"), re.S)
    if m:
        indent_head, body, tail = m.group(1), m.group(2).strip(), m.group(3)
        parts = [pt.strip() for pt in re.findall(r'"[^"]*"', body) if not accept_all_re.search(pt) and "/dev/nbd" not in pt]
        parts.insert(0, '"r|^/dev/nbd.*|"')
        lines[active_idx:end_idx + 1] = [f"{indent_head} " + ", ".join(parts) + f" {tail}\n"]
    else:
        lines[active_idx:end_idx + 1] = [new_line]
elif comment_idx is not None:
    lines.insert(comment_idx + 1, new_line)
elif close_idx is not None:
    lines.insert(close_idx, new_line)
else:
    print("nomatch")
    sys.exit(0)
mode = os.stat(p).st_mode & 0o777
tmp = f"{p}.tmp.{os.getpid()}"
with open(tmp, "w", encoding="utf-8", newline="\n") as f:
    f.writelines(lines)
os.chmod(tmp, mode or 0o644)
os.replace(tmp, p)
print("updated")
PYLVM
    )
    if [ "$LVM_RC" = "dirty" ]; then
        log_drift "/etc/lvm/lvm.conf missing global_filter excluding /dev/nbd*"
    elif [ "$LVM_RC" = "updated" ]; then
        REBUILD_INITRAMFS=1
        log_ok "Configured /etc/lvm/lvm.conf global_filter to reject /dev/nbd* devices."
    elif [ "$LVM_RC" = "nomatch" ]; then
        log_warn "Could not locate devices block in /etc/lvm/lvm.conf"
    fi
fi

if [ "$REBUILD_INITRAMFS" -eq 1 ] && [ "$IS_DRYRUN" -eq 0 ]; then
    if command -v dracut >/dev/null 2>&1; then
        log_info "Regenerating initramfs cleanly via dracut..."
        dracut --regenerate-all --force >/dev/null 2>&1 || log_warn "dracut --regenerate-all failed"
    elif command -v update-initramfs >/dev/null 2>&1; then
        log_info "Updating initramfs cleanly via update-initramfs..."
        update-initramfs -u -k all >/dev/null 2>&1 || log_warn "update-initramfs failed"
    fi
fi

# ----------------------------------------------------------------------------
# [4/10] Kernel KSM Static Mode Verification & Adaptive Boot-Burst Controller
# ----------------------------------------------------------------------------
log_info "[4/10] Verifying upstream 8.4.x static KSM deduplication & boot-burst..."
if [ -f /etc/tmpfiles.d/ksm-advisor.conf ]; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "Legacy /etc/tmpfiles.d/ksm-advisor.conf present (redundant on 8.4.x)"
    else
        rm -f /etc/tmpfiles.d/ksm-advisor.conf
        systemctl restart pnetlab-ksm.service >/dev/null 2>&1 || true
        systemctl restart pnetlab-ksm-idle.service >/dev/null 2>&1 || true
        log_ok "Removed legacy ksm-advisor.conf; deferring to 8.4.x pnetlab-ksm defaults."
    fi
fi

if [ -f /etc/default/pnetlab-ksm ] && grep -qE '^KSM_SMART_SCAN=0\b' /etc/default/pnetlab-ksm 2>/dev/null; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "/etc/default/pnetlab-ksm has KSM_SMART_SCAN=0 (expected 1)"
    else
        sed -i -E 's/^KSM_SMART_SCAN=.*/KSM_SMART_SCAN=1/' /etc/default/pnetlab-ksm
        systemctl restart pnetlab-ksm.service >/dev/null 2>&1 || true
        systemctl restart pnetlab-ksm-idle.service >/dev/null 2>&1 || true
        log_ok "Restored KSM_SMART_SCAN=1 in /etc/default/pnetlab-ksm."
    fi
fi

# Ensure steady-state /etc/default/pnetlab-ksm stays at low-CPU 8.4.x baseline (2000/20ms, gate=2)
# so pnet-ksm-burst only elevates to 10000/10ms temporarily during VM boot bursts.
if [ -f /etc/default/pnetlab-ksm ] && grep -qE '^(KSM_PAGES_TO_SCAN=10000|KSM_IDLE_MIN_QEMU=0)\b' /etc/default/pnetlab-ksm 2>/dev/null; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "/etc/default/pnetlab-ksm still has manual burst override instead of 8.4.x baseline"
    else
        sed -i -E 's/^KSM_PAGES_TO_SCAN=.*/KSM_PAGES_TO_SCAN=2000/; s/^KSM_SLEEP_MS=.*/KSM_SLEEP_MS=20/; s/^KSM_IDLE_MIN_QEMU=.*/KSM_IDLE_MIN_QEMU=2/' /etc/default/pnetlab-ksm
        systemctl restart pnetlab-ksm.service >/dev/null 2>&1 || true
        systemctl restart pnetlab-ksm-idle.service >/dev/null 2>&1 || true
        log_ok "Restored steady-state 8.4.x baseline in /etc/default/pnetlab-ksm (2000/20ms)."
    fi
fi

sync_file "$SCRIPT_DIR/system/pnet-ksm-burst-tmpfiles.conf" /etc/tmpfiles.d/pnet-ksm-burst.conf 0644
BURST_T_CHANGED=$CHANGED
sync_file "$SCRIPT_DIR/scripts/pnet-ksm-burst.py" /usr/local/sbin/pnet-ksm-burst.py 0755
sync_file "$SCRIPT_DIR/services/pnet-ksm-burst.path" /etc/systemd/system/pnet-ksm-burst.path 0644
BURST_U1=$CHANGED
sync_file "$SCRIPT_DIR/services/pnet-ksm-burst.service" /etc/systemd/system/pnet-ksm-burst.service 0644
BURST_U2=$CHANGED

if [ "$IS_DRYRUN" -eq 0 ]; then
    if [ "$BURST_T_CHANGED" -eq 1 ] || [ ! -e /run/pnetlab/ksm-burst/trigger ]; then
        systemd-tmpfiles --create /etc/tmpfiles.d/pnet-ksm-burst.conf >/dev/null 2>&1 || true
    fi
    if [ "$BURST_U1" -eq 1 ] || [ "$BURST_U2" -eq 1 ]; then
        systemctl daemon-reload
    fi
    systemctl reset-failed pnet-ksm-burst.path pnet-ksm-burst.service >/dev/null 2>&1 || true
    systemctl enable --now pnet-ksm-burst.path >/dev/null 2>&1 || log_warn "Failed to enable pnet-ksm-burst.path"
else
    [ -e /run/pnetlab/ksm-burst/trigger ] || log_drift "/run/pnetlab/ksm-burst/trigger missing"
    systemctl is-active --quiet pnet-ksm-burst.path 2>/dev/null || log_drift "pnet-ksm-burst.path not active"
fi

KSM_LIVE_OK=1
if [ -r /sys/kernel/mm/ksm/advisor_mode ] && ! grep -q '\[none\]' /sys/kernel/mm/ksm/advisor_mode 2>/dev/null; then
    KSM_LIVE_OK=0
fi
if [ -r /sys/kernel/mm/ksm/pages_to_scan ] && [ "$(cat /sys/kernel/mm/ksm/pages_to_scan 2>/dev/null || echo 0)" -lt 2000 ] 2>/dev/null; then
    KSM_LIVE_OK=0
fi
if [ -r /sys/kernel/mm/ksm/use_zero_pages ] && [ "$(cat /sys/kernel/mm/ksm/use_zero_pages 2>/dev/null || echo 0)" != "1" ]; then
    KSM_LIVE_OK=0
fi
if [ -r /sys/kernel/mm/ksm/smart_scan ] && [ "$(cat /sys/kernel/mm/ksm/smart_scan 2>/dev/null || echo 0)" != "1" ]; then
    KSM_LIVE_OK=0
fi
if [ "$KSM_LIVE_OK" -eq 0 ]; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "Upstream KSM static tuning/use_zero_pages/smart_scan not active"
    else
        systemctl restart pnetlab-ksm.service >/dev/null 2>&1 || true
        systemctl restart pnetlab-ksm-idle.service >/dev/null 2>&1 || true
    fi
else
    log_ok "Upstream 8.4.x static KSM + use_zero_pages=1 + smart_scan=1 + pnet-ksm-burst active."
fi

# Ensure pnetlab-ksm-tune.sh idle gate also counts running x86_64/i386 IOL guests (wrapped via ksm_merge_exec)
KSM_TUNE_HOST="/opt/unetlab/scripts/pnetlab-ksm-tune.sh"
if [ -f "$KSM_TUNE_HOST" ]; then
    if ! grep -q '/addons/iol/bin/' "$KSM_TUNE_HOST" 2>/dev/null; then
        if [ "$IS_DRYRUN" -eq 1 ]; then
            log_drift "$KSM_TUNE_HOST qemu_count() does not yet count running IOL guests"
        else
            [ -f "${KSM_TUNE_HOST}.orig" ] || cp -p "$KSM_TUNE_HOST" "${KSM_TUNE_HOST}.orig"
            python3 - "$KSM_TUNE_HOST" <<'PYKSM'
import os, sys
p = sys.argv[1]
txt = open(p, "r", encoding="utf-8").read()
old = """    exes=$(find "$PROC_ROOT"/[0-9]*/exe -maxdepth 0 -lname '*/qemu-system-*' 2>/dev/null) || true"""
new = """    exes=$(find "$PROC_ROOT"/[0-9]*/exe -maxdepth 0 \\( -lname '*/qemu-system-*' -o -lname '*/addons/iol/bin/*' \\) 2>/dev/null) || true"""
if old not in txt:
    sys.stderr.write("pnetlab-ksm-tune.sh anchor not found\n")
    sys.exit(1)
out = txt.replace(old, new, 1)
mode = os.stat(p).st_mode & 0o777
tmp = f"{p}.tmp.{os.getpid()}"
with open(tmp, "w", encoding="utf-8", newline="\n") as f:
    f.write(out)
os.chmod(tmp, mode or 0o755)
os.replace(tmp, p)
PYKSM
            if [ $? -eq 0 ]; then
                systemctl restart pnetlab-ksm-idle.service >/dev/null 2>&1 || true
                log_ok "Patched $KSM_TUNE_HOST to count IOL guests alongside QEMU."
            else
                log_warn "Failed patching $KSM_TUNE_HOST for IOL KSM idle gate"
            fi
        fi
    fi
fi

# ----------------------------------------------------------------------------
# [5/10] KVM Halt-Polling, Device Permissions & pnet-post-ovfstartup Hook
# ----------------------------------------------------------------------------
log_info "[5/10] Configuring KVM tuning and ovfstartup post-hook..."
sync_file "$SCRIPT_DIR/system/kvm.conf" /etc/modprobe.d/kvm.conf 0644
sync_content /etc/tmpfiles.d/kvm-tuning.conf 0644 $'w /sys/module/kvm/parameters/halt_poll_ns - - - - 0\n'

OVF_EXISTS=0
for _ovf_u in /etc/systemd/system/pnetlab-ovfstartup.service /lib/systemd/system/pnetlab-ovfstartup.service /usr/lib/systemd/system/pnetlab-ovfstartup.service; do
    if [ -f "$_ovf_u" ]; then
        OVF_EXISTS=1
        break
    fi
done
if [ "$OVF_EXISTS" -eq 1 ] && [ -f "$SCRIPT_DIR/system/pnet-post-ovfstartup.sh" ]; then
    sync_file "$SCRIPT_DIR/system/pnet-post-ovfstartup.sh" /usr/local/sbin/pnet-post-ovfstartup.sh 0755
    _POST_OVF_CHANGED="$CHANGED"
    sync_content /etc/systemd/system/pnetlab-ovfstartup.service.d/99-pnet-kvm-tuning.conf 0644 $'[Service]\nExecStartPost=/usr/local/sbin/pnet-post-ovfstartup.sh\n'
    if [ "$CHANGED" -eq 1 ]; then
        SYSTEMD_RELOAD=1
    fi
    if command -v ebtables >/dev/null 2>&1; then
        if [ "$_POST_OVF_CHANGED" -eq 1 ] || ! ebtables -t filter -L PNETLAB-GW-GUARD >/dev/null 2>&1 || ! grep -q 'PNETLAB-GW-GUARD' < <(ebtables -t filter -L FORWARD 2>/dev/null); then
            if [ "$IS_DRYRUN" -eq 1 ]; then
                log_drift "ebtables PNETLAB-GW-GUARD filter inactive or post-ovfstartup pending"
            else
                /usr/local/sbin/pnet-post-ovfstartup.sh >/dev/null 2>&1 || true
            fi
        fi
    fi
fi

if [ -r /sys/module/kvm/parameters/halt_poll_ns ] && [ "$(cat /sys/module/kvm/parameters/halt_poll_ns 2>/dev/null || echo '')" != "0" ]; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "kvm halt_poll_ns != 0"
    elif [ -w /sys/module/kvm/parameters/halt_poll_ns ]; then
        echo 0 > /sys/module/kvm/parameters/halt_poll_ns || true
    fi
fi

sync_content /etc/tmpfiles.d/65-kvm-pnet.conf 0644 $'z /dev/kvm 0666 root kvm -\nz /dev/vhost-net 0666 root kvm -\n'
if [ "$CHANGED" -eq 1 ] && [ "$IS_DRYRUN" -eq 0 ]; then
    systemd-tmpfiles --create /etc/tmpfiles.d/65-kvm-pnet.conf >/dev/null 2>&1 || true
fi

sync_content /etc/udev/rules.d/65-kvm-pnet.rules 0644 $'KERNEL=="kvm", GROUP="kvm", MODE="0666"\nKERNEL=="vhost-net", GROUP="kvm", MODE="0666"\n'
if [ "$CHANGED" -eq 1 ] && [ "$IS_DRYRUN" -eq 0 ]; then
    udevadm control --reload >/dev/null 2>&1 || true
    udevadm trigger --name-match=kvm --name-match=vhost-net >/dev/null 2>&1 || true
fi

sync_content /etc/modules-load.d/vhost_net.conf 0644 $'vhost_net\n'
if [ "$IS_DRYRUN" -eq 0 ]; then
    modprobe vhost_net >/dev/null 2>&1 || true
fi

# ----------------------------------------------------------------------------
# [6/10] Universal QEMU Wrapper & dpkg-divert
# ----------------------------------------------------------------------------
log_info "[6/10] Deploying Universal QEMU Optimization Wrapper & Diversions..."
sync_file "$SCRIPT_DIR/overlays/pnet-qemu-wrapper" /usr/local/bin/pnet-qemu-wrapper 0755

for _qarch in x86_64 i386; do
    _qbin="/usr/bin/qemu-system-${_qarch}"
    _qreal="${_qbin}.real"
    if [ ! -e "$_qbin" ] && [ ! -e "$_qreal" ]; then
        continue
    fi
    if ! grep -qF "$_qreal" < <(dpkg-divert --list "$_qbin" 2>/dev/null); then
        if [ "$IS_DRYRUN" -eq 1 ]; then
            log_drift "$_qbin is not diverted to $_qreal"
        else
            # Recover safely if previous un-diverted wrapper copy left .real on disk
            if [ -f "$_qreal" ] && grep -q '_PNET_QEMU_WRAPPED' "$_qbin" 2>/dev/null; then
                mv -f "$_qreal" "$_qbin"
            fi
            if grep -q '_PNET_QEMU_WRAPPED' "$_qbin" 2>/dev/null && [ ! -f "$_qreal" ]; then
                log_warn "$_qbin already holds wrapper with missing $_qreal — reinstall qemu-system-x86"
                continue
            fi
            dpkg-divert --local --add --rename --divert "$_qreal" "$_qbin" >/dev/null 2>&1 || log_warn "dpkg-divert failed for $_qbin"
        fi
    fi
    if [ -f "$_qreal" ]; then
        if grep -q '_PNET_QEMU_WRAPPED' "$_qreal" 2>/dev/null; then
            log_warn "$_qreal contains wrapper script (recursive diversion avoided)"
        else
            sync_file /usr/local/bin/pnet-qemu-wrapper "$_qbin" 0755
        fi
    fi
done

for _qopt in /opt/qemu-*/bin/qemu-system-x86_64 /opt/qemu-*/bin/qemu-system-i386; do
    [ -e "$_qopt" ] || continue
    # Skip symlinks pointing to /usr/bin/qemu-system-* (already diverted above)
    if [ -L "$_qopt" ]; then
        continue
    fi
    if [ -x "$_qopt" ] && [ ! -f "${_qopt}.real" ]; then
        if grep -q '_PNET_QEMU_WRAPPED' "$_qopt" 2>/dev/null; then
            log_warn "$_qopt is wrapper without ${_qopt}.real"
            continue
        fi
        if [ "$IS_DRYRUN" -eq 1 ]; then
            log_drift "Would wrap legacy $_qopt (saving .real)"
        else
            mv -f "$_qopt" "${_qopt}.real"
            cp -f /usr/local/bin/pnet-qemu-wrapper "$_qopt"
            chmod 0755 "$_qopt"
        fi
    elif [ -f "${_qopt}.real" ]; then
        if grep -q '_PNET_QEMU_WRAPPED' "${_qopt}.real" 2>/dev/null; then
            log_warn "${_qopt}.real contains wrapper script (recursive diversion avoided)"
        else
            sync_file /usr/local/bin/pnet-qemu-wrapper "$_qopt" 0755
        fi
    fi
done

# Docker CLI wrapper for Bug 20 (/node_shell.sh chmod without --user 0 on non-root containers)
sync_file "$SCRIPT_DIR/overlays/pnet-docker-wrapper" /usr/local/bin/pnet-docker-wrapper 0755
_dbin="/usr/bin/docker"
_dreal="/usr/bin/docker.real"
if [ -e "$_dbin" ] || [ -e "$_dreal" ]; then
    if ! grep -qF "$_dreal" < <(dpkg-divert --list "$_dbin" 2>/dev/null); then
        if [ "$IS_DRYRUN" -eq 1 ]; then
            log_drift "$_dbin is not diverted to $_dreal"
        else
            if [ -f "$_dreal" ] && grep -q '_PNET_DOCKER_WRAPPED' "$_dbin" 2>/dev/null; then
                mv -f "$_dreal" "$_dbin"
            fi
            if grep -q '_PNET_DOCKER_WRAPPED' "$_dbin" 2>/dev/null && [ ! -f "$_dreal" ]; then
                log_warn "$_dbin already holds wrapper with missing $_dreal — reinstall docker-ce-cli"
            else
                dpkg-divert --local --add --rename --divert "$_dreal" "$_dbin" >/dev/null 2>&1 || log_warn "dpkg-divert failed for $_dbin"
            fi
        fi
    fi
    if [ -f "$_dreal" ]; then
        if grep -q '_PNET_DOCKER_WRAPPED' "$_dreal" 2>/dev/null; then
            log_warn "$_dreal contains wrapper script (recursive diversion avoided)"
        else
            sync_file /usr/local/bin/pnet-docker-wrapper "$_dbin" 0755
        fi
    fi
fi

# nsenter CLI wrapper for Bug 21 (Docker bridge eth0 down->rename & minimal container iproute2 fallback)
sync_file "$SCRIPT_DIR/overlays/pnet-nsenter-wrapper" /usr/local/bin/pnet-nsenter-wrapper 0755
_nbin="/usr/bin/nsenter"
_nreal="/usr/bin/nsenter.real"
if [ -e "$_nbin" ] || [ -e "$_nreal" ]; then
    if ! grep -qF "$_nreal" < <(dpkg-divert --list "$_nbin" 2>/dev/null); then
        if [ "$IS_DRYRUN" -eq 1 ]; then
            log_drift "$_nbin is not diverted to $_nreal"
        else
            if [ -f "$_nreal" ] && grep -q '_PNET_NSENTER_WRAPPED' "$_nbin" 2>/dev/null; then
                mv -f "$_nreal" "$_nbin"
            fi
            if grep -q '_PNET_NSENTER_WRAPPED' "$_nbin" 2>/dev/null && [ ! -f "$_nreal" ]; then
                log_warn "$_nbin already holds wrapper with missing $_nreal — reinstall util-linux"
            else
                dpkg-divert --local --add --rename --divert "$_nreal" "$_nbin" >/dev/null 2>&1 || log_warn "dpkg-divert failed for $_nbin"
            fi
        fi
    fi
    if [ -f "$_nreal" ]; then
        if grep -q '_PNET_NSENTER_WRAPPED' "$_nreal" 2>/dev/null; then
            log_warn "$_nreal contains wrapper script (recursive diversion avoided)"
        else
            sync_file /usr/local/bin/pnet-nsenter-wrapper "$_nbin" 0755
        fi
    fi
fi

# IOL wrapper for PR_SET_MEMORY_MERGE (KSM anonymous heap sharing across IOL routers/switches)
sync_file "$SCRIPT_DIR/overlays/pnet-iol-wrapper" /usr/local/bin/pnet-iol-wrapper 0755
_ibin="/opt/unetlab/wrappers/iol_wrapper"
_ireal="/opt/unetlab/wrappers/iol_wrapper.real"
if [ -e "$_ibin" ] || [ -e "$_ireal" ]; then
    if ! grep -qF "$_ireal" < <(dpkg-divert --list "$_ibin" 2>/dev/null); then
        if [ "$IS_DRYRUN" -eq 1 ]; then
            log_drift "$_ibin is not diverted to $_ireal"
        else
            if [ -f "$_ireal" ] && grep -q '_PNET_IOL_WRAPPED' "$_ibin" 2>/dev/null; then
                mv -f "$_ireal" "$_ibin"
            fi
            if grep -q '_PNET_IOL_WRAPPED' "$_ibin" 2>/dev/null && [ ! -f "$_ireal" ]; then
                log_warn "$_ibin already holds wrapper with missing $_ireal — reinstall pnetlab-go"
            else
                dpkg-divert --local --add --rename --divert "$_ireal" "$_ibin" >/dev/null 2>&1 || log_warn "dpkg-divert failed for $_ibin"
            fi
        fi
    fi
    if [ -f "$_ireal" ]; then
        if grep -q '_PNET_IOL_WRAPPED' "$_ireal" 2>/dev/null; then
            log_warn "$_ireal contains wrapper script (recursive diversion avoided)"
        else
            sync_file /usr/local/bin/pnet-iol-wrapper "$_ibin" 0755
        fi
    fi
fi

# ----------------------------------------------------------------------------
# [7/10] TAP Queue Rules & ZRAM Compressed Swap
# ----------------------------------------------------------------------------
log_info "[7/10] Configuring TAP queues and ZRAM swap..."
sync_file "$SCRIPT_DIR/system/99-pnet-tap.rules" /etc/udev/rules.d/99-pnet-tap.rules 0644
if [ "$CHANGED" -eq 1 ] && [ "$IS_DRYRUN" -eq 0 ]; then
    udevadm control --reload >/dev/null 2>&1 || true
fi

if [ -f "$SCRIPT_DIR/scripts/setup-zram.sh" ]; then
    ZRAM_ARGS=()
    if [ "$IS_CHECK" -eq 1 ]; then
        ZRAM_ARGS+=("--check")
    elif [ "$IS_DRYRUN" -eq 1 ]; then
        ZRAM_ARGS+=("--dry-run")
    elif [ "$NO_APT" -eq 0 ]; then
        ZRAM_ARGS+=("--install-deps")
    fi
    if [ "$IS_CHECK" -eq 1 ]; then
        bash "$SCRIPT_DIR/scripts/setup-zram.sh" "${ZRAM_ARGS[@]}" || log_drift "ZRAM config/sysctl drift detected"
    else
        bash "$SCRIPT_DIR/scripts/setup-zram.sh" "${ZRAM_ARGS[@]}" || log_warn "setup-zram.sh reported issues"
    fi
fi

if [ -f /etc/systemd/system/pnet-cpu-governor.service ] || [ -f /usr/local/bin/pnet-cpu-governor.py ]; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "Legacy pnet-cpu-governor service present (8.4.x uses native pnetlab-execd qemu-cpu)"
    else
        systemctl disable --now pnet-cpu-governor.service >/dev/null 2>&1 || true
        rm -f /etc/systemd/system/pnet-cpu-governor.service /usr/local/bin/pnet-cpu-governor.py
        SYSTEMD_RELOAD=1
        log_ok "Removed legacy pnet-cpu-governor; using native 8.4.x pnetlab-execd CPU management."
    fi
fi
if [ "$IS_DRYRUN" -eq 0 ] && [ "$SYSTEMD_RELOAD" -eq 1 ]; then
    systemctl daemon-reload >/dev/null 2>&1 || true
    SYSTEMD_RELOAD=0
fi

# ----------------------------------------------------------------------------
# [8/10] Template Modernization + Lab Sanitizer (.path & 5-min .timer)
# ----------------------------------------------------------------------------
log_info "[8/10] Syncing lab sanitizer, IOSv config normalization & provisioning scripts..."
sync_file "$SCRIPT_DIR/scripts/vios_config_normalizer.py" /usr/local/bin/pnet-vios-config-normalize.py 0755
sync_file "$SCRIPT_DIR/scripts/sanitize-labs.py" /usr/local/bin/pnet-sanitize-labs.py 0755
sync_file "$SCRIPT_DIR/scripts/fix-ise-virtio.py" /usr/local/bin/pnet-fix-ise-virtio.py 0755
sync_file "$SCRIPT_DIR/scripts/compact-overlays.py" /usr/local/bin/pnet-compact-overlays.py 0755
[ -d /opt/unetlab/scripts ] && sync_file "$SCRIPT_DIR/overlays/createdosdisk.sh" /opt/unetlab/scripts/createdosdisk.sh 0755
[ -d /opt/unetlab/scripts ] && sync_file "$SCRIPT_DIR/overlays/createdosdisk_vios.sh" /opt/unetlab/scripts/createdosdisk_vios.sh 0755
if [ -d /opt/unetlab/config_scripts ]; then
    sync_file "$SCRIPT_DIR/overlays/config_vios.py" /opt/unetlab/config_scripts/config_vios.py 0755
    sync_file "$SCRIPT_DIR/overlays/config_viosl2.py" /opt/unetlab/config_scripts/config_viosl2.py 0755
    sync_file "$SCRIPT_DIR/overlays/config_asav.py" /opt/unetlab/config_scripts/config_asav.py 0755
    sync_file "$SCRIPT_DIR/overlays/config_vtedge.py" /opt/unetlab/config_scripts/config_vtedge.py 0755
    sync_file "$SCRIPT_DIR/overlays/config_c8000vcm.py" /opt/unetlab/config_scripts/config_c8000vcm.py 0755
    sync_file "$SCRIPT_DIR/overlays/config_csr1000v.py" /opt/unetlab/config_scripts/config_csr1000v.py 0755
    sync_file "$SCRIPT_DIR/overlays/config_cat9kv.py" /opt/unetlab/config_scripts/config_cat9kv.py 0755
fi
sync_file "$SCRIPT_DIR/services/pnet-lab-sanitizer.path" /etc/systemd/system/pnet-lab-sanitizer.path 0644
SAN_U1=$CHANGED
sync_file "$SCRIPT_DIR/services/pnet-lab-sanitizer.service" /etc/systemd/system/pnet-lab-sanitizer.service 0644
SAN_U2=$CHANGED
sync_file "$SCRIPT_DIR/services/pnet-lab-sanitizer.timer" /etc/systemd/system/pnet-lab-sanitizer.timer 0644
SAN_U3=$CHANGED
sync_file "$SCRIPT_DIR/services/pnet-compact-overlays.service" /etc/systemd/system/pnet-compact-overlays.service 0644
SAN_U4=$CHANGED
sync_file "$SCRIPT_DIR/services/pnet-compact-overlays.timer" /etc/systemd/system/pnet-compact-overlays.timer 0644
SAN_U5=$CHANGED

for _stale_san in /usr/local/bin/sanitize-labs.py /opt/unetlab/scripts/sanitize-labs.py; do
    if [ -e "$_stale_san" ] && ! dpkg-query -S "$_stale_san" >/dev/null 2>&1; then
        if [ "$IS_DRYRUN" -eq 1 ]; then
            log_drift "Obsolete duplicate $_stale_san still present"
        else
            rm -f "$_stale_san"
            log_ok "Removed obsolete duplicate $_stale_san."
        fi
    fi
done

if [ "$IS_DRYRUN" -eq 0 ]; then
    if [ "$SAN_U1" -eq 1 ] || [ "$SAN_U2" -eq 1 ] || [ "$SAN_U3" -eq 1 ] || [ "$SAN_U4" -eq 1 ] || [ "$SAN_U5" -eq 1 ]; then
        systemctl daemon-reload
    fi
    systemctl unmask pnet-compact-overlays.timer pnet-compact-overlays.service >/dev/null 2>&1 || true
    systemctl enable --now pnet-compact-overlays.timer >/dev/null 2>&1 || log_warn "Failed to enable pnet-compact-overlays.timer"
    if [ -f "$SCRIPT_DIR/scripts/optimize-templates.py" ]; then
        python3 "$SCRIPT_DIR/scripts/optimize-templates.py" || log_warn "optimize-templates.py reported warnings"
    fi
    if [ -f /usr/local/bin/pnet-fix-ise-virtio.py ]; then
        python3 /usr/local/bin/pnet-fix-ise-virtio.py || log_warn "pnet-fix-ise-virtio.py reported warnings"
    fi
    if [ "$HOST_ROLE" = "master" ]; then
        systemctl unmask pnet-lab-sanitizer.path pnet-lab-sanitizer.timer pnet-lab-sanitizer.service >/dev/null 2>&1 || true
        systemctl reset-failed pnet-lab-sanitizer.path pnet-lab-sanitizer.service >/dev/null 2>&1 || true
        systemctl enable --now pnet-lab-sanitizer.path pnet-lab-sanitizer.timer >/dev/null 2>&1 || log_warn "Failed to enable sanitizer path/timer"
        if [ -d /opt/unetlab/labs ]; then
            python3 /usr/local/bin/pnet-sanitize-labs.py /opt/unetlab/labs/ || log_warn "sanitize-labs.py reported warnings"
        fi
    else
        systemctl disable --now pnet-lab-sanitizer.path pnet-lab-sanitizer.timer pnet-lab-sanitizer.service >/dev/null 2>&1 || true
        log_ok "pnet-lab-sanitizer watcher/timer disabled on Satellite role."
    fi
else
    if [ -f "$SCRIPT_DIR/scripts/fix-ise-virtio.py" ]; then
        python3 "$SCRIPT_DIR/scripts/fix-ise-virtio.py" --check --quiet || log_drift "Cisco ISE image initramfs/discard drift"
    elif [ -f /usr/local/bin/pnet-fix-ise-virtio.py ]; then
        python3 /usr/local/bin/pnet-fix-ise-virtio.py --check --quiet || log_drift "Cisco ISE image initramfs/discard drift"
    fi
    systemctl is-active --quiet pnet-compact-overlays.timer 2>/dev/null || log_drift "pnet-compact-overlays.timer is not active"
    if [ "$HOST_ROLE" = "master" ]; then
        for _su in pnet-lab-sanitizer.path pnet-lab-sanitizer.timer; do
            systemctl is-active --quiet "$_su" 2>/dev/null || log_drift "$_su is not active"
        done
    else
        for _su in pnet-lab-sanitizer.path pnet-lab-sanitizer.timer; do
            if systemctl is-active --quiet "$_su" 2>/dev/null || systemctl is-enabled --quiet "$_su" 2>/dev/null; then
                log_drift "$_su should be disabled on Satellite role"
            fi
        done
    fi
fi

# ----------------------------------------------------------------------------
# [9/10] SQLite DB Permissions (www-data), Docker Deep Merge & Satellite Hygiene
# ----------------------------------------------------------------------------
log_info "[9/10] Verifying SQLite permissions, Docker logging, and satellite hygiene..."
SQLITE_DB="/var/lib/pnetlab/db/pnetlab.db"
if [ -f "$SQLITE_DB" ]; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        _db_dir="$(dirname "$SQLITE_DB")"
        _db_dir_owner="$(stat -c '%U:%G' "$_db_dir" 2>/dev/null || echo unknown)"
        _db_dir_mode="$(stat -c '%a' "$_db_dir" 2>/dev/null || echo unknown)"
        for _dbp in "$SQLITE_DB" "${SQLITE_DB}-wal" "${SQLITE_DB}-shm"; do
            [ -e "$_dbp" ] || continue
            _owner="$(stat -c '%U:%G' "$_dbp" 2>/dev/null || echo unknown)"
            _mode="$(stat -c '%a' "$_dbp" 2>/dev/null || echo unknown)"
            [ "$_owner" = "www-data:www-data" ] || log_drift "$_dbp owned by $_owner instead of www-data:www-data"
            if [[ "$_dbp" == *-shm || "$_dbp" == *-wal ]] && [ "$_db_dir_owner" = "www-data:www-data" ] && [ "$_db_dir_mode" = "750" ] && [ "$_mode" = "644" ]; then
                : # SQLite recreates -wal/-shm as 0644 under webd's UMask=0022; protected by www-data:www-data 0750 parent dir
            else
                [ "$_mode" = "640" ] || log_drift "$_dbp mode is $_mode instead of 640"
            fi
        done
    else
        # Keep SQLite WAL/SHM strictly owned by www-data
        for _dbp in "$SQLITE_DB" "${SQLITE_DB}-wal" "${SQLITE_DB}-shm"; do
            if [ -e "$_dbp" ]; then
                chown www-data:www-data "$_dbp"
                chmod 0640 "$_dbp"
            fi
        done
    fi
fi

if [ -f "$SCRIPT_DIR/system/docker-daemon.json" ] && [ -d /etc/docker ] && command -v python3 >/dev/null 2>&1; then
    DOCKER_RES=$(python3 - "$SCRIPT_DIR/system/docker-daemon.json" /etc/docker/daemon.json "$IS_DRYRUN" <<'PYMERGE'
import json, os, sys
src_p, dst_p, dry = sys.argv[1], sys.argv[2], (sys.argv[3] == "1")
def _deep_merge(base, patch):
    out = dict(base)
    for k, v in patch.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out
with open(src_p, "r", encoding="utf-8") as f:
    desired = json.load(f)
existing = {}
if os.path.isfile(dst_p):
    try:
        with open(dst_p, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        if not isinstance(loaded, dict):
            print("invalid_json")
            sys.exit(0)
        existing = loaded
    except Exception:
        print("invalid_json")
        sys.exit(0)
merged = _deep_merge(existing, desired)
if merged == existing:
    print("unchanged")
elif dry:
    print("would_update")
else:
    tmp_p = f"{dst_p}.tmp.{os.getpid()}"
    with open(tmp_p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(merged, f, indent=2)
        f.write("\n")
    os.chmod(tmp_p, 0o644)
    os.replace(tmp_p, dst_p)
    print("updated")
PYMERGE
    )
    if [ "$DOCKER_RES" = "invalid_json" ]; then
        log_warn "/etc/docker/daemon.json contains invalid JSON; refusing to overwrite automatically."
    elif [ "$DOCKER_RES" = "would_update" ]; then
        log_drift "/etc/docker/daemon.json needs update"
    elif [ "$DOCKER_RES" = "updated" ]; then
        systemctl restart docker >/dev/null 2>&1 || log_warn "systemctl restart docker failed"
        log_ok "Docker daemon config updated & restarted (log-driver=local, storage-driver=overlay2)."
    fi
fi

if [ -f /etc/systemd/system/pnet-cluster-health.service ] || [ -f /usr/local/bin/pnet-cluster-health.py ]; then
    if [ "$IS_DRYRUN" -eq 0 ]; then
        systemctl disable --now pnet-cluster-health.service >/dev/null 2>&1 || true
        systemctl unmask pnet-cluster-health.service >/dev/null 2>&1 || true
        rm -f /etc/systemd/system/pnet-cluster-health.service /usr/local/bin/pnet-cluster-health.py
        systemctl daemon-reload >/dev/null 2>&1 || true
        log_ok "Removed optional pnet-cluster-health.service (using native 8.4.x cluster status checks)."
    fi
fi

# Orphan bridge / VXLAN / TAP cleanup (Satellite) & SQLite-verified Master IOL reaper (--master-safe, Decision 2A)
sync_file "$SCRIPT_DIR/scripts/pnet-sat-orphan-cleanup.py" /usr/local/bin/pnet-sat-orphan-cleanup.py 0755
sync_file "$SCRIPT_DIR/services/pnet-sat-orphan-cleanup.service" /etc/systemd/system/pnet-sat-orphan-cleanup.service 0644
SAT_OC_U1=$CHANGED
sync_file "$SCRIPT_DIR/services/pnet-sat-orphan-cleanup.timer" /etc/systemd/system/pnet-sat-orphan-cleanup.timer 0644
SAT_OC_U2=$CHANGED
if [ "$IS_DRYRUN" -eq 0 ]; then
    if [ "$SAT_OC_U1" -eq 1 ] || [ "$SAT_OC_U2" -eq 1 ]; then
        systemctl daemon-reload
    fi
    systemctl unmask pnet-sat-orphan-cleanup.service pnet-sat-orphan-cleanup.timer >/dev/null 2>&1 || true
    systemctl reset-failed pnet-sat-orphan-cleanup.service pnet-sat-orphan-cleanup.timer >/dev/null 2>&1 || true
    systemctl enable --now pnet-sat-orphan-cleanup.timer >/dev/null 2>&1 || log_warn "Failed to enable pnet-sat-orphan-cleanup.timer"
    log_ok "pnet-sat-orphan-cleanup.timer active on ${HOST_ROLE} role (--master-safe / >=120s grace)."
else
    systemctl is-active --quiet pnet-sat-orphan-cleanup.timer 2>/dev/null || log_drift "pnet-sat-orphan-cleanup.timer not active on ${HOST_ROLE}"
fi

# SSH PAM Hygiene: remove any unmanaged hardcoded root password fallback script
if [ -e /usr/local/bin/pnet_auth_fallback.sh ] || { [ -f /etc/pam.d/sshd ] && grep -q 'pnet_auth_fallback' /etc/pam.d/sshd 2>/dev/null; }; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "Unauthorized pnet_auth_fallback.sh / PAM hook still present in sshd auth stack"
    else
        if [ -f /etc/pam.d/sshd ] && grep -q 'pnet_auth_fallback' /etc/pam.d/sshd 2>/dev/null; then
            _pam_tmp="/etc/pam.d/sshd.tmp.$$"
            grep -v 'pnet_auth_fallback' /etc/pam.d/sshd > "$_pam_tmp"
            chmod 0644 "$_pam_tmp"
            mv -f "$_pam_tmp" /etc/pam.d/sshd
        fi
        rm -f /usr/local/bin/pnet_auth_fallback.sh
        log_ok "Removed unauthorized pnet_auth_fallback.sh SSH PAM hook."
    fi
fi

# Cluster rrsync serialization wrapper (prevents LOCK_NB collisions on concurrent Master->Satellite syncs)
sync_file "$SCRIPT_DIR/system/pnet-rrsync" /usr/local/sbin/pnet-rrsync 0755
if [ "$HOST_ROLE" = "satellite" ] && [ -f /root/.ssh/authorized_keys ] && grep -q 'command="/usr/bin/rrsync /opt/unetlab"' /root/.ssh/authorized_keys 2>/dev/null; then
    if [ "$IS_DRYRUN" -eq 1 ]; then
        log_drift "Satellite /root/.ssh/authorized_keys still uses non-blocking /usr/bin/rrsync"
    else
        _ak_tmp="/root/.ssh/authorized_keys.tmp.$$"
        sed 's#command="/usr/bin/rrsync /opt/unetlab"#command="/usr/local/sbin/pnet-rrsync /opt/unetlab"#g' /root/.ssh/authorized_keys > "$_ak_tmp"
        chmod 0600 "$_ak_tmp"
        mv -f "$_ak_tmp" /root/.ssh/authorized_keys
        log_ok "Updated Satellite /root/.ssh/authorized_keys to /usr/local/sbin/pnet-rrsync."
    fi
fi

# ----------------------------------------------------------------------------
# [10/10] Persistent Post-Upgrade Self-Healing (Solution 1)
# ----------------------------------------------------------------------------
log_info "[10/10] Installing Persistent Post-Upgrade Self-Healing (Solution 1)..."

# Solution 1: Sync Azam/Patches -> /usr/local/lib/pnet-azam-patches & wire APT + systemd.path self-heal
SELFHEAL_STAGE="/usr/local/lib/pnet-azam-patches"
SRC_REAL="$(readlink -f "$SCRIPT_DIR" 2>/dev/null || echo "$SCRIPT_DIR")"
DST_REAL="$(readlink -f "$SELFHEAL_STAGE" 2>/dev/null || echo "$SELFHEAL_STAGE")"
if [ "$SRC_REAL" != "$DST_REAL" ] && command -v python3 >/dev/null 2>&1; then
    SYNC_RC=$(python3 - "$SCRIPT_DIR" "$SELFHEAL_STAGE" "$IS_DRYRUN" <<'PYSYNC'
import hashlib, os, shutil, sys
src, dst, dry = sys.argv[1], sys.argv[2], (sys.argv[3] == "1")
skip = lambda n: n == "__pycache__" or n.endswith((".pyc", ".orig", ".tmp")) or ".tmp." in n
def tree_digest(root):
    if not os.path.isdir(root):
        return None
    items = []
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if not skip(d))
        for fn in sorted(f for f in fns if not skip(f)):
            fp = os.path.join(dp, fn)
            rel = os.path.relpath(fp, root)
            h = hashlib.sha256()
            with open(fp, "rb") as f:
                while True:
                    b = f.read(65536)
                    if not b:
                        break
                    h.update(b)
            items.append((rel, h.hexdigest()))
    return items
if tree_digest(src) == tree_digest(dst):
    print("unchanged")
elif dry:
    print("would_update")
else:
    def _ignore(_d, names):
        return [n for n in names if skip(n)]
    tmp_dst = f"{dst}.staging.{os.getpid()}"
    if os.path.exists(tmp_dst):
        shutil.rmtree(tmp_dst, ignore_errors=True)
    shutil.copytree(src, tmp_dst, ignore=_ignore)
    old_dst = f"{dst}.old.{os.getpid()}"
    if os.path.exists(old_dst):
        shutil.rmtree(old_dst, ignore_errors=True)
    if os.path.exists(dst):
        os.replace(dst, old_dst)
    try:
        os.replace(tmp_dst, dst)
    except Exception:
        if os.path.exists(old_dst) and not os.path.exists(dst):
            os.replace(old_dst, dst)
        shutil.rmtree(tmp_dst, ignore_errors=True)
        raise
    if os.path.exists(old_dst):
        shutil.rmtree(old_dst, ignore_errors=True)
    for sub in ("apply-fixes.sh", "apply-optimizations.sh", "overlays/pnet-qemu-wrapper", "overlays/pnet-docker-wrapper", "overlays/pnet-nsenter-wrapper", "overlays/pnet-iol-wrapper", "overlays/createdosdisk.sh", "overlays/createdosdisk_vios.sh", "overlays/iol-cmd.py", "overlays/config_vios.py", "overlays/config_viosl2.py", "overlays/config_asav.py", "overlays/config_vtedge.py", "overlays/config_c8000vcm.py", "overlays/config_csr1000v.py", "overlays/config_cat9kv.py", "scripts/sanitize-labs.py", "scripts/fix-ise-virtio.py", "scripts/compact-overlays.py", "scripts/optimize-templates.py", "scripts/vios_config_normalizer.py", "scripts/pnet-sat-orphan-cleanup.py", "scripts/pnet-ksm-burst.py", "scripts/setup-zram.sh", "system/pnet-azam-selfheal", "system/pnet-post-ovfstartup.sh", "system/pnet-rrsync", "system/99pnetlabclean/module-setup.sh"):
        p = os.path.join(dst, sub)
        if os.path.isfile(p):
            os.chmod(p, 0o755)
    print("updated")
PYSYNC
    )
    if [ "$SYNC_RC" = "would_update" ]; then
        log_drift "$SELFHEAL_STAGE is missing or out of sync with $SCRIPT_DIR"
    elif [ "$SYNC_RC" = "updated" ]; then
        log_ok "Synced Azam/Patches bundle into $SELFHEAL_STAGE."
    fi
fi

sync_file "$SCRIPT_DIR/system/pnet-azam-selfheal" /usr/local/sbin/pnet-azam-selfheal 0755
sync_content /etc/apt/apt.conf.d/99-pnetlab-azam-patches 0644 $'DPkg::Post-Invoke { "if [ -x /usr/local/sbin/pnet-azam-selfheal ]; then /usr/local/sbin/pnet-azam-selfheal --from-apt || true; fi"; };\n'
sync_file "$SCRIPT_DIR/services/pnet-azam-postupgrade.path" /etc/systemd/system/pnet-azam-postupgrade.path 0644
SH_U1=$CHANGED
sync_file "$SCRIPT_DIR/services/pnet-azam-postupgrade.service" /etc/systemd/system/pnet-azam-postupgrade.service 0644
SH_U2=$CHANGED

if [ "$IS_DRYRUN" -eq 0 ]; then
    if [ "$SH_U1" -eq 1 ] || [ "$SH_U2" -eq 1 ]; then
        systemctl daemon-reload
    fi
    systemctl reset-failed pnet-azam-postupgrade.path pnet-azam-postupgrade.service >/dev/null 2>&1 || true
    systemctl enable --now pnet-azam-postupgrade.path >/dev/null 2>&1 || log_warn "Failed enabling pnet-azam-postupgrade.path"
    /usr/local/sbin/pnet-azam-selfheal --write-state || true
    log_ok "Solution 1 self-healing active (.path + APT Post-Invoke + applied.state)."
else
    systemctl is-active --quiet pnet-azam-postupgrade.path 2>/dev/null || log_drift "pnet-azam-postupgrade.path not active"
fi

if [ "$IS_CHECK" -eq 1 ] && [ "$DRIFT_COUNT" -gt 0 ]; then
    echo "[WARN] Optimizations check detected $DRIFT_COUNT drift(s)."
    exit 1
fi
if [ "$FAIL_COUNT" -gt 0 ]; then
    echo "[WARN] Completed with $FAIL_COUNT warning(s)."
    exit 1
fi
log_ok "All OS, hypervisor, and self-healing checks passed cleanly."
exit 0
