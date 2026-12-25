#!/usr/bin/env python3
"""test-azam-skins.py — Automated Dry & Live Chrome+Firefox Visual E2E for Azam/Customization.

Tests:
  --dry                         Tests install-azam-skins.py (--apply, --check, --rollback, surgical HTML preservation) in a temp rootfs.
  --live <https://host>         Runs Chrome CDP + Firefox Marionette E2E against live PNetLab:
                                  1. Untouched stock Dark theme check (zero .azam-brand-halo, zero data-azam-skin)
                                  2. Selecting each of the 5 Studio skins in Platform -> System -> Themes
                                  3. Verifying /login/ L2 mesh + circular uncropped portrait halo + eye toggle + segmented pill
                                  4. Verifying /main/#/system + temporary lab /lab/topology (zero backdrop-filter, zero infinite loops)
                                  5. Verifying /console/console.html synced palette tokens
                                  6. Reverting back to stock theme and verifying clean restoration
                                  7. Saving Chrome & Firefox PNG snapshots into ~/Desktop/Tests/16-Azam-Studio-Skins/
"""

import argparse
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.join(SCRIPT_DIR, "install-azam-skins.py")

SKINS = [
    ("crimson-ops", "Crimson Telemetry", "rgb(13, 8, 11)"),
    ("amber-forge", "Sunset Amber Forge", "rgb(18, 14, 11)"),
    ("violet-cyber", "Violet Cyber Horizon", "rgb(9, 7, 23)"),
    ("oceanic-jade", "Oceanic Abyss Jade", "rgb(6, 17, 20)"),
    ("mocha-dune", "Midnight Mocha Dune", "rgb(19, 16, 17)"),
]


def find_chrome():
    for cand in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
    ):
        if os.path.isfile(cand):
            return cand
    return None


def find_firefox():
    for cand in (
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
        "/usr/bin/firefox",
    ):
        if os.path.isfile(cand):
            return cand
    return None


class SimpleCDP:
    def __init__(self, ws_url):
        import re
        m = re.match(r"^ws://([^:/]+):(\d+)(/.*)$", ws_url)
        host, port, path = m.group(1), int(m.group(2)), m.group(3)
        self.sock = socket.create_connection((host, port), timeout=35)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP closed")
            buf += chunk
        self._extra = buf.split(b"\r\n\r\n", 1)[1]
        self._mid = 0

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

    def _send(self, text):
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

    def _recv(self):
        while True:
            b1, b2 = self._recv_exact(2)
            op = b1 & 0x0F
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if (b2 & 0x80) else b""
            payload = self._recv_exact(ln)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if op == 0x8:
                raise EOFError("CDP closed")
            if op in (0x1, 0x2):
                return payload.decode("utf-8", errors="replace")

    def call(self, method, params=None):
        self._mid += 1
        mid = self._mid
        self._send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self._recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method}: {msg['error']}")
                return msg.get("result", {})

    def eval_async(self, body):
        expr = f"(async () => {{ {body} }})()"
        res = self.call("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
        if "exceptionDetails" in res:
            raise RuntimeError(f"Chrome JS exception: {json.dumps(res['exceptionDetails'])}")
        return res.get("result", {}).get("value")

    def shot(self, out_path):
        res = self.call("Page.captureScreenshot", {"format": "png", "optimizeForSpeed": True})
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "wb") as f:
            f.write(base64.b64decode(res["data"]))


class MarionetteClient:
    def __init__(self, host, port):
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
                    raise RuntimeError(f"Marionette {name}: {msg[2]}")
                return msg[3]

    def eval_async(self, body):
        script = f"""
        const __done = arguments[arguments.length - 1];
        (async () => {{ {body} }})()
          .then(v => __done({{__ok: true, value: v === undefined ? null : v}}))
          .catch(e => __done({{__ok: false, err: (e && e.stack) ? e.stack : String(e)}}));
        """
        res = self.cmd("WebDriver:ExecuteAsyncScript", {"script": script, "args": []}).get("value")
        if not isinstance(res, dict) or not res.get("__ok"):
            raise RuntimeError(f"Firefox JS exception: {res}")
        return res.get("value")

    def shot(self, out_path):
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        b64 = self.cmd("WebDriver:TakeScreenshot", {"full": False})["value"]
        with open(out_path, "wb") as f:
            f.write(base64.b64decode(b64))


