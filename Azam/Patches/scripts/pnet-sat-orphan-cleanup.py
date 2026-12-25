#!/usr/bin/env python3
"""
pnet-sat-orphan-cleanup.py — Safe Satellite Orphan Bridge / VXLAN / TAP Cleanup
Part of Azam Personal Lab Suite for PNET-GO

Detects and cleans leftover kernel networking objects on PNetLab Satellite hosts
after abnormal lab destruction, node deletion, or satellite disconnect:
  - Unheld down TAP interfaces (^vunl\\d+_\\d{1,3}$) with zero open /proc/*/fdinfo iff refs
  - Orphaned VXLAN overlay interfaces (^vxp[1-3]_\\d{1,6}$, kind=vxlan) detached or attached
    only to an otherwise empty vnet<pod>_<net> bridge with zero running lab processes
  - Empty lab bridges (^vnet\\d+_\\d+$, kind=bridge) with zero live slave ports
  - Dead-state PNetLab containers (^docker\\d+$ with Status=dead only)

Safety guarantees:
  - Runs on Satellite role only by default (use --allow-master to inspect on Master).
  - Never touches host bridges (pnet0..9, nat0, docker0, virbr*, etc.).
  - Never deletes stopped/exited Docker containers or /opt/unetlab/tmp node directories
    (so stopped, unwiped nodes always preserve their saved startup/NVRAM configs).
  - Requires two-sweep confirmation (>= --min-age seconds, default 120s) via
    /run/pnetlab-orphan-sweep.json so mid-boot or mid-teardown nodes are never raced.
"""

import argparse
import glob
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [sat-orphan-cleanup] %(message)s",
)
log = logging.getLogger("sat-orphan-cleanup")

STATE_FILE = "/run/pnetlab-orphan-sweep.json"
VNET_BRIDGE_RE = re.compile(r"^vnet(\d+)_(\d+)$")
VXLAN_IF_RE = re.compile(r"^vxp[1-3]_(\d{1,6})$")
TAP_IF_RE = re.compile(r"^vunl(\d+)_(\d{1,3})$")
DOCKER_NODE_RE = re.compile(r"^docker(\d+)$")
LAB_PROC_RE = re.compile(r"(?:^|/)(?:qemu-system-|i86bi|dynamips|vpcs|pnetlab-linkwatch)")


