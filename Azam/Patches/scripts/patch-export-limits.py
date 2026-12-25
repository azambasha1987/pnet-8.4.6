#!/usr/bin/env python3
"""patch-export-limits.py — PNetLab Workspace Archive Export & Import Limits Expansion.
Maintained in Azam/Patches/scripts/ for personal lab environments.

Purpose:
  Eliminates Error 80074: "Cannot ZIP folder (80074)" by inspecting x86-64 ELF
  function boundaries (.gopclntab + .text) inside /usr/sbin/pnetlab-webd and
  expanding any hard-coded legacy 10,000-item (0x2710) or 1 GB (0x40000000)
  archive caps to 2,147,483,647 (0x7fffffff).

Usage:
  python3 patch-export-limits.py [binary]            # Inspect / apply patches
  python3 patch-export-limits.py --dry-run [binary]  # Check status cleanly
  python3 patch-export-limits.py --check [binary]    # Exit non-zero if unpatched
  python3 patch-export-limits.py --clean             # Safely clean aged unlocked .lock.flock / obsolete .orig in labs
  python3 patch-export-limits.py --rollback [binary] # Restore original binary backup atomically
"""

try:
    import fcntl
except ImportError:
    fcntl = None
import glob
import os
import shutil
import struct
import subprocess
import sys
import time

TARGET_BINARY = "/usr/sbin/pnetlab-webd"
BACKUP_BINARY = "/usr/sbin/pnetlab-webd.backup-exportcap"
LABS_DIR = "/opt/unetlab/labs"

OLD_COUNT = bytes([0x10, 0x27, 0x00, 0x00])       # 10,000
OLD_SIZE = bytes([0x00, 0x00, 0x00, 0x40])        # 1 GiB (0x40000000)
OLD_SIZE_P1 = bytes([0x01, 0x00, 0x00, 0x40])     # 1 GiB + 1 (0x40000001)
OLD_ENTRY_MAX = bytes([0x00, 0x00, 0x00, 0x04])   # 64 MiB single entry cap (0x4000000)
OLD_TOTAL_MAX = bytes([0x00, 0x00, 0x00, 0x10])   # 256 MiB total unpacked cap (0x10000000)
NEW_LIMIT = bytes([0xFF, 0xFF, 0xFF, 0x7F])       # 2,147,483,647 (0x7fffffff)
NEW_LIMIT_M1 = bytes([0xFE, 0xFF, 0xFF, 0x7F])    # 2,147,483,646 (0x7ffffffe)

TARGET_FUNC_KEYWORDS = (
    "api/labs.(*zipOut).addDir",
    "api/labs.(*zipOut).addTree",
    "api/labs.(*zipOut).addElements",
    "api/labs.(*zipOut).addFile",
    "api/labs.(*zipOut).",
    "api/labs.(*Service).export",
    "api/labs.(*Service).ExportLabs",
    "api/labs.(*Service).importArchive",
    "api/labs.(*Service).ImportLabs",
    "api/labs.(*Service).readUploadAs",
    "api/labs.checkDirectory",
    "api/labs.importArchive",
    "api/labs.importEntries",
)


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
    if binary_path == TARGET_BINARY:
        return BACKUP_BINARY
    return binary_path + ".backup-exportcap"


def _parse_elf_sections(data):
    """Parse 64-bit little-endian x86-64 ELF section headers."""
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        return {}
    e_machine = struct.unpack_from("<H", data, 18)[0]
    if e_machine != 0x3E:  # EM_X86_64 required for x86-64 opcode validation
        return {}
    e_shoff = struct.unpack_from("<Q", data, 40)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    if e_shoff == 0 or e_shnum == 0 or e_shstrndx >= e_shnum or e_shentsize < 64:
        return {}
    str_hdr_off = e_shoff + e_shstrndx * e_shentsize
    if str_hdr_off + 64 > len(data):
        return {}
    shstr_off, shstr_size = struct.unpack_from("<QQ", data, str_hdr_off + 24)
    shstr = data[shstr_off:shstr_off + shstr_size]

    sections = {}
    for idx in range(e_shnum):
        hdr_off = e_shoff + idx * e_shentsize
        if hdr_off + 64 > len(data):
            break
        sh_name_idx = struct.unpack_from("<I", data, hdr_off)[0]
        sh_addr, sh_offset, sh_size = struct.unpack_from("<QQQ", data, hdr_off + 16)
        end = shstr.find(b"\x00", sh_name_idx)
        name = shstr[sh_name_idx:end].decode("ascii", errors="ignore") if end != -1 else ""
        if name:
            sections[name] = (sh_addr, sh_offset, sh_size)
    return sections


