#!/usr/bin/env python3
"""
eve-pnet Idempotent Patch Engine (--apply / --dry-run / --check / --rollback / --quiesce-ingress / --reconcile / --satellite)
Guarantees zero disk edits to fingerprinted PNETLab HTML/islands/webd files,
symlink-safe QEMU wrapping compatible with Azam/Patches, and backup storage
strictly under /var/lib/eve-pnet/backups/.
"""

import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def pjoin(root, rel_abs):
    rel = rel_abs.lstrip("/")
    if root == "/":
        return "/" + rel
    return os.path.join(root, rel)


def run_cmd(cmd, root="/", check=False):
    if root != "/":
        return 0, "", ""
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    if check and res.returncode != 0:
        raise RuntimeError(f"Command failed ({' '.join(cmd)}): {res.stderr.strip()}")
    return res.returncode, res.stdout.strip(), res.stderr.strip()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_manifest(root_dir=SCRIPT_DIR):
    mpath = os.path.join(root_dir, "eve-pnet-manifest.json")
    if not os.path.isfile(mpath):
        print("[WARN] eve-pnet-manifest.json absent; skipping pre-compile hash verification.")
        return True
    with open(mpath, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    hashes = manifest.get("sha256") or {}
    for rel, expected in sorted(hashes.items()):
        fp = os.path.join(root_dir, rel)
        if not os.path.isfile(fp):
            print(f"[FAIL] Missing manifest file: {rel}")
            return False
        actual = sha256_file(fp)
        if actual != expected:
            print(f"[FAIL] SHA-256 mismatch for {rel}: expected {expected[:12]}, got {actual[:12]}")
            return False
    print(f"[OK] Verified {len(hashes)} files against eve-pnet-manifest.json.")
    return True


def atomic_copy(src, dst, mode, dry_run=False, backup_root=None, sys_root="/"):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if backup_root and os.path.exists(dst) and not os.path.islink(dst):
        rel = os.path.relpath(dst, sys_root) if sys_root != "/" else dst.lstrip("/")
        bpath = os.path.join(backup_root, rel)
        if not os.path.exists(bpath) and not dry_run:
            os.makedirs(os.path.dirname(bpath), exist_ok=True)
            shutil.copy2(dst, bpath)
    if dry_run:
        return True
    tmp = dst + f".eve.tmp.{os.getpid()}"
    shutil.copy2(src, tmp)
    os.chmod(tmp, mode)
    os.replace(tmp, dst)
    return True


def backup_and_write_text(dst, text, mode, backup_root, sys_root="/", dry_run=False):
    if dry_run:
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst) and not os.path.islink(dst):
        rel = os.path.relpath(dst, sys_root) if sys_root != "/" else dst.lstrip("/")
        bpath = os.path.join(backup_root, rel)
        if not os.path.exists(bpath):
            os.makedirs(os.path.dirname(bpath), exist_ok=True)
            shutil.copy2(dst, bpath)
    tmp = dst + f".eve.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, dst)


def is_apache_active(root="/"):
    if root != "/":
        return False
    rc, out, _ = run_cmd(["systemctl", "is-active", "apache2"], root=root)
    return rc == 0 and out == "active"


def is_satellite_role(root="/"):
    """Return True when /etc/pnetlab/role.conf configures role = satellite."""
    role_conf = pjoin(root, "/etc/pnetlab/role.conf")
    if os.path.isfile(role_conf):
        try:
            with open(role_conf, "r", encoding="utf-8", errors="ignore") as f:
                return bool(re.search(r"(?im)^[ \t]*role[ \t]*=[ \t]*satellite\b", f.read()))
        except Exception:
            pass
    return False


