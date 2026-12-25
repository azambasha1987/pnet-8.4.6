#!/usr/bin/env python3
"""patch-protocol-inspector.py — Universal Protocol Inspector Fixes & Enhancements for Any PNetLab VM.
Maintained in Azam/Patches/scripts/ (supports --dry-run, --check, --rollback, --root <dir>).

Universal Fixes (Any Theme, Any Layout, Standalone or Clustered, Future .deb Releases):
  1. Fix toolbar clipping hiding Pause/Clear/Ghost/Close(x) on .pi-modal (PI-BUG-01)
  2. Fix parallel/ECMP link collision via data-netid propagation & fresh ?list=1 lookup (PI-BUG-02/03)
  3. Upgrade pnetlab-prototracer.py with SOL_PACKET PACKET_AUXDATA kernel VLAN tag recovery (PI-BUG-04)
  4. Upgrade pnet_protodecode.py with QinQ (0x88A8) + dual-stack IPv6 (MP-BGP :179 & OSPFv3) (PI-BUG-04)
  5. Deploy pnetlab-protocol-inspector-enhancements.js (quickbar drag clamp, pagehide sendBeacon stop,
     interface pair headers, Hide Heartbeats + search, Copy MD / Export JSON, Clock/+0.0s, stall gaps, VLAN chips)
"""

import glob
import hashlib
import os
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
AZAM_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
ENH_OVERLAY = os.path.join(AZAM_DIR, "overlays", "pnetlab-protocol-inspector-enhancements.js")

