#!/usr/bin/env python3
"""patch-rack-view.py — Universal Rack View Fixes & Enhancements for Any PNetLab VM.
Maintained in Azam/Patches/scripts/ (supports --dry-run, --check, --rollback, --root <dir>).

Universal Fixes (Any Theme, Dark & Light/Solarized, Standalone or Cluster, Future .deb Releases):
  1. RK-BUG-01: Raise #pnq-rack-panel z-index (>= 100095) and clamp drag Y >= 58px below Undo/Notification bars
  2. RK-BUG-02: Light / Solarized theme readability for Rack View canvas & SVG elements + pnetlab-topology-overlay.css
  3. RK-BUG-03: Extend pnet_racklayout.py classify() (FRR, VyOS, cEOS, SR Linux/TiMOS, MikroTik, SONiC, Linux, VPCS) & multi-slot ordering
  4. RK-BUG-04: Scope pnq_rack_map / pnq_rack_extra localStorage per lab via window.__pnqRkKey (zero cross-lab collision)
  5. RK-BUG-05: Deploy pnetlab-rack-view-enhancements.js (Auto-Group by Role, Live Filter, Download SVG, Copy MD, Maximize, Esc)
"""

import glob
import hashlib
import os
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
AZAM_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
ENH_OVERLAY = os.path.join(AZAM_DIR, "overlays", "pnetlab-rack-view-enhancements.js")

CHUNK_MARKER = "/* AZAM-PATCH:RK-CHUNK */"
CHUNK_V2_MARKER = "/* AZAM-PATCH:RK-CHUNK-V2 */"
CSS_MARKER = "/* AZAM-PATCH:RK-CSS */"
CSS_V2_MARKER = "/* AZAM-PATCH:RK-CSS-V2 */"
PY_MARKER = "# AZAM-PATCH:RK-PY"
PY_V2_MARKER = "# AZAM-PATCH:RK-PY-V2"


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


def patch_rack_chunk(root="/", dry_run=False, check_mode=False):
    """Dynamically locate Rack View chunk.*.js containing 'pnq-rack-panel', clamp drag top>=58px, and scope storage per lab."""
    chunks = sorted(
        p for p in glob.glob(_rp(root, "/opt/unetlab/html/themes/*/islands/js/chunk.*.js"))
        if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
    )
    target_chunks = [p for p in chunks if '"pnq-rack-panel"' in open(p, "r", encoding="utf-8", errors="replace").read()]
    if not target_chunks:
        return True

    drag_re = re.compile(r"(Math\.max\()0(,Math\.min\([A-Za-z_$]\w*\.clientY-[A-Za-z_$]\w*,window\.innerHeight-28\)\))")
    tab_re = re.compile(
        r"""const\s+([A-Za-z_$]\w*)=window\.open\("","_blank"\);\1&&\(\1\.document\.write\('<!doctype html><title>Rack View</title><body style="[^"]*background:#0f1115[^"]*">'\+([A-Za-z_$]\w*\._lastSvg)\+"</body>"\),\1\.document\.close\(\)\)"""
    )
    get_re = re.compile(r"localStorage\.getItem\(([A-Za-z_$]\w*)\)")
    set_re = re.compile(r"localStorage\.setItem\(([A-Za-z_$]\w*),")

    all_ok = True
    for cpath in target_chunks:
        with open(cpath, "r", encoding="utf-8", errors="replace") as f:
            src = f.read()
        if CHUNK_MARKER in src and CHUNK_V2_MARKER in src:
            log(f"{os.path.basename(cpath)}: Already contains RK-CHUNK V2 patches.", "FIXED")
            continue
        if check_mode:
            log(f"{os.path.basename(cpath)}: Missing RK-CHUNK V2 patches (--check failed).", "WARN")
            all_ok = False
            continue
        if dry_run:
            log(f"{os.path.basename(cpath)}: Would patch drag clamp, themed Open-in-tab & per-lab localStorage scoping.", "INFO")
            continue

        new_src = src
        if CHUNK_MARKER not in new_src:
            new_src, ndrag = drag_re.subn(r"\g<1>58\2", new_src, count=1)
            new_src, nget = get_re.subn(r"localStorage.getItem((window.__pnqRkKey?window.__pnqRkKey(\1):\1))", new_src)
            new_src, nset = set_re.subn(r"localStorage.setItem((window.__pnqRkKey?window.__pnqRkKey(\1):\1),", new_src)
            if ndrag == 0 or nget == 0 or nset == 0:
                log(f"{os.path.basename(cpath)}: Partial match (drag={ndrag}, get={nget}, set={nset}); skipping unsafe chunk rewrite.", "WARN")
                all_ok = False
                continue
            new_src = CHUNK_MARKER + "\n" + new_src

        if CHUNK_V2_MARKER not in new_src:
            new_src, ntab = tab_re.subn(
                lambda m: (
                    f'if(window.__pnqRkOpenTab){{window.__pnqRkOpenTab({m.group(2)});return}}'
                    f'const {m.group(1)}=window.open("","_blank");{m.group(1)}&&({m.group(1)}.document.write('
                    f'\'<!doctype html><title>Rack View</title><body style="margin:0;background:#0f1115;display:flex;justify-content:center;padding:24px;">\'+{m.group(2)}+"</body>"),{m.group(1)}.document.close())'
                ),
                new_src,
                count=1,
            )
            if ntab == 0:
                log(f"{os.path.basename(cpath)}: Open-in-tab snippet did not match; skipping V2 marker.", "WARN")
                all_ok = False
                continue
            else:
                new_src = CHUNK_V2_MARKER + "\n" + new_src

        _backup(cpath)
        _atomic_write_text(cpath, new_src)
        log(f"{os.path.basename(cpath)}: Patched drag clamp, themed Open-in-tab & per-lab rack storage.", "APPLIED")
    return all_ok


