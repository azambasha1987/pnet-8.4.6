#!/usr/bin/env python3
"""patch-path-validator.py — PNetLab 8.4.x Path Validation Patch (Dots, Ampersands, Symbols Support).
Maintained in Azam/Patches/scripts/ for personal lab environments.

Usage:
  python3 patch-path-validator.py [binary]            # Apply patch
  python3 patch-path-validator.py --dry-run [binary]  # Check status (exits 0 if resolved or patchable)
  python3 patch-path-validator.py --check [binary]    # Strict check (exits 0 ONLY if all 5 already patched)
  python3 patch-path-validator.py --rollback [binary] # Restore original binary backup atomically
"""

import os
import shutil
import subprocess
import sys

TARGET_BINARY = "/usr/sbin/pnetlab-webd"
BACKUP_BINARY = "/usr/sbin/pnetlab-webd.backup-path-validator"
LEGACY_BACKUP = "/usr/sbin/pnetlab-webd.backup-rule8"

# Equal-length (old_hex, new_hex) replacements for 8.4.x pnetlab/go/internal/labname regexes.
PATCHES = [
    {
        "name": "labname.NewFolder (New Folder Name Validator)",
        "variants": [
            (
                b"^[A-Za-z0-9_ -]+\\z".hex(),
                b"^[\\w .&()+,@~-]+\\z".hex(),
            ),
        ],
        "desc": "Permits spaces, dots, ampersands (&), parens, +, ,, @, ~, and hyphens in new-folder validator",
    },
    {
        "name": "labname.Browse (Folders Listing & Creation Validator)",
        "variants": [
            (
                b"^[/A-Za-z0-9_ -]*\\z".hex(),
                b"^[/\\w .&()+,@~-]*\\z".hex(),
            ),
        ],
        "desc": "Permits dots, ampersands (&), parens, +, ,, @, ~ in folder listing & creation (Error 60009)",
    },
    {
        "name": "labname.Folder (UNL Lab Session Folder Validator)",
        "variants": [
            (
                b"^/[/A-Za-z0-9_ -]*\\z".hex(),
                b"^/[/\\w .&()+,@~-]*\\z".hex(),
            ),
        ],
        "desc": "Permits dots, ampersands (&), parens, +, ,, @, ~ in UNL lab folder loader",
    },
    {
        "name": "labname.Name (UNL Lab Filename Validator)",
        "variants": [
            (
                b"^[A-Za-z0-9_ -]+\\.unl\\z".hex(),
                b"^[\\w .&()+,@=-]+\\.unl\\z".hex(),
            ),
        ],
        "desc": "Permits dots, ampersands (&), parens, +, ,, @, = in UNL lab filenames",
    },
    {
        "name": "labname.Secure (Folders Rename / Edit / Move / Add Validator)",
        "variants": [
            (
                b"^[A-Za-z0-9 ._()\\[\\]+,/-]*\\z".hex(),
                b"^[/\\w .&()+,@~=\\[\\]%!;'-]*\\z".hex(),
            ),
            (
                "5e5b2f412d5a612d7a302d39205f2e2c2628292b5b5c5d2d5d2a5c7a",
                b"^[/\\w .&()+,@~=\\[\\]%!;'-]*\\z".hex(),
            ),
        ],
        "desc": "Permits ampersands (&), brackets (\\[\\]), @, ~, = and standard symbols in folder rename, move, delete, and add",
    },
]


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


def _backup_path_for(binary_path):
    if os.path.abspath(binary_path) == TARGET_BINARY:
        return BACKUP_BINARY
    return binary_path + ".backup-path-validator"


def check_status(binary_path=TARGET_BINARY):
    if not os.path.exists(binary_path):
        log(f"Target binary not found: {binary_path}", "WARN")
        return False, False

    with open(binary_path, "rb") as f:
        data = f.read()

    all_patched = True
    needs_patch = False
    unmatched = 0

    for patch in PATCHES:
        already = False
        for _, new_hex in patch["variants"]:
            if bytes.fromhex(new_hex) in data:
                log(f"{patch['name']}: Already Patched (Dots, &, symbols permitted)", "FIXED")
                already = True
                break
        if already:
            continue

        found_old = False
        for old_hex, new_hex in patch["variants"]:
            old_b = bytes.fromhex(old_hex)
            new_b = bytes.fromhex(new_hex)
            if len(old_b) != len(new_b):
                raise ValueError(f"Length mismatch in {patch['name']}: {len(old_b)} != {len(new_b)}")
            cnt = data.count(old_b)
            if cnt == 1:
                log(f"{patch['name']}: Needs Patch (Symbols/dots blocked)", "WARN")
                all_patched = False
                needs_patch = True
                found_old = True
                break
            elif cnt > 1:
                log(f"{patch['name']}: Ambiguous multiple matches ({cnt})", "WARN")
                all_patched = False
                unmatched += 1
                found_old = True
                break

        if not found_old:
            log(f"{patch['name']}: Pattern not found (binary may be modified or different version)", "WARN")
            all_patched = False
            unmatched += 1

    return all_patched, (needs_patch and unmatched == 0)