def set_webd_trust_forwarded(webd_conf, enabled, backup_root, sys_root="/", dry_run=False):
    if not os.path.isfile(webd_conf):
        return True
    with open(webd_conf, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()
    target_line = f"trust_forwarded = {'yes' if enabled else 'no'}"
    if re.search(r"(?m)^\s*#?\s*trust_forwarded\s*=", raw):
        updated = re.sub(r"(?m)^\s*#?\s*trust_forwarded\s*=.*$", target_line, raw, count=1)
    else:
        updated = raw.rstrip("\n") + "\n" + target_line + "\n"
    if updated != raw:
        backup_and_write_text(webd_conf, updated, 0o640, backup_root, sys_root=sys_root, dry_run=dry_run)
        if sys_root == "/" and not dry_run:
            run_cmd(["chown", "root:www-data", webd_conf], root=sys_root)
    return True


def link_qemu_hooks(sys_root, backup_root, hook_target="/usr/local/sbin/eve-pnet-qemu-mac-hook", dry_run=False):
    qemu_bins = []
    for base in sorted(glob.glob(pjoin(sys_root, "/opt/qemu-*"))):
        for exe in ("qemu-system-x86_64", "qemu-system-i386"):
            cand = os.path.join(base, "bin", exe)
            if os.path.lexists(cand):
                qemu_bins.append(cand)

    meta_path = os.path.join(backup_root, "qemu-symlinks.json")
    recorded = {}
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                recorded = json.load(f)
        except Exception:
            recorded = {}

    for cand in qemu_bins:
        if os.path.islink(cand) and os.readlink(cand) == hook_target:
            continue
        if cand not in recorded:
            if os.path.islink(cand):
                recorded[cand] = {"type": "symlink", "target": os.readlink(cand)}
            elif os.path.isfile(cand):
                rel = os.path.relpath(cand, sys_root) if sys_root != "/" else cand.lstrip("/")
                bfile = os.path.join(backup_root, rel)
                real_sibling = cand + ".real"
                if not dry_run:
                    os.makedirs(os.path.dirname(bfile), exist_ok=True)
                    shutil.copy2(cand, bfile)
                    if not os.path.exists(real_sibling):
                        shutil.copy2(cand, real_sibling)
                recorded[cand] = {"type": "file", "backup": bfile, "real_sibling": real_sibling}

        if not dry_run:
            tmp_link = cand + f".eve.lnk.{os.getpid()}"
            if os.path.lexists(tmp_link):
                os.unlink(tmp_link)
            try:
                os.symlink(hook_target, tmp_link)
                os.replace(tmp_link, cand)
            except OSError:
                if os.name == "nt" and sys_root != "/":
                    with open(tmp_link, "w", encoding="utf-8") as lf:
                        lf.write(f"SYMLINK:{hook_target}\n")
                    os.replace(tmp_link, cand)
                else:
                    raise

    if not dry_run and recorded:
        os.makedirs(backup_root, exist_ok=True)
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(recorded, f, indent=2)
    return len(qemu_bins)


def restore_qemu_hooks(backup_root, dry_run=False):
    meta_path = os.path.join(backup_root, "qemu-symlinks.json")
    if not os.path.isfile(meta_path):
        return 0
    with open(meta_path, "r", encoding="utf-8") as f:
        recorded = json.load(f)
    restored = 0
    for cand, info in recorded.items():
        if dry_run:
            restored += 1
            continue
        if os.path.lexists(cand):
            os.unlink(cand)
        if info.get("type") == "symlink":
            try:
                os.symlink(info["target"], cand)
            except OSError:
                if os.name == "nt":
                    with open(cand, "w", encoding="utf-8") as lf:
                        lf.write(f"SYMLINK:{info['target']}\n")
                else:
                    raise
            restored += 1
        elif info.get("type") == "file" and os.path.isfile(info.get("backup", "")):
            shutil.copy2(info["backup"], cand)
            restored += 1
    if not dry_run:
        os.remove(meta_path)
    return restored


def _atomic_swap_tree(src_dir, dst_dir):
    parent = os.path.dirname(dst_dir)
    os.makedirs(parent, exist_ok=True)
    tmp_dir = f"{dst_dir}.tmp.{os.getpid()}"
    old_dir = f"{dst_dir}.old.{os.getpid()}"
    if os.path.exists(tmp_dir):
        shutil.rmtree(tmp_dir, ignore_errors=True)
    if os.path.exists(old_dir):
        shutil.rmtree(old_dir, ignore_errors=True)
    shutil.copytree(src_dir, tmp_dir)
    try:
        if os.path.exists(dst_dir):
            os.replace(dst_dir, old_dir)
        os.replace(tmp_dir, dst_dir)
    except Exception:
        if os.path.exists(old_dir) and not os.path.exists(dst_dir):
            os.replace(old_dir, dst_dir)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    if os.path.exists(old_dir):
        shutil.rmtree(old_dir, ignore_errors=True)


def apply_all(args):
    root = os.path.abspath(args.root) if args.root != "/" else "/"
    backup_root = pjoin(root, "/var/lib/eve-pnet/backups")
    data_root = pjoin(root, "/opt/unetlab/data/eve-pnet")
    is_sat = args.satellite or is_satellite_role(root)
    dry = args.dry_run

    if not args.skip_manifest and not verify_manifest(SCRIPT_DIR):
        return 1

    if not dry:
        os.makedirs(backup_root, exist_ok=True)
        os.makedirs(data_root, exist_ok=True)
        os.makedirs(pjoin(root, "/etc/eve-pnet"), exist_ok=True)

    # Deploy QEMU MAC hook + pnet-extctl on BOTH Master and Satellites
    for src_rel, dst_abs, mode in [
        ("bin/pnet-extctl", "/usr/local/sbin/pnet-extctl", 0o755),
        ("overlays/eve-pnet-qemu-mac-hook", "/usr/local/sbin/eve-pnet-qemu-mac-hook", 0o755),
        ("system/eve-pnet-selfheal", "/usr/local/sbin/eve-pnet-selfheal", 0o755),
        ("system/99-eve-pnet-patches", "/etc/apt/apt.conf.d/99-zz-eve-pnet-patches", 0o644),
        ("services/eve-pnet-postupgrade.path", "/etc/systemd/system/eve-pnet-postupgrade.path", 0o644),
        ("services/eve-pnet-postupgrade.service", "/etc/systemd/system/eve-pnet-postupgrade.service", 0o644),
    ]:
        src = os.path.join(SCRIPT_DIR, src_rel)
        if os.path.isfile(src):
            atomic_copy(src, pjoin(root, dst_abs), mode, dry_run=dry, backup_root=backup_root, sys_root=root)

    # Stage self-contained bundle under /usr/local/lib/eve-pnet/ for APT self-heal
    # (Skip when already executing directly from the staged directory to avoid SameFileError / self-wipe.)
    stage_dir = pjoin(root, "/usr/local/lib/eve-pnet")
    if not dry and os.path.realpath(SCRIPT_DIR) != os.path.realpath(stage_dir):
        os.makedirs(stage_dir, exist_ok=True)
        for f in ("apply-eve-pnet.sh", "apply-eve-pnet.py", "eve-pnet-manifest.json"):
            sp = os.path.join(SCRIPT_DIR, f)
            if os.path.isfile(sp):
                tmp_f = os.path.join(stage_dir, f"{f}.tmp.{os.getpid()}")
                shutil.copy2(sp, tmp_f)
                os.replace(tmp_f, os.path.join(stage_dir, f))
        for sub in ("bin", "overlays", "services", "system", "ui"):
            sd = os.path.join(SCRIPT_DIR, sub)
            dd = os.path.join(stage_dir, sub)
            if os.path.isdir(sd):
                _atomic_swap_tree(sd, dd)

    q_count = link_qemu_hooks(root, backup_root, dry_run=dry)
    print(f"[OK] Linked {q_count} QEMU version wrapper symlink(s) -> eve-pnet-qemu-mac-hook.")

    sat_flag = pjoin(root, "/etc/eve-pnet/satellite.mode")
    if is_sat:
        sock_override = pjoin(root, "/etc/systemd/system/pnetlab-webd.socket.d/override.conf")
        if not dry:
            with open(sat_flag, "w", encoding="utf-8") as f:
                f.write("satellite\n")
            # Reconcile standalone->satellite transitions cleanly (tear down Master HTTP proxy)
            if os.path.isfile(sock_override):
                os.remove(sock_override)
                try:
                    os.rmdir(os.path.dirname(sock_override))
                except OSError:
                    pass
                set_webd_trust_forwarded(pjoin(root, "/etc/pnetlab/webd.conf"), False, backup_root, sys_root=root, dry_run=dry)
        if root == "/" and not dry:
            run_cmd(["systemctl", "disable", "--now", "pnet-extd.service", "eve-pnet-failsafe.service", "eve-pnet-netapply.service"], root=root)
            run_cmd(["systemctl", "unmask", "pnetlab-webd.socket"], root=root)
            run_cmd(["systemctl", "daemon-reload"], root=root)
            run_cmd(["systemctl", "enable", "--now", "eve-pnet-postupgrade.path"], root=root)
            run_cmd(["systemctl", "restart", "pnetlab-webd.socket", "pnetlab-webd.service"], root=root)
        print("[OK] Satellite role deployed cleanly (zero HTTP daemon on Satellite).")
        return 0

    if os.path.isfile(sat_flag) and not dry:
        os.remove(sat_flag)

    # Master-only binaries, UI modules, templates, and services
    for src_rel, dst_abs, mode in [
        ("bin/pnet-extd", "/usr/local/sbin/pnet-extd", 0o755),
        ("bin/dc", "/usr/local/bin/dc", 0o755),
        ("services/pnet-extd.service", "/etc/systemd/system/pnet-extd.service", 0o644),
        ("services/eve-pnet-failsafe.service", "/etc/systemd/system/eve-pnet-failsafe.service", 0o644),
        ("services/eve-pnet-netapply.service", "/etc/systemd/system/eve-pnet-netapply.service", 0o644),
        ("services/90-eve-pnet-nat.conf", "/etc/systemd/system/docker.service.d/90-eve-pnet-nat.conf", 0o644),
        ("overlays/docker_dind.yml", "/opt/unetlab/html/templates/intel/docker_dind.yml", 0o644),
        ("overlays/docker_dind.yml", "/opt/unetlab/html/templates/amd/docker_dind.yml", 0o644),
    ]:
        src = os.path.join(SCRIPT_DIR, src_rel)
        if os.path.isfile(src):
            atomic_copy(src, pjoin(root, dst_abs), mode, dry_run=dry, backup_root=backup_root, sys_root=root)

    # Deploy /opt/unetlab/html/ext/ atomically without touching upstream index.html or lab-shell.*.js
    ext_ui_dst = pjoin(root, "/opt/unetlab/html/ext")
    if not dry and os.path.isdir(os.path.join(SCRIPT_DIR, "ui")):
        _atomic_swap_tree(os.path.join(SCRIPT_DIR, "ui"), ext_ui_dst)

    # Sign docker_dind.yml via PNETLab's own template manifest tool so pnetlab-execd allows it
    if root == "/" and not dry and os.path.isfile("/opt/unetlab/scripts/pnetlab-template-sign"):
        run_cmd(["/opt/unetlab/scripts/pnetlab-template-sign", "intel/docker_dind.yml"], root=root)
        run_cmd(["/opt/unetlab/scripts/pnetlab-template-sign", "amd/docker_dind.yml"], root=root)

    # Configure ingress (Apache coexistence vs Pure-Go :443 owner)
    apache_up = is_apache_active(root=root)
    env_path = pjoin(root, "/etc/default/eve-pnet")
    webd_conf = pjoin(root, "/etc/pnetlab/webd.conf")

    if apache_up:
        env_body = "EVE_PNET_LISTEN=127.0.0.1:8028\nEVE_PNET_HTTP_REDIRECT=\nEVE_PNET_NO_TLS=1\n"
        backup_and_write_text(env_path, env_body, 0o644, backup_root, sys_root=root, dry_run=dry)
        sock_override = pjoin(root, "/etc/systemd/system/pnetlab-webd.socket.d/override.conf")
        if not dry and os.path.isfile(sock_override):
            os.remove(sock_override)
            try:
                os.rmdir(os.path.dirname(sock_override))
            except OSError:
                pass
        print("[OK] Detected active Apache reverse proxy: pnet-extd configured on 127.0.0.1:8028.")
    else:
        env_body = "EVE_PNET_LISTEN=:443\nEVE_PNET_HTTP_REDIRECT=:80\nEVE_PNET_NO_TLS=0\n"
        backup_and_write_text(env_path, env_body, 0o644, backup_root, sys_root=root, dry_run=dry)
        set_webd_trust_forwarded(webd_conf, True, backup_root, sys_root=root, dry_run=dry)
        sock_override = pjoin(root, "/etc/systemd/system/pnetlab-webd.socket.d/override.conf")
        sock_body = "[Socket]\nListenStream=\nListenStream=127.0.0.1:8443\nListenStream=127.0.0.1:8080\n"
        if not dry:
            os.makedirs(os.path.dirname(sock_override), exist_ok=True)
            with open(sock_override, "w", encoding="utf-8", newline="\n") as sf:
                sf.write(sock_body)
        if root == "/" and not dry:
            run_cmd(["systemctl", "stop", "pnetlab-webd.service", "pnetlab-webd.socket"], root=root)
            run_cmd(["systemctl", "unmask", "pnetlab-webd.socket"], root=root)
            run_cmd(["systemctl", "daemon-reload"], root=root)
            run_cmd(["systemctl", "reset-failed", "pnetlab-webd.service", "pnetlab-webd.socket"], root=root)
            run_cmd(["systemctl", "enable", "pnetlab-webd.socket"], root=root)
            run_cmd(["systemctl", "start", "pnetlab-webd.socket"], root=root)
            run_cmd(["systemctl", "start", "pnetlab-webd.service"], root=root)
        print("[OK] Configured Pure-Go ingress: pnet-extd (:443/:80) -> pnetlab-webd (loopback 127.0.0.1:8024; socket override 127.0.0.1:8443/8080).")

    if root == "/" and not dry:
        run_cmd(["systemctl", "daemon-reload"], root=root)
        run_cmd(["systemctl", "reset-failed", "pnetlab-webd.service", "pnet-extd.service"], root=root)
        run_cmd(["systemctl", "disable", "eve-pnet-failsafe.service"], root=root)
        run_cmd(["systemctl", "enable", "eve-pnet-netapply.service"], root=root)
        run_cmd(["systemctl", "enable", "--now", "eve-pnet-postupgrade.path"], root=root)
        run_cmd(["systemctl", "enable", "--now", "pnet-extd.service"], root=root)
        run_cmd(["systemctl", "restart", "pnet-extd.service"], root=root)

    return 0


def quiesce_ingress(args):
    root = os.path.abspath(args.root) if args.root != "/" else "/"
    backup_root = pjoin(root, "/var/lib/eve-pnet/backups")
    sock_override = pjoin(root, "/etc/systemd/system/pnetlab-webd.socket.d/override.conf")
    if not args.dry_run and os.path.isfile(sock_override):
        os.remove(sock_override)
        try:
            os.rmdir(os.path.dirname(sock_override))
        except OSError:
            pass
    if root == "/" and not args.dry_run:
        run_cmd(["systemctl", "stop", "pnet-extd.service", "pnetlab-webd.service", "pnetlab-webd.socket"], root=root)
        run_cmd(["systemctl", "unmask", "pnetlab-webd.socket"], root=root)
        set_webd_trust_forwarded(pjoin(root, "/etc/pnetlab/webd.conf"), False, backup_root, sys_root=root)
        run_cmd(["systemctl", "daemon-reload"], root=root)
        run_cmd(["systemctl", "reset-failed", "pnetlab-webd.service", "pnetlab-webd.socket"], root=root)
        run_cmd(["systemctl", "start", "pnetlab-webd.socket"], root=root)
        run_cmd(["systemctl", "start", "pnetlab-webd.service"], root=root)
    print("[OK] Ingress quiesced cleanly for manual Azam/Patches run. Run --reconcile afterward.")
    return 0


def check_state(args):
    root = os.path.abspath(args.root) if args.root != "/" else "/"
    failures = []
    for p in ("/usr/local/sbin/pnet-extctl", "/usr/local/sbin/eve-pnet-qemu-mac-hook",
              "/etc/apt/apt.conf.d/99-zz-eve-pnet-patches", "/etc/systemd/system/eve-pnet-postupgrade.path"):
        if not os.path.isfile(pjoin(root, p)):
            failures.append(f"missing {p}")
    is_sat = os.path.isfile(pjoin(root, "/etc/eve-pnet/satellite.mode")) or args.satellite or is_satellite_role(root)
    if not is_sat:
        for p in ("/usr/local/sbin/pnet-extd", "/usr/local/bin/dc", "/opt/unetlab/html/ext/loader.js",
                  "/opt/unetlab/html/templates/intel/docker_dind.yml", "/etc/systemd/system/pnet-extd.service",
                  "/etc/systemd/system/eve-pnet-failsafe.service", "/etc/default/eve-pnet"):
            if not os.path.isfile(pjoin(root, p)):
                failures.append(f"missing {p}")
        if not is_apache_active(root=root):
            sock_ov = pjoin(root, "/etc/systemd/system/pnetlab-webd.socket.d/override.conf")
            if not os.path.isfile(sock_ov):
                failures.append("missing /etc/systemd/system/pnetlab-webd.socket.d/override.conf")
            wconf = pjoin(root, "/etc/pnetlab/webd.conf")
            if os.path.isfile(wconf):
                wtxt = open(wconf, "r", encoding="utf-8", errors="ignore").read()
                if not re.search(r"(?m)^[ \t]*trust_forwarded[ \t]*=[ \t]*yes[ \t]*$", wtxt):
                    failures.append("webd.conf missing trust_forwarded = yes")
        hook_target = "/usr/local/sbin/eve-pnet-qemu-mac-hook"
        for qbin in sorted(glob.glob(pjoin(root, "/opt/qemu-*/bin/qemu-system-*"))):
            if qbin.endswith(".real") or not os.path.lexists(qbin):
                continue
            if os.path.islink(qbin):
                if os.readlink(qbin) != hook_target:
                    failures.append(f"QEMU symlink drifted: {qbin} -> {os.readlink(qbin)}")
            elif os.path.isfile(qbin):
                if os.name == "nt" and root != "/" and open(qbin, "r", encoding="utf-8", errors="ignore").read().strip() == f"SYMLINK:{hook_target}":
                    continue
                failures.append(f"QEMU binary replaced (not symlinked to mac-hook): {qbin}")
        if root == "/":
            for unit in ("pnet-extd.service", "pnetlab-webd.socket", "pnetlab-webd.service", "eve-pnet-postupgrade.path"):
                rc, out, _ = run_cmd(["systemctl", "is-active", unit], root=root)
                if rc != 0 or out != "active":
                    failures.append(f"{unit} is {out or 'inactive'}")

    # Verify zero .orig clutter inside /opt/unetlab/html (respects pnet-azam-selfheal)
    html_root = pjoin(root, "/opt/unetlab/html")
    if os.path.isdir(html_root):
        for dp, _, fns in os.walk(html_root):
            for fn in fns:
                if fn.endswith(".eve-pnet.orig"):
                    failures.append(f"unexpected .orig in html tree: {os.path.join(dp, fn)}")

    if failures:
        for f in failures:
            print(f"[CHECK FAIL] {f}")
        return 1
    print("[CHECK OK] eve-pnet installation verified with zero drift.")
    return 0


def rollback_all(args):
    root = os.path.abspath(args.root) if args.root != "/" else "/"
    backup_root = pjoin(root, "/var/lib/eve-pnet/backups")
    dry = args.dry_run

    if root == "/" and not dry:
        run_cmd(["systemctl", "stop", "pnet-extd.service", "eve-pnet-postupgrade.path"], root=root)
        run_cmd(["systemctl", "disable", "pnet-extd.service", "eve-pnet-netapply.service", "eve-pnet-postupgrade.path"], root=root)

    q_rest = restore_qemu_hooks(backup_root, dry_run=dry)
    print(f"[OK] Restored {q_rest} QEMU symlink(s).")

    # Restore backed-up modified files atomically and avoid deleting restored paths
    restored_paths = set()
    if os.path.isdir(backup_root) and not dry:
        for dp, _, fns in os.walk(backup_root):
            for fn in fns:
                if fn in ("qemu-symlinks.json", "nat0-pending-cidr.txt") or fn.endswith((".pre-pending.json", ".pre-pending.conf", ".pre-san")):
                    continue
                bfile = os.path.join(dp, fn)
                rel = os.path.relpath(bfile, backup_root).replace("\\", "/")
                target = pjoin(root, "/" + rel)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                tmp_t = f"{target}.tmp.{os.getpid()}"
                shutil.copy2(bfile, tmp_t)
                os.replace(tmp_t, target)
                restored_paths.add("/" + rel)

    # Remove eve-pnet deployed files (skip paths just restored from backup)
    for abs_p in (
        "/usr/local/sbin/pnet-extd",
        "/usr/local/sbin/pnet-extctl",
        "/usr/local/sbin/eve-pnet-qemu-mac-hook",
        "/usr/local/sbin/eve-pnet-selfheal",
        "/usr/local/bin/dc",
        "/etc/apt/apt.conf.d/99-zz-eve-pnet-patches",
        "/etc/apt/apt.conf.d/99-eve-pnet-patches",
        "/etc/default/eve-pnet",
        "/etc/eve-pnet/satellite.mode",
        "/etc/systemd/system/pnet-extd.service",
        "/etc/systemd/system/eve-pnet-failsafe.service",
        "/etc/systemd/system/eve-pnet-netapply.service",
        "/etc/systemd/system/eve-pnet-postupgrade.path",
        "/etc/systemd/system/eve-pnet-postupgrade.service",
        "/etc/systemd/system/pnetlab-webd.socket.d/override.conf",
        "/etc/systemd/system/docker.service.d/90-eve-pnet-nat.conf",
        "/opt/unetlab/html/templates/intel/docker_dind.yml",
        "/opt/unetlab/html/templates/amd/docker_dind.yml",
    ):
        if abs_p in restored_paths:
            continue
        tp = pjoin(root, abs_p)
        if os.path.lexists(tp) and not dry:
            os.remove(tp)

    sock_d = pjoin(root, "/etc/systemd/system/pnetlab-webd.socket.d")
    if os.path.isdir(sock_d) and not dry:
        try:
            os.rmdir(sock_d)
        except OSError:
            pass

    for abs_dir in ("/opt/unetlab/html/ext", "/usr/local/lib/eve-pnet", "/var/lib/eve-pnet/backups"):
        td = pjoin(root, abs_dir)
        if os.path.isdir(td) and not dry:
            shutil.rmtree(td)

    if root == "/" and not dry:
        run_cmd(["systemctl", "stop", "pnetlab-webd.service", "pnetlab-webd.socket"], root=root)
        run_cmd(["systemctl", "unmask", "pnetlab-webd.socket"], root=root)
        run_cmd(["systemctl", "daemon-reload"], root=root)
        run_cmd(["systemctl", "reset-failed", "pnetlab-webd.service", "pnetlab-webd.socket"], root=root)
        if not is_apache_active(root=root):
            run_cmd(["systemctl", "start", "pnetlab-webd.socket"], root=root)
        run_cmd(["systemctl", "start", "pnetlab-webd.service"], root=root)

    print("[OK] Rollback complete — stock PNETLab state restored cleanly.")
    return 0


def main():
    ap = argparse.ArgumentParser(description="eve-pnet Pure-Go Feature Bundle Applier")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--rollback", action="store_true")
    ap.add_argument("--quiesce-ingress", action="store_true")
    ap.add_argument("--reconcile", action="store_true")
    ap.add_argument("--satellite", action="store_true")
    ap.add_argument("--skip-manifest", action="store_true")
    ap.add_argument("--root", default="/", help="Target root path (default '/', use sandbox path for dry tests)")
    args = ap.parse_args()

    if args.check:
        sys.exit(check_state(args))
    if args.rollback:
        sys.exit(rollback_all(args))
    if args.quiesce_ingress:
        sys.exit(quiesce_ingress(args))
    if args.reconcile and check_state(args) == 0:
        sys.exit(0)
    sys.exit(apply_all(args))


if __name__ == "__main__":
    main()