def _parse_gopclntab_funcs(data, sections):
    """Return list of (start_foff, end_foff, func_name) for target api/labs functions."""
    if ".text" not in sections or ".gopclntab" not in sections:
        return None
    tv, to, tsz = sections[".text"]
    _, po, psz = sections[".gopclntab"]
    pcln = data[po:po + psz]
    if len(pcln) < 72:
        return None
    magic = struct.unpack_from("<I", pcln, 0)[0]
    if magic not in (0xFFFFFFF0, 0xFFFFFFF1):
        return None
    if pcln[7] != 8:  # Require 64-bit ptrSize == 8
        return None

    nfunc, _, text_start, funcname_off, _, _, _, pcln_off = struct.unpack_from("<QQQQQQQQ", pcln, 8)
    base_va = text_start if text_start else tv
    ftab = pcln[pcln_off:]
    funcnames = pcln[funcname_off:]

    raw_bounds = []
    for i in range(nfunc + 1):
        if (i + 1) * 8 > len(ftab):
            break
        eo, fo = struct.unpack_from("<II", ftab, i * 8)
        va = base_va + eo
        foff = to + (va - tv)
        fname = None
        if i < nfunc and fo + 8 <= len(ftab):
            noff = struct.unpack_from("<i", ftab, fo + 4)[0]
            if 0 <= noff < len(funcnames):
                end = funcnames.find(b"\x00", noff)
                fname = funcnames[noff:end].decode("utf-8", errors="replace") if end != -1 else None
        raw_bounds.append((foff, fname))

    matched = []
    for i in range(len(raw_bounds) - 1):
        start_foff, fname = raw_bounds[i]
        end_foff = raw_bounds[i + 1][0]
        if not fname:
            continue
        if end_foff <= start_foff or start_foff < to or end_foff > to + tsz:
            continue
        if any(k in fname for k in TARGET_FUNC_KEYWORDS):
            matched.append((start_foff, end_foff, fname))
    return matched


def _is_x86_imm32_cmp_or_mov(data, imm_off):
    """Verify bytes preceding 4-byte immediate decode to an x86-64 cmp/mov imm32 with valid ModRM reg bits."""
    if imm_off < 2:
        return False
    b1 = data[imm_off - 1]
    b2 = data[imm_off - 2]

    # cmpl $imm32, %eax (3d) or cmpq $imm32, %rax (48/49 3d), avoiding call/jmp displacements
    if b1 == 0x3D and (b2 in (0x48, 0x49) or b2 not in (0xE8, 0xE9)):
        return True

    # Register direct (mod == 3): [REX] 81 ModRM(reg=7 -> 0xF8..0xFF) imm32
    if b2 == 0x81 and (b1 & 0xF8) == 0xF8:
        return True
    # Register direct mov (mod == 3): [REX] C7 ModRM(reg=0 -> 0xC0..0xC7) imm32
    if b2 == 0xC7 and (b1 & 0xF8) == 0xC0:
        return True
    # Short-form mov reg32, imm32 with REX prefix (e.g. 41 b9 10 27 00 00 -> mov $0x2710, %r9d)
    if 0xB8 <= b1 <= 0xBF and 0x40 <= b2 <= 0x4F:
        return True

    # disp8 (mod == 1): [REX] 81 ModRM(mod=1, reg=7 -> 0x78..0x7F) disp8 imm32
    if imm_off >= 3:
        b3 = data[imm_off - 3]
        if b3 == 0x81 and (b2 & 0xF8) == 0x78:
            return True
        if b3 == 0xC7 and (b2 & 0xF8) == 0x40:
            return True
    # disp8 + SIB (mod == 1, rm == 4): [REX] 81/C7 ModRM sib disp8 imm32
    if imm_off >= 4:
        b3 = data[imm_off - 3]
        b4 = data[imm_off - 4]
        if b4 == 0x81 and (b3 & 0xFF) == 0x7C:
            return True
        if b4 == 0xC7 and (b3 & 0xFF) == 0x44:
            return True

    # disp32 (mod == 2 or RIP-relative mod=0,rm=5): [REX] 81/C7 ModRM [sib] disp32 imm32
    for delta in (6, 7):
        if imm_off >= delta:
            op = data[imm_off - delta]
            modrm = data[imm_off - delta + 1]
            mod = (modrm >> 6) & 3
            reg = (modrm >> 3) & 7
            rm = modrm & 7
            has_sib = (mod != 3 and rm == 4)
            is_rip_or_disp32 = (mod == 2) or (mod == 0 and rm == 5)
            expected_delta = 7 if (has_sib and mod == 2) else (6 if is_rip_or_disp32 else -1)
            if delta == expected_delta:
                if op == 0x81 and reg == 7:
                    return True
                if op == 0xC7 and reg == 0:
                    return True

    return False


