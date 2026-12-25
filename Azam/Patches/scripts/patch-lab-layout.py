#!/usr/bin/env python3
"""patch-lab-layout.py — PNetLab Workspace Lab Layout Settings Synchronization Patcher.
Maintained in Azam-Patches/scripts/ for personal lab environments.
"""

import os
import re
import shutil
import sys

PATCH_MARKER = "/* AZAM-PATCH:LAB-LAYOUT-SYNC */"
PATCH_HASH = "e4f91b72"

PREFS_JS = "/opt/unetlab/html/assets-common/js/pnq-layout-prefs.js"
SIDEBAR_JS = "/opt/unetlab/html/themes/default/js/pnetlab-sidebar-tools.js"
GLOW_JS = "/opt/unetlab/html/themes/default/js/pnetlab-egress-glow.js"
MAIN_INDEX = "/opt/unetlab/html/main/index.html"
THEME_INDEX = "/opt/unetlab/html/themes/default/index.html"


def log(msg, tag="INFO"):
    colors = {
        "INFO": "\033[94m[INFO]\033[0m",
        "FIXED": "\033[92m[UPSTREAM RESOLVED]\033[0m",
        "APPLIED": "\033[93m[APPLIED FIX]\033[0m",
        "WARN": "\033[91m[WARN]\033[0m",
        "BACKUP": "\033[96m[BACKUP]\033[0m",
    }
    prefix = colors.get(tag, f"[{tag}]")
    print(f"{prefix} {msg}")


def fix_perms(path):
    if os.name != "nt" and os.geteuid() == 0:
        try:
            import grp, pwd
            uid = pwd.getpwnam("www-data").pw_uid
            gid = grp.getgrnam("www-data").gr_gid
            os.chown(path, uid, gid)
            os.chmod(path, 0o755 if os.path.isdir(path) else 0o644)
        except Exception:
            pass


def _atomic_write_text(path, text):
    tmp_path = f"{path}.tmp.{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.replace("\r\n", "\n").replace("\r", "\n"))
    os.chmod(tmp_path, 0o644)
    os.replace(tmp_path, path)
    fix_perms(path)


