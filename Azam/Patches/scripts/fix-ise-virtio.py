#!/usr/bin/env python3
"""
PNET-GO Cisco ISE VirtIO Initramfs & IP-Guard Repair Utility
Ensures every /opt/unetlab/addons/qemu/ise-*/virtioa.qcow2 image:
1. Includes virtio_blk / virtio_scsi / virtio_net / virtio_balloon in /boot/initramfs-*.img
   so QEMU if=virtio boots cleanly instead of hanging at initramfs/Plymouth.
2. Enables guest ext4 discard + fstrim.timer for online UNMAP compaction.
3. Injects [AZAM-FIX] guards into /opt/CSCOcpm/bin/appservercontrol.sh (dynamic LocalAddrValve sync
   on every boot) and ignite-control.sh (recreate ignite container on HOST_IP mismatch), plus installs
   a lightweight Before=ise.service guest guard for fresh unconfigured/upgraded ISE images.
"""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

try:
    import fcntl
except ImportError:
    fcntl = None

ADDON_ROOT = "/opt/unetlab/addons/qemu"
LOCK_FILE = "/run/lock/pnet-ise-initrd.lock"
STAMP_NAME = ".pnet-virtio-initrd"
STAMP_SCHEMA = 3
DESIRED_DRIVERS = ("virtio_pci", "virtio_blk", "virtio_scsi", "virtio_net", "virtio_balloon")
MIN_STABLE_AGE_SEC = 30.0

APPSRV_MARKER = "[AZAM-FIX] Keep admin LocalAddrValve aligned"
APPSRV_ANCHOR = "        $CPM_HOME/bin/iseperms.sh\n"
APPSRV_SNIPPET = (
    APPSRV_ANCHOR
    + "\n        # [AZAM-FIX] Keep admin LocalAddrValve aligned with live eth0 IPv4/IPv6\n"
    + '        if [ -x "$CPM_HOME/bin/configmanagementwebapps.sh" ]; then\n'
    + '            $CPM_HOME/bin/configmanagementwebapps.sh interface "admin" 2>&1 | logger -p local0.info\n'
    + "        fi\n"
)

IGNITE_MARKER = "[AZAM-FIX] Recreate ignite container cleanly"
IGNITE_ANCHOR = "    if ! docker_container_exists $IGNITE_CONTAINER_NAME; then\n"
IGNITE_SNIPPET = (
    "    # [AZAM-FIX] Recreate ignite container cleanly if baked HOST_IP != live eth0 IP\n"
    "    if docker_container_exists $IGNITE_CONTAINER_NAME; then\n"
    "        EXPECTED_IGNITE_IP=$(get_host_ip)\n"
    "        CURRENT_IGNITE_IP=$($DOCKER_BIN inspect -f '{{range .Config.Env}}{{println .}}{{end}}' $IGNITE_CONTAINER_NAME 2>/dev/null | awk -F= '/^HOST_IP=/{print $2}')\n"
    '        if [ -n "$EXPECTED_IGNITE_IP" ] && [ -n "$CURRENT_IGNITE_IP" ] && [ "$EXPECTED_IGNITE_IP" != "$CURRENT_IGNITE_IP" ]; then\n'
    '            log 3 "[AZAM-FIX] Ignite HOST_IP mismatch ($CURRENT_IGNITE_IP != $EXPECTED_IGNITE_IP); recreating container cleanly"\n'
    '            $DOCKER_BIN rm -f $IGNITE_CONTAINER_NAME &>>"$ADE_LOG_FILE"\n'
    "            rm -rf /opt/ignite/data/* /opt/ignite/work/db/* /opt/ignite/work/snapshots/* /opt/ignite/work/diagnostic/*\n"
    "        fi\n"
    "    fi\n\n"
    + IGNITE_ANCHOR
)

