#!/usr/bin/env python3
"""patch-bgp-waterfall.py — Universal BGP Best-Path Finder Fixes & Enhancements for Any PNetLab VM.
Maintained in Azam/Patches/scripts/ (supports --dry-run, --check, --rollback, --root <dir>).

Universal Fixes (Any Theme, Any Layout, Dark & Light, Standalone or Clustered, Future .deb Releases):
  1. BW-BUG-01: Dual-stack IPv6 prefixes & IPv6 next-hops in pnet_bgpparse.py (Stage 1 & Stage 2)
  2. BW-BUG-02: Arista EOS LocPref alias, FRR/IOS-XE `best (...)` clauses, AS Confederation (65010 65020) parsing/len=0
  3. BW-BUG-03: Same-neighbor-AS MED guard, Cluster-List & Neighbor-IP tiebreakers, non-empty multi-path tiebreak label
  4. BW-BUG-04: Fix .bw-modal z-index (above top-right Undo/Notifications 100050) & Light-theme contrast tokens
  5. BW-BUG-05: Deploy pnetlab-bgp-waterfall-enhancements.js (prefix search/filters, viewport clamp, Esc, Export MD/JSON)
"""

import glob
import hashlib
import os
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
AZAM_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
ENH_OVERLAY = os.path.join(AZAM_DIR, "overlays", "pnetlab-bgp-waterfall-enhancements.js")

CSS_MARKER = "/* AZAM-PATCH:BW-CSS */"
CSS_V2_MARKER = "/* AZAM-PATCH:BW-CSS-V2 */"
PY_MARKER = "# AZAM-PATCH:BW-PY"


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


