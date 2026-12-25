#!/usr/bin/env python3
"""iol-cmd.py <port> <cmd1;cmd2;...>  — drive an IOL console over telnet.
Hardened by Azam Personal Lab Patches:
  - Validates port range (1..65535) and sys.argv bounds
  - Strips Telnet IAC negotiation bytes cleanly without telnetlib (Py3.14 safe)
  - Inspects only the latest drain() chunk for --More-- (eliminates 25-space pump)
  - Handles mid-session OSError/EOF gracefully and always closes socket
"""
import socket
import sys
import time

IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240


def _parse_cmds(raw):
    # Support escaped semicolon \; while splitting unescaped ;
    placeholder = "\x00SC\x00"
    parts = raw.replace(r"\;", placeholder).split(";")
    return [p.replace(placeholder, ";").strip() for p in parts if p.strip()]


def _strip_and_reply_iac(sock, data, state):
    """Consume Telnet IAC sequences and reply DONT/WONT to option requests."""
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        b = data[i]
        mode = state.get("mode", 0)
        if mode == 0:
            if b == IAC:
                state["mode"] = 1
            else:
                out.append(b)
        elif mode == 1:
            if b == IAC:
                out.append(IAC)
                state["mode"] = 0
            elif b in (WILL, WONT, DO, DONT):
                state["cmd"] = b
                state["mode"] = 2
            elif b == SB:
                state["mode"] = 3
            else:
                state["mode"] = 0
        elif mode == 2:
            opt = b
            cmd = state.get("cmd")
            try:
                if cmd == WILL:
                    sock.sendall(bytes([IAC, DONT, opt]))
                elif cmd == DO:
                    sock.sendall(bytes([IAC, WONT, opt]))
            except OSError:
                pass
            state["mode"] = 0
        elif mode == 3:
            if b == IAC:
                state["mode"] = 4
        elif mode == 4:
            if b == SE:
                state["mode"] = 0
            elif b != IAC:
                state["mode"] = 3
        i += 1
    return bytes(out)


def drain(sock, iac_state, initial_timeout=0.5):
    buf = b""
    sock.settimeout(initial_timeout)
    while True:
        try:
            chunk = sock.recv(65535)
            if not chunk:
                break
            buf += _strip_and_reply_iac(sock, chunk, iac_state)
            sock.settimeout(0.2)
        except socket.timeout:
            break
    return buf


def send(sock, iac_state, line, wait=0.8):
    sock.sendall(line.encode("utf-8", errors="replace") + b"\r\n")
    time.sleep(wait)
    return drain(sock, iac_state, initial_timeout=0.5)


def main():
    if len(sys.argv) < 3:
        print(f"Usage: {sys.argv[0]} <port> <cmd1;cmd2;...>")
        print("Example: iol-cmd.py 30001 'show ip int brief;show version'")
        return 1

    try:
        port = int(sys.argv[1])
        if not (1 <= port <= 65535):
            raise ValueError("out of range")
    except ValueError:
        print(f"ERROR: Invalid TCP port '{sys.argv[1]}' (expected 1..65535)", file=sys.stderr)
        return 1

    cmds = _parse_cmds(sys.argv[2])
    if not cmds:
        print("ERROR: No valid commands supplied.", file=sys.stderr)
        return 1

    try:
        s = socket.create_connection(("127.0.0.1", port), timeout=10)
        s.settimeout(0.5)
    except OSError as e:
        print(f"ERROR: Failed to connect to 127.0.0.1:{port} - {e}", file=sys.stderr)
        return 2

    iac_state = {"mode": 0}
    total_out = b""
    rc = 0
    try:
        # Wake console cleanly
        s.sendall(b"\r\n")
        time.sleep(0.8)
        drain(s, iac_state, initial_timeout=0.5)
        s.sendall(b"\r\n")
        time.sleep(0.4)
        drain(s, iac_state, initial_timeout=0.4)

        slow_prefixes = ("show", "sh ", "sho ", "ping", "traceroute", "tr ", "wr", "copy")
        for c in cmds:
            wait = 2.0 if c.lower().startswith(slow_prefixes) else 0.8
            chunk = send(s, iac_state, c, wait)
            cmd_out = chunk

            # Inspect ONLY the latest chunk for --More-- to avoid infinite space pumping
            pages = 0
            while b"--More--" in chunk and pages < 120:
                s.sendall(b" ")
                time.sleep(0.35)
                chunk = drain(s, iac_state, initial_timeout=0.4)
                if not chunk:
                    break
                cmd_out += chunk
                pages += 1
            if b"--More--" in chunk:
                try:
                    s.sendall(b"q")
                    time.sleep(0.2)
                    cmd_out += drain(s, iac_state, initial_timeout=0.3)
                except OSError:
                    pass

            total_out += cmd_out
    except OSError as e:
        print(f"ERROR: Console I/O failed on port {port}: {e}", file=sys.stderr)
        rc = 3
    finally:
        try:
            s.close()
        except Exception:
            pass

    if total_out:
        print(total_out.decode("utf-8", errors="replace"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