GUEST_GUARD_SCRIPT = r"""#!/usr/bin/env python3
import pathlib

APPSRV = pathlib.Path("/opt/CSCOcpm/bin/appservercontrol.sh")
if APPSRV.is_file():
    txt = APPSRV.read_text(encoding="utf-8", errors="ignore")
    marker = "[AZAM-FIX] Keep admin LocalAddrValve aligned"
    anchor = "        $CPM_HOME/bin/iseperms.sh\n"
    if marker not in txt and anchor in txt:
        snippet = (
            anchor
            + "\n        # [AZAM-FIX] Keep admin LocalAddrValve aligned with live eth0 IPv4/IPv6\n"
            + '        if [ -x "$CPM_HOME/bin/configmanagementwebapps.sh" ]; then\n'
            + '            $CPM_HOME/bin/configmanagementwebapps.sh interface "admin" 2>&1 | logger -p local0.info\n'
            + "        fi\n"
        )
        APPSRV.write_text(txt.replace(anchor, snippet, 1), encoding="utf-8")

IGNITE = pathlib.Path("/opt/CSCOcpm/bin/ignite-control.sh")
if IGNITE.is_file():
    txt = IGNITE.read_text(encoding="utf-8", errors="ignore")
    marker = "[AZAM-FIX] Recreate ignite container cleanly"
    anchor = "    if ! docker_container_exists $IGNITE_CONTAINER_NAME; then\n"
    if marker not in txt and anchor in txt:
        snippet = (
            "    # [AZAM-FIX] Recreate ignite container cleanly if baked HOST_IP != live eth0 IP\n"
            "    if docker_container_exists $IGNITE_CONTAINER_NAME; then\n"
            "        EXPECTED_IGNITE_IP=$(get_host_ip)\n"
            "        CURRENT_IGNITE_IP=$($DOCKER_BIN inspect -f '{{range .Config.Env}}{{println .}}{{end}}' $IGNITE_CONTAINER_NAME 2>/dev/null | awk -F= '/^HOST_IP=/{print $2}')\n"
            '        if [ -n "$EXPECTED_IGNITE_IP" ] && [ -n "$CURRENT_IGNITE_IP" ] && [ "$EXPECTED_IGNITE_IP" != "$CURRENT_IGNITE_IP" ]; then\n'
            '            log 3 "[AZAM-FIX] Ignite HOST_IP mismatch ($CURRENT_IGNITE_IP != $EXPECTED_IGNITE_IP); recreating container cleanly"\n'
            '            $DOCKER_BIN rm -f $IGNITE_CONTAINER_NAME &>>"$ADE_LOG_FILE"\n'
            "            rm -rf /opt/ignite/data/* /opt/ignite/work/db/* /opt/ignite/work/snapshots/* /opt/ignite/work/diagnostic/*\n"
            "        fi\n"
            "    fi\n\n"
            + anchor
        )
        IGNITE.write_text(txt.replace(anchor, snippet, 1), encoding="utf-8")
"""

GUEST_GUARD_UNIT = """[Unit]
Description=PNET-GO Cisco ISE LocalAddrValve & Ignite IP Guard
Before=ise.service
After=local-fs.target opt.mount

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/pnet-ise-guard.py
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
"""


def _image_in_use(img_path):
    """Return True if any process currently has img_path open or backed by an active overlay."""
    real_img = os.path.realpath(img_path)
    fuser_bin = shutil.which("fuser")
    if fuser_bin:
        r = subprocess.run([fuser_bin, real_img], capture_output=True)
        if r.returncode == 0:
            return True
    else:
        for fd_link in glob.glob("/proc/[0-9]*/fd/*"):
            try:
                if os.path.realpath(fd_link) == real_img:
                    return True
            except OSError:
                pass
    # Also check running QEMU cmdlines referencing the folder (backing chain reads)
    folder = os.path.basename(os.path.dirname(real_img))
    ps = subprocess.run(["pgrep", "-af", "qemu-system"], capture_output=True, text=True)
    if ps.returncode == 0 and folder and folder in (ps.stdout or ""):
        return True
    return False


