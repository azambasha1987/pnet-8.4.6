#!/usr/bin/env python3
"""Patch pnet-netdevops Docker images and live containers for PNetLab /console/http/ proxy compatibility.

Root causes fixed:
  1. code-server login.html sends hidden `href = location.href`
     (`https://<host>/console/http/<token>/login`), causing code-server to emit
     `Set-Cookie: code-server-session=...; Path=/console/http/<token>`.
     PNetLab's `/usr/sbin/pnetlab-webd` `rewriteSetCookie` then prepends
     `/console/http/<token>` a second time, producing an unusable doubled cookie
     path and trapping valid logins in an infinite /login redirect loop.
  2. code-server's WebSocket `authenticateOrigin()` rejects connections through
     PNetLab's `/console/http/` bridge (and direct mapped ports when nginx drops
     the port via `Host $host`) with HTTP 403 Forbidden. Adding
     `trusted-origins: ["*"]` in `/root/.config/code-server/config.yaml` and
     `proxy_set_header Host $http_host;` in `/etc/nginx/nginx.conf` resolves
     WebSocket handshakes for both proxied and direct IDE access.

Usage:
  python3 patch-netdevops-proxy.py            # Patch images and live containers
  python3 patch-netdevops-proxy.py --dry-run  # Preview without modifying
  python3 patch-netdevops-proxy.py --check    # Exit non-zero if any target needs patching
  python3 patch-netdevops-proxy.py --rollback # Restore .orig backups
"""

import base64
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time

MARKER = "AZAM-PATCH:NETDEVOPS-PROXY"
LOGIN_HTML = "/usr/lib/code-server/src/browser/pages/login.html"
CS_YAML = "/root/.config/code-server/config.yaml"
NGINX_CONF = "/etc/nginx/nginx.conf"

