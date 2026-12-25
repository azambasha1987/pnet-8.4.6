#!/usr/bin/env python3
"""patch-network-watcher.py — Universal Network Watcher Fixes & Enhancements for Any PNetLab VM.
Maintained in Azam/Patches/scripts/ (supports --dry-run, --check, --rollback, --root <dir>).

Universal Fixes (Any Theme, Any Layout, Standalone or Clustered, Future .deb Upgrades):
  1. Quickbar & Sidebar Clearance + 2-Row Filter Grid + Button Contrast + Legacy CSS Cleanup
  2. Normalized ECMP interface matching (e0/0 <-> Ethernet0/0) inside lab-shell.*.js
  3. Companion UI Enhancements module (Quick Bundles, Live Active Flows with 1-WAY, inline decoded
     samples, alarms, VLAN/DSCP/DROP badges, 15s sparklines, PPS<->Kbps toggle, Inspect escalation,
     Per-filter Eye mute, JSON profiles, Idle Auto-Stop, pagehide sendBeacon teardown, Auto-boot sync,
     Dock<->Float snap, Inline row validation & placeholders)
  4. Backend pnetlab-linkwatchd.py smart decode fast-path + DSCP + bytes/Kbps + sysfs TAP drops + flood cap
"""

import glob
import hashlib
import os
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
AZAM_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
ENH_OVERLAY = os.path.join(AZAM_DIR, "overlays", "pnetlab-network-watcher-enhancements.js")

JS_NORM_MARKER = "/* AZAM-PATCH:NW-NORM */"
CSS_MARKER = "/* AZAM-PATCH:NW-CSS */"
DAEMON_MARKER = "# AZAM-PATCH:NW-DAEMON"
CACHE_VERSION = "azamnw1"


def log(msg, tag="INFO"):
    print(f"[{tag}] {msg}")


def _fix_perms(path, mode=0o644):
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
        try:
            import grp, pwd
            uid = pwd.getpwnam("www-data").pw_uid
            gid = grp.getgrnam("www-data").gr_gid
            os.chown(path, uid, gid)
        except Exception:
            pass
    os.chmod(path, mode)