def _pick_free_nbd():
    """Find an unused /dev/nbdX in nbd8..nbd15 (fallback nbd0..nbd7)."""
    subprocess.run(["modprobe", "nbd", "max_part=16"], capture_output=True)
    candidates = [f"nbd{i}" for i in range(15, 7, -1)] + [f"nbd{i}" for i in range(7, -1, -1)]
    for name in candidates:
        dev = f"/dev/{name}"
        if not os.path.exists(dev):
            continue
        size_p = f"/sys/block/{name}/size"
        pid_p = f"/sys/block/{name}/pid"
        try:
            with open(size_p, "r") as f:
                sz = int((f.read() or "0").strip())
            if sz == 0 and not os.path.exists(pid_p):
                return dev
        except Exception:
            continue
    return None


def _nbd_connect(nbd, img_path, read_only=True):
    subprocess.run(["qemu-nbd", "--disconnect", nbd], capture_output=True)
    cmd = ["qemu-nbd"]
    if read_only:
        cmd.append("--read-only")
    cmd.extend(["-c", nbd, img_path])
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    time.sleep(1.0)
    subprocess.run(["partprobe", nbd], capture_output=True)
    subprocess.run(["udevadm", "settle", "--timeout=5"], capture_output=True)


def _nbd_disconnect(nbd):
    if nbd:
        subprocess.run(["qemu-nbd", "--disconnect", nbd], capture_output=True)
        subprocess.run(["udevadm", "settle", "--timeout=5"], capture_output=True)


def _list_partitions(nbd):
    base = os.path.basename(nbd)
    parts = []
    for entry in sorted(os.listdir("/dev")):
        if re.match(rf"^{re.escape(base)}p\d+$", entry):
            parts.append(f"/dev/{entry}")
    return parts


def _mount_opts(part, mnt, read_only=True):
    opts = "ro,noload" if read_only else "rw"
    r = subprocess.run(["mount", "-o", opts, part, mnt], capture_output=True, text=True)
    if r.returncode == 0:
        return True
    if read_only:
        # XFS or non-ext4 fallback
        for fb in ("ro,norecovery", "ro"):
            r2 = subprocess.run(["mount", "-o", fb, part, mnt], capture_output=True, text=True)
            if r2.returncode == 0:
                return True
    return False


def _find_boot_and_root(parts, mnt):
    """Identify (boot_part, initrds_rel, root_part, opt_part, opt_prefix) by read-only scan."""
    boot_part = None
    initrds = []
    root_part = None
    opt_part = None
    opt_prefix = ""
    root_uuid = None

    for p in parts:
        if not _mount_opts(p, mnt, read_only=True):
            continue
        try:
            # Check for initramfs images on boot partition (at / or /boot)
            found_imgs = []
            for base_dir in (mnt, os.path.join(mnt, "boot")):
                if os.path.isdir(base_dir):
                    for fn in sorted(os.listdir(base_dir)):
                        if fn.startswith("initramfs-") and fn.endswith(".img") and "kdump" not in fn and "rescue" not in fn:
                            rel = os.path.relpath(os.path.join(base_dir, fn), mnt)
                            found_imgs.append(rel)
            if found_imgs and boot_part is None:
                boot_part = p
                initrds = found_imgs
                # Try parsing root=UUID= from grubenv or grub.cfg
                for grel in ("grub2/grubenv", "grubenv", "grub2/grub.cfg", "grub.cfg"):
                    gp = os.path.join(mnt, grel)
                    if os.path.isfile(gp):
                        m = re.search(r"root=UUID=([0-9a-fA-F-]+)", open(gp, errors="ignore").read())
                        if m:
                            root_uuid = m.group(1)
                            break
            if os.path.isdir(os.path.join(mnt, "lib/modules")) and os.path.isdir(os.path.join(mnt, "etc")):
                if root_uuid:
                    blkid = subprocess.run(["blkid", "-s", "UUID", "-o", "value", p], capture_output=True, text=True)
                    if (blkid.stdout or "").strip() == root_uuid:
                        root_part = p
                elif root_part is None:
                    root_part = p
            if opt_part is None:
                if os.path.isdir(os.path.join(mnt, "CSCOcpm/bin")):
                    opt_part = p
                    opt_prefix = ""
                elif os.path.isdir(os.path.join(mnt, "opt/CSCOcpm/bin")):
                    opt_part = p
                    opt_prefix = "opt"
        finally:
            subprocess.run(["umount", "-l", mnt], capture_output=True)
    return boot_part, initrds, root_part, opt_part, opt_prefix


