#!/usr/bin/env python3
"""
Shared IOSv (vios) Startup/Running Config Normalizer & Console Provisioning Helpers
Maintained in Azam/Patches/ for PNETLab 8.4.6.

Cisco IOSv (vios) asymmetrically omits `no shutdown` from `show running-config` /
`more system:running-config` for active Ethernet interfaces, yet cold-boots every
physical Ethernet port in `shutdown` state after a Wipe. These helpers normalize
exported/startup IOSv configs idempotently and eliminate duplication across
sanitize-labs.py, createdosdisk.sh, config_vios.py, and config_viosl2.py.
"""

import os
import re
import sys
import tempfile
import time

# Matches physical Ethernet interfaces (excludes subinterfaces like Gi0/1.10,
# Loopback, Tunnel, Port-channel, Null, Vlan).
_PHYS_ETH_IFACE_RE = re.compile(
    r"^([ \t]*)interface\s+((?:Gigabit|Fast|TenGigabit|TwoGigabit|FiveGigabit|"
    r"TwentyFiveGigE|FortyGigabit|HundredGigE)(?:Ethernet)?[0-9/]+|Ethernet[0-9/]+)\s*$",
    re.IGNORECASE,
)
_SUBIF_PARENT_RE = re.compile(
    r"^\s*interface\s+((?:Gigabit|Fast|TenGigabit|TwoGigabit|FiveGigabit|"
    r"TwentyFiveGigE|FortyGigabit|HundredGigE)(?:Ethernet)?[0-9/]+|Ethernet[0-9/]+)\.\S+",
    re.IGNORECASE,
)
_BANNER_START_RE = re.compile(r"^\s*banner\s+\S+\s+(\S)", re.IGNORECASE)
_TOP_LEVEL_EXIT_RE = re.compile(
    r"^(?:!|end|version\s|hostname\s|service\s|no\s+service\s|boot-|enable\s|"
    r"aaa\s|no\s+aaa\s|ip\s+(?:cef|domain|http|route|forward-protocol|nat|access-list|"
    r"prefix-list|as-path|community-list|extcommunity-list|sla|dhcp|ssh|scp|tftp)|"
    r"no\s+ip\s+(?:cef|domain|http|icmp)|ipv6\s+(?:unicast-routing|cef|route|ioam)|"
    r"no\s+ipv6|router\s|route-map\s|control-plane|line\s|banner\s|crypto\s|vrf\s|"
    r"interface\s|redundancy|multilink|mmi\s|policy-map\s|class-map\s|access-list\s|"
    r"snmp-server\s|logging\s|ntp\s|username\s|no\s+scheduler)",
    re.IGNORECASE,
)
_EVAL_BANNER_RE = re.compile(
    r"^banner \w+ \^C\n.*?\^C\n", re.DOTALL | re.MULTILINE
)


def _looks_like_nxos(cfg_text):
    """Return True if config looks like NX-OS accidentally stored on a vios node."""
    head = "\n".join(cfg_text.splitlines()[:40])
    return bool(
        re.search(r"(?im)^(?:vdc\s+|feature\s+|version\s+\d+\.\d+\(\d+\)\s*Bios:)", head)
    )


def _find_subif_parents(lines):
    parents = set()
    in_banner = None
    for ln in lines:
        if in_banner is not None:
            if in_banner in ln or (in_banner == "^C" and ("\x03" in ln or "^c" in ln.lower())):
                in_banner = None
            continue
        bm = _BANNER_START_RE.match(ln)
        if bm:
            delim = bm.group(1)
            # One-line banner has delimiter twice; ^C ends on CTRL-C or literal ^C/^c
            is_ctrlc = delim == "^" and ln[bm.start(1):bm.start(1) + 2].lower() == "^c"
            tail = ln[bm.start(1) + (2 if is_ctrlc else 1):]
            marker = "^C" if is_ctrlc else delim
            if marker not in tail and not (is_ctrlc and ("\x03" in tail or "^c" in tail.lower())):
                in_banner = marker
            continue
        m = _SUBIF_PARENT_RE.match(ln)
        if m:
            parents.add(m.group(1).lower())
    return parents


