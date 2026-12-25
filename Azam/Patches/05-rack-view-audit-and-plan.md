# PNetLab Go — Rack View (`/pnq-overlay.php` `action:"rack"`, `pnet_racklayout.py`, `#pnq-rack-panel`) Deep Audit & Universal Enhancement Plan

> **Audit Scope & Design Principles:** 100% universal across any PNetLab Go VM, any lab/node mix, Dark & Light/Solarized themes, standalone or cluster topologies, and future `.deb` releases (`R9-Master` and `R7-SAT` are strictly test VMs — zero VM-specific logic or hardcoded chunk hashes). Zero extra background daemons; zero overhead when Rack View is closed.

---

## 1. Code & UI Audit Findings (`pnet_racklayout.py`, `chunk.*.js` `pnq-rack-panel`, `pnetlab-topology-overlay.css`)

### 1.1 Confirmed Bugs & Gaps (`RK-BUG-01` .. `RK-BUG-05`)

1. **`RK-BUG-01` — Top-Right Chrome Collision, Off-Chrome Dragging & No `Esc` Close (`pnetlab-topology-overlay.css` & Rack Island Chunk):**
   - `#pnq-rack-panel` inherits `.pnq-ov-legend` (`z-index: 100050`), matching `#pnq-nh-pill` and `.pnq-undo-bar` (`z-index: 100050`), and its drag handler clamps `Math.max(0, ...)` rather than `>= 58px`. Dragging the Rack View window near the top-right causes `.pnq-undo-bar` and `#pnq-nh-pill` to cover `Open in tab` and `Close`.
   - Missing `Escape` key handler to close `#pnq-rack-panel` and missing `⤢` Maximize / Restore toggle.

2. **`RK-BUG-02` — Light / Solarized Theme Canvas & Inline SVG Hardcoded Dark Colors (`chunk` + `pnetlab-topology-overlay.css`):**
   - `.pnq-rack-canvas` (`pnetlab-topology-overlay.css` L339) hardcodes `background: #0f1115;`.
   - `buildSvg()` inside the Rack View chunk hardcodes dark-only hex fills directly into `<svg>` elements (`#0f1115` rack label cutout, `#e6edf3` rack title, `#262931` chassis background, `#9aa7b2` legend labels), and `"Open in tab"` (`<body style="background:#0f1115">`) ignores the user's active Light / Solarized Light theme.

3. **`RK-BUG-03` — Multi-Vendor & Container Classification Blind Spots (`pnet_racklayout.py`):**
   - `classify()` omits **`FRR`** (`frr`, `frrouting`), **`VyOS`** (`vyos`), **`Arista cEOS`** (`ceos`), **`Nokia SR Linux / SROS / TiMOS`** (`srlinux`, `sros`, `timos`, `vsim`), **`MikroTik CHR/RouterOS`** (`mikrotik`, `chr`), **`SONiC`** (`sonic`), **`Linux / Ubuntu / Debian / Alpine / NetDevOps`**, and **`VPCS`** (`vpcs`), classifying all of them identically as generic grey `("Node", "generic", None)`.
   - Multi-slot interface placement (`_port_num`): trailing-digit extraction maps `Gi1/0` (`0`) directly onto slot `0` (`Gi0/0`), so if intermediate slot-0 ports are absent, `Gi1/0` collides and lands interleaved among slot `0` ports instead of respecting `(slot, port)` order when multiple slots exist.

4. **`RK-BUG-04` — Global `localStorage` Rack Map Leaks Across Different Labs (Rack Island Chunk):**
   - Rack View stores `rack_map`, `extra` racks, and size under single un-scoped keys (`pnq_rack_map`, `pnq_rack_extra`, `pnq_rack_size`), causing rack assignments from Lab A (`node 1, 2, 3`) to leak into and overwrite Lab B (`node 1, 2, 3`).
   - Scoping keys per lab (derived cleanly from lab UUID/session path or fallback query, while migrating existing single-lab entries safely on first read) isolates every lab's rack layout.

5. **`RK-BUG-05` — Missing Auto-Arrange, Rack Filter/Search & SVG/MD/JSON Export (Rack Island Chunk):**
   - All unmapped nodes land in `Unassigned` with no **1-Click Auto-Group by Role** (`Core/Access Switches`, `WAN/Edge Routers`, `Firewalls`, `Compute & Hosts`).
   - Large 20+ node topologies lack a **Filter / Search input** (to highlight matching node units or interfaces and dim unrelated racks) and lack **`Download SVG`** / **`Copy MD`** / **`Export JSON`** buttons inside `#pnq-rack-panel`.

---

## 2. Universal Implementation Plan (`Azam/Patches/`)