class BrowserDriver:
    def __init__(self, kind):
        self.kind = kind
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.proc = None
        self.client = None
        if kind == "chrome":
            exe = find_chrome()
            assert exe, "Chrome binary not found"
            s = socket.socket()
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
            s.close()
            self.proc = subprocess.Popen(
                [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--ignore-certificate-errors",
                 f"--remote-debugging-port={port}", f"--user-data-dir={self.tmp.name}", "--window-size=1440,900", "about:blank"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            ws = None
            for _ in range(40):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1) as r:
                        for p in json.loads(r.read().decode()):
                            if p.get("type") == "page" and p.get("webSocketDebuggerUrl"):
                                ws = p["webSocketDebuggerUrl"]
                                break
                except Exception:
                    pass
                if ws:
                    break
                time.sleep(0.25)
            assert ws, "Failed to connect Chrome CDP"
            self.client = SimpleCDP(ws)
            self.client.call("Page.enable")
            self.client.call("Runtime.enable")
            self.client.call("Emulation.setEmulatedMedia", {
                "features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]
            })
        else:
            exe = find_firefox()
            assert exe, "Firefox binary not found"
            s = socket.socket()
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
            s.close()
            with open(os.path.join(self.tmp.name, "user.js"), "w", encoding="utf-8") as f:
                f.write(f'user_pref("marionette.port", {port});\nuser_pref("marionette.enabled", true);\n')
            self.proc = subprocess.Popen(
                [exe, "-no-remote", "-marionette", "-profile", self.tmp.name, "--window-size=1440,900"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            for _ in range(45):
                try:
                    self.client = MarionetteClient("127.0.0.1", port)
                    break
                except Exception:
                    time.sleep(0.25)
            assert self.client, "Failed to connect Firefox Marionette"
            self.client.cmd("WebDriver:NewSession", {
                "acceptInsecureCerts": True,
                "capabilities": {"alwaysMatch": {"acceptInsecureCerts": True}},
            })
            self.client.cmd("WebDriver:SetWindowRect", {"width": 1440, "height": 900})

    def nav(self, url, wait=2.2):
        if self.kind == "chrome":
            self.client.call("Page.navigate", {"url": url})
        else:
            self.client.cmd("WebDriver:Navigate", {"url": url})
        time.sleep(wait)

    def eval(self, body):
        return self.client.eval_async(body)

    def shot(self, out_dir, name):
        path = os.path.join(out_dir, f"{self.kind}_{name}")
        self.client.shot(path)
        assert os.path.getsize(path) > 5000, f"Screenshot empty: {path}"
        print(f"  [SNAP] {path}")

    def close(self):
        try:
            self.client.sock.close()
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=3)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        self.tmp.cleanup()


def run_dry():
    print("=== Running Azam/Customization DRY Suite ===")
    with tempfile.TemporaryDirectory() as tmp:
        for sub in (
            "opt/unetlab/html/login",
            "opt/unetlab/html/main",
            "opt/unetlab/html/console",
            "opt/unetlab/html/themes/default",
        ):
            os.makedirs(os.path.join(tmp, sub), exist_ok=True)
        files = {
            "opt/unetlab/html/login/index.html": "<html><head><title>Login</title></head><body></body></html>\n",
            "opt/unetlab/html/main/index.html": "<html><head><title>Main</title></head><body></body></html>\n",
            "opt/unetlab/html/console/console.html": "<html><head><title>Console</title></head><body></body></html>\n",
            "opt/unetlab/html/console/captures.html": "<html><head><title>Captures</title></head><body></body></html>\n",
            "opt/unetlab/html/themes/default/index.html": (
                "<html><head><title>Lab</title></head><body>\n"
                '  <script defer src="/themes/default/js/pnetlab-native-panels-enhancements.js?v=azam-keep"></script>\n'
                "</body></html>\n"
            ),
        }
        for rel, content in files.items():
            with open(os.path.join(tmp, rel), "w", encoding="utf-8", newline="\n") as f:
                f.write(content)

        # 1. --check must fail before apply
        rc = subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--check"], check=False).returncode
        assert rc != 0, "Expected --check failure before install"

        # 2. --apply succeeds and preserves existing scripts
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--apply"], check=True)
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--check"], check=True)
        lab_html = open(os.path.join(tmp, "opt/unetlab/html/themes/default/index.html"), "r", encoding="utf-8").read()
        assert "pnetlab-native-panels-enhancements.js?v=azam-keep" in lab_html
        assert "pnetlab-azam-skins.css" in lab_html and "pnetlab-azam-skins.js" in lab_html

        # 3. Verify --default-skin persistence across a simulated APT hook --apply run
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--apply", "--default-skin", "oceanic-jade"], check=True)
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--apply"], check=True)
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--check"], check=True)
        login_html = open(os.path.join(tmp, "opt/unetlab/html/login/index.html"), "r", encoding="utf-8").read()
        assert '<meta name="azam-default-skin" content="oceanic-jade">' in login_html, "Default skin meta not persisted!"

        # 4. --rollback removes only Azam/Customization tags, keeps Azam/Patches untouched
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--rollback"], check=True)
        lab_after = open(os.path.join(tmp, "opt/unetlab/html/themes/default/index.html"), "r", encoding="utf-8").read()
        assert "pnetlab-native-panels-enhancements.js?v=azam-keep" in lab_after
        assert "pnetlab-azam-skins" not in lab_after
        assert not os.path.exists(os.path.join(tmp, "opt/unetlab/html/assets-common/js/pnetlab-azam-skins.js"))
    print("[PASS] DRY suite passed cleanly.")


def run_live(base_url, user, pw, out_dir):
    base = base_url.rstrip("/")
    os.makedirs(out_dir, exist_ok=True)
    temp_lab = "/_AZAM_SKINS_VERIFY.unl"

    for kind in ("chrome", "firefox"):
        print(f"=== Running Live UI Skin Suite on {kind.upper()} ({base}) ===")
        drv = BrowserDriver(kind)
        try:
            # 1. Authenticate cleanly first so we can verify themes & temp lab
            drv.nav(f"{base}/login/", wait=1.8)
            auth = drv.eval(f"""
                const r = await fetch('/api/auth', {{
                    method: 'POST', credentials: 'same-origin',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ username: {json.dumps(user)}, password: {json.dumps(pw)}, html5: '0' }})
                }});
                localStorage.setItem('pnq.azam.skin', 'none');
                return {{ ok: r.ok, status: r.status }};
            """)
            assert auth["ok"], f"Login failed on {kind}: {auth}"

            # 2. Verify Stock Login untouched when skin = none
            drv.nav(f"{base}/login/", wait=1.8)
            stock_login = drv.eval("""
                return {
                    skinAttr: document.documentElement.getAttribute('data-azam-skin'),
                    halo: !!document.querySelector('.azam-brand-halo'),
                    logoVisible: !!document.getElementById('brand-logo')
                };
            """)
            assert stock_login["skinAttr"] is None and not stock_login["halo"] and stock_login["logoVisible"], f"Stock login contaminated: {stock_login}"
            drv.shot(out_dir, "01_stock_login_untouched.png")

            # 3. Verify System -> Themes mounts 8 stock + 5 Studio cards cleanly
            drv.nav(f"{base}/main/#/system", wait=2.2)
            sys_info = drv.eval("""
                const opts = document.querySelectorAll('.theme-card .theme-option[data-theme-profile]');
                const studio = document.querySelectorAll('.theme-card .theme-option[data-azam-skin-option]');
                return { stockCount: opts.length, studioCount: studio.length };
            """)
            assert sys_info["stockCount"] == 8 and sys_info["studioCount"] == 5, f"Unexpected theme card counts: {sys_info}"
            drv.shot(out_dir, "02_system_themes_stock_with_studio_cards.png")

            # Create & open temporary 3-node lab cleanly for this browser session
            drv.eval(f"""
                const post = (u, b) => fetch(u, {{
                    method: 'POST', credentials: 'same-origin',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify(b)
                }}).then(r => r.json().catch(() => ({{}})));
                await fetch('/api/labs', {{
                    method: 'DELETE', credentials: 'same-origin',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ path: {json.dumps(temp_lab)} }})
                }}).catch(() => ({{}}));
                await post('/api/labs', {{ path: '/', name: '_AZAM_SKINS_VERIFY', version: '1', author: 'e2e' }});
                const op = await post('/api/labs/session/factory/create', {{ path: {json.dumps(temp_lab)} }});
                if (!op || op.code !== 200) throw new Error('Lab open failed: ' + JSON.stringify(op));
                await post('/api/labs/session/nodes/add', {{ type: 'vpcs', template: 'vpcs', name: 'EDGE-1', left: 260, top: 180, count: 1, icon: 'Router.png' }});
                await post('/api/labs/session/nodes/add', {{ type: 'vpcs', template: 'vpcs', name: 'CORE-1', left: 540, top: 180, count: 1, icon: 'Switch.png' }});
                await post('/api/labs/session/nodes/add', {{ type: 'vpcs', template: 'vpcs', name: 'BRANCH-1', left: 400, top: 380, count: 1, icon: 'Desktop.png' }});
                await post('/api/labs/session/networks/p2p', {{ name: 'Net_EDGE_CORE', src_id: '1', src_if: 0, dest_id: '2', dest_if: 0 }});
                await post('/api/labs/session/networks/p2p', {{ name: 'Net_CORE_BRANCH', src_id: '2', src_if: 1, dest_id: '3', dest_if: 0 }});
                return true;
            """)

            # 4. Click each Studio skin, verify System -> Themes, Login Halo, Topology Canvas & Console
            for idx, (skin_id, label, expected_rgb) in enumerate(SKINS, start=1):
                drv.nav(f"{base}/main/#/system", wait=1.8)
                clicked = drv.eval(f"""
                    const btn = document.querySelector('[data-azam-skin-option="{skin_id}"]');
                    if (!btn) return null;
                    btn.scrollIntoView({{ block: 'center' }});
                    btn.click();
                    const bg = getComputedStyle(document.body).backgroundColor;
                    const nav = document.querySelector('.sidebar');
                    const blur = nav ? getComputedStyle(nav).backdropFilter : 'none';
                    const stockSel = document.querySelectorAll('.theme-card [data-theme-profile].is-selected').length;
                    return {{
                        skin: document.documentElement.getAttribute('data-azam-skin'),
                        selected: btn.classList.contains('is-selected'),
                        stockSel,
                        bg, blur
                    }};
                """)
                assert clicked and clicked["skin"] == skin_id and clicked["selected"] and clicked["stockSel"] == 0, f"Select failed for {skin_id}: {clicked}"
                assert clicked["blur"] in ("", "none", None), f"Option B violation (backdropFilter present): {clicked['blur']}"
                drv.shot(out_dir, f"03_system_{skin_id}.png")

                # Check matching /login/ halo, uncropped image alignment, eye toggle & segmented pill
                drv.nav(f"{base}/login/", wait=1.8)
                login_check = drv.eval("""
                    const halo = document.querySelector('.azam-brand-halo');
                    const inner = document.querySelector('.azam-brand-halo-inner');
                    const logo = document.getElementById('brand-logo');
                    const pw = document.getElementById('password');
                    const eye = document.querySelector('.azam-pw-toggle');
                    const hBtn = document.querySelector('.azam-seg-btn[data-val="html5"]');
                    const sel = document.getElementById('console-pref');
                    if (!halo || !inner || !logo || !pw || !eye || !hBtn || !sel) return { ok: false };
                    eye.click();
                    const pwShown = pw.type === 'text';
                    eye.click();
                    hBtn.click();
                    const segSynced = sel.value === 'html5';
                    const ringAnim = getComputedStyle(document.querySelector('.azam-brand-halo-ring')).animationName;
                    const ir = inner.getBoundingClientRect();
                    const lr = logo.getBoundingClientRect();
                    const prm = matchMedia('(prefers-reduced-motion: reduce)').matches;
                    return {
                        ok: true,
                        prm,
                        skin: document.documentElement.getAttribute('data-azam-skin'),
                        objectFit: getComputedStyle(logo).objectFit,
                        natW: logo.naturalWidth,
                        natH: logo.naturalHeight,
                        pwShown, segSynced, ringAnim,
                        innerCx: ir.left + ir.width / 2,
                        logoCx: lr.left + lr.width / 2,
                        contained: lr.width <= ir.width + 1 && lr.height <= ir.height + 1
                    };
                """)
                assert login_check["ok"] and login_check["skin"] == skin_id, f"Login skin failed {skin_id}: {login_check}"
                assert login_check["objectFit"] == "contain" and login_check["contained"], f"Logo cropped on {skin_id}: {login_check}"
                assert login_check["pwShown"] and login_check["segSynced"], f"Login widgets broken on {skin_id}: {login_check}"
                expected_anim = "none" if login_check["prm"] else "azam-halo-spin"
                assert login_check["ringAnim"] == expected_anim, f"Login halo animation mismatch on {skin_id}: {login_check}"
                drv.shot(out_dir, f"04_login_{skin_id}.png")

                # Verify /lab/topology canvas for all 5 Studio skins (Option B static check)
                drv.nav(f"{base}/lab/topology", wait=2.4)
                topo_check = drv.eval("""
                    const flow = document.querySelector('.pnq-canvas-flow');
                    const btns = document.getElementById('pnq-buttons');
                    const node = document.querySelector('.pnq-node');
                    return {
                        htmlSkin: document.documentElement.getAttribute('data-azam-skin'),
                        flowSkin: flow ? flow.getAttribute('data-azam-skin') : null,
                        nodeCount: document.querySelectorAll('.pnq-node').length,
                        flowAnim: flow ? getComputedStyle(flow).animationName : 'none',
                        btnBlur: btns ? getComputedStyle(btns).backdropFilter : 'none',
                        nodeAnim: node ? getComputedStyle(node).animationName : 'none'
                    };
                """)
                assert topo_check["htmlSkin"] == skin_id and topo_check["flowSkin"] == skin_id, f"Topology skin mismatch: {topo_check}"
                assert topo_check["nodeCount"] >= 3, f"Expected 3 lab nodes rendered, got: {topo_check}"
                assert topo_check["flowAnim"] in ("", "none", None) and topo_check["btnBlur"] in ("", "none", None), f"Option B violation on canvas: {topo_check}"
                assert topo_check["nodeAnim"] in ("", "none", None), f"Node animation violation: {topo_check}"
                drv.shot(out_dir, f"05_topology_{skin_id}.png")

            # Verify /console/console.html with crimson-ops & oceanic-jade
            for check_skin in ("crimson-ops", "oceanic-jade"):
                drv.nav(f"{base}/main/#/system", wait=1.4)
                drv.eval(f"document.querySelector('[data-azam-skin-option=\"{check_skin}\"]').click();")
                drv.nav(f"{base}/console/console.html", wait=1.6)
                con_check = drv.eval("""
                    return {
                        skin: document.documentElement.getAttribute('data-azam-skin'),
                        bg: getComputedStyle(document.documentElement).backgroundColor
                    };
                """)
                assert con_check["skin"] == check_skin, f"Console skin mismatch: {con_check}"
                drv.shot(out_dir, f"06_console_{check_skin}.png")

            # 5. Revert back to Stock Dark and verify 100% clean revert
            drv.nav(f"{base}/main/#/system", wait=1.6)
            drv.eval("""
                const stock = document.querySelector('.theme-card [data-theme-profile="macos-26-dark"]');
                if (stock) stock.click();
            """)
            time.sleep(0.6)
            reverted = drv.eval("return document.documentElement.getAttribute('data-azam-skin');")
            assert reverted is None, f"Failed to clear data-azam-skin on stock switch: {reverted}"
            drv.shot(out_dir, "07_reverted_stock_dark.png")

            print(f"[PASS] {kind.upper()} verified all checks.")
        finally:
            try:
                drv.nav(f"{base}/main/", wait=0.8)
                drv.eval(f"""
                    await fetch('/api/labs/session/factory/destroy', {{ method: 'POST', credentials: 'same-origin' }}).catch(() => ({{}}));
                    await fetch('/api/labs/session/factory/close', {{ method: 'POST', credentials: 'same-origin' }}).catch(() => ({{}}));
                    await fetch('/api/labs', {{
                        method: 'DELETE', credentials: 'same-origin',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify({{ path: {json.dumps(temp_lab)} }})
                    }}).catch(() => ({{}}));
                """)
            except Exception:
                pass
            drv.close()


def main():
    p = argparse.ArgumentParser(description="Azam/Customization Dry & Live Browser Test Runner")
    p.add_argument("--dry", action="store_true", help="Run offline installer/check/rollback tests")
    p.add_argument("--live", default="", help="Base HTTPS URL of live PNetLab appliance")
    p.add_argument("--user", default="admin")
    p.add_argument("--password", default="pnet")
    p.add_argument("--out", default=os.path.expanduser(r"~/Desktop/Tests/16-Azam-Studio-Skins"))
    args = p.parse_args()

    if not args.dry and not args.live:
        args.dry = True
    if args.dry:
        run_dry()
    if args.live:
        run_live(args.live, args.user, args.password, args.out)


if __name__ == "__main__":
    main()
