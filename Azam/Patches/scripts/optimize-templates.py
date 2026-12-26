#!/usr/bin/env python3
"""
PNET-GO Headless Appliance Template Optimizer
Safely heals legacy single-line template corruptions, folds multi-line
`qemu_options:` blocks cleanly with quote-aware CLI tokenization, strips
1,000 Hz USB tablet/VGA/-no-hpet noise, gates virtio-balloon-pci by guest
capability, adds +invtsc on x86 KVM `-cpu host`, and tunes vIOS/vIOS-L2 RAM.
"""

import os
import re
import sys

try:
    import yaml
except ImportError:
    yaml = None

TEMPLATE_ROOT = "/opt/unetlab/html/templates"
_LEGACY_MIDLINE_INJ_RE = re.compile(
    r" (?:-vga none -nographic -device virtio-balloon-pci|-vga none -nographic|-device virtio-balloon-pci)(?=[ \t]*\n[ \t]+)"
)
_QEMU_OPTS_BLK_RE = re.compile(
    r"^(qemu_options:[ \t]*)([^\n]*(?:\n[ \t]+[^\n]*)*)",
    re.MULTILINE,
)
_NO_BALLOON_TEMPLATES = {"asa", "asav", "pix", "vios", "viosl2", "nxosv9k"}
_KEEP_VGA_STD_TEMPLATES = {"bigip"}
_HEADLESS_MIGRATE_TEMPLATES = {"ise", "fmc7", "ftd7"}
_GRAPHICAL_TUNE_TEMPLATES = {"win", "win10", "win11", "winserver", "silverorch", "versadir", "cwificlient", "wificlient", "linux"}
_CPU_INJECT_TEMPLATES = {
    "ise", "fmc7", "ftd7", "asav", "nxosv9k", "bigip", "cpsg", "csr1000vng", "vsrxng",
    "fortinet", "paloalto", "xrv9k",
    "cat9kv", "cat9kvuadp", "cat9kvq200",
    "catmanager", "catcontrol", "catvalid",
    "silveredge", "silverorch",
    "c9800cl", "vwlc", "cvap", "cvapvw", "cwificlient", "wificlient", "wifiap", "wifista",
    "linux",
}
_CPU_UPGRADE_LEGACY_TEMPLATES = {"csr1000vng", "vsrxng", "bigip", "cpsg", "nxosv9k", "fortinet", "paloalto", "xrv9k"}
_WLC_WIFI_TEMPLATES = {
    "c9800cl", "vwlc", "cvap", "cvapvw",
    "cwificlient", "wificlient", "wifiap", "wifista",
}
_SDWAN_TEMPLATES = {
    "catmanager", "catcontrol", "catvalid", "catvedge",
    "vtmgmt", "vtsmart", "vtbond", "vtedge",
    "c8000v", "c8000vcm", "catc8k", "catc1k",
    "catalyst8000v", "csr8000v", "csr1000v", "csr1000vng", "isrv",
    "veloorch", "velogw", "veloedge",
    "versafvnf", "versaana", "versadir",
    "silveredge", "silverorch", "128t",
}
_VMXNET3_TO_VIRTIO_TEMPLATES = {
    "c8000v", "c8000vcm", "catc8k", "catc1k",
    "catalyst8000v", "csr8000v", "csr1000vng", "isrv", "c9800cl",
}
_E1000_TO_VIRTIO_TEMPLATES = {"vtedge", "catvedge", "128t"}


def _split_yaml_inline_comment(raw_val):
    """Split value and trailing unquoted # comment cleanly (YAML single & double quote rules)."""
    in_quote = None
    i = 0
    n = len(raw_val)
    while i < n:
        ch = raw_val[i]
        if in_quote == "'":
            if ch == "'":
                if i + 1 < n and raw_val[i + 1] == "'":
                    i += 2
                    continue
                in_quote = None
        elif in_quote == '"':
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_quote = None
        else:
            if ch in ('"', "'"):
                in_quote = ch
            elif ch == "#" and (i == 0 or raw_val[i - 1].isspace()):
                return raw_val[:i].rstrip(), " " + raw_val[i:]
        i += 1
    return raw_val.strip(), ""


def _fix_perms(path):
    if os.name != "nt" and os.geteuid() == 0:
        try:
            import grp, pwd
            uid = pwd.getpwnam("www-data").pw_uid
            gid = grp.getgrnam("www-data").gr_gid
            os.chown(path, uid, gid)
            os.chmod(path, 0o644)
        except Exception:
            pass


def _tokenize_cli_preserve_quotes(cmd_str):
    """Split CLI option string on unquoted whitespace, preserving internal quotes."""
    tokens = []
    cur = []
    in_quote = None
    i = 0
    n = len(cmd_str)
    while i < n:
        ch = cmd_str[i]
        if in_quote:
            cur.append(ch)
            if ch == "\\" and in_quote == '"' and i + 1 < n:
                i += 1
                cur.append(cmd_str[i])
            elif ch == in_quote:
                in_quote = None
        else:
            if ch in ('"', "'"):
                in_quote = ch
                cur.append(ch)
            elif ch.isspace():
                if cur:
                    tokens.append("".join(cur))
                    cur = []
            elif ch == "\\" and i + 1 < n and not cmd_str[i + 1].isspace():
                cur.append(ch)
                i += 1
                cur.append(cmd_str[i])
            else:
                cur.append(ch)
        i += 1
    if cur:
        tokens.append("".join(cur))
    return tokens


