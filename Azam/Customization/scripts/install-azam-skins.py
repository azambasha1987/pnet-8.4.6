#!/usr/bin/env python3
"""install-azam-skins.py — Standalone Installer, Verifier & Rollback Tool for Azam-Customization.

Deploys the 5 Eye-Friendly Studio Skins (Option B: Animated Login Halo + Static High-Speed Workspace)
without altering stock PNetLab themes or requiring any extra background services.

Usage:
  python3 Azam-Customization/scripts/install-azam-skins.py --apply
  python3 Azam-Customization/scripts/install-azam-skins.py --apply --default-skin crimson-ops
  python3 Azam-Customization/scripts/install-azam-skins.py --check
  python3 Azam-Customization/scripts/install-azam-skins.py --dry-run
  python3 Azam-Customization/scripts/install-azam-skins.py --rollback
"""

import argparse
import glob
import hashlib
import os
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CUSTOM_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
CSS_SRC = os.path.join(CUSTOM_DIR, "overlays", "pnetlab-azam-skins.css")
JS_SRC = os.path.join(CUSTOM_DIR, "overlays", "pnetlab-azam-skins.js")

CSS_REL = "/assets-common/css/pnetlab-azam-skins.css"
JS_REL = "/assets-common/js/pnetlab-azam-skins.js"

BLOCK_START = "<!-- AZAM-CUSTOMIZATION-SKINS -->"
BLOCK_END = "<!-- /AZAM-CUSTOMIZATION-SKINS -->"
BLOCK_RE = re.compile(
    r"(?:\n[ \t]*)?" + re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END) + r"(?:[ \t]*\n)?",
    re.DOTALL,
)

VALID_SKINS = ("", "crimson-ops", "amber-forge", "violet-cyber", "oceanic-jade", "mocha-dune")
APT_HOOK_PATH = "/etc/apt/apt.conf.d/99-azam-customization-skins"


def log(msg, tag="INFO"):
    print(f"[{tag}] {msg}")


def _rp(root, abs_path):
    if root == "/":
        return abs_path
    return os.path.join(root, abs_path.lstrip("/").replace("/", os.sep))


def _sha8(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(65536), b""):
            h.update(blk)
    return "azam-" + h.hexdigest()[:8]