def patch_css(root="/", dry_run=False, check_mode=False):
    """Raise #pnq-rack-panel z-index above top-right pills and ensure theme-aware canvas background."""
    css_files = sorted(
        p for p in glob.glob(_rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-topology-overlay.css"))
        if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
    )
    if not css_files:
        return True

    all_ok = True
    for cpath in css_files:
        with open(cpath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        if CSS_MARKER in content and CSS_V2_MARKER in content:
            log(f"{cpath}: Already contains RK-CSS V2 fixes.", "FIXED")
            continue
        if check_mode:
            log(f"{cpath}: Missing RK-CSS V2 fixes (--check failed).", "WARN")
            all_ok = False
            continue
        if dry_run:
            log(f"{cpath}: Would apply RK-CSS V2 fixes.", "INFO")
            continue

        _backup(cpath)
        if CSS_MARKER in content:
            content = re.sub(rf"\n?{re.escape(CSS_MARKER)}[\s\S]*?(?=\n/\* AZAM-PATCH:|\Z)", "", content)
        add_css = f"""
{CSS_MARKER}
{CSS_V2_MARKER}
#pnq-rack-panel {{ z-index: 100095 !important; max-width: calc(100vw - 24px); max-height: calc(100vh - 76px); }}
body:not(.pnq-dark) #pnq-rack-panel .pnq-rack-canvas,
html.pnq-light #pnq-rack-panel .pnq-rack-canvas,
.pnq-theme-light #pnq-rack-panel .pnq-rack-canvas {{
  background: var(--pnq-canvas-bg, #f8fafc);
  border: 1px solid var(--pnq-panel-border, #cbd5e1);
}}
"""
        _atomic_write_text(cpath, content + add_css)
        log(f"{cpath}: Patched Rack View V2 z-index & Theme-var CSS.", "APPLIED")
    return all_ok


def patch_frontend_enhancements(root="/", dry_run=False, check_mode=False):
    """Deploy pnetlab-rack-view-enhancements.js + dynamic SHA-8 cache-busters into themes/*/index.html."""
    if not os.path.isfile(ENH_OVERLAY):
        log(f"Missing overlay JS: {ENH_OVERLAY}", "WARN")
        return False

    theme_dirs = sorted(
        d for d in glob.glob(_rp(root, "/opt/unetlab/html/themes/*"))
        if os.path.isdir(d) and os.path.isdir(os.path.join(d, "islands", "js"))
    )
    if not theme_dirs:
        return True

    with open(ENH_OVERLAY, "r", encoding="utf-8") as f:
        src_js = f.read()
    enh_ver = _file_ver(ENH_OVERLAY)

    all_ok = True
    for tdir in theme_dirs:
        theme = os.path.basename(tdir)
        dst_js = os.path.join(tdir, "js", "pnetlab-rack-view-enhancements.js")
        js_ok = os.path.isfile(dst_js) and open(dst_js, "r", encoding="utf-8", errors="replace").read() == src_js
        if not js_ok:
            if check_mode:
                log(f"{theme}: pnetlab-rack-view-enhancements.js out of date (--check failed).", "WARN")
                all_ok = False
            elif dry_run:
                log(f"{theme}: Would sync pnetlab-rack-view-enhancements.js.", "INFO")
            else:
                _atomic_write_text(dst_js, src_js)
                log(f"Deployed {dst_js}.", "APPLIED")
        else:
            log(f"themes/{theme}/js/pnetlab-rack-view-enhancements.js synchronized.", "FIXED")

        idx = os.path.join(tdir, "index.html")
        if os.path.isfile(idx):
            with open(idx, "r", encoding="utf-8", errors="replace") as f:
                html = f.read()

            rk_chunks = sorted(
                p for p in glob.glob(os.path.join(tdir, "islands", "js", "chunk.*.js"))
                if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
                and '"pnq-rack-panel"' in open(p, "r", encoding="utf-8", errors="replace").read()
            )
            css_file = os.path.join(tdir, "css", "pnetlab-topology-overlay.css")
            css_ver = _file_ver(css_file) if os.path.isfile(css_file) else enh_ver

            new_html = re.sub(
                r'(pnetlab-topology-overlay\.css)(?:\?v=[^"\'\s<>]+)?',
                rf'\1?v={css_ver}',
                html,
            )
            if rk_chunks:
                cfile = os.path.basename(rk_chunks[-1])
                cver = _file_ver(rk_chunks[-1])
                new_html = re.sub(
                    rf'({re.escape(cfile)})(?:\?v=[^"\'\s<>]+)?',
                    rf'\1?v={cver}',
                    new_html,
                )
                # Rack View chunk is dynamically imported from lab-shell.*.js (not index.html)
                ls_files = sorted(
                    p for p in glob.glob(os.path.join(tdir, "islands", "js", "lab-shell.*.js"))
                    if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
                )
                for ls_p in ls_files:
                    ls_txt = open(ls_p, "r", encoding="utf-8", errors="replace").read()
                    ls_new = re.sub(
                        rf'(\./{re.escape(cfile)})(?:\?v=[^"\'\s<>)]+)?',
                        rf'\1?v={cver}',
                        ls_txt,
                    )
                    if ls_new != ls_txt:
                        if check_mode:
                            log(f"{os.path.basename(ls_p)}: missing Rack View chunk ?v={cver} cache-buster (--check failed).", "WARN")
                            all_ok = False
                            continue
                        if not dry_run:
                            _backup(ls_p)
                            _atomic_write_text(ls_p, ls_new)
                        ls_name = os.path.basename(ls_p)
                        ls_ver = _file_ver(ls_p)
                        new_html = re.sub(
                            rf'({re.escape(ls_name)})(?:\?v=[^"\'\s<>]+)?',
                            rf'\1?v={ls_ver}',
                            new_html,
                        )

            tag = f'<script src="/themes/{theme}/js/pnetlab-rack-view-enhancements.js?v={enh_ver}"></script>'
            if "pnetlab-rack-view-enhancements.js" in new_html:
                new_html = re.sub(
                    r'<script[^>]+src=["\']/themes/[^"\']+/js/pnetlab-rack-view-enhancements\.js(?:\?[^"\']*)?["\'][^>]*></script>',
                    tag,
                    new_html,
                )
            elif "</body>" in new_html:
                new_html = new_html.replace("</body>", f"  {tag}\n</body>", 1)

            if new_html != html:
                if check_mode:
                    log(f"themes/{theme}/index.html: Rack enhancements tag or cache-buster drift (--check failed).", "WARN")
                    all_ok = False
                elif dry_run:
                    log(f"themes/{theme}/index.html: Would update RK enhancements tag & cache-busters.", "INFO")
                else:
                    _backup(idx)
                    _atomic_write_text(idx, new_html)
                    log(f"themes/{theme}/index.html: Registered RK enhancements script (?v={enh_ver}).", "APPLIED")
            else:
                log(f"themes/{theme}/index.html: RK enhancements script present.", "FIXED")
    return all_ok


def patch_racklayout(root="/", dry_run=False, check_mode=False):
    """Upgrade pnet_racklayout.py classify() (incl. FTD/FMC/SD-WAN/WLC/ISE/BIG-IP/Windows), mgmt port separation & multi-slot ordering."""
    rpath = _rp(root, "/opt/unetlab/scripts/pnet_racklayout.py")
    if not os.path.isfile(rpath):
        return True
    with open(rpath, "r", encoding="utf-8", errors="replace") as f:
        src = f.read()
    if PY_V2_MARKER in src:
        log("pnet_racklayout.py already contains universal RK-PY V2 extensions.", "FIXED")
        return True
    if check_mode:
        log("pnet_racklayout.py missing universal RK-PY V2 extensions (--check failed).", "WARN")
        return False
    if dry_run:
        log("Would upgrade pnet_racklayout.py classify(), mgmt port separation & multi-slot placement.", "INFO")
        return True

    new_src = src

    v2_head_extra = '''    if "ftd" in hay or "firepower" in hay:
        return ("Cisco FTD", "firewall", "#d9534f")
    if "fmc" in hay:
        return ("Cisco FMC", "generic", "#c9302c")
    if "pfsense" in hay:
        return ("pfSense", "firewall", "#2b5c8f")
    if "opnsense" in hay:
        return ("OPNsense", "firewall", "#d94f00")
    if "bigip" in hay or t == "f5" or "f5-" in t:
        return ("F5 BIG-IP", "firewall", "#e4002b")
    if "catc8k" in t or "dnac" in hay:
        return ("Catalyst Center", "generic", "#2563eb")
    if "c9800" in hay or re.search(r"\\bwlc\\b", hay):
        return ("WLC 9800", "switch", "#0284c7")
    if any(k in hay for k in ("catvedge", "vmanage", "vsmart", "vbond", "vedge", "sdwan")):
        return ("SD-WAN", "router", "#0d9488")
    if re.search(r"\\bise\\b", hay) or t.startswith("ise"):
        return ("Cisco ISE", "generic", "#15803d")
    if t.startswith("win") or "windows" in hay:
        return ("Windows", "generic", None)
'''

    if PY_MARKER in new_src:
        anchor_fw = '    if "checkpoint" in hay or "cpsg" in hay or "gaia" in hay:\n        return ("Check Point", "firewall", "#c0398b")\n'
        if anchor_fw not in new_src:
            log("Could not match Check Point anchor in pnet_racklayout.py", "WARN")
            return False
        new_src = new_src.replace(anchor_fw, anchor_fw + f"    {PY_V2_MARKER}\n" + v2_head_extra, 1)
    else:
        old_classify_tail = '''    if "veos" in t or "arista" in hay:
        return ("Arista", "switch", None)
    if "vmx" in t or "vqfx" in t or "juniper" in hay or "junos" in hay:
        return ("Juniper", "router", None)

    if "sw" in t or "switch" in hay:
        return ("Switch", "switch", None)
    return ("Node", "generic", None)'''

        new_classify_tail = f'''    {PY_MARKER}
    {PY_V2_MARKER}
''' + v2_head_extra + '''    if "veos" in t or "ceos" in hay or "arista" in hay:
        return ("Arista", "switch", None)
    if "sonic" in hay:
        return ("SONiC", "switch", None)
    if "vmx" in t or "vqfx" in t or "juniper" in hay or "junos" in hay:
        return ("Juniper", "router", None)
    if "srlinux" in hay or "sr-linux" in hay:
        return ("SR Linux", "router", None)
    if "timos" in hay or "sros" in hay or "vsim" in hay or "nokia" in hay:
        return ("Nokia SROS", "router", None)
    if "frr" in hay:
        return ("FRR", "router", None)
    if "vyos" in hay:
        return ("VyOS", "router", None)
    if "mikrotik" in hay or "routeros" in hay or re.search(r"\\bchr\\b", hay):
        return ("MikroTik", "router", None)
    if "vpcs" in hay:
        return ("VPCS", "generic", None)
    if any(k in hay for k in ("linux", "ubuntu", "debian", "alpine", "netdevops")):
        return ("Linux", "generic", None)

    if "sw" in t or "switch" in hay:
        return ("Switch", "switch", None)
    return ("Node", "generic", None)'''
        if old_classify_tail not in new_src:
            log("Could not match classify() tail in pnet_racklayout.py", "WARN")
            return False
        new_src = new_src.replace(old_classify_tail, new_classify_tail, 1)

    mgmt_slot_assign = '''    used = {}                                   # slot -> interface record
    if_to_slot = {}
    next_free = 0
    # RK-V2: Place management interfaces (mgmt0, fxp0, em0, Management1) cleanly after data-plane ports.
    def _is_mgmt(name):
        return bool(re.match(r"^(?:mgmt|fxp|em|management)\\d*", (name or "").lower()))

    data_ifs = [it for it in ifaces if not _is_mgmt(it.get("name", ""))]
    mgmt_ifs = [it for it in ifaces if _is_mgmt(it.get("name", ""))]

    slash_nums = [re.findall(r"\\d+", it.get("name", "")) for it in data_ifs]
    multi_majors = len(set(int(ns[-2]) for ns in slash_nums if len(ns) >= 2)) > 1
    major_stride = (max((int(ns[-1]) for ns in slash_nums if ns), default=3) + 1) if multi_majors else 0
    if multi_majors and major_stride < 4:
        major_stride = 4
    seen_majors = sorted(set(int(ns[-2]) for ns in slash_nums if len(ns) >= 2))
    first_major = seen_majors[0] if seen_majors else 0

    for it in sorted(data_ifs, key=lambda x: _natkey(x.get("name", ""))):
        nm = it.get("name", "")
        ns = re.findall(r"\\d+", nm)
        if multi_majors and len(ns) >= 2:
            slot = (int(ns[-2]) - first_major) * major_stride + int(ns[-1])
        else:
            p = _port_num(nm)
            slot = p if p is not None else next_free
        while slot in used:
            slot += 1
        used[slot] = it
        if_to_slot[nm] = slot
        next_free = max(next_free, slot + 1)

    for it in sorted(mgmt_ifs, key=lambda x: _natkey(x.get("name", ""))):
        nm = it.get("name", "")
        slot = next_free
        while slot in used:
            slot += 1
        used[slot] = it
        if_to_slot[nm] = slot
        next_free = slot + 1'''

    v1_slot_assign = '''    used = {}                                   # slot -> interface record
    if_to_slot = {}
    next_free = 0
    # Detect multi-slot naming (e.g. Gi0/0 + Gi1/0) so slot 1 never steals Gi0/1 position.
    slash_nums = [re.findall(r"\\d+", it.get("name", "")) for it in ifaces]
    multi_majors = len(set(int(ns[-2]) for ns in slash_nums if len(ns) >= 2)) > 1
    major_stride = (max((int(ns[-1]) for ns in slash_nums if ns), default=3) + 1) if multi_majors else 0
    if multi_majors and major_stride < 4:
        major_stride = 4
    seen_majors = sorted(set(int(ns[-2]) for ns in slash_nums if len(ns) >= 2))
    first_major = seen_majors[0] if seen_majors else 0

    for it in sorted(ifaces, key=lambda x: _natkey(x.get("name", ""))):
        nm = it.get("name", "")
        ns = re.findall(r"\\d+", nm)
        if multi_majors and len(ns) >= 2:
            slot = (int(ns[-2]) - first_major) * major_stride + int(ns[-1])
        else:
            p = _port_num(nm)
            slot = p if p is not None else next_free
        while slot in used:
            slot += 1
        used[slot] = it
        if_to_slot[nm] = slot
        next_free = max(next_free, slot + 1)'''

    raw_slot_assign = '''    used = {}                                   # slot -> interface record
    if_to_slot = {}
    next_free = 0
    for it in sorted(ifaces, key=lambda x: _natkey(x.get("name", ""))):
        nm = it.get("name", "")
        p = _port_num(nm)
        slot = p if p is not None else next_free
        while slot in used:
            slot += 1
        used[slot] = it
        if_to_slot[nm] = slot
        next_free = max(next_free, slot + 1)'''

    if v1_slot_assign in new_src:
        new_src = new_src.replace(v1_slot_assign, mgmt_slot_assign, 1)
    elif raw_slot_assign in new_src:
        new_src = new_src.replace(raw_slot_assign, mgmt_slot_assign, 1)
    else:
        log("Could not match slot assignment loop in pnet_racklayout.py", "WARN")
        return False

    old_pass = '    print("PASS" if ok else "FAILED")'
    v1_tests = ''
    if "classify FRR router" not in new_src:
        v1_tests = '''    # RK-PY tests: FRR/VyOS/cEOS/Nokia/MikroTik/SONiC/Linux/VPCS + multi-slot non-collision
    check(classify("frr", "frrouting/frr:latest")[0:2] == ("FRR", "router"), "classify FRR router")
    check(classify("vyos", "vyos-1.4")[0:2] == ("VyOS", "router"), "classify VyOS router")
    check(classify("ceos", "arista/ceos:4.31")[0:2] == ("Arista", "switch"), "classify Arista cEOS switch")
    check(classify("srlinux", "ghcr.io/nokia/srlinux")[0:2] == ("SR Linux", "router"), "classify Nokia SR Linux")
    check(classify("mikrotik", "chr-7.14")[0:2] == ("MikroTik", "router"), "classify MikroTik CHR")
    check(classify("sonic", "sonic-vs")[0:2] == ("SONiC", "switch"), "classify SONiC switch")
    check(classify("ubuntu", "linux-host")[0:2] == ("Linux", "generic"), "classify Linux host")
    check(classify("vpcs", "vpcs")[0:2] == ("VPCS", "generic"), "classify VPCS")
    _, mslots = build_faceplate({"id": 9, "name": "R9", "template": "vios", "image": "",
                                 "interfaces": [{"name": "Gi0/0", "connected": True},
                                                {"name": "Gi1/0", "connected": True}]})
    check(mslots["Gi0/0"] == 0 and mslots["Gi1/0"] >= 4,
          "multi-slot Gi1/0 does not collide into Gi0/1 slot (got %s)" % mslots)
'''
    v2_tests = '''    check(classify("ftd7", "ftdv")[0:2] == ("Cisco FTD", "firewall"), "classify Cisco FTD")
    check(classify("catvedge", "catvedge")[0:2] == ("SD-WAN", "router"), "classify SD-WAN Edge")
    check(classify("ise", "ise-3.3")[0:2] == ("Cisco ISE", "generic"), "classify Cisco ISE")
    check(classify("winserver", "win-2022")[0:2] == ("Windows", "generic"), "classify Windows host")
    _, mgmt_slots = build_faceplate({"id": 10, "name": "N9K", "template": "nxos", "image": "",
                                     "interfaces": [{"name": "mgmt0", "connected": False},
                                                    {"name": "Eth1/1", "connected": True}]})
    check(mgmt_slots["Eth1/1"] < mgmt_slots["mgmt0"],
          "management port mgmt0 placed after data-plane Eth1/1 (got %s)" % mgmt_slots)
'''
    if old_pass not in new_src:
        log("Could not match self-test trailer in pnet_racklayout.py", "WARN")
        return False
    new_src = new_src.replace(old_pass, v1_tests + v2_tests + old_pass, 1)

    _backup(rpath)
    _atomic_write_text(rpath, new_src, mode=0o755, www_chown=False)
    log("Upgraded pnet_racklayout.py (V2 classify + mgmt separation + multi-slot placement).", "APPLIED")
    return True


def rollback(root="/", dry_run=False):
    patterns = [
        "/opt/unetlab/scripts/pnet_racklayout.py",
        "/opt/unetlab/html/themes/*/islands/js/chunk.*.js",
        "/opt/unetlab/html/themes/*/css/pnetlab-topology-overlay.css",
        "/opt/unetlab/html/themes/*/index.html",
    ]
    n = 0
    for pat in patterns:
        for orig in sorted(glob.glob(_rp(root, pat) + ".orig")):
            dst = orig[:-5]
            # Only rollback chunk files we actually touched (or share overlay if restoring)
            if "islands" in dst and (not os.path.isfile(dst) or CHUNK_MARKER not in open(dst, "r", encoding="utf-8", errors="replace").read()):
                continue
            if dry_run:
                log(f"Would restore {dst} from {orig}", "INFO")
            else:
                tmp_d = f"{dst}.tmp.{os.getpid()}"
                shutil.copy2(orig, tmp_d)
                os.replace(tmp_d, dst)
                _fix_perms(dst, 0o755 if dst.endswith(".py") else 0o644)
                os.remove(orig)
                log(f"Restored {dst}", "FIXED")
            n += 1
    for p in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/js/pnetlab-rack-view-enhancements.js"))):
        if dry_run:
            log(f"Would remove {p}", "INFO")
        else:
            os.remove(p)
            log(f"Removed {p}", "FIXED")
        n += 1
    log(f"Rack View rollback complete ({n} item(s)).", "INFO")
    return True


def main():
    dry = "--dry-run" in sys.argv
    chk = "--check" in sys.argv
    rb = "--rollback" in sys.argv
    root = "/"
    if "--root" in sys.argv:
        idx = sys.argv.index("--root")
        if idx + 1 < len(sys.argv):
            root = sys.argv[idx + 1]

    if rb:
        sys.exit(0 if rollback(root=root, dry_run=dry) else 1)

    ok = True
    ok &= patch_rack_chunk(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_css(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_frontend_enhancements(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_racklayout(root=root, dry_run=dry, check_mode=chk)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