def patch_css(root="/", dry_run=False, check_mode=False):
    """Fix .bw-modal z-index overlap above #pnq-nh-pill / .pnq-undo-bar and add Light-theme contrast rules."""
    css_files = sorted(
        p for p in glob.glob(_rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-bgp-waterfall.css"))
        if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
    )
    if not css_files:
        return True

    all_ok = True
    for cpath in css_files:
        with open(cpath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        if CSS_MARKER in content and CSS_V2_MARKER in content:
            log(f"{cpath}: Already contains BW-CSS V2 fixes.", "FIXED")
            continue
        if check_mode:
            log(f"{cpath}: Missing BW-CSS V2 fixes (--check failed).", "WARN")
            all_ok = False
            continue
        if dry_run:
            log(f"{cpath}: Would apply BW-CSS V2 fixes.", "INFO")
            continue

        _backup(cpath)
        if CSS_MARKER in content:
            content = re.sub(rf"\n?{re.escape(CSS_MARKER)}[\s\S]*?(?=\n/\* AZAM-PATCH:|\Z)", "", content)
        add_css = f"""
{CSS_MARKER}
{CSS_V2_MARKER}
.bw-toast {{ z-index: 100110 !important; }}
.bw-modal {{ z-index: 100095 !important; max-width: calc(100vw - 24px); max-height: calc(100vh - 76px); }}
body:not(.pnq-dark) .bw-modal, html.pnq-light .bw-modal, .pnq-theme-light .bw-modal {{
  background: var(--pnq-panel-bg, #ffffff); color: var(--pnq-panel-fg, #0f172a); border-color: var(--pnq-panel-border, #cbd5e1);
}}
body:not(.pnq-dark) .bw-src.ebgp, body:not(.pnq-dark) .bw-pill.in,
html.pnq-light .bw-src.ebgp, html.pnq-light .bw-pill.in,
.pnq-theme-light .bw-src.ebgp, .pnq-theme-light .bw-pill.in {{
  background: rgba(29, 78, 216, 0.12); color: #1e40af;
}}
body:not(.pnq-dark) .bw-src.ibgp, body:not(.pnq-dark) .bw-pill.out,
html.pnq-light .bw-src.ibgp, html.pnq-light .bw-pill.out,
.pnq-theme-light .bw-src.ibgp, .pnq-theme-light .bw-pill.out {{
  background: #e2e8f0; color: #334155;
}}
"""
        _atomic_write_text(cpath, content + add_css)
        log(f"{cpath}: Patched BW V2 z-index & Theme-var CSS.", "APPLIED")
    return all_ok


def patch_frontend_enhancements(root="/", dry_run=False, check_mode=False):
    """Deploy pnetlab-bgp-waterfall-enhancements.js + dynamic SHA-8 cache-busters into themes/*/index.html."""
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
        dst_js = os.path.join(tdir, "js", "pnetlab-bgp-waterfall-enhancements.js")
        js_ok = os.path.isfile(dst_js) and open(dst_js, "r", encoding="utf-8", errors="replace").read() == src_js
        if not js_ok:
            if check_mode:
                log(f"{theme}: pnetlab-bgp-waterfall-enhancements.js out of date (--check failed).", "WARN")
                all_ok = False
            elif dry_run:
                log(f"{theme}: Would sync pnetlab-bgp-waterfall-enhancements.js.", "INFO")
            else:
                _atomic_write_text(dst_js, src_js)
                log(f"Deployed {dst_js}.", "APPLIED")
        else:
            log(f"themes/{theme}/js/pnetlab-bgp-waterfall-enhancements.js synchronized.", "FIXED")

        idx = os.path.join(tdir, "index.html")
        if os.path.isfile(idx):
            with open(idx, "r", encoding="utf-8", errors="replace") as f:
                html = f.read()

            css_file = os.path.join(tdir, "css", "pnetlab-bgp-waterfall.css")
            css_ver = _file_ver(css_file) if os.path.isfile(css_file) else enh_ver

            new_html = re.sub(
                r'(pnetlab-bgp-waterfall\.css)(?:\?v=[^"\'\s<>]+)?',
                rf'\1?v={css_ver}',
                html,
            )
            tag = f'<script src="/themes/{theme}/js/pnetlab-bgp-waterfall-enhancements.js?v={enh_ver}"></script>'
            if "pnetlab-bgp-waterfall-enhancements.js" in new_html:
                new_html = re.sub(
                    r'<script[^>]+src=["\']/themes/[^"\']+/js/pnetlab-bgp-waterfall-enhancements\.js(?:\?[^"\']*)?["\'][^>]*></script>',
                    tag,
                    new_html,
                )
            elif "</body>" in new_html:
                new_html = new_html.replace("</body>", f"  {tag}\n</body>", 1)

            if new_html != html:
                if check_mode:
                    log(f"themes/{theme}/index.html: BW enhancements tag or cache-buster drift (--check failed).", "WARN")
                    all_ok = False
                elif dry_run:
                    log(f"themes/{theme}/index.html: Would update BW enhancements tag & cache-busters.", "INFO")
                else:
                    _backup(idx)
                    _atomic_write_text(idx, new_html)
                    log(f"themes/{theme}/index.html: Registered BW enhancements script (?v={enh_ver}).", "APPLIED")
            else:
                log(f"themes/{theme}/index.html: BW enhancements script present.", "FIXED")
    return all_ok


def patch_bgpparse(root="/", dry_run=False, check_mode=False):
    """Upgrade pnet_bgpparse.py for IPv6, Arista EOS LocPref, FRR best(...), confederations, MED & tiebreakers."""
    bpath = _rp(root, "/opt/unetlab/scripts/pnet_bgpparse.py")
    if not os.path.isfile(bpath):
        return True
    with open(bpath, "r", encoding="utf-8", errors="replace") as f:
        src = f.read()
    if PY_MARKER in src:
        log("pnet_bgpparse.py already contains universal BW-PY extensions.", "FIXED")
        return True
    if check_mode:
        log("pnet_bgpparse.py missing universal BW-PY extensions (--check failed).", "WARN")
        return False
    if dry_run:
        log("Would upgrade pnet_bgpparse.py (IPv6, EOS LocPref, FRR best(...), confeds, tiebreakers).", "INFO")
        return True

    new_src = src

    # 1. Columns helper: support Arista EOS "LocPref" alias alongside "LocPrf"
    old_cols = '''    for key, title in (("net", "Network"), ("nh", "Next Hop"),
                       ("metric", "Metric"), ("locprf", "LocPrf"),
                       ("weight", "Weight"), ("path", "Path")):
        cols[key] = header.find(title)'''
    new_cols = f'''    {PY_MARKER}
    for key, title in (("net", "Network"), ("nh", "Next Hop"),
                       ("metric", "Metric"), ("locprf", "LocPrf"),
                       ("weight", "Weight"), ("path", "Path")):
        cols[key] = header.find(title)
    if cols["locprf"] < 0:
        cols["locprf"] = header.find("LocPref")'''
    if old_cols not in new_src:
        log("Could not match _columns loop in pnet_bgpparse.py", "WARN")
        return False
    new_src = new_src.replace(old_cols, new_cols, 1)

    # 2. Tokenizer + confed-aware path length + Stage 1 dual-stack IPv4/IPv6 prefix peel
    old_parse_path = '''def _parse_path(path_str):
    """Split the Path field into (as_path, origin). The trailing token is the
    origin code (i/e/?); the rest are AS numbers, with AS_SET '{...}' and confed
    '(...)' segments preserved as strings. A locally originated route has an empty
    path (just the origin code)."""
    toks = path_str.split()
    if not toks:
        return [], None
    origin = ORIGIN_CODE.get(toks[-1])
    body = toks[:-1] if origin else toks
    as_path = []
    for t in body:
        as_path.append(int(t) if t.isdigit() else t)
    return as_path, origin'''

    new_parse_path = '''def _tokenize_as_segments(raw_str):
    """Split AS path keeping confed '(...)' and AS_SET '{...}' intact as single tokens."""
    return re.findall(r"\\([^)]+\\)|\\{[^}]+\\}|\\S+", (raw_str or "").strip())


def _aspath_len(as_path):
    """RFC 4271 / 5065 AS-path hop count: confederation '(...)' segments count as 0 hops."""
    n = 0
    for seg in (as_path or []):
        s = str(seg).strip()
        if s.startswith("(") and s.endswith(")"):
            continue
        n += 1
    return n


def _parse_path(path_str):
    """Split the Path field into (as_path, origin). The trailing token is the
    origin code (i/e/?); the rest are AS numbers, with AS_SET '{...}' and confed
    '(...)' segments preserved as strings. A locally originated route has an empty
    path (just the origin code)."""
    toks = _tokenize_as_segments(path_str)
    if not toks:
        return [], None
    origin = ORIGIN_CODE.get(toks[-1])
    body = toks[:-1] if origin else toks
    as_path = []
    for t in body:
        as_path.append(int(t) if t.isdigit() else t)
    return as_path, origin'''
    if old_parse_path not in new_src:
        log("Could not match _parse_path in pnet_bgpparse.py", "WARN")
        return False
    new_src = new_src.replace(old_parse_path, new_parse_path, 1)

    old_mnx = '''        mnx = re.match(
            r"^([sSdhxr*>=&|\\s]*?)([a-zA-Z]?)"
            r"(\\d{1,3}(?:\\.\\d{1,3}){3}(?:/\\d{1,2})?)(?=\\s|$)", ln)'''
    new_mnx = '''        mnx = re.match(
            r"^([sSdhxr*>=&|\\s]*?)([a-zA-Z]?)"
            r"(\\d{1,3}(?:\\.\\d{1,3}){3}(?:/\\d{1,2})?|(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}(?:/\\d{1,3})?)(?=\\s|$)", ln)'''
    if old_mnx not in new_src:
        log("Could not match IPv4 prefix peel regex in parse()", "WARN")
        return False
    new_src = new_src.replace(old_mnx, new_mnx, 1)

    # 3. Stage 2 detail regexes: dual-stack IPv6 next-hop + confed tokens + FRR best(...) + cluster/originator
    old_stage2_re = '''_NH_RE = re.compile(
    r"^\\s+(\\d{1,3}(?:\\.\\d{1,3}){3})(?:\\s+\\(metric (\\d+)\\))?"
    r" from (\\S+) \\((\\d{1,3}(?:\\.\\d{1,3}){3})\\)")
_AS_TOKEN = re.compile(r"^(?:\\d+|\\{[\\d,]+\\}|\\([\\d ]+\\))$")'''
    new_stage2_re = '''_NH_RE = re.compile(
    r"^\\s+(\\d{1,3}(?:\\.\\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:]+(?:%[A-Za-z0-9_.:-]+)?)(?:\\s+\\((?:inaccessible|metric (\\d+))\\))?"
    r"\\s+from\\s+(\\S+)\\s+\\((\\d{1,3}(?:\\.\\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:]+)\\)")
_AS_TOKEN = re.compile(r"^(?:\\d+|\\{[\\d,\\s]+\\}|\\([\\d\\s]+\\))$")'''
    if old_stage2_re not in new_src:
        log("Could not match Stage 2 _NH_RE in pnet_bgpparse.py", "WARN")
        return False
    new_src = new_src.replace(old_stage2_re, new_stage2_re, 1)

    old_asline = '''    out = []
    for t in head.split():'''
    new_asline = '''    out = []
    for t in _tokenize_as_segments(head):'''
    if old_asline not in new_src:
        log("Could not match _is_aspath_line loop in pnet_bgpparse.py", "WARN")
        return False
    new_src = new_asline.join(new_src.split(old_asline, 1))

    old_parse_detail_body = '''        nh = _NH_RE.match(ln)
        if nh:
            cur = {"as_path": list(pending), "local": (pending == [] and
                   _saw_local(ln, text)),
                   "next_hop": nh.group(1),
                   "igp_metric": int(nh.group(2)) if nh.group(2) else None,
                   "from_peer": nh.group(3), "router_id": nh.group(4),
                   "origin": None, "metric": None, "local_pref": None,
                   "weight": 0, "valid": False, "source": None, "best": False,
                   "flags": []}
            if pending_type is not None:                # NX-OS staged attributes
                cur["source"] = pending_type["source"]
                cur["valid"] = pending_type["valid"]
                cur["best"] = pending_type["best"]
                pending_type = None
            out["paths"].append(cur)
            continue
        if _ORIGIN_RE.match(ln) and cur is not None:
            clauses = [c.strip() for c in ln.strip().split(",")]
            cur["flags"] = clauses
            mo = _ORIGIN_RE.match(ln)
            cur["origin"] = mo.group(1).lower()
            # IOS writes "metric N"; NX-OS writes "MED N" — accept either.
            mm = re.search(r"\\b(?:metric|MED) (\\d+)", ln)
            if mm:
                cur["metric"] = int(mm.group(1))
            ml = re.search(r"\\blocalpref (\\d+)", ln)
            if ml:
                cur["local_pref"] = int(ml.group(1))
            mw = re.search(r"\\bweight (\\d+)", ln)
            if mw:
                cur["weight"] = int(mw.group(1))
            # OR-semantics: keep any valid/source/best already set from a NX-OS
            # "Path type:" line (its Origin line carries none of these), while still
            # reading them from the IOS Origin line where they DO live.
            cur["valid"] = cur["valid"] or ("valid" in clauses)
            if "internal" in clauses:
                cur["source"] = "ibgp"
            elif "external" in clauses:
                cur["source"] = "ebgp"
            if "local" in clauses or "sourced" in clauses:
                cur["local"] = True
            cur["best"] = cur["best"] or ("best" in clauses)
            # device-reported multipath membership (gated by `maximum-paths`): the
            # Origin line carries "multipath" on each co-installed non-best path.
            cur["multipath"] = "multipath" in clauses
            cur = None
            continue'''

    new_parse_detail_body = '''        nh = _NH_RE.match(ln)
        if nh:
            nh_clean = nh.group(1).split("%", 1)[0]
            cur = {"as_path": list(pending), "local": (pending == [] and
                   _saw_local(ln, text)),
                   "next_hop": nh_clean,
                   "igp_metric": int(nh.group(2)) if nh.group(2) else None,
                   "from_peer": nh.group(3), "router_id": nh.group(4),
                   "origin": None, "metric": None, "local_pref": None,
                   "weight": 0, "valid": False, "source": None, "best": False,
                   "cluster_len": 0, "originator_id": None,
                   "inaccessible": "(inaccessible)" in ln.lower(),
                   "flags": []}
            if pending_type is not None:                # NX-OS staged attributes
                cur["source"] = pending_type["source"]
                cur["valid"] = pending_type["valid"]
                cur["best"] = pending_type["best"]
                pending_type = None
            out["paths"].append(cur)
            continue
        if cur is not None:
            mc = re.match(r"^\\s+Cluster list:\\s*(.+)$", ln, re.IGNORECASE)
            if mc:
                cur["cluster_len"] = len(mc.group(1).replace(",", " ").split())
                continue
            morig = re.match(r"^\\s+Originator:\\s*(\\S+)", ln, re.IGNORECASE)
            if morig:
                cur["originator_id"] = morig.group(1).rstrip(",")
                continue
        if _ORIGIN_RE.match(ln) and cur is not None:
            clauses = [c.strip() for c in ln.strip().split(",")]
            cur["flags"] = clauses
            mo = _ORIGIN_RE.match(ln)
            cur["origin"] = mo.group(1).lower()
            # IOS writes "metric N"; NX-OS writes "MED N" — accept either.
            mm = re.search(r"\\b(?:metric|MED) (\\d+)", ln)
            if mm:
                cur["metric"] = int(mm.group(1))
            ml = re.search(r"\\blocalpref (\\d+)", ln)
            if ml:
                cur["local_pref"] = int(ml.group(1))
            mw = re.search(r"\\bweight (\\d+)", ln)
            if mw:
                cur["weight"] = int(mw.group(1))
            # OR-semantics: keep any valid/source/best already set from a NX-OS
            # "Path type:" line (its Origin line carries none of these), while still
            # reading them from the IOS Origin line where they DO live.
            is_valid_clause = ("valid" in clauses) or any(c.startswith("valid ") for c in clauses)
            cur["valid"] = (cur["valid"] or is_valid_clause) and not cur.get("inaccessible", False)
            if any(c == "internal" or c.startswith("internal ") for c in clauses):
                cur["source"] = "ibgp"
            elif any(c == "external" or c.startswith("external ") for c in clauses):
                cur["source"] = "ebgp"
            if any(c in ("local", "sourced") for c in clauses):
                cur["local"] = True
            cur["best"] = cur["best"] or any(
                c == "best" or c.startswith("best ") or c.startswith("best(")
                for c in clauses
            )
            # device-reported multipath membership (gated by `maximum-paths`): the
            # Origin line carries "multipath" on each co-installed non-best path.
            cur["multipath"] = any(c == "multipath" or c.startswith("multipath ") for c in clauses)
            cur = None
            continue'''
    if old_parse_detail_body not in new_src:
        log("Could not match parse_detail() body in pnet_bgpparse.py", "WARN")
        return False
    new_src = new_src.replace(old_parse_detail_body, new_parse_detail_body, 1)

    old_saw_local = '''def _saw_local(nh_line, text):
    """A next-hop of 0.0.0.0 strongly implies a locally originated route; the
    Origin-line 'local'/'sourced' flag confirms it (set later)."""
    return nh_line.strip().startswith("0.0.0.0")'''
    new_saw_local = '''def _saw_local(nh_line, text):
    """A next-hop of 0.0.0.0 or :: strongly implies a locally originated route."""
    return bool(re.match(r"^(?:0\\.0\\.0\\.0|::)(?:\\s|$)", nh_line.strip()))'''
    if old_saw_local not in new_src:
        log("Could not match _saw_local in pnet_bgpparse.py", "WARN")
        return False
    new_src = new_src.replace(old_saw_local, new_saw_local, 1)

    # 4. Upgrade _RUNGS, waterfall_paths(), and decide()
    old_rungs_decide = '''_RUNGS = (
    ("Weight",                 lambda p: -(p.get("weight") or 0)),
    ("Local preference",       lambda p: -(p["local_pref"] if p.get("local_pref")
                                           is not None else 100)),
    ("Locally originated",     lambda p: 0 if p.get("local") else 1),
    ("AS-path length",         lambda p: len(p.get("as_path") or [])),
    ("Origin code",            lambda p: _ORIGIN_ORDER.get(p.get("origin"), 3)),
    ("MED",                    lambda p: p["metric"] if p.get("metric")
                                         is not None else 0),
    ("eBGP over iBGP",         lambda p: 0 if p.get("source") == "ebgp" else 1),
    ("IGP metric to next-hop", lambda p: p["igp_metric"] if p.get("igp_metric")
                                         is not None else float("inf")),
    ("Router ID",              lambda p: _rid_key(p.get("router_id"))),
)


def _rid_key(rid):
    if not rid:
        return (999, 999, 999, 999)
    try:
        return tuple(int(x) for x in rid.split("."))
    except ValueError:
        return (999, 999, 999, 999)


def waterfall_paths(detail):
    """Normalise parse_detail() paths into the candidate list the waterfall walks,
    labelled P1..Pn in table order."""
    rows = []
    for i, p in enumerate(detail.get("paths", [])):
        rows.append({
            "id": "P%d" % (i + 1),
            "next_hop": p["next_hop"], "as_path": p["as_path"],
            "as_len": len(p["as_path"]), "origin": p["origin"],
            "metric": p["metric"], "local_pref": p["local_pref"],
            "weight": p["weight"], "source": p["source"],
            "igp_metric": p["igp_metric"], "router_id": p["router_id"],
            "local": p.get("local", False), "valid": p["valid"],
            "best": p["best"], "multipath": p.get("multipath", False),
        })
    return rows


def decide(paths):
    """Run the best-path ladder over waterfall_paths(). Returns the winner, the
    rung that decided it, and per-rung survivors/eliminated for the UI. Invalid
    paths (no next-hop reachability) are dropped first — they never compete."""
    alive = [p for p in paths if p.get("valid", True)]
    if not alive:
        return {"winner": None, "decided_at": None, "rungs": [], "multipath": [],
                "note": "no valid paths"}
    # Device-installed multipath set (best + every "multipath"-flagged path),
    # gated by `maximum-paths`. The ladder below always resolves to ONE winner
    # (Router ID breaks any remaining tie), so the co-installed set has to come
    # from the device flags — and once the survivors narrow to exactly this set
    # we STOP the ladder, because the device shares the load there rather than
    # applying the Router-ID / oldest-path tiebreakers to pick just one.
    installed = [p for p in paths if p.get("best") or p.get("multipath")]
    mp_set = set(p["id"] for p in installed) if len(installed) > 1 else set()
    rungs = []
    winner = decided_at = multipath_at = None
    for name, key in _RUNGS:
        narrowed_to_mp = (bool(mp_set) and len(alive) > 1 and
                          set(p["id"] for p in alive) == mp_set)
        if narrowed_to_mp and multipath_at is None:
            multipath_at = name
        if winner is not None or len(alive) == 1 or narrowed_to_mp:
            if winner is None and not narrowed_to_mp:
                winner = alive[0]["id"]      # single valid path: best by default
            rungs.append({"name": name, "reached": False,
                          "survivors": [p["id"] for p in alive], "eliminated": []})
            continue
        vals = {p["id"]: key(p) for p in alive}
        best = min(vals.values())
        survivors = [p for p in alive if vals[p["id"]] == best]
        elim = [p["id"] for p in alive if vals[p["id"]] != best]
        rungs.append({"name": name, "reached": True,
                      "survivors": [p["id"] for p in survivors],
                      "eliminated": elim})
        alive = survivors
        if len(alive) == 1:
            winner, decided_at = alive[0]["id"], name
    if winner is None:
        winner = alive[0]["id"]
    best_flagged = next((p["id"] for p in paths if p.get("best")), None)
    if best_flagged:
        winner = best_flagged                # headline winner = device's best
    return {"winner": winner, "decided_at": decided_at, "rungs": rungs,
            "multipath": sorted(mp_set) if mp_set else [],
            "multipath_at": multipath_at}'''

    new_rungs_decide = '''def _first_nbr_as(p):
    for seg in (p.get("as_path") or []):
        s = str(seg).strip()
        if s.startswith("(") and s.endswith(")"):
            continue
        return s
    return None


def _ip_sort_key(addr):
    import ipaddress
    if not addr:
        return (9, (999,))
    clean = str(addr).strip().split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(clean)
        return (ip.version, tuple(ip.packed))
    except ValueError:
        return (9, tuple(ord(c) for c in clean))


def _rid_key(rid):
    if not rid:
        return (999, 999, 999, 999)
    try:
        return tuple(int(x) for x in rid.split("."))
    except ValueError:
        return _ip_sort_key(rid)


_RUNGS = (
    ("Weight",                 lambda p: -(p.get("weight") or 0)),
    ("Local preference",       lambda p: -(p["local_pref"] if p.get("local_pref")
                                           is not None else 100)),
    ("Locally originated",     lambda p: 0 if p.get("local") else 1),
    ("AS-path length",         lambda p: _aspath_len(p.get("as_path"))),
    ("Origin code",            lambda p: _ORIGIN_ORDER.get(p.get("origin"), 3)),
    ("MED",                    lambda p: p["metric"] if p.get("metric")
                                         is not None else 0),
    ("eBGP over iBGP",         lambda p: 0 if p.get("source") == "ebgp" else 1),
    ("IGP metric to next-hop", lambda p: p["igp_metric"] if p.get("igp_metric")
                                         is not None else float("inf")),
    ("Router ID",              lambda p: _rid_key(p.get("originator_id") or p.get("router_id"))),
    ("Cluster-List length",    lambda p: int(p.get("cluster_len") or 0)),
    ("Neighbor address",       lambda p: _ip_sort_key(p.get("from_peer"))),
)


def waterfall_paths(detail):
    """Normalise parse_detail() paths into the candidate list the waterfall walks,
    labelled P1..Pn in table order."""
    rows = []
    for i, p in enumerate(detail.get("paths", [])):
        rows.append({
            "id": "P%d" % (i + 1),
            "next_hop": p["next_hop"], "as_path": p["as_path"],
            "as_len": _aspath_len(p["as_path"]), "origin": p["origin"],
            "metric": p["metric"], "local_pref": p["local_pref"],
            "weight": p["weight"], "source": p["source"],
            "igp_metric": p["igp_metric"], "router_id": p["router_id"],
            "from_peer": p.get("from_peer"), "cluster_len": p.get("cluster_len", 0),
            "originator_id": p.get("originator_id"),
            "local": p.get("local", False), "valid": p["valid"],
            "best": p["best"], "multipath": p.get("multipath", False),
        })
    return rows


def decide(paths):
    """Run the best-path ladder over waterfall_paths(). Returns the winner, the
    rung that decided it, and per-rung survivors/eliminated for the UI. Invalid
    paths (no next-hop reachability) are dropped first — they never compete."""
    invalid_ids = [p["id"] for p in paths if not p.get("valid", True)]
    alive = [p for p in paths if p.get("valid", True)]
    if not alive:
        return {"winner": None, "decided_at": None, "rungs": [], "multipath": [],
                "invalid_paths": invalid_ids, "note": "no valid paths"}
    installed = [p for p in paths if p.get("best") or p.get("multipath")]
    mp_set = set(p["id"] for p in installed) if len(installed) > 1 else set()
    rungs = []
    winner = decided_at = multipath_at = None
    for name, key in _RUNGS:
        narrowed_to_mp = (bool(mp_set) and len(alive) > 1 and
                          set(p["id"] for p in alive) == mp_set)
        if narrowed_to_mp and multipath_at is None:
            multipath_at = name
        if winner is not None or len(alive) == 1 or narrowed_to_mp:
            if winner is None and not narrowed_to_mp:
                winner = alive[0]["id"]
            rungs.append({"name": name, "reached": False,
                          "survivors": [p["id"] for p in alive], "eliminated": []})
            continue
        # RFC 4271: MED only compares across paths from the SAME neighbor AS (absent always-compare-med).
        if name == "MED":
            nbrs = set(_first_nbr_as(p) for p in alive if _first_nbr_as(p) is not None)
            if len(nbrs) > 1:
                rungs.append({"name": name, "reached": False,
                              "survivors": [p["id"] for p in alive], "eliminated": []})
                continue
        vals = {p["id"]: key(p) for p in alive}
        best = min(vals.values())
        survivors = [p for p in alive if vals[p["id"]] == best]
        elim = [p["id"] for p in alive if vals[p["id"]] != best]
        rungs.append({"name": name, "reached": True,
                      "survivors": [p["id"] for p in survivors],
                      "eliminated": elim})
        alive = survivors
        if len(alive) == 1:
            winner, decided_at = alive[0]["id"], name
    if winner is None:
        winner = alive[0]["id"]
    best_flagged = next((p["id"] for p in paths if p.get("best")), None)
    if best_flagged:
        winner = best_flagged
    valid_paths = [p for p in paths if p.get("valid", True)]
    if decided_at is None and len(valid_paths) > 1 and not mp_set:
        decided_at = "Oldest path / device tiebreak"
    return {"winner": winner, "decided_at": decided_at, "rungs": rungs,
            "multipath": sorted(mp_set) if mp_set else [],
            "multipath_at": multipath_at, "invalid_paths": invalid_ids}'''

    if old_rungs_decide not in new_src:
        log("Could not match _RUNGS/decide in pnet_bgpparse.py", "WARN")
        return False
    new_src = new_src.replace(old_rungs_decide, new_rungs_decide, 1)

    # 5. Append comprehensive self-tests (IPv6, EOS LocPref, FRR best(...), confeds, cross-AS MED, peer IP tiebreak)
    old_end = '''    print("\\n%d failure(s)" % fails)'''
    extra_tests = '''    # ---- BW-PY universal tests: IPv6, EOS LocPref, FRR best(...), Confed, Cross-AS MED, Peer IP ----
    V6_TBL = (
        "     Network          Next Hop            Metric LocPref Weight Path\\n"
        " *>i2001:db8:1::/48   2001:db8:0:1::2          0    150      0 65010 i\\n"
        " * i                  2001:db8:0:2::2          0    100      0 65020 i\\n"
    )
    pv6 = parse(V6_TBL)
    check(len(pv6["prefixes"]) == 1 and pv6["prefixes"][0]["prefix"] == "2001:db8:1::/48",
          "BW-PY: IPv6 glued prefix + EOS LocPref parsed")
    check(pv6["prefixes"][0]["paths"][0]["local_pref"] == 150,
          "BW-PY: Arista EOS LocPref header recognized (150)")

    V6_DET = (
        "BGP routing table entry for 2001:db8:1::/48, version 9\\n"
        "Paths: (2 available, best #1, table default)\\n"
        "  65010\\n"
        "    2001:db8:0:1::2 (metric 15) from 2001:db8:0:1::2 (3.3.3.3)\\n"
        "      Origin IGP, metric 10, localpref 100, weight 0, valid, external, best (Older Path)\\n"
        "  (65001 65002) 65020\\n"
        "    fe80::2%eth0 from fe80::2 (3.3.3.3)\\n"
        "      Origin IGP, metric 5, localpref 100, weight 0, valid, external\\n"
    )
    dv6 = parse_detail(V6_DET)
    check(len(dv6["paths"]) == 2 and dv6["paths"][0]["best"],
          "BW-PY: IPv6 detail + FRR 'best (Older Path)' clause parsed")
    check(dv6["paths"][1]["next_hop"] == "fe80::2" and _aspath_len(dv6["paths"][1]["as_path"]) == 1,
          "BW-PY: IPv6 link-local zone stripped & confederation (65001 65002) counts as 0 hops")
    decv6 = decide(waterfall_paths(dv6))
    check(decv6["winner"] == "P1" and decv6["decided_at"] == "IGP metric to next-hop",
          "BW-PY: cross-AS MED skipped (nbr AS 65010 vs 65020), confed len=1 ties P1, decided at IGP metric (got %s/%s)"
          % (decv6["winner"], decv6["decided_at"]))

    peer_tie = [
        {"id": "P1", "weight": 0, "local_pref": 100, "as_path": [65010], "origin": "igp",
         "metric": 0, "source": "ebgp", "igp_metric": 10, "router_id": "3.3.3.3",
         "from_peer": "10.1.12.9", "valid": True},
        {"id": "P2", "weight": 0, "local_pref": 100, "as_path": [65010], "origin": "igp",
         "metric": 0, "source": "ebgp", "igp_metric": 10, "router_id": "3.3.3.3",
         "from_peer": "10.1.12.2", "valid": True},
    ]
    dpt = decide(peer_tie)
    check(dpt["winner"] == "P2" and dpt["decided_at"] == "Neighbor address",
          "BW-PY: ties past Router ID resolve via lowest Neighbor address (got %s/%s)" % (dpt["winner"], dpt["decided_at"]))
''' + old_end
    if old_end not in new_src:
        log("Could not match self-test trailer in pnet_bgpparse.py", "WARN")
        return False
    new_src = new_src.replace(old_end, extra_tests, 1)

    _backup(bpath)
    _atomic_write_text(bpath, new_src, mode=0o755, www_chown=False)
    log("Upgraded pnet_bgpparse.py (IPv6, EOS LocPref, FRR best(...), confeds, cross-AS MED, tiebreakers).", "APPLIED")
    return True


def rollback(root="/", dry_run=False):
    patterns = [
        "/opt/unetlab/scripts/pnet_bgpparse.py",
        "/opt/unetlab/html/themes/*/css/pnetlab-bgp-waterfall.css",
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
    for p in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/js/pnetlab-bgp-waterfall-enhancements.js"))):
        if dry_run:
            log(f"Would remove {p}", "INFO")
        else:
            os.remove(p)
            log(f"Removed {p}", "FIXED")
        n += 1
    log(f"BGP Waterfall rollback complete ({n} item(s)).", "INFO")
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
    ok &= patch_css(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_frontend_enhancements(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_bgpparse(root=root, dry_run=dry, check_mode=chk)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
