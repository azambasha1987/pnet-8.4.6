#!/usr/bin/env python3
"""Patch PNETLab 8.4.6 lab-shell island so customText boxes preserve border / box-shadow / box-sizing.

Root causes fixed:
  1. Upstream CSS allowlist CH omits "box-shadow" and "box-sizing", so Ni()
     rejects those properties when parsing <textobject> HTML.
  2. Upstream yi() parser only extracts bg, padding, border-radius, and font
     properties from <div style="...">, discarding border, box-shadow, and
     box-sizing.
  3. Upstream xf() serializer omits border, box-shadow, and box-sizing when
     re-serializing text objects after manual drag, resize, or text edit.
  4. Upstream JH() Svelte text renderer omits border, box-shadow, and box-sizing
     on the live canvas wrapper element.

Also maintains `?v=azam3` cache-busting on themes/*/index.html.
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

PATCH_MARKER = "/* AZAM-PATCH:DECO-STYLES */"
CACHE_VERSION = "azam3"

# 1. CSS allowlist CH: new Set([...,"border-radius",...])
CH_RE = re.compile(
    r'(new\s+Set\(\[[^\]]*?"border-collapse","border-radius")([^\]]*?\]\))'
)

# 2. yi() textobject parser: extract border, box-shadow, box-sizing alongside bg/pad/radius
YI_RE = re.compile(
    r'(?P<head>(?P<san>[A-Za-z_$][\w$]*)\("background-color",(?P<style>[A-Za-z_$][\w$]*)\["background-color"\]\)\|\|\((?P=style)\.background&&!/\\s\|url\\\(\|,/\.test\((?P=style)\.background\)\?(?P=san)\("background-color",(?P=style)\.background\):null\)\|\|null,)'
    r'(?P<pad>[A-Za-z_$][\w$]*)=(?P=san)\("padding",(?P=style)\.padding\),'
    r'(?P<rad>[A-Za-z_$][\w$]*)=(?P=san)\("border-radius",(?P=style)\["border-radius"\]\),'
    r'(?P<mid>(?:[^{}]|\{[^}]*\})*?\{[^{}]*?)'
    r'bg:(?P<bg>[A-Za-z_$][\w$]*),pad:(?P=pad),radius:(?P=rad),font:(?P<font>[A-Za-z_$][\w$]*)\}'
)

# 3. xf() textobject serializer: emit border, box-shadow, box-sizing
XF_RE = re.compile(
    r'(?P<obj>[A-Za-z_$][\w$]*)\.radius&&\((?P<out>[A-Za-z_$][\w$]*)\+=" border-radius:"\+(?P=obj)\.radius\+";"\),'
    r'(?P=obj)\.rotate&&\((?P=out)\+=" transform:rotate\("\+(?P=obj)\.rotate\+"deg\); transform-origin:center center;"\);'
)

# 4. JH() Svelte reactive style builder for .pnq-text
JH_RE = re.compile(
    r'(?P<var>[A-Za-z_$][\w$]*)=(?P<eff>[A-Za-z_$][\w$]*)\(\(\)=>\((?P<get>[A-Za-z_$][\w$]*)\((?P<st>[A-Za-z_$][\w$]*)\)\.bg\?`background-color:\$\{(?P=get)\((?P=st)\)\.bg\};`:""\)'
    r'\+\((?P=get)\((?P=st)\)\.pad\?`padding:\$\{(?P=get)\((?P=st)\)\.pad\};`:""\)'
    r'\+\((?P=get)\((?P=st)\)\.radius\?`border-radius:\$\{(?P=get)\((?P=st)\)\.radius\};`:""\)\)'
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


def _apply_hunks(content):
    new_content = content

    # 1. CH allowlist
    ch_matches = list(CH_RE.finditer(new_content))
    if len(ch_matches) != 1:
        return None, f"Expected 1 CH allowlist match, found {len(ch_matches)}"
    m = ch_matches[0]
    tail = m.group(2)
    extra = ""
    if '"box-shadow"' not in tail:
        extra += ',"box-shadow"'
    if '"box-sizing"' not in tail:
        extra += ',"box-sizing"'
    if extra:
        new_content = new_content[:m.start()] + m.group(1) + extra + tail + new_content[m.end():]

    # 2. yi() parser
    yi_matches = list(YI_RE.finditer(new_content))
    if len(yi_matches) != 1:
        return None, f"Expected 1 yi() textobject parser match, found {len(yi_matches)}"
    m = yi_matches[0]
    san = m.group("san")
    st = m.group("style")
    pad = m.group("pad")
    rad = m.group("rad")
    bg = m.group("bg")
    font = m.group("font")
    yi_repl = (
        f"{m.group('head')}{pad}={san}(\"padding\",{st}.padding),"
        f"{rad}={san}(\"border-radius\",{st}[\"border-radius\"]),"
        f"_azbdr={san}(\"border\",{st}.border),"
        f"_azshd={san}(\"box-shadow\",{st}[\"box-shadow\"]),"
        f"_azbsz={san}(\"box-sizing\",{st}[\"box-sizing\"]),"
        f"{m.group('mid')}"
        f"bg:{bg},pad:{pad},radius:{rad},border:_azbdr,shadow:_azshd,boxSizing:_azbsz,font:{font}}}"
    )
    new_content = new_content[:m.start()] + yi_repl + new_content[m.end():]

    # 3. xf() serializer
    xf_matches = list(XF_RE.finditer(new_content))
    if len(xf_matches) != 1:
        return None, f"Expected 1 xf() serializer match, found {len(xf_matches)}"
    m = xf_matches[0]
    obj = m.group("obj")
    out = m.group("out")
    xf_repl = (
        f'{PATCH_MARKER}{obj}.radius&&({out}+=" border-radius:"+{obj}.radius+";"),'
        f'{obj}.border&&({out}+=" border:"+{obj}.border+";"),'
        f'{obj}.shadow&&({out}+=" box-shadow:"+{obj}.shadow+";"),'
        f'{obj}.boxSizing&&({out}+=" box-sizing:"+{obj}.boxSizing+";"),'
        f'{obj}.rotate&&({out}+=" transform:rotate("+{obj}.rotate+"deg); transform-origin:center center;");'
    )
    new_content = new_content[:m.start()] + xf_repl + new_content[m.end():]

    # 4. JH() renderer
    jh_matches = list(JH_RE.finditer(new_content))
    if len(jh_matches) != 1:
        return None, f"Expected 1 JH() Svelte renderer match, found {len(jh_matches)}"
    m = jh_matches[0]
    var = m.group("var")
    eff = m.group("eff")
    get = m.group("get")
    st_v = m.group("st")
    jh_repl = (
        f'{var}={eff}(()=>({get}({st_v}).bg?`background-color:${{{get}({st_v}).bg}};`:"")'
        f'+({get}({st_v}).pad?`padding:${{{get}({st_v}).pad}};`:"")'
        f'+({get}({st_v}).radius?`border-radius:${{{get}({st_v}).radius}};`:"")'
        f'+({get}({st_v}).border?`border:${{{get}({st_v}).border}};`:"")'
        f'+({get}({st_v}).shadow?`box-shadow:${{{get}({st_v}).shadow}};`:"")'
        f'+({get}({st_v}).boxSizing?`box-sizing:${{{get}({st_v}).boxSizing}};`:""))'
    )
    new_content = new_content[:m.start()] + jh_repl + new_content[m.end():]

    return new_content, None


def patch_lab_shell_file(target_path, dry_run=False, check_mode=False):
    with open(target_path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    fname = os.path.basename(target_path)
    if PATCH_MARKER in content:
        log(f"{fname}: Already patched for customText border/box-shadow/box-sizing preservation.", "FIXED")
        return "patched"

    # Upstream resolution check: yi() already captures boxSizing & xf() emits box-shadow
    if re.search(r'boxSizing\s*:\s*[A-Za-z_$][\w$]*\("box-sizing"', content) and 'box-shadow:' in content and 'e.border&&' in content:
        log(f"{fname}: Upstream lab-shell already preserves border/box-shadow/box-sizing.", "UPSTREAM RESOLVED")
        return "upstream"

    new_content, err = _apply_hunks(content)
    if err:
        log(f"{fname}: {err}.", "WARN")
        return "failed"

    if check_mode:
        log(f"{fname}: Needs decoration style preservation patch (--check failed).", "WARN")
        return "failed"
    if dry_run:
        log(f"{fname}: Would patch customText parser, renderer, and serializer for border/box-shadow/box-sizing.", "APPLIED")
        return "patched"

    st_stat = os.stat(target_path)
    backup_path = target_path + ".orig"
    if not os.path.exists(backup_path):
        shutil.copy2(target_path, backup_path)
        log(f"Created backup: {backup_path}", "BACKUP")

    _atomic_write_text(target_path, new_content, st_stat=st_stat)
    log(f"{fname}: Patched customText border/box-shadow/box-sizing preservation.", "APPLIED")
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

    log(f"Decoration styles rollback complete ({restored} change(s)).", "INFO")
    return True


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Patch PNETLab 8.4.6 lab-shell customText decoration styles")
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