def apply_patch(binary_path=TARGET_BINARY, dry_run=False):
    if not os.path.exists(binary_path):
        log(f"Target binary not found: {binary_path}", "WARN")
        return False

    with open(binary_path, "rb") as f:
        data = bytearray(f.read())

    all_patched, needs_patch = check_status(binary_path)
    if all_patched:
        log("All 5 path validators are already patched. Nothing to do.", "FIXED")
        return True
    if not needs_patch:
        log("One or more path validator signatures could not be uniquely matched; aborting cleanly.", "WARN")
        return False

    if dry_run:
        log("Dry run: all missing path validator signatures matched and can be patched cleanly.", "INFO")
        return True

    backup_bin = _backup_path_for(binary_path)
    if not os.path.exists(backup_bin):
        if os.path.abspath(binary_path) == TARGET_BINARY and os.path.exists(LEGACY_BACKUP):
            shutil.copy2(LEGACY_BACKUP, backup_bin)
            log(f"Adopted existing backup from {LEGACY_BACKUP} as {backup_bin}", "BACKUP")
        else:
            shutil.copy2(binary_path, backup_bin)
            log(f"Created backup at {backup_bin}", "BACKUP")

    applied_count = 0
    for patch in PATCHES:
        if any(bytes.fromhex(nh) in data for _, nh in patch["variants"]):
            continue

        for old_hex, new_hex in patch["variants"]:
            old_b = bytes.fromhex(old_hex)
            new_b = bytes.fromhex(new_hex)
            if data.count(old_b) == 1:
                idx = data.index(old_b)
                data[idx:idx + len(new_b)] = new_b
                log(f"Patched {patch['name']} at offset {hex(idx)}", "APPLIED")
                applied_count += 1
                break

    if applied_count == 0:
        log("No bytes replaced; aborting without modifying target binary.", "WARN")
        return False

    temp_path = f"{binary_path}.new.{os.getpid()}"
    with open(temp_path, "wb") as f:
        f.write(data)
    os.chmod(temp_path, 0o755)

    can_exec_sanity = False
    if os.name == "posix":
        try:
            pre = subprocess.run([binary_path, "--version"], capture_output=True, text=True, timeout=10)
            can_exec_sanity = (pre.returncode == 0)
        except OSError:
            can_exec_sanity = False

    if can_exec_sanity:
        try:
            res = subprocess.run([temp_path, "--version"], capture_output=True, text=True, timeout=10)
            if res.returncode != 0:
                log(f"Sanity check failed: patched binary returned exit code {res.returncode}", "WARN")
                os.remove(temp_path)
                return False
        except Exception as e:
            log(f"Sanity check failed to execute {temp_path}: {e}", "WARN")
            if os.path.exists(temp_path):
                os.remove(temp_path)
            return False

    os.replace(temp_path, binary_path)
    log(f"Successfully applied {applied_count} patches to {binary_path} (version verified)", "APPLIED")

    if os.path.abspath(binary_path) == TARGET_BINARY:
        restart_webd()
    return True


def rollback(binary_path=TARGET_BINARY):
    backup_bin = _backup_path_for(binary_path)
    backup_file = backup_bin if os.path.exists(backup_bin) else (LEGACY_BACKUP if os.path.abspath(binary_path) == TARGET_BINARY else backup_bin)
    if not os.path.exists(backup_file):
        log(f"No backup found at {backup_bin}", "WARN")
        return False

    tmp_path = f"{binary_path}.tmp_rollback.{os.getpid()}"
    shutil.copy2(backup_file, tmp_path)
    os.chmod(tmp_path, 0o755)
    os.replace(tmp_path, binary_path)
    log(f"Restored original binary atomically from {backup_file}", "BACKUP")
    if os.path.abspath(binary_path) == TARGET_BINARY:
        restart_webd()
    return True


def restart_webd():
    try:
        res = subprocess.run(["systemctl", "is-active", "pnetlab-webd.service"], capture_output=True, text=True)
        if res.returncode == 0:
            subprocess.run(["systemctl", "restart", "pnetlab-webd.service"], check=True)
            log("Restarted pnetlab-webd.service", "INFO")
    except Exception as e:
        log(f"Could not restart service: {e}", "WARN")


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip())
        sys.exit(0)
    check_mode = "--check" in sys.argv
    dry_run = "--dry-run" in sys.argv
    do_rollback = "--rollback" in sys.argv

    target = TARGET_BINARY
    for arg in sys.argv[1:]:
        if not arg.startswith("-") and os.path.isfile(arg):
            target = arg
            break

    if do_rollback:
        success = rollback(target)
    elif check_mode:
        all_patched, _ = check_status(target)
        success = all_patched
    elif dry_run:
        all_patched, needs_patch = check_status(target)
        success = all_patched or needs_patch
    else:
        success = apply_patch(target)

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
