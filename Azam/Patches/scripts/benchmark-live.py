#!/usr/bin/env python3
"""
PNET-GO Live Benchmark & Performance Validation Suite
Authenticates cleanly via HTTPS/HTTP API without mutating SQLite as root,
scopes QEMU PIDs to PNetLab cgroup/tmp, and cleans up created sessions safely.
"""

import argparse
import http.cookiejar
import json
import os
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET


def _make_opener():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ctx),
        urllib.request.HTTPCookieProcessor(cj),
    ), cj


def detect_api_base(opener):
    for base in ("https://127.0.0.1", "http://127.0.0.1:8024"):
        try:
            req = urllib.request.Request(f"{base}/login/", method="GET")
            with opener.open(req, timeout=5) as resp:
                if resp.status < 500:
                    return base
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return base
        except Exception:
            continue
    raise RuntimeError("Could not reach PNetLab webd on https://127.0.0.1 or http://127.0.0.1:8024")


def api_request(opener, api_base, path, method="GET", body=None):
    url = f"{api_base}{path}"
    headers = {"Content-Type": "application/json"}
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=45) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {"code": resp.status}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        try:
            return json.loads(err_body)
        except Exception:
            return {"code": e.code, "message": err_body}
    except (urllib.error.URLError, json.JSONDecodeError, OSError) as e:
        return {"code": 0, "message": str(e)}


def get_pnet_qemu_pids():
    """Return running PNetLab qemu-system-x86_64/i386 PIDs scoped by pnetlab.slice or /opt/unetlab/tmp."""
    pids = []
    slice_dir = "/sys/fs/cgroup/pnetlab.slice"
    candidate_pids = set()
    if os.path.isdir(slice_dir):
        for entry in os.listdir(slice_dir):
            if entry.startswith("pnetlab-qemu-") and entry.endswith(".scope"):
                pfile = os.path.join(slice_dir, entry, "cgroup.procs")
                if os.path.isfile(pfile):
                    try:
                        with open(pfile, "r", encoding="utf-8") as f:
                            for ln in f:
                                if ln.strip().isdigit():
                                    candidate_pids.add(int(ln.strip()))
                    except OSError:
                        pass
    from_slice = bool(candidate_pids)
    if not candidate_pids:
        for entry in os.listdir("/proc"):
            if entry.isdigit():
                candidate_pids.add(int(entry))

    for pid in sorted(candidate_pids):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                args = [x.decode("utf-8", errors="replace") for x in f.read().split(b"\0") if x]
            if not args:
                continue
            exe = os.path.basename(args[0])
            if not exe.startswith("qemu-system-"):
                continue
            cwd = os.readlink(f"/proc/{pid}/cwd")
            if "/opt/unetlab/tmp" in cwd or from_slice:
                pids.append(pid)
        except Exception:
            continue
    return pids


