#!/usr/bin/env python3
"""Patch PNETLab 8.4.6 lab-shell island to preserve node display names in telnet:// URLs.

Root cause:
  PNETLab 8.4.x /api/labs/session/nodes returns bare "telnet://<ip>:<port>" URLs,
  and the lab-shell bundle's Tv() launcher passes raw telnet:// URLs directly to
  $3(url) without appending #<node_name>. Windows protocol helpers such as
  eve_telnet.vbs rely on the URL fragment (#<device_name>) to pass /N "<name>"
  to SecureCRT; without it, tabs show the hypervisor IP address instead of node
  names.

  Because /themes/default/islands/js/lab-shell.<hash>.js is served with
  `Cache-Control: public, max-age=31536000, immutable`, this script also adds
  `?v=azam1` cache-busting to the active script tag in
  /opt/unetlab/html/themes/default/index.html.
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

PATCH_MARKER = "/* AZAM-PATCH:CONSOLE-NAMES */"
CACHE_VERSION = "azam3"

# Matches the native console branch inside Tv(url, proto, name, ...),
# independent of Terser/Rollup minified identifier names across releases.
TV_NATIVE_RE = re.compile(
    r'(?P<head>if\(\s*/\^\((?:telnet\|ssh\|vnc\|spice\|winbox)\):/i\.test\((?P<url>[A-Za-z_$][\w$]*)\)\)\{)'
    r'(?P<open>[A-Za-z_$][\w$]*)\((?P=url)\);'
    r'(?P<tail>(?:const|let|var)\s+(?P<proto>[A-Za-z_$][\w$]*)=\(String\((?P=url)\)\.split\(":"\)\[0\]\|\|"native"\)\.toLowerCase\(\);'
    r'return\s+(?P<notify>[A-Za-z_$][\w$]*)\("Opening "\+(?P<title>[A-Za-z_$][\w$]*)\+" in your "\+(?P=proto)\.toUpperCase\(\)\+" client)'
)

TV_UPSTREAM_FIXED_RE = re.compile(
    r'if\(\s*/\^\(telnet\|ssh\|vnc\|spice\|winbox\):/i\.test\([A-Za-z_$][\w$]*\)\)\{[^}]{0,350}(?:"#"|\'#\')'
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
    # /opt/unetlab/html/themes/<theme>/islands/js/lab-shell.<hash>.js -> themes/<theme>/index.html
    islands_js_dir = os.path.dirname(bundle_path)
    islands_dir = os.path.dirname(islands_js_dir)
    theme_dir = os.path.dirname(islands_dir)
    candidate = os.path.join(theme_dir, "index.html")
    return candidate if os.path.isfile(candidate) else None


def _build_patched_tv(match):
    url = match.group("url")
    open_fn = match.group("open")
    title = match.group("title")
    injected = (
        f"{PATCH_MARKER}"
        f"let _pu={url};"
        f'if(/^telnet:/i.test(_pu)&&!String(_pu).includes("#")){{'
        f'const _pn=String({title}||"").trim().replace(/["\\r\\n]+/g,"");'
        f'_pu=String(_pu).replace(/\\/+$/,"");'
        f'if(_pn)_pu+="#"+encodeURIComponent(_pn)'
        f"}}"
        f"{open_fn}(_pu);"
    )
    return f"{match.group('head')}{injected}{match.group('tail')}"


def patch_lab_shell_file(target_path, dry_run=False, check_mode=False):
    with open(target_path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    fname = os.path.basename(target_path)
    if PATCH_MARKER in content:
        log(f"{fname}: Already patched with console tab name fragment.", "FIXED")
        return "patched"

    matches = list(TV_NATIVE_RE.finditer(content))
    if len(matches) != 1:
        if len(matches) == 0 and TV_UPSTREAM_FIXED_RE.search(content):
            log(f"{fname}: Upstream Tv() already preserves URL fragment naming.", "UPSTREAM RESOLVED")
            return "upstream"
        log(f"{fname}: Expected 1 native console dispatcher in Tv(), found {len(matches)}.", "WARN")
        return "failed"

    if check_mode:
        log(f"{fname}: Needs console tab name fragment patch (--check failed).", "WARN")
        return "failed"
    if dry_run:
        log(f"{fname}: Would patch Tv() native telnet dispatcher.", "APPLIED")
        return "patched"

    st_stat = os.stat(target_path)
    backup_path = target_path + ".orig"
    if not os.path.exists(backup_path):
        shutil.copy2(target_path, backup_path)
        log(f"Created backup: {backup_path}", "BACKUP")

    m = matches[0]
    new_content = content[:m.start()] + _build_patched_tv(m) + content[m.end():]
    _atomic_write_text(target_path, new_content, st_stat=st_stat)
    log(f"{fname}: Patched Tv() to append #<node_name> for telnet:// URLs.", "APPLIED")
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
            log(f"{idx_path}: Would add ?v={ver_label} cache-buster to lab-shell script tag.", "APPLIED")
            continue

        st_stat = os.stat(idx_path)
        backup_path = idx_path + ".orig"
        if not os.path.exists(backup_path):
            shutil.copy2(idx_path, backup_path)
            log(f"Created backup: {backup_path}", "BACKUP")

        _atomic_write_text(idx_path, new_content, st_stat=st_stat)
        log(f"{idx_path}: Added ?v={ver_label} cache-buster to lab-shell script tag.", "APPLIED")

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

    log(f"Console tab names rollback complete ({restored} change(s)).", "INFO")
    return True


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Patch PNETLab 8.4.6 lab-shell console tab names")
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
    cache_bust_bundles = []
    for bpath in bundles:
        state = patch_lab_shell_file(bpath, dry_run=dry_run, check_mode=check_mode)
        if state == "failed":
            all_ok = False
        elif state == "patched":
            cache_bust_bundles.append(bpath)

    if not explicit and cache_bust_bundles:
        if not update_theme_index(cache_bust_bundles, dry_run=dry_run, check_mode=check_mode):
            all_ok = False

    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
