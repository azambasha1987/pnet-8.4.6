#!/usr/bin/env python3
"""
PNET-GO Non-Destructive Stopped QEMU Overlay Compactor
Safely re-sparsifies and compresses stopped PNETLab node overlays under
/opt/unetlab/tmp/<lab_session>/<node_session>/*.qcow2 (8.4.x) and legacy
/opt/unetlab/tmp/<pod>/<session>/<nid>/*.qcow2 WITHOUT wiping or resetting
any mid-lab node configuration, databases, certificates, or saved state.
"""

import argparse
import glob
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time

try:
    import fcntl
except ImportError:
    fcntl = None

TMP_ROOT = "/opt/unetlab/tmp"
PNET_DB = "/var/lib/pnetlab/db/pnetlab.db"
LOCK_FILE = "/run/lock/pnet-compact-overlays.lock"
CACHE_FILE = "/var/cache/pnetlab/compact_overlays.json"


def _load_cache():
    if not os.path.isfile(CACHE_FILE):
        return {}
    try:
        with open(CACHE_FILE, "r") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_cache(cache):
    try:
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
        tmp = f"{CACHE_FILE}.tmp.{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump(cache, f)
        os.chmod(tmp, 0o644)
        os.replace(tmp, CACHE_FILE)
    except Exception:
        pass


def _fmt_bytes(num):
    val = float(num)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(val) < 1024.0 or unit == "TiB":
            return f"{val:.2f} {unit}" if unit not in ("B", "KiB") else f"{int(val)} {unit}"
        val /= 1024.0
    return f"{num} B"


def _running_sessions_and_pids():
    """Return (running_nids, ps_txt, db_ok). Fails closed when DB exists but cannot be queried."""
    running_nids = set()
    db_ok = True
    if os.path.isfile(PNET_DB):
        con = None
        try:
            con = sqlite3.connect(f"file:{PNET_DB}?mode=ro", uri=True, timeout=3)
            for (ns_id,) in con.execute(
                "SELECT node_session_id FROM node_sessions WHERE node_session_running IS NOT NULL AND node_session_running != 0"
            ):
                running_nids.add(str(ns_id))
        except Exception:
            db_ok = False
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
    ps_res = subprocess.run(["pgrep", "-af", "qemu-system"], capture_output=True, text=True)
    ps_txt = ps_res.stdout if ps_res.returncode == 0 else ""
    return running_nids, ps_txt, db_ok


def _file_busy(path, nid, running_nids, ps_txt):
    if nid in running_nids:
        return True, "running in PNETLab DB"
    parent_dir = os.path.dirname(os.path.realpath(path))
    if parent_dir in ps_txt or f"/{nid}/" in ps_txt or f"vunl{nid}_" in ps_txt:
        return True, "active QEMU process"
    fuser_bin = shutil.which("fuser")
    if not fuser_bin:
        return True, "fuser unavailable (fail-safe)"
    fuser = subprocess.run([fuser_bin, os.path.realpath(path)], capture_output=True)
    if fuser.returncode == 0:
        return True, "file open in process"
    return False, ""


def _qemu_info(path):
    res = subprocess.run(["qemu-img", "info", "--output=json", path], capture_output=True, text=True)
    if res.returncode != 0:
        return None
    try:
        return json.loads(res.stdout)
    except Exception:
        return None


def _overlay_candidates():
    # Support both PNetLab 8.4.x 2-level (/tmp/<lab_session>/<node_session>/*.qcow2)
    # and legacy 3-level (/tmp/<pod>/<uuid>/<nid>/*.qcow2) layouts.
    found = set()
    for pat in (
        os.path.join(TMP_ROOT, "*", "*", "*.qcow2"),
        os.path.join(TMP_ROOT, "*", "*", "*", "*.qcow2"),
    ):
        for p in glob.glob(pat):
            if os.path.isfile(p) and not os.path.islink(p) and ".compact.tmp." not in p:
                found.add(p)
    return sorted(found)