def _augment_cpu_val(cpu_val, is_x86, is_tcg, is_windows, tmpl_lc=""):
    """Append +invtsc (non-Windows) or Hyper-V enlightenments (Windows) to KVM CPU specs."""
    if not is_x86 or is_tcg:
        return cpu_val
    # Fix missing '+' prefix on pclmulqdq in stock vsrx30/vsrxng templates (Bug 44)
    cpu_val = re.sub(r"(?<=,)pclmulqdq(?=,|$)", "+pclmulqdq", cpu_val)
    cpu_lc = cpu_val.lower()
    if "help" in cpu_lc:
        return cpu_val
    if (
        tmpl_lc in _CPU_UPGRADE_LEGACY_TEMPLATES
        and not is_windows
        and (cpu_lc == "nehalem" or cpu_lc.startswith("nehalem,") or cpu_lc == "qemu64" or cpu_lc.startswith("qemu64,"))
    ):
        return "host,+invtsc,migratable=no"
    is_host = cpu_lc == "host" or cpu_lc.startswith("host,")
    if is_host and not is_windows and "+invtsc" not in cpu_lc and "invtsc=on" not in cpu_lc:
        extra = "+invtsc" if "migratable=" in cpu_lc else "+invtsc,migratable=no"
        cpu_val = f"{cpu_val},{extra}"
        cpu_lc = cpu_val.lower()
    if is_windows:
        if "hv_time" not in cpu_lc and "hv_relaxed" not in cpu_lc:
            cpu_val = f"{cpu_val},hv_relaxed,hv_spinlocks=0x1fff,hv_vapic,hv_time,hv_vpindex,hv_synic,hv_stimer,hv_reset,hv_runtime,hv_tlbflush,hv_ipi,hv_frequencies"
        else:
            for hvf in ("hv_reset", "hv_runtime", "hv_tlbflush", "hv_ipi", "hv_frequencies"):
                if hvf not in cpu_lc:
                    cpu_val = f"{cpu_val},{hvf}"
                    cpu_lc = cpu_val.lower()
    return cpu_val