def _initrd_has_virtio_blk(initrd_path):
    r = subprocess.run(["lsinitrd", initrd_path], capture_output=True, text=True)
    if r.returncode != 0:
        return False
    return bool(re.search(r"virtio_blk\.ko", r.stdout or ""))


def _discover_present_virtio_mods(root_mnt, kver):
    mod_root = os.path.join(root_mnt, "lib/modules", kver)
    if not os.path.isdir(mod_root):
        return []
    present = set()
    for _rr, _, fns in os.walk(mod_root):
        for fn in fns:
            for d in DESIRED_DRIVERS:
                if fn.startswith(f"{d}.ko"):
                    present.add(d)
    return [d for d in DESIRED_DRIVERS if d in present]


def _check_guest_trim_needs(root_mnt):
    """Return (need_timer, need_fstab) for guest online/periodic UNMAP."""
    unit_src = os.path.join(root_mnt, "usr/lib/systemd/system/fstrim.timer")
    timer_link = os.path.join(root_mnt, "etc/systemd/system/timers.target.wants/fstrim.timer")
    need_timer = os.path.isfile(unit_src) and not os.path.lexists(timer_link)

    fstab_p = os.path.join(root_mnt, "etc/fstab")
    need_fstab = False
    if os.path.isfile(fstab_p):
        for ln in open(fstab_p, "r", encoding="utf-8", errors="ignore"):
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            cols = s.split()
            if len(cols) >= 4 and cols[2] == "ext4" and cols[1] in ("/", "/opt", "/tmp", "/storedconfig"):
                opts = [o.strip() for o in cols[3].split(",") if o.strip()]
                if "discard" not in opts:
                    need_fstab = True
                    break
    return need_timer, need_fstab


def _apply_guest_trim_rw(root_mnt):
    """Enable fstrim.timer and ext4 discard mount option inside guest rootfs."""
    unit_src = os.path.join(root_mnt, "usr/lib/systemd/system/fstrim.timer")
    wants_dir = os.path.join(root_mnt, "etc/systemd/system/timers.target.wants")
    timer_link = os.path.join(wants_dir, "fstrim.timer")
    if os.path.isfile(unit_src) and not os.path.lexists(timer_link):
        os.makedirs(wants_dir, exist_ok=True)
        os.symlink("/usr/lib/systemd/system/fstrim.timer", timer_link)

    fstab_p = os.path.join(root_mnt, "etc/fstab")
    if os.path.isfile(fstab_p):
        lines = open(fstab_p, "r", encoding="utf-8", errors="ignore").readlines()
        new_lines = []
        changed = False
        for ln in lines:
            s = ln.strip()
            if not s or s.startswith("#"):
                new_lines.append(ln)
                continue
            cols = s.split()
            if len(cols) >= 4 and cols[2] == "ext4" and cols[1] in ("/", "/opt", "/tmp", "/storedconfig"):
                opts = [o.strip() for o in cols[3].split(",") if o.strip()]
                if "discard" not in opts:
                    opts.append("discard")
                    cols[3] = ",".join(opts)
                    ln = "\t".join(cols) + "\n"
                    changed = True
            new_lines.append(ln)
        if changed:
            tmp_f = f"{fstab_p}.tmp.{os.getpid()}"
            with open(tmp_f, "w", encoding="utf-8", newline="\n") as f:
                f.writelines(new_lines)
            os.chmod(tmp_f, 0o644)
            os.replace(tmp_f, fstab_p)


