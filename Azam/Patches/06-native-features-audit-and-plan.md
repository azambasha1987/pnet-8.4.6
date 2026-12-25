# PNetLab Go — Remaining Native Features Deep Audit & Universal Enhancement Plan

> **Audit Scope & Design Principles:** 100% universal across any PNetLab Go VM (`8.4.6+` and future `.deb` releases), any lab/vendor mix, Dark / Light / Solarized Light themes, standalone or cluster topologies (`R9-Master` and `R7-SAT` are strictly test VMs — zero VM-specific logic or hardcoded chunk hashes). Zero extra background daemons; zero runtime CPU/network overhead when panels are closed.

---

## 1. Deep Audit Findings Across All Remaining Native Features

### 1.1 `PNQ-NS` — Node Resource Graph (`.pnq-ns-panel`, `pnq-telemetryd.py`)
- **Confirmed Gaps:**
  1. **Chrome Overlap & Low `z-index`:** `.pnq-ns-panel` (`lab-shell` Svelte CSS `.pnq-ns-panel.svelte-*`) uses `position: absolute; top: 12px; left: 190px; z-index: 21`, colliding with `#pnetlab-quickbar` (`z-index: 100050`), sitting behind sibling panels/overlays, lacking a `top >= 58px` drag clamp, and lacking `Escape` close.
  2. **Low-Contrast Light / Solarized RAM Chart:** `.pnq-ns-line--mem` hardcodes `#8ddb8c` (pale mint), making RAM curves washed out on `#ffffff` (Light) and `#fdf6e3` (Solarized Light).
  3. **Single-Sample Invisible Line & Missing Controls:** When a recently booted node has only 1 telemetry sample (`30s` cycle), `<polyline>` renders a single zero-length point (blank SVG). Also lacks a **`Refresh`** button, **`Export CSV/JSON`**, **`Avg` readout**, and clear Satellite / warm-up context when no host samples exist (`pnq-telemetryd.py` intentionally skips `node_session_host != 0`).

### 1.2 `PNQ-AI` — AI Lab Builder (`#pnq-ai-panel` in AI Island Chunk)
- **Confirmed Gaps:**
  1. **`z-index: 1050` Buried Under Chrome & Consoles:** Appended directly to `document.body` at `z-index: 1050` while `#pnetlab-quickbar`, `#pnq-nh-pill`, `#pnq-nh-panel`, `.pnq-netem`, and docked consoles sit at `100050–100100`, burying `#pnq-ai-panel` behind them.
  2. **Non-Draggable Header & Hardcoded Dark `Plan` Button:** Supports only bottom-left corner resize (`#pnq-ai-resize-grip`), header cannot be dragged, misses `Escape` close and `Ctrl+Enter` submit, `#pnq-ai-foot button.plan` hardcodes `#3a3f4d` even on Light / Solarized themes, and lacks **`Prompt Presets`**, **`Copy Log`**, and **`Clear`** buttons.

### 1.3 `PNQ-LT` — Lab Tasks & Validation Runner (`pnq-lt-panel`, `.pnq-pdf-viewer`, `.pnq-vw-*`, `pnet_validation_transport.py`)
- **Confirmed Gaps:**
  1. **IPv4-Only & 1472-Byte Cap in `pnet_validation_transport.py`:** `allowed_command()` enforces `ipaddress.ip_address(value).version == 4` on `ping`, `trace`, `tcp connect`, and `nslookup @server`, and caps `size` at `1472` (`1472 + 28 = 1500`) even though UI `mtu` validation accepts `expected_mtu` up to `65535` (blocking Jumbo MTU probes). *(Note: `pnetlab-webd` itself still performs upstream checks such as `trace contains must be an IPv4 list`, while host transport should permit dual-stack IPv4/IPv6 + Jumbo sizes `0..9188`.)*
  2. **Hardcoded Dark PDF Frame & No Validation Export / `Esc` Close:** `.pnq-pdf-viewer` hardcodes `background: #525659` and `.pnq-pdf-state` hardcodes `color: #e8eaed`. Validation Runner lacks **`Export MD / JSON`** & **`Copy Summary`**, and `.pnq-lt-panel` lacks `Escape` close.

