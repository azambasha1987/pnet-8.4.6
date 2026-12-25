#!/usr/bin/env python3
"""Patch PNETLab 8.4.6 lab-shell island so Fit View ([ ]) truly centers the topology.

Root causes fixed:
  1. Upstream bk() / W$() inflates padding along full canvas edges to avoid
     #pnq-sysmon and .svelte-flow__minimap, shifting Fit View asymmetrically up
     and left away from true canvas center even when corners are empty.
     Returning symmetric base padding puts Fit View at exact canvas center.
  2. Upstream Yn() refreshes rebuild node/decoration objects via j_() without
     preserving .measured ({width, height}). With onlyRenderVisibleElements=true,
     panned off-screen nodes never re-measure, leaving nodesInitialized=false so
     Fit View silently stalls. Carrying over .measured fixes off-screen Fit View.

Also maintains `?v=azam2` cache-busting on themes/*/index.html.
"""

import glob
import hashlib
import os
import re
import shutil
import sys

THEME_INDEX_GLOBS = [
    "/opt/unetlab/html/themes/default/index.html",
    "/opt/unetlab/html/themes/*/index.html",
]
LAB_SHELL_GLOBS = [
    "/opt/unetlab/html/themes/default/islands/js/lab-shell.*.js",
    "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js",
]

PATCH_MARKER_FIT = "/* AZAM-PATCH:FITVIEW */"
PATCH_MARKER_MEAS = "/* AZAM-PATCH:FITVIEW-MEASURED */"
CACHE_VERSION = "azam3"

BK_RE = re.compile(
    r'(?P<head>function\s+[A-Za-z_$][\w$]*\((?P<pad>[A-Za-z_$][\w$]*),'
    r'[A-Za-z_$][\w$]*=null,[A-Za-z_$][\w$]*=typeof document<"u"\?document:null\)\{)'
    r'try\{if\(![A-Za-z_$][\w$]*\)return\s+(?P=pad);'
    r'const\s+[A-Za-z_$][\w$]*=[A-Za-z_$][\w$]*&&[A-Za-z_$][\w$]*\.querySelector\("\.svelte-flow"\)\|\|'
    r'[A-Za-z_$][\w$]*\.querySelector\("\.pnq-canvas-flow \.svelte-flow"\),'
    r'[A-Za-z_$][\w$]*=[A-Za-z_$][\w$]*\([A-Za-z_$][\w$]*\);if\(![A-Za-z_$][\w$]*\)return\s+(?P=pad);'
    r'const\s+[A-Za-z_$][\w$]*=[A-Za-z_$][\w$]*\.map\([^;]+?\)\.filter\(Boolean\),'
    r'[A-Za-z_$][\w$]*=\[[A-Za-z_$][\w$]*\([A-Za-z_$][\w$]*\.querySelector\("\.svelte-flow__minimap"\)\)\]\.filter\(Boolean\);'
    r'return\s+[A-Za-z_$][\w$]*\((?P=pad),[^;]+?\)\}catch\{return\s+(?P=pad)\}\}'
)

J_RE = re.compile(
    r'(?P<head>function\s+[A-Za-z_$][\w$]*\((?P<prev>[A-Za-z_$][\w$]*),(?P<next>[A-Za-z_$][\w$]*)\)\{)'
    r'const\s+(?P<sel>[A-Za-z_$][\w$]*)=new Set;'
    r'for\(const\s+(?P<item>[A-Za-z_$][\w$]*)\s+of\s+(?P=prev)\|\|\[\]\)'
    r'(?P=item)&&(?P=item)\.selected&&(?P=sel)\.add\((?P=item)\.id\);'
    r'return\s+(?P=sel)\.size===0\?(?P=next):(?P=next)\.map\((?P=item)=>(?P=sel)\.has\((?P=item)\.id\)&&!(?P=item)\.selected\?'
    r'\{\.\.\.(?P=item),selected:!0\}:(?P=item)\)\}'
)

INDEX_SCRIPT_RE_TMPL = r'(/themes/[^/"\'\s>]+/islands/js/{fname})(?:\?[^"\'\s>]+)?'
INDEX_ANY_LABSHELL_RE = re.compile(
    r'(/themes/[^/"\'\s>]+/islands/js/lab-shell\.[^/"\'\s>?]+\.js)(\?[^"\'\s>]+)?'
)


def log(msg, level="INFO"):
    print(f"[{level}] {msg}")


def _atomic_write_text(target_path, content, st_stat=None):
    parent = os.path.dirname(target_path) or "."
    tmp_path = os.path.join(parent, f".{os.path.basename(target_path)}.tmp.{os.getpid()}")
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    if st_stat is not None:
        os.chmod(tmp_path, st_stat.st_mode & 0o777)
        if hasattr(os, "chown"):
            try:
                os.chown(tmp_path, st_stat.st_uid, st_stat.st_gid)
            except OSError:
                pass
    else:
        os.chmod(tmp_path, 0o644)
        try:
            shutil.chown(tmp_path, user="www-data", group="www-data")
        except (LookupError, PermissionError, OSError):
            pass
    os.replace(tmp_path, target_path)