def _check_ise_script_patch(base_dir, rel_path, marker, anchor):
    p = os.path.join(base_dir, rel_path)
    if not os.path.isfile(p):
        return False, False  # (exists, needs_patch)
    txt = open(p, "r", encoding="utf-8", errors="ignore").read()
    if marker in txt:
        return True, False
    return True, (anchor in txt)


def _patch_ise_script_rw(base_dir, rel_path, marker, anchor, snippet):
    p = os.path.join(base_dir, rel_path)
    if not os.path.isfile(p):
        return False
    txt = open(p, "r", encoding="utf-8", errors="ignore").read()
    if marker in txt or anchor not in txt:
        return False
    tmp = f"{p}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(txt.replace(anchor, snippet, 1))
    st = os.stat(p)
    os.chmod(tmp, st.st_mode & 0o777)
    os.chown(tmp, st.st_uid, st.st_gid)
    os.replace(tmp, p)
    return True


def _check_guest_guard_needs(root_mnt):
    script_p = os.path.join(root_mnt, "usr/local/sbin/pnet-ise-guard.py")
    unit_p = os.path.join(root_mnt, "etc/systemd/system/pnet-ise-guard.service")
    want_p = os.path.join(root_mnt, "etc/systemd/system/multi-user.target.wants/pnet-ise-guard.service")
    if not os.path.isfile(script_p) or not os.path.isfile(unit_p) or not os.path.lexists(want_p):
        return True
    try:
        return (
            open(script_p, "r", encoding="utf-8", errors="ignore").read() != GUEST_GUARD_SCRIPT
            or open(unit_p, "r", encoding="utf-8", errors="ignore").read() != GUEST_GUARD_UNIT
        )
    except Exception:
        return True


def _apply_guest_guard_rw(root_mnt):
    changed = False
    sbin_dir = os.path.join(root_mnt, "usr/local/sbin")
    os.makedirs(sbin_dir, exist_ok=True)
    script_p = os.path.join(sbin_dir, "pnet-ise-guard.py")
    if not os.path.isfile(script_p) or open(script_p, "r", encoding="utf-8", errors="ignore").read() != GUEST_GUARD_SCRIPT:
        with open(script_p, "w", encoding="utf-8", newline="\n") as f:
            f.write(GUEST_GUARD_SCRIPT)
        os.chmod(script_p, 0o755)
        changed = True

    sysd_dir = os.path.join(root_mnt, "etc/systemd/system")
    os.makedirs(sysd_dir, exist_ok=True)
    unit_p = os.path.join(sysd_dir, "pnet-ise-guard.service")
    if not os.path.isfile(unit_p) or open(unit_p, "r", encoding="utf-8", errors="ignore").read() != GUEST_GUARD_UNIT:
        with open(unit_p, "w", encoding="utf-8", newline="\n") as f:
            f.write(GUEST_GUARD_UNIT)
        os.chmod(unit_p, 0o644)
        changed = True

    wants_dir = os.path.join(sysd_dir, "multi-user.target.wants")
    os.makedirs(wants_dir, exist_ok=True)
    want_p = os.path.join(wants_dir, "pnet-ise-guard.service")
    if not os.path.lexists(want_p):
        os.symlink("/etc/systemd/system/pnet-ise-guard.service", want_p)
        changed = True
    return changed


def _read_stamp(stamp_path):
    if not os.path.isfile(stamp_path):
        return None
    try:
        with open(stamp_path, "r") as f:
            return json.load(f)
    except Exception:
        return None


def _write_stamp(stamp_path, img_path, kvers):
    st = os.stat(img_path)
    tmp = f"{stamp_path}.tmp.{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump({
            "schema": STAMP_SCHEMA,
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "kvers": sorted(kvers),
        }, f)
    os.chmod(tmp, 0o644)
    os.replace(tmp, stamp_path)