def _rewrite_qemu_options(opts, tmpl_base, is_x86, full_text, is_graphical_keep=False):
    """Apply quote-safe optimization transforms to an unfolded qemu_options string."""
    tokens = _tokenize_cli_preserve_quotes(opts)
    tmpl_lc = tmpl_base.lower()
    is_tcg = any("accel=tcg" in t.lower() for t in tokens)
    is_windows = tmpl_lc.startswith("win")
    skip_balloon = (
        (not is_x86)
        or is_tcg
        or is_windows
        or (tmpl_lc in _NO_BALLOON_TEMPLATES)
        or any(tmpl_lc.startswith(p) for p in ("asa", "vios", "pix"))
    )

    cleaned = []
    seen_cpu = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        tok_lc = tok.lower()
        nxt = tokens[i + 1].lower() if i + 1 < len(tokens) else ""

        if not is_graphical_keep:
            if tok_lc == "-device" and nxt == "usb-tablet":
                i += 2
                continue
            if tok_lc == "-usbdevice" and nxt in ("tablet", "usb-tablet"):
                i += 2
                continue
            if tok_lc in ("-usb", "-device=usb-tablet", "-usbdevice=tablet", "-usbdevice=usb-tablet"):
                i += 1
                continue
            if tok_lc == "-vga" and nxt in ("std", "cirrus"):
                if tmpl_lc in _KEEP_VGA_STD_TEMPLATES:
                    cleaned.extend(["-vga", "std"])
                i += 2
                continue
            if tok_lc in ("-vga=std", "-vga=cirrus"):
                if tmpl_lc in _KEEP_VGA_STD_TEMPLATES:
                    cleaned.append("-vga=std")
                i += 1
                continue
            if tok_lc == "-vga" and nxt == "none" and tmpl_lc in _KEEP_VGA_STD_TEMPLATES:
                cleaned.extend(["-vga", "std"])
                i += 2
                continue
            if tok_lc == "-vga=none" and tmpl_lc in _KEEP_VGA_STD_TEMPLATES:
                cleaned.append("-vga=std")
                i += 1
                continue
        elif tmpl_lc in ("win", "winserver"):
            if tok_lc == "-vga" and nxt == "std":
                cleaned.extend(["-vga", "qxl"])
                i += 2
                continue
            if tok_lc == "-vga=std":
                cleaned.append("-vga=qxl")
                i += 1
                continue
            if tok_lc == "-device" and nxt == "qemu-xhci":
                i += 2
                continue
            if tok_lc == "-device" and nxt == "usb-tablet":
                cleaned.extend(["-usbdevice", "tablet"])
                i += 2
                continue
        if tmpl_lc == "cpsg":
            if tok_lc == "-rtc" and nxt.startswith("base=utc"):
                cleaned.extend(["-rtc", "base=2022-12-31"])
                i += 2
                continue
            if tok_lc.startswith("-rtc=base=utc"):
                cleaned.append("-rtc=base=2022-12-31")
                i += 1
                continue
        if tok_lc == "-realtime" and i + 1 < len(tokens) and tmpl_lc == "xrv9k":
            # Removed in QEMU 6+/10.x; skip legacy -realtime mlock=off on xrv9k
            i += 2
            continue
        if tok_lc.startswith("-realtime=") and tmpl_lc == "xrv9k":
            i += 1
            continue
        if tok_lc == "-no-hpet":
            i += 1
            continue
        if tok_lc == "--machine":
            tok = "-machine"
            tok_lc = "-machine"
        elif tok_lc.startswith("--machine="):
            tok = "-" + tok[2:]
            tok_lc = tok.lower()
        if tok_lc == "-machine" or tok == "-M":
            if i + 1 < len(tokens):
                mval = tokens[i + 1]
                if tmpl_lc in _HEADLESS_MIGRATE_TEMPLATES or tmpl_lc in ("asav", "bigip", "cpsg", "csr1000vng", "vsrxng", "fortinet", "paloalto", "xrv9k"):
                    mval = re.sub(r"(^|,|type=)pc-q35-[0-4]\.[0-9]+(?:\.[0-9]+)?(,|$)", r"\1q35\2", mval)
                    mval = re.sub(r"(^|,|type=)pc(?:-i440fx)?-[0-4]\.[0-9]+(?:\.[0-9]+)?(,|$)", r"\1pc\2", mval)
                if tmpl_lc == "cips" and "accel=" not in mval.lower() and not any(t.lower() == "-enable-kvm" for t in tokens):
                    mval = f"{mval},accel=kvm"
                mval = re.sub(r"(^|,)svm=(?:on|off)(,|$)", r"\1\2", mval, flags=re.IGNORECASE)
                mval = re.sub(r",,+", ",", mval).strip(",")
                if mval:
                    cleaned.extend([tok, mval])
                i += 2
                continue
        if tok_lc.startswith("-machine=") or tok.startswith("-M="):
            flag, mval = tok.split("=", 1)
            if tmpl_lc in _HEADLESS_MIGRATE_TEMPLATES or tmpl_lc in ("asav", "bigip", "cpsg", "csr1000vng", "vsrxng", "fortinet", "paloalto", "xrv9k"):
                mval = re.sub(r"(^|,|type=)pc-q35-[0-4]\.[0-9]+(?:\.[0-9]+)?(,|$)", r"\1q35\2", mval)
                mval = re.sub(r"(^|,|type=)pc(?:-i440fx)?-[0-4]\.[0-9]+(?:\.[0-9]+)?(,|$)", r"\1pc\2", mval)
            mval = re.sub(r"(^|,)svm=(?:on|off)(,|$)", r"\1\2", mval, flags=re.IGNORECASE)
            mval = re.sub(r",,+", ",", mval).strip(",")
            if mval:
                cleaned.append(f"{flag}={mval}")
            i += 1
            continue
        if tmpl_lc in _HEADLESS_MIGRATE_TEMPLATES or tmpl_lc == "asav":
            if tok_lc in ("-serial", "-display") and nxt in ("mon:stdio", "none"):
                i += 2
                continue
            if tok_lc in ("-serial=mon:stdio", "-serial=none", "-display=none"):
                i += 1
                continue
        if skip_balloon and tok_lc == "-device" and nxt.startswith("virtio-balloon"):
            i += 2
            continue
        if skip_balloon and tok_lc.startswith("-device=virtio-balloon"):
            i += 1
            continue
        if not skip_balloon and is_x86 and tok_lc == "-device" and re.match(r"^(?:driver=)?virtio-balloon(?:,.*)?$", nxt):
            fixed_b = re.sub(r"^(driver=)?virtio-balloon\b", r"\1virtio-balloon-pci", tokens[i + 1], flags=re.IGNORECASE)
            cleaned.extend([tok, fixed_b])
            i += 2
            continue
        if not skip_balloon and is_x86 and re.match(r"^-device=(?:driver=)?virtio-balloon(?:,.*)?$", tok_lc):
            fixed_b = re.sub(r"^(-device=(?:driver=)?)virtio-balloon\b", r"\1virtio-balloon-pci", tok, flags=re.IGNORECASE)
            cleaned.append(fixed_b)
            i += 1
            continue
        if tok_lc == "-cpu" and i + 1 < len(tokens):
            if seen_cpu:
                i += 2
                continue
            seen_cpu = True
            cleaned.extend([tok, _augment_cpu_val(tokens[i + 1], is_x86, is_tcg, is_windows, tmpl_lc)])
            i += 2
            continue
        if tok_lc.startswith("-cpu="):
            if seen_cpu:
                i += 1
                continue
            seen_cpu = True
            cpu_val = _augment_cpu_val(tok.split("=", 1)[1], is_x86, is_tcg, is_windows, tmpl_lc)
            cleaned.append(f"-cpu={cpu_val}")
            i += 1
            continue

        cleaned.append(tok)
        i += 1

    has_vga = any(t.lower() == "-vga" or t.lower().startswith("-vga=") for t in cleaned)
    has_nographic = any(t.lower() == "-nographic" for t in cleaned)
    has_balloon = any("virtio-balloon" in t.lower() for t in cleaned)
    has_cpu = any(t.lower() == "-cpu" or t.lower().startswith("-cpu=") for t in cleaned)

    if not is_graphical_keep:
        if not has_vga:
            cleaned.extend(["-vga", "std" if tmpl_lc in _KEEP_VGA_STD_TEMPLATES else "none"])
        if not has_nographic:
            cleaned.append("-nographic")
    if tmpl_lc == "cpsg" and not any(t.lower() == "-rtc" or t.lower().startswith("-rtc=") for t in cleaned):
        cleaned.extend(["-rtc", "base=2022-12-31"])
    if tmpl_lc == "xrv9k":
        serial_nulls = sum(
            1 for j in range(len(cleaned) - 1)
            if cleaned[j].lower() == "-serial" and cleaned[j + 1].lower() == "null"
        )
        while serial_nulls < 3:
            cleaned.extend(["-serial", "null"])
            serial_nulls += 1
    if (tmpl_lc in _CPU_INJECT_TEMPLATES) and is_x86 and not is_tcg and not has_cpu:
        cleaned.extend(["-cpu", "host,+invtsc,migratable=no"])
    if not skip_balloon and not has_balloon:
        cleaned.extend(["-device", "virtio-balloon-pci"])

    return " ".join(cleaned)