# Embedded self-contained script executed inside a target image build or running container.
# Reads mode ("check" | "apply" | "rollback") from sys.argv[1].
INNER_PATCH_PY = r'''
import os, re, shutil, sys

mode = sys.argv[1] if len(sys.argv) > 1 else "check"
MARKER = "AZAM-PATCH:NETDEVOPS-PROXY"

LOGIN_HTML = "/usr/lib/code-server/src/browser/pages/login.html"
CS_YAML = "/root/.config/code-server/config.yaml"
NGINX_CONF = "/etc/nginx/nginx.conf"

if not os.path.isfile(LOGIN_HTML):
    print("NOT_APPLICABLE")
    sys.exit(3)

HREF_RE = re.compile(
    r'(const\s+el\s*=\s*document\.getElementById\("href"\)\s*\n'
    r'\s*if\s*\(\s*el\s*\)\s*\{\s*\n)'
    r'(\s*)el\.value\s*=\s*location\.href(\s*\n\s*\})'
)

def backup_once(path):
    bak = path + ".orig"
    if not os.path.exists(bak) and os.path.exists(path):
        shutil.copy2(path, bak)

def check_status():
    issues = []
    with open(LOGIN_HTML, "r", encoding="utf-8", errors="ignore") as f:
        html = f.read()
    if MARKER not in html:
        issues.append("login.html:missing_marker")

    if os.path.isfile(CS_YAML):
        with open(CS_YAML, "r", encoding="utf-8", errors="ignore") as f:
            yml = f.read()
        if not re.search(r'(?m)^\s*trusted-origins\s*:', yml):
            issues.append("config.yaml:missing_trusted_origins")

    if os.path.isfile(NGINX_CONF):
        with open(NGINX_CONF, "r", encoding="utf-8", errors="ignore") as f:
            ngx = f.read()
        if re.search(r'(?m)^\s*proxy_set_header\s+Host\s+\$host\s*;', ngx):
            issues.append("nginx.conf:host_strips_port")
    return issues

if mode == "check":
    issues = check_status()
    if issues:
        print("NEEDS_PATCH:" + ",".join(issues))
        sys.exit(2)
    print("CLEAN")
    sys.exit(0)

if mode == "rollback":
    restored = []
    for p in (LOGIN_HTML, CS_YAML, NGINX_CONF):
        bak = p + ".orig"
        if os.path.isfile(bak):
            shutil.copy2(bak, p)
            os.remove(bak)
            restored.append(os.path.basename(p))
    print("ROLLED_BACK:" + ",".join(restored))
    sys.exit(0)

changed = []

with open(LOGIN_HTML, "r", encoding="utf-8", errors="ignore") as f:
    html = f.read()
if MARKER not in html:
    def _repl(m):
        ind = m.group(2)
        return (
            f"{m.group(1)}"
            f"{ind}/* {MARKER} */\n"
            f"{ind}const cleanPath = location.pathname.replace(/^\\/console\\/http\\/[^/]+/, \"\") || \"/\"\n"
            f"{ind}el.value = location.origin + cleanPath + location.search"
            f"{m.group(3)}"
        )
    new_html, n = HREF_RE.subn(_repl, html, count=1)
    if n == 0:
        print("WARN:login.html pattern mismatch")
        sys.exit(4)
    backup_once(LOGIN_HTML)
    with open(LOGIN_HTML, "w", encoding="utf-8", newline="\n") as f:
        f.write(new_html)
    changed.append("login.html")

if os.path.isfile(CS_YAML):
    with open(CS_YAML, "r", encoding="utf-8", errors="ignore") as f:
        yml = f.read()
    has_to_key = bool(re.search(r'(?m)^\s*trusted-origins\s*:', yml))
    has_to_star = bool(re.search(r'(?m)^\s*trusted-origins\s*:\s*\[[^\]]*["\']?\*["\']?[^\]]*\]|(?ms)^\s*trusted-origins\s*:\s*\n(?:\s*-\s*[^\n]*\n)*?\s*-\s*["\']?\*["\']?\s*(?:\n|$)', yml))
    if not has_to_key:
        backup_once(CS_YAML)
        sep = "" if yml.endswith("\n") else "\n"
        addition = f"{sep}# {MARKER}\ntrusted-origins:\n  - \"*\"\n"
        with open(CS_YAML, "w", encoding="utf-8", newline="\n") as f:
            f.write(yml + addition)
        changed.append("config.yaml")
    elif not has_to_star:
        new_yml = re.sub(
            r'(?m)^([ \t]*trusted-origins\s*:)(?:[ \t]*\[\s*\])?[ \t]*$',
            rf'\1\n  # {MARKER}\n  - "*"',
            yml,
            count=1,
        )
        if new_yml == yml:
            new_yml = re.sub(
                r'(?m)^([ \t]*trusted-origins\s*:[ \t]*\[)([^\]]*)\][ \t]*$',
                lambda m: m.group(1) + (m.group(2).rstrip() + ', "*"' if m.group(2).strip() else '"*"') + ']',
                yml,
                count=1,
            )
        if new_yml != yml:
            backup_once(CS_YAML)
            with open(CS_YAML, "w", encoding="utf-8", newline="\n") as f:
                f.write(new_yml)
            changed.append("config.yaml")

if os.path.isfile(NGINX_CONF):
    with open(NGINX_CONF, "r", encoding="utf-8", errors="ignore") as f:
        ngx = f.read()
    host_re = re.compile(r'^([ \t]*)proxy_set_header\s+Host\s+\$host\s*;', re.M)
    if host_re.search(ngx):
        backup_once(NGINX_CONF)
        new_ngx = host_re.sub(rf'\1# {MARKER}\n\1proxy_set_header Host $http_host;', ngx)
        with open(NGINX_CONF, "w", encoding="utf-8", newline="\n") as f:
            f.write(new_ngx)
        changed.append("nginx.conf")

print("PATCHED:" + ",".join(changed))
sys.exit(0)
'''


def log(msg, level="INFO"):
    print(f"[{level}] {msg}")


def _run(cmd, input_text=None, timeout=60):
    kwargs = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "timeout": timeout,
    }
    if input_text is not None:
        kwargs["input"] = input_text
    else:
        kwargs["stdin"] = subprocess.DEVNULL
    return subprocess.run(cmd, **kwargs)