def process_image(img_path, check_only=False, force=False, quiet=False):
    img_dir = os.path.dirname(img_path)
    stamp_path = os.path.join(img_dir, STAMP_NAME)
    st = os.stat(img_path)

    if not force:
        stamp = _read_stamp(stamp_path)
        if stamp and stamp.get("schema") == STAMP_SCHEMA and stamp.get("size") == st.st_size and stamp.get("mtime_ns") == st.st_mtime_ns:
            if not quiet:
                print(f"[OK] {img_path}: verified virtio initramfs & discard stamp matches.")
            return True, "stamped"

    if not check_only and not force and (time.time() - st.st_mtime) < MIN_STABLE_AGE_SEC:
        if not quiet:
            print(f"[*] Skipping recently modified image (<30s): {img_path}")
        return True, "recent-skip"

    if not check_only and _image_in_use(img_path):
        if not quiet:
            print(f"[*] Skipping active ISE image in use: {img_path}")
        return True, "in-use-skip"

    nbd = _pick_free_nbd()
    if not nbd:
        print(f"[!] No free /dev/nbd device available for {img_path}", file=sys.stderr)
        return False, "no-nbd"

    mnt = tempfile.mkdtemp(prefix="pnet_ise_fix_")
    try:
        _nbd_connect(nbd, img_path, read_only=True)
        parts = _list_partitions(nbd)
        boot_part, initrds_rel, root_part, opt_part, opt_prefix = _find_boot_and_root(parts, mnt)
        if not boot_part or not initrds_rel or not root_part:
            print(f"[!] Could not locate boot/root/initramfs in {img_path} (boot={boot_part}, root={root_part})", file=sys.stderr)
            return False, "layout-unknown"

        missing = []
        all_kvers = []
        if not _mount_opts(boot_part, mnt, read_only=True):
            print(f"[!] Failed read-only mount of {boot_part}", file=sys.stderr)
            return False, "mount-ro-fail"
        try:
            for rel in initrds_rel:
                bn = os.path.basename(rel)
                kver = bn[len("initramfs-"):-len(".img")]
                all_kvers.append(kver)
                if not _initrd_has_virtio_blk(os.path.join(mnt, rel)):
                    missing.append((rel, kver))
        finally:
            subprocess.run(["umount", "-l", mnt], capture_output=True)

        # Check rootfs for virtio_blk modules, guest discard/fstrim.timer, and guest boot IP-guard
        if not _mount_opts(root_part, mnt, read_only=True):
            return False, "root-ro-fail"
        kver_mods = {}
        try:
            for rel, kver in missing:
                mods = _discover_present_virtio_mods(mnt, kver)
                if "virtio_blk" in mods:
                    kver_mods[kver] = (rel, mods)
            need_timer, need_fstab = _check_guest_trim_needs(mnt)
            need_guest_guard = _check_guest_guard_needs(mnt)
        finally:
            subprocess.run(["umount", "-l", mnt], capture_output=True)

        # Check /opt/CSCOcpm/bin scripts (direct on opt_part or inside root_part/opt)
        need_appsrv = False
        need_ignite = False
        appsrv_present = False
        if opt_part:
            if not _mount_opts(opt_part, mnt, read_only=True):
                return False, "opt-ro-fail"
            try:
                opt_base = os.path.join(mnt, opt_prefix) if opt_prefix else mnt
                appsrv_present, need_appsrv = _check_ise_script_patch(
                    opt_base, "CSCOcpm/bin/appservercontrol.sh", APPSRV_MARKER, APPSRV_ANCHOR
                )
                _, need_ignite = _check_ise_script_patch(
                    opt_base, "CSCOcpm/bin/ignite-control.sh", IGNITE_MARKER, IGNITE_ANCHOR
                )
            finally:
                subprocess.run(["umount", "-l", mnt], capture_output=True)

        # Already-patched images with both [AZAM-FIX] markers intact need no RW remount unless unconfigured (no appservercontrol.sh)
        effective_need_guard = need_guest_guard and ((not appsrv_present) or need_appsrv or need_ignite)
        if not missing and not need_timer and not need_fstab and not need_appsrv and not need_ignite and not effective_need_guard:
            if not check_only:
                _write_stamp(stamp_path, img_path, all_kvers)
            if not quiet:
                print(f"[OK] {img_path}: virtio_blk + guest discard + LocalAddrValve/Ignite guards verified ({', '.join(all_kvers)}).")
            return True, "already-ok"

        if check_only:
            reasons = []
            if missing:
                reasons.append(f"missing virtio_blk for {', '.join(k for _, k in missing)}")
            if need_timer or need_fstab:
                reasons.append("guest discard/fstrim.timer disabled")
            if need_appsrv or need_ignite or effective_need_guard:
                reasons.append("missing ISE LocalAddrValve/Ignite IP-guard")
            print(f"[DRIFT] {img_path}: {'; '.join(reasons)}")
            return False, "drift"

        if missing and not kver_mods:
            print(f"[!] {img_path}: virtio_blk module not found in /lib/modules; skipping initramfs rebuild", file=sys.stderr)
            if not need_timer and not need_fstab and not need_appsrv and not need_ignite and not effective_need_guard:
                return True, "no-virtio-module"

        # Reconnect read-write and apply repairs cleanly
        _nbd_disconnect(nbd)
        _nbd_connect(nbd, img_path, read_only=False)

        mounted_extra = []
        if not _mount_opts(root_part, mnt, read_only=False):
            return False, "root-rw-fail"
        try:
            if need_timer or need_fstab:
                _apply_guest_trim_rw(mnt)
                print(f"[+] Enabled guest ext4 discard + fstrim.timer inside {img_path}.")

            if effective_need_guard or need_appsrv or need_ignite:
                if _apply_guest_guard_rw(mnt):
                    print(f"[+] Installed ISE boot IP-guard service inside {img_path}.")

            if opt_part and (need_appsrv or need_ignite):
                if opt_part == root_part:
                    opt_base = os.path.join(mnt, opt_prefix) if opt_prefix else mnt
                else:
                    opt_mnt = os.path.join(mnt, "opt")
                    os.makedirs(opt_mnt, exist_ok=True)
                    if not _mount_opts(opt_part, opt_mnt, read_only=False):
                        return False, "opt-rw-fail"
                    mounted_extra.append(opt_mnt)
                    opt_base = os.path.join(opt_mnt, opt_prefix) if opt_prefix else opt_mnt
                if need_appsrv and _patch_ise_script_rw(opt_base, "CSCOcpm/bin/appservercontrol.sh", APPSRV_MARKER, APPSRV_ANCHOR, APPSRV_SNIPPET):
                    print(f"[+] Patched appservercontrol.sh with LocalAddrValve boot sync in {img_path}.")
                if need_ignite and _patch_ise_script_rw(opt_base, "CSCOcpm/bin/ignite-control.sh", IGNITE_MARKER, IGNITE_ANCHOR, IGNITE_SNIPPET):
                    print(f"[+] Patched ignite-control.sh with HOST_IP mismatch guard in {img_path}.")

            boot_is_separate = (boot_part != root_part)
            if kver_mods:
                if boot_is_separate:
                    boot_mnt = os.path.join(mnt, "boot")
                    os.makedirs(boot_mnt, exist_ok=True)
                    if not _mount_opts(boot_part, boot_mnt, read_only=False):
                        return False, "boot-rw-fail"
                    mounted_extra.append(boot_mnt)

                for d in ("dev", "proc", "sys"):
                    dp = os.path.join(mnt, d)
                    subprocess.run(["mount", "--bind", f"/{d}", dp], check=True)
                    mounted_extra.append(dp)

                for kver, (rel, mods) in kver_mods.items():
                    if boot_is_separate and not rel.startswith("boot/"):
                        img_inside = os.path.join(mnt, "boot", rel)
                    else:
                        img_inside = os.path.join(mnt, rel)
                    bak_inside = os.path.join(os.path.dirname(img_inside), f".{os.path.basename(img_inside)}.pre-virtio.bak")
                    if not os.path.exists(bak_inside):
                        subprocess.run(["cp", "-p", img_inside, bak_inside], check=True)

                    print(f"[*] Rebuilding ISE initramfs in {img_path} (kver={kver}, drivers={' '.join(mods)})...")
                    try:
                        r = subprocess.run(
                            [
                                "chroot", mnt, "dracut", "--force",
                                "--kver", kver,
                                "--no-hostonly",
                                "--add-drivers", " ".join(mods),
                            ],
                            capture_output=True, text=True, timeout=180,
                        )
                    except subprocess.TimeoutExpired:
                        print(f"[!] dracut timed out for {img_path} ({kver}); restoring backup", file=sys.stderr)
                        if os.path.exists(bak_inside):
                            subprocess.run(["cp", "-pf", bak_inside, img_inside], check=False)
                        return False, "dracut-timeout"
                    if r.returncode != 0:
                        print(f"[!] dracut failed for {img_path} ({kver}): {r.stderr.strip()}; restoring backup", file=sys.stderr)
                        if os.path.exists(bak_inside):
                            subprocess.run(["cp", "-pf", bak_inside, img_inside], check=False)
                        return False, "dracut-fail"
                    if not _initrd_has_virtio_blk(img_inside):
                        print(f"[!] Rebuilt {img_inside} still lacks virtio_blk; restoring backup!", file=sys.stderr)
                        if os.path.exists(bak_inside):
                            subprocess.run(["cp", "-pf", bak_inside, img_inside], check=False)
                        return False, "verify-fail"
                    print(f"[+] Successfully injected virtio_blk into {img_path} ({kver}).")
            subprocess.run(["sync"], check=False)
            initrd_complete = (not missing) or (set(k for _, k in missing) == set(kver_mods.keys()))
        finally:
            umount_ok = True
            for mp in reversed(mounted_extra):
                u_r = subprocess.run(["umount", mp], capture_output=True)
                if u_r.returncode != 0:
                    umount_ok = False
                    subprocess.run(["umount", "-l", mp], capture_output=True)
            u_m = subprocess.run(["umount", mnt], capture_output=True)
            if u_m.returncode != 0:
                umount_ok = False
                subprocess.run(["umount", "-l", mnt], capture_output=True)

        if not umount_ok:
            print(f"[!] Clean umount failed on {img_path}; skipping stamp update and immediate disconnect safety.", file=sys.stderr)
            return False, "umount-busy"
        _nbd_disconnect(nbd)
        nbd = None
        if initrd_complete:
            _write_stamp(stamp_path, img_path, all_kvers)
        return True, "fixed" if initrd_complete else "partial-no-virtio-module"
    finally:
        _nbd_disconnect(nbd)
        if os.path.isdir(mnt):
            try:
                os.rmdir(mnt)
            except OSError:
                pass