def compact_one(ovl_path, running_nids, ps_txt, min_bytes=128 * 1024 * 1024,
                min_age_sec=0, template_filter=None, compress=True, dry_run=False, force=False, cache=None):
    parts = ovl_path.split(os.sep)
    # .../tmp/<pod>/<lab_session>/<nid>/<file>.qcow2
    nid = parts[-2] if len(parts) >= 2 else ""

    busy, why = _file_busy(ovl_path, nid, running_nids, ps_txt)
    if busy:
        return "skip-busy", 0, 0, f"SKIP (running: {why})"

    try:
        st = os.stat(ovl_path)
    except OSError:
        return "skip-gone", 0, 0, "SKIP (overlay disappeared)"
    if not force and min_age_sec > 0 and (time.time() - st.st_mtime) < min_age_sec:
        return "skip-recent", 0, 0, f"SKIP (modified < {int(min_age_sec)}s ago)"

    if not force and not dry_run and isinstance(cache, dict):
        entry = cache.get(ovl_path)
        if entry == [st.st_size, st.st_mtime_ns]:
            return "skip-cached", 0, 0, "SKIP (already compacted at current mtime/size)"

    info = _qemu_info(ovl_path)
    if not info or info.get("format") != "qcow2":
        return "skip-nonqcow", 0, 0, "SKIP (not a valid qcow2)"

    backing = info.get("backing-filename")
    if not backing:
        return "skip-noback", 0, 0, "SKIP (no backing file; refusing standalone image)"
    backing_fmt = info.get("backing-filename-format")
    if not backing_fmt:
        binfo = _qemu_info(backing)
        backing_fmt = (binfo or {}).get("format") or "qcow2"

    if template_filter:
        if template_filter.lower() not in backing.lower():
            return "skip-filter", 0, 0, "SKIP (template filter)"

    actual_before = int(info.get("actual-size") or st.st_blocks * 512)
    if not force and actual_before < min_bytes:
        return "skip-small", actual_before, actual_before, f"SKIP ({_fmt_bytes(actual_before)} < min)"

    if dry_run:
        return "would-compact", actual_before, actual_before, f"CANDIDATE ({_fmt_bytes(actual_before)}, backing={os.path.basename(os.path.dirname(backing))})"

    chk = subprocess.run(["qemu-img", "check", "-q", ovl_path], capture_output=True, text=True)
    if chk.returncode not in (0, 3):  # 3 = leaked clusters only (safe to convert)
        return "error", actual_before, actual_before, f"ERROR (qemu-img check rc={chk.returncode}: {chk.stderr.strip()})"

    tmp_out = f"{ovl_path}.compact.tmp.{os.getpid()}"
    try:
        cmd = ["qemu-img", "convert", "-f", "qcow2", "-O", "qcow2"]
        if compress:
            cmd.append("-c")
        cmd.extend(["-B", backing, "-F", backing_fmt, ovl_path, tmp_out])
        conv = subprocess.run(cmd, capture_output=True, text=True)
        if conv.returncode != 0:
            return "error", actual_before, actual_before, f"ERROR (convert failed: {conv.stderr.strip()})"

        chk2 = subprocess.run(["qemu-img", "check", "-q", tmp_out], capture_output=True, text=True)
        if chk2.returncode != 0:
            return "error", actual_before, actual_before, f"ERROR (verify failed rc={chk2.returncode})"

        new_info = _qemu_info(tmp_out)
        actual_after = int((new_info or {}).get("actual-size") or os.stat(tmp_out).st_blocks * 512)
        if not force and actual_after >= actual_before:
            if isinstance(cache, dict):
                cache[ovl_path] = [st.st_size, st.st_mtime_ns]
            return "unchanged", actual_before, actual_before, f"KEEP ({_fmt_bytes(actual_before)}, already optimal)"

        # Re-verify overlay is still stopped & unmodified immediately before swapping inodes
        cur_nids, cur_ps, cur_db_ok = _running_sessions_and_pids()
        if not cur_db_ok:
            return "skip-busy", actual_before, actual_before, "SKIP (DB unreadable before swap)"
        busy_now, why_now = _file_busy(ovl_path, nid, cur_nids, cur_ps)
        if busy_now:
            return "skip-busy", actual_before, actual_before, f"SKIP (became busy before swap: {why_now})"
        try:
            st_now = os.stat(ovl_path)
        except OSError:
            return "skip-gone", actual_before, actual_before, "SKIP (overlay disappeared before swap)"
        if (st_now.st_size, st_now.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
            return "skip-busy", actual_before, actual_before, "SKIP (overlay modified during compaction)"

        os.chown(tmp_out, st.st_uid, st.st_gid)
        os.chmod(tmp_out, st.st_mode & 0o7777)
        os.replace(tmp_out, ovl_path)
        new_st = os.stat(ovl_path)
        if isinstance(cache, dict):
            cache[ovl_path] = [new_st.st_size, new_st.st_mtime_ns]
        saved = max(0, actual_before - actual_after)
        return "compacted", actual_before, actual_after, f"COMPACTED ({_fmt_bytes(actual_before)} -> {_fmt_bytes(actual_after)}, saved {_fmt_bytes(saved)})"
    finally:
        if os.path.exists(tmp_out):
            try:
                os.remove(tmp_out)
            except OSError:
                pass


def main():
    parser = argparse.ArgumentParser(
        description="Safely compact stopped PNETLab QEMU overlays without wiping lab data."
    )
    parser.add_argument("--dry-run", action="store_true", help="List candidate overlays without modifying files.")
    parser.add_argument("--min-mb", type=int, default=128, help="Minimum overlay disk size in MiB to compact (default: 128).")
    parser.add_argument("--min-age-min", type=float, default=0, help="Skip overlays modified fewer than N minutes ago (default: 0).")
    parser.add_argument("--template", type=str, default=None, help="Filter by image template substring (e.g. 'ise', 'win', 'fmc').")
    parser.add_argument("--no-compress", action="store_true", help="Sparsify holes only without zlib compression.")
    parser.add_argument("--force", action="store_true", help="Compact even if under --min-mb or size doesn't decrease.")
    parser.add_argument("--fstrim-host", action="store_true", help="Run fstrim -v / afterwards (effective if host controller supports UNMAP).")
    args = parser.parse_args()

    if not os.path.isdir(TMP_ROOT):
        print(f"[*] Overlay directory {TMP_ROOT} not found. Nothing to do.")
        return 0

    os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
    lock_fd = open(LOCK_FILE, "w")
    try:
        if fcntl is not None:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)

        running_nids, ps_txt, db_ok = _running_sessions_and_pids()
        if not db_ok:
            print("[WARN] PNETLab DB unreadable; refusing compaction (fail-closed).")
            return 1
        candidates = _overlay_candidates()
        if not candidates:
            print("[OK] No stopped QEMU overlays found under /opt/unetlab/tmp.")
            return 0

        cache = _load_cache()
        live_set = set(candidates)
        for stale in [k for k in cache if k not in live_set]:
            cache.pop(stale, None)

        total_before = 0
        total_after = 0
        compacted_cnt = 0
        errors = 0

        for ovl in candidates:
            status, bef, aft, msg = compact_one(
                ovl, running_nids, ps_txt,
                min_bytes=max(0, args.min_mb) * 1024 * 1024,
                min_age_sec=max(0.0, args.min_age_min) * 60.0,
                template_filter=args.template,
                compress=not args.no_compress,
                dry_run=args.dry_run,
                force=args.force,
                cache=cache,
            )
            if status in ("compacted", "would-compact", "unchanged", "error", "skip-busy"):
                if not (args.template and status == "skip-filter"):
                    print(f"[{status.upper()}] {ovl}: {msg}")
            if status == "compacted":
                compacted_cnt += 1
                total_before += bef
                total_after += aft
            elif status == "error":
                errors += 1

        if not args.dry_run:
            _save_cache(cache)

        if args.dry_run:
            print("[*] Dry-run complete. Re-run without --dry-run to compact listed overlays.")
        else:
            saved_total = max(0, total_before - total_after)
            print(f"[+] Compacted {compacted_cnt} overlay(s); total reclaimed inside PNETLab: {_fmt_bytes(saved_total)}.")
            if args.fstrim_host:
                tr = subprocess.run(["fstrim", "-v", "/"], capture_output=True, text=True)
                out_trim = (tr.stdout or tr.stderr).strip()
                if tr.returncode == 0 or "not supported" not in out_trim.lower():
                    print(f"[*] fstrim: {out_trim}")
        return 1 if errors else 0
    finally:
        if fcntl is not None:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        lock_fd.close()


if __name__ == "__main__":
    sys.exit(main())