def patch_prefs_js(dry_run=False, check_mode=False, prefs_path=PREFS_JS):
    if not os.path.isfile(prefs_path):
        log(f"{prefs_path} not found.", "WARN")
        return False

    with open(prefs_path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    if PATCH_MARKER in content:
        log(f"{os.path.basename(prefs_path)} already contains layout sync patch.", "FIXED")
        return True

    if check_mode:
        log(f"{prefs_path} is unpatched (--check failed).", "WARN")
        return False

    target_setglobal_modern = "function setGlobal(id, on) { var it = item(id); if (it && !it.system) set(G + id, on ? '1' : '0'); }"
    target_setglobal_legacy = "function setGlobal(id, on) { if (item(id)) set(G + id, on ? '1' : '0'); }"

    target_match = None
    if target_setglobal_modern in content:
        target_match = target_setglobal_modern
    elif target_setglobal_legacy in content:
        target_match = target_setglobal_legacy
    else:
        m = re.search(r"function setGlobal\(id,\s*on\)\s*\{[^}]*set\(G\s*\+\s*id,\s*on\s*\?\s*'1'\s*:\s*'0'\);\s*\}", content)
        if m:
            target_match = m.group(0)

    target_labhidden = "\tfunction labHidden(id, fullKey) {\n\t\tvar h = bool(get(fullKey));\n\t\treturn h == null ? !globalOn(id) : h;\n\t}"
    target_reset = "\tfunction resetAllOverrides() { overrideKeys().forEach(del); }"
    target_synclab_end = "\t\ttry { document.documentElement.classList.toggle('pnq-ctx-large', effective('largetext', lab)); } catch (e) {}"
    target_export = "window.PnqLayout = {"
    target_tail = "if (/^\\/main(\\/|$)/.test(location.pathname)) return;"

    missing = []
    if not target_match:
        missing.append("setGlobal()")
    if target_labhidden not in content:
        missing.append("labHidden()")
    if target_reset not in content:
        missing.append("resetAllOverrides()")
    if target_synclab_end not in content:
        missing.append("syncLab()")
    if target_export not in content:
        missing.append("window.PnqLayout")
    if target_tail not in content:
        missing.append("tail /main guard")

    if missing:
        log(f"Missing required hunks in {prefs_path}: {', '.join(missing)}. Refusing partial patch.", "WARN")
        return False

    if dry_run:
        log(f"Needs layout sync patch in {os.path.basename(prefs_path)} (Dry Run).", "APPLIED")
        return True

    backup_file = prefs_path + ".orig"
    if not os.path.exists(backup_file):
        shutil.copy2(prefs_path, backup_file)
        log(f"Created backup: {backup_file}", "BACKUP")

    new_setglobal = f"""\t{PATCH_MARKER}
\tfunction setGlobal(id, on) {{
\t\tvar it = item(id);
\t\tif (!it || it.system) return;
\t\tset(G + id, on ? '1' : '0');
\t\tif (it.kind === 'browser') {{
\t\t\tset(it.key, on ? it.on : it.off);
\t\t}} else if (it.kind === 'lab') {{
\t\t\tdel(it.key);
\t\t}}
\t\ttry {{
\t\t\twindow.dispatchEvent(new CustomEvent('pnq:layout-sync', {{ detail: {{ id: id, on: on, key: it.key, kind: it.kind }} }}));
\t\t}} catch (e) {{}}
\t\ttry {{ localStorage.setItem('pnq_layout_sync_ts', String(Date.now())); }} catch (e) {{}}
\t}}"""

    new_labhidden = """\tfunction labHidden(id, fullKey) {
\t\tif (fullKey && fullKey.indexOf('::') !== -1) {
\t\t\tvar h = bool(get(fullKey));
\t\t\tif (h != null) return h;
\t\t}
\t\treturn !globalOn(id);
\t}"""

    new_reset = """\tfunction eagerSync() {
\t\tITEMS.forEach(function (it) {
\t\t\tif (it.kind === 'browser') {
\t\t\t\tvar gVal = globalOn(it.id);
\t\t\t\tvar lab = curLab();
\t\t\t\tvar eff = lab ? effective(it.id, lab) : gVal;
\t\t\t\tset(it.key, eff ? it.on : it.off);
\t\t\t} else if (it.kind === 'lab') {
\t\t\t\tvar lab = curLab();
\t\t\t\tif (!lab) del(it.key);
\t\t\t}
\t\t});
\t}

\tfunction resetAllOverrides() {
\t\toverrideKeys().forEach(del);
\t\tITEMS.forEach(function (it) { if (it.kind === 'lab') del(it.key); });
\t\tvar lab = curLab();
\t\tif (lab && typeof syncLab === 'function') syncLab(lab);
\t\teagerSync();
\t\ttry { localStorage.setItem('pnq_layout_sync_ts', String(Date.now())); } catch (e) {}
\t}"""

    new_synclab_end = """\t\ttry { document.documentElement.classList.toggle('pnq-ctx-large', effective('largetext', lab)); } catch (e) {}
\t\ttry { window.dispatchEvent(new CustomEvent('pnq:layout-synced', { detail: { lab: lab } })); } catch (e) {}"""

    new_export = "window.PnqLayout = {\n\t\teagerSync: eagerSync,"
    new_tail = f"\teagerSync();\n\t{target_tail}"

    content = content.replace(target_match, new_setglobal, 1)
    content = content.replace(target_labhidden, new_labhidden, 1)
    content = content.replace(target_reset, new_reset, 1)
    content = content.replace(target_synclab_end, new_synclab_end, 1)
    content = content.replace(target_export, new_export, 1)
    content = content.replace(target_tail, new_tail, 1)

    _atomic_write_text(prefs_path, content)
    log(f"Applied layout sync and dual-write patch to {os.path.basename(prefs_path)}.", "APPLIED")
    return True


def patch_sidebar_js(dry_run=False, check_mode=False):
    if not os.path.isfile(SIDEBAR_JS):
        log(f"{SIDEBAR_JS} not present in v8.3.0 (island architecture). Skipping.", "INFO")
        return True

    with open(SIDEBAR_JS, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    marker = "/* AZAM-PATCH:LAB-LAYOUT-SIDEBAR */"
    if marker in content:
        log(f"{os.path.basename(SIDEBAR_JS)} already patched with layout sync listeners.", "FIXED")
        return True

    if check_mode:
        return False

    target_anchor = "  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);"
    if target_anchor not in content:
        log(f"DOMContentLoaded anchor not found in {SIDEBAR_JS}.", "WARN")
        return False

    if dry_run:
        log(f"Needs layout sync listeners in {os.path.basename(SIDEBAR_JS)} (Dry Run).", "APPLIED")
        return True

    backup_file = SIDEBAR_JS + ".orig"
    if not os.path.exists(backup_file):
        shutil.copy2(SIDEBAR_JS, backup_file)
        log(f"Created backup: {backup_file}", "BACKUP")

    injection = f"""
  {marker}
  function applyAllLayoutTools() {{
    applyQuickbar();
    applySysmon();
    applyLinkLabels();
    applyStatusLed();
    applyIconResize();
    applyLargeText();
    applySticky();
    applyDockedConsole();
  }}
  window.addEventListener('pnq:layout-sync', applyAllLayoutTools);
  window.addEventListener('pnq:layout-synced', applyAllLayoutTools);
  window.addEventListener('storage', function (e) {{
    if (e && e.key && (e.key.indexOf('pnq_layout_') === 0 || e.key === 'pnq_layout_sync_ts' || e.key.indexOf('pnq_') === 0)) {{
      applyAllLayoutTools();
    }}
  }});
"""
    content = content.replace(target_anchor, injection + "\n" + target_anchor, 1)
    _atomic_write_text(SIDEBAR_JS, content)
    log(f"Applied live layout sync listeners to {os.path.basename(SIDEBAR_JS)}.", "APPLIED")
    return True


def patch_glow_js(dry_run=False, check_mode=False):
    if not os.path.isfile(GLOW_JS):
        log(f"{GLOW_JS} not present in this version. Skipping.", "INFO")
        return True

    with open(GLOW_JS, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    marker = "/* AZAM-PATCH:LAB-LAYOUT-GLOW */"
    if marker in content:
        log(f"{os.path.basename(GLOW_JS)} already patched with layout sync listeners.", "FIXED")
        return True

    if check_mode:
        return False

    target_anchor = "  if (document.readyState === 'loading') {"
    if target_anchor not in content:
        log(f"readyState anchor not found in {GLOW_JS}.", "WARN")
        return False

    if dry_run:
        log(f"Needs traffic glow sync listeners in {os.path.basename(GLOW_JS)} (Dry Run).", "APPLIED")
        return True

    backup_file = GLOW_JS + ".orig"
    if not os.path.exists(backup_file):
        shutil.copy2(GLOW_JS, backup_file)
        log(f"Created backup: {backup_file}", "BACKUP")

    injection = f"""
  {marker}
  window.addEventListener('pnq:layout-sync', function (e) {{
    if (e && e.detail && e.detail.id === 'glow') {{
      var li = document.getElementById(TG_LI_ID);
      var ic = li ? li.querySelector('i') : null;
      if (ic) ic.className = 'fa fa-toggle-' + (glowOff() ? 'off' : 'on');
      if (glowOff()) clearAllGlows();
    }}
  }});
  window.addEventListener('pnq:layout-synced', function () {{
    var li = document.getElementById(TG_LI_ID);
    var ic = li ? li.querySelector('i') : null;
    if (ic) ic.className = 'fa fa-toggle-' + (glowOff() ? 'off' : 'on');
    if (glowOff()) clearAllGlows();
  }});
"""
    content = content.replace(target_anchor, injection + "\n" + target_anchor, 1)
    _atomic_write_text(GLOW_JS, content)
    log(f"Applied live glow sync listeners to {os.path.basename(GLOW_JS)}.", "APPLIED")
    return True


def update_index_version_hashes(dry_run=False, check_mode=False):
    targets = [
        (MAIN_INDEX, r'(/assets-common/js/pnq-layout-prefs\.js)(?:\?[^"\'\s>]+)?', rf"\1?v={PATCH_HASH}"),
        (THEME_INDEX, r'(/assets-common/js/pnq-layout-prefs\.js)(?:\?[^"\'\s>]+)?', rf"\1?v={PATCH_HASH}"),
        (THEME_INDEX, r'(/themes/default/js/pnetlab-sidebar-tools\.js)(?:\?[^"\'\s>]+)?', rf"\1?v={PATCH_HASH}"),
        (THEME_INDEX, r'(/themes/default/js/pnetlab-egress-glow\.js)(?:\?[^"\'\s>]+)?', rf"\1?v={PATCH_HASH}"),
    ]

    needs_update = False
    for fpath, pattern, repl in targets:
        if not os.path.isfile(fpath):
            continue

        with open(fpath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        new_content = re.sub(pattern, repl, content)
        if new_content == content:
            continue

        needs_update = True
        if check_mode:
            log(f"Cache-busting hash missing/stale in {os.path.basename(fpath)} (--check failed).", "WARN")
            continue
        if dry_run:
            log(f"Needs cache-busting update in {os.path.basename(fpath)} (Dry Run).", "APPLIED")
            continue

        backup_file = fpath + ".orig"
        if not os.path.exists(backup_file):
            shutil.copy2(fpath, backup_file)
            log(f"Created backup: {backup_file}", "BACKUP")

        _atomic_write_text(fpath, new_content)
        log(f"Updated cache-busting version hash {PATCH_HASH} in {os.path.basename(fpath)}.", "APPLIED")

    return not (check_mode and needs_update)


def rollback(dry_run=False):
    files = [PREFS_JS, SIDEBAR_JS, GLOW_JS, MAIN_INDEX, THEME_INDEX]
    restored = 0
    for target in files:
        backup = target + ".orig"
        if os.path.exists(backup):
            if dry_run:
                log(f"[DRY-RUN] Would restore {backup} -> {target}", "INFO")
                restored += 1
                continue
            tmp = f"{target}.tmp.{os.getpid()}"
            shutil.copy2(backup, tmp)
            os.chmod(tmp, 0o644)
            os.replace(tmp, target)
            os.remove(backup)
            fix_perms(target)
            log(f"Restored original file: {target}", "INFO")
            restored += 1
    if restored == 0:
        log("No layout patch backups found to roll back.", "INFO")
    return True


def main():
    check_mode = "--check" in sys.argv
    dry_run = check_mode or ("--dry-run" in sys.argv)
    if "--rollback" in sys.argv:
        sys.exit(0 if rollback(dry_run=dry_run) else 1)

    custom_prefs = None
    for arg in sys.argv[1:]:
        if not arg.startswith("-") and os.path.isfile(arg):
            custom_prefs = arg
            break

    if custom_prefs:
        ok = patch_prefs_js(dry_run=dry_run, check_mode=check_mode, prefs_path=custom_prefs)
        sys.exit(0 if ok else 1)

    p1 = patch_prefs_js(dry_run=dry_run, check_mode=check_mode)
    p2 = patch_sidebar_js(dry_run=dry_run, check_mode=check_mode)
    p3 = patch_glow_js(dry_run=dry_run, check_mode=check_mode)
    idx_ok = update_index_version_hashes(dry_run=dry_run, check_mode=check_mode)

    ok = p1 and p2 and p3 and idx_ok
    if ok:
        log("Lab Layout synchronization check/patch completed cleanly.", "INFO")
        sys.exit(0)
    log("Lab Layout synchronization completed with warnings/failures.", "WARN")
    sys.exit(1)


if __name__ == "__main__":
    main()
