#!/usr/bin/env python3
"""patch-native-panels.py — Universal Fixes & Enhancements for Remaining Native PNetLab Features.
Maintained in Azam/Patches/scripts/ (supports --dry-run, --check, --rollback, --root <dir>).

Covers:
  1. Deploys pnetlab-native-panels.css + pnetlab-native-panels-enhancements.js into themes/*
     and registers them cleanly in themes/*/index.html (Node Resource Graph, AI Lab Builder,
     Lab Tasks/PDF/Validation UI, Notification History, Smart Annotations, NetEm WAN, RoCE Lab).
  2. Upgrades /opt/unetlab/scripts/pnet_validation_transport.py to support Dual-Stack IPv4/IPv6
     and Jumbo MTU sizes (0..9188) while keeping strict validation bounds intact.
  3. Upgrades /opt/unetlab/html/console/captures-init.js + captures.html to add per-tab
     'Download PCAP', 'Stop All', and active capture count pill.
"""

import glob
import hashlib
import os
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
AZAM_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
CSS_OVERLAY = os.path.join(AZAM_DIR, "overlays", "pnetlab-native-panels.css")
JS_OVERLAY = os.path.join(AZAM_DIR, "overlays", "pnetlab-native-panels-enhancements.js")

VAL_MARKER = "# AZAM-PATCH:VAL-DUALSTACK"
CAP_MARKER = "/* AZAM-PATCH:CAPTURES-ENH */"
CAP_V2_MARKER = "/* AZAM-PATCH:CAPTURES-ENH-V2 */"


def log(msg, tag="INFO"):
    print(f"[{tag}] {msg}")


def _rp(root, abs_path):
    if root == "/":
        return abs_path
    return os.path.join(root, abs_path.lstrip("/").replace("/", os.sep))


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