def discover_patch_sites(data):
    """Return (mode, sites, diagnostics)."""
    sections = _parse_elf_sections(data)
    funcs = _parse_gopclntab_funcs(data, sections) if sections else None

    if funcs:
        sites = []
        seen_offs = set()
        for start_foff, end_foff, fname in funcs:
            chunk = data[start_foff:end_foff]
            rules = [
                (OLD_COUNT, NEW_LIMIT, f"10k count cap in {fname}"),
                (OLD_SIZE, NEW_LIMIT_M1 if "readUploadAs" in fname else NEW_LIMIT, f"1 GiB size cap in {fname}"),
            ]
            if "readUploadAs" in fname:
                rules.append((OLD_SIZE_P1, NEW_LIMIT, f"1 GiB+1 upload reader cap in {fname}"))
            if "importEntries" in fname:
                rules.append((OLD_ENTRY_MAX, NEW_LIMIT, f"64 MiB single-entry cap in {fname}"))
                rules.append((OLD_TOTAL_MAX, NEW_LIMIT, f"256 MiB total unpacked cap in {fname}"))

            for target_bytes, repl_bytes, label in rules:
                idx = 0
                while True:
                    pos = chunk.find(target_bytes, idx)
                    if pos == -1:
                        break
                    abs_off = start_foff + pos
                    if abs_off not in seen_offs and _is_x86_imm32_cmp_or_mov(data, abs_off):
                        sites.append((abs_off, target_bytes, repl_bytes, label))
                        seen_offs.add(abs_off)
                    idx = pos + 4

        if sites:
            return "patchable", sites, f"Found {len(sites)} legacy export/import limit check(s) via ELF symbol table."
        return "clean", [], (
            "No legacy 10,000-item / 1 GiB archive cap in api/labs functions "
            "(upstream resolved or already expanded)."
        )

    return "unknown", [], "Could not parse ELF .gopclntab or locate api/labs export limit functions."


def check_status(binary_path=TARGET_BINARY):
    """Return (is_clean_or_patchable, needs_patch)."""
    if not os.path.exists(binary_path):
        log(f"Target binary not found: {binary_path}", "WARN")
        return False, False

    with open(binary_path, "rb") as f:
        data = f.read()

    mode, sites, msg = discover_patch_sites(data)
    if mode == "clean":
        log(msg, "FIXED")
        return True, False
    if mode == "patchable":
        for off, _, _, desc in sites:
            log(f"{desc}: Needs expansion at 0x{off:x}", "WARN")
        return True, True

    log(msg, "WARN")
    return False, False


def _stop_start_webd(action):
    try:
        subprocess.run(["systemctl", action, "pnetlab-webd"], check=False, timeout=15)
    except Exception:
        pass


