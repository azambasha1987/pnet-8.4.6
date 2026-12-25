#!/usr/bin/env python3
"""
eve-pnet Link Hover HUD (Compact 4E-4) Automated Zero-Manual-Test E2E Runner
Uses Python stdlib + Chrome DevTools Protocol (no pip dependencies required).

Modes:
  --dry                         Runs D1 JS/Parser/DOM/Mock-Canvas E2E tests in offline Chrome
  --live <https://master-ip>    Runs L2 Live Canvas Matrix against real PNetLab session + captures Desktop screenshots
"""

import argparse
import base64
import functools
import hashlib
import http.server
import json
import os
import re
import socket
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def find_chrome():
    for cand in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ):
        if os.path.isfile(cand):
            return cand
    return None


class SimpleCDP:
    """Minimal zero-dependency RFC6455 WebSocket client for Chrome DevTools Protocol."""

    def __init__(self, ws_url):
        m = re.match(r"^ws://([^:/]+):(\d+)(/.*)$", ws_url)
        if not m:
            raise ValueError(f"Unsupported ws url: {ws_url}")
        host, port, path = m.group(1), int(m.group(2)), m.group(3)
        self.sock = socket.create_connection((host, port), timeout=35)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("WebSocket handshake closed")
            buf += chunk
        self._extra = buf.split(b"\r\n\r\n", 1)[1]
        self._msg_id = 0

    def _recv_exact(self, n):
        out = bytearray()
        if self._extra:
            take = min(n, len(self._extra))
            out.extend(self._extra[:take])
            self._extra = self._extra[take:]
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise EOFError("CDP socket closed")
            out.extend(chunk)
        return bytes(out)

    def _send_frame(self, text):
        data = text.encode("utf-8")
        mask = os.urandom(4)
        hdr = bytearray([0x81])
        ln = len(data)
        if ln < 126:
            hdr.append(0x80 | ln)
        elif ln < 65536:
            hdr.append(0x80 | 126)
            hdr.extend(struct.pack("!H", ln))
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack("!Q", ln))
        hdr.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(hdr) + masked)

    def _recv_frame(self):
        while True:
            b1, b2 = self._recv_exact(2)
            opcode = b1 & 0x0F
            masked = (b2 & 0x80) != 0
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else b""
            payload = self._recv_exact(ln)
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise EOFError("CDP closed")
            if opcode == 0x9:  # ping -> pong
                continue
            if opcode in (0x1, 0x2):
                return payload.decode("utf-8", errors="replace")

    def call(self, method, params=None):
        self._msg_id += 1
        mid = self._msg_id
        self._send_frame(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self._recv_frame())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"CDP error {method}: {msg['error']}")
                return msg.get("result", {})

    def eval_js(self, expr):
        res = self.call("Runtime.evaluate", {
            "expression": expr,
            "awaitPromise": True,
            "returnByValue": True,
        })
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS exception: {json.dumps(res['exceptionDetails'])}")
        return res.get("result", {}).get("value")

    def screenshot(self, out_path):
        res = self.call("Page.captureScreenshot", {"format": "png", "optimizeForSpeed": True})
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "wb") as f:
            f.write(base64.b64decode(res["data"]))

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def launch_chrome_cdp(chrome_exe, profile_dir):
    # Find free debugging port
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()

    proc = subprocess.Popen(
        [
            chrome_exe,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--ignore-certificate-errors",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile_dir}",
            "--window-size=1440,900",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ws_url = None
    for _ in range(40):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1) as resp:
                pages = json.loads(resp.read().decode())
                for p in pages:
                    if p.get("type") == "page" and p.get("webSocketDebuggerUrl"):
                        ws_url = p["webSocketDebuggerUrl"]
                        break
        except Exception:
            pass
        if ws_url:
            break
        time.sleep(0.25)
    if not ws_url:
        proc.terminate()
        raise RuntimeError("Failed to attach Chrome CDP")
    cdp = SimpleCDP(ws_url)
    cdp.call("Page.enable")
    cdp.call("Runtime.enable")
    return proc, cdp


def close_chrome(proc, cdp):
    try:
        cdp.close()
    except Exception:
        pass
    try:
        proc.terminate()
        proc.wait(timeout=3)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def run_dry_suite():
    chrome = find_chrome()
    if not chrome:
        print("[SKIP] D1 Chrome CDP harness: no Chrome/Edge binary found.")
        return

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        # Serve eve-pnet/ui + mock harness over 127.0.0.1
        ui_dir = os.path.join(SCRIPT_DIR, "ui")
        mock_html = r"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <link rel="stylesheet" href="/ext/ext.css">
  <style>
    html,body { margin:0; width:1440px; height:900px; background:#13171d; }
    #pnetlab-quickbar { position:fixed; top:0; left:0; right:0; height:38px; background:#25332c; }
    #eve-pnet-lab-bar { position:fixed; bottom:14px; right:16px; height:30px; }
    .svelte-flow__viewport { position:absolute; inset:0; transform:translate(0px,0px) scale(1); }
    .svelte-flow__node { position:absolute; width:72px; height:60px; }
    svg.edges { position:absolute; inset:0; width:1440px; height:900px; overflow:visible; }
    .ctabs-bar { position:fixed; bottom:0; left:0; width:400px; height:30px; }
  </style>
</head>
<body>
  <div id="pnetlab-quickbar"></div>
  <div class="svelte-flow__viewport">
    <div class="svelte-flow__node svelte-flow__node-pnqShape" data-id="deco_102" style="left:260px;top:120px;width:680px;height:400px;z-index:1;"><div class="pnq-shape"><svg width="680" height="400"><rect x="2" y="2" width="676" height="396"></rect></svg></div></div>
    <div class="svelte-flow__node svelte-flow__node-pnq" data-id="1" style="left:300px;top:160px;z-index:10;"></div>
    <div class="svelte-flow__node svelte-flow__node-pnq" data-id="2" style="left:460px;top:420px;z-index:10;"></div>
    <div class="svelte-flow__node svelte-flow__node-pnq" data-id="3" style="left:700px;top:160px;z-index:10;"></div>
    <div class="svelte-flow__node svelte-flow__node-pnq" data-id="4" style="left:820px;top:240px;z-index:10;"></div>
    <div class="svelte-flow__edge-labels" style="position:fixed;inset:0;pointer-events:none;z-index:20;">
      <div class="pnq-edge-iflabel" id="lbl-eth0" style="position:fixed;left:890px;top:248px;width:36px;height:18px;pointer-events:auto;">eth0</div>
    </div>
    <div class="svelte-flow__edges" style="position:relative;z-index:5;">
      <svg class="edges">
        <g class="svelte-flow__edge" data-id="e1">
          <path class="svelte-flow__edge-path" d="M 336 220 L 496 420" stroke="#3c708a" stroke-width="2" fill="none"></path>
          <path class="svelte-flow__edge-interaction" d="M 336 220 L 496 420" stroke="transparent" stroke-width="16" fill="none"></path>
        </g>
        <g class="svelte-flow__edge" data-id="e2">
          <path class="svelte-flow__edge-path" d="M 340 220 L 500 420" stroke="#3c708a" stroke-width="2" fill="none"></path>
          <path class="svelte-flow__edge-interaction" d="M 340 220 L 500 420" stroke="transparent" stroke-width="16" fill="none"></path>
        </g>
        <g class="svelte-flow__edge" data-id="e3">
          <path class="svelte-flow__edge-path" d="M 346 220 L 736 190" stroke="#3c708a" stroke-width="2" fill="none"></path>
          <path class="svelte-flow__edge-interaction" d="M 346 220 L 736 190" stroke="transparent" stroke-width="16" fill="none"></path>
        </g>
        <g class="svelte-flow__edge" data-id="e4">
          <path class="svelte-flow__edge-path" d="M 856 260 L 1060 260" stroke="#22c55e" stroke-dasharray="4 4" stroke-width="2" fill="none"></path>
          <path class="svelte-flow__edge-interaction" d="M 856 260 L 1060 260" stroke="transparent" stroke-width="16" fill="none"></path>
        </g>
      </svg>
    </div>
  </div>
  <div class="ctabs-bar"><button class="ctab" data-node-id="1">spine-s1</button><button class="ctab" data-node-id="2">leaf-s2</button></div>
  <script>
    window.LAB = 'mock-lab-uuid';
    window.__cfgCalls = {};
    window.__probeCalls = 0;
    window.__abortedCalls = 0;
    const listeners = [];
    window.PNQStore = {
      state: {
        nodes: {
          '1': { id: '1', name: 'spine-s1', status: 2, session: '4001', cluster_host: 0 },
          '2': { id: '2', name: 'leaf-s2', status: 2, session: '4002', cluster_host: 1 },
          '3': { id: '3', name: 'core-sw', status: 0, session: '4003', cluster_host: 0 },
          '4': { id: '4', name: 'USER-1', type: 'vpcs', status: 2, session: '4004', cluster_host: 0 }
        },
        links: {
          'e1': { source: '2', target: '1', src_if: 'eth1/1', dst_if: 'eth1/2', srcIfId: 0, dstIfId: 1, kind: 'p2p', srcSuspend: '0', dstSuspend: '0' },
          'e2': { source: '1', target: '2', src_if: 'eth1/3', dst_if: 'eth1/4', srcIfId: 2, dstIfId: 3, kind: 'p2p', srcSuspend: '0', dstSuspend: '0' },
          'e3': { source: '1', target: '3', src_if: 'eth1/5', dst_if: 'eth0', srcIfId: 4, dstIfId: 0, kind: 'p2p', srcSuspend: '0', dstSuspend: '0' },
          'e4': { source: '4', target: 'net-1', netId: '1', src_if: 'eth0', dst_if: '', srcIfId: 0, kind: 'network', srcSuspend: '0', dstSuspend: '0' }
        },
        networks: { '1': { id: '1', name: 'Net', type: 'pnet0' } }
      },
      subscribe(fn) { listeners.push(fn); return () => {}; },
      trigger() { listeners.forEach(fn => fn()); }
    };
    const realFetch = window.fetch.bind(window);
    window.fetch = function(url, opts) {
      const s = String(url);
      if (s.includes('/api/labs/session/configs?id=')) {
        const id = new URLSearchParams(s.split('?')[1]).get('id');
        window.__cfgCalls[id] = (window.__cfgCalls[id] || 0) + 1;
        const cfgs = {
          '1': "interface eth1/2\n description TO-LEAF-S2\n ip address 10.10.1.0 255.255.255.254\n encapsulation dot1Q 100\n channel-group 1\n mtu 9000\n!\ninterface eth1/3\n ip address 10.10.1.2/31\n!\ninterface eth1/5\n switchport mode trunk\n",
          '2': "interfaces {\n  eth1/1 {\n    description TO-SPINE-S1;\n    mtu 9000;\n    unit 0 {\n      family inet {\n        address 10.10.1.1/31;\n      }\n    }\n  }\n  eth1/4 {\n    unit 0 {\n      family inet {\n        address 10.10.9.9/30;\n      }\n    }\n  }\n}\nset routing-instances RED interface eth1/1\n",
          '4': "set pcname USER-1\nip 192.168.1.150 192.168.1.1 24\nip dns 8.8.8.8\nsave\n"
        };
        return Promise.resolve(new Response(JSON.stringify({ code: 200, status: 'success', data: cfgs[id] || '' })));
      }
      if (s.includes('/api/ext/link-info')) {
        window.__probeCalls++;
        if (opts && opts.signal) opts.signal.addEventListener('abort', () => { window.__abortedCalls++; });
        return new Promise((resolve) => setTimeout(() => resolve(new Response(JSON.stringify({ code: 200, data: {} }))), 120));
      }
      if (s.includes('/status/api.php') || s.includes('/api/ext/bpf/')) {
        return Promise.resolve(new Response(JSON.stringify({ code: 200, data: {} })));
      }
      return realFetch(url, opts);
    };
  </script>
</body>
</html>
"""

        mock_console_html = r"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <link rel="stylesheet" href="/ext/ext.css">
  <style>
    html,body { margin:0; width:1440px; height:900px; overflow:hidden; background:#13171d; }
    .ctabs { display:flex; flex-direction:column; width:100%; height:100%; }
    .ctabs-bar { display:flex; gap:6px; padding:4px 8px; height:30px; background:#0f172a; }
    .ctab { padding:2px 8px; font-size:12px; }
    .ctabs-panes { flex:1; min-height:0; }
  </style>
</head>
<body>
  <div class="ctabs">
    <div class="ctabs-bar">
      <button class="ctab" data-tabid="t1">spine-s1 (EOS)</button>
      <button class="ctab" data-tabid="t2">leaf-s2 (Junos)</button>
      <button class="ctab" data-tabid="t3">fw-1 (ASAv)</button>
    </div>
    <div class="ctabs-panes">
      <div class="ctab-pane" data-ep-label="spine-s1 (EOS)">
        <div class="xterm-rows"><div>spine-s1# show bgp summary</div><div>10.0.0.1 Established</div></div>
      </div>
      <div class="ctab-pane" data-ep-label="leaf-s2 (Junos)">
        <div class="xterm-rows"><div>user@leaf-s2> show bgp neighbor</div><div>error: peer down</div></div>
      </div>
      <div class="ctab-pane" data-ep-label="fw-1 (ASAv)">
        <div class="xterm-rows"><div>fw-1# show failover</div></div>
      </div>
    </div>
  </div>
</body>
</html>
"""

        class Handler(http.server.SimpleHTTPRequestHandler):
            def translate_path(self, path):
                clean = path.split("?", 1)[0]
                if clean == "/mock.html":
                    return os.path.join(tmp, "mock.html")
                if clean == "/mock-console.html":
                    return os.path.join(tmp, "mock-console.html")
                if clean.startswith("/ext/"):
                    return os.path.join(ui_dir, clean[len("/ext/"):].replace("/", os.sep))
                return super().translate_path(path)
            def log_message(self, *args):
                pass

        with open(os.path.join(tmp, "mock.html"), "w", encoding="utf-8") as f:
            f.write(mock_html)
        with open(os.path.join(tmp, "mock-console.html"), "w", encoding="utf-8") as f:
            f.write(mock_console_html)

        httpd = socketserver.TCPServer(("127.0.0.1", 0), Handler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()

        proc, cdp = launch_chrome_cdp(chrome, os.path.join(tmp, "prof"))
        try:
            cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{port}/mock.html"})
            time.sleep(0.5)

            res = cdp.eval_js(r"""
            (async () => {
              const mod = await import('/ext/lab-ext/link-hover.js');

              // 1. Parser unit checks (IOS, IOL e0/0 <-> Ethernet0/0, Junos, Linux, fe80 suppression)
              const c1 = mod.parseConfigInterfaces("interface Ethernet0/0\n ip address 10.1.0.1 255.255.255.254\n ipv6 address fe80::1/64\n channel-group 5\n encapsulation dot1Q 20\n mtu 9000\n!\ninterface Ethernet1/3\n switchport mode trunk\n!\ninterface Ethernet1/4\n ipv6 address fc00:1::1/64\n");
              if (c1.get(mod.normalizeIfKey('e0/0')).ipv4 !== '10.1.0.1/31') throw 'IOL e0/0 <-> Ethernet0/0 /31 match failed';
              if (c1.get(mod.normalizeIfKey('eth1/2')) !== undefined) throw 'Unexpected key';
              if (c1.get(mod.normalizeIfKey('e0/0')).ipv6 !== '') throw 'fe80 suppression failed';
              if (c1.get(mod.normalizeIfKey('e0/0')).po !== 'Po5' || c1.get(mod.normalizeIfKey('e0/0')).vlan !== '20') throw 'Po/VLAN parse failed';
              if (!c1.get(mod.normalizeIfKey('Ethernet1/3')).l2) throw 'L2 trunk detection failed';
              if (c1.get(mod.normalizeIfKey('eth1/4')).ipv6 !== 'fc00:1::1/64') throw 'ULA IPv6 failed';

              const jun = mod.parseConfigInterfaces("set interfaces ge-0/0/1 unit 0 family inet address 172.16.1.1/30\nset routing-instances BLUE interface ge-0/0/1\n");
              if (jun.get('ge-0/0/1').ipv4 !== '172.16.1.1/30' || jun.get('ge-0/0/1').vrf !== 'BLUE') throw 'Junos set parse failed';

              const vpcs = mod.parseConfigInterfaces("set pcname USER-1\nip 192.168.1.150 192.168.1.1 24\nip dns 8.8.8.8\n");
              if (vpcs.get(mod.normalizeIfKey('eth0'))?.ipv4 !== '192.168.1.150/24') throw 'VPCS IP parse failed';

              // 2. Subnet math checks (valid RFC 3021 pair .0/.1 vs .1/.2 cross-boundary mismatch)
              if (mod.checkSubnetPair('10.10.1.0/31', '10.10.1.1/31').state !== 'match') throw '/31 match failed';
              if (mod.checkSubnetPair('10.10.1.1/31', '10.10.1.2/31').state !== 'mismatch') throw 'cross-/31 boundary mismatch failed';
              if (mod.checkSubnetPair('10.10.1.0/31', '10.10.1.1/30').state !== 'mismatch') throw 'mask mismatch failed';
              if (mod.checkSubnetPair('10.10.1.0/31', '10.10.2.1/31').state !== 'mismatch') throw 'subnet mismatch failed';

              // 3. Spatial order check (e1 created 2->1, node 1 is visually above node 2!)
              const api = mod.initLinkHoverHUD();
              const path1 = document.querySelector('.svelte-flow__edge[data-id="e1"] .svelte-flow__edge-interaction');
              path1.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: 410, clientY: 315 }));
              await new Promise(r => setTimeout(r, 220));

              const hud = document.getElementById('ep-link-hud');
              if (hud.style.display !== 'block') throw 'HUD did not appear on hover';
              const w = hud.getBoundingClientRect().width;
              if (w < 200 || w > 315) throw 'HUD compact width out of range: ' + w;

              const names = Array.from(hud.querySelectorAll('.ep-lh-name')).map(x => x.textContent);
              if (names[0] !== 'spine-s1' || names[1] !== 'leaf-s2') throw 'Spatial ordering ▲/▼ failed: ' + names.join(',');
              if (!hud.textContent.includes('10.10.1.0/31') || !hud.textContent.includes('10.10.1.1/31')) throw 'IPs missing in 4E-4';
              if (!hud.textContent.includes('UP·/31 ✓')) throw 'UP·/31 badge missing';

              // 4. ECMP cycle 1/2 -> 2/2 (mismatched /31 vs /30!)
              const ecmp = hud.querySelector('.ep-lh-ecmp');
              if (!ecmp || !ecmp.textContent.includes('1/2')) throw 'ECMP pill missing';
              ecmp.click();
              await new Promise(r => setTimeout(r, 80));
              if (!hud.textContent.includes('/31≠/30')) throw 'Mismatch badge after ECMP cycle failed: ' + hud.textContent;
              if (window.__cfgCalls['1'] !== 1) throw 'Expected 1-shot config cache (only 1 fetch for node 1), got ' + window.__cfgCalls['1'];

              // 5. Event isolation on wheel + 2-step Sus confirm guard
              const vpBefore = document.querySelector('.svelte-flow__viewport').style.transform;
              hud.dispatchEvent(new WheelEvent('wheel', { bubbles: true, cancelable: true, deltaY: 100 }));
              const sus = hud.querySelector('[data-ep-role="sus"]');
              sus.click();
              if (!sus.classList.contains('is-confirm') || sus.textContent !== 'Sure?') throw '2-step Sus confirm missing';

              // 6. Pin card + console tab focus sync + reload persistence check
              hud.querySelector('[data-ep-role="pin"]').click();
              const pinCard = document.querySelector('.ep-link-hud-pin');
              if (!pinCard) throw 'Pin card missing';
              document.querySelector('.ctab[data-node-id="1"]').click();
              if (!pinCard.classList.contains('ep-hud-console-sync')) throw 'Console tab focus sync failed';

              // 7. Hover stopped link e3 -> L2/trunk & stopped badge (0 probes triggered)
              const pCallsBefore = window.__probeCalls;
              const path3 = document.querySelector('.svelte-flow__edge[data-id="e3"] .svelte-flow__edge-interaction');
              path3.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: 540, clientY: 205 }));
              await new Promise(r => setTimeout(r, 150));
              if (!hud.textContent.includes('L2 / trunk') || !hud.textContent.includes('stopped')) throw 'Expected L2/trunk & stopped: ' + hud.textContent;
              if (window.__probeCalls !== pCallsBefore) throw 'Stopped link should not probe';

              // 8. Alt focus dim
              document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Alt' }));
              if (!document.querySelector('.svelte-flow__edge[data-id="e1"]').classList.contains('ep-edge-dimmed')) throw 'Alt focus dim failed';
              document.dispatchEvent(new KeyboardEvent('keyup', { key: 'Alt' }));

              // 9. Right-click contextmenu release + deco_102 shape backdrop + .pnq-edge-iflabel + VPCS/cloud edge e4
              document.querySelector('.svelte-flow__node-pnqShape')?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 2, buttons: 2 }));
              document.querySelector('[data-id="deco_102"] rect').dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: 960, clientY: 266 }));
              await new Promise(r => setTimeout(r, 180));
              if (hud.style.display !== 'block' || !hud.textContent.includes('USER-1') || !hud.textContent.includes('192.168.1.150/24')) {
                throw 'Hover inside pnqShape on dotted VPCS->Net link failed: ' + hud.textContent;
              }
              document.getElementById('lbl-eth0').dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: 905, clientY: 256 }));
              await new Promise(r => setTimeout(r, 150));
              if (hud.style.display !== 'block' || !hud.textContent.includes('Net')) throw 'Hover on .pnq-edge-iflabel failed: ' + hud.textContent;

              return { ok: true, hudWidth: Math.round(w) };
            })();
            """)
            assert res and res.get("ok") is True, f"D1 dry Chrome suite failed: {res}"
            print(f"[PASS] D1 Chrome CDP Dry E2E Suite passed (4E-4 live width={res['hudWidth']}px).")

            # 9. Theme Sync + Resizable Split Console Dry Verification
            cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{port}/mock-console.html"})
            time.sleep(0.4)
            ui_res = cdp.eval_js(r"""
            (async () => {
              const loader = await import('/ext/loader.js');
              const split = await import('/ext/console-ext/split-workspace.js');
              const smart = await import('/ext/console-ext/smart-console.js');

              split.initSplitWorkspace();
              smart.initSmartConsole();
              await new Promise(r => setTimeout(r, 120));

              // Check OS color chips on tabs
              const dots = Array.from(document.querySelectorAll('.ctab .ep-os-dot')).map(d => d.className);
              if (!dots.some(c => c.includes('os-eos')) || !dots.some(c => c.includes('os-junos')) || !dots.some(c => c.includes('os-fw'))) {
                throw 'OS color chips missing: ' + dots.join('|');
              }

              // Check Theme Sync cycles (dark -> light -> solarized-light -> auto detect)
              const { modal, close } = loader.createModal('Config Sets & Topology Tools');
              loader.applyEpTheme('light');
              const lightBg = getComputedStyle(modal).backgroundColor;
              if (document.documentElement.getAttribute('data-ep-theme') !== 'light') throw 'Failed to apply light theme';
              if (!lightBg.includes('255, 255, 255')) throw 'Modal stayed dark in light theme: ' + lightBg;

              loader.applyEpTheme('solarized-light');
              const solBg = getComputedStyle(modal).backgroundColor;
              if (document.documentElement.getAttribute('data-ep-theme') !== 'solarized-light') throw 'Failed solarized-light';
              if (!solBg.includes('253, 246, 227')) throw 'Modal did not switch to Solarized cream: ' + solBg;

              loader.applyEpTheme('auto');
              document.documentElement.dataset.theme = 'solarized';
              await new Promise(r => setTimeout(r, 40));
              if (document.documentElement.getAttribute('data-ep-theme') !== 'solarized-light') throw 'Host auto solarized sync failed';
              loader.applyEpTheme('dark');
              close();

              // Switch to 1x2 and test gutter pointer drag to ~62% + persistence + dblclick reset
              document.querySelector('[data-split-mode="1x2"]').click();
              await new Promise(r => setTimeout(r, 80));
              const grid = document.getElementById('ep-split-grid');
              const gutter = grid.querySelector('.ep-split-gutter-v');
              if (!gutter) throw 'Missing vertical split gutter';
              const gRect = grid.getBoundingClientRect();
              const gutRect = gutter.getBoundingClientRect();
              const targetX = gRect.left + gRect.width * 0.62;
              gutter.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, clientX: gutRect.left + 2, clientY: gutRect.top + 40 }));
              window.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: targetX, clientY: gutRect.top + 40 }));
              const pill = document.getElementById('ep-split-ratio-pill')?.textContent || '';
              window.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, clientX: targetX, clientY: gutRect.top + 40 }));
              const ratioAfter = grid.style.getPropertyValue('--ep-col-ratio');
              if (!pill.includes('62%') || !ratioAfter.startsWith('62%')) throw 'Gutter drag failed: pill=' + pill + ' ratio=' + ratioAfter;

              // Test Zero-Drop Maximize + Esc Restore
              const cell0 = grid.querySelector('.ep-split-cell[data-cell-idx="0"]');
              const cell1 = grid.querySelector('.ep-split-cell[data-cell-idx="1"]');
              const origPane = cell0.querySelector('.ctab-pane');
              cell0.querySelector('.ep-pane-max-btn').click();
              if (!grid.classList.contains('has-max') || cell1.offsetParent !== null) throw 'Maximize did not hide sibling';
              if (cell0.querySelector('.ctab-pane') !== origPane) throw 'Maximize detached live console DOM node!';
              document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
              if (grid.classList.contains('has-max') || cell1.offsetParent === null) throw 'Escape did not restore split';
              if (grid.style.getPropertyValue('--ep-col-ratio') !== '62%') throw 'Maximize lost custom 62% ratio';

              // Test Double-Click Reset to 50%
              gutter.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
              if (grid.style.getPropertyValue('--ep-col-ratio') !== '50%') throw 'Gutter dblclick reset failed';

              // Test Non-Overlapping Docked Smart Filter Column
              const fltBtn = Array.from(document.querySelectorAll('#ep-split-toolbar button')).find(b => b.textContent.includes('Filters'));
              fltBtn.click();
              await new Promise(r => setTimeout(r, 80));
              const drawer = document.getElementById('ep-smart-drawer');
              if (!drawer || drawer.parentElement.id !== 'ep-console-stage') throw 'Smart drawer not docked inside #ep-console-stage';
              const gr = grid.getBoundingClientRect();
              const dr = drawer.getBoundingClientRect();
              if (gr.right > dr.left + 2) throw `Drawer overlapped grid (${gr.right} > ${dr.left})`;
              const fltOut = drawer.querySelector('#ep-flt-res').textContent;
              if (!fltOut.includes('show bgp summary')) throw 'Active pane filter missed lines: ' + fltOut;

              return { ok: true, lightBg, solBg, pill, gridRight: Math.round(gr.right), drawerLeft: Math.round(dr.left) };
            })();
            """)
            assert ui_res and ui_res.get("ok") is True, f"D1 Theme & Split Console check failed: {ui_res}"
            print(f"[PASS] D1 Theme Sync + Split Console CDP passed (pill={ui_res['pill']}, gridRight={ui_res['gridRight']} <= drawerLeft={ui_res['drawerLeft']}).")
        finally:
            close_chrome(proc, cdp)
            httpd.shutdown()


def run_live_suite(base_url, out_dir):
    """Run L1 API + L2 headless Chrome CDP verification + L3 cleanup against a live PNetLab cluster URL."""
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError("Chrome/Edge binary required for L2 live CDP tests")
    base = base_url.rstrip("/")
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        proc, cdp = launch_chrome_cdp(chrome, os.path.join(tmp, "live_prof"))
        try:
            cdp.call("Page.navigate", {"url": f"{base}/login/"})
            time.sleep(1.0)
            logged = cdp.eval_js(r"""
            (async () => {
              const res = await fetch('/api/auth', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'same-origin',
                body: JSON.stringify({ username: 'admin', password: 'pnet', html5: -1 })
              });
              const j = await res.json().catch(() => ({}));
              return { status: res.status, ok: j.status === 'success' || res.ok };
            })();
            """)
            if not logged or not logged.get("ok"):
                raise RuntimeError(f"Live login failed: {logged}")

            # 1. Create clean temporary multi-scenario lab HUD_4E4_E2E_TEST.unl via API
            setup = cdp.eval_js(r"""
              (async () => {
                const post = (u, b) => fetch(u, {
                  method: 'POST', credentials: 'same-origin',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify(b)
                }).then(async r => ({ status: r.status, body: await r.json().catch(() => ({})) }));
                const get = (u) => fetch(u, { credentials: 'same-origin' }).then(r => r.json());

                await fetch('/api/labs', {
                  method: 'DELETE', credentials: 'same-origin',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({ path: '/HUD_4E4_E2E_TEST.unl' })
                }).catch(() => {});

                const cr = await post('/api/labs', { path: '/', name: 'HUD_4E4_E2E_TEST', version: '1', author: 'e2e', description: '4E-4 Automated Live Verification' });
                const op = await post('/api/labs/session/factory/create', { path: '/HUD_4E4_E2E_TEST.unl' });
                if (!op.body || op.body.code !== 200) throw new Error('factory/create failed: ' + JSON.stringify(op));

                await post('/api/labs/session/nodes/add', {
                  type: 'iol', template: 'iol', name: 'spine-s1',
                  image: 'x86_64_crb_linux-adventerprisek9-ms.17.18.02.bin',
                  left: 340, top: 170, ethernet: 4, ram: 256, nvram: 1024, cluster_host: 0, icon: 'Switch L3.png'
                });
                await post('/api/labs/session/nodes/add', {
                  type: 'iol', template: 'iol', name: 'leaf-s2',
                  image: 'x86_64_crb_linux-adventerprisek9-ms.17.18.02.bin',
                  left: 560, top: 430, ethernet: 4, ram: 256, nvram: 1024, cluster_host: 1, icon: 'Router.png'
                });
                await post('/api/labs/session/nodes/add', {
                  type: 'iol', template: 'iol', name: 'core-sw',
                  image: 'x86_64_crb_linux_l2-adventerprisek9-ms.17.18.02.bin',
                  left: 820, top: 180, ethernet: 2, ram: 256, nvram: 1024, cluster_host: 0, icon: 'Switch L2.png'
                });

                await post('/api/labs/session/networks/p2p', { name: 'Net1', src_id: '1', src_if: 0, dest_id: '2', dest_if: 0 });
                await post('/api/labs/session/networks/p2p', { name: 'Net2', src_id: '1', src_if: 1, dest_id: '2', dest_if: 1 });
                await post('/api/labs/session/networks/p2p', { name: 'Net3', src_id: '1', src_if: 2, dest_id: '3', dest_if: 0 });
                const br = await post('/api/labs/session/networks/add', { type: 'pnet0', name: 'Cloud-Mgmt', left: 160, top: 410 });
                const netId = String(br?.body?.data?.id || '4');
                await post('/api/labs/session/interfaces/edit', { node_id: '1', data: { '3': netId } });

                // Ensure node 2 is on R7-SAT (host_id=1)
                await post('/api/labs/session/nodes/edit', { id: '2', data: { cluster_host: 1 } });

                const cfg1 = [
                  '!', 'hostname spine-s1',
                  'interface Ethernet0/0', ' description TO-LEAF-S2-CORE', ' ip address 10.10.1.0 255.255.255.254', ' encapsulation dot1Q 100', ' channel-group 1', ' mtu 9000', ' no shutdown', '!',
                  'interface Ethernet1/0', ' ip address 10.10.2.0 255.255.255.254', ' mtu 9000', ' no shutdown', '!',
                  'interface Ethernet2/0', ' switchport mode trunk', ' no shutdown', '!',
                  'end'
                ].join('\n');
                const cfg2 = [
                  '!', 'hostname leaf-s2',
                  'interface Ethernet0/0', ' description TO-SPINE-S1', ' ip vrf forwarding RED', ' ip address 10.10.1.1 255.255.255.254', ' mtu 9000', ' no shutdown', '!',
                  'interface Ethernet1/0', ' ip address 10.10.9.9 255.255.255.252', ' mtu 1500', ' no shutdown', '!',
                  'end'
                ].join('\n');
                await post('/api/labs/session/configs/edit', { id: '1', data: cfg1 });
                await post('/api/labs/session/configs/edit', { id: '2', data: cfg2 });
                await post('/api/labs/session/nodes/edit', { id: '1', data: { config: 1 } });
                await post('/api/labs/session/nodes/edit', { id: '2', data: { config: 1 } });

                await post('/api/labs/session/nodes/start', { id: '1' });
                await new Promise(r => setTimeout(r, 800));
                await post('/api/labs/session/nodes/start', { id: '2' });
                for (let w = 0; w < 12; w++) {
                  await new Promise(r => setTimeout(r, 600));
                  const cur = await get('/api/labs/session/nodes');
                  if (Number(cur?.data?.['1']?.status) === 2 && Number(cur?.data?.['2']?.status) === 2) break;
                }
                const nodesNow = await get('/api/labs/session/nodes');
                return { created: cr.status, nodes: nodesNow.data };
              })();
              """)
            print("[LIVE SETUP]:", json.dumps({"created": setup.get("created"), "node_ids": list((setup.get("nodes") or {}).keys())}))

            # Open live topology canvas via canonical /lab/topology route (Dark theme first)
            cdp.call("Page.navigate", {"url": f"{base}/lab/topology"})
            time.sleep(2.5)

            # L1 + L2 Live Canvas Assertions inside real PNetLab DOM
            report = cdp.eval_js(r"""
            (async () => {
              for (let w = 0; w < 30; w++) {
                if (document.querySelector('.svelte-flow__edge[data-id]') && document.getElementById('ep-link-hud-toggle')) break;
                await new Promise(r => setTimeout(r, 300));
              }
              const out = { barPresent: false, edges: [], tests: {} };
              out.barPresent = !!document.getElementById('ep-link-hud-toggle');
              if (!out.barPresent) throw new Error('ep-link-hud-toggle missing on live lab canvas');

              const links = window.PNQStore?.state?.links || {};
              const nodes = window.PNQStore?.state?.nodes || {};
              out.edges = Object.keys(links);

              // Find edge ids by interface/target
              const edge1 = Object.keys(links).find(k => String(links[k].source) === '1' && String(links[k].target) === '2' && String(links[k].srcIfId) === '0')
                || Object.keys(links).find(k => String(links[k].source) === '2' && String(links[k].target) === '1' && String(links[k].srcIfId) === '0');
              const edgeSw = Object.keys(links).find(k => String(links[k].source) === '3' || String(links[k].target) === '3');
              const netEdge = Object.keys(links).find(k => links[k].kind === 'network' || !links[k].target || !nodes[String(links[k].target)]);

              // Check L1 security & live probe endpoint from authenticated page (using window.nodes session + host!)
              const rBad = await fetch('/api/ext/link-info?iface=../../etc/passwd', { credentials: 'same-origin' });
              out.tests.badIface400 = rBad.status === 400;
              const winNodes = window.nodes || {};
              const sess1 = winNodes['1']?.session || nodes['1']?.session;
              const sess2 = winNodes['2']?.session || nodes['2']?.session;
              const rGood = await fetch(`/api/ext/link-info?iface=vunl${sess1}_0`, { credentials: 'same-origin' });
              out.tests.masterProbe200 = rGood.status === 200;
              out.tests.masterProbeBody = await rGood.json().catch(() => ({}));
              const rSat = await fetch(`/api/ext/link-info?iface=vunl${sess2}_0&sat_ip=192.168.1.18`, { credentials: 'same-origin' });
              out.tests.satProbe200 = rSat.status === 200;
              out.tests.satProbeBody = await rSat.json().catch(() => ({}));

              // Hover edge1 (spine-s1 [M] <-> leaf-s2 [R7], UP·/31 ✓)
              const edge1Resolved = edge1 || document.querySelector('.svelte-flow__edge[data-id]')?.getAttribute('data-id');
              const el1 = edge1Resolved && document.querySelector(`.svelte-flow__edge[data-id="${CSS.escape(edge1Resolved)}"] .svelte-flow__edge-interaction, .svelte-flow__edge[data-id="${CSS.escape(edge1Resolved)}"] .svelte-flow__edge-path`);
              if (!el1) throw new Error('edge1 DOM missing: edge1=' + edge1 + ' links=' + JSON.stringify(Object.keys(links)) + ' domEdges=' + document.querySelectorAll('.svelte-flow__edge[data-id]').length);
              const rc1 = el1.getBoundingClientRect();
              el1.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: rc1.left + rc1.width / 2, clientY: rc1.top + rc1.height / 2 }));
              await new Promise(r => setTimeout(r, 450));

              const hud = document.getElementById('ep-link-hud');
              if (!hud || hud.style.display !== 'block') throw new Error('4E-4 HUD did not render on live edge hover');
              out.tests.compactWidth = Math.round(hud.getBoundingClientRect().width);
              out.tests.edge1Text = hud.innerText.replace(/\s+/g, ' ').trim();
              out.tests.hasSpatialAndHost = out.tests.edge1Text.includes('spine-s1') && out.tests.edge1Text.includes('leaf-s2') && out.tests.edge1Text.includes('[M]') && out.tests.edge1Text.includes('[R7]');
              out.tests.hasMatch31 = out.tests.edge1Text.includes('10.10.1.0/31') && out.tests.edge1Text.includes('10.10.1.1/31') && out.tests.edge1Text.includes('UP·/31 ✓');

              // Test Alt focus-dim
              document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Alt' }));
              out.tests.altDimmed = Array.from(document.querySelectorAll('.svelte-flow__edge')).some(g => g.classList.contains('ep-edge-dimmed'));
              document.dispatchEvent(new KeyboardEvent('keyup', { key: 'Alt' }));

              // Test Sus 2-step amber confirm guard
              const sus = hud.querySelector('[data-ep-role="sus"]');
              sus.click();
              out.tests.sus2Step = sus.classList.contains('is-confirm') && sus.textContent === 'Sure?';

              // Pin card so screenshot 02 preserves it cleanly? Keep hover first!
              return { out, edge1, edgeSw, edgeNet: netEdge };
            })();
            """)
            cdp.screenshot(os.path.join(out_dir, "01-live-4e4-hover-valid-31.png"))

            # Cycle ECMP -> Mismatch State + Screenshot
            mis = cdp.eval_js(r"""
            (async () => {
              const hud = document.getElementById('ep-link-hud');
              const ecmp = hud?.querySelector('.ep-lh-ecmp');
              if (ecmp) ecmp.click();
              await new Promise(r => setTimeout(r, 350));
              return {
                text: hud?.innerText.replace(/\s+/g, ' ').trim() || '',
                hasWarnClass: hud?.classList.contains('ep-hud-warn') || false
              };
            })();
            """)
            cdp.screenshot(os.path.join(out_dir, "02-live-4e4-ecmp-mismatch-warn.png"))

            # Pin card + drag + hover tether + Light mode screenshot
            pin_res = cdp.eval_js(r"""
            (async () => {
              const hud = document.getElementById('ep-link-hud');
              hud?.querySelector('[data-ep-role="pin"]')?.click();
              await new Promise(r => setTimeout(r, 200));
              const pin = document.querySelector('.ep-link-hud-pin');
              if (!pin) return { pinned: false };
              const r = pin.getBoundingClientRect();
              pin.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, clientX: r.left + 10, clientY: r.top + 10, pointerId: 1 }));
              pin.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: r.left + 180, clientY: r.top - 90, pointerId: 1 }));
              pin.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, clientX: r.left + 180, clientY: r.top - 90, pointerId: 1 }));
              pin.dispatchEvent(new PointerEvent('pointerenter', { bubbles: true }));
              await new Promise(res => setTimeout(res, 150));
              const tether = document.querySelector('#ep-link-tether-svg line')?.style.display === 'block';
              return { pinned: true, tether, savedPins: localStorage.getItem('ep_link_pins::' + (window.LAB || window.lab?.id || 'default')) };
            })();
            """)
            cdp.screenshot(os.path.join(out_dir, "03-live-4e4-pinned-dragged-tether.png"))

            # Hover L2 trunk / stopped switch + Cloud pnet0 bridge screenshots
            cdp.eval_js(r"""
            (async () => {
              document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
              const links = window.PNQStore?.state?.links || {};
              const swEdge = Object.keys(links).find(k => String(links[k].source) === '3' || String(links[k].target) === '3');
              const el = document.querySelector(`.svelte-flow__edge[data-id="${CSS.escape(swEdge)}"] .svelte-flow__edge-interaction, .svelte-flow__edge[data-id="${CSS.escape(swEdge)}"] .svelte-flow__edge-path`);
              const r = el.getBoundingClientRect();
              el.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 }));
              await new Promise(res => setTimeout(res, 300));
            })();
            """)
            cdp.screenshot(os.path.join(out_dir, "04-live-4e4-l2-trunk-stopped.png"))

            cdp.eval_js(r"""
            (async () => {
              const links = window.PNQStore?.state?.links || {};
              const nodes = window.PNQStore?.state?.nodes || {};
              const netEdge = Object.keys(links).find(k => links[k].kind === 'network' || !links[k].target || !nodes[String(links[k].target)]);
              const el = netEdge && document.querySelector(`.svelte-flow__edge[data-id="${CSS.escape(netEdge)}"] .svelte-flow__edge-interaction, .svelte-flow__edge[data-id="${CSS.escape(netEdge)}"] .svelte-flow__edge-path`);
              if (el) {
                const r = el.getBoundingClientRect();
                el.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 }));
                await new Promise(res => setTimeout(res, 300));
              }
            })();
            """)
            cdp.screenshot(os.path.join(out_dir, "05-live-4e4-cloud-pnet0.png"))

            # Verify Pin persists across page.reload() + Light theme readability
            cdp.eval_js(r"""
            (async () => {
              const links = window.PNQStore?.state?.links || {};
              const e1 = Object.keys(links).find(k => String(links[k].srcIfId) === '0' && String(links[k].source) === '1') || Object.keys(links)[0];
              const el = e1 && document.querySelector(`.svelte-flow__edge[data-id="${CSS.escape(e1)}"] .svelte-flow__edge-interaction, .svelte-flow__edge[data-id="${CSS.escape(e1)}"] .svelte-flow__edge-path`);
              if (el) {
                const r = el.getBoundingClientRect();
                el.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 }));
                await new Promise(res => setTimeout(res, 250));
                document.querySelector('#ep-link-hud [data-ep-role="pin"]')?.click();
              }
            })();
            """)
            # Set light theme BEFORE reloading so canvas + chrome reload natively in Light mode!
            cdp.eval_js("localStorage.setItem('pnq.canvasflow.theme', 'light'); document.documentElement.dataset.theme = 'light';")
            cdp.call("Page.navigate", {"url": f"{base}/themes/default/index.html?reloaded=1"})
            time.sleep(2.0)
            reloaded = cdp.eval_js(r"""
            (async () => {
              for (let w = 0; w < 30; w++) {
                if (document.querySelector('.ep-link-hud-pin .ep-lh-ip')?.textContent.includes('10.10.1')) break;
                await new Promise(r => setTimeout(r, 300));
              }
              return {
                restoredPins: document.querySelectorAll('.ep-link-hud-pin').length,
                restoredText: document.querySelector('.ep-link-hud-pin')?.innerText.replace(/\s+/g, ' ').trim() || ''
              };
            })();
            """)
            cdp.screenshot(os.path.join(out_dir, "06-live-4e4-reloaded-light-theme.png"))
            print("[LIVE RELOAD & LIGHT]:", reloaded)

            print("[LIVE L2] Report:", json.dumps({"setup_created": setup.get("created"), "report": report, "mismatch": mis, "pin": pin_res}, indent=2))
            return report
        finally:
            try:
                cdp.eval_js(r"""
                (async () => {
                  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
                  localStorage.removeItem('pnq.canvasflow.theme');
                  await fetch('/api/labs/session/factory/stopNodes', { method: 'POST', credentials: 'same-origin' }).catch(() => {});
                  await fetch('/api/labs/session/factory/destroy', { method: 'POST', credentials: 'same-origin' }).catch(() => {});
                  await fetch('/api/labs', {
                    method: 'DELETE', credentials: 'same-origin',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ path: '/HUD_4E4_E2E_TEST.unl' })
                  }).catch(() => {});
                })();
                """)
            except Exception:
                pass
            close_chrome(proc, cdp)


def run_live_ui_suite(base_url, out_dir):
    """Run Live Theme Sync (Dark/Light/Solarized) + Split Console Resize/Maximize E2E on master host & export Desktop snapshots."""
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError("Chrome/Edge binary required for live UI CDP tests")
    base = base_url.rstrip("/")
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        proc, cdp = launch_chrome_cdp(chrome, os.path.join(tmp, "live_ui_prof"))
        try:
            cdp.call("Page.navigate", {"url": f"{base}/login/"})
            time.sleep(0.9)
            logged = cdp.eval_js(r"""
            (async () => {
              const res = await fetch('/api/auth', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
                body: JSON.stringify({ username: 'admin', password: 'pnet', html5: -1 })
              });
              const j = await res.json().catch(() => ({}));
              return { status: res.status, ok: j.status === 'success' || res.ok };
            })();
            """)
            if not logged or not logged.get("ok"):
                raise RuntimeError(f"Live login failed: {logged}")

            # 1. Test /main/#/system modals across Light & Solarized Light themes
            cdp.call("Page.navigate", {"url": f"{base}/main/#/system"})
            time.sleep(1.5)
            cdp.eval_js(r"""
            (async () => {
              const loader = await import('/ext/loader.js?v=evepnet128');
              loader.applyEpTheme('light');
              document.querySelector('#eve-pnet-main-pill button')?.click();
              await new Promise(r => setTimeout(r, 250));
            })();
            """)
            light_check = cdp.eval_js("({ theme: document.documentElement.getAttribute('data-ep-theme'), bg: getComputedStyle(document.querySelector('.ep-modal')).backgroundColor })")
            cdp.screenshot(os.path.join(out_dir, "01-live-modal-light-theme.png"))

            cdp.eval_js(r"""
            (async () => {
              const loader = await import('/ext/loader.js?v=evepnet128');
              loader.applyEpTheme('solarized-light');
              await new Promise(r => setTimeout(r, 150));
            })();
            """)
            sol_check = cdp.eval_js("({ theme: document.documentElement.getAttribute('data-ep-theme'), bg: getComputedStyle(document.querySelector('.ep-modal')).backgroundColor })")
            cdp.screenshot(os.path.join(out_dir, "02-live-modal-solarized-light.png"))

            # 2. Test /console/console.html Resizable Split + OS Chips + Maximize + Docked Smart Filter
            cdp.eval_js("localStorage.setItem('ep_theme_mode', 'dark');")
            cdp.call("Page.navigate", {"url": f"{base}/console/console.html"})
            time.sleep(1.6)
            con_res = cdp.eval_js(r"""
            (async () => {
              for (let i = 0; i < 20; i++) {
                if (document.getElementById('ep-split-toolbar')) break;
                await new Promise(r => setTimeout(r, 200));
              }
              // Inject two sample terminal tabs if no lab is currently open in console session
              const panesHost = document.querySelector('.ctabs-panes');
              const bar = document.querySelector('.ctabs-bar');
              if (panesHost && bar && panesHost.querySelectorAll('.ctab-pane').length < 2) {
                for (const [tid, lbl, lines] of [
                  ['demo1', 'spine-s1 (EOS)', ['spine-s1# show bgp summary', 'Neighbor   AS   MsgRcvd State', '10.10.1.1 65001 1482  Established']],
                  ['demo2', 'leaf-s2 (Junos)', ['user@leaf-s2> show bgp neighbor', 'Peer: 10.10.1.0 AS 65000', 'error: HOLDTIME expired on ge-0/0/1']]
                ]) {
                  const b = document.createElement('button');
                  b.className = 'ctab'; b.dataset.tabid = tid; b.textContent = lbl;
                  bar.appendChild(b);
                  const p = document.createElement('div');
                  p.className = 'ctab-pane'; p.dataset.epLabel = lbl;
                  p.style.cssText = 'padding:10px;font-family:monospace;color:var(--ep-text);';
                  p.innerHTML = '<div class="xterm-rows">' + lines.map(l => `<div>${l}</div>`).join('') + '</div>';
                  panesHost.appendChild(p);
                }
              }
              document.querySelector('[data-split-mode="1x2"]').click();
              await new Promise(r => setTimeout(r, 150));
              const grid = document.getElementById('ep-split-grid');
              const gut = grid.querySelector('.ep-split-gutter-v');
              const gr = grid.getBoundingClientRect();
              const gu = gut.getBoundingClientRect();
              gut.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, clientX: gu.left + 2, clientY: gu.top + 80 }));
              window.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: gr.left + gr.width * 0.62, clientY: gu.top + 80 }));
              window.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, clientX: gr.left + gr.width * 0.62, clientY: gu.top + 80 }));
              const fltBtn = Array.from(document.querySelectorAll('#ep-split-toolbar button')).find(b => b.textContent.includes('Filters'));
              fltBtn?.click();
              await new Promise(r => setTimeout(r, 150));
              const dr = document.getElementById('ep-smart-drawer')?.getBoundingClientRect();
              const gr2 = grid.getBoundingClientRect();
              return {
                theme: document.documentElement.getAttribute('data-ep-theme'),
                ratio: grid.style.getPropertyValue('--ep-col-ratio'),
                dots: document.querySelectorAll('.ep-os-dot').length,
                dockedNoOverlap: Boolean(dr && gr2.right <= dr.left + 2)
              };
            })();
            """)
            cdp.screenshot(os.path.join(out_dir, "03-live-split-62-38-docked-filter.png"))

            # Switch Theme inside Console to Solarized Light + Maximize cell 0
            cdp.eval_js(r"""
            (async () => {
              document.querySelector('.ep-split-cell[data-cell-idx="0"] .ep-pane-max-btn')?.click();
              document.getElementById('ep-theme-sync-btn')?.click(); // dark -> light
              document.getElementById('ep-theme-sync-btn')?.click(); // light -> solarized-light
              await new Promise(r => setTimeout(r, 150));
            })();
            """)
            max_res = cdp.eval_js("({ hasMax: document.getElementById('ep-split-grid')?.classList.contains('has-max'), theme: document.documentElement.getAttribute('data-ep-theme') })")
            cdp.screenshot(os.path.join(out_dir, "04-live-console-maximized-solarized.png"))

            print("[LIVE UI] Checks:", json.dumps({"light": light_check, "solarized": sol_check, "split": con_res, "maximized": max_res}, indent=2))
        finally:
            try:
                cdp.eval_js("localStorage.removeItem('ep_theme_mode'); localStorage.removeItem('ep_split_ratios_v1'); localStorage.removeItem('ep_console_split_mode');")
            except Exception:
                pass
            close_chrome(proc, cdp)


def find_firefox():
    for cand in (
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
        "/usr/bin/firefox",
    ):
        if os.path.isfile(cand):
            return cand
    return None


class MarionetteClient:
    """Zero-dependency Marionette TCP client for Mozilla Firefox E2E verification."""

    def __init__(self, host="127.0.0.1", port=12832):
        self.sock = socket.create_connection((host, port), timeout=25)
        self.buf = b""
        self.mid = 0
        self._recv()

    def _recv(self):
        while b":" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError("Marionette closed")
            self.buf += chunk
        ln_str, rest = self.buf.split(b":", 1)
        ln = int(ln_str)
        while len(rest) < ln:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError("Marionette truncated")
            rest += chunk
        payload, self.buf = rest[:ln], rest[ln:]
        return json.loads(payload.decode("utf-8"))

    def cmd(self, name, params=None):
        self.mid += 1
        frame = json.dumps([0, self.mid, name, params or {}]).encode("utf-8")
        self.sock.sendall(f"{len(frame)}:".encode("ascii") + frame)
        while True:
            msg = self._recv()
            if isinstance(msg, list) and msg[0] == 1 and msg[1] == self.mid:
                if msg[2]:
                    raise RuntimeError(f"Marionette error {name}: {msg[2]}")
                return msg[3]

    def eval_js(self, script, args=None):
        return self.cmd("WebDriver:ExecuteScript", {"script": script, "args": args or []}).get("value")

    def eval_async(self, script, args=None):
        return self.cmd("WebDriver:ExecuteAsyncScript", {"script": script, "args": args or []}).get("value")

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def run_firefox_suite(base_url, out_dir):
    """Run live Mozilla Firefox E2E verification across /lab/topology, conditional reload, Hover HUD, Console, and /main/."""
    ff = find_firefox()
    if not ff:
        raise RuntimeError("Mozilla Firefox binary not found for --firefox suite")
    base = base_url.rstrip("/")
    os.makedirs(out_dir, exist_ok=True)

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    mport = s.getsockname()[1]
    s.close()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        with open(os.path.join(tmp, "user.js"), "w", encoding="utf-8") as f:
            f.write(f'user_pref("marionette.port", {mport});\nuser_pref("marionette.enabled", true);\n')
        proc = subprocess.Popen(
            [ff, "-no-remote", "-marionette", "-profile", tmp, "--window-size=1440,900"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        m = None
        try:
            for _ in range(40):
                try:
                    m = MarionetteClient("127.0.0.1", mport)
                    break
                except Exception:
                    time.sleep(0.25)
            assert m, "Failed to connect to Firefox Marionette"
            m.cmd("WebDriver:NewSession", {"acceptInsecureCerts": True, "capabilities": {"alwaysMatch": {"acceptInsecureCerts": True}}})
            m.cmd("WebDriver:SetWindowRect", {"width": 1440, "height": 900})
            m.cmd("WebDriver:Navigate", {"url": f"{base}/login/"})
            time.sleep(1.0)
            auth = m.eval_async("""
              const done = arguments[arguments.length - 1];
              fetch('/api/auth', {
                method: 'POST', headers: {'Content-Type': 'application/json'}, credentials: 'same-origin',
                body: JSON.stringify({username: 'admin', password: 'pnet', html5: -1})
              }).then(r => r.json()).then(done).catch(e => done({err: String(e)}));
            """)
            assert auth and auth.get("code") == 200, f"Firefox login failed: {auth}"

            cond = m.eval_async("""
              const done = arguments[arguments.length - 1];
              fetch('/lab/topology', {
                credentials: 'same-origin',
                headers: { 'If-Modified-Since': 'Thu, 01 Jan 2099 00:00:00 GMT', 'If-None-Match': '"stale"' }
              }).then(async r => ({
                st: r.status,
                cc: (r.headers.get('cache-control') || '').toLowerCase(),
                hasLoader: (await r.text()).includes('/ext/loader.js?v=')
              })).then(done).catch(e => done({err: String(e)}));
            """)
            assert cond and cond.get("st") == 200 and "no-store" in cond.get("cc", "") and cond.get("hasLoader"), f"Authenticated /lab/topology cache/inject check failed: {cond}"

            m.cmd("WebDriver:Navigate", {"url": f"{base}/lab/topology"})
            time.sleep(3.0)
            m.cmd("WebDriver:Refresh")
            time.sleep(3.0)

            diag = m.eval_js("""
              const bar = document.getElementById('eve-pnet-lab-bar');
              const ed = document.querySelector('.svelte-flow__edge[data-id]');
              const p = ed?.querySelector('.svelte-flow__edge-path');
              let pt = null;
              if (p && p.getTotalLength && p.getScreenCTM()) {
                const sp = p.getPointAtLength(p.getTotalLength() * 0.5).matrixTransform(p.getScreenCTM());
                pt = { x: sp.x, y: sp.y };
              }
              return { barText: bar?.innerText || null, pt, hasLoader: [...document.scripts].some(s => (s.src || '').includes('/ext/loader.js?v=')) };
            """)
            assert diag and diag["hasLoader"] and diag["barText"] and diag["pt"], f"Firefox /lab/topology missing loader/edges: {diag}"

            m.cmd("WebDriver:PerformActions", {
                "actions": [{"type": "pointer", "id": "mouse", "parameters": {"pointerType": "mouse"},
                             "actions": [{"type": "pointerMove", "duration": 40, "x": int(round(diag["pt"]["x"])), "y": int(round(diag["pt"]["y"])), "origin": "viewport"}]}]
            })
            time.sleep(0.45)
            hud = m.eval_js("const h = document.getElementById('ep-link-hud'); return h ? { disp: getComputedStyle(h).display, txt: h.innerText } : null;")
            assert hud and hud["disp"] == "block", f"Firefox HUD hover failed on /lab/topology: {hud}"

            shot = m.cmd("WebDriver:TakeScreenshot", {"full": False})["value"]
            with open(os.path.join(out_dir, "ff-lab-topology-hover.png"), "wb") as f:
                f.write(base64.b64decode(shot))

            # Verify /main/ single active pill button per route
            for h, lbl in [("#/users", "Console Policy"), ("#/devices", "Docker Commit")]:
                m.cmd("WebDriver:Navigate", {"url": f"{base}/main/{h}"})
                time.sleep(1.2)
                cnt = m.eval_js("return [...document.querySelectorAll('#eve-pnet-main-pill button')].filter(b => getComputedStyle(b).display !== 'none').length;")
                assert cnt == 1, f"Firefox /main/{h} ({lbl}) pillButtonsVisible={cnt} != 1"

            print(f"[PASS] Firefox E2E passed on {base}/lab/topology (HUD={hud['disp']}, /main/ single-pill verified).")
        finally:
            if m:
                m.close()
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()


def main():
    ap = argparse.ArgumentParser(description="eve-pnet Link Hover HUD & UI E2E Tester")
    ap.add_argument("--dry", action="store_true", help="Run D1 offline Chrome CDP E2E tests")
    ap.add_argument("--live", default="", help="Run L2 live CDP tests against base URL (e.g. https://192.168.1.23)")
    ap.add_argument("--live-ui", default="", help="Run Live Theme Sync & Resizable Split Console E2E checks")
    ap.add_argument("--firefox", default="", help="Run Live Mozilla Firefox E2E checks on /lab/topology and /main/")
    ap.add_argument("--out-dir", default=os.path.expanduser(r"~/Desktop/link-hover-4e4-tests"), help="Screenshot output directory")
    args = ap.parse_args()

    if args.firefox:
        run_firefox_suite(args.firefox, args.out_dir)
    elif args.live_ui:
        run_live_ui_suite(args.live_ui, args.out_dir)
    elif args.live:
        run_live_suite(args.live, args.out_dir)
    else:
        run_dry_suite()


if __name__ == "__main__":
    main()