def _ensure_scalar_key(content, key, val, before_key="qemu_options"):
    """Insert or update a top-level YAML scalar key cleanly (quote- & backslash-safe)."""
    pat = re.compile(rf"^({re.escape(key)}:[ \t]*)([^\r\n]*)(\r?)$", re.MULTILINE)
    if pat.search(content):
        def _repl(m):
            _old_v, comment = _split_yaml_inline_comment(m.group(2))
            return f"{m.group(1)}{val}{comment}{m.group(3)}"
        return pat.sub(_repl, content, count=1)
    anchor = re.compile(rf"^({re.escape(before_key)}:)", re.MULTILINE)
    if anchor.search(content):
        return anchor.sub(lambda m: f"{key}: {val}\n{m.group(1)}", content, count=1)
    if re.search(r"\n\.\.\.\s*$", content):
        return re.sub(r"(\n\.\.\.\s*)$", lambda m: f"\n{key}: {val}{m.group(1)}", content, count=1)
    return content.rstrip("\n") + f"\n{key}: {val}\n"


def _set_xrv9k_eth_names(content):
    """Ensure AMD/Intel parity for XRv9k interface naming (Mgmt + 2 Internal use + Gi0/0/0/{0})."""
    if not re.search(r"^\s*eth_name:", content, re.MULTILINE):
        block = (
            "eth_name:\n"
            '  - "Mgmt0/0/CPU0/0"\n'
            '  - "Internal use"\n'
            '  - "Internal use"\n'
        )
        if re.search(r"^console:", content, re.MULTILINE):
            content = re.sub(r"^(console:)", block + r"\1", content, count=1, flags=re.MULTILINE)
        elif re.search(r"^qemu_options:", content, re.MULTILINE):
            content = re.sub(r"^(qemu_options:)", block + r"\1", content, count=1, flags=re.MULTILINE)
    if not re.search(r"^\s*eth_format:", content, re.MULTILINE):
        if re.search(r"^console:", content, re.MULTILINE):
            content = re.sub(r"^(console:)", 'eth_format: "Gi0/0/0/{0}"\n\\1', content, count=1, flags=re.MULTILINE)
        elif re.search(r"^qemu_options:", content, re.MULTILINE):
            content = re.sub(r"^(qemu_options:)", 'eth_format: "Gi0/0/0/{0}"\n\\1', content, count=1, flags=re.MULTILINE)
    return content


def _set_ftd7_eth_names(content):
    """Set explicit PCI-accurate FTDv 7 interface names (index 2 -> Gi0/0 Data1)."""
    desired_block = (
        "eth_name:\n"
        "- Mgmt0/0 (eth0)\n"
        "- Diagnostic0/0 (Unused)\n"
        "- Gi0/0 (Data1)\n"
        "- Gi0/1 (Data2)\n"
        "- Gi0/2 (Data3)\n"
        "- Gi0/3 (Data4)\n"
        "- Gi0/4 (Data5)\n"
        "- Gi0/5 (Data6)\n"
    )
    blk_re = re.compile(r"^eth_name:[ \t]*(?:\[[\s\S]*?\]|(?:\r?\n[ \t]*-[^\n]*)+)[ \t]*\r?\n?", re.MULTILINE)
    if blk_re.search(content):
        return blk_re.sub(lambda _m: desired_block, content, count=1)
    return re.sub(r"^(eth_format:)", lambda m: desired_block + m.group(1), content, count=1, flags=re.MULTILINE)