def _docker_read_file(cid, container_path):
    """Read a file from any created or running container via `docker cp -` without spawning runtime tasks."""
    res = subprocess.run(
        ["docker", "cp", f"{cid}:{container_path}", "-"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=20,
    )
    if res.returncode != 0 or not res.stdout:
        return None
    try:
        with tarfile.open(fileobj=io.BytesIO(res.stdout), mode="r:*") as tf:
            for member in tf.getmembers():
                if member.isfile():
                    f = tf.extractfile(member)
                    if f is not None:
                        return f.read().decode("utf-8", errors="ignore")
    except (tarfile.TarError, OSError):
        return None
    return None


def _inspect_blobs(html, yml, ngx):
    if html is None:
        return 3, "NOT_APPLICABLE"
    issues = []
    if MARKER not in html:
        issues.append("login.html:missing_marker")
    if yml is not None and not re.search(r'(?m)^\s*trusted-origins\s*:\s*\[[^\]]*["\']?\*["\']?[^\]]*\]|(?ms)^\s*trusted-origins\s*:\s*\n(?:\s*-\s*[^\n]*\n)*?\s*-\s*["\']?\*["\']?\s*(?:\n|$)', yml):
        issues.append("config.yaml:missing_trusted_origins")
    if ngx is not None and re.search(r"(?m)^\s*proxy_set_header\s+Host\s+\$host\s*;", ngx):
        issues.append("nginx.conf:host_strips_port")
    if issues:
        return 2, "NEEDS_PATCH:" + ",".join(issues)
    return 0, "CLEAN"


def _inspect_existing_container(cid):
    html = _docker_read_file(cid, LOGIN_HTML)
    if html is None:
        return 3, "NOT_APPLICABLE"
    yml = _docker_read_file(cid, CS_YAML)
    ngx = _docker_read_file(cid, NGINX_CONF)
    return _inspect_blobs(html, yml, ngx)


def _discover_images():
    """Return list of (repo_tag, image_id) for non-backup netdevops images."""
    res = _run(["docker", "images", "--format", "{{.Repository}}:{{.Tag}} {{.ID}}"])
    if res.returncode != 0:
        return []
    targets = []
    for line in res.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 2:
            continue
        ref, img_id = parts
        repo, tag = ref.rsplit(":", 1)
        if "<none>" in ref or tag in ("orig", "backup") or tag.endswith("-orig"):
            continue
        if "netdevops" not in repo.lower():
            continue
        targets.append((ref, img_id))
    return targets


def _discover_containers():
    """Return list of (cid, name, image) for running netdevops/code-server containers."""
    res = _run(["docker", "ps", "--format", "{{.ID}} {{.Names}} {{.Image}}"])
    if res.returncode != 0:
        return []
    targets = []
    for line in res.stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) != 3:
            continue
        cid, name, img = parts
        if "netdevops" in img.lower() or "netops" in name.lower() or re.match(r"^docker\d+$", name):
            targets.append((cid, name, img))
    return targets


def _inner_b64():
    return base64.b64encode(INNER_PATCH_PY.encode("utf-8")).decode("ascii")


def _check_image(ref):
    """Inspect image files via `docker create` + `docker cp` without executing containerd-shim."""
    res = _run(["docker", "create", ref], timeout=20)
    if res.returncode != 0:
        return 1, (res.stderr or res.stdout).strip()
    cid = res.stdout.strip().splitlines()[-1].strip()
    try:
        return _inspect_existing_container(cid)
    finally:
        _run(["docker", "rm", "-f", cid], timeout=15)


def _patch_image(ref):
    b64 = _inner_b64()
    dockerfile = (
        f"FROM {ref}\n"
        f"RUN echo {b64} | base64 -d | python3 - apply\n"
    )
    res = _run(
        ["docker", "build", "--no-cache", "--pull=false", "-t", ref, "-"],
        input_text=dockerfile,
        timeout=120,
    )
    return res.returncode == 0, (res.stdout + "\n" + res.stderr).strip()


def _rollback_image(ref):
    b64 = _inner_b64()
    dockerfile = (
        f"FROM {ref}\n"
        f"RUN echo {b64} | base64 -d | python3 - rollback\n"
    )
    res = _run(
        ["docker", "build", "--no-cache", "--pull=false", "-t", ref, "-"],
        input_text=dockerfile,
        timeout=120,
    )
    return res.returncode == 0, (res.stdout + "\n" + res.stderr).strip()


def _exec_container_inner(cid, mode):
    b64 = _inner_b64()
    res = _run(
        [
            "docker", "exec", cid, "sh",
            "-c", f"echo {b64} | base64 -d | python3 - {mode}",
        ],
        timeout=30,
    )
    return res.returncode, (res.stdout or res.stderr).strip()


def _reload_container_services(cid, changed_tokens):
    if "nginx.conf" in changed_tokens:
        r_ngx = _run(["docker", "exec", cid, "sh", "-c", "nginx -t && nginx -s reload"], timeout=15)
        if r_ngx.returncode != 0:
            return False, f"nginx reload failed: {r_ngx.stderr or r_ngx.stdout}"
    if "config.yaml" in changed_tokens or "login.html" in changed_tokens:
        if "config.yaml" in changed_tokens:
            # Restart code-server so respawn loop reloads trusted-origins from config.yaml
            _run(
                [
                    "docker", "exec", cid, "sh", "-c",
                    "pids=$(ps -eo pid,args | awk '/[c]ode-server\\/lib\\/node/{print $1}'); [ -n \"$pids\" ] && kill $pids 2>/dev/null || true",
                ],
                timeout=15,
            )
            for _ in range(15):
                chk = _run(
                    ["docker", "exec", cid, "sh", "-c", "curl -fsS -o /dev/null http://127.0.0.1:8080/login"],
                    timeout=5,
                )
                if chk.returncode == 0:
                    return True, "services reloaded cleanly"
                time.sleep(1)
            return False, "code-server did not come back up on 127.0.0.1:8080 within 15s"
    return True, "updated without restart"


