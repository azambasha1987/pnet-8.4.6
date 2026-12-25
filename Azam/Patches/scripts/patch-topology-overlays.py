#!/usr/bin/env python3
"""patch-topology-overlays.py — Universal Topology Overlays Fixes & Enhancements for Any PNetLab VM.
Maintained in Azam/Patches/scripts/ (supports --dry-run, --check, --rollback, --root <dir>).

Universal Fixes (Any Theme, Any Layout, Dark & Light, Standalone or Clustered, Future .deb Releases):
  1. OV-BUG-01: Clear .pnq-ov-panel header & Close(x) button below top-right Undo/Notifications (top >= 58px)
  2. OV-BUG-02: Preserve parallel/ECMP links + physical a_if/b_if in spf_tree, annotate_ospf_rib, trace_bgp, trace_eigrp
  3. OV-BUG-03: Extend canon_if, parse_ospf_if_brief, and parse_route_table for EOS, FRR/Linux, Junos & IPv6
  4. OV-BUG-04: Refresh /pnq-overlay.php?list=1 cleanly when re-opening Topology Overlays (Zi() fresh load)
  5. OV-BUG-05: Deploy pnetlab-topology-overlays-enhancements.js (Light-theme contrast, Prefix/VLAN live filter +
     protocol chips, Root refresh button, Paths/Costs summary drawer, Copy MD & Export JSON) with dynamic SHA-8 cache-busters.
"""

import glob
import hashlib
import os
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
AZAM_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
ENH_OVERLAY = os.path.join(AZAM_DIR, "overlays", "pnetlab-topology-overlays-enhancements.js")