def apply_patch(binary_path=TARGET_BINARY, dry_run=False):
    if not os.path.exists(binary_path):
        log(f"Target binary not found: {binary_path}", "WARN")
        return False

    with open(binary_path, "rb") as f:
        data = bytearray(f.read())

    mode, sites, msg = discover_patch_sites(data)
    if mode == "clean":
        log(msg, "FIXED")
        return True
    if mode == "unknown":
        log(msg, "WARN")
        return False

    if dry_run:
        log(f"[DRY-RUN] {len(sites)} export/import cap patch(es) pending application.", "APPLIED")
        return True

    for off, old_b, new_b, desc in sites:
        assert data[off:off + len(old_b)] == old_b
        data[off:off + len(new_b)] = new_b
        log(f"Expanded {desc} to 2.14B at 0x{off:x}", "APPLIED")

    backup_bin = _backup_path_for(binary_path)
    if not os.path.exists(backup_bin):
        shutil.copy2(binary_path, backup_bin)
        log(f"Created master backup: {backup_bin}", "BACKUP")

    temp_path = f"{binary_path}.tmp_patch.{os.getpid()}"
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
                log(f"Sanity check failed (`--version` exited {res.returncode}); aborting swap.", "WARN")
                os.remove(temp_path)
                return False
        except Exception as e:
            log(f"Sanity check execution failed ({e}); aborting swap.", "WARN")
            if os.path.exists(temp_path):
                os.remove(temp_path)
            return False

    is_live = os.path.abspath(binary_path) == TARGET_BINARY
    if is_live:
        log("Stopping pnetlab-webd service...", "INFO")
        _stop_start_webd("stop")
    try:
        os.replace(temp_path, binary_path)
    finally:
        if is_live:
            log("Restarting pnetlab-webd service...", "INFO")
            _stop_start_webd("start")

    log(f"Successfully applied {len(sites)} export capacity patch(es) to {binary_path}", "APPLIED")
    return True


def _is_lock_idle(path, min_age_sec=3600):
    try:
        st = os.stat(path)
        if st.st_size != 0 or (time.time() - st.st_mtime) < min_age_sec:
            return False
        if fcntl is None:
            return False
        with open(path, "r+b") as fp:
            try:
                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
                return True
            except OSError:
                return False
    except Exception:
        return False


def clean_stale_files(labs_dir=LABS_DIR):
    if not os.path.exists(labs_dir):
        log(f"Labs directory not found: {labs_dir}", "WARN")
        return

    flock_files = glob.glob(os.path.join(labs_dir, "**/*.lock.flock"), recursive=True)
    orig_files = glob.glob(os.path.join(labs_dir, "**/*.unl.orig"), recursive=True)

    cleaned_flocks = 0
    for f in flock_files:
        if _is_lock_idle(f):
            try:
                os.remove(f)
                cleaned_flocks += 1
            except Exception:
                pass

    cleaned_origs = 0
    now_clean = time.time()
    for f in orig_files:
        try:
            if (now_clean - os.stat(f).st_mtime) < 3600:
                continue
            os.remove(f)
            cleaned_origs += 1
        except Exception:
            pass

    log(f"Cleaned {cleaned_flocks} aged unlocked .lock.flock file(s) in {labs_dir}", "INFO")
    log(f"Cleaned {cleaned_origs} obsolete .unl.orig backup file(s) in {labs_dir}", "INFO")


def rollback(binary_path=TARGET_BINARY):
    backup_bin = _backup_path_for(binary_path)
    if not os.path.exists(backup_bin):
        log(f"No backup binary found at {backup_bin}", "WARN")
        return False

    log(f"Restoring {backup_bin} -> {binary_path}...", "BACKUP")
    tmp_path = f"{binary_path}.tmp_rollback.{os.getpid()}"
    shutil.copy2(backup_bin, tmp_path)
    os.chmod(tmp_path, 0o755)
    is_live = os.path.abspath(binary_path) == TARGET_BINARY
    if is_live:
        _stop_start_webd("stop")
    os.replace(tmp_path, binary_path)
    if is_live:
        _stop_start_webd("start")
    log("Rollback completed successfully.", "FIXED")
    return True


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip())
        sys.exit(0)
    check_mode = "--check" in sys.argv
    dry_run = check_mode or ("--dry-run" in sys.argv)
    do_rollback = "--rollback" in sys.argv
    do_clean = "--clean" in sys.argv

    target = TARGET_BINARY
    for arg in sys.argv[1:]:
        if not arg.startswith("-"):
            target = arg
            break

    if do_rollback:
        sys.exit(0 if rollback(target) else 1)

    if do_clean:
        clean_stale_files()
        sys.exit(0)

    if dry_run:
        ok, needs_patch = check_status(target)
        if check_mode:
            sys.exit(0 if (ok and not needs_patch) else 1)
        sys.exit(0 if ok else 1)

    ok = apply_patch(target, dry_run=False)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