def _atomic_write(path, content, mode=0o644):
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    tmp = os.path.join(parent, f".{os.path.basename(path)}.tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content.replace("\r\n", "\n"))
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
        try:
            import grp, pwd
            os.chown(path, pwd.getpwnam("www-data").pw_uid, grp.getgrnam("www-data").gr_gid)
        except Exception:
            pass


def discover_html_targets(root):
    candidates = [
        _rp(root, "/opt/unetlab/html/login/index.html"),
        _rp(root, "/opt/unetlab/html/main/index.html"),
        _rp(root, "/opt/unetlab/html/console/console.html"),
        _rp(root, "/opt/unetlab/html/console/captures.html"),
    ]
    candidates.extend(sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/index.html"))))
    seen = []
    for p in candidates:
        if os.path.isfile(p) and p not in seen:
            seen.append(p)
    return seen


def render_head_block(css_ver, js_ver, default_skin):
    lines = [BLOCK_START]
    if default_skin:
        lines.append(f'<meta name="azam-default-skin" content="{default_skin}">')
    lines.append(f'<link rel="stylesheet" href="{CSS_REL}?v={css_ver}">')
    lines.append(f'<script src="{JS_REL}?v={js_ver}"></script>')
    lines.append(BLOCK_END)
    return "\n\t" + "\n\t".join(lines) + "\n"


def _strip_block(text):
    out = BLOCK_RE.sub("\n", text)
    return re.sub(r"\n{2,}(</head>)", r"\n\1", out)


def apply_or_check(root="/", default_skin="", dry_run=False, check_mode=False):
    if not os.path.isfile(CSS_SRC) or not os.path.isfile(JS_SRC):
        log("Missing overlay CSS/JS files in Azam-Customization/overlays/", "WARN")
        return False

    css_ver = _sha8(CSS_SRC)
    js_ver = _sha8(JS_SRC)
    css_dst = _rp(root, "/opt/unetlab/html" + CSS_REL)
    js_dst = _rp(root, "/opt/unetlab/html" + JS_REL)

    ok = True
    for src, dst, label in ((CSS_SRC, css_dst, "CSS overlay"), (JS_SRC, js_dst, "JS overlay")):
        src_txt = open(src, "r", encoding="utf-8").read().replace("\r\n", "\n")
        cur_txt = open(dst, "r", encoding="utf-8", errors="replace").read().replace("\r\n", "\n") if os.path.isfile(dst) else None
        if cur_txt == src_txt:
            log(f"{label} up to date: {dst}", "OK")
        else:
            ok = False
            if check_mode or dry_run:
                log(f"{label} missing or out of date: {dst}", "WARN" if check_mode else "PLAN")
            else:
                _atomic_write(dst, src_txt, 0o644)
                log(f"Installed {label}: {dst}", "APPLIED")

    targets = discover_html_targets(root)
    if not targets:
        log("No PNetLab HTML targets found under root.", "WARN")
        return False

    block = render_head_block(css_ver, js_ver, default_skin)
    for html_path in targets:
        raw = open(html_path, "r", encoding="utf-8", errors="replace").read().replace("\r\n", "\n")
        if "</head>" not in raw:
            log(f"Skipping {html_path} (no </head> marker)", "WARN")
            continue
        cleaned = _strip_block(raw)
        desired = re.sub(r"\n?[ \t]*</head>", block + "</head>", cleaned, count=1)
        if raw == desired:
            log(f"HTML hook verified: {html_path}", "OK")
        else:
            ok = False
            if check_mode or dry_run:
                log(f"HTML hook needs update: {html_path}", "WARN" if check_mode else "PLAN")
            else:
                if not os.path.exists(html_path + ".orig"):
                    shutil.copy2(html_path, html_path + ".orig")
                _atomic_write(html_path, desired, 0o644)
                log(f"Updated HTML hook: {html_path}", "APPLIED")

    # Install APT post-upgrade self-heal hook only on live Linux host (root == "/")
    if root == "/" and os.name != "nt" and os.path.isdir("/etc/apt/apt.conf.d"):
        hook_cmd = (
            'DPkg::Post-Invoke { "'
            f"python3 '{os.path.abspath(__file__)}' --apply >/dev/null 2>&1 || true"
            '"; };\n'
        )
        cur_hook = open(APT_HOOK_PATH, "r", encoding="utf-8").read() if os.path.isfile(APT_HOOK_PATH) else None
        if cur_hook != hook_cmd:
            ok = False
            if check_mode or dry_run:
                log(f"APT post-upgrade hook missing/stale: {APT_HOOK_PATH}", "WARN" if check_mode else "PLAN")
            else:
                _atomic_write(APT_HOOK_PATH, hook_cmd, 0o644)
                log(f"Installed APT self-heal hook: {APT_HOOK_PATH}", "APPLIED")

    return ok if check_mode else True


def rollback(root="/", dry_run=False):
    css_dst = _rp(root, "/opt/unetlab/html" + CSS_REL)
    js_dst = _rp(root, "/opt/unetlab/html" + JS_REL)
    for html_path in discover_html_targets(root):
        raw = open(html_path, "r", encoding="utf-8", errors="replace").read().replace("\r\n", "\n")
        cleaned = _strip_block(raw)
        if cleaned != raw:
            if dry_run:
                log(f"Would strip Azam skin hook from {html_path}", "PLAN")
            else:
                _atomic_write(html_path, cleaned, 0o644)
                log(f"Removed Azam skin hook: {html_path}", "ROLLBACK")

    for dst in (css_dst, js_dst):
        if os.path.isfile(dst):
            if dry_run:
                log(f"Would remove {dst}", "PLAN")
            else:
                os.remove(dst)
                log(f"Removed {dst}", "ROLLBACK")

    if root == "/" and os.path.isfile(APT_HOOK_PATH):
        if dry_run:
            log(f"Would remove {APT_HOOK_PATH}", "PLAN")
        else:
            os.remove(APT_HOOK_PATH)
            log(f"Removed {APT_HOOK_PATH}", "ROLLBACK")
    return True


def main():
    parser = argparse.ArgumentParser(description="Azam-Customization 5 Studio Skins Installer")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help="Install/update overlays and HTML hooks")
    group.add_argument("--check", action="store_true", help="Verify installation without modifying files")
    group.add_argument("--dry-run", action="store_true", help="Preview changes without writing")
    group.add_argument("--rollback", action="store_true", help="Cleanly remove Azam-Customization hooks and files")
    parser.add_argument("--default-skin", default="", choices=VALID_SKINS, help="Optional default skin for fresh browsers")
    parser.add_argument("--root", default="/", help="Target root filesystem (default: /)")
    args = parser.parse_args()

    default_skin = "" if args.default_skin == "" else args.default_skin
    if args.rollback:
        ok = rollback(root=args.root, dry_run=False)
        sys.exit(0 if ok else 1)

    if not (args.apply or args.check or args.dry_run):
        args.check = True

    ok = apply_or_check(
        root=args.root,
        default_skin=default_skin,
        dry_run=args.dry_run,
        check_mode=args.check,
    )
    if args.check:
        if ok:
            log("[CHECK OK] Azam-Customization Studio skins verified.", "OK")
            sys.exit(0)
        log("[CHECK FAIL] Azam-Customization Studio skins missing or out of sync.", "WARN")
        sys.exit(1)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