def _discover_targets(explicit_paths=None, root="/"):
    if explicit_paths:
        return [p for p in explicit_paths if os.path.isfile(p)]
    seen = set()
    targets = []
    globs = LAB_SHELL_GLOBS if root == "/" else [
        os.path.join(root, p.lstrip("/")) for p in LAB_SHELL_GLOBS
    ]
    for pattern in globs:
        for path in sorted(glob.glob(pattern)):
            name = os.path.basename(path)
            if name.endswith(".orig") or ".tmp." in name:
                continue
            real = os.path.realpath(path)
            if real in seen:
                continue
            seen.add(real)
            targets.append(path)
    return targets


def _theme_index_for_bundle(bundle_path):
    islands_js_dir = os.path.dirname(bundle_path)
    islands_dir = os.path.dirname(islands_js_dir)
    theme_dir = os.path.dirname(islands_dir)
    candidate = os.path.join(theme_dir, "index.html")
    return candidate if os.path.isfile(candidate) else None


def _build_patched_bk(match):
    return f"{match.group('head')}{PATCH_MARKER_FIT}return {match.group('pad')};}}"


def _build_patched_j(match):
    prev = match.group("prev")
    nxt = match.group("next")
    return (
        f"{match.group('head')}{PATCH_MARKER_MEAS}"
        f"const _azs=new Set,_azm=new Map;"
        f"for(const _azr of {prev}||[])if(_azr){{_azr.selected&&_azs.add(_azr.id);"
        f"_azr.measured&&_azr.measured.width>0&&_azr.measured.height>0&&_azm.set(_azr.id,_azr.measured)}}"
        f"return _azs.size===0&&_azm.size===0?{nxt}:{nxt}.map(_azr=>{{"
        f"const _aza=_azs.has(_azr.id)&&!_azr.selected,_azb=!_azr.measured&&_azm.get(_azr.id);"
        f"return _aza||_azb?{{..._azr,...(_aza?{{selected:!0}}:{{}}),...(_azb?{{measured:_azb}}:{{}})}}:_azr}})}}"
    )