### 1.4 `PNQ-NH` / `PNQ-SA` / `PNQ-NETEM` / `PNQ-ROCE` / `PNQ-CAP` — UX Panels & Web Captures
- **Notification History (`#pnq-nh-panel`, `#pnq-nh-pill`):** Lacks severity filter chips (`All / Errors / Warnings / Info / OK`), live text search, **`Copy Log`**, and `Escape` close.
- **Smart Annotations (`.pnq-sa-panel`):** Sits at `z-index: 20; top: 56px; right: 12px` inside `.pnq-canvas-flow`; lacks higher panel stacking, `top >= 58px` drag clamp, and `Escape` close.
- **Advanced WAN / NetEm (`#pnq-netem-panel` in NetEm Chunk):** Lacks **1-Click Presets** (`WAN 30ms`, `Cross-Region 80ms`, `Lossy Wi-Fi 2%`, `VoIP Jitter`, `Sat 600ms`), lacks pre-submit validation warning when `reorder > 0` without `delay > 0`, lacks draggable header, and lacks `Escape` close.
- **RoCE Lab (`#pnq-roce-modal` in RoCE Chunk):** Lacks endpoint table **Search Filter** and **`Copy Evidence (JSON/MD)`** action.
- **Web Captures (`captures.html` / `captures-init.js`):** Lacks a **1-Click `Download PCAP`** button in the capture tab strip (resolved safely via the same-origin proxy iframe's `download.pcap`), **`Active` count pill**, and **`Stop All`** button.

### 1.5 Core `Azam/Patches/scripts/` Audit (Already Deployed & Verified)
- Verified on `8.4.6resolute1` (extending live `R9-Master` `8.4.1` baseline): `patch-path-validator.py` (5/5 Go regexes), `patch-export-limits.py` (13 ELF `.gopclntab` limits expanded), `patch-canvas-fitview.py` (symmetric `bk()` + `.measured` `j_()`), `patch-deco-styles.py` (`border`, `box-shadow`, `box-sizing`), `patch-console-names.py` (`telnet://#<name>`), and `patch-netdevops-proxy.py` (`/console/http/` cookie + WS origin + `$http_host`). *(Note: `patch-lab-layout.py` was removed in `8.4.6` because upstream natively rewrote `pnq-layout-prefs.js` with `/api/user/layout-prefs` server sync.)*

---

## 2. Universal Implementation Plan (`Azam/Patches/`)

### 2.1 Files to Add / Update (Strictly Inside `Azam/Patches/`)
1. **`Azam/Patches/overlays/pnetlab-native-panels.css`:**
   - Theme-aware rules (Dark / Light / Solarized Light / High Contrast) for `.pnq-ns-panel`, `#pnq-ai-panel`, `.pnq-lt-panel`, `.pnq-pdf-viewer`, `#pnq-nh-panel`, `.pnq-sa-panel`, `#pnq-netem-panel`, and `#pnq-roce-modal`.
   - Raises `#pnq-ai-panel`, `.pnq-ns-panel`, `.pnq-sa-panel` z-index cleanly (`100060–100094`) so docked consoles/chrome never bury active tools, fixes `#pnq-ns-panel` RAM Light-theme contrast (`#1c7c34` / `#2aa198`), fixes `.pnq-pdf-viewer` light backdrop, and fixes `#pnq-ai-foot button.plan` Light/Solarized button contrast.
2. **`Azam/Patches/overlays/pnetlab-native-panels-enhancements.js`:**
   - Pure Vanilla JS `MutationObserver` + shared helper utilities (zero polling loops, attaches only when target panel mounts):
     - **Node Resource Graph (`pnq-ns`):** `Refresh`, `Avg/Peak` readout, `Export CSV/JSON`, visible single-sample SVG marker when `n == 1`, `top >= 58px` drag clamp, `Escape` close.
     - **AI Lab Builder (`pnq-ai`):** Header drag-to-move (`top >= 58px` clamp), **Prompt Presets** (`OSPF`, `BGP`, `Dual-Stack`, `Security`), **`Copy Log`**, **`Clear`**, `Ctrl+Enter` submit, `Escape` close.
     - **Lab Tasks & Validation (`pnq-lt`):** **`Export MD`**, **`Copy Summary`**, `Escape` close.
     - **Notification History (`pnq-nh`):** Severity filter chips (`All`, `Errors`, `Warnings`, `Info`, `OK`), text search box, **`Copy Log`**, `Escape` close.
     - **Smart Annotations (`pnq-sa`):** `top >= 58px` drag clamp, `Escape` close.
     - **NetEm WAN (`pnq-netem`):** **1-Click Presets** (`WAN 30ms`, `Long-Haul 80ms`, `Lossy 2%`, `VoIP Jitter`, `Sat 600ms`), client-side `reorder` delay check warning, header drag (`top >= 58px`), `Escape` close.
     - **RoCE Lab (`pnq-roce`):** Endpoint inventory search filter + **`Copy Evidence`**.
     - Exposes `window.__pnqNativePanels` for automated Chrome CDP + Firefox Marionette E2E tests.
3. **`Azam/Patches/scripts/patch-native-panels.py`** (supports `--dry-run`, `--check`, `--rollback`, `--root <dir>`):
   - Deploys `pnetlab-native-panels.css` (`?v=azamnp1`) and `pnetlab-native-panels-enhancements.js` (`?v=azamnp1`) into `themes/*/css/`, `themes/*/js/`, and registers them cleanly in `themes/*/index.html` (preserving every existing `?v=azam*` tag).
   - Patches `html/console/captures-init.js` + `html/console/captures.html` (`/* AZAM-PATCH:CAPTURES-ENH */`) to add **`Download PCAP`** per capture tab, **`Stop All`**, and **`Active` count pill** (with clean `--check` and `--rollback`).
   - Patches `/opt/unetlab/scripts/pnet_validation_transport.py` (`# AZAM-PATCH:VAL-DUALSTACK`) to accept dual-stack **IPv4 + IPv6** addresses (`ping`, `trace`, `tcp connect`, `nslookup @server`) and **Jumbo MTU** payload sizes (`0..9188`), keeping strict length/charset/symlink/peer-UID bounds intact.
4. **`Azam/Patches/apply-fixes.py` & `Azam/Patches/scripts/test-suite.py`:**
   - Register `patch-native-panels.py` in `HOST_PATCH_SCRIPTS`.
   - Append `Optimization 36` verifying all native panel overlays, `captures-init.js` enhancements, `pnet_validation_transport.py` IPv6 + Jumbo MTU acceptance (and invalid command rejection), and `patch-native-panels.py --check`.

---

## 3. Verification Plan (Zero Manual Testing Needed)
1. **Offline Dry Suite (`scratch/test_np_dry.py`):**
   - Clones `captures.html`, `captures-init.js`, `pnet_validation_transport.py`, and `themes/default/index.html` into a temp sandbox: tests pre-check `!= 0` -> `--dry-run` zero writes -> apply -> `--check == 0` -> preserves `?v=azam*` tags -> `pnet_validation_transport.allowed_command` IPv6 & Jumbo 9000 MTU checks -> `--rollback` restores exact SHA-256 hashes.
   - Runs headless **Chrome CDP + Firefox Marionette** rendering synthetic fixtures for all 7 native panels (`pnq-ns`, `pnq-ai`, `pnq-lt`, `pnq-nh`, `pnq-sa`, `pnq-netem`, `pnq-roce`) + `captures.html` across **Dark**, **Light**, and **Solarized Light** themes.
2. **Deploy & Live Verify (`R9-Master` `192.168.1.23` & `R7-SAT` `192.168.1.18`):**
   - Deploy `Azam/Patches/` to `R9-Master` + `R7-SAT`, run `test-suite.py`, verify `patch-native-panels.py --check` on both VMs, and run live Chrome + Firefox Playwright/CDP/Marionette E2E against a temporary running lab verifying assets load, zero console errors, z-index/theme rules, filter/preset/export controls, and clean removal afterward.