def optimize_template_file(file_path):
    try:
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()

        # Fix case-sensitive Linux icon mismatch (Router.png -> router.png, 31 templates incl. dynamips/iol)
        icon_fixed = re.sub(r"(?m)^([ \t]*icon:[ \t]*)Router\.png([ \t]*(?:#.*)?)$", r"\g<1>router.png\2", content)
        if not re.search(r"^\s*type:\s*[\"']?qemu[\"']?\s*(?:#.*)?$", content, re.IGNORECASE | re.MULTILINE):
            icon_fixed = icon_fixed.replace("\r\n", "\n")
            if icon_fixed != content.replace("\r\n", "\n"):
                tmp_path = f"{file_path}.tmp.{os.getpid()}"
                with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(icon_fixed)
                os.chmod(tmp_path, 0o644)
                os.replace(tmp_path, file_path)
                _fix_perms(file_path)
                return True
            return False

        tmpl_base = os.path.splitext(os.path.basename(file_path))[0]
        t_lc = tmpl_base.lower()

        is_serial_or_telnet = bool(re.search(r"^\s*console:\s*[\"']?(telnet|serial)[\"']?\s*(?:#.*)?$", content, re.IGNORECASE | re.MULTILINE))
        is_graphical = bool(re.search(r"^\s*console:\s*[\"']?(vnc|spice|rdp)[\"']?\s*(?:#.*)?$", content, re.IGNORECASE | re.MULTILINE))
        # Upstream ise/fmc7/ftd7 ship with console: vnc despite serial console support; migrate them to headless telnet.
        # Keep winserver/silverorch/versadir graphical (vnc) while tuning their default RAM, CPU flags, and QEMU version cleanly.
        # Fix macos*.yml bare `readonly` -> `readonly=on` and osx.yml `--machine` -> `-machine` before early graphical return.
        if t_lc in ("macos", "macos_simple_kvm"):
            icon_fixed = re.sub(r"(format=raw),readonly(,file=)", r"\1,readonly=on\2", icon_fixed)
        if not is_serial_or_telnet and t_lc == "osx" and "--machine" in icon_fixed:
            icon_fixed = re.sub(r"(?m)(^qemu_options:[ \t]*)--machine(?=[ =])", r"\1-machine", icon_fixed, count=1)
        if (is_graphical or not is_serial_or_telnet) and t_lc not in (_HEADLESS_MIGRATE_TEMPLATES | _GRAPHICAL_TUNE_TEMPLATES):
            icon_fixed = icon_fixed.replace("\r\n", "\n")
            if icon_fixed != content.replace("\r\n", "\n"):
                tmp_path = f"{file_path}.tmp.{os.getpid()}"
                with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(icon_fixed)
                os.chmod(tmp_path, 0o644)
                os.replace(tmp_path, file_path)
                _fix_perms(file_path)
                return True
            return False
        content = icon_fixed

        if yaml is not None:
            try:
                parsed = yaml.safe_load(content)
            except Exception:
                return False
            if not isinstance(parsed, dict) or not isinstance(parsed.get("qemu_options"), str):
                return False

        m_arch = re.search(r"^\s*qemu_arch:\s*[\"']?([^\"'#\s]+)", content, re.IGNORECASE | re.MULTILINE)
        is_x86 = True if not m_arch else (m_arch.group(1).lower() in ("x86_64", "i386", "x86"))
        new_content = content

        # Lean 512 MB default + explicit qemu_nic: e1000 & shutdown: 1 for vios/viosl2 (Bug 24)
        if t_lc in ("vios", "viosl2"):
            new_content = re.sub(r"^(ram:[ \t]*)1024([ \t]*(?:#.*)?)$", r"\g<1>512\2", new_content, count=1, flags=re.MULTILINE)
            new_content = _ensure_scalar_key(new_content, "qemu_nic", "e1000")
            new_content = _ensure_scalar_key(new_content, "shutdown", "1", before_key="qemu_arch")
            if t_lc == "viosl2" and not re.search(r"^\s*eth_format:", new_content, re.MULTILINE):
                # IOSvL2 allocates 4 GigabitEthernet interfaces per slot (Gi0/0-3, Gi1/0-3)
                if re.search(r"^ethernet:", new_content, re.MULTILINE):
                    new_content = re.sub(r"^(ethernet:[^\n]*\r?\n)", r'\g<1>eth_format: "Gi{0}/{0-3}"\n', new_content, count=1, flags=re.MULTILINE)
                else:
                    new_content = re.sub(r"^(qemu_options:)", 'eth_format: "Gi{0}/{0-3}"\n\\1', new_content, count=1, flags=re.MULTILINE)
        elif t_lc == "asav":
            new_content = _ensure_scalar_key(new_content, "shutdown", "1", before_key="qemu_arch")
        elif t_lc in ("cat9kv", "cat9kvuadp", "cat9kvq200"):
            new_content = re.sub(r"^(cpulimit:[ \t]*)1([ \t]*(?:#.*)?)$", r"\g<1>0\2", new_content, count=1, flags=re.MULTILINE)
            new_content = _ensure_scalar_key(new_content, "shutdown", "1", before_key="qemu_arch")
        elif t_lc == "bigip":
            # F5 BIG-IP 16.0.1 VE: keep lean 2048 MB / 1 vCPU (~514 MB RSS, ~1.95% CPU) + virtio-net-pci + -vga std
            new_content = re.sub(r"^(ram:[ \t]*)4096([ \t]*(?:#.*)?)$", r"\g<1>2048\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)2([ \t]*(?:#.*)?)$", r"\g<1>1\2", new_content, count=1, flags=re.MULTILINE)
            new_content = _ensure_scalar_key(new_content, "qemu_nic", "virtio-net-pci")
        elif t_lc == "cpsg":
            # Check Point R81.20 Security Gateway: addon cpsg.yml uses 4096 MB / 2 vCPU + -rtc base=2022-12-31 + virtio-net-pci
            new_content = re.sub(r"^(ram:[ \t]*)6144([ \t]*(?:#.*)?)$", r"\g<1>4096\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)4([ \t]*(?:#.*)?)$", r"\g<1>2\2", new_content, count=1, flags=re.MULTILINE)
            new_content = _ensure_scalar_key(new_content, "qemu_nic", "virtio-net-pci")
        elif t_lc == "vsrxng":
            new_content = _ensure_scalar_key(new_content, "qemu_nic", "virtio-net-pci")
            # Unthrottle cgroup quota (cpulimit=0) so 60s CPUQuota=150% doesn't double Junos boot time
            new_content = re.sub(r"^(cpulimit:[ \t]*)1([ \t]*(?:#.*)?)$", r"\g<1>0\2", new_content, count=1, flags=re.MULTILINE)
        elif t_lc == "csr1000vng":
            new_content = _ensure_scalar_key(new_content, "qemu_nic", "virtio-net-pci")
        elif t_lc == "nxosv9k":
            # NX-OSv 10.6.2.F triggers CRITICAL 92% memory alert at 5120 MB; 6144 MB / 8 default NICs / cpulimit=0 keeps headroom and fast boot
            new_content = re.sub(r"^(ram:[ \t]*)(?:10240|5120)([ \t]*(?:#.*)?)$", r"\g<1>6144\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(ethernet:[ \t]*)20([ \t]*(?:#.*)?)$", r"\g<1>8\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpulimit:[ \t]*)1([ \t]*(?:#.*)?)$", r"\g<1>0\2", new_content, count=1, flags=re.MULTILINE)
        elif t_lc == "paloalto":
            # Palo Alto PAN-OS 11.2.5: 6144 MB / 2 vCPU + virtio-net-pci boots faster (136.3s vs 139.8s 8192/4 e1000; sp3 HA 68-70s)
            new_content = re.sub(r"^(ram:[ \t]*)8192([ \t]*(?:#.*)?)$", r"\g<1>6144\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)4([ \t]*(?:#.*)?)$", r"\g<1>2\2", new_content, count=1, flags=re.MULTILINE)
            new_content = _ensure_scalar_key(new_content, "qemu_nic", "virtio-net-pci")
        elif t_lc == "xrv9k":
            # XRv9k 26.1.1 stalls below 20480 MB or under qemu64/Haswell; FPR keeps live RSS ~3.55 GB; align amd/ with intel/
            new_content = re.sub(r"^(ram:[ \t]*)16384([ \t]*(?:#.*)?)$", r"\g<1>20480\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpulimit:[ \t]*)1([ \t]*(?:#.*)?)$", r"\g<1>0\2", new_content, count=1, flags=re.MULTILINE)
            new_content = _set_xrv9k_eth_names(new_content)
        elif t_lc in ("c8000v", "catc8k", "catc1k"):
            new_content = re.sub(r"^(ram:[ \t]*)8192([ \t]*(?:#.*)?)$", r"\g<1>4096\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)4([ \t]*(?:#.*)?)$", r"\g<1>2\2", new_content, count=1, flags=re.MULTILINE)
        elif t_lc == "catalyst8000v":
            new_content = re.sub(r"^(cpu:[ \t]*)1([ \t]*(?:#.*)?)$", r"\g<1>2\2", new_content, count=1, flags=re.MULTILINE)
        elif t_lc == "catmanager":
            # Catalyst SD-WAN Manager (vManage 20.18+): 24576 MB / 4 vCPU saves 8 GB vs 32768 MB while
            # staying above the <16.0 GiB tier where StandaloneConfigFileGenerator caps Neo4j Metaspace/heap.
            # Unthrottle cgroup quota (cpulimit=0) so WildFly/Neo4j don't suffer 50%+ CPU steal during boot/UI.
            new_content = re.sub(r"^(ram:[ \t]*)(?:32768|16384)([ \t]*(?:#.*)?)$", r"\g<1>24576\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)(?:10|8)([ \t]*(?:#.*)?)$", r"\g<1>4\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpulimit:[ \t]*)1([ \t]*(?:#.*)?)$", r"\g<1>0\2", new_content, count=1, flags=re.MULTILINE)
        elif t_lc in ("catcontrol", "catvalid"):
            # Catalyst SD-WAN Controller/Validator (vSmart/vBond 20.18.2.1): 1024 MB / 1 vCPU settles at 5.1-5.9% idle CPU
            new_content = re.sub(r"^(ram:[ \t]*)(?:4096|2048)([ \t]*(?:#.*)?)$", r"\g<1>1024\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)2([ \t]*(?:#.*)?)$", r"\g<1>1\2", new_content, count=1, flags=re.MULTILINE)
        elif t_lc == "veloorch":
            new_content = re.sub(r"^(ram:[ \t]*)16384([ \t]*(?:#.*)?)$", r"\g<1>8192\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)4([ \t]*(?:#.*)?)$", r"\g<1>2\2", new_content, count=1, flags=re.MULTILINE)
        elif t_lc in ("velogw", "128t"):
            new_content = re.sub(r"^(ram:[ \t]*)8192([ \t]*(?:#.*)?)$", r"\g<1>4096\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)4([ \t]*(?:#.*)?)$", r"\g<1>2\2", new_content, count=1, flags=re.MULTILINE)
        elif t_lc in _HEADLESS_MIGRATE_TEMPLATES:
            if t_lc == "ise":
                new_content = re.sub(r"^(ram:[ \t]*)8192([ \t]*(?:#.*)?)$", r"\g<1>16384\2", new_content, count=1, flags=re.MULTILINE)
            elif t_lc == "fmc7":
                new_content = re.sub(r"^(ram:[ \t]*)(?:28762|16384)([ \t]*(?:#.*)?)$", r"\g<1>8192\2", new_content, count=1, flags=re.MULTILINE)
                new_content = re.sub(r"^(cpu:[ \t]*)4([ \t]*(?:#.*)?)$", r"\g<1>2\2", new_content, count=1, flags=re.MULTILINE)
                new_content = re.sub(r"^(cpulimit:[ \t]*)1([ \t]*(?:#.*)?)$", r"\g<1>0\2", new_content, count=1, flags=re.MULTILINE)
            elif t_lc == "ftd7":
                # Label slots 0..7 so index 2 clearly reflects FTDv GigabitEthernet0/0 (Bug 25).
                new_content = _set_ftd7_eth_names(new_content)
                new_content = re.sub(r"^(cpulimit:[ \t]*)1([ \t]*(?:#.*)?)$", r"\g<1>0\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(console:[ \t]*)[\"']?vnc[\"']?([ \t]*(?:#.*)?)$", r"\g<1>telnet\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^\s*qemu_version:[ \t]*[\"']?(?:2\.12\.0|4\.1\.0|5\.2\.0)[\"']?[ \t]*(?:#.*)?\r?\n", "", new_content, count=1, flags=re.MULTILINE)
            if not re.search(r"^\s*qemu_nic:", new_content, re.MULTILINE):
                new_content = re.sub(r"^(qemu_options:)", "qemu_nic: virtio-net-pci\n\\1", new_content, count=1, flags=re.MULTILINE)
        elif t_lc == "c9800cl":
            # Catalyst 9800-CL WLC: 4096 MB / 2 vCPU saves 4 GB per controller (12 GB across 3-WLC HA)
            # while cpulimit=0 prevents cgroup throttling during IOS-XE wireless webUI/capwapd bring-up.
            new_content = re.sub(r"^(ram:[ \t]*)8192([ \t]*(?:#.*)?)$", r"\g<1>4096\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)4([ \t]*(?:#.*)?)$", r"\g<1>2\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpulimit:[ \t]*)1([ \t]*(?:#.*)?)$", r"\g<1>0\2", new_content, count=1, flags=re.MULTILINE)
            new_content = _ensure_scalar_key(new_content, "shutdown", "1", before_key="qemu_arch")
        elif t_lc in ("cvap", "cvapvw"):
            # Cisco Virtual AP: 1536 MB / 1 vCPU (~435 MB live RSS; keep 1 vCPU to avoid TCP downlink stalls).
            # cvapvw-6.0-flexdynamic bundles e1000 only in initrd, so its qemu_nic stays e1000.
            new_content = re.sub(r"^(ram:[ \t]*)2048([ \t]*(?:#.*)?)$", r"\g<1>1536\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)2([ \t]*(?:#.*)?)$", r"\g<1>1\2", new_content, count=1, flags=re.MULTILINE)
        elif t_lc in ("cwificlient", "wificlient"):
            # Graphical WiFi test endpoints (~1.1 GB live RSS): 2048 MB / 1 vCPU saves 1 GB each.
            new_content = re.sub(r"^(ram:[ \t]*)3072([ \t]*(?:#.*)?)$", r"\g<1>2048\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)2([ \t]*(?:#.*)?)$", r"\g<1>1\2", new_content, count=1, flags=re.MULTILINE)
        elif t_lc == "winserver":
            new_content = re.sub(r"^(ram:[ \t]*)8192([ \t]*(?:#.*)?)$", r"\g<1>4096\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^\s*qemu_version:[ \t]*[\"']?4\.1\.0[\"']?[ \t]*(?:#.*)?\r?\n", "", new_content, count=1, flags=re.MULTILINE)
        elif t_lc in ("win", "win10"):
            new_content = re.sub(r"^(ram:[ \t]*)(?:3072|4096)([ \t]*(?:#.*)?)$", r"\g<1>2048\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^(cpu:[ \t]*)[14]([ \t]*(?:#.*)?)$", r"\g<1>2\2", new_content, count=1, flags=re.MULTILINE)
            new_content = re.sub(r"^\s*qemu_version:[ \t]*[\"']?(?:2\.12\.0|4\.1\.0|5\.2\.0)[\"']?[ \t]*(?:#.*)?\r?\n", "", new_content, count=1, flags=re.MULTILINE)
        elif t_lc == "win11":
            new_content = re.sub(r"^\s*qemu_version:[ \t]*[\"']?(?:2\.12\.0|4\.1\.0|5\.2\.0)[\"']?[ \t]*(?:#.*)?\r?\n", "", new_content, count=1, flags=re.MULTILINE)
        elif t_lc == "linux":
            new_content = re.sub(r"^(ram:[ \t]*)4096([ \t]*(?:#.*)?)$", r"\g<1>2048\2", new_content, count=1, flags=re.MULTILINE)

        if t_lc in (_SDWAN_TEMPLATES | _WLC_WIFI_TEMPLATES | {"cat9kv", "cat9kvuadp", "cat9kvq200", "viosl2", "vios", "linux", "bigip", "cpsg", "vsrxng"}):
            new_content = re.sub(r"^\s*qemu_version:[ \t]*[\"']?(?:2\.4\.0|2\.12\.0|3\.1\.0|4\.1\.0|5\.2\.0)[\"']?[ \t]*(?:#.*)?\r?\n", "", new_content, count=1, flags=re.MULTILINE)
        if t_lc in _VMXNET3_TO_VIRTIO_TEMPLATES:
            new_content = re.sub(r"^(qemu_nic:[ \t]*)[\"']?vmxnet3[\"']?([ \t]*(?:#.*)?)$", r"\g<1>virtio-net-pci\2", new_content, count=1, flags=re.MULTILINE)
        if t_lc in _E1000_TO_VIRTIO_TEMPLATES:
            new_content = re.sub(r"^(qemu_nic:[ \t]*)[\"']?e1000[\"']?([ \t]*(?:#.*)?)$", r"\g<1>virtio-net-pci\2", new_content, count=1, flags=re.MULTILINE)

        is_graphical_keep = is_graphical and (t_lc in _GRAPHICAL_TUNE_TEMPLATES)
        m = _QEMU_OPTS_BLK_RE.search(new_content)
        if m:
            prefix = m.group(1)
            raw_block = m.group(2)
            # First strip legacy single-line mid-token injections, YAML block-scalar indicators (>-, |-),
            # and full-line indented comments so unfolding never comments out subsequent CLI flags.
            healed_block = _LEGACY_MIDLINE_INJ_RE.sub("", raw_block)
            healed_block = re.sub(r"^[>|][-+]?(?:[ \t]*#[^\n]*)?[ \t]*\r?\n", "", healed_block)
            healed_block = re.sub(r"(?m)^[ \t]+#[^\r\n]*\r?\n?", "", healed_block)
            unfolded = re.sub(r"[ \t]*\r?\n[ \t]+", " ", healed_block).strip()
            val_part, comment_part = _split_yaml_inline_comment(unfolded)

            quote_char = ""
            opts = val_part
            if len(val_part) >= 2 and (
                (val_part.startswith('"') and val_part.endswith('"'))
                or (val_part.startswith("'") and val_part.endswith("'"))
            ):
                quote_char = val_part[0]
                opts = val_part[1:-1].strip()

            new_opts = _rewrite_qemu_options(opts, tmpl_base, is_x86, new_content, is_graphical_keep=is_graphical_keep)
            if quote_char:
                replacement_blk = f"{prefix}{quote_char}{new_opts}{quote_char}{comment_part}"
            else:
                replacement_blk = f"{prefix}{new_opts}{comment_part}"

            new_content = new_content[:m.start()] + replacement_blk + new_content[m.end():]

        new_content = new_content.replace("\r\n", "\n")
        if new_content == content.replace("\r\n", "\n"):
            return False

        if yaml is not None:
            re_parsed = yaml.safe_load(new_content)
            if not isinstance(re_parsed, dict) or not isinstance(re_parsed.get("qemu_options"), str):
                print(f"[!] Refusing invalid YAML write on {file_path}", file=sys.stderr)
                return False

        tmp_path = f"{file_path}.tmp.{os.getpid()}"
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(new_content)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, file_path)
        _fix_perms(file_path)
        return True
    except Exception as e:
        print(f"[!] Warning on {file_path}: {e}")
    return False