JS_NETID_MARKER = "/* AZAM-PATCH:PI-NETID */"
CHUNK_ECMP_MARKER = "/* AZAM-PATCH:PI-ECMP */"
CSS_MARKER = "/* AZAM-PATCH:PI-CSS */"
TRACER_MARKER = "# AZAM-PATCH:PI-AUX"
DECODE_MARKER = "# AZAM-PATCH:PI-V6QINQ"
CACHE_VERSION = "azampi1"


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
    """Pass netId from right-clicked canvas link through Wy() as data-netid and bust immutable chunk imports."""
    bundles = sorted(
        p for p in glob.glob(_rp(root, "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js"))
        if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
    )
    if not bundles:
        return True

    wy_re = re.compile(
        r"function\s+(?P<wy>[A-Za-z_$][\w$]*)\((?P<c>[A-Za-z_$][\w$]*),(?P<m>[A-Za-z_$][\w$]*),(?P<x>[A-Za-z_$][\w$]*)\)\{"
        r"(?P<head>[^}]*?setAttribute\(\"data-dst\",String\((?P=x)\)\))"
    )
    call_re = re.compile(
        r'(?P<lbl>label:"Protocol Inspector"[^}]*?onSelect:\(\)=>)(?P<fn>[A-Za-z_$][\w$]*)\("action-protoinspect",(?P<a1>[A-Za-z_$][\w$]*),(?P<a2>[A-Za-z_$][\w$]*)\)'
    )
    edge_var_re = re.compile(r'onSelect:\(\)=>[A-Za-z_$][\w$]*\((?P<m>[A-Za-z_$][\w$]*)\)')

    all_ok = True
    for bpath in bundles:
        txt = open(bpath, "r", encoding="utf-8", errors="replace").read()
        new_txt = txt
        changed_reasons = []

        if JS_NETID_MARKER not in new_txt:
            m_wy = wy_re.search(new_txt)
            m_call = call_re.search(new_txt)
            if m_wy and m_call:
                ctx = new_txt[max(0, m_call.start() - 250):m_call.start()]
                m_ev = edge_var_re.search(ctx)
                if not m_ev:
                    log(f"Skipping {bpath}: could not resolve edge variable for Protocol Inspector netid.", "WARN")
                    all_ok = False
                    continue
                edge_var = m_ev.group("m")
                v_m = re.search(r'([A-Za-z_$][\w$]*)\.setAttribute\("data-dst"', m_wy.group("head"))
                dom_var = v_m.group(1) if v_m else "L"
                wy_repl = (
                    f"{JS_NETID_MARKER}function {m_wy.group('wy')}({m_wy.group('c')},{m_wy.group('m')},{m_wy.group('x')},_pnqNid){{"
                    f"{m_wy.group('head')},_pnqNid!=null&&_pnqNid!==\"\"&&{dom_var}.setAttribute(\"data-netid\",String(_pnqNid))"
                )
                new_txt = new_txt[:m_wy.start()] + wy_repl + new_txt[m_wy.end():]
                new_txt = call_re.sub(
                    rf'\g<lbl>\g<fn>("action-protoinspect",\g<a1>,\g<a2>,typeof {edge_var}=="object"&&{edge_var}?{edge_var}.netId:null)',
                    new_txt,
                    count=1,
                )
                changed_reasons.append("data-netid")

        # Bust Vite's 1-year immutable cache on patched /pnq-prototrace.php chunk imports inside lab-shell
        js_dir = os.path.dirname(bpath)
        for ch_path in sorted(glob.glob(os.path.join(js_dir, "chunk.*.js"))):
            if ch_path.endswith((".orig", ".tmp", ".bak")):
                continue
            ch_txt = open(ch_path, "r", encoding="utf-8", errors="replace").read()
            if "/pnq-prototrace.php" not in ch_txt:
                continue
            cname = os.path.basename(ch_path)
            cver = _file_ver(ch_path)
            c_pat = re.compile(rf'(["\']\./{re.escape(cname)})(?:\?[^"\']*)?(["\'])')
            bumped = c_pat.sub(rf'\g<1>?v={cver}\g<2>', new_txt)
            if bumped != new_txt:
                new_txt = bumped
                changed_reasons.append(f"{cname}?v={cver}")

        if new_txt == txt:
            log(f"{os.path.basename(bpath)}: Protocol Inspector data-netid & chunk cache-buster present.", "FIXED")
            continue

        if check_mode or dry_run:
            log(f"{os.path.basename(bpath)}: Needs {', '.join(changed_reasons)} ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
            if check_mode:
                all_ok = False
            continue

        _backup(bpath)
        st_mode = os.stat(bpath).st_mode & 0o777
        _atomic_write_text(bpath, new_txt, mode=st_mode or 0o644)
        log(f"{os.path.basename(bpath)}: Applied {', '.join(changed_reasons)}.", "APPLIED")
    return all_ok


def patch_pi_chunk(root="/", dry_run=False, check_mode=False):
    """Fix ECMP link collision & stale ?list=1 cache inside themes/*/islands/js/chunk.*.js."""
    chunks = sorted(
        p for p in glob.glob(_rp(root, "/opt/unetlab/html/themes/*/islands/js/chunk.*.js"))
        if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
    )
    all_ok = True
    fs_re = re.compile(
        r"for\(const\s+(?P<g>[A-Za-z_$][\w$]*)\s+of\s+(?P<o>[A-Za-z_$][\w$]*)\s*&&\s*(?P=o)\.links\|\|\[\]\)"
        r"(?P<k>[A-Za-z_$][\w$]*)\[(?P<jt>[A-Za-z_$][\w$]*)\((?P=g)\.a_node_id,(?P=g)\.b_node_id\)\]=(?P=g);"
        r"(?P<n>[A-Za-z_$][\w$]*)\s*=\s*(?P=k)"
    )
    find_re = re.compile(
        r"async function\s+(?P<d>[A-Za-z_$][\w$]*)\((?P<o>[A-Za-z_$][\w$]*),(?P<k>[A-Za-z_$][\w$]*)\)\{"
        r"const\s+(?P<g>[A-Za-z_$][\w$]*)\s*=\s*(?P<jt>[A-Za-z_$][\w$]*)\((?P=o),(?P=k)\);"
        r"return\s+(?P<n>[A-Za-z_$][\w$]*)\s*&&\s*(?P=n)\[(?P=g)\]\?\{"
        r"link:(?P=n)\[(?P=g)\],protos:(?P<c>[A-Za-z_$][\w$]*)\}:\(await\s+(?P<i>[A-Za-z_$][\w$]*)\(\),\{link:(?P=n)&&(?P=n)\[(?P=g)\]\|{2}null,protos:(?P=c)\}\)\}"
    )
    xs_re = re.compile(
        r"function\s+(?P<xs>[A-Za-z_$][\w$]*)\((?P<a>[A-Za-z_$][\w$]*)\)\{"
        r"const\s+(?P<n>[A-Za-z_$][\w$]*)=parseInt\((?P=a)\.getAttribute\(\"data-src\"\),10\),"
        r"(?P<c>[A-Za-z_$][\w$]*)=parseInt\((?P=a)\.getAttribute\(\"data-dst\"\),10\);"
        r"isNaN\((?P=n)\)\|\|isNaN\((?P=c)\)\|\|(?P<cs>[A-Za-z_$][\w$]*)\.find\((?P=n),(?P=c)\)"
    )

    for cpath in chunks:
        txt = open(cpath, "r", encoding="utf-8", errors="replace").read()
        if "/pnq-prototrace.php" not in txt:
            continue
        if CHUNK_ECMP_MARKER in txt:
            log(f"{os.path.basename(cpath)}: ECMP link matching & fresh list fix present.", "FIXED")
            continue

        m_fs = fs_re.search(txt)
        m_find = find_re.search(txt)
        m_xs = xs_re.search(txt)
        if not (m_fs and m_find and m_xs):
            log(f"{os.path.basename(cpath)}: Expected chunk functions not matched; skipping cleanly.", "WARN")
            if check_mode:
                all_ok = False
            continue

        if check_mode or dry_run:
            log(f"{os.path.basename(cpath)}: Needs ECMP link & fresh ?list=1 fix ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
            if check_mode:
                all_ok = False
            continue

        new_txt = txt
        new_txt = fs_re.sub(
            rf'{CHUNK_ECMP_MARKER}for(const \g<g> of \g<o>&&\g<o>.links||[])\g<k>[\g<jt>(\g<g>.a_node_id,\g<g>.b_node_id)]=\g<g>,\g<g>.network_id!=null&&(\g<k>["net:"+\g<g>.network_id]=\g<g>);\g<n>=\g<k>',
            new_txt,
            count=1,
        )
        new_txt = find_re.sub(
            r'async function \g<d>(\g<o>,\g<k>,_nid){const \g<g>=\g<jt>(\g<o>,\g<k>);await \g<i>();if(_nid!=null&&_nid!==""&&\g<n>&&\g<n>["net:"+_nid])return{link:\g<n>["net:"+_nid],protos:\g<c>};return{link:\g<n>&&\g<n>[\g<g>]||null,protos:\g<c>}}',
            new_txt,
            count=1,
        )
        new_txt = xs_re.sub(
            r'function \g<xs>(\g<a>){const \g<n>=parseInt(\g<a>.getAttribute("data-src"),10),\g<c>=parseInt(\g<a>.getAttribute("data-dst"),10),_nid=\g<a>.getAttribute("data-netid");isNaN(\g<n>)||isNaN(\g<c>)||\g<cs>.find(\g<n>,\g<c>,_nid)',
            new_txt,
            count=1,
        )
        _backup(cpath)
        st_mode = os.stat(cpath).st_mode & 0o777
        _atomic_write_text(cpath, new_txt, mode=st_mode or 0o644)
        log(f"{os.path.basename(cpath)}: Applied Protocol Inspector ECMP + cache refresh fix.", "APPLIED")
    return all_ok


def patch_pi_css(root="/", dry_run=False, check_mode=False):
    """Prevent .pi-bar button clipping in pnetlab-protocol-inspector.css."""
    files = sorted(
        p for p in glob.glob(_rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-protocol-inspector.css"))
        if os.path.isfile(p) and not p.endswith(".orig")
    )
    override = (
        f"\n{CSS_MARKER}\n"
        ".pi-modal { width: 680px; max-width: 96vw; min-width: 440px; }\n"
        ".pi-bar { min-width: 0; flex-wrap: nowrap; }\n"
        ".pi-btn, .pi-title, .pi-proto, .pi-fsm-badge { flex: 0 0 auto; }\n"
        ".pi-status { flex: 1 1 80px; min-width: 0; overflow: hidden; text-overflow: ellipsis; }\n"
        ".pi-sp { flex: 0 1 8px; min-width: 0; }\n"
    )
    all_ok = True
    for cpath in files:
        txt = open(cpath, "r", encoding="utf-8", errors="replace").read()
        if CSS_MARKER in txt:
            log(f"{os.path.basename(cpath)}: CSS toolbar responsiveness present.", "FIXED")
            continue
        if check_mode or dry_run:
            log(f"{os.path.basename(cpath)}: Needs PI CSS toolbar clipping fix ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
            if check_mode:
                all_ok = False
            continue
        _backup(cpath)
        _atomic_write_text(cpath, txt.rstrip() + override, mode=0o644)
        log(f"{os.path.basename(cpath)}: Applied PI toolbar responsiveness fix.", "APPLIED")
    return all_ok


def deploy_enhancements_js_and_index(root="/", dry_run=False, check_mode=False):
    if not os.path.isfile(ENH_OVERLAY):
        log(f"Missing overlay JS: {ENH_OVERLAY}", "WARN")
        return False

    src_js = open(ENH_OVERLAY, "r", encoding="utf-8").read().replace("\r\n", "\n")
    theme_dirs = sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*")))
    all_ok = True

    for tdir in theme_dirs:
        idx_path = os.path.join(tdir, "index.html")
        if not os.path.isdir(tdir) or not os.path.isfile(idx_path):
            continue
        tname = os.path.basename(tdir)
        dst_js = os.path.join(tdir, "js", "pnetlab-protocol-inspector-enhancements.js")
        cur_js = open(dst_js, "r", encoding="utf-8", errors="replace").read().replace("\r\n", "\n") if os.path.isfile(dst_js) else ""
        if cur_js != src_js:
            if check_mode or dry_run:
                log(f"{dst_js}: Needs PI enhancements JS ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
                if check_mode:
                    all_ok = False
            else:
                if os.path.isfile(dst_js):
                    _backup(dst_js)
                _atomic_write_text(dst_js, src_js, mode=0o644)
                log(f"Deployed {dst_js}.", "APPLIED")
        else:
            log(f"themes/{tname}/js/pnetlab-protocol-inspector-enhancements.js synchronized.", "FIXED")

        js_ver = _file_ver(dst_js) if os.path.isfile(dst_js) else CACHE_VERSION
        css_path = os.path.join(tdir, "css", "pnetlab-protocol-inspector.css")
        css_ver = _file_ver(css_path) if os.path.isfile(css_path) else CACHE_VERSION
        tag = f'<script defer src="/themes/{tname}/js/pnetlab-protocol-inspector-enhancements.js?v={js_ver}"></script>'
        idx_txt = open(idx_path, "r", encoding="utf-8", errors="replace").read()
        new_idx = re.sub(
            r'(/themes/[^/"\'\s>]+/css/pnetlab-protocol-inspector\.css)(?:\?[^"\'\s>]+)?',
            rf"\1?v={css_ver}",
            idx_txt,
        )
        for sh_path in sorted(glob.glob(os.path.join(tdir, "islands", "js", "lab-shell.*.js"))):
            if sh_path.endswith((".orig", ".tmp", ".bak")):
                continue
            sh_ver = _file_ver(sh_path)
            sh_pat = re.compile(rf'(/themes/[^/"\'\s>]+/islands/js/{re.escape(os.path.basename(sh_path))})(?:\?[^"\'\s>]+)?')
            new_idx = sh_pat.sub(rf"\1?v={sh_ver}", new_idx)
        if "pnetlab-protocol-inspector-enhancements.js" not in new_idx:
            if "</body>" in new_idx:
                new_idx = new_idx.replace("</body>", f"  {tag}\n</body>", 1)
            else:
                new_idx = new_idx.rstrip() + f"\n{tag}\n"
        else:
            new_idx = re.sub(
                r'<script[^>]+pnetlab-protocol-inspector-enhancements\.js(?:\?[^"\']*)?[^>]*></script>',
                tag,
                new_idx,
            )

        if new_idx != idx_txt:
            if check_mode or dry_run:
                log(f"themes/{tname}/index.html: Needs PI enhancements script tag ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
                if check_mode:
                    all_ok = False
            else:
                _backup(idx_path)
                _atomic_write_text(idx_path, new_idx, mode=0o644)
                log(f"Registered PI enhancements script in themes/{tname}/index.html.", "APPLIED")
        else:
            log(f"themes/{tname}/index.html: PI enhancements script present.", "FIXED")
    return all_ok


def patch_prototracer_and_decode(root="/", dry_run=False, check_mode=False):
    """Upgrade pnetlab-prototracer.py (PACKET_AUXDATA VLAN) & pnet_protodecode.py (QinQ + IPv6 BGP/OSPFv3)."""
    tpath = _rp(root, "/opt/unetlab/scripts/pnetlab-prototracer.py")
    dpath = _rp(root, "/opt/unetlab/scripts/pnet_protodecode.py")
    all_ok = True

    if os.path.isfile(tpath):
        ttxt = open(tpath, "r", encoding="utf-8", errors="replace").read()
        if TRACER_MARKER in ttxt:
            log("pnetlab-prototracer.py already contains PACKET_AUXDATA VLAN support.", "FIXED")
        else:
            anchors_t = [
                'PACKET_OUTGOING = 4',
                's.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)',
                'self.sel = selectors.DefaultSelector()',
                'pkt, addr = self.sock.recvfrom(SNAPLEN)',
                '            try:\n                evs = self.decode(pkt, len(pkt), dir_ab, now)',
            ]
            if any(ttxt.count(a) != 1 for a in anchors_t):
                log("pnetlab-prototracer.py anchor mismatch; skipping cleanly.", "WARN")
                if check_mode:
                    all_ok = False
            elif check_mode or dry_run:
                log(f"pnetlab-prototracer.py needs PACKET_AUXDATA VLAN recovery ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
                if check_mode:
                    all_ok = False
            else:
                nt = ttxt
                nt = nt.replace(
                    'PACKET_OUTGOING = 4',
                    f'{TRACER_MARKER}\nPACKET_OUTGOING = 4\nSOL_PACKET = 263\nPACKET_AUXDATA = 8\nTP_STATUS_VLAN_VALID = 0x10\nAUXDATA = struct.Struct("=IIIHHHH")\nANC_BUFSIZE = 64\n\ndef _aux_vlan(ancdata):\n    for level, kind, data in ancdata:\n        if level == SOL_PACKET and kind == PACKET_AUXDATA and len(data) >= AUXDATA.size:\n            status, _, _, _, _, tci, _ = AUXDATA.unpack_from(data)\n            if status & TP_STATUS_VLAN_VALID:\n                return tci & 0x0FFF\n    return None',
                    1,
                )
                nt = nt.replace(
                    '    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)',
                    '    try:\n        s.setsockopt(SOL_PACKET, PACKET_AUXDATA, 1)\n    except OSError:\n        pass\n    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)',
                    1,
                )
                nt = nt.replace(
                    '        self.sel = selectors.DefaultSelector()',
                    '        self.sel = selectors.DefaultSelector()\n        self._rxbuf = bytearray(SNAPLEN)',
                    1,
                )
                # Walk drain cleanly using recvmsg_into preserving self._rxbuf
                nt = nt.replace(
                    '                pkt, addr = self.sock.recvfrom(SNAPLEN)',
                    '                wirelen, anc, _, addr = self.sock.recvmsg_into([self._rxbuf], ANC_BUFSIZE, socket.MSG_TRUNC)\n                pkt = bytes(self._rxbuf[:min(wirelen, SNAPLEN)])\n                vlan_id = _aux_vlan(anc)',
                    1,
                )
                nt = nt.replace(
                    '            try:\n                evs = self.decode(pkt, len(pkt), dir_ab, now)',
                    '            try:\n                evs = self.decode(pkt, len(pkt), dir_ab, now)\n                if vlan_id is not None:\n                    for _e in evs:\n                        _e.setdefault("fields", {}).setdefault("vlan", str(vlan_id))',
                    1,
                )
                _backup(tpath)
                st_m = os.stat(tpath).st_mode & 0o777
                _atomic_write_text(tpath, nt, mode=st_m or 0o755, www_chown=False)
                log("Patched pnetlab-prototracer.py with PACKET_AUXDATA VLAN tag recovery.", "APPLIED")

    if os.path.isfile(dpath):
        dtxt = open(dpath, "r", encoding="utf-8", errors="replace").read()
        if DECODE_MARKER in dtxt:
            log("pnet_protodecode.py already contains QinQ & dual-stack IPv6 decoding.", "FIXED")
        else:
            req_d = [
                'def _ip_tcp(pkt):',
                'def _ipv4(pkt):',
                'def _llc_base(pkt):',
                'def decode_ospf(pkt, wirelen, dir_ab, ts):',
            ]
            if any(a not in dtxt for a in req_d):
                log("pnet_protodecode.py anchor mismatch; skipping cleanly.", "WARN")
                if check_mode:
                    all_ok = False
            elif check_mode or dry_run:
                log(f"pnet_protodecode.py needs QinQ + IPv6 (BGP/OSPFv3) support ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
                if check_mode:
                    all_ok = False
            else:
                nd = dtxt
                helper_v6 = (
                    f"{DECODE_MARKER}\n"
                    "def _unwrap_vlan(pkt):\n"
                    "    if len(pkt) < 14:\n"
                    "        return 0, 14, []\n"
                    "    eth = struct.unpack_from('!H', pkt, 12)[0]\n"
                    "    off = 14\n"
                    "    vids = []\n"
                    "    while eth in (0x8100, 0x88A8, 0x9100) and len(pkt) >= off + 4 and len(vids) < 2:\n"
                    "        vids.append(struct.unpack_from('!H', pkt, off)[0] & 0x0FFF)\n"
                    "        eth = struct.unpack_from('!H', pkt, off + 2)[0]\n"
                    "        off += 4\n"
                    "    return eth, off, vids\n\n"
                    "def _ipv6_hdr(pkt, off):\n"
                    "    if len(pkt) < off + 40 or (pkt[off] >> 4) != 6:\n"
                    "        return None\n"
                    "    proto = pkt[off + 6]\n"
                    "    src = socket.inet_ntop(socket.AF_INET6, pkt[off + 8:off + 24])\n"
                    "    dst = socket.inet_ntop(socket.AF_INET6, pkt[off + 24:off + 40])\n"
                    "    plen = struct.unpack_from('!H', pkt, off + 4)[0]\n"
                    "    l4off = off + 40\n"
                    "    for _ in range(8):\n"
                    "        if proto in (0, 43, 60) and len(pkt) >= l4off + 2:\n"
                    "            proto, sz = pkt[l4off], (pkt[l4off + 1] + 1) * 8\n"
                    "        elif proto == 44 and len(pkt) >= l4off + 8:\n"
                    "            proto, sz = pkt[l4off], 8\n"
                    "        elif proto == 51 and len(pkt) >= l4off + 2:\n"
                    "            proto, sz = pkt[l4off], (pkt[l4off + 1] + 2) * 4\n"
                    "        else:\n"
                    "            break\n"
                    "        if len(pkt) < l4off + sz:\n"
                    "            break\n"
                    "        l4off += sz\n"
                    "    return proto, src, dst, l4off, max(0, plen - (l4off - (off + 40)))\n\n"
                )
                old_iptcp = (
                    'def _ip_tcp(pkt):\n'
                    '    """Return (src, dst, sport, dport, flags, payload_off, payload_len) for a\n'
                    '    TCP/IPv4 frame (handles one 802.1Q tag), else None. flags = TCP flag byte."""\n'
                    '    try:\n'
                    '        eth = struct.unpack_from("!H", pkt, 12)[0]\n'
                    '        off = 14\n'
                    '        if eth == 0x8100:                          # 802.1Q\n'
                    '            eth = struct.unpack_from("!H", pkt, 16)[0]\n'
                    '            off = 18\n'
                    '        if eth != 0x0800 or len(pkt) < off + 20:   # IPv4 only in v1\n'
                    '            return None\n'
                    '        if pkt[off + 9] != 6:                      # TCP\n'
                    '            return None\n'
                    '        ihl = (pkt[off] & 0x0F) * 4\n'
                    '        tot = struct.unpack_from("!H", pkt, off + 2)[0]\n'
                    '        src = socket.inet_ntop(socket.AF_INET, pkt[off + 12:off + 16])\n'
                    '        dst = socket.inet_ntop(socket.AF_INET, pkt[off + 16:off + 20])\n'
                    '        t = off + ihl                              # TCP header start\n'
                    '        if len(pkt) < t + 20:\n'
                    '            return None\n'
                    '        sport, dport = struct.unpack_from("!HH", pkt, t)\n'
                    '        doff = (pkt[t + 12] >> 4) * 4\n'
                    '        flags = pkt[t + 13]\n'
                    '        payload_off = t + doff\n'
                    '        # IP total length is authoritative for payload size (the capture is\n'
                    '        # snaplen-truncated, so len(pkt) undercounts a full segment).\n'
                    '        payload_len = max(0, tot - ihl - doff)\n'
                    '        return src, dst, sport, dport, flags, payload_off, payload_len\n'
                    '    except Exception:\n'
                    '        return None'
                )
                new_iptcp = helper_v6 + (
                    'def _ip_tcp(pkt):\n'
                    '    """Return (src, dst, sport, dport, flags, payload_off, payload_len) for TCP over IPv4 or IPv6 (handles 802.1Q/QinQ)."""\n'
                    '    try:\n'
                    '        eth, off, _ = _unwrap_vlan(pkt)\n'
                    '        if eth == 0x0800 and len(pkt) >= off + 20:\n'
                    '            if pkt[off + 9] != 6:\n'
                    '                return None\n'
                    '            ihl = (pkt[off] & 0x0F) * 4\n'
                    '            tot = struct.unpack_from("!H", pkt, off + 2)[0]\n'
                    '            src = socket.inet_ntop(socket.AF_INET, pkt[off + 12:off + 16])\n'
                    '            dst = socket.inet_ntop(socket.AF_INET, pkt[off + 16:off + 20])\n'
                    '            t = off + ihl\n'
                    '            l4len = max(0, tot - ihl)\n'
                    '        elif eth == 0x86DD:\n'
                    '            v6 = _ipv6_hdr(pkt, off)\n'
                    '            if not v6 or v6[0] != 6:\n'
                    '                return None\n'
                    '            _, src, dst, t, l4len = v6\n'
                    '        else:\n'
                    '            return None\n'
                    '        if len(pkt) < t + 20:\n'
                    '            return None\n'
                    '        sport, dport = struct.unpack_from("!HH", pkt, t)\n'
                    '        doff = (pkt[t + 12] >> 4) * 4\n'
                    '        flags = pkt[t + 13]\n'
                    '        return src, dst, sport, dport, flags, t + doff, max(0, l4len - doff)\n'
                    '    except Exception:\n'
                    '        return None'
                )
                if old_iptcp not in nd:
                    log("pnet_protodecode.py _ip_tcp block not matched; skipping cleanly.", "WARN")
                    return False
                nd = nd.replace(old_iptcp, new_iptcp, 1)

                old_ipv4 = (
                    'def _ipv4(pkt):\n'
                    '    """(ip_off, ihl, ip_proto, src, dst) for an IPv4 frame (one 802.1Q tag), else\n'
                    '    None. ip_off = start of the IPv4 header."""\n'
                    '    try:\n'
                    '        et = struct.unpack_from("!H", pkt, 12)[0]\n'
                    '        off = 14\n'
                    '        if et == 0x8100:\n'
                    '            et = struct.unpack_from("!H", pkt, 16)[0]\n'
                    '            off = 18\n'
                    '        if et != 0x0800 or len(pkt) < off + 20:\n'
                    '            return None\n'
                    '        ihl = (pkt[off] & 0x0F) * 4\n'
                    '        src = socket.inet_ntop(socket.AF_INET, pkt[off + 12:off + 16])\n'
                    '        dst = socket.inet_ntop(socket.AF_INET, pkt[off + 16:off + 20])\n'
                    '        return off, ihl, pkt[off + 9], src, dst\n'
                    '    except Exception:\n'
                    '        return None\n\n\n'
                    'def _llc_base(pkt):\n'
                    '    """Offset of the 802.2 LLC header (after eth + one optional 802.1Q tag)."""\n'
                    '    if len(pkt) < 14:\n'
                    '        return None\n'
                    '    return 18 if struct.unpack_from("!H", pkt, 12)[0] == 0x8100 else 14'
                )
                new_ipv4 = (
                    'def _ipv4(pkt):\n'
                    '    try:\n'
                    '        et, off, _ = _unwrap_vlan(pkt)\n'
                    '        if et != 0x0800 or len(pkt) < off + 20:\n'
                    '            return None\n'
                    '        ihl = (pkt[off] & 0x0F) * 4\n'
                    '        src = socket.inet_ntop(socket.AF_INET, pkt[off + 12:off + 16])\n'
                    '        dst = socket.inet_ntop(socket.AF_INET, pkt[off + 16:off + 20])\n'
                    '        return off, ihl, pkt[off + 9], src, dst\n'
                    '    except Exception:\n'
                    '        return None\n\n\n'
                    'def _llc_base(pkt):\n'
                    '    if len(pkt) < 14:\n'
                    '        return None\n'
                    '    _, off, _ = _unwrap_vlan(pkt)\n'
                    '    return off'
                )
                if old_ipv4 not in nd:
                    log("pnet_protodecode.py _ipv4 block not matched; skipping cleanly.", "WARN")
                    return False
                nd = nd.replace(old_ipv4, new_ipv4, 1)

                # Add OSPFv3 (IPv6 proto 89) handling cleanly inside decode_ospf
                old_ospf_head = (
                    'def decode_ospf(pkt, wirelen, dir_ab, ts):\n'
                    '    try:\n'
                    '        info = _ipv4(pkt)\n'
                    '        if not info or info[2] != 89:\n'
                    '            return []\n'
                    '        off, ihl, _proto, src, dst = info\n'
                    '        o = off + ihl\n'
                    '        if len(pkt) < o + 24:\n'
                    '            return []\n'
                    '        otype = pkt[o + 1]\n'
                    '        rid = socket.inet_ntop(socket.AF_INET, pkt[o + 4:o + 8])\n'
                    '        area = socket.inet_ntop(socket.AF_INET, pkt[o + 8:o + 12])\n'
                    '        label = OSPF_TYPES.get(otype, "type %d" % otype)\n'
                    '        fields = {"router_id": rid, "area": area}\n'
                    '        b = o + 24'
                )
                new_ospf_head = (
                    'def decode_ospf(pkt, wirelen, dir_ab, ts):\n'
                    '    try:\n'
                    '        eth, uoff, vids = _unwrap_vlan(pkt)\n'
                    '        if eth == 0x0800:\n'
                    '            info = _ipv4(pkt)\n'
                    '            if not info or info[2] != 89:\n'
                    '                return []\n'
                    '            o = info[0] + info[1]\n'
                    '            ver = 2\n'
                    '            hdr_len = 24\n'
                    '        elif eth == 0x86DD:\n'
                    '            v6 = _ipv6_hdr(pkt, uoff)\n'
                    '            if not v6 or v6[0] != 89:\n'
                    '                return []\n'
                    '            o = v6[3]\n'
                    '            ver = 3\n'
                    '            hdr_len = 16\n'
                    '        else:\n'
                    '            return []\n'
                    '        if len(pkt) < o + hdr_len:\n'
                    '            return []\n'
                    '        otype = pkt[o + 1]\n'
                    '        rid = socket.inet_ntop(socket.AF_INET, pkt[o + 4:o + 8])\n'
                    '        area = socket.inet_ntop(socket.AF_INET, pkt[o + 8:o + 12])\n'
                    '        label = OSPF_TYPES.get(otype, "type %d" % otype)\n'
                    '        fields = {"version": "OSPFv%d" % ver, "router_id": rid, "area": area}\n'
                    '        if vids:\n'
                    '            fields["vlan"] = ".".join(str(v) for v in vids)\n'
                    '        b = o + hdr_len'
                )
                if old_ospf_head not in nd:
                    log("pnet_protodecode.py decode_ospf block not matched; skipping cleanly.", "WARN")
                    return False
                nd = nd.replace(old_ospf_head, new_ospf_head, 1)

                # Attach optional VLAN field onto OSPFv3 Hello/DBD difference guard
                extra_anchors = [
                    'if otype == 1 and len(pkt) >= b + 20:                 # Hello',
                    '        elif otype == 2 and len(pkt) >= b + 8:                # DBD\n            flags = pkt[b + 3]',
                    '        def ev(proto, kind, label, detail, severity="info", fields=None):\n'
                    '            events.append({"ts": ts, "dir": d, "proto": proto, "kind": kind,\n'
                    '                           "label": label, "detail": detail,\n'
                    '                           "severity": severity, "fields": fields or {}})',
                    '    fn = _STATELESS.get(proto)\n'
                    '    if fn is None:\n'
                    '        raise ValueError("unknown proto %s" % proto)\n'
                    '    return fn',
                ]
                if any(nd.count(a) != 1 for a in extra_anchors):
                    log("pnet_protodecode.py OSPFv3/VLAN wrapper anchor mismatch; skipping write cleanly.", "WARN")
                    return False
                nd = nd.replace(
                    'if otype == 1 and len(pkt) >= b + 20:                 # Hello',
                    'if otype == 1 and ver == 3 and len(pkt) >= b + 20:\n'
                    '            hello = struct.unpack_from("!H", pkt, b + 8)[0]\n'
                    '            dead = struct.unpack_from("!H", pkt, b + 10)[0]\n'
                    '            dr = socket.inet_ntop(socket.AF_INET, pkt[b + 12:b + 16])\n'
                    '            bdr = socket.inet_ntop(socket.AF_INET, pkt[b + 16:b + 20])\n'
                    '            fields.update({"hello_interval": hello, "dead_interval": dead, "DR": dr, "BDR": bdr})\n'
                    '            detail = "OSPFv3 Hello (IPv6) — router-id %s, DR %s, hello %ds / dead %ds." % (rid, dr, hello, dead)\n'
                    '            sev = "good"\n'
                    '        elif otype == 1 and ver == 2 and len(pkt) >= b + 20:                 # Hello',
                    1,
                )
                nd = nd.replace(
                    '        elif otype == 2 and len(pkt) >= b + 8:                # DBD\n            flags = pkt[b + 3]',
                    '        elif otype == 2 and len(pkt) >= (b + 12 if ver == 3 else b + 8):                # DBD\n            flags = pkt[b + (7 if ver == 3 else 3)]',
                    1,
                )
                nd = nd.replace(
                    '        def ev(proto, kind, label, detail, severity="info", fields=None):\n'
                    '            events.append({"ts": ts, "dir": d, "proto": proto, "kind": kind,\n'
                    '                           "label": label, "detail": detail,\n'
                    '                           "severity": severity, "fields": fields or {}})',
                    '        _, _, _vids = _unwrap_vlan(pkt)\n'
                    '        def ev(proto, kind, label, detail, severity="info", fields=None):\n'
                    '            flds = dict(fields) if fields else {}\n'
                    '            if _vids and "vlan" not in flds:\n'
                    '                flds["vlan"] = ".".join(str(v) for v in _vids)\n'
                    '            events.append({"ts": ts, "dir": d, "proto": proto, "kind": kind,\n'
                    '                           "label": label, "detail": detail,\n'
                    '                           "severity": severity, "fields": flds})',
                    1,
                )
                nd = nd.replace(
                    '    fn = _STATELESS.get(proto)\n'
                    '    if fn is None:\n'
                    '        raise ValueError("unknown proto %s" % proto)\n'
                    '    return fn',
                    '    fn = _STATELESS.get(proto)\n'
                    '    if fn is None:\n'
                    '        raise ValueError("unknown proto %s" % proto)\n'
                    '    def _wrapped(pkt, wirelen, dir_ab, ts):\n'
                    '        evs = fn(pkt, wirelen, dir_ab, ts)\n'
                    '        _, _, _vids = _unwrap_vlan(pkt)\n'
                    '        if _vids and evs:\n'
                    '            vstr = ".".join(str(v) for v in _vids)\n'
                    '            for _e in evs:\n'
                    '                _e.setdefault("fields", {}).setdefault("vlan", vstr)\n'
                    '        return evs\n'
                    '    return _wrapped',
                    1,
                )
                _backup(dpath)
                st_m = os.stat(dpath).st_mode & 0o777
                _atomic_write_text(dpath, nd, mode=st_m or 0o755, www_chown=False)
                log("Patched pnet_protodecode.py (QinQ + IPv6 BGP & OSPFv3).", "APPLIED")
    return all_ok


def rollback(root="/", dry_run=False):
    patterns = [
        _rp(root, "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js.orig"),
        _rp(root, "/opt/unetlab/html/themes/*/islands/js/chunk.*.js.orig"),
        _rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-protocol-inspector.css.orig"),
        _rp(root, "/opt/unetlab/html/themes/*/index.html.orig"),
        _rp(root, "/opt/unetlab/scripts/pnetlab-prototracer.py.orig"),
        _rp(root, "/opt/unetlab/scripts/pnet_protodecode.py.orig"),
    ]
    restored = 0
    for pat in patterns:
        for bak in sorted(glob.glob(pat)):
            tgt = bak[:-5]
            # Never clobber Rack View's chunk.*.js.orig during Protocol Inspector rollback
            if "chunk." in os.path.basename(bak) and os.path.isfile(tgt):
                try:
                    if CHUNK_ECMP_MARKER not in open(tgt, "r", encoding="utf-8", errors="ignore").read():
                        continue
                except OSError:
                    continue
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
    for js_file in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/js/pnetlab-protocol-inspector-enhancements.js"))):
        if os.path.isfile(js_file) and not os.path.exists(js_file + ".orig"):
            if not dry_run:
                os.remove(js_file)
            restored += 1
    log(f"Protocol Inspector patch rollback complete ({restored} item(s)).", "INFO")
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

    ok2 = patch_pi_chunk(root=root, dry_run=dry_run, check_mode=check_mode)
    ok1 = patch_lab_shell(root=root, dry_run=dry_run, check_mode=check_mode)
    ok3 = patch_pi_css(root=root, dry_run=dry_run, check_mode=check_mode)
    ok4 = deploy_enhancements_js_and_index(root=root, dry_run=dry_run, check_mode=check_mode)
    ok5 = patch_prototracer_and_decode(root=root, dry_run=dry_run, check_mode=check_mode)

    sys.exit(0 if (ok1 and ok2 and ok3 and ok4 and ok5) else 1)


if __name__ == "__main__":
    main()