def main():
    parser = argparse.ArgumentParser(description="Inspect and repair Cisco ISE virtioa.qcow2 initramfs drivers.")
    parser.add_argument("--check", action="store_true", help="Read-only drift check (exit 1 if repair needed).")
    parser.add_argument("--force", action="store_true", help="Ignore stamp cache and inspect image directly.")
    parser.add_argument("--quiet", action="store_true", help="Suppress routine [OK] output.")
    parser.add_argument("--image", default=None, help="Inspect/repair a single specific virtioa.qcow2 path.")
    args = parser.parse_args()

    if args.image:
        imgs = [args.image] if os.path.isfile(args.image) else []
    else:
        if not os.path.isdir(ADDON_ROOT):
            return 0
        imgs = sorted(glob.glob(os.path.join(ADDON_ROOT, "ise-*", "virtioa.qcow2")))
    if not imgs:
        return 0

    os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
    lock_fd = open(LOCK_FILE, "w")
    try:
        if fcntl is not None:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
        all_ok = True
        for img in imgs:
            ok, _ = process_image(img, check_only=args.check, force=args.force, quiet=args.quiet)
            if not ok:
                all_ok = False
        return 0 if all_ok else 1
    finally:
        if fcntl is not None:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        lock_fd.close()


if __name__ == "__main__":
    sys.exit(main())