JS_TOP_MARKER = "/* AZAM-PATCH:OV-TOP */"
JS_FRESH_MARKER = "/* AZAM-PATCH:OV-FRESH */"
CSS_MARKER = "/* AZAM-PATCH:OV-CSS */"
TOPOMAP_MARKER = "# AZAM-PATCH:OV-IF"
ROUTEOV_MARKER = "# AZAM-PATCH:OV-PY"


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
    """Adjust .pnq-ov-panel top clearance below top-right bars and ensure Zi() refreshes running node list."""
    bundles = sorted(
        p for p in glob.glob(_rp(root, "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js"))
        if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
    )
    if not bundles:
        return True

    top_re = re.compile(
        r"(\.pnq-ov-panel\.[A-Za-z0-9_-]+\s*\{\s*position:absolute;\s*top:)12px;(right:12px;\s*width:300px;\s*max-height:calc\(100%\s*-\s*)24px(\);)"
    )
    zi_re = re.compile(
        r"function\s+(?P<zi>[A-Za-z_$][\w$]*)\(\)\{(?P<set>[A-Za-z_$][\w$]*)\((?P<st>[A-Za-z_$][\w$]*),!(?P<get>[A-Za-z_$][\w$]*)\((?P=st)\)\),(?P=get)\((?P=st)\)\?(?P=get)\((?P<ka>[A-Za-z_$][\w$]*)\)\.length\|\|(?P<gi>[A-Za-z_$][\w$]*)\(\):"
    )

    all_ok = True
    for bpath in bundles:
        fname = os.path.basename(bpath)
        with open(bpath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        has_top = JS_TOP_MARKER in content
        has_fresh = JS_FRESH_MARKER in content
        if has_top and has_fresh:
            log(f"{fname}: Topology Overlays clearance & fresh-root patches present.", "FIXED")
            continue

        new_content = content
        if not has_top:
            m_top = top_re.search(new_content)
            if not m_top:
                log(f"{fname}: Could not locate .pnq-ov-panel top:12px rule (--check failed).", "WARN")
                all_ok = False
                continue
            new_content = top_re.sub(
                rf"{JS_TOP_MARKER}\g<1>58px;\g<2>70px\g<3>",
                new_content,
                count=1,
            )

        if not has_fresh:
            m_zi = zi_re.search(new_content)
            if not m_zi:
                log(f"{fname}: Could not locate Zi() cached-node guard (--check failed).", "WARN")
                all_ok = False
                continue
            new_content = zi_re.sub(
                lambda m: f"function {m.group('zi')}(){{{m.group('set')}({m.group('st')},!{m.group('get')}({m.group('st')})),{JS_FRESH_MARKER}{m.group('get')}({m.group('st')})?{m.group('gi')}():",
                new_content,
                count=1,
            )

        if check_mode:
            log(f"{fname}: Needs Topology Overlays bundle patches (--check failed).", "WARN")
            all_ok = False
            continue
        if dry_run:
            log(f"{fname}: Would patch Topology Overlays top clearance & fresh Gi() reload.", "INFO")
            continue

        _backup(bpath)
        _atomic_write_text(bpath, new_content)
        log(f"{fname}: Patched Topology Overlays clearance & fresh root list.", "APPLIED")

    return all_ok


def patch_css(root="/", dry_run=False, check_mode=False):
    """Add .pnq-ov-panel header clearance & Light-theme contrast tokens to pnetlab-topology-overlay.css."""
    css_files = sorted(
        p for p in glob.glob(_rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-topology-overlay.css"))
        if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
    )
    if not css_files:
        return True

    add_css = (
        f"\n{CSS_MARKER}\n"
        ".pnq-ov-panel:not([data-pnq-dragged=\"1\"]):not(.pnq-ov-max) { top: 58px !important; max-height: calc(100vh - 82px) !important; z-index: 960 !important; }\n"
        "body:not(.pnq-dark) .pnq-ov-panel, .pnq-theme-light .pnq-ov-panel { background: var(--pnq-panel-bg, #ffffff); color: var(--pnq-panel-fg, #1f2328); border-color: var(--pnq-panel-border, #cbd5e1); }\n"
        "body:not(.pnq-dark) .pnq-ov-p-off, body:not(.pnq-dark) .pnq-ov-p-reason, .pnq-theme-light .pnq-ov-p-off, .pnq-theme-light .pnq-ov-p-reason { color: #9a5b00; }\n"
    )

    all_ok = True
    for cpath in css_files:
        with open(cpath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        if CSS_MARKER in content and "var(--pnq-panel-bg, #ffffff)" in content:
            log("pnetlab-topology-overlay.css: OV clearance & Light CSS present.", "FIXED")
            continue
        if CSS_MARKER in content:
            content = re.sub(rf"\n?{re.escape(CSS_MARKER)}[\s\S]*?(?=\n/\* AZAM-PATCH:|\Z)", "", content)
        if check_mode:
            log("pnetlab-topology-overlay.css: Missing OV CSS overrides (--check failed).", "WARN")
            all_ok = False
            continue
        if dry_run:
            log("pnetlab-topology-overlay.css: Would append OV clearance & Light CSS.", "INFO")
            continue
        _backup(cpath)
        _atomic_write_text(cpath, content + add_css)
        log("pnetlab-topology-overlay.css: Patched OV clearance & Light CSS.", "APPLIED")
    return all_ok


def patch_frontend_enhancements(root="/", dry_run=False, check_mode=False):
    """Deploy pnetlab-topology-overlays-enhancements.js + dynamic SHA-8 cache-busters into themes/*/index.html."""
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
        dst_js = os.path.join(tdir, "js", "pnetlab-topology-overlays-enhancements.js")
        js_ok = os.path.isfile(dst_js) and open(dst_js, "r", encoding="utf-8", errors="replace").read() == src_js
        if not js_ok:
            if check_mode:
                log(f"{theme}: pnetlab-topology-overlays-enhancements.js out of date (--check failed).", "WARN")
                all_ok = False
            elif dry_run:
                log(f"{theme}: Would sync pnetlab-topology-overlays-enhancements.js.", "INFO")
            else:
                _atomic_write_text(dst_js, src_js)
                log(f"Deployed {dst_js}.", "APPLIED")
        else:
            log(f"themes/{theme}/js/pnetlab-topology-overlays-enhancements.js synchronized.", "FIXED")

        idx = os.path.join(tdir, "index.html")
        if os.path.isfile(idx):
            with open(idx, "r", encoding="utf-8", errors="replace") as f:
                html = f.read()

            ls_files = sorted(
                p for p in glob.glob(os.path.join(tdir, "islands", "js", "lab-shell.*.js"))
                if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
            )
            ls_ver = _file_ver(ls_files[-1]) if ls_files else enh_ver
            css_file = os.path.join(tdir, "css", "pnetlab-topology-overlay.css")
            css_ver = _file_ver(css_file) if os.path.isfile(css_file) else enh_ver

            new_html = re.sub(
                r'(lab-shell\.[A-Za-z0-9_-]+\.js)(?:\?v=[^"\'\s<>]+)?',
                rf'\1?v={ls_ver}',
                html,
            )
            new_html = re.sub(
                r'(pnetlab-topology-overlay\.css)(?:\?v=[^"\'\s<>]+)?',
                rf'\1?v={css_ver}',
                new_html,
            )
            tag = f'<script src="/themes/{theme}/js/pnetlab-topology-overlays-enhancements.js?v={enh_ver}"></script>'
            if "pnetlab-topology-overlays-enhancements.js" in new_html:
                new_html = re.sub(
                    r'<script[^>]+src=["\']/themes/[^"\']+/js/pnetlab-topology-overlays-enhancements\.js(?:\?[^"\']*)?["\'][^>]*></script>',
                    tag,
                    new_html,
                )
            elif "</body>" in new_html:
                new_html = new_html.replace("</body>", f"  {tag}\n</body>", 1)

            if new_html != html:
                if check_mode:
                    log(f"themes/{theme}/index.html: Overlay script or cache-buster drift (--check failed).", "WARN")
                    all_ok = False
                elif dry_run:
                    log(f"themes/{theme}/index.html: Would update OV enhancements tag & cache-busters.", "INFO")
                else:
                    _backup(idx)
                    _atomic_write_text(idx, new_html)
                    log(f"themes/{theme}/index.html: Registered OV enhancements script (?v={enh_ver}).", "APPLIED")
            else:
                log(f"themes/{theme}/index.html: OV enhancements script present.", "FIXED")
    return all_ok


def patch_topomap(root="/", dry_run=False, check_mode=False):
    """Extend canon_if() in pnet_topomap.py for Junos (ge-/xe-/et-/ae) and Linux/FRR (eth/ens/eno/enp/swp) while keeping NX-OS Eth1/1 -> Et1/1."""
    tpath = _rp(root, "/opt/unetlab/scripts/pnet_topomap.py")
    if not os.path.isfile(tpath):
        return True
    with open(tpath, "r", encoding="utf-8", errors="replace") as f:
        src = f.read()
    if TOPOMAP_MARKER in src:
        log("pnet_topomap.py already contains Junos/FRR/Linux canon_if extensions.", "FIXED")
        return True
    if check_mode:
        log("pnet_topomap.py needs canon_if extensions (--check failed).", "WARN")
        return False
    if dry_run:
        log("Would upgrade pnet_topomap.py canon_if for Junos/FRR/Linux.", "INFO")
        return True

    old_block = (
        '    if low.startswith("eth") and not low.startswith("ethernet"):\n'
        '        s = "Ethernet" + s[3:].strip()\n'
        '        low = s.lower().replace(" ", "")'
    )
    new_block = (
        f'    {TOPOMAP_MARKER}\n'
        '    if low.startswith("eth") and not low.startswith("ethernet") and "/" in low:\n'
        '        s = "Ethernet" + s[3:].strip()\n'
        '        low = s.lower().replace(" ", "")\n'
        '    elif re.match(r"^(?:ge|xe|et)-\\d+/", low) or re.match(r"^(?:ens|eno|enp|swp|eth)\\d+$", low) or re.match(r"^ae\\d+(?:\\.\\d+)?$", low):\n'
        '        return low'
    )
    if old_block not in src:
        log("pnet_topomap.py canon_if pattern mismatch (--check failed).", "WARN")
        return False

    new_src = src.replace(old_block, new_block, 1)
    # Add unit assertions in _selftest of pnet_topomap.py
    st_anchor = '    assert topo["nodes"][0]["id"] == 1'
    st_extra = (
        st_anchor
        + '\n    assert canon_if("ge-0/0/1") == "ge-0/0/1" and canon_if("eth0") == "eth0" and canon_if("Eth1/1") == "Et1/1" and canon_if("GigabitEthernet0/1.20") == "Gi0/1.20"'
    )
    if st_anchor in new_src and 'canon_if("ge-0/0/1")' not in new_src:
        new_src = new_src.replace(st_anchor, st_extra, 1)

    _backup(tpath)
    _atomic_write_text(tpath, new_src, mode=0o755, www_chown=False)
    log("Upgraded pnet_topomap.py canon_if cleanly.", "APPLIED")
    return True


def patch_routeoverlay(root="/", dry_run=False, check_mode=False):
    """Upgrade pnet_routeoverlay.py: physical parallel-link ECMP preservation + a_if/b_if + EOS/FRR/IPv6 parsers."""
    rpath = _rp(root, "/opt/unetlab/scripts/pnet_routeoverlay.py")
    if not os.path.isfile(rpath):
        return True
    with open(rpath, "r", encoding="utf-8", errors="replace") as f:
        src = f.read()
    if ROUTEOV_MARKER in src:
        log("pnet_routeoverlay.py already contains parallel-link & EOS/FRR/IPv6 overlay fixes.", "FIXED")
        return True
    if check_mode:
        log("pnet_routeoverlay.py needs parallel-link & EOS/FRR/IPv6 fixes (--check failed).", "WARN")
        return False
    if dry_run:
        log("Would upgrade pnet_routeoverlay.py (parallel ECMP + EOS/FRR/IPv6).", "INFO")
        return True

    new_src = src

    # 1. Extend parse_ospf_if_brief for Arista EOS (Interface Instance VRF Area IP Cost State Nbrs) and FRR/OSPFv3
    p_ospf_re = re.compile(
        r"def parse_ospf_if_brief\(raw\):.*?return out",
        re.DOTALL,
    )
    new_parse_ospf = f'''def parse_ospf_if_brief(raw):
    """{ROUTEOV_MARKER} -> {{canon_if: {{"cost": int, "area": str, "state": str, "nbrs": str}}}}.
    Handles IOS, NX-OS, Arista EOS (with VRF column), FRR/Linux & OSPFv3 rows."""
    out = {{}}
    for ln in (raw or "").splitlines():
        toks = ln.split()
        if len(toks) < 5:
            continue
        low0 = toks[0].lower()
        if low0.startswith("interface") or low0 in ("ospf", "total", "vrf", "area"):
            continue
        # Arista EOS layout: Ethernet1  10  default  0.0.0.0  10.1.12.1/30  10  P2P  1
        if len(toks) >= 7 and toks[1].isdigit() and not toks[2].isdigit() and ("." in toks[3] or toks[3].isdigit()) and ("/" in toks[4] or re.match(r"\\d+\\.\\d+\\.\\d+\\.\\d+$", toks[4])) and toks[5].isdigit():
            out[canon_if(toks[0])] = {{
                "cost": int(toks[5]), "area": toks[3],
                "state": toks[6] if 6 < len(toks) else "",
                "nbrs": toks[7] if 7 < len(toks) else "",
            }}
            continue
        # FRR / Linux brief or IPv6 OSPFv3: eth0  0.0.0.0  10.1.12.1/30  10  DR/P2P  1
        if not toks[1].isdigit() and ("." in toks[1] or toks[1].isdigit()):
            ci = 3 if len(toks) > 4 and ("/" in toks[2] or ":" in toks[2] or re.match(r"\\d+\\.\\d+\\.\\d+\\.\\d+$", toks[2])) and toks[3].isdigit() else (2 if len(toks) > 3 and toks[2].isdigit() else -1)
            if ci > 0:
                out[canon_if(toks[0])] = {{
                    "cost": int(toks[ci]), "area": toks[1],
                    "state": toks[ci + 1] if ci + 1 < len(toks) else "",
                    "nbrs": toks[ci + 2] if ci + 2 < len(toks) else "",
                }}
                continue
        if not toks[1].isdigit():
            continue
        if "/" in toks[3] or re.match(r"\\d{{1,3}}(?:\\.\\d{{1,3}}){{3}}$", toks[3]):
            ci = 4
        elif toks[3].isdigit():
            ci = 3
        else:
            continue
        if ci >= len(toks) or not toks[ci].isdigit():
            continue
        out[canon_if(toks[0])] = {{
            "cost": int(toks[ci]), "area": toks[2],
            "state": toks[ci + 1] if ci + 1 < len(toks) else "",
            "nbrs": toks[ci + 2] if ci + 2 < len(toks) else "",
        }}
    return out'''
    if not p_ospf_re.search(new_src):
        log("Could not match parse_ospf_if_brief in pnet_routeoverlay.py", "WARN")
        return False
    new_src = p_ospf_re.sub(lambda _: new_parse_ospf, new_src, count=1)

    # 2. Preserve per-link directed min-cost in _edge_costs + expose _edge_costs_links, and upgrade spf_tree()
    ec_re = re.compile(
        r"def _edge_costs\(adjacencies, if_cost_by_node\):.*?return directed, notes",
        re.DOTALL,
    )
    new_ec = '''def _link_key_pair(e):
    a, b = e["a_node"], e["b_node"]
    if a <= b:
        return a, b, canon_if(e.get("a_if", "")), canon_if(e.get("b_if", ""))
    return b, a, canon_if(e.get("b_if", "")), canon_if(e.get("a_if", ""))


def _edge_costs_links(adjacencies, if_cost_by_node):
    """Per-physical-link directed cost map + aggregated node-pair minimum directed cost."""
    directed, link_costs, notes = {}, {}, []
    _cost = lambda c: (c["cost"] if isinstance(c, dict) else c)
    no_ospf = lambda n: not if_cost_by_node.get(n)
    for e in adjacencies:
        a, b = e["a_node"], e["b_node"]
        a_if, b_if = canon_if(e.get("a_if", "")), canon_if(e.get("b_if", ""))
        ca = if_cost_by_node.get(a, {}).get(a_if) or if_cost_by_node.get(a, {}).get(e.get("a_if", ""))
        cb = if_cost_by_node.get(b, {}).get(b_if) or if_cost_by_node.get(b, {}).get(e.get("b_if", ""))
        noadj = False
        if ca is not None and not _if_has_adj(ca):
            notes.append("link %s-%s: %s has an OSPF cost but 0 adjacencies (no OSPF neighbour) — excluded from SPF" % (a, b, e.get("a_if")))
            ca, noadj = None, True
        if cb is not None and not _if_has_adj(cb):
            notes.append("link %s-%s: %s has an OSPF cost but 0 adjacencies (no OSPF neighbour) — excluded from SPF" % (a, b, e.get("b_if")))
            cb, noadj = None, True
        if ca is not None and cb is None and no_ospf(b):
            cab = _cost(ca)
            link_costs[(a, b, a_if, b_if)] = cab
            link_costs[(b, a, b_if, a_if)] = 0
            if (a, b) not in directed or cab < directed[(a, b)]:
                directed[(a, b)] = cab
            if (b, a) not in directed or 0 < directed[(b, a)]:
                directed[(b, a)] = 0
            continue
        if cb is not None and ca is None and no_ospf(a):
            cba = _cost(cb)
            link_costs[(b, a, b_if, a_if)] = cba
            link_costs[(a, b, a_if, b_if)] = 0
            if (b, a) not in directed or cba < directed[(b, a)]:
                directed[(b, a)] = cba
            if (a, b) not in directed or 0 < directed[(a, b)]:
                directed[(a, b)] = 0
            continue
        if (ca is None or cb is None) and not noadj:
            notes.append("link %s-%s: OSPF cost missing (%s/%s) — not in SPF graph" % (a, b, e.get("a_if"), e.get("b_if")))
        if ca is not None:
            cab = _cost(ca)
            link_costs[(a, b, a_if, b_if)] = cab
            if (a, b) not in directed or cab < directed[(a, b)]:
                directed[(a, b)] = cab
        if cb is not None:
            cba = _cost(cb)
            link_costs[(b, a, b_if, a_if)] = cba
            if (b, a) not in directed or cba < directed[(b, a)]:
                directed[(b, a)] = cba
    return directed, link_costs, notes


def _edge_costs(adjacencies, if_cost_by_node):
    """Directed cost map from CDP adjacencies + per-interface OSPF cost."""
    directed, _, notes = _edge_costs_links(adjacencies, if_cost_by_node)
    return directed, notes'''
    if not ec_re.search(new_src):
        log("Could not match _edge_costs in pnet_routeoverlay.py", "WARN")
        return False
    new_src = ec_re.sub(lambda _: new_ec, new_src, count=1)

    spf_re = re.compile(
        r"def spf_tree\(nodes, adjacencies, if_cost_by_node, root\):.*?\"unreachable\": unreachable, \"notes\": notes\}",
        re.DOTALL,
    )
    new_spf = '''def spf_tree(nodes, adjacencies, if_cost_by_node, root):
    """Dijkstra from `root` preserving parallel/ECMP physical links with a_if/b_if."""
    root = int(root)
    directed, link_costs, notes = _edge_costs_links(adjacencies, if_cost_by_node)

    adj = {}
    for e in adjacencies:
        a, b = e["a_node"], e["b_node"]
        a_if, b_if = canon_if(e.get("a_if", "")), canon_if(e.get("b_if", ""))
        if (a, b, a_if, b_if) in link_costs and (b, a, b_if, a_if) in link_costs:
            adj.setdefault(a, []).append((b, link_costs[(a, b, a_if, b_if)]))
            adj.setdefault(b, []).append((a, link_costs[(b, a, b_if, a_if)]))

    node_ids = {int(n["id"]) for n in (nodes or [])}
    node_ids |= {e["a_node"] for e in adjacencies} | {e["b_node"] for e in adjacencies}

    INF = float("inf")
    dist = {n: INF for n in node_ids}
    dist[root] = 0
    parents = {n: set() for n in node_ids}
    pq = [(0, root)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist[u]:
            continue
        for v, w in adj.get(u, []):
            nd = d + w
            if nd < dist[v]:
                dist[v] = nd
                parents[v] = {u}
                heapq.heappush(pq, (nd, v))
            elif nd == dist[v]:
                parents[v].add(u)

    tree_dir = {}
    tree_ecmp = set()
    # Count how many physical links realize each shortest (p -> child) hop
    sp_link_counts = {}
    for child, preds in parents.items():
        if child == root or not preds:
            continue
        for p in preds:
            best_w = directed.get((p, child))
            cnt = sum(
                1 for e in adjacencies
                if ((e["a_node"] == p and e["b_node"] == child and link_costs.get((p, child, canon_if(e.get("a_if", "")), canon_if(e.get("b_if", "")))) == best_w and (child, p, canon_if(e.get("b_if", "")), canon_if(e.get("a_if", ""))) in link_costs)
                    or (e["b_node"] == p and e["a_node"] == child and link_costs.get((p, child, canon_if(e.get("b_if", "")), canon_if(e.get("a_if", "")))) == best_w and (child, p, canon_if(e.get("a_if", "")), canon_if(e.get("b_if", ""))) in link_costs))
            )
            sp_link_counts[(p, child)] = max(1, cnt)
        total_hops_to_child = sum(sp_link_counts.get((p, child), 1) for p in preds)
        is_ecmp_child = len(preds) > 1 or total_hops_to_child > 1
        for p in preds:
            a, b = (p, child) if p < child else (child, p)
            tree_dir[(a, b)] = "a2b" if p < child else "b2a"
            if is_ecmp_child:
                tree_ecmp.add((a, b))

    edges, seen = [], set()
    for e in adjacencies:
        a, b, a_if, b_if = _link_key_pair(e)
        k = (a, b, a_if, b_if)
        if k in seen:
            continue
        seen.add(k)
        c_ab = link_costs.get((a, b, a_if, b_if))
        c_ba = link_costs.get((b, a, b_if, a_if))
        td = tree_dir.get((a, b))
        in_tree = False
        if td == "a2b" and c_ab is not None and c_ba is not None and c_ab == directed.get((a, b)):
            in_tree = True
        elif td == "b2a" and c_ba is not None and c_ab is not None and c_ba == directed.get((b, a)):
            in_tree = True
        edges.append({
            "a": a, "b": b,
            "a_if": a_if, "b_if": b_if,
            "cost_ab": c_ab,
            "cost_ba": c_ba,
            "in_tree": in_tree,
            "ecmp": in_tree and ((a, b) in tree_ecmp),
            "dir": td if in_tree else None,
        })

    in_graph = set(adj.keys())
    unreachable = sorted(n for n in node_ids if n != root and n in in_graph and dist[n] == INF)
    return {"root": root, "edges": edges,
            "dist": {str(k): (None if v == INF else v) for k, v in dist.items()},
            "unreachable": unreachable, "notes": notes}'''
    if not spf_re.search(new_src):
        log("Could not match spf_tree in pnet_routeoverlay.py", "WARN")
        return False
    new_src = spf_re.sub(lambda _: new_spf, new_src, count=1)

    # 3. Update annotate_ospf_rib to resolve interface per physical edge (matching a_if/b_if when present)
    ann_re = re.compile(
        r"rif = None\s*\n\s*for adj in adjacencies:\s*\n\s*if \{adj\[\"a_node\"\], adj\[\"b_node\"\]\} == \{a, b\}:\s*\n\s*rif = adj\[\"a_if\"\] if adj\[\"a_node\"\] == root else adj\[\"b_if\"\]\s*\n\s*break"
    )
    new_ann = (
        'rif = (e.get("a_if") if root == a else e.get("b_if")) or None\n'
        '        if rif is None:\n'
        '            for adj in adjacencies:\n'
        '                if {adj["a_node"], adj["b_node"]} == {a, b}:\n'
        '                    rif = adj["a_if"] if adj["a_node"] == root else adj["b_if"]\n'
        '                    break'
    )
    if not ann_re.search(new_src):
        log("Could not match annotate_ospf_rib loop in pnet_routeoverlay.py", "WARN")
        return False
    new_src = ann_re.sub(lambda _: new_ann, new_src, count=1)

    # 4. Extend parse_route_table for FRR/EOS (e.g. O>* 10.0.0.0/24 [110/20] via ...) & IPv6 prefixes
    prt_re = re.compile(
        r"def parse_route_table\(raw\):.*?return out",
        re.DOTALL,
    )
    new_prt = '''def parse_route_table(raw):
    """Show ip route / show ipv6 route (IOS, NX-OS, EOS, FRR) -> [{prefix, proto, via}]."""
    out, seen, cur = [], set(), None
    for ln in (raw or "").splitlines():
        s = ln.rstrip()
        m = re.match(r"^(\\d{1,3}(?:\\.\\d{1,3}){3}/\\d{1,2}|[0-9a-fA-F:]*:[0-9a-fA-F:]*/\\d{1,3}),\\s+ubest", s)
        if m:
            cur = m.group(1)
            if cur not in seen:
                seen.add(cur); out.append({"prefix": cur, "proto": "", "via": ""})
            continue
        if cur:
            mv = re.match(r"\\s*\\*via\\s+(\\d{1,3}(?:\\.\\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:]*)[, ].*?,\\s*([a-z][\\w-]*)\\b", s)
            if mv:
                for r in out:
                    if r["prefix"] == cur and not r["proto"]:
                        r["proto"] = mv.group(2); r["via"] = mv.group(1)
                        break
                continue
        # IOS / FRR / EOS: e.g. "O>* 10.0.0.0/24 [110/20] via 10.1.12.2, eth0" or "O IA  2001:db8::/32"
        mi = re.match(
            r"^([A-Z][A-Z0-9*> ]{0,6}?)\\s+(\\d{1,3}(?:\\.\\d{1,3}){3}(?:/\\d{1,2})?|(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}/\\d{1,3})(?:\\s|$|\\[)",
            s,
        )
        if mi and mi.group(1).strip() not in ("VRF", "Codes", "Gateway"):
            pfx = mi.group(2)
            if pfx not in seen:
                seen.add(pfx)
                vh = re.search(r"via\\s+(\\d{1,3}(?:\\.\\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:]+)", s)
                out.append({"prefix": pfx, "proto": mi.group(1).strip().replace(">", "").replace("*", "").strip() or mi.group(1).strip(),
                            "via": vh.group(1) if vh else ""})
    return out'''
    if not prt_re.search(new_src):
        log("Could not match parse_route_table in pnet_routeoverlay.py", "WARN")
        return False
    new_src = prt_re.sub(lambda _: new_prt, new_src, count=1)

    # 5. Update trace_bgp to preserve physical parallel links with a_if/b_if
    bgp_re = re.compile(
        r"    path_dir, path_order, ecmp_edges, origin = \{\}, \{\}, set\(\), set\(\).*?\"origin\": sorted\(origin\), \"notes\": notes\}",
        re.DOTALL,
    )
    new_bgp = '''    path_dir, path_order, ecmp_links, origin = {}, {}, set(), set()
    link_dir, link_order = {}, {}
    notes, visited = [], set()
    queue = [(root, 0)]
    while queue:
        node, hop = queue.pop(0)
        if node in visited:
            continue
        visited.add(node)
        raw = cef_by_node.get(str(node), cef_by_node.get(node, ""))
        nos = nos_by_node.get(str(node), nos_by_node.get(node, "ios"))
        cef = parse_route(raw) if nos == "nxos" else parse_cef(raw)
        if cef["local"] or cef["attached"]:
            origin.add(node)
        nh = cef["nexthops"]
        is_ecmp = len(nh) > 1
        for h in nh:
            h_if = canon_if(h["iface"]) if h.get("iface") else ""
            peer = ip2node.get(h["ip"]) if h.get("ip") else None
            if h_if and ifpeer.get((node, h_if)) is not None:
                direct_p = ifpeer.get((node, h_if))
                if peer is None or peer == direct_p:
                    peer = direct_p
            if peer is None and h_if:
                peer = ifpeer.get((node, h_if))
            if peer is None:
                notes.append("node %s forwards %s to a next-hop not on the canvas" % (node, h.get("iface") or h.get("ip") or "?"))
                continue
            seg = _bfs_path(node, peer)
            if not seg:
                notes.append("node %s next-hop %s not reachable across the canvas" % (node, h.get("ip") or peer))
                continue
            for idx_seg, (x, y) in enumerate(seg):
                a, b = (x, y) if x < y else (y, x)
                if (a, b) not in path_dir:
                    path_dir[(a, b)] = "a2b" if x < y else "b2a"
                    path_order[(a, b)] = hop
                # If exact local egress interface matches a physical link (hop-0 direct or first leg), tag physical edge
                matched_phys = False
                if idx_seg == 0 and h_if:
                    for adj_e in adjacencies:
                        ea, eb, ea_if, eb_if = _link_key_pair(adj_e)
                        if (ea, eb) == (a, b) and ((x == ea and ea_if == h_if) or (x == eb and eb_if == h_if)):
                            lk = (ea, eb, ea_if, eb_if)
                            link_dir.setdefault(lk, "a2b" if x < y else "b2a")
                            link_order.setdefault(lk, hop)
                            if is_ecmp:
                                ecmp_links.add(lk)
                            matched_phys = True
                if not matched_phys:
                    for adj_e in adjacencies:
                        lk = _link_key_pair(adj_e)
                        if (lk[0], lk[1]) == (a, b):
                            link_dir.setdefault(lk, "a2b" if x < y else "b2a")
                            link_order.setdefault(lk, hop)
                            if is_ecmp:
                                ecmp_links.add(lk)
            if peer not in visited:
                queue.append((peer, hop + 1))

    edges, seen = [], set()
    for e in adjacencies:
        a, b, a_if, b_if = _link_key_pair(e)
        k = (a, b, a_if, b_if)
        if k in seen:
            continue
        seen.add(k)
        edges.append({
            "a": a, "b": b, "a_if": a_if, "b_if": b_if,
            "in_path": k in link_dir,
            "order": link_order.get(k),
            "dir": link_dir.get(k),
            "ecmp": k in ecmp_links,
        })
    return {"root": root, "prefix": prefix, "edges": edges,
            "origin": sorted(origin), "notes": notes}'''
    if not bgp_re.search(new_src):
        log("Could not match trace_bgp core in pnet_routeoverlay.py", "WARN")
        return False
    new_src = bgp_re.sub(lambda _: new_bgp, new_src, count=1)

    # 6. Update trace_eigrp to preserve parallel physical links + a_if/b_if
    eig_re = re.compile(
        r"    fwd_dir, fwd_order, role, metric, edge_rd, edge_fd = \{\}, \{\}, \{\}, \{\}, \{\}, \{\}.*?\"origin\": sorted\(origin\), \"notes\": notes\}",
        re.DOTALL,
    )
    new_eig = '''    fwd_dir, fwd_order, role, metric, edge_rd, edge_fd = {}, {}, {}, {}, {}, {}
    lb_links, backup_dir, infeasible_dir, origin = set(), {}, {}, set()
    notes, offcanvas, visited = [], [], set()

    def _offcanvas(node, iface, nh, r):
        nh = nh or ""
        for o in offcanvas:
            if o["node"] == node and o["iface"] == iface and o["nexthop"] == nh:
                return
        peer = ip2node.get(nh)
        if peer == node:
            peer = None
        offcanvas.append({"node": node, "iface": iface, "kind": _iface_kind(iface),
                          "nexthop": nh, "role": r, "peer": peer})

    def _phys_key(node, iface, peer):
        cif = canon_if(iface)
        for adj_e in adjacencies:
            ea, eb, ea_if, eb_if = _link_key_pair(adj_e)
            if {ea, eb} == {node, peer} and ((node == ea and ea_if == cif) or (node == eb and eb_if == cif)):
                return (ea, eb, ea_if, eb_if)
        a, c = (node, peer) if node < peer else (peer, node)
        for adj_e in adjacencies:
            lk = _link_key_pair(adj_e)
            if (lk[0], lk[1]) == (a, c):
                return lk
        return (a, c, "", "")

    queue = [(root, 0)]
    while queue:
        node, hop = queue.pop(0)
        if node in visited:
            continue
        visited.add(node)
        entry = eigrp_by_node.get(str(node), eigrp_by_node.get(node, {})).get(prefix)
        s_blocks, fs_blocks, nf_blocks, roles = [], [], [], {}
        node_fd = entry.get("fd") if entry else None
        if entry:
            if entry.get("connected"):
                origin.add(node)
            s_blocks, fs_blocks, nf_blocks = _eigrp_classify(entry)
            for b in s_blocks:
                roles[b["iface"]] = ("S", b["td"])
            for b in fs_blocks:
                roles[b["iface"]] = ("FS", b["td"])
        cef = parse_cef(cef_by_node.get(str(node), cef_by_node.get(node, "")))
        if cef["local"] or cef["attached"]:
            origin.add(node)
        fwd_hops = ([(h["iface"], h["ip"]) for h in cef["nexthops"]]
                    or [(b["iface"], b.get("nexthop")) for b in s_blocks])
        fwd_ifaces = [iface for iface, _ in fwd_hops]
        is_lb = len(fwd_hops) > 1
        for iface, nhip in fwd_hops:
            peer = ifpeer.get((node, iface))
            if peer is None:
                r = roles.get(iface)
                _offcanvas(node, iface, nhip, r[0] if r else "S")
                continue
            lk = _phys_key(node, iface, peer)
            if lk not in fwd_dir:
                fwd_dir[lk] = "a2b" if node < peer else "b2a"
                fwd_order[lk] = hop
                r = roles.get(iface)
                if r:
                    role[lk] = r[0]
                    metric[lk] = r[1]
            if is_lb:
                lb_links.add(lk)
            if peer not in visited:
                queue.append((peer, hop + 1))
        for b in fs_blocks:
            if b["iface"] in fwd_ifaces:
                continue
            peer = ifpeer.get((node, b["iface"]))
            if peer is None:
                _offcanvas(node, b["iface"], b.get("nexthop"), "FS")
                continue
            lk = _phys_key(node, b["iface"], peer)
            backup_dir.setdefault(lk, "a2b" if node < peer else "b2a")
            metric.setdefault(lk, b["td"])
            role.setdefault(lk, "FS")
        for b in nf_blocks:
            peer = ifpeer.get((node, b["iface"]))
            if peer is None:
                continue
            lk = _phys_key(node, b["iface"], peer)
            if lk in fwd_dir or lk in backup_dir:
                continue
            infeasible_dir.setdefault(lk, "a2b" if node < peer else "b2a")
            metric.setdefault(lk, b["td"])
            edge_rd.setdefault(lk, b.get("rd"))
            if node_fd is not None:
                edge_fd.setdefault(lk, node_fd)
            role.setdefault(lk, "X")

    edges, seen = [], set()
    for e in adjacencies:
        a, b, a_if, b_if = _link_key_pair(e)
        k = (a, b, a_if, b_if)
        if k in seen:
            continue
        seen.add(k)
        fwd = k in fwd_dir
        bkp = k in backup_dir and not fwd
        edges.append({
            "a": a, "b": b, "a_if": a_if, "b_if": b_if,
            "forwarding": fwd,
            "backup": bkp,
            "infeasible": k in infeasible_dir and not fwd and not bkp,
            "role": role.get(k, ""),
            "lb": k in lb_links,
            "order": fwd_order.get(k),
            "dir": (fwd_dir.get(k) or backup_dir.get(k) or infeasible_dir.get(k)),
            "metric": metric.get(k),
            "rd": edge_rd.get(k),
            "fd": edge_fd.get(k),
        })
    return {"root": root, "prefix": prefix, "edges": edges,
            "loadbalance": bool(lb_links), "offcanvas": offcanvas,
            "origin": sorted(origin), "notes": notes}'''
    if not eig_re.search(new_src):
        log("Could not match trace_eigrp core in pnet_routeoverlay.py", "WARN")
        return False
    new_src = eig_re.sub(lambda _: new_eig, new_src, count=1)

    # 7. Append self-tests for parallel ECMP + EOS/FRR/IPv6 parsers inside _selftest()
    st_end = '    print("PASS" if ok else "FAILED")'
    st_tests = '''    # Parallel OSPF ECMP & non-ECMP differentiation + a_if/b_if preservation
    padj = [
        {"a_node": 1, "a_if": "Gi0/1", "b_node": 2, "b_if": "Gi0/1"},
        {"a_node": 1, "a_if": "Gi0/2", "b_node": 2, "b_if": "Gi0/2"},
    ]
    pcosts = {1: {"Gi0/1": {"cost": 10, "nbrs": "1"}, "Gi0/2": {"cost": 10, "nbrs": "1"}},
              2: {"Gi0/1": {"cost": 10, "nbrs": "1"}, "Gi0/2": {"cost": 10, "nbrs": "1"}}}
    pspf = spf_tree([{"id": 1}, {"id": 2}], padj, pcosts, root=1)
    check(len(pspf["edges"]) == 2 and all(e["in_tree"] and e["ecmp"] and e.get("a_if") for e in pspf["edges"]),
          "parallel OSPF ECMP keeps both physical links lit with a_if/b_if")
    pcosts[1]["Gi0/2"]["cost"] = 100
    pcosts[2]["Gi0/2"]["cost"] = 100
    pspf2 = spf_tree([{"id": 1}, {"id": 2}], padj, pcosts, root=1)
    e_g1 = [e for e in pspf2["edges"] if e.get("a_if") == "Gi0/1"][0]
    e_g2 = [e for e in pspf2["edges"] if e.get("a_if") == "Gi0/2"][0]
    check(e_g1["in_tree"] and not e_g2["in_tree"], "parallel OSPF non-ECMP keeps higher-cost link off-tree")
    # Arista EOS & FRR + IPv6 parsers
    eos_brief = "Interface  Instance  VRF  Area  IP Address  Cost  State  Neighbors\\nEthernet1  10  default  0.0.0.0  10.1.12.1/30  15  P2P  1\\n"
    ep = parse_ospf_if_brief(eos_brief)
    check(ep.get("Et1", {}).get("cost") == 15, "parse_ospf_if_brief parses Arista EOS with VRF column")
    frr_rt = "O>* 10.9.9.0/24 [110/20] via 10.1.12.2, eth0\\nO>* 2001:db8:1::/64 [110/20] via fe80::2, eth0\\n"
    frrp = parse_route_table(frr_rt)
    check(len(frrp) == 2 and frrp[1]["prefix"] == "2001:db8:1::/64", "parse_route_table parses FRR + IPv6 prefixes")
''' + st_end
    if st_end not in new_src:
        log("Could not locate _selftest end in pnet_routeoverlay.py", "WARN")
        return False
    new_src = new_src.replace(st_end, st_tests, 1)

    _backup(rpath)
    _atomic_write_text(rpath, new_src, mode=0o755, www_chown=False)
    log("Upgraded pnet_routeoverlay.py (parallel ECMP + EOS/FRR/IPv6 parsers).", "APPLIED")
    return True


def rollback(root="/", dry_run=False):
    patterns = [
        "/opt/unetlab/scripts/pnet_topomap.py",
        "/opt/unetlab/scripts/pnet_routeoverlay.py",
        "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js",
        "/opt/unetlab/html/themes/*/css/pnetlab-topology-overlay.css",
        "/opt/unetlab/html/themes/*/index.html",
    ]
    n = 0
    for pat in patterns:
        for orig in sorted(glob.glob(_rp(root, pat) + ".orig")):
            dst = orig[:-5]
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
    for p in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/js/pnetlab-topology-overlays-enhancements.js"))):
        if dry_run:
            log(f"Would remove {p}", "INFO")
        else:
            os.remove(p)
            log(f"Removed {p}", "FIXED")
        n += 1
    log(f"Topology Overlays rollback complete ({n} item(s)).", "INFO")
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
    ok &= patch_lab_shell(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_css(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_frontend_enhancements(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_topomap(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_routeoverlay(root=root, dry_run=dry, check_mode=chk)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