def main():
    check_mode = "--check" in sys.argv
    dry_run = check_mode or ("--dry-run" in sys.argv)
    rollback_mode = "--rollback" in sys.argv

    if not shutil.which("docker"):
        log("Docker CLI not installed on this host; skipping.", "INFO")
        return 0

    daemon_chk = _run(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=10)
    if daemon_chk.returncode != 0:
        log("Docker daemon not reachable; skipping.", "INFO")
        return 0

    images = _discover_images()
    containers = _discover_containers()

    if not images and not containers:
        log("No pnet-netdevops images or running containers found; skipping.", "INFO")
        return 0

    failed = 0

    if rollback_mode:
        seen_ids = {}
        for ref, img_id in images:
            if img_id in seen_ids:
                _run(["docker", "tag", seen_ids[img_id], ref])
                log(f"Image {ref}: re-tagged rolled-back image {seen_ids[img_id]}", "INFO")
                continue
            ok, out = _rollback_image(ref)
            if ok:
                new_id = _run(["docker", "images", "-q", ref]).stdout.strip()
                if new_id:
                    seen_ids[img_id] = new_id
                log(f"Image {ref}: rolled back.", "INFO")
            else:
                log(f"Image {ref}: rollback failed ({out})", "WARN")
                failed += 1
        for cid, name, _img in containers:
            rc, out = _exec_container_inner(cid, "rollback")
            if rc == 0:
                _reload_container_services(cid, out)
                log(f"Container {name} ({cid[:12]}): {out}", "INFO")
            elif rc != 3:
                log(f"Container {name} ({cid[:12]}): rollback error ({out})", "WARN")
                failed += 1
        return 1 if failed else 0

    # 1. Inspect / patch Docker images (deduplicated by source image ID)
    patched_by_id = {}
    for ref, img_id in images:
        if img_id in patched_by_id:
            if not dry_run:
                _run(["docker", "tag", patched_by_id[img_id], ref])
                log(f"Image {ref}: tagged patched image from sibling layer.", "APPLIED")
            continue

        rc, out = _check_image(ref)
        if rc == 3:
            log(f"Image {ref}: no code-server login.html; skipping.", "INFO")
            continue
        if rc == 0:
            log(f"Image {ref}: already patched for /console/http proxy & WebSockets.", "FIXED")
            continue
        if rc != 2:
            log(f"Image {ref}: check error ({out}).", "WARN")
            failed += 1
            continue

        if dry_run:
            log(f"Image {ref}: {out} ({'Check failed' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
            if check_mode:
                failed += 1
            continue

        ok, bout = _patch_image(ref)
        if not ok:
            log(f"Image {ref}: patch build failed: {bout}", "WARN")
            failed += 1
            continue
        rc2, out2 = _check_image(ref)
        if rc2 != 0:
            log(f"Image {ref}: post-patch verification failed ({out2}).", "WARN")
            failed += 1
            continue
        new_id = _run(["docker", "images", "-q", ref]).stdout.strip()
        if new_id:
            patched_by_id[img_id] = new_id
        log(f"Image {ref}: patched and verified cleanly.", "APPLIED")

    # 2. Inspect / patch running containers
    for cid, name, _img in containers:
        rc, out = _inspect_existing_container(cid)
        if rc == 3:
            continue
        if rc == 0:
            log(f"Container {name} ({cid[:12]}): already patched.", "FIXED")
            continue
        if rc != 2:
            log(f"Container {name} ({cid[:12]}): check error ({out}).", "WARN")
            failed += 1
            continue
        if dry_run:
            log(f"Container {name} ({cid[:12]}): {out} ({'Check failed' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
            if check_mode:
                failed += 1
            continue
        rc_a, out_a = _exec_container_inner(cid, "apply")
        if rc_a != 0:
            log(f"Container {name} ({cid[:12]}): live patch failed ({out_a}).", "WARN")
            failed += 1
            continue
        ok_rel, rel_msg = _reload_container_services(cid, out_a)
        if not ok_rel:
            log(f"Container {name} ({cid[:12]}): {rel_msg}", "WARN")
            failed += 1
            continue
        log(f"Container {name} ({cid[:12]}): {out_a}; {rel_msg}.", "APPLIED")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