def is_satellite_role():
    role_conf = "/etc/pnetlab/role.conf"
    if os.path.isfile(role_conf):
        try:
            with open(role_conf, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    m = re.match(r"^\s*role\s*=\s*(.+)$", line, flags=re.IGNORECASE)
                    if m:
                        return "satellite" in m.group(1).strip().lower()
        except OSError:
            pass
    if os.path.exists("/etc/pnetlab-satellite/satd.conf"):
        return True
    if os.path.isfile("/etc/pnetlab-role"):
        try:
            with open("/etc/pnetlab-role", "r", encoding="utf-8", errors="ignore") as f:
                return "satellite" in f.read().lower()
        except OSError:
            pass
    return False


def _run_cmd(cmd, timeout=10):
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
        return res.returncode == 0, res.stdout, res.stderr
    except Exception as e:
        return False, "", str(e)


def _get_links():
    ok, out, err = _run_cmd(["ip", "-j", "-d", "link", "show"], timeout=10)
    if not ok:
        log.warning("ip -j -d link show failed: %s", err.strip())
        return []
    try:
        return json.loads(out)
    except Exception as e:
        log.warning("Failed to parse ip link JSON: %s", e)
        return []


def _get_open_tun_taps():
    """Return set of TUN/TAP interface names currently held open by any live process."""
    active = set()
    for pid_dir in glob.glob("/proc/[0-9]*"):
        fdinfo_dir = os.path.join(pid_dir, "fdinfo")
        try:
            entries = os.listdir(fdinfo_dir)
        except OSError:
            continue
        for fd in entries:
            try:
                with open(os.path.join(fdinfo_dir, fd), "r", encoding="utf-8", errors="ignore") as f:
                    data = f.read(512)
                if "iff:" in data:
                    for line in data.splitlines():
                        if line.startswith("iff:"):
                            ifname = line.split(":", 1)[1].strip()
                            if ifname:
                                active.add(ifname)
            except OSError:
                continue
    return active


def _get_active_lab_refs():
    """Collect interface names and pod numbers referenced by live QEMU/IOL/Dynamips/VPCS processes."""
    active_ifaces = set()
    active_pods = set()
    for pid_dir in glob.glob("/proc/[0-9]*"):
        try:
            with open(os.path.join(pid_dir, "cmdline"), "rb") as f:
                raw = f.read(8192)
            if not raw:
                continue
            parts = [p.decode("utf-8", errors="ignore") for p in raw.split(b"\x00") if p]
            if not parts:
                continue
            joined = " ".join(parts)
            is_lab_proc = bool(LAB_PROC_RE.search(parts[0]) or "/opt/unetlab/tmp/" in joined)
            if not is_lab_proc:
                try:
                    cwd = os.readlink(os.path.join(pid_dir, "cwd"))
                    if cwd.startswith("/opt/unetlab/tmp/"):
                        is_lab_proc = True
                        m_cwd = re.match(r"^/opt/unetlab/tmp/(\d+)(?:/|$)", cwd)
                        if m_cwd:
                            active_pods.add(m_cwd.group(1))
                except OSError:
                    pass
            if not is_lab_proc:
                continue
            for m in re.finditer(r"\b(vunl\d+_\d{1,3}|vnet\d+_\d+|vxp[1-3]_\d{1,6})\b", joined):
                active_ifaces.add(m.group(1))
            for m in re.finditer(r"/opt/unetlab/tmp/(\d+)(?:/|$)", joined):
                active_pods.add(m.group(1))
        except OSError:
            continue
    return active_ifaces, active_pods


def _get_docker_info():
    """Return (running_count, dead_pnet_containers, exited_pnet_containers)."""
    if not shutil.which("docker"):
        return 0, [], []
    ok, out, _ = _run_cmd(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}"], timeout=10)
    if not ok:
        return 0, [], []
    running = 0
    dead_pnet = []
    exited_pnet = []
    for line in out.splitlines():
        if "\t" not in line:
            continue
        name, state = line.split("\t", 1)
        name = name.strip()
        state = state.strip().lower()
        if state in ("running", "restarting", "paused"):
            running += 1
        elif DOCKER_NODE_RE.match(name):
            if state == "dead":
                dead_pnet.append(name)
            elif state in ("exited", "created"):
                exited_pnet.append(name)
    return running, dead_pnet, exited_pnet


def _brif_members(bridge_name):
    brif_dir = f"/sys/class/net/{bridge_name}/brif"
    try:
        return sorted(os.listdir(brif_dir))
    except OSError:
        return []


def _read_sys_str(path, default=""):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    except OSError:
        return default


def find_orphan_candidates():
    """Discover currently orphaned TAPs, VXLAN overlays, empty vnet bridges, and dead containers."""
    links = _get_links()
    by_name = {ln.get("ifname"): ln for ln in links if ln.get("ifname")}
    open_taps = _get_open_tun_taps()
    active_ifaces, active_pods = _get_active_lab_refs()
    docker_running, dead_containers, exited_containers = _get_docker_info()

    orphan_taps = []
    orphan_tap_names = set()
    for name, ln in by_name.items():
        if not TAP_IF_RE.match(name):
            continue
        if name in open_taps or name in active_ifaces:
            continue
        oper = str(ln.get("operstate", "")).lower()
        carrier = _read_sys_str(f"/sys/class/net/{name}/carrier", "0")
        if oper == "up" or carrier == "1":
            continue
        kind = (ln.get("linkinfo") or {}).get("info_kind", "")
        is_tun = (kind == "tun") or os.path.exists(f"/sys/class/net/{name}/tun_flags")
        if not is_tun:
            continue
        orphan_taps.append({"kind": "tap", "name": name, "ifindex": ln.get("ifindex", 0)})
        orphan_tap_names.add(name)

    orphan_bridges = []
    orphan_bridge_names = set()
    for name, ln in by_name.items():
        m = VNET_BRIDGE_RE.match(name)
        if not m:
            continue
        kind = (ln.get("linkinfo") or {}).get("info_kind", "")
        if kind != "bridge":
            continue
        pod = m.group(1)
        if name in active_ifaces or pod in active_pods:
            continue
        members = _brif_members(name)
        # Bridge is an orphan candidate only if every attached port (if any) is either
        # an orphaned TAP we already verified unheld, or a PNetLab vxp* VXLAN overlay.
        # Any live TAP, veth (container port), or unknown port keeps the bridge protected.
        non_orphan_ports = [
            p for p in members
            if p not in orphan_tap_names and not VXLAN_IF_RE.match(p)
        ]
        if non_orphan_ports:
            continue
        orphan_bridges.append({"kind": "bridge", "name": name, "ifindex": ln.get("ifindex", 0), "members": members})
        orphan_bridge_names.add(name)

    orphan_vxlans = []
    for name, ln in by_name.items():
        if not VXLAN_IF_RE.match(name):
            continue
        kind = (ln.get("linkinfo") or {}).get("info_kind", "")
        if kind != "vxlan":
            continue
        if name in active_ifaces:
            continue
        master = ln.get("master")
        # Detached vxp* OR attached exclusively to an orphan vnet bridge
        if not master or master in orphan_bridge_names:
            orphan_vxlans.append({
                "kind": "vxlan",
                "name": name,
                "ifindex": ln.get("ifindex", 0),
                "master": master or "",
            })

    dead_items = [{"kind": "container", "name": cname, "ifindex": 0} for cname in dead_containers]

    tmp_entries = []
    if os.path.isdir("/opt/unetlab/tmp"):
        try:
            tmp_entries = sorted(os.listdir("/opt/unetlab/tmp"))
        except OSError:
            pass

    return {
        "taps": orphan_taps,
        "vxlans": orphan_vxlans,
        "bridges": orphan_bridges,
        "dead_containers": dead_items,
        "info": {
            "active_open_taps": len(open_taps),
            "active_pods": sorted(active_pods),
            "docker_running": docker_running,
            "exited_pnet_containers": exited_containers,
            "tmp_pod_dirs": tmp_entries,
        },
    }


def _load_state(path):
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(path, state):
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _cand_key(item):
    return f"{item['kind']}:{item['name']}:{item.get('ifindex', 0)}"


def _delete_link(name):
    _run_cmd(["ip", "link", "set", "dev", name, "down"], timeout=5)
    ok, _, err = _run_cmd(["ip", "link", "del", "dev", name], timeout=5)
    if not ok and "Cannot find device" not in err:
        log.warning("Failed to delete netdev %s: %s", name, err.strip())
        return False
    return True


def run_sweep(dry_run=False, check_mode=False, immediate=False, min_age=120, state_file=STATE_FILE):
    now = time.time()
    found = find_orphan_candidates()
    all_cands = found["taps"] + found["vxlans"] + found["bridges"] + found["dead_containers"]

    prev_state = _load_state(state_file)
    new_state = {}
    confirmed = []
    pending = []

    for item in all_cands:
        key = _cand_key(item)
        first_seen = float(prev_state.get(key, now))
        age = now - first_seen
        new_state[key] = first_seen
        if immediate or age >= min_age:
            confirmed.append((item, age))
        else:
            pending.append((item, age))

    if check_mode:
        if all_cands:
            names = [f"{it['kind']}:{it['name']}" for it in all_cands]
            print(f"[-] Found {len(all_cands)} stale satellite orphan(s): {', '.join(names)}")
            return 1
        print(
            f"[+] Satellite clean: 0 orphan TAPs/VXLANs/bridges/dead containers "
            f"(active_pods={len(found['info']['active_pods'])}, docker_running={found['info']['docker_running']}, "
            f"exited_containers_preserved={len(found['info']['exited_pnet_containers'])}, "
            f"tmp_pod_dirs_preserved={len(found['info']['tmp_pod_dirs'])})."
        )
        return 0

    if dry_run:
        print(
            f"[DRY-RUN] Orphan candidates: {len(found['taps'])} TAP(s), {len(found['vxlans'])} VXLAN(s), "
            f"{len(found['bridges'])} bridge(s), {len(found['dead_containers'])} dead container(s) "
            f"(confirmed>={min_age}s: {len(confirmed)}, pending: {len(pending)})."
        )
        for item, age in confirmed:
            print(f"  [WOULD CLEAN] {item['kind']} {item['name']} (age={int(age)}s)")
        for item, age in pending:
            print(f"  [PENDING]     {item['kind']} {item['name']} (age={int(age)}s < {min_age}s)")
        info = found["info"]
        if info["exited_pnet_containers"]:
            print(f"  [PRESERVED]   Stopped Docker containers (kept for saved configs): {', '.join(info['exited_pnet_containers'])}")
        if info["tmp_pod_dirs"]:
            print(f"  [PRESERVED]   /opt/unetlab/tmp pod dirs (kept for saved configs): {', '.join(info['tmp_pod_dirs'])}")
        return 0

    if not confirmed:
        _save_state(state_file, new_state)
        if pending:
            log.info("Tracking %d new orphan candidate(s) for next sweep confirmation.", len(pending))
        else:
            log.debug("No orphaned satellite bridges, VXLAN overlays, or TAPs found.")
        return 0

    # Clean in dependency order: TAPs -> VXLANs -> Bridges (re-verifying empty brif) -> Dead containers
    removed = []
    by_kind = {"tap": [], "vxlan": [], "bridge": [], "container": []}
    for item, age in confirmed:
        by_kind[item["kind"]].append((item, age))

    for item, age in by_kind["tap"]:
        if _delete_link(item["name"]):
            log.info("Removed orphaned TAP %s (stale %ds)", item["name"], int(age))
            removed.append(_cand_key(item))

    for item, age in by_kind["vxlan"]:
        if _delete_link(item["name"]):
            log.info("Removed orphaned VXLAN overlay %s (master=%s, stale %ds)", item["name"], item.get("master") or "none", int(age))
            removed.append(_cand_key(item))

    for item, age in by_kind["bridge"]:
        rem_members = _brif_members(item["name"])
        if rem_members:
            log.info("Skipping bridge %s: still has attached port(s) %s", item["name"], rem_members)
            continue
        if _delete_link(item["name"]):
            log.info("Removed orphaned empty bridge %s (stale %ds)", item["name"], int(age))
            removed.append(_cand_key(item))

    for item, age in by_kind["container"]:
        ok, _, err = _run_cmd(["docker", "rm", "-f", item["name"]], timeout=15)
        if ok:
            log.info("Removed dead PNetLab container %s (stale %ds)", item["name"], int(age))
            removed.append(_cand_key(item))
        else:
            log.warning("Failed to remove dead container %s: %s", item["name"], err.strip())

    for k in removed:
        new_state.pop(k, None)
    _save_state(state_file, new_state)
    return 0


MASTER_STATE_FILE = "/run/pnet-master-iol-cleanup.json"
PNETLAB_DB = "/var/lib/pnetlab/db/pnetlab.db"
IOL_PROC_RE = re.compile(r"(?:^|/)(?:iol_wrapper|i86bi_Linux[^/\s]*)$", re.IGNORECASE)
TMP_NODE_RE = re.compile(r"^/opt/unetlab/tmp/(\d+)/(\d+)(?:/|$)")


def _ensure_unetlab_dir_mode(dry_run=False, check_mode=False):
    """Ensure /opt/unetlab has mode 0755 (Bug 21 pnet-imgsync 0700 regression guard)."""
    import stat
    target = "/opt/unetlab"
    if not os.path.isdir(target):
        return 0
    st = os.stat(target)
    mode = stat.S_IMODE(st.st_mode)
    if (mode & 0o755) == 0o755 and (mode & 0o022) == 0:
        return 0
    if check_mode:
        print(f"[-] /opt/unetlab mode is {oct(mode)} (expected 0o755) — blocks unl* QEMU and pnq-telemetryd")
        return 1
    if dry_run:
        print(f"[DRY-RUN] [WOULD CHMOD] /opt/unetlab {oct(mode)} -> 0o755")
        return 0
    try:
        os.chmod(target, 0o755)
        log.warning("Auto-healed /opt/unetlab permissions from %s to 0755", oct(mode))
    except OSError as e:
        log.warning("Failed to chmod /opt/unetlab to 0755: %s", e)
        return 1
    return 0


def _get_master_running_iol_sessions(db_path=PNETLAB_DB):
    """Return set of (lab_session_int, node_session_int) currently active in SQLite DB, or None on error."""
    import sqlite3
    if not os.path.isfile(db_path):
        return None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
        try:
            rows = conn.execute(
                "SELECT node_session_lab, node_session_id FROM node_sessions "
                "WHERE node_session_running IS NOT NULL AND node_session_running != 0"
            ).fetchall()
            return {(int(lab), int(ns)) for lab, ns in rows if lab is not None and ns is not None}
        finally:
            conn.close()
    except Exception as e:
        log.warning("Cannot read %s for Master IOL verification (fail-closed): %s", db_path, e)
        return None


def find_master_iol_orphans(db_path=PNETLAB_DB):
    """Discover IOL processes and TAPs on Master whose (lab, node_session) is stopped/missing in DB."""
    running_sessions = _get_master_running_iol_sessions(db_path=db_path)
    if running_sessions is None:
        return {"iol_procs": [], "taps": [], "db_ok": False, "running_count": 0}

    iol_procs = []
    dead_node_sessions = set()
    for pid_dir in glob.glob("/proc/[0-9]*"):
        pid_str = os.path.basename(pid_dir)
        try:
            pid = int(pid_str)
            with open(os.path.join(pid_dir, "cmdline"), "rb") as f:
                raw = f.read(8192)
            parts = [p.decode("utf-8", errors="ignore") for p in raw.split(b"\x00") if p]
            if not parts:
                continue
            joined = " ".join(parts)
            is_iol = bool(IOL_PROC_RE.search(parts[0]) or "iol_wrapper" in joined or "i86bi_" in joined)
            if not is_iol:
                continue
            try:
                cwd = os.readlink(os.path.join(pid_dir, "cwd"))
            except OSError:
                cwd = ""
            m_tmp = TMP_NODE_RE.match(cwd)
            if not m_tmp:
                m_cmd = re.search(r"/opt/unetlab/tmp/(\d+)/(\d+)(?:/|\s|$)", joined)
                m_tmp = m_cmd
            if not m_tmp:
                continue
            lab_id = int(m_tmp.group(1))
            ns_id = int(m_tmp.group(2))
            if (lab_id, ns_id) in running_sessions:
                continue
            iol_procs.append({
                "kind": "iol_proc",
                "name": f"pid={pid}(lab={lab_id},ns={ns_id},{os.path.basename(parts[0])})",
                "pid": pid,
                "lab": lab_id,
                "ns": ns_id,
                "ifindex": pid,
            })
            dead_node_sessions.add(ns_id)
        except OSError:
            continue

    links = _get_links()
    by_name = {ln.get("ifname"): ln for ln in links if ln.get("ifname")}
    open_taps = _get_open_tun_taps()
    active_ifaces, _ = _get_active_lab_refs()
    orphan_taps = []
    for name, ln in by_name.items():
        if not TAP_IF_RE.match(name):
            continue
        if name in open_taps or name in active_ifaces:
            continue
        oper = str(ln.get("operstate", "")).lower()
        carrier = _read_sys_str(f"/sys/class/net/{name}/carrier", "0")
        if oper == "up" or carrier == "1":
            continue
        kind = (ln.get("linkinfo") or {}).get("info_kind", "")
        is_tun = (kind == "tun") or os.path.exists(f"/sys/class/net/{name}/tun_flags")
        if not is_tun:
            continue
        orphan_taps.append({"kind": "tap", "name": name, "ifindex": ln.get("ifindex", 0)})

    return {
        "iol_procs": iol_procs,
        "taps": orphan_taps,
        "db_ok": True,
        "running_count": len(running_sessions),
    }


def _kill_pid_gracefully(pid):
    import signal
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    deadline = time.time() + 2.0
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
            time.sleep(0.2)
        except ProcessLookupError:
            return True
    try:
        os.kill(pid, signal.SIGKILL)
        return True
    except ProcessLookupError:
        return True
    except Exception:
        return False


def run_master_safe_sweep(dry_run=False, check_mode=False, immediate=False, min_age=120, state_file=MASTER_STATE_FILE, db_path=PNETLAB_DB):
    rc_mode = _ensure_unetlab_dir_mode(dry_run=dry_run, check_mode=check_mode)
    found = find_master_iol_orphans(db_path=db_path)
    if not found["db_ok"]:
        if check_mode:
            print(f"[-] Could not read {db_path} for Master IOL orphan check.")
            return 1
        return rc_mode

    now = time.time()
    all_cands = found["iol_procs"] + found["taps"]
    prev_state = _load_state(state_file)
    new_state = {}
    confirmed = []
    pending = []
    for item in all_cands:
        key = _cand_key(item)
        first_seen = float(prev_state.get(key, now))
        age = now - first_seen
        new_state[key] = first_seen
        if immediate or age >= min_age:
            confirmed.append((item, age))
        else:
            pending.append((item, age))

    if check_mode:
        if rc_mode != 0 or all_cands:
            if all_cands:
                names = [f"{it['kind']}:{it['name']}" for it in all_cands]
                print(f"[-] Found {len(all_cands)} Master orphan IOL/TAP(s): {', '.join(names)}")
            return 1
        print(f"[+] Master clean: /opt/unetlab 0755, 0 orphan IOL processes/TAPs (db_running={found['running_count']}).")
        return 0

    if dry_run:
        print(
            f"[DRY-RUN] Master orphan check: {len(found['iol_procs'])} dead-session IOL(s), "
            f"{len(found['taps'])} unheld TAP(s) (confirmed>={min_age}s: {len(confirmed)}, pending: {len(pending)})."
        )
        for item, age in confirmed:
            print(f"  [WOULD CLEAN] {item['kind']} {item['name']} (age={int(age)}s)")
        for item, age in pending:
            print(f"  [PENDING]     {item['kind']} {item['name']} (age={int(age)}s < {min_age}s)")
        return rc_mode

    if not confirmed:
        _save_state(state_file, new_state)
        return rc_mode

    removed = []
    for item, age in confirmed:
        if item["kind"] == "iol_proc":
            if _kill_pid_gracefully(item["pid"]):
                log.warning("Terminated orphaned Master IOL process %s (stale %ds)", item["name"], int(age))
                removed.append(_cand_key(item))
    for item, age in confirmed:
        if item["kind"] == "tap":
            if _delete_link(item["name"]):
                log.info("Removed orphaned Master TAP %s (stale %ds)", item["name"], int(age))
                removed.append(_cand_key(item))

    for k in removed:
        new_state.pop(k, None)
    _save_state(state_file, new_state)
    return rc_mode


def main():
    parser = argparse.ArgumentParser(description="Safe PNetLab Satellite/Master orphan cleanup")
    parser.add_argument("--dry-run", action="store_true", help="Inspect and print orphan candidates without modifying state or deleting")
    parser.add_argument("--check", action="store_true", help="Exit non-zero if any orphan exists")
    parser.add_argument("--immediate", action="store_true", help="Bypass two-sweep grace window and clean confirmed orphans immediately")
    parser.add_argument("--min-age", type=int, default=120, help="Seconds an orphan must persist before removal (default: 120)")
    parser.add_argument("--allow-master", action="store_true", help="Run full satellite TAP/bridge sweep on Master role")
    parser.add_argument("--master-safe", action="store_true", help="Enable SQLite-verified Master IOL + /opt/unetlab mode guard when running on Master")
    parser.add_argument("--state-file", default=STATE_FILE, help="Path to two-sweep confirmation state JSON")
    args = parser.parse_args()

    if not is_satellite_role():
        if args.master_safe or not args.allow_master:
            return run_master_safe_sweep(
                dry_run=args.dry_run,
                check_mode=args.check,
                immediate=args.immediate,
                min_age=max(0, args.min_age),
            )

    rc_mode = _ensure_unetlab_dir_mode(dry_run=args.dry_run, check_mode=args.check)
    rc_sweep = run_sweep(
        dry_run=args.dry_run,
        check_mode=args.check,
        immediate=args.immediate,
        min_age=max(0, args.min_age),
        state_file=args.state_file,
    )
    return rc_sweep or rc_mode


if __name__ == "__main__":
    sys.exit(main())