def _atomic_write_text(path, content, mode=0o644, www_chown=True):
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    tmp = os.path.join(parent, f".{os.path.basename(path)}.tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content.replace("\r\n", "\n"))
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    if www_chown and os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
        try:
            import grp, pwd
            os.chown(path, pwd.getpwnam("www-data").pw_uid, grp.getgrnam("www-data").gr_gid)
        except Exception:
            pass


def patch_themes(root="/", dry_run=False, check_mode=False):
    if not os.path.isfile(CSS_OVERLAY) or not os.path.isfile(JS_OVERLAY):
        log("Missing pnetlab-native-panels CSS/JS overlay files.", "WARN")
        return False

    theme_dirs = sorted(
        d for d in glob.glob(_rp(root, "/opt/unetlab/html/themes/*"))
        if os.path.isdir(d) and os.path.isdir(os.path.join(d, "islands", "js"))
    )
    if not theme_dirs:
        return True

    src_css = open(CSS_OVERLAY, "r", encoding="utf-8").read()
    src_js = open(JS_OVERLAY, "r", encoding="utf-8").read()
    css_ver = _file_ver(CSS_OVERLAY)
    js_ver = _file_ver(JS_OVERLAY)

    all_ok = True
    for tdir in theme_dirs:
        theme = os.path.basename(tdir)
        dst_css = os.path.join(tdir, "css", "pnetlab-native-panels.css")
        dst_js = os.path.join(tdir, "js", "pnetlab-native-panels-enhancements.js")

        for dst, src, label in (
            (dst_css, src_css, "pnetlab-native-panels.css"),
            (dst_js, src_js, "pnetlab-native-panels-enhancements.js"),
        ):
            synced = os.path.isfile(dst) and open(dst, "r", encoding="utf-8", errors="replace").read() == src
            if not synced:
                if check_mode:
                    log(f"{theme}/{label}: out of sync (--check failed).", "WARN")
                    all_ok = False
                elif dry_run:
                    log(f"{theme}/{label}: would deploy overlay.", "INFO")
                else:
                    _atomic_write_text(dst, src)
                    log(f"Deployed {dst}.", "APPLIED")
            else:
                log(f"themes/{theme}/{label}: synchronized.", "FIXED")

        idx = os.path.join(tdir, "index.html")
        if os.path.isfile(idx):
            html = open(idx, "r", encoding="utf-8", errors="replace").read()
            new_html = html
            css_tag = f'<link rel="stylesheet" href="/themes/{theme}/css/pnetlab-native-panels.css?v={css_ver}">'
            js_tag = f'<script defer src="/themes/{theme}/js/pnetlab-native-panels-enhancements.js?v={js_ver}"></script>'

            if "pnetlab-native-panels.css" in new_html:
                new_html = re.sub(
                    r'<link[^>]+href=["\']/themes/[^"\']+/css/pnetlab-native-panels\.css(?:\?[^"\']*)?["\'][^>]*>',
                    css_tag,
                    new_html,
                )
            elif "</head>" in new_html:
                new_html = new_html.replace("</head>", f"  {css_tag}\n</head>", 1)

            if "pnetlab-native-panels-enhancements.js" in new_html:
                new_html = re.sub(
                    r'<script[^>]+src=["\']/themes/[^"\']+/js/pnetlab-native-panels-enhancements\.js(?:\?[^"\']*)?["\'][^>]*></script>',
                    js_tag,
                    new_html,
                )
            elif "</body>" in new_html:
                new_html = new_html.replace("</body>", f"  {js_tag}\n</body>", 1)

            if new_html != html:
                if check_mode:
                    log(f"themes/{theme}/index.html: missing or stale native-panels tags (--check failed).", "WARN")
                    all_ok = False
                elif dry_run:
                    log(f"themes/{theme}/index.html: would register native-panels CSS/JS.", "INFO")
                else:
                    _backup(idx)
                    _atomic_write_text(idx, new_html)
                    log(f"themes/{theme}/index.html: registered native-panels CSS/JS.", "APPLIED")
            else:
                log(f"themes/{theme}/index.html: native-panels tags up to date.", "FIXED")
    return all_ok


def patch_validation_transport(root="/", dry_run=False, check_mode=False):
    vpath = _rp(root, "/opt/unetlab/scripts/pnet_validation_transport.py")
    if not os.path.isfile(vpath):
        return True

    src = open(vpath, "r", encoding="utf-8", errors="replace").read()
    if VAL_MARKER in src:
        # Upgrade hosts patched by Round 3 (single 9188 cap for IPv6) to 9168 IPv6 / 9188 IPv4.
        old_v3_ping = (
            '    if len(words) in (6, 7) and words[0] == "ping":\n'
            '        return (ip(words[1]) and words[2] == "-c" and number(words[3], 1, 5)\n'
            '                and words[4] == "-s" and number(words[5], 0, 9188)\n'
            '                and (len(words) == 6 or words[6] == "-D"))'
        )
        new_v4_ping = (
            '    if len(words) in (6, 7) and words[0] == "ping":\n'
            '        if not ip(words[1]):\n'
            '            return False\n'
            '        max_payload = 9168 if ipaddress.ip_address(words[1]).version == 6 else 9188\n'
            '        return (words[2] == "-c" and number(words[3], 1, 5)\n'
            '                and words[4] == "-s" and number(words[5], 0, max_payload)\n'
            '                and (len(words) == 6 or words[6] == "-D"))'
        )
        if old_v3_ping in src:
            if check_mode:
                log("pnet_validation_transport.py allows ICMPv6 >9168 bytes (--check failed).", "WARN")
                return False
            if dry_run:
                log("Would tighten ICMPv6 ping max payload from 9188 to 9168.", "INFO")
                return True
            _backup(vpath)
            _atomic_write_text(vpath, src.replace(old_v3_ping, new_v4_ping, 1), mode=0o755, www_chown=False)
            log("Upgraded pnet_validation_transport.py ICMPv6 max payload to 9168 bytes.", "APPLIED")
            return True
        log("pnet_validation_transport.py already supports dual-stack IPv4/IPv6 & Jumbo MTU.", "FIXED")
        return True

    old_block = '''    def ip(value):
        try:
            return ipaddress.ip_address(value).version == 4
        except ValueError:
            return False

    def number(value, low, high):
        return bool(re.fullmatch(r"[0-9]{1,5}", value)) and low <= int(value) <= high

    if words == ["show", "ip"]:
        return True
    if len(words) in (6, 7) and words[0] == "ping":
        return (ip(words[1]) and words[2] == "-c" and number(words[3], 1, 5)
                and words[4] == "-s" and number(words[5], 0, 1472)
                and (len(words) == 6 or words[6] == "-D"))'''

    new_block = f'''    {VAL_MARKER}
    def ip(value):
        try:
            return ipaddress.ip_address(value).version in (4, 6)
        except ValueError:
            return False

    def number(value, low, high):
        return bool(re.fullmatch(r"[0-9]{{1,5}}", value)) and low <= int(value) <= high

    if words == ["show", "ip"]:
        return True
    if len(words) in (6, 7) and words[0] == "ping":
        if not ip(words[1]):
            return False
        max_payload = 9168 if ipaddress.ip_address(words[1]).version == 6 else 9188
        return (words[2] == "-c" and number(words[3], 1, 5)
                and words[4] == "-s" and number(words[5], 0, max_payload)
                and (len(words) == 6 or words[6] == "-D"))'''

    if old_block not in src:
        log("pnet_validation_transport.py: allowed_command block did not match cleanly.", "WARN")
        return False
    if check_mode:
        log("pnet_validation_transport.py missing VAL-DUALSTACK patch (--check failed).", "WARN")
        return False
    if dry_run:
        log("Would upgrade pnet_validation_transport.py for IPv4/IPv6 + Jumbo MTU (0..9188).", "INFO")
        return True

    _backup(vpath)
    _atomic_write_text(vpath, src.replace(old_block, new_block, 1), mode=0o755, www_chown=False)
    log("Patched pnet_validation_transport.py for dual-stack IPv4/IPv6 & Jumbo MTU.", "APPLIED")
    return True


def patch_captures_ui(root="/", dry_run=False, check_mode=False):
    cap_js = _rp(root, "/opt/unetlab/html/console/captures-init.js")
    cap_html = _rp(root, "/opt/unetlab/html/console/captures.html")
    if not os.path.isfile(cap_js):
        return True

    src = open(cap_js, "r", encoding="utf-8", errors="replace").read()
    all_ok = True
    v2_snip = r"""
  /* AZAM-PATCH:CAPTURES-ENH-V2 */
  (function () {
    var dlBtn = Array.from(document.querySelectorAll('#capctrl button')).find(function (b) { return /Download PCAP/i.test(b.textContent || ''); });
    if (!dlBtn || dlBtn.dataset.capV2 === '1') return;
    dlBtn.dataset.capV2 = '1';
    var retryTimer = null;
    dlBtn.addEventListener('click', function () {
      var activeTab = tabsEl.querySelector('.cap-tab.active');
      var activeKey = null;
      caps.forEach(function (c, k) { if (c.tab === activeTab) activeKey = k; });
      var c = activeKey ? caps.get(activeKey) : null;
      var p = c ? panes.get(c.url) : null;
      var ifr = p && p.pane ? p.pane.querySelector('iframe') : null;
      var href = '';
      try {
        var inner = ifr && ifr.contentDocument ? ifr.contentDocument.querySelector('iframe[src*="/console/http/"]') : null;
        if (inner && inner.src) {
          var u = new URL(inner.src, location.origin);
          u.pathname = u.pathname.replace(/[^/]*$/, '') + 'download.pcap';
          u.search = '';
          href = u.toString();
        }
      } catch (e) {}
      if (href) {
        if (retryTimer) { clearInterval(retryTimer); retryTimer = null; }
        var a = document.createElement('a');
        a.href = href;
        a.download = (c.desc && c.desc.name ? c.desc.name.replace(/[^\w.-]+/g, '_') : activeKey) + '.pcap';
        document.body.appendChild(a); a.click(); a.remove();
        dlBtn.textContent = 'Download PCAP';
        return;
      }
      if (retryTimer) { clearInterval(retryTimer); retryTimer = null; }
      dlBtn.textContent = 'Starting...';
      var wantKey = activeKey;
      var attempts = 0;
      retryTimer = setInterval(function () {
        attempts++;
        if (attempts > 12) {
          clearInterval(retryTimer); retryTimer = null;
          if (/Starting/i.test(dlBtn.textContent || '')) dlBtn.textContent = 'Download PCAP';
          return;
        }
        var k2 = wantKey;
        var c2 = k2 ? caps.get(k2) : null;
        var p2 = c2 ? panes.get(c2.url) : null;
        var ifr2 = p2 && p2.pane ? p2.pane.querySelector('iframe') : null;
        try {
          var in2 = ifr2 && ifr2.contentDocument ? ifr2.contentDocument.querySelector('iframe[src*="/console/http/"]') : null;
          if (in2 && in2.src) {
            clearInterval(retryTimer); retryTimer = null;
            var u2 = new URL(in2.src, location.origin);
            u2.pathname = u2.pathname.replace(/[^/]*$/, '') + 'download.pcap';
            u2.search = '';
            var a2 = document.createElement('a');
            a2.href = u2.toString();
            a2.download = (c2.desc && c2.desc.name ? c2.desc.name.replace(/[^\w.-]+/g, '_') : k2) + '.pcap';
            document.body.appendChild(a2); a2.click(); a2.remove();
            dlBtn.textContent = 'Download PCAP';
          }
        } catch (e) {}
      }, 500);
    });
  })();
"""
    if CAP_MARKER not in src:
        anchor = "  if (q.get('node')) {"
        if anchor not in src:
            log("captures-init.js: query bootstrap anchor not found.", "WARN")
            return False
        if check_mode:
            log("captures-init.js missing CAPTURES-ENH upgrade (--check failed).", "WARN")
            all_ok = False
        elif dry_run:
            log("Would enhance captures-init.js with Download PCAP, Stop All & Active badge.", "INFO")
        else:
            enh_snippet = f"""
  {CAP_MARKER}
  var ctrlWrap = document.createElement('div');
  ctrlWrap.id = 'capctrl';
  ctrlWrap.style.cssText = 'margin-left:auto;display:flex;align-items:center;gap:6px;padding:3px 6px;';
  var countEl = document.createElement('span');
  countEl.style.cssText = 'font-size:11px;color:var(--pnq-fg-dim);padding:0 4px;';
  var dlBtn = document.createElement('button');
  dlBtn.type = 'button';
  dlBtn.textContent = 'Download PCAP';
  dlBtn.title = 'Download current PCAP from active capture';
  dlBtn.style.cssText = 'font:600 11px/1.3 inherit;padding:3px 8px;border-radius:5px;border:1px solid var(--pnq-panel-border);background:var(--pnq-control-bg);color:var(--pnq-panel-fg);cursor:pointer;';
  var stopAllBtn = document.createElement('button');
  stopAllBtn.type = 'button';
  stopAllBtn.textContent = 'Stop All';
  stopAllBtn.title = 'Stop and close all active captures';
  stopAllBtn.style.cssText = 'font:600 11px/1.3 inherit;padding:3px 8px;border-radius:5px;border:1px solid var(--pnq-panel-border);background:var(--pnq-control-bg);color:var(--pnq-danger-fg);cursor:pointer;';
  ctrlWrap.append(countEl, dlBtn, stopAllBtn);
  tabsEl.appendChild(ctrlWrap);

  var _syncBusy = false;
  function syncCtrl() {{
    if (_syncBusy) return;
    _syncBusy = true;
    try {{
      var n = caps.size;
      var txt = n + ' active';
      if (countEl.textContent !== txt) countEl.textContent = txt;
      dlBtn.style.display = n ? '' : 'none';
      stopAllBtn.style.display = n ? '' : 'none';
      if (tabsEl.lastElementChild !== ctrlWrap && tabsEl.children.length > 0) tabsEl.appendChild(ctrlWrap);
    }} finally {{
      _syncBusy = false;
    }}
  }}
  new MutationObserver(syncCtrl).observe(tabsEl, {{ childList: true }});
  syncCtrl();

  stopAllBtn.addEventListener('click', function () {{
    Array.from(caps.keys()).forEach(function (k) {{ remove(k, false); }});
  }});
{v2_snip}
"""
            _backup(cap_js)
            _atomic_write_text(cap_js, src.replace(anchor, enh_snippet + anchor, 1))
            log("Patched captures-init.js with Download PCAP, Stop All & active count.", "APPLIED")
    elif CAP_V2_MARKER not in src:
        anchor = "  if (q.get('node')) {"
        if anchor not in src:
            log("captures-init.js: CAPTURES-ENH-V2 anchor not found.", "WARN")
            return False
        if check_mode:
            log("captures-init.js missing CAPTURES-ENH-V2 auto-retry upgrade (--check failed).", "WARN")
            all_ok = False
        elif dry_run:
            log("Would patch captures-init.js with Download PCAP V2 boot-retry handler.", "INFO")
        else:
            _backup(cap_js)
            _atomic_write_text(cap_js, src.replace(anchor, v2_snip + "\n" + anchor, 1))
            log("Patched captures-init.js with Download PCAP V2 boot-retry handler.", "APPLIED")
    else:
        upgraded = src
        if "var _syncBusy = false;" not in upgraded and "  function syncCtrl() {" in upgraded:
            upgraded = re.sub(
                r"  function syncCtrl\(\) \{\n([\s\S]*?)    if \(tabsEl\.lastElementChild !== ctrlWrap\) tabsEl\.appendChild\(ctrlWrap\);\n  \}",
                "  var _syncBusy = false;\n  function syncCtrl() {\n    if (_syncBusy) return;\n    _syncBusy = true;\n    try {\n\\1      if (tabsEl.lastElementChild !== ctrlWrap && tabsEl.children.length > 0) tabsEl.appendChild(ctrlWrap);\n    } finally {\n      _syncBusy = false;\n    }\n  }",
                upgraded,
                count=1,
            )
        if "var wantKey = activeKey;" not in upgraded and "      dlBtn.textContent = 'Starting...';\n      var attempts = 0;" in upgraded:
            upgraded = upgraded.replace(
                "      dlBtn.textContent = 'Starting...';\n      var attempts = 0;",
                "      dlBtn.textContent = 'Starting...';\n      var wantKey = activeKey;\n      var attempts = 0;",
                1,
            ).replace(
                "        var t2 = tabsEl.querySelector('.cap-tab.active');\n        var k2 = null;\n        caps.forEach(function (cc, kk) { if (cc.tab === t2) k2 = kk; });",
                "        var k2 = wantKey;",
                1,
            )
        if upgraded != src:
            if check_mode:
                log("captures-init.js missing Round 4 wantKey/_syncBusy hardening (--check failed).", "WARN")
                all_ok = False
            elif dry_run:
                log("Would upgrade captures-init.js with wantKey capture and _syncBusy guard.", "INFO")
            else:
                _backup(cap_js)
                _atomic_write_text(cap_js, upgraded)
                log("Upgraded captures-init.js with wantKey capture and _syncBusy guard.", "APPLIED")
        else:
            log("captures-init.js already contains CAPTURES-ENH V2 upgrade.", "FIXED")

    if os.path.isfile(cap_html):
        html = open(cap_html, "r", encoding="utf-8", errors="replace").read()
        cver = _file_ver(cap_js)
        new_html = re.sub(r'(captures-init\.js)(?:\?v=[^"\'\s<>]+)?', rf'\1?v={cver}', html)
        if new_html != html:
            if check_mode:
                log("captures.html cache-buster out of date (--check failed).", "WARN")
                all_ok = False
            elif not dry_run:
                _backup(cap_html)
                _atomic_write_text(cap_html, new_html)
                log(f"Updated captures.html cache-buster (?v={cver}).", "APPLIED")
    return all_ok


def rollback(root="/"):
    targets = [
        _rp(root, "/opt/unetlab/scripts/pnet_validation_transport.py"),
        _rp(root, "/opt/unetlab/html/console/captures-init.js"),
        _rp(root, "/opt/unetlab/html/console/captures.html"),
    ]
    targets.extend(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/index.html")))

    for t in targets:
        bak = t + ".orig"
        if os.path.isfile(bak):
            shutil.copy2(bak, t)
            os.remove(bak)
            log(f"Restored {t} from .orig backup.", "BACKUP")

    for tdir in glob.glob(_rp(root, "/opt/unetlab/html/themes/*")):
        for sub in (
            os.path.join(tdir, "css", "pnetlab-native-panels.css"),
            os.path.join(tdir, "js", "pnetlab-native-panels-enhancements.js"),
        ):
            if os.path.isfile(sub):
                os.remove(sub)
                log(f"Removed {sub}.", "INFO")
    return True


def main():
    args = sys.argv[1:]
    root = "/"
    if "--root" in args:
        idx = args.index("--root")
        if idx + 1 >= len(args):
            print("Error: --root requires a path argument", file=sys.stderr)
            sys.exit(2)
        root = args[idx + 1]
    check_mode = "--check" in args
    dry_run = "--dry-run" in args

    if "--rollback" in args:
        sys.exit(0 if rollback(root=root) else 1)

    ok1 = patch_themes(root=root, dry_run=dry_run, check_mode=check_mode)
    ok2 = patch_validation_transport(root=root, dry_run=dry_run, check_mode=check_mode)
    ok3 = patch_captures_ui(root=root, dry_run=dry_run, check_mode=check_mode)
    sys.exit(0 if (ok1 and ok2 and ok3) else 1)


if __name__ == "__main__":
    main()