def _replace_device_field_value(content, field_name, old_vals_set, new_val):
    """Update `value:` inside a top-level device/*.yml field block cleanly in O(N) time."""
    lines = content.splitlines(keepends=True)
    in_block = False
    hdr_re = re.compile(rf"^{re.escape(field_name)}:[ \t]*(?:\r?\n|$)")
    val_re = re.compile(r"^([ \t]+value:[ \t]*)(.*?)([ \t]*(?:#.*)?\r?\n?)$")
    top_re = re.compile(r"^[A-Za-z0-9_.-]+[ \t]*:")
    for idx, ln in enumerate(lines):
        if hdr_re.match(ln):
            in_block = True
            continue
        if in_block:
            if top_re.match(ln) or ln.startswith("..."):
                break
            m = val_re.match(ln)
            if m:
                if m.group(2).strip() in old_vals_set:
                    lines[idx] = f"{m.group(1)}{new_val}{m.group(3)}"
                break
    return "".join(lines)


def optimize_device_templates(template_root=TEMPLATE_ROOT):
    """Harden device/*.yml form defaults (Bug 19 docker mtu/console_2nd, Bug 24 vios first_nic)."""
    dev_dir = os.path.join(template_root, "device")
    if not os.path.isdir(dev_dir):
        return 0
    changed_n = 0
    targets = {
        "docker.yml": [
            ("mtu", {"9000"}, "1500"),
            ("console_2nd", {"rdp", "'rdp'", '"rdp"'}, "telnet"),
        ],
        "vios.yml": [
            ("first_nic", {"''", '""', ""}, "e1000"),
        ],
    }
    for fname, edits in targets.items():
        fp = os.path.join(dev_dir, fname)
        if not os.path.isfile(fp):
            continue
        try:
            raw = open(fp, "r", encoding="utf-8", errors="ignore").read()
            updated = raw
            for field_name, old_vals_set, new_val in edits:
                updated = _replace_device_field_value(updated, field_name, old_vals_set, new_val)
            if fname == "vios.yml":
                # Fix stock trailing comma `width: 6,` (parsed as string '6,' instead of int 6)
                updated = re.sub(r"(?m)^([ \t]*width:[ \t]*)6,([ \t]*)$", r"\g<1>6\2", updated)
            updated = updated.replace("\r\n", "\n")
            if updated == raw.replace("\r\n", "\n"):
                continue
            if yaml is not None and not isinstance(yaml.safe_load(updated), dict):
                print(f"[!] Refusing invalid YAML write on {fp}", file=sys.stderr)
                continue
            tmp_path = f"{fp}.tmp.{os.getpid()}"
            with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(updated)
            os.chmod(tmp_path, 0o644)
            os.replace(tmp_path, fp)
            _fix_perms(fp)
            changed_n += 1
        except Exception as e:
            print(f"[!] Warning on device template {fp}: {e}")
    return changed_n


