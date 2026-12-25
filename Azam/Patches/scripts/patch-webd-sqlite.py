#!/usr/bin/env python3
"""patch-webd-sqlite.py — PNetLab SQLite WAL Single-Writer Pool Patch (Bug 22).
Maintained in Azam/Patches/scripts/ for personal lab environments.

Purpose:
  Eliminates `sqlite3: database is locked` (`webauth: session renew failed`)
  errors under concurrent writer bursts by inspecting x86-64 ELF function
  boundaries (.gopclntab + .text) inside /usr/sbin/pnetlab-webd and patching
  `pnetlab/go/internal/store.Open` to pass `SetMaxOpenConns(1)` instead of `8`.

Usage:
  python3 patch-webd-sqlite.py [binary]            # Inspect / apply patch
  python3 patch-webd-sqlite.py --dry-run [binary]  # Check status cleanly
  python3 patch-webd-sqlite.py --check [binary]    # Exit non-zero if unpatched
  python3 patch-webd-sqlite.py --rollback [binary] # Revert 1 -> 8 atomically
"""

import os
import shutil
import struct
import subprocess
import sys

TARGET_BINARY = "/usr/sbin/pnetlab-webd"
BACKUP_BINARY = "/usr/sbin/pnetlab-webd.backup-sqlite"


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
    return binary_path + ".backup-sqlite"


def _parse_elf_sections(data):
    """Parse 64-bit little-endian x86-64 ELF section headers."""
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        return {}
    if struct.unpack_from("<H", data, 18)[0] != 0x3E:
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


def _locate_store_open_setmax_imm(data):
    """Return (imm_foff, cur_val) for SetMaxOpenConns argument inside store.Open."""
    sections = _parse_elf_sections(data)
    if ".text" not in sections or ".gopclntab" not in sections:
        return None, None
    tv, to, tsz = sections[".text"]
    _, po, psz = sections[".gopclntab"]
    pcln = data[po:po + psz]
    if len(pcln) < 72 or struct.unpack_from("<I", pcln, 0)[0] not in (0xFFFFFFF0, 0xFFFFFFF1) or pcln[7] != 8:
        return None, None

    nfunc, _, text_start, funcname_off, _, _, _, pcln_off = struct.unpack_from("<QQQQQQQQ", pcln, 8)
    base_va = text_start if text_start else tv
    ftab = pcln[pcln_off:]
    funcnames = pcln[funcname_off:]

    store_open = None
    setmax_foff = None
    bounds = []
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
        bounds.append((foff, fname))

    for i in range(len(bounds) - 1):
        s_off, fn = bounds[i]
        e_off = bounds[i + 1][0]
        if fn == "pnetlab/go/internal/store.Open" and to <= s_off < e_off <= to + tsz:
            store_open = (s_off, e_off)
        elif fn == "database/sql.(*DB).SetMaxOpenConns":
            setmax_foff = s_off

    if not store_open or not setmax_foff:
        return None, None

    s_off, e_off = store_open
    calls = []
    for off in range(s_off, e_off - 5):
        if data[off] == 0xE8:
            rel = struct.unpack_from("<i", data, off + 1)[0]
            if off + 5 + rel == setmax_foff:
                calls.append(off)
    if len(calls) != 1:
        return None, None

    call_off = calls[0]
    # Look immediately before the CALL (allowing optional Go PC alignment NOP padding)
    nop_prefixes = (b"", b"\x90", b"\x66\x90", b"\x0f\x1f\x00", b"\x0f\x1f\x40\x00", b"\x0f\x1f\x44\x00\x00", b"\x66\x0f\x1f\x44\x00\x00")
    for nop in nop_prefixes:
        mov_end = call_off - len(nop)
        if mov_end < s_off + 5:
            continue
        if nop and data[mov_end:call_off] != nop:
            continue
        op = data[mov_end - 5]
        # In Go x86-64 register ABI, SetMaxOpenConns(n) passes n in EBX (opcode 0xBB).
        if op == 0xBB:
            imm = struct.unpack_from("<I", data, mov_end - 4)[0]
            return mov_end - 4, imm
    return None, None