### 2.1 Files to Add / Update (Strictly Inside `Azam/Patches/`)
1. **`Azam/Patches/scripts/patch-rack-view.py`** (supports `--dry-run`, `--check`, `--rollback`, `--root <dir>`):
   - **Backend (`pnet_racklayout.py`):**
     - Extend `classify()` for **FRR**, **VyOS**, **Arista cEOS**, **Nokia SR Linux / TiMOS**, **MikroTik**, **SONiC**, **Linux / Ubuntu / Alpine / NetDevOps**, and **VPCS**, preserving all existing Cisco/Arista/Juniper/Firewall classifications & border colors.
     - Refine `build_faceplate()` multi-slot handling cleanly without breaking single-slot ordinal slots `0..7` (so existing self-tests remain 100% intact while multi-slot `Gi1/0` never steals `Gi0/1`).
     - Append new self-tests covering FRR/VyOS/cEOS/SR-Linux/MikroTik/Linux/VPCS classification and multi-slot ordering.
   - **Frontend Chunk + CSS (`themes/*/islands/js/chunk.*.js` matching `"pnq-rack-panel"`, `pnetlab-topology-overlay.css`, `themes/*/index.html`):**
     - Dynamically locate any Rack View island chunk containing `"pnq-rack-panel"` (zero hardcoded chunk hashes): patch drag clamping (`top >= 58px`) and per-lab `localStorage` scoping (`pnq_rack_map::<lab>`).
     - Update `pnetlab-topology-overlay.css` (`/* AZAM-PATCH:RK-CSS */`): raise `#pnq-rack-panel` `z-index` to `100095`, make `.pnq-rack-canvas` theme-aware (`var(--pnq-input-bg)`), and add crisp Light/Solarized SVG & bar styling.
     - Deploy `Azam/Patches/overlays/pnetlab-rack-view-enhancements.js` (`?v=azamrk1`) cleanly into `themes/*/js/` and `themes/*/index.html` while preserving existing `?v=...` tags (`?v=azam3`, `?v=azampi1`, `?v=azamov1`, `?v=azambw1`).
2. **`Azam/Patches/overlays/pnetlab-rack-view-enhancements.js`** (100% Pure Vanilla JS + scoped CSS, zero runtime CPU/RAM when closed):
   - **`Auto-Group by Role` Button:** Reads node faceplates (`switch`/`router`/`firewall`/`generic`) inside `Unassigned` and populates the JSON Rack Map cleanly (`Rack-SW`, `Rack-RTR`, `Rack-FW`, `Rack-Host`) in 1 click, triggering re-render without manual dragging.
   - **Live Unit / Interface Search Box:** Highlights matching `.rv-unit` / `.rv-port[data-if]` and dims non-matching units/cables in real time.
   - **`Download SVG`, `Copy MD`, & `Export JSON` Buttons + `⤢` Maximize + `Esc` Close:** Exports portable standalone SVG (respecting Dark or Light backdrop), Markdown rack/port inventory, or Rack Map JSON.
   - **`window.__pnqRkEnhancer` hook** for offline and live Chrome + Firefox E2E verification.
3. **`Azam/Patches/apply-fixes.py` & `Azam/Patches/scripts/test-suite.py`:**
   - Register `patch-rack-view.py` in `HOST_PATCH_SCRIPTS` and add `Optimization 35` verification check.

---

## 3. Verification Plan (Zero Manual Testing Needed)
1. **Offline Dry Suite (`scratch/test_rk_dry.py`):**
   - Sandbox test against extracted `pnet_racklayout.py`, Rack View island chunk, `pnetlab-topology-overlay.css`, and `index.html`: pre `--check` != 0 -> `--dry-run` no writes -> apply -> `--check` == 0 -> preserve all prior `?v=azam-*` script tags -> `--rollback` restores exact SHA-256 hashes.
   - Run `pnet_racklayout.py` self-tests (17 original checks + FRR/VyOS/cEOS/Nokia/MikroTik/Linux/VPCS/multi-slot checks).
   - Offline headless **Chrome CDP + Firefox Marionette** test verifying `#pnq-rack-panel` `z-index >= 100095`, Light-theme SVG/canvas readability, live unit/port filter, `Auto-Group by Role`, `Download SVG`/`Copy MD` builders, `⤢` maximize, and `Esc` close.
2. **Deploy & Live Verify (`R9-Master` `192.168.1.23` & `R7-SAT` `192.168.1.18`):**
   - Run `apply-fixes.py --host-only`, `pnet_racklayout.py </dev/null`, `patch-rack-view.py --check`, and `test-suite.py` (**`35/35`**) on `R9-Master` + sync & verify on `R7-SAT`.
   - Open live **Rack View** on `https://192.168.1.23/lab/topology` in **Chrome and Firefox**, verify live `/pnq-overlay.php` (`action: "rack"`) SVG rendering (`SW-A`, `PC-1`, `SERVER-1`), test Auto-Group, Search, Light theme, `Copy MD`, and capture clean snapshots.