def _normalize_stanza_lines(stanza_lines, iface_name, subif_parents):
    """Ensure physical Ethernet stanza has `no shutdown` unless explicitly shut
    or it is an unconfigured blank `no ip address`-only stub with no subifs."""
    body = stanza_lines[1:]
    stripped = [ln.strip() for ln in body if ln.strip()]
    low = {ln.lower() for ln in stripped}
    if "shutdown" in low or "no shutdown" in low:
        return stanza_lines, False
    if any(ln.startswith("switchport") for ln in low):
        return stanza_lines, False

    is_blank_stub = (not stripped) or all(ln == "no ip address" for ln in stripped)
    if is_blank_stub and iface_name.lower() not in subif_parents:
        return stanza_lines, False

    indent = " "
    for ln in body:
        m_ind = re.match(r"^([ \t]+)\S", ln)
        if m_ind:
            indent = m_ind.group(1)
            break

    out = list(stanza_lines)
    insert_at = len(out)
    while insert_at > 1 and not out[insert_at - 1].strip():
        insert_at -= 1
    out.insert(insert_at, f"{indent}no shutdown")
    return out, True


def ensure_vios_no_shutdown(cfg_text):
    """Insert `no shutdown` into active IOSv physical Ethernet stanzas that omit it.

    Returns the (possibly updated) config string cleanly preserving line endings.
    """
    if not cfg_text or _looks_like_nxos(cfg_text):
        return cfg_text

    had_crlf = "\r\n" in cfg_text and "\n" in cfg_text
    norm = cfg_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = norm.split("\n")
    trailing_nl = norm.endswith("\n")
    if trailing_nl:
        lines = lines[:-1]

    subif_parents = _find_subif_parents(lines)
    out = []
    changed = False
    i = 0
    in_banner = None

    while i < len(lines):
        ln = lines[i]
        if in_banner is not None:
            out.append(ln)
            if in_banner in ln or (in_banner == "^C" and ("\x03" in ln or "^c" in ln.lower())):
                in_banner = None
            i += 1
            continue

        bm = _BANNER_START_RE.match(ln)
        if bm:
            delim = bm.group(1)
            is_ctrlc = delim == "^" and ln[bm.start(1):bm.start(1) + 2].lower() == "^c"
            tail = ln[bm.start(1) + (2 if is_ctrlc else 1):]
            marker = "^C" if is_ctrlc else delim
            out.append(ln)
            if marker not in tail and not (is_ctrlc and ("\x03" in tail or "^c" in tail.lower())):
                in_banner = marker
            i += 1
            continue

        pm = _PHYS_ETH_IFACE_RE.match(ln)
        if not pm:
            out.append(ln)
            i += 1
            continue

        iface_name = pm.group(2)
        stanza = [ln]
        j = i + 1
        while j < len(lines):
            nxt = lines[j]
            ns = nxt.strip()
            if ns == "!" or re.match(r"^\s*interface\s+", nxt, re.IGNORECASE):
                break
            if nxt and not nxt[0].isspace() and _TOP_LEVEL_EXIT_RE.match(nxt):
                break
            stanza.append(nxt)
            j += 1

        new_stanza, st_changed = _normalize_stanza_lines(stanza, iface_name, subif_parents)
        if st_changed:
            changed = True
        out.extend(new_stanza)
        i = j

    if not changed:
        return cfg_text

    res = "\n".join(out) + ("\n" if trailing_nl else "")
    return res.replace("\n", "\r\n") if had_crlf else res