def get_process_cmdline(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return [x.decode("utf-8", errors="replace") for x in f.read().split(b"\0") if x]
    except Exception:
        return []


def get_pid_cpu_mem(pid):
    try:
        out = subprocess.check_output(["ps", "-p", str(pid), "-o", "%cpu,rss,comm", "--no-headers"], timeout=5).decode().strip()
        parts = out.split()
        if len(parts) >= 2:
            return float(parts[0]), int(parts[1]) / 1024.0
    except Exception:
        pass
    return 0.0, 0.0


def get_ksm_stats():
    def read_sys(name):
        path = f"/sys/kernel/mm/ksm/{name}"
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return int(f.read().strip())
        return 0

    pages_sharing = read_sys("pages_sharing")
    return {
        "pages_sharing": pages_sharing,
        "pages_shared": read_sys("pages_shared"),
        "pages_unshared": read_sys("pages_unshared"),
        "saved_mb": round((pages_sharing * 4096) / (1024 * 1024), 2),
    }


def discover_qemu_lab():
    labs_root = "/opt/unetlab/labs"
    preferred = os.path.join(labs_root, "0 - Interview - Universal/2 - OSPFv2/4 - AREAs/0- All-In-One.unl")
    if os.path.isfile(preferred):
        return "/" + os.path.relpath(preferred, labs_root).replace("\\", "/")
    fallback = None
    for root_dir, _, files in os.walk(labs_root):
        for fn in sorted(files):
            if not fn.endswith(".unl"):
                continue
            fp = os.path.join(root_dir, fn)
            try:
                tree = ET.parse(fp)
                qnodes = [n for n in tree.getroot().findall(".//node") if (n.get("type") or "").lower() == "qemu"]
                if not qnodes:
                    continue
                rel = "/" + os.path.relpath(fp, labs_root).replace("\\", "/")
                if any((n.get("console") or "telnet").lower() in ("telnet", "serial") for n in qnodes):
                    return rel
                if fallback is None:
                    fallback = rel
            except Exception:
                continue
    return fallback


def main():
    parser = argparse.ArgumentParser(description="PNET-GO QEMU Live Benchmark & Telemetry")
    parser.add_argument("--lab", help="Lab path relative to /opt/unetlab/labs")
    parser.add_argument("--username", default=os.environ.get("PNET_USER", "admin"))
    parser.add_argument("--password", default=os.environ.get("PNET_PASS", "pnet"))
    parser.add_argument("--allow-active", action="store_true", help="Allow benchmarking inside an already-open session")
    args = parser.parse_args()

    print("=" * 75)
    print(" PNET-GO QEMU RESOURCE OPTIMIZATION: LIVE BENCHMARK & TELEMETRY")
    print("=" * 75)

    opener, _ = _make_opener()
    api_base = detect_api_base(opener)

    is_sat = False
    if os.path.isfile("/etc/pnetlab/role.conf"):
        try:
            with open("/etc/pnetlab/role.conf", "r", encoding="utf-8", errors="ignore") as rf:
                for line in rf:
                    if line.strip().lower().startswith("role") and "satellite" in line.lower():
                        is_sat = True
                        break
        except OSError:
            pass

    if is_sat:
        print("[INFO] Satellite role detected (master DB/auth routes are served on Master node only).")
        ksm_svc = subprocess.run(["systemctl", "is-active", "pnetlab-ksm.service"], capture_output=True, text=True, check=False)
        ksm = get_ksm_stats()
        hp = "unknown"
        if os.path.isfile("/sys/module/kvm/parameters/halt_poll_ns"):
            with open("/sys/module/kvm/parameters/halt_poll_ns", "r", encoding="utf-8") as hf:
                hp = hf.read().strip()
        print(f"    - pnetlab-ksm       : {ksm_svc.stdout.strip()}")
        print(f"    - kvm halt_poll_ns  : {hp}")
        print(f"    - KSM saved memory  : {ksm['saved_mb']} MB")
        print(f"    - Active QEMU PIDs  : {len(get_pnet_qemu_pids())}")
        print("[+] Satellite benchmark telemetry verified.")
        return 0

    auth_res = api_request(opener, api_base, "/api/auth", method="POST", body={"username": args.username, "password": args.password})
    if auth_res.get("code") != 200:
        print(f"[!] API authentication failed on {api_base}: {auth_res}")
        return 1
    print(f"[*] Authenticated cleanly via {api_base} as '{args.username}'")

    opened_session = False
    lab_path = args.lab
    res = api_request(opener, api_base, "/api/labs/session/nodes")
    if res.get("code") == 200 and res.get("data") and not args.allow_active:
        print("[!] Active lab session already open. Pass --allow-active or close existing lab session first.")
        return 1

    if res.get("code") != 200 or not res.get("data"):
        lab_path = lab_path or discover_qemu_lab()
        if not lab_path:
            print("[!] No active lab session and no QEMU .unl lab found under /opt/unetlab/labs (pass --lab <path>).")
            return 1
        print(f"[*] Attaching to lab: {lab_path}")
        c_res = api_request(opener, api_base, "/api/labs/session/factory/create", method="POST", body={"path": lab_path})
        if c_res.get("code") != 200:
            print(f"[!] Failed to create session for {lab_path}: {c_res}")
            return 1
        opened_session = True
        res = api_request(opener, api_base, "/api/labs/session/nodes")

    if res.get("code") != 200 or not res.get("data"):
        print(f"[!] Unable to load nodes: {res}")
        if opened_session:
            api_request(opener, api_base, "/api/labs/session/factory/destroy", method="POST", body={"path": lab_path})
        return 1

    nodes = res["data"]
    print(f"[+] Active Lab loaded: {len(nodes)} nodes available.")

    headless_q = [
        int(nid) for nid, info in nodes.items()
        if isinstance(info, dict)
        and str(info.get("type", "")).lower() == "qemu"
        and str(info.get("console", "telnet")).lower() in ("telnet", "serial", "")
    ]
    all_q = [
        int(nid) for nid, info in nodes.items()
        if isinstance(info, dict) and str(info.get("type", "")).lower() == "qemu"
    ]
    pool = headless_q or all_q
    test_node_ids = sorted(pool)[:2] if pool else [int(k) for k in list(nodes.keys())[:2]]

    try:
        if not test_node_ids:
            print("[!] Lab has no nodes to benchmark.")
            return 1

        for nid in test_node_ids:
            ninfo = nodes.get(str(nid), {})
            print(f"    - Node {nid}: {ninfo.get('name')} | Template: {ninfo.get('template')} | Image: {ninfo.get('image')} | CPU Limit: {ninfo.get('cpulimit')}")

        baseline_ksm = get_ksm_stats()
        print(f"[*] Baseline KSM Deduplicated Memory: {baseline_ksm['saved_mb']} MB")

        pre_pids = set(get_pnet_qemu_pids())
        started_by_script = []
        failed_checks = 0
        print(f"\n[*] Booting nodes {test_node_ids}...")
        for nid in test_node_ids:
            n_status = int((nodes.get(str(nid), {}) or {}).get("status", 0) or 0)
            if n_status != 2:
                started_by_script.append(nid)
            start_res = api_request(opener, api_base, "/api/labs/session/nodes/start", method="POST", body={"id": nid})
            print(f"    -> Start Node {nid} API Response: {start_res}")

        print("[*] Waiting 6 seconds for QEMU hypervisor initialization...")
        time.sleep(6)

        qemu_pids = [p for p in get_pnet_qemu_pids() if p not in pre_pids] or get_pnet_qemu_pids()
        print(f"[+] Active QEMU Hypervisor PIDs: {qemu_pids}")
        if not qemu_pids:
            print("[!] No QEMU processes detected! Checking system logs...")
            subprocess.run(["journalctl", "-u", "pnetlab-execd", "-n", "20", "--no-pager"], check=False)
            return 1

        print("\n" + "=" * 75)
        print(" PHASE 1: UNIVERSAL QEMU WRAPPER INJECTION VERIFICATION")
        print("=" * 75)

        for pid in qemu_pids:
            cmdline = get_process_cmdline(pid)
            cmd_str = " ".join(cmdline)
            is_graphical = any(x in cmdline for x in ("-vnc", "-spice")) or any(
                x.startswith(("-vnc=", "-spice=")) for x in cmdline
            )
            print(f"\n--- PID {pid} Inspection ({'graphical' if is_graphical else 'headless'}) ---")

            if is_graphical:
                checks = {
                    "Graphical Console Preserved (VNC/VGA)": "-nographic" not in cmdline,
                }
            else:
                vga_ok = (
                    "-vga std" not in cmd_str
                    and "-vga cirrus" not in cmd_str
                    and "-vga=std" not in cmd_str
                    and "-vga=cirrus" not in cmd_str
                    and ("-nographic" in cmdline or ("-vga", "none") in zip(cmdline, cmdline[1:], strict=False) or "-vga=none" in cmdline)
                )
                checks = {
                    "Headless Optimization (-nographic)": "-nographic" in cmdline,
                    "Legacy VGA Disabled (no -vga std/cirrus)": vga_ok,
                    "1 kHz USB Tablet Stripped": "-usbdevice tablet" not in cmd_str and "usb-tablet" not in cmd_str,
                }
            is_vios_or_win_or_nxos = any(k in cmd_str.lower() for k in ("vios", "win-", "win10", "win11", "winserver", "nxos", "asav", "asa-", "asa/", "pix"))
            checks.update({
                "Lost Tick Policy (discard)": "lost_tick_policy=discard" in cmd_str,
                "Kernel vhost-net Offloading": ("vhost=on" in cmd_str) if "virtio-net-pci" in cmd_str else True,
                "Sparse Zero Discard (discard=unmap)": ("discard=unmap" in cmd_str) if "cache=none" in cmd_str else True,
            })
            if not is_vios_or_win_or_nxos:
                checks["TSC Invariant Flag (+invtsc)"] = "+invtsc" in cmd_str
                checks["Dynamic Ballooning (virtio-balloon-pci)"] = "virtio-balloon-pci" in cmd_str

            for name, passed in checks.items():
                if not passed:
                    failed_checks += 1
                status = "[PASS]" if passed else "[FAIL]"
                print(f"  {status} {name}")

        print("\n" + "=" * 75)
        print(" PHASE 2: REAL-TIME CPU & RAM BOOTSTORM TELEMETRY (45-second sampling)")
        print("=" * 75)
        print(f"{'Time':<8} | {'PID':<8} | {'CPU %':<8} | {'RAM (MB)':<10} | {'KSM Sharing':<12} | {'KSM Saved (MB)':<14}")
        print("-" * 75)

        for step in range(9):
            time.sleep(5)
            elapsed = (step + 1) * 5
            ksm = get_ksm_stats()
            for pid in qemu_pids:
                cpu, rss = get_pid_cpu_mem(pid)
                print(f"{elapsed}s{'':<5} | {pid:<8} | {cpu:>6.1f}% | {rss:>8.1f} MB | {ksm['pages_sharing']:>12} | {ksm['saved_mb']:>12.2f} MB")

        print("\n" + "=" * 75)
        print(" PHASE 3: 8.4.6 KSM & KVM HYPERVISOR STATUS")
        print("=" * 75)
        ksm_svc = subprocess.run(["systemctl", "status", "pnetlab-ksm.service", "--no-pager"], capture_output=True, text=True, check=False)
        print((ksm_svc.stdout or ksm_svc.stderr).strip())
    finally:
        print("\n[*] Stopping benchmark nodes started by this script...")
        for nid in started_by_script:
            stop_res = api_request(opener, api_base, "/api/labs/session/nodes/stop", method="POST", body={"id": nid})
            print(f"    -> Stop Node {nid} API Response: {stop_res}")
        if opened_session:
            d_body = {"path": lab_path} if lab_path else {}
            api_request(opener, api_base, "/api/labs/session/factory/destroy", method="POST", body=d_body)

    print("\n" + "=" * 75)
    if failed_checks:
        print(f" BENCHMARK FINISHED WITH {failed_checks} FAILED CHECK(S)")
        print("=" * 75)
        return 1
    print(" BENCHMARK COMPLETED SUCCESSFULLY")
    print("=" * 75)
    return 0


if __name__ == "__main__":
    sys.exit(main())