def patch_lab_shell_file(target_path, dry_run=False, check_mode=False):
    with open(target_path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    fname = os.path.basename(target_path)
    has_fit = PATCH_MARKER_FIT in content
    has_meas = PATCH_MARKER_MEAS in content
    if has_fit and has_meas:
        log(f"{fname}: Already patched for symmetric Fit View centering & measured preservation.", "FIXED")
        return "patched"

    need_fit = not has_fit
    need_meas = not has_meas
    new_content = content
    applied_any = has_fit or has_meas

    if need_fit:
        fit_matches = list(BK_RE.finditer(new_content))
        if len(fit_matches) == 1:
            m = fit_matches[0]
            new_content = new_content[:m.start()] + _build_patched_bk(m) + new_content[m.end():]
            applied_any = True
        elif len(fit_matches) == 0 and not re.search(r'\["pnetlab-quickbar",\s*"pnq-sysmon"\]', new_content):
            log(f"{fname}: Upstream Fit View no longer uses asymmetric obstacle padding.", "UPSTREAM RESOLVED")
        else:
            log(f"{fname}: Expected 1 Fit View padding helper bk(), found {len(fit_matches)}.", "WARN")
            return "failed"

    if need_meas:
        meas_matches = list(J_RE.finditer(new_content))
        if len(meas_matches) == 1:
            m = meas_matches[0]
            new_content = new_content[:m.start()] + _build_patched_j(m) + new_content[m.end():]
            applied_any = True
        elif len(meas_matches) == 0 and re.search(r'new Set[^;]{0,120}\.selected[^}]{0,220}\.measured', new_content):
            log(f"{fname}: Upstream node merge already preserves .measured.", "UPSTREAM RESOLVED")
        else:
            log(f"{fname}: Expected 1 selection/node merge helper j_(), found {len(meas_matches)}.", "WARN")
            return "failed"

    if new_content == content:
        return "patched" if applied_any else "upstream"

    if check_mode:
        log(f"{fname}: Needs Fit View centering/measured patch (--check failed).", "WARN")
        return "failed"
    if dry_run:
        log(f"{fname}: Would patch Fit View symmetric padding & measured preservation.", "APPLIED")
        return "patched"

    st_stat = os.stat(target_path)
    backup_path = target_path + ".orig"
    if not os.path.exists(backup_path):
        shutil.copy2(target_path, backup_path)
        log(f"Created backup: {backup_path}", "BACKUP")

    _atomic_write_text(target_path, new_content, st_stat=st_stat)
    log(f"{fname}: Patched Fit View symmetric centering & measured preservation.", "APPLIED")
    return "patched"


def _file_ver(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(65536), b""):
            h.update(blk)
    return "azam-" + h.hexdigest()[:8]


def update_theme_index(bundles, dry_run=False, check_mode=False):
    updated_ok = True
    by_index = {}
    for bpath in bundles:
        idx = _theme_index_for_bundle(bpath)
        if idx:
            by_index.setdefault(idx, []).append(bpath)

    for idx_path, bpaths in sorted(by_index.items()):
        with open(idx_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        new_content = content
        matched = False
        applied_vers = []
        for bpath in bpaths:
            bname = os.path.basename(bpath)
            bver = _file_ver(bpath)
            pat = re.compile(INDEX_SCRIPT_RE_TMPL.format(fname=re.escape(bname)))
            if pat.search(new_content):
                matched = True
                applied_vers.append(bver)
                new_content = pat.sub(rf"\1?v={bver}", new_content)

        ver_label = ",".join(applied_vers) or CACHE_VERSION
        if not matched:
            log(f"{idx_path}: No matching lab-shell script tag found for {', '.join(os.path.basename(p) for p in bpaths)}.", "WARN")
            updated_ok = False
            continue

        if new_content == content:
            try:
                disp = os.path.relpath(idx_path, os.path.join(os.path.dirname(os.path.dirname(idx_path))))
            except ValueError:
                disp = idx_path
            log(f"{disp}: lab-shell cache-buster ?v={ver_label} already set.", "FIXED")
            continue

        if check_mode:
            log(f"{idx_path}: Missing ?v={ver_label} cache-buster on lab-shell script tag (--check failed).", "WARN")
            updated_ok = False
            continue
        if dry_run:
            log(f"{idx_path}: Would bump lab-shell cache-buster to ?v={ver_label}.", "APPLIED")
            continue

        st_stat = os.stat(idx_path)
        backup_path = idx_path + ".orig"
        if not os.path.exists(backup_path):
            shutil.copy2(idx_path, backup_path)
            log(f"Created backup: {backup_path}", "BACKUP")

        _atomic_write_text(idx_path, new_content, st_stat=st_stat)
        log(f"{idx_path}: Updated lab-shell cache-buster to ?v={ver_label}.", "APPLIED")

    return updated_ok


def _has_remaining_azam_marker(idx_path):
    theme_dir = os.path.dirname(idx_path)
    for js_path in sorted(glob.glob(os.path.join(theme_dir, "islands", "js", "lab-shell.*.js"))):
        if not os.path.isfile(js_path):
            continue
        with open(js_path, "r", encoding="utf-8", errors="replace") as jf:
            if "AZAM-PATCH:" in jf.read():
                return True
    return False


def rollback(bundles, root="/"):
    restored = 0
    for bpath in bundles:
        backup = bpath + ".orig"
        if os.path.isfile(backup):
            st_stat = os.stat(bpath) if os.path.exists(bpath) else os.stat(backup)
            with open(backup, "r", encoding="utf-8", errors="replace") as f:
                orig = f.read()
            _atomic_write_text(bpath, orig, st_stat=st_stat)
            os.remove(backup)
            log(f"Restored {bpath} from .orig backup.", "INFO")
            restored += 1

    globs = THEME_INDEX_GLOBS if root == "/" else [
        os.path.join(root, p.lstrip("/")) for p in THEME_INDEX_GLOBS
    ]
    for pattern in globs:
        for idx_path in sorted(glob.glob(pattern)):
            if not os.path.isfile(idx_path):
                continue
            if _has_remaining_azam_marker(idx_path):
                log(f"Keeping ?v=azam* in {idx_path} (sibling lab-shell.*.js still contains AZAM-PATCH: marker).", "INFO")
                continue
            with open(idx_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            cleaned = INDEX_ANY_LABSHELL_RE.sub(
                lambda m: m.group(1) if str(m.group(2) or "").startswith("?v=azam") else m.group(0),
                content,
            )
            if cleaned != content:
                st_stat = os.stat(idx_path)
                _atomic_write_text(idx_path, cleaned, st_stat=st_stat)
                log(f"Removed ?v={CACHE_VERSION} from {idx_path}.", "INFO")
                restored += 1

    log(f"Canvas Fit View rollback complete ({restored} change(s)).", "INFO")
    return True


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Patch PNETLab 8.4.6 lab-shell Fit View centering & measured dimensions")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rollback", action="store_true")
    ap.add_argument("--root", default="/")
    ap.add_argument("explicit", nargs="*")
    ns = ap.parse_args()

    check_mode = ns.check
    dry_run = ns.dry_run
    rollback_mode = ns.rollback
    explicit = ns.explicit

    bundles = _discover_targets(explicit, root=ns.root)
    if not bundles:
        log("No matching lab-shell.*.js bundle found under /opt/unetlab/html/themes/.", "WARN")
        sys.exit(1 if check_mode else 0)

    if rollback_mode:
        sys.exit(0 if rollback(bundles, root=ns.root) else 1)

    all_ok = True
    patched_bundles = []
    for bpath in bundles:
        state = patch_lab_shell_file(bpath, dry_run=dry_run, check_mode=check_mode)
        if state == "failed":
            all_ok = False
        elif state == "patched":
            patched_bundles.append(bpath)

    if not explicit and patched_bundles:
        if not update_theme_index(patched_bundles, dry_run=dry_run, check_mode=check_mode):
            all_ok = False

    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