def optimize_misc_templates(template_root=TEMPLATE_ROOT):
    """Optimize non-QEMU templates (iol/i86bi_linux/iol2 ram 1024->512, netdevops.yml ram 4096->2048)."""
    changed_n = 0
    rules = {
        "iol.yml": (r"^(ram:[ \t]*)1024([ \t]*(?:#.*)?)$", r"\g<1>512\2"),
        "i86bi_linux.yml": (r"^(ram:[ \t]*)1024([ \t]*(?:#.*)?)$", r"\g<1>512\2"),
        "iol2.yml": (r"^(ram:[ \t]*)1024([ \t]*(?:#.*)?)$", r"\g<1>512\2"),
        "netdevops.yml": (r"^(ram:[ \t]*)4096([ \t]*(?:#.*)?)$", r"\g<1>2048\2"),
    }
    for arch_dir in ("intel", "amd"):
        adir = os.path.join(template_root, arch_dir)
        if not os.path.isdir(adir):
            continue
        for fname, (pat, repl) in rules.items():
            fp = os.path.join(adir, fname)
            if not os.path.isfile(fp):
                continue
            try:
                raw = open(fp, "r", encoding="utf-8", errors="ignore").read()
                updated = re.sub(pat, repl, raw, count=1, flags=re.MULTILINE).replace("\r\n", "\n")
                if updated == raw.replace("\r\n", "\n"):
                    continue
                if yaml is not None and not isinstance(yaml.safe_load(updated), dict):
                    print(f"[!] Refusing invalid YAML write on {fp}", file=sys.stderr)
                    continue
                tmp_path = f"{fp}.tmp.{os.getpid()}"
                with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(updated)
                os.chmod(tmp_path, 0o644)
                os.replace(tmp_path, fp)
                _fix_perms(fp)
                changed_n += 1
            except Exception as e:
                print(f"[!] Warning on misc template {fp}: {e}")
    return changed_n


def main():
    if not os.path.isdir(TEMPLATE_ROOT):
        print(f"[*] Template directory {TEMPLATE_ROOT} not found. Skipping template optimization.")
        return 0

    count = 0
    for root, _, files in os.walk(TEMPLATE_ROOT):
        for fname in files:
            if fname.endswith((".yml", ".yaml")):
                full_p = os.path.join(root, fname)
                if optimize_template_file(full_p):
                    count += 1

    count += optimize_device_templates(TEMPLATE_ROOT)
    count += optimize_misc_templates(TEMPLATE_ROOT)
    print(f"[+] Optimized {count} appliance and device templates cleanly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