def _atomic_write_text(path, content, mode=0o644, www_chown=True):
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    tmp = os.path.join(parent, f".{os.path.basename(path)}.tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content.replace("\r\n", "\n"))
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    if www_chown:
        _fix_perms(path, mode)


def _file_ver(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(65536), b""):
            h.update(blk)
    return "azam-" + h.hexdigest()[:8]


def _backup(path):
    bak = path + ".orig"
    if not os.path.exists(bak) and os.path.isfile(path):
        shutil.copy2(path, bak)
        log(f"Created backup: {bak}", "BACKUP")


def _rp(root, abs_path):
    if root == "/":
        return abs_path
    return os.path.join(root, abs_path.lstrip("/").replace("/", os.sep))


def patch_lab_shell(root="/", dry_run=False, check_mode=False):
    """Normalize ECMP interface matching inside lab-shell.*.js without relying on single-letter names."""
    pattern = _rp(root, "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js")
    bundles = sorted(p for p in glob.glob(pattern) if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak")))
    if not bundles:
        log("No lab-shell.*.js bundles found; skipping ECMP normalization.", "INFO")
        return True

    # Matches Stock minified Me(): const je=me._flipSide?me.dstLabel:me.srcLabel;return je!=null&&String(je).trim()===se
    norm_re = re.compile(
        r"const\s+(?P<je>[A-Za-z_$][\w$]*)\s*=\s*(?P<me>[A-Za-z_$][\w$]*)\._flipSide\?(?P=me)\.dstLabel:(?P=me)\.srcLabel;"
        r"\s*return\s+(?P=je)!=null&&String\((?P=je)\)\.trim\(\)===(?P<se>[A-Za-z_$][\w$]*)"
    )

    all_ok = True
    for bpath in bundles:
        txt = open(bpath, "r", encoding="utf-8", errors="replace").read()
        if JS_NORM_MARKER in txt:
            log(f"{os.path.basename(bpath)}: Network Watcher ECMP normalization present.", "FIXED")
            continue

        m = norm_re.search(txt)
        if not m:
            log(f"{os.path.basename(bpath)}: ECMP Me() pattern not matched (upstream already changed or unsupported).", "WARN" if check_mode else "INFO")
            if check_mode:
                all_ok = False
            continue

        if check_mode or dry_run:
            log(f"{os.path.basename(bpath)}: Needs NW ECMP normalization ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
            if check_mode:
                all_ok = False
            continue

        helper = (
            f"{JS_NORM_MARKER}"
            "const _pnqNwNrm=(v)=>String(v||'').trim().toLowerCase()"
            ".replace(/^gigabitethernet(?=\\d)/,'gi')"
            ".replace(/^tengigabitethernet(?=\\d)/,'te')"
            ".replace(/^fastethernet(?=\\d)/,'fa')"
            ".replace(/^(?:ethernet|eth)(?=\\d)/,'e')"
            ".replace(/\\.0$/,'');"
            f"const {m.group('je')}={m.group('me')}._flipSide?{m.group('me')}.dstLabel:{m.group('me')}.srcLabel;"
            f"return {m.group('je')}!=null&&_pnqNwNrm({m.group('je')})===_pnqNwNrm({m.group('se')})"
        )
        new_txt = txt[:m.start()] + helper + txt[m.end():]
        _backup(bpath)
        st_mode = os.stat(bpath).st_mode & 0o777
        _atomic_write_text(bpath, new_txt, mode=st_mode or 0o644)
        log(f"{os.path.basename(bpath)}: Applied ECMP interface normalization.", "APPLIED")
    return all_ok


def patch_watcher_css(root="/", dry_run=False, check_mode=False):
    """Neutralize legacy fixed 680px/30px overrides in themes/*/css/pnetlab-network-watcher.css."""
    pattern = _rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-network-watcher.css")
    files = sorted(p for p in glob.glob(pattern) if os.path.isfile(p) and not p.endswith(".orig"))
    if not files:
        return True

    override_block = (
        f"\n{CSS_MARKER}\n"
        "/* Prevent legacy non-Svelte CSS bloat from overriding responsive 416px 2-row filter grid */\n"
        ".pnq-nw-panel { width: 416px; max-width: calc(100vw - 96px); }\n"
        ".pnq-nw-row input, .pnq-nw-row select { height: auto !important; padding: 3px 5px !important; font-size: 11px !important; }\n"
        ".pnq-nw-go { color: #ffffff !important; }\n"
    )
    all_ok = True
    for cpath in files:
        txt = open(cpath, "r", encoding="utf-8", errors="replace").read()
        if CSS_MARKER in txt:
            log(f"{os.path.basename(cpath)}: CSS normalization already present.", "FIXED")
            continue
        if check_mode or dry_run:
            log(f"{os.path.basename(cpath)}: Needs NW CSS override cleanup ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
            if check_mode:
                all_ok = False
            continue
        _backup(cpath)
        _atomic_write_text(cpath, txt.rstrip() + override_block, mode=0o644)
        log(f"{os.path.basename(cpath)}: Appended NW responsive CSS override cleanup.", "APPLIED")
    return all_ok


def deploy_enhancements_js_and_index(root="/", dry_run=False, check_mode=False):
    """Deploy pnetlab-network-watcher-enhancements.js and register cleanly in themes/*/index.html."""
    if not os.path.isfile(ENH_OVERLAY):
        log(f"Missing overlay JS: {ENH_OVERLAY}", "WARN")
        return False

    src_js = open(ENH_OVERLAY, "r", encoding="utf-8").read().replace("\r\n", "\n")
    theme_dirs = sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*")))
    all_ok = True

    for tdir in theme_dirs:
        if not os.path.isdir(tdir):
            continue
        idx_path = os.path.join(tdir, "index.html")
        if not os.path.isfile(idx_path):
            continue

        tname = os.path.basename(tdir)
        dst_js = os.path.join(tdir, "js", "pnetlab-network-watcher-enhancements.js")
        cur_js = open(dst_js, "r", encoding="utf-8", errors="replace").read().replace("\r\n", "\n") if os.path.isfile(dst_js) else ""
        if cur_js != src_js:
            if check_mode or dry_run:
                log(f"{dst_js}: Needs enhancements JS deployment ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
                if check_mode:
                    all_ok = False
            else:
                if os.path.isfile(dst_js):
                    _backup(dst_js)
                _atomic_write_text(dst_js, src_js, mode=0o644)
                log(f"Deployed {dst_js}.", "APPLIED")
        else:
            log(f"themes/{tname}/js/pnetlab-network-watcher-enhancements.js synchronized.", "FIXED")

        js_ver = _file_ver(dst_js) if os.path.isfile(dst_js) else CACHE_VERSION
        css_path = os.path.join(tdir, "css", "pnetlab-network-watcher.css")
        css_ver = _file_ver(css_path) if os.path.isfile(css_path) else CACHE_VERSION
        tag = f'<script defer src="/themes/{tname}/js/pnetlab-network-watcher-enhancements.js?v={js_ver}"></script>'
        idx_txt = open(idx_path, "r", encoding="utf-8", errors="replace").read()
        css_bump_re = re.compile(r'(/themes/[^/"\'\s>]+/css/pnetlab-network-watcher\.css)(?:\?[^"\'\s>]+)?')
        new_idx = css_bump_re.sub(rf"\1?v={css_ver}", idx_txt)
        for sh_path in sorted(glob.glob(os.path.join(tdir, "islands", "js", "lab-shell.*.js"))):
            if sh_path.endswith((".orig", ".tmp", ".bak")):
                continue
            sh_ver = _file_ver(sh_path)
            sh_pat = re.compile(rf'(/themes/[^/"\'\s>]+/islands/js/{re.escape(os.path.basename(sh_path))})(?:\?[^"\'\s>]+)?')
            new_idx = sh_pat.sub(rf"\1?v={sh_ver}", new_idx)
        if "pnetlab-network-watcher-enhancements.js" not in new_idx:
            if "</body>" in new_idx:
                new_idx = new_idx.replace("</body>", f"  {tag}\n</body>", 1)
            else:
                new_idx = new_idx.rstrip() + f"\n{tag}\n"
        else:
            new_idx = re.sub(
                r'<script[^>]+pnetlab-network-watcher-enhancements\.js(?:\?[^"\']*)?[^>]*></script>',
                tag,
                new_idx,
            )

        if new_idx != idx_txt:
            if check_mode or dry_run:
                log(f"themes/{tname}/index.html: Needs Network Watcher enhancements script tag ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
                if check_mode:
                    all_ok = False
            else:
                _backup(idx_path)
                _atomic_write_text(idx_path, new_idx, mode=0o644)
                log(f"Registered NW enhancements script in themes/{tname}/index.html.", "APPLIED")
        else:
            log(f"themes/{tname}/index.html: Network Watcher enhancements script present.", "FIXED")
    return all_ok


def patch_linkwatch_daemon(root="/", dry_run=False, check_mode=False):
    """Upgrade pnetlab-linkwatchd.py with DSCP tag, wirelen kbps, interval decode fast-path, sysfs drops, capped alerts."""
    dpath = _rp(root, "/opt/unetlab/scripts/pnetlab-linkwatchd.py")
    if not os.path.isfile(dpath):
        log(f"{dpath} not present; skipping daemon patch.", "INFO")
        return True

    txt = open(dpath, "r", encoding="utf-8", errors="replace").read()
    if DAEMON_MARKER in txt:
        log("pnetlab-linkwatchd.py already contains Azam/Patches telemetry & decode fast-path.", "FIXED")
        return True

    required_anchors = [
        'PROTO_NAMES = {',
        'if eth == 0x0800 and len(pkt) >= off + 20:  # IPv4',
        'if eth == 0x86DD and len(pkt) >= off + 40:  # IPv6',
        'sample.update(src_ip=src, dst_ip=dst, ip_version=4, protocol=name)\n',
        'sample.update(src_ip=src, dst_ip=dst, ip_version=6, protocol=name)\n',
        'self.reload_pending = False',
        '"last_sum_ts": 0.0}',
        'st["win"] += 1\n            st["last_ts"] = now\n            if now - st["last_sum_ts"] >= self.interval:\n                st["last_sum_ts"] = now\n                st["sample"] = describe_packet(bytes(self.buf[:min(wirelen, SNAPLEN)]), wirelen,\n                                               vlan=aux_vlan(anc))\n                st["last"] = st["sample"]["summary"]\n                st["sample_ts"] = now',
        '"pps": round(st["win"] / dt, 1) if dt > 0 else 0,',
    ]
    missing = [a for a in required_anchors if a not in txt]
    if missing:
        log(f"pnetlab-linkwatchd.py anchor mismatch (skipping safely): {missing[0][:48]}", "WARN")
        return False

    if check_mode or dry_run:
        log(f"pnetlab-linkwatchd.py needs DSCP/kbps/fast-path/sysfs drops patch ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
        return not check_mode

    new_txt = txt
    # 1. Inject DSCP names & sysfs helper right before PROTO_NAMES
    dscp_block = (
        f"{DAEMON_MARKER}\n"
        "DSCP_NAMES = {\n"
        "    0: None, 8: 'CS1', 10: 'AF11', 12: 'AF12', 14: 'AF13', 16: 'CS2',\n"
        "    18: 'AF21', 20: 'AF22', 22: 'AF23', 24: 'CS3', 26: 'AF31',\n"
        "    28: 'AF32', 30: 'AF33', 32: 'CS4', 34: 'AF41', 36: 'AF42',\n"
        "    38: 'AF43', 40: 'CS5', 46: 'EF', 48: 'CS6', 56: 'CS7',\n"
        "}\n\n"
        "def _read_tap_drops(iface):\n"
        "    tot = 0\n"
        "    for metric in ('rx_dropped', 'tx_dropped'):\n"
        "        try:\n"
        "            with open('/sys/class/net/%s/statistics/%s' % (iface, metric), 'r') as f:\n"
        "                tot += int(f.read().strip() or 0)\n"
        "        except Exception:\n"
        "            pass\n"
        "    return tot\n\n"
        "PROTO_NAMES = {"
    )
    new_txt = new_txt.replace("PROTO_NAMES = {", dscp_block, 1)

    # 2. Decode DSCP on IPv4 & IPv6
    new_txt = new_txt.replace(
        '            sample.update(src_ip=src, dst_ip=dst, ip_version=4, protocol=name)\n',
        '            dscp = pkt[off + 1] >> 2\n'
        '            if dscp:\n'
        '                sample["dscp"] = DSCP_NAMES.get(dscp) or str(dscp)\n'
        '            sample.update(src_ip=src, dst_ip=dst, ip_version=4, protocol=name)\n',
        1,
    )
    new_txt = new_txt.replace(
        '            sample.update(src_ip=src, dst_ip=dst, ip_version=6, protocol=name)\n',
        '            dscp6 = (((pkt[off] & 0x0F) << 4) | (pkt[off + 1] >> 4)) >> 2\n'
        '            if dscp6:\n'
        '                sample["dscp"] = DSCP_NAMES.get(dscp6) or str(dscp6)\n'
        '            sample.update(src_ip=src, dst_ip=dst, ip_version=6, protocol=name)\n',
        1,
    )

    # 3. Byte counters + drop/capped tracking in Watcher._key, drain, write_snapshot
    new_txt = new_txt.replace(
        'self.reload_pending = False',
        'self.reload_pending = False\n        self.prev_drops = {}\n        self.capped_taps = set()',
        1,
    )
    new_txt = new_txt.replace(
        '"last_sum_ts": 0.0}',
        '"last_sum_ts": 0.0, "win_bytes": 0, "total_bytes": 0}',
        1,
    )
    old_drain = (
        '    def drain(self, sock, iface, fid):\n'
        '        now = time.time()\n'
        '        for _ in range(MAX_READS_PER_TICK):\n'
        '            try:\n'
        '                # MSG_TRUNC returns the frame\'s real length, not the bytes copied.\n'
        '                wirelen, anc, _, addr = sock.recvmsg_into([self.buf], ANC_BUFSIZE,\n'
        '                                                          socket.MSG_TRUNC)\n'
        '            except BlockingIOError:\n'
        '                return True\n'
        '            except OSError as e:\n'
        '                # Only a genuinely removed tap ends the watch. ENETDOWN here is a\n'
        '                # one-shot pending error (the tap was admin-down at bind time, or a\n'
        '                # link flap) that recvfrom delivers once and clears — consume it and\n'
        '                # keep watching, else a single blip kills the whole watch and the UI\n'
        '                # shows "Watch ended (engine side)".\n'
        '                if e.errno in (errno.ENODEV, errno.ENXIO):\n'
        '                    return False                   # tap gone\n'
        '                return True\n'
        '            # inverted on host taps: PACKET_OUTGOING = bridge -> guest ("in")\n'
        '            direction = "in" if addr[2] == PACKET_OUTGOING else "out"\n'
        '            st = self._key(iface, fid, direction)\n'
        '            st["total"] += 1\n'
        '            st["win"] += 1\n'
        '            st["last_ts"] = now\n'
        '            if now - st["last_sum_ts"] >= self.interval:\n'
        '                st["last_sum_ts"] = now\n'
        '                st["sample"] = describe_packet(bytes(self.buf[:min(wirelen, SNAPLEN)]), wirelen,\n'
        '                                               vlan=aux_vlan(anc))\n'
        '                st["last"] = st["sample"]["summary"]\n'
        '                st["sample_ts"] = now\n'
        '        return True'
    )
    new_drain = (
        '    def drain(self, sock, iface, fid):\n'
        '        now = time.time()\n'
        '        reads = 0\n'
        '        for reads in range(1, MAX_READS_PER_TICK + 1):\n'
        '            try:\n'
        '                wirelen, anc, _, addr = sock.recvmsg_into([self.buf], ANC_BUFSIZE,\n'
        '                                                          socket.MSG_TRUNC)\n'
        '            except BlockingIOError:\n'
        '                return True\n'
        '            except OSError as e:\n'
        '                if e.errno in (errno.ENODEV, errno.ENXIO):\n'
        '                    return False\n'
        '                return True\n'
        '            direction = "in" if addr[2] == PACKET_OUTGOING else "out"\n'
        '            st = self._key(iface, fid, direction)\n'
        '            st["total"] += 1\n'
        '            st["win"] += 1\n'
        '            st["win_bytes"] += wirelen\n'
        '            st["total_bytes"] += wirelen\n'
        '            st["last_ts"] = now\n'
        '            if now - st["last_sum_ts"] >= self.interval:\n'
        '                st["last_sum_ts"] = now\n'
        '                st["sample"] = describe_packet(bytes(self.buf[:min(wirelen, SNAPLEN)]), wirelen,\n'
        '                                               vlan=aux_vlan(anc))\n'
        '                st["last"] = st["sample"]["summary"]\n'
        '                st["sample_ts"] = now\n'
        '        if reads >= MAX_READS_PER_TICK:\n'
        '            self.capped_taps.add(iface)\n'
        '        return True'
    )
    if old_drain not in new_txt:
        log("pnetlab-linkwatchd.py drain() block not matched; skipping cleanly.", "WARN")
        return False
    new_txt = new_txt.replace(old_drain, new_drain, 1)

    old_snap = (
        '            ent[direction] = {\n'
        '                "pps": round(st["win"] / dt, 1) if dt > 0 else 0,\n'
        '                "total": st["total"],\n'
        '                "last_ts": round(st["last_ts"], 1),\n'
        '                "last": st["last"],\n'
        '                "sample": st["sample"],\n'
        '                "sample_ts": round(st["sample_ts"], 3),\n'
        '            }\n'
        '            st["win"] = 0\n'
        '        snap = {"ts": round(time.time(), 1), "watch_id": self.watch_id,\n'
        '                "filters": [f["id"] for f in self.filters], "taps": taps}'
    )
    new_snap = (
        '            ent[direction] = {\n'
        '                "pps": round(st["win"] / dt, 1) if dt > 0 else 0,\n'
        '                "kbps": round((st["win_bytes"] * 8.0 / 1000.0) / dt, 1) if dt > 0 else 0,\n'
        '                "bytes": st["total_bytes"],\n'
        '                "total": st["total"],\n'
        '                "last_ts": round(st["last_ts"], 1),\n'
        '                "last": st["last"],\n'
        '                "sample": st["sample"],\n'
        '                "sample_ts": round(st["sample_ts"], 3),\n'
        '            }\n'
        '            st["win"] = 0\n'
        '            st["win_bytes"] = 0\n'
        '        drops = {}\n'
        '        for iface in self.interfaces:\n'
        '            cur_d = _read_tap_drops(iface)\n'
        '            prev_d = self.prev_drops.get(iface)\n'
        '            self.prev_drops[iface] = cur_d\n'
        '            if prev_d is not None and cur_d > prev_d:\n'
        '                drops[iface] = cur_d - prev_d\n'
        '        snap = {"ts": round(time.time(), 1), "watch_id": self.watch_id,\n'
        '                "filters": [f["id"] for f in self.filters], "taps": taps}\n'
        '        if drops:\n'
        '            snap["drops"] = drops\n'
        '        if self.capped_taps:\n'
        '            snap["capped"] = {t: True for t in self.capped_taps}\n'
        '            self.capped_taps.clear()'
    )
    if old_snap not in new_txt:
        log("pnetlab-linkwatchd.py write_snapshot() block not matched; skipping cleanly.", "WARN")
        return False
    new_txt = new_txt.replace(old_snap, new_snap, 1)

    _backup(dpath)
    st_mode = os.stat(dpath).st_mode & 0o777
    _atomic_write_text(dpath, new_txt, mode=st_mode or 0o755, www_chown=False)
    log("Patched pnetlab-linkwatchd.py (DSCP + kbps + decode fast-path + sysfs drops + capped alerts).", "APPLIED")
    return True


def rollback(root="/", dry_run=False):
    patterns = [
        _rp(root, "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js.orig"),
        _rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-network-watcher.css.orig"),
        _rp(root, "/opt/unetlab/html/themes/*/index.html.orig"),
        _rp(root, "/opt/unetlab/scripts/pnetlab-linkwatchd.py.orig"),
    ]
    restored = 0
    for pat in patterns:
        for bak in sorted(glob.glob(pat)):
            tgt = bak[:-5]
            if dry_run:
                log(f"[DRY-RUN] Would restore {bak} -> {tgt}", "INFO")
                restored += 1
                continue
            tmp = f"{tgt}.tmp.{os.getpid()}"
            shutil.copy2(bak, tmp)
            mode = os.stat(tgt).st_mode & 0o777 if os.path.exists(tgt) else (0o755 if tgt.endswith(".py") else 0o644)
            os.chmod(tmp, mode)
            os.replace(tmp, tgt)
            os.remove(bak)
            if "/opt/unetlab/html/" in tgt.replace("\\", "/"):
                _fix_perms(tgt, mode)
            restored += 1
    for js_file in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/js/pnetlab-network-watcher-enhancements.js"))):
        if os.path.isfile(js_file) and not os.path.exists(js_file + ".orig"):
            if not dry_run:
                os.remove(js_file)
            restored += 1
    log(f"Network Watcher patch rollback complete ({restored} item(s)).", "INFO")
    return True


def main():
    args = sys.argv[1:]
    check_mode = "--check" in args
    dry_run = check_mode or ("--dry-run" in args)
    rollback_mode = "--rollback" in args
    root = "/"
    if "--root" in args:
        i = args.index("--root")
        if i + 1 < len(args):
            root = args[i + 1]

    if rollback_mode:
        sys.exit(0 if rollback(root=root, dry_run=dry_run) else 1)

    ok1 = patch_lab_shell(root=root, dry_run=dry_run, check_mode=check_mode)
    ok2 = patch_watcher_css(root=root, dry_run=dry_run, check_mode=check_mode)
    ok3 = deploy_enhancements_js_and_index(root=root, dry_run=dry_run, check_mode=check_mode)
    ok4 = patch_linkwatch_daemon(root=root, dry_run=dry_run, check_mode=check_mode)

    ok = ok1 and ok2 and ok3 and ok4
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