def check_status(binary_path=TARGET_BINARY):
    if not os.path.exists(binary_path):
        log(f"Binary not found: {binary_path}", "WARN")
        return False, False
    with open(binary_path, "rb") as f:
        data = f.read()
    imm_off, imm_val = _locate_store_open_setmax_imm(data)
    if imm_off is None:
        log(f"Could not locate store.Open SetMaxOpenConns immediate in {binary_path}.", "WARN")
        return False, False
    if imm_val == 1:
        log(f"{os.path.basename(binary_path)}: store.Open SetMaxOpenConns(1) active at {hex(imm_off)}.", "FIXED")
        return True, False
    log(f"{os.path.basename(binary_path)}: store.Open passes SetMaxOpenConns({imm_val}) at {hex(imm_off)} (needs 1).", "WARN")
    return False, True


def apply_patch(binary_path=TARGET_BINARY):
    if not os.path.exists(binary_path):
        log(f"Binary not found: {binary_path}", "WARN")
        return False

    all_patched, needs_patch = check_status(binary_path)
    if all_patched:
        return True
    if not needs_patch:
        return False

    with open(binary_path, "rb") as f:
        data = bytearray(f.read())

    imm_off, imm_val = _locate_store_open_setmax_imm(data)
    if imm_off is None or imm_val == 1:
        return False

    backup_bin = _backup_path_for(binary_path)
    if not os.path.exists(backup_bin):
        shutil.copy2(binary_path, backup_bin)
        log(f"Created backup at {backup_bin}", "BACKUP")

    data[imm_off:imm_off + 4] = struct.pack("<I", 1)
    log(f"Patched store.Open SetMaxOpenConns({imm_val} -> 1) at offset {hex(imm_off)}", "APPLIED")

    temp_path = f"{binary_path}.new.{os.getpid()}"
    with open(temp_path, "wb") as f:
        f.write(data)
    os.chmod(temp_path, 0o755)

    can_exec_sanity = False
    if os.name == "posix":
        try:
            can_exec_sanity = subprocess.run([binary_path, "--version"], capture_output=True, text=True, timeout=10).returncode == 0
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
            log(f"Sanity check failed: {e}", "WARN")
            if os.path.exists(temp_path):
                os.remove(temp_path)
            return False

    os.replace(temp_path, binary_path)
    log(f"Successfully applied SQLite single-writer patch to {binary_path}", "APPLIED")
    if os.path.abspath(binary_path) == TARGET_BINARY:
        restart_webd()
    return True


def rollback(binary_path=TARGET_BINARY):
    if not os.path.exists(binary_path):
        log(f"Binary not found: {binary_path}", "WARN")
        return False
    backup_bin = _backup_path_for(binary_path)
    if os.path.exists(backup_bin):
        temp_path = f"{binary_path}.tmp_rollback.{os.getpid()}"
        shutil.copy2(backup_bin, temp_path)
        os.chmod(temp_path, 0o755)
        os.replace(temp_path, binary_path)
        log(f"Restored original binary from {backup_bin}", "BACKUP")
        if os.path.abspath(binary_path) == TARGET_BINARY:
            restart_webd()
        return True
    with open(binary_path, "rb") as f:
        data = bytearray(f.read())
    imm_off, imm_val = _locate_store_open_setmax_imm(data)
    if imm_off is not None and imm_val == 1:
        data[imm_off:imm_off + 4] = struct.pack("<I", 8)
        temp_path = f"{binary_path}.tmp_rollback.{os.getpid()}"
        with open(temp_path, "wb") as f:
            f.write(data)
        os.chmod(temp_path, 0o755)
        os.replace(temp_path, binary_path)
        log(f"Reverted store.Open SetMaxOpenConns(1 -> 8) in {binary_path}", "BACKUP")
        if os.path.abspath(binary_path) == TARGET_BINARY:
            restart_webd()
        return True
    log("No SQLite single-writer patch active and no backup found.", "INFO")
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
        if not arg.startswith("-"):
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