def normalize_config_file(path):
    """Normalize an IOSv config file in place atomically. Returns True if modified."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        orig = fh.read()
    updated = ensure_vios_no_shutdown(orig)
    if updated == orig:
        return False
    mode = os.stat(path).st_mode & 0o777
    cdir = os.path.dirname(os.path.abspath(path))
    fd, tmp_path = tempfile.mkstemp(prefix=".vios_norm.", dir=cdir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as out_f:
            out_f.write(updated)
        os.chmod(tmp_path, mode or 0o644)
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    return True


def strip_eval_banners(cfg_text):
    """Remove default Cisco IOSv/IOSvL2 evaluation banners from config text."""
    return _EVAL_BANNER_RE.sub(
        lambda m: (
            ""
            if re.search(
                r"strictly limited to use for evaluation|IOSv - Cisco Systems Confidential",
                m.group(0),
            )
            else m.group(0)
        ),
        cfg_text,
    )


def extract_hostname(cfg_text):
    """Extract configured hostname from IOS startup/running config text."""
    for line in cfg_text.splitlines():
        s = line.strip()
        if s.lower().startswith("hostname ") and len(s.split()) >= 2:
            return s.split()[1]
    return None


def expected_up_phys_eth(cfg_text):
    """Return list of physical Ethernet interface names configured as no shutdown."""
    norm = ensure_vios_no_shutdown(cfg_text).replace("\r\n", "\n")
    lines = norm.split("\n")
    result = []
    i = 0
    while i < len(lines):
        pm = _PHYS_ETH_IFACE_RE.match(lines[i])
        if not pm:
            i += 1
            continue
        iface = pm.group(2)
        j = i + 1
        has_noshut = False
        while j < len(lines):
            ns = lines[j].strip()
            if ns == "!" or re.match(r"^\s*interface\s+", lines[j], re.IGNORECASE):
                break
            if lines[j] and not lines[j][0].isspace() and _TOP_LEVEL_EXIT_RE.match(lines[j]):
                break
            if ns.lower() == "no shutdown":
                has_noshut = True
            j += 1
        if has_noshut:
            result.append(iface)
        i = j
    return result


def _drain_console(handler):
    """Drain queued prompt bytes before issuing verification queries."""
    while True:
        try:
            handler.read_nonblocking(size=4096, timeout=0.2)
        except Exception:
            break
    handler.buffer = "" if isinstance(handler.buffer, str) else b""
    if hasattr(handler, "_before"):
        handler._before = handler.buffer_type()


def _save_and_verify_nvram(handler, tgt_host, expctimeout, longtimeout):
    """Persist running-config to NVRAM non-interactively via `write memory` and verify
    `show startup-config` contains the target hostname before allowing `.configured`."""
    for attempt in range(2):
        time.sleep(0.4)
        _drain_console(handler)
        handler.send("\r")
        try:
            handler.expect("#", timeout=expctimeout)
        except Exception:
            pass
        _drain_console(handler)

        handler.send("write memory\r")
        try:
            j = handler.expect(
                [
                    r"\[OK\]",
                    r"Overwrite the previous NVRAM",
                    r"\[confirm\]",
                    r"Destination filename",
                    r"\[startup-config\]",
                ],
                timeout=longtimeout,
            )
            if j in (1, 2, 3, 4):
                handler.send("\r")
                handler.expect(r"\[OK\]", timeout=longtimeout)
        except Exception:
            if attempt == 0:
                continue
            print("ERROR: `write memory` did not complete with [OK].")
            return False

        # Wait for IOSv post-save GRUB/NVRAM flush and return to privileged prompt
        try:
            handler.expect("#", timeout=longtimeout)
        except Exception:
            pass
        time.sleep(1.5)
        _drain_console(handler)

        if not tgt_host:
            return True

        handler.send("show startup-config | include ^hostname \r")
        try:
            handler.expect("#", timeout=expctimeout)
            out = (
                handler.before.decode(errors="replace")
                if isinstance(handler.before, bytes)
                else str(handler.before)
            ).replace("\r", "")
            if re.search(rf"(?m)^hostname\s+{re.escape(tgt_host)}\s*$", out):
                return True
        except Exception:
            pass

    print(f"ERROR: startup-config verification failed for hostname {tgt_host!r}.")
    return False


def _send_clean_lines_conf_t(handler, lines, expctimeout, longtimeout, tgt_host=None):
    handler.send("configure terminal\r")
    try:
        handler.expect(r"\(config", timeout=longtimeout)
    except Exception:
        print("ERROR: failed entering configure terminal during fallback put.")
        return False

    handler.send("no logging console\r")
    try:
        handler.expect(r"\(config", timeout=expctimeout)
    except Exception:
        pass

    # Filter banner blocks (case-insensitive ^C/^c, \x03, or arbitrary delimiter) before CLI paste
    skip_banner_delim = None
    for idx, line in enumerate(lines):
        st = line.strip()
        if skip_banner_delim is not None:
            if skip_banner_delim == "^C":
                if "^c" in line.lower() or "\x03" in line:
                    skip_banner_delim = None
            elif skip_banner_delim in line:
                skip_banner_delim = None
            continue
        bm = _BANNER_START_RE.match(st)
        if bm:
            delim = bm.group(1)
            is_ctrlc = delim == "^" and st[bm.start(1):bm.start(1) + 2].lower() == "^c"
            tail = st[bm.start(1) + (2 if is_ctrlc else 1):]
            if is_ctrlc:
                if "^c" not in tail.lower() and "\x03" not in tail:
                    skip_banner_delim = "^C"
            elif delim not in tail:
                skip_banner_delim = delim
            continue
        handler.send(f"{line}\r")
        time.sleep(0.02)
        if idx % 16 == 15:
            try:
                handler.read_nonblocking(size=4096, timeout=0.02)
            except Exception:
                pass

    handler.send("logging console\r")
    time.sleep(0.1)
    handler.send("end\r")
    try:
        handler.expect("#", timeout=longtimeout)
    except Exception:
        print("ERROR: failed returning to # after fallback config push.")
        return False

    return _save_and_verify_nvram(handler, tgt_host, expctimeout, longtimeout)


def verify_and_fallback_config_put(
    handler,
    filename,
    node_login_fn,
    expctimeout=10,
    longtimeout=30,
    timeout=60,
    normalize_vios=False,
):
    """Wait for IOSv/IOSvL2 CVAC completion, verify active hostname & Ethernet state,
    apply minimal console repairs (or full config push if CVAC was bypassed), and
    explicitly save & verify NVRAM before returning True."""
    try:
        idx = handler.expect(
            ["CVAC-4-CONFIG_DONE", "PLATFORM-5-SIGNATURE_VERIFIED", "Would you like to enter the"],
            timeout,
        )
        if idx == 1:
            # Give CVAC a short window to finish applying flash2:/ios_config.txt after signature verification
            try:
                handler.expect(
                    ["CVAC-4-CONFIG_DONE", "Would you like to enter the"],
                    min(15, max(5, timeout // 4)),
                )
            except Exception:
                pass
    except Exception:
        return False

    if not filename or not os.path.isfile(filename):
        return True
    try:
        with open(filename, "r", encoding="utf-8", errors="replace") as fh:
            cfg_text = fh.read()
    except Exception:
        return False

    if normalize_vios:
        cfg_text = ensure_vios_no_shutdown(cfg_text)

    clean_lines = []
    for line in cfg_text.splitlines():
        st = line.strip()
        if not st or st == "!":
            continue
        if st.lower() in ("end", "enable", "configure terminal", "conf t", "write memory", "wr"):
            continue
        clean_lines.append(line.rstrip("\r\n"))
    if not clean_lines:
        return True

    time.sleep(0.5)
    if node_login_fn(handler) is not True:
        return False

    _drain_console(handler)
    handler.send("terminal length 0\r")
    try:
        handler.expect("#", timeout=expctimeout)
    except Exception:
        pass

    tgt_host = extract_hostname(cfg_text)
    if tgt_host:
        _drain_console(handler)
        handler.send("show running-config | include ^hostname \r")
        try:
            handler.expect("#", timeout=expctimeout)
            out = (
                handler.before.decode(errors="replace")
                if isinstance(handler.before, bytes)
                else str(handler.before)
            ).replace("\r", "")
            if re.search(rf"(?m)^hostname\s+{re.escape(tgt_host)}\s*$", out):
                if not normalize_vios:
                    return _save_and_verify_nvram(handler, tgt_host, expctimeout, longtimeout)
                need_up = expected_up_phys_eth(cfg_text)
                if not need_up:
                    return _save_and_verify_nvram(handler, tgt_host, expctimeout, longtimeout)
                _drain_console(handler)
                handler.send("show ip interface brief\r")
                handler.expect("#", timeout=expctimeout)
                sh_out = (
                    handler.before.decode(errors="replace")
                    if isinstance(handler.before, bytes)
                    else str(handler.before)
                ).replace("\r", "")
                admin_down = {
                    ln.split()[0].lower()
                    for ln in sh_out.splitlines()
                    if "administratively down" in ln.lower() and ln.split()
                }
                to_unshut = [ifc for ifc in need_up if ifc.lower() in admin_down]
                if not to_unshut:
                    return _save_and_verify_nvram(handler, tgt_host, expctimeout, longtimeout)
                repair_lines = []
                for ifc in to_unshut:
                    repair_lines.append(f"interface {ifc}")
                    repair_lines.append(" no shutdown")
                return _send_clean_lines_conf_t(
                    handler, repair_lines, expctimeout, longtimeout, tgt_host=tgt_host
                )
        except Exception:
            pass

    return _send_clean_lines_conf_t(
        handler, clean_lines, expctimeout, longtimeout, tgt_host=tgt_host
    )


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip())
        print("Usage: python3 vios_config_normalizer.py <config-file> [...]")
        sys.exit(0)
    rc = 0
    for arg in sys.argv[1:]:
        if os.path.isfile(arg):
            normalize_config_file(arg)
        else:
            print(f"File not found: {arg}", file=sys.stderr)
            rc = 1
    sys.exit(rc)
