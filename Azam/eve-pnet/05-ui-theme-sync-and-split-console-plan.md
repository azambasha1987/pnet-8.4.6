# Implementation Plan: Full Theme Sync (`Dark` / `Light` / `Solarized`) & Resizable IDE-Style Split Console (`eve-pnet/`)

**Selected UI Upgrades:**
1. **Full Light / Dark / Solarized Light Theme Sync** across all `eve-pnet` modals, cards, inputs, drawers, and toolbars.
2. **Resizable IDE-Style Split Console Panes** (draggable horizontal/vertical resize gutters with `62% | 38%` live ratio HUD, OS color-coded tab chips, active pane focus border, per-pane **`⤢` Maximize/Restore**, and non-overlapping slide-in **Smart Filter** side dock).

**Reference Mockup:** [ui_theme_sync_and_split_console_mockup_1798083277549.jpg](file:///C:/Users/azamb/.gemini/antigravity/brain/12d7a223-c806-439d-b329-5873148cfa03/ui_theme_sync_and_split_console_mockup_1798083277549.jpg)  
**Architecture:** **100% Pure Vanilla ES2022 JS + CSS** inside `Azam/eve-pnet/ui/` (**`0` new Go endpoints, `0 MB` permanent server RAM, `0.0%` server CPU**), zero disk edits to `Azam/Patches/`, `lab-shell.*.js`, or `index.html`.

---

## 1. Part A — Full Theme Sync (`Dark` / `Light` / `Solarized Light`)

### 1.1 Semantic CSS Token System (`eve-pnet/ui/ext.css`)
Currently `.ep-modal`, `.ep-card`, `.ep-pillbar`, `.ep-split-toolbar`, `.ep-split-cell`, and `.ep-smart-drawer` hardcode flat dark colors (`#0f172a`, `#1e293b`, `#0b1220`), which clash visually when PNetLab runs in **Light** or **Solarized Light** mode. Replace all hardcoded container/input/button colors with semantic custom properties scoped cleanly via `html[data-ep-theme="dark" | "light" | "solarized-light"]`:

| Token | `dark` | `light` | `solarized-light` |
| :--- | :--- | :--- | :--- |
| `--ep-surface` | `rgba(15, 22, 32, 0.94)` | `rgba(255, 255, 255, 0.95)` | `rgba(253, 246, 227, 0.96)` (`#fdf6e3`) |
| `--ep-surface-nested` | `rgba(30, 41, 59, 0.72)` | `#f1f5f9` | `#eee8d5` |
| `--ep-input-bg` | `#0b1220` | `#ffffff` | `#f8f1dc` |
| `--ep-border` | `rgba(148, 163, 184, 0.28)` | `#cbd5e1` | `#dcd3b6` |
| `--ep-border-accent` | `rgba(56, 189, 248, 0.55)` | `rgba(37, 99, 235, 0.55)` | `#268bd2` |
| `--ep-text` | `#f8fafc` | `#0f172a` | `#586e75` |
| `--ep-text-muted` | `#94a3b8` | `#475569` | `#839496` |
| `--ep-primary-bg` | `#2563eb` (`#0284c7` hover) | `#2563eb` (`#1d4ed8` hover) | `#268bd2` (teal `#2aa198` active switches) |
| `--ep-primary-text` | `#ffffff` | `#ffffff` | `#fdf6e3` |
| `--ep-shadow` | `0 16px 40px rgba(0, 0, 0, 0.55)` | `0 14px 34px rgba(15, 23, 42, 0.14)` | `0 14px 32px rgba(88, 110, 117, 0.18)` |

* **Unified Frosted Styling:** Apply `backdrop-filter: blur(10px)` + `border-radius: 10px` consistently across `.ep-modal`, `.ep-pillbar`, `.ep-smart-drawer`, and `.ep-split-toolbar` to match the Compact `4E-4` HUD.
* **4E-4 Link HUD Theme Alignment:** Keep high-contrast frosted legibility across Dark, Light (`#ffffff` frosted card / `#0f172a` ink / `#cbd5e1` hairline), and Solarized Light (`#fdf6e3` card / `#586e75` ink).

### 1.2 Dynamic Theme Sync Controller (`eve-pnet/ui/loader.js`)
* Add exported `detectHostTheme()` and `applyEpTheme(override?)`:
  1. Checks explicit user override in `localStorage.getItem('ep_theme_mode')` (`auto | dark | light | solarized-light`), defaulting to `auto`.
  2. In `auto` mode, reads PNETLab's active theme signals (`data-theme` / `body.className` / `localStorage` `pnq_theme` / CSS computed `background-color` luminance of `document.body` so Solarized `#fdf6e3`, Light `L > 0.72`, and Dark `L <= 0.72` resolve accurately on every route: `/main/`, `/themes/`, and `/console/`).
  3. Sets `document.documentElement.setAttribute('data-ep-theme', resolved)`.
* Bind one lightweight `MutationObserver` on `document.documentElement` & `document.body` (`attributes: ['class', 'data-theme', 'style']`) plus a `storage` listener so switching PNETLab's theme or clicking **`Theme Sync`** in the split console toolbar updates every open modal, tab chip, and drawer instantly (`< 1 ms`).

---

## 2. Part B — Resizable IDE-Style Split Console Panes

All console workspace improvements live inside `eve-pnet/ui/console-ext/split-workspace.js`, `smart-console.js`, and `ext.css` with **zero DOM destruction on existing WebSockets**:

### 2.1 Draggable Horizontal & Vertical Split Gutters (`62% | 38%`)
* Replace static `grid-template-columns: 1fr 1fr` CSS classes with explicit CSS custom properties on `#ep-split-grid` (`--ep-col-ratio: 62%`, `--ep-row-ratio: 50%`).
* Mount sleek `6 px` interactive gutter elements (`.ep-split-gutter-v` / `.ep-split-gutter-h`) with subtle centered grip dots (`⋮` / `⋯`) and hover accent bar.
* **Pointer Drag Engine (`requestAnimationFrame`-throttled):**
  - Clamps split ratio between `20%` and `80%` so no terminal collapses invisibly.
  - Displays a floating micro percentage badge (**`62% | 38%`**) centered near the pointer during drag.
  - Persists per-layout ratios cleanly in `localStorage` (`ep_split_ratios_v1`).
  - Double-clicking any gutter snaps immediately back to `50% | 50%`.
  - Dispatches debounced `window.dispatchEvent(new Event('resize'))` so `xterm.js` FitAddon and `noVNC` refit cleanly without frame drops.
* **Asymmetric Stacked Support (`2x2` or `1x2` + Docked Capture):** When docking `pnet-capture` alongside `1x2` CLI terminals, support an optional stacked right-column split (`1+2` / `62%` main left router, `38%` right stacked `leaf-s2` CLI + `pnet-capture` bottom pane with an independent horizontal resize gutter).

### 2.2 OS Color-Coded Tab Chips & Active Pane Focus
* Add `classifyConsoleOS(label, nodeMeta)` mapping router names/templates cleanly to status dot colors:
  - Cyan (`#38bdf8`): Arista `EOS` / Cisco `IOS` / `IOS-XR` / `NX-OS`
  - Emerald (`#22c55e`): Juniper `Junos` (`vsrx`, `vmx`, `vjunosevo`)
  - Amber (`#f59e0b`): Firewalls (`ASAv`, `FTD`, `PaloAlto`, `FortiGate`)
  - Violet (`#a78bfa`): Desktop / GUI (`VNC`, `RDP`, `Windows`)
  - Sky (`#60a5fa`): Linux / NetDevOps / FRR / Docker
  - Rose (`#fb7185`): Packet Capture (`pnet-capture`)
* Inject `<span class="ep-os-dot">` onto both `.ctab` console tabs and `.ep-split-cell-head` headers.
* Clicking, focusing, or dropping a tab onto any `.ep-split-cell` marks `.is-active` (`2px` `--ep-border-accent` border highlight) and updates `ep_console_active_node` so any open lab window's `4E-4` Console Focus Sync highlights matching pinned wires.

### 2.3 Per-Pane `⤢` Maximize / Restore (`Zero WebSocket Drop`)
* Add compact icon buttons to every `.ep-split-cell-head`:
  - Quick pane search icon (`⌕` opens Filter docked to *that* pane).
  - **`⤢` Maximize / Restore toggle** (`title="Maximize pane (Esc to restore)"`).
  - `×` Clear / Undock button.
* **How Maximize Works Safely:** Adds `#ep-split-grid.has-max` + `.ep-split-cell.is-maximized` (`display: none` on sibling `.ep-split-cell` wrappers only — **never removes `.ctab-pane` from the DOM**, preserving every active Telnet/SSH/VNC WebSocket 100%). Pressing `⤢` again or `Esc` restores sibling panes and exact `localStorage` split ratios.

### 2.4 Non-Overlapping Slide-In Smart Filter & Tools Side Dock (`smart-console.js`)
* Wrap `#ep-split-grid` + `.ctabs-panes` inside a flex workspace row (`#ep-console-stage { display: flex; flex: 1; min-height: 0; }`).
* Update `createDrawer(title)` in `smart-console.js` so on desktop (`>= 960 px` viewport width) opening **Filters & Presets**, **Split Diff**, **Broadcast**, **Custom Triggers**, or **VNC Controls** slides in `.ep-smart-drawer` cleanly as a **`300–340 px` docked right column** beside `#ep-split-grid`—compressing the terminal panes proportionally via flexbox rather than obscuring right-hand CLI panes (`< 960 px` falls back gracefully to a floating drawer).
* Trigger `window.dispatchEvent(new Event('resize'))` on drawer open/close so `xterm.js` columns automatically re-fit the narrower width cleanly.

---

## 3. Target Files Inside `eve-pnet/`

| File | Language | Responsibility |
| :--- | :--- | :--- |
| `eve-pnet/ui/ext.css` | **Pure CSS** | Semantic `--ep-*` variables for `dark` / `light` / `solarized-light`, unified frosted styling, `.ep-split-gutter-*` tracks & percentage pill, `.ep-os-dot` chips, `.ep-split-cell.is-maximized`, `#ep-console-stage` docked side drawer. |
| `eve-pnet/ui/loader.js` | **Vanilla ES2022 JS** | `detectHostTheme()`, `applyEpTheme()`, `MutationObserver` + `storage` live theme sync across `/main/`, `/themes/`, and `/console/`. |
| `eve-pnet/ui/console-ext/split-workspace.js` | **Vanilla ES2022 JS** | Draggable H/V gutters with ratio persistence & `62% | 38%` badge, OS color chip classifier, active pane focus tracking, `⤢` zero-drop maximize/restore, `Theme Sync` button, `1+2` stacked capture layout. |
| `eve-pnet/ui/console-ext/smart-console.js` | **Vanilla ES2022 JS** | Docked flex side-column mounting inside `#ep-console-stage` + active-pane filter targeting + theme-synced diff colors. |
| `eve-pnet/test-hud-e2e.py` & `eve-pnet/test-eve-pnet.py` | **Python + Chrome CDP** | Extended dry (`--dry`) & live (`--live`) automated CDP verification for theme tokens, gutter dragging, maximize toggle, OS color chips, and docked drawer reflow. |

---

## 4. Verification Matrix (100% Automated — Zero Manual Checks)

### 4.1 Stage 1 — Automated Dry Verification (`py -3 eve-pnet/test-eve-pnet.py --dry`)
* **Manifest & Syntax Check:** Verify ES syntax on `loader.js`, `split-workspace.js`, `smart-console.js`, plus clean `eve-pnet-manifest.json` SHA-256 verification and sandboxed `--apply -> --check -> --rollback`.
* **Offline Headless Chrome CDP UI Harness (`test-hud-e2e.py --dry`):**
  1. **Theme Contrast & Sync Check:** Mount `.ep-modal`, `.ep-card`, `.ep-split-toolbar`, `.ep-split-cell`, and `.ep-smart-drawer`; toggle `dark` -> `light` -> `solarized-light` and assert computed `backgroundColor` & `color` match expected tokens (light surface luminance `> 0.85` on `light`, warm `#fdf6e3` on `solarized-light`, zero leftover `#0f172a` panels).
  2. **Draggable Gutter Ratio & Persistence:** Open `1x2` split grid with mocked panes, perform real Chrome CDP mouse drag on `.ep-split-gutter-v`, assert left cell width shifts from `50%` to `~62%` (`±2%`), percentage pill reads `62% | 38%`, ratio persists in `localStorage`, and double-click resets to `50% | 50%`.
  3. **OS Color Chip & Active Focus:** Verify `.ep-os-dot` assigns distinct semantic colors for `spine-s1 (EOS)`, `leaf-s2 (Junos)`, `fw-1 (ASAv)`, `win-host (VNC)`, and `pnet-capture`.
  4. **Zero-Drop `⤢` Maximize / Restore:** Record DOM node identity (`paneEl === restoredPaneEl`) and `xterm` canvas buffer before clicking **`⤢`**, assert maximized pane fills `> 95%` workspace width while sibling cell is hidden (not removed), then restore with `Esc` and verify identical DOM object & `62% | 38%` ratio.
  5. **Docked Slide-In Filter Drawer Reflow:** Click `Filters & Presets` at `1280px` width -> assert `#ep-split-grid` bounding rect shrinks cleanly (`width <= 980px`) alongside `.ep-smart-drawer` with `0 px` horizontal overlap between `.ep-split-grid` and `.ep-smart-drawer`.

### 4.2 Stage 2 — Automated Live VM E2E (`R9-Master 192.168.1.23` + `R7-SAT 192.168.1.18`)
* Deploy updated `eve-pnet` bundle (`apply-eve-pnet.py --apply`), verify `GET /api/ext/health` = `ok`, `GET /api/health` = `overall: "ok"`, and `pnet-extd` remains `< 15 MiB` RSS / `0.0%` idle CPU.
* Drive real Chrome CDP against multi-router HTML5 consoles on `https://192.168.1.23`:
  - Open `1x2` / `1+2` split view (`spine-s1` + `leaf-s2` + `Capture`), drag split gutter to `62% | 38%`, maximize `spine-s1` via `⤢`, send CLI command, restore `Esc`, open docked `Smart Filter` -> assert **`0` WebSocket drops**, intact live prompt, and `0 px` drawer overlap.
  - Switch across **Dark**, **Light**, and **Solarized Light** themes on lab & main pages and export verified live screenshots into a Desktop verification folder.
  - Update [Desktop-SAT-Jan1-Runbook.md](file:///C:/Users/azamb/Desktop/Desktop-SAT-Jan1-Runbook.md) + release archive after completion.
