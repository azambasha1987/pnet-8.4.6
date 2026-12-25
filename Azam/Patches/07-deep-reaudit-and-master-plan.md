# PNetLab Go — Post-HUD/NW/PI Deep Re-Audit & Universal Master Implementation Plan

> **Audit Scope & Design Principles:** 100% universal across any PNetLab Go VM (`8.4.6+` and future `.deb` upgrades), any lab/vendor mix, every theme profile (`Dark`, `Light`, `Solarized Light`, `Nord`/`ocean-teal`, `Catppuccin`/`mint-teal`, `macOS Dark`, `High Contrast`, `High Contrast Light`), standalone or multi-host clusters, and both **Chrome** and **Mozilla Firefox**. (`R9-Master` `192.168.1.23` and `R7-SAT` `192.168.1.18` are strictly test VMs — zero VM-specific hacks or hardcoded bundle hashes.) Zero extra polling daemons; zero runtime CPU/RAM cost when modals/panels are closed.

---

## 1. Chronological Inventory of Features Implemented After Link Hover HUD, Network Watcher & Protocol Inspector

1. **`eve-pnet` `v1.2.1` – `v1.2.7`** (`83a1c54`, `a945e3e`, `28634a2`, `52ba0ec`, `20f9132`):
   - **Theme Sync & UI Overlays:** `Azam/eve-pnet/ui/loader.js`, `Azam/eve-pnet/ui/ext.css`, `Azam/eve-pnet/ui/lab-ext/{bpf-builder,firstmac,logicalmap}.js` (`configsets.js` retired onto `8.4.6` native Config Sets unless opted in), `Azam/eve-pnet/ui/main-ext/{devices-docker-ext,system-subnets,users-console-policy}.js` (`network-ipv6.js` retired onto `8.4.6` native IPv6 unless opted in)
   - **IDE-Style Resizable Split Console & Smart Consoles:** `Azam/eve-pnet/ui/console-ext/{split-workspace,smart-console}.js`
   - **Go Daemon / CLI / Installer:** `Azam/eve-pnet/go/cmd/pnet-extd/main.go`, `Azam/eve-pnet/go/cmd/pnet-extctl/main.go`, `Azam/eve-pnet/go/internal/{configsets,firstmac,logicalmap,bpfwatch,dockerext,netadmin,proxy,auth,common}/`, `Azam/eve-pnet/apply-eve-pnet.py`
2. **Topology Overlays (`03`)** (`0a43aef`, `a389cdb`):
   - `Azam/Patches/scripts/patch-topology-overlays.py`, `Azam/Patches/overlays/pnetlab-topology-overlays-enhancements.js`, `/opt/unetlab/scripts/pnet_routeoverlay.py`, `/opt/unetlab/scripts/pnet_topomap.py`, `lab-shell.*.js`, `pnetlab-topology-overlay.css`
3. **BGP Best-Path Finder / Waterfall (`04`)** (`03e9958`):
   - `Azam/Patches/scripts/patch-bgp-waterfall.py`, `Azam/Patches/overlays/pnetlab-bgp-waterfall-enhancements.js`, `/opt/unetlab/scripts/pnet_bgpparse.py`, `pnetlab-bgp-waterfall.css`
4. **Rack View (`05`)** (`9796788`):
   - `Azam/Patches/scripts/patch-rack-view.py`, `Azam/Patches/overlays/pnetlab-rack-view-enhancements.js`, `/opt/unetlab/scripts/pnet_racklayout.py`, Rack View island chunk (`chunk.*.js` containing `pnq-rack-panel`), `pnetlab-topology-overlay.css`
5. **Remaining Native Panels, Dual-Stack/Jumbo Validation & Web Captures (`06`)** (`ecf80f3`):
   - `Azam/Patches/scripts/patch-native-panels.py`, `Azam/Patches/overlays/pnetlab-native-panels.css`, `Azam/Patches/overlays/pnetlab-native-panels-enhancements.js`, `/opt/unetlab/scripts/pnet_validation_transport.py`, `/opt/unetlab/html/console/{captures-init.js,captures.html}`

---

## 2. Deep Re-Audit Findings (Code + Live Chrome CDP & Firefox Marionette)

### 2.1 Rack View (`05`) — 5 Confirmed Bugs & Gaps (`RK-V2-BUG-01` .. `RK-V2-BUG-05`)

1. **`RK-V2-BUG-01` — Light / Solarized Light Theme Mismatch & Unreadable SVG Exports (Live Verified):**
   - `Bt(t)` inside the native Rack View chunk (`chunk.g5ek2KAZ.js`) opens `"Open in tab"` with `<body style="...background:#0f1115...">`, ignoring active Light / Solarized Light modes.
   - `Download SVG` in `pnetlab-rack-view-enhancements.js` clones inline CSS classes/vars with `#e6edf3` white unit labels and **no canvas background `<rect>`**, making exported `.svg` files unreadable on Light desktop viewers, Confluence, or Word.
   - `pnetlab-topology-overlay.css` (`/* AZAM-PATCH:RK-CSS */`) hardcodes Light backgrounds to `#ffffff`/`#f8fafc` (`rgb(255,255,255)` / `rgb(248,250,252)` live) instead of inheriting `--pnq-panel-bg` / Solarized Light `#fdf6e3` parchment, and leaves `.rv-port-free` rendered as dark `rgb(21, 23, 28)` (`#15171c` live), `.rv-rail` `#3a3d44`, and `.rv-remove` `#2a1416`.
2. **`RK-V2-BUG-02` — Patch Cables Have Zero Hover Tooltips (`cablesWithTitle: 0`, Live Verified):**
   - `path.rv-cable` SVG elements lack `<title>` tooltips showing `SrcNode:Port ↔ DstNode:Port (VLAN / scope)` (verified live on `1-Scenario-1.unl`: `totalCables: 2, cablesWithTitle: 0`).
3. **`RK-V2-BUG-03` — Fragile `latestRackData` Dependency & Missing `Reset` / `Export JSON` Controls:**
   - `Auto-Group by Role` in `pnetlab-rack-view-enhancements.js` relies strictly on intercepting `window.fetch` when `/pnq-overlay.php` fires; if stale/missed, clicking `Auto-Group by Role` silently does nothing. Also lacks **`Reset / Unassign All`** and **`Export JSON`** buttons (live bar only has `Auto-Group by Role`, `Download SVG`, `Copy MD`), and moving the last node out of a custom rack leaves orphan/inconsistent rack state.
4. **`RK-V2-BUG-04` — Management Interfaces Collide Into Data Slot `0`/`1` (`pnet_racklayout.py`):**
   - Management interfaces (`mgmt0`, `fxp0`, `em0`, `Management1`) extract `0` or `1` into the same slot sequence as `Eth1/1` / `ge-0/0/0`, causing port collisions instead of sorting management ports into a dedicated rightmost/management bay.
5. **`RK-V2-BUG-05` — Security, SD-WAN, Controller & Server Template Gaps (`pnet_racklayout.py`):**
   - `classify()` omits `ftd7`, `fmc7`, `pfsense`, `opnsense`, `c9800cl`/`wlc`, `catvedge`/`vmanage`/`vsmart`/`vbond`, `catc8k`, `ise`, `bigip`, and `win*`, classifying all of them generically as `"Node"`.

### 2.2 Topology Overlays (`03`) — 5 Confirmed Bugs & Gaps (`OV-V2-BUG-01` .. `OV-V2-BUG-05`)

1. **`OV-V2-BUG-01` — Stopped Ghost Nodes Remain in `#pnq-ov-root`:**
   - `ensureRootRefresh()` in `pnetlab-topology-overlays-enhancements.js` appends newly started running nodes to `#pnq-ov-root`, but never removes nodes that have stopped or been wiped since initial open.
2. **`OV-V2-BUG-02` — Stale `latestResult` & Static `Paths / Costs` Drawer:**
   - Clicking `Clear`, `< back`, or switching roots does not reset `latestResult`, and leaving the `Paths / Costs` drawer open while switching overlays/prefixes displays stale edge/distance data until manually toggled closed and reopened.
3. **`OV-V2-BUG-03` — Missing `Escape`-to-Close Support (Live Verified):**
   - Live Chrome check `NATIVE_PANELS.overlays.closedOnEsc` returned **`false`** because `.pnq-ov-panel` has no `Escape` key handler.
4. **`OV-V2-BUG-04` — Hardcoded `#ffffff` Overrides Break Solarized Light Canvas:**
   - Hardcoded `#ffffff` Light overrides in `pnetlab-topology-overlays-enhancements.js` / `pnetlab-topology-overlay.css` override `var(--pnq-panel-bg)` and clash with Solarized Light (`#fdf6e3` / `#eee8d5`).
5. **`OV-V2-BUG-05` — Panel Maximize/Restore & Resize Clamp:**
   - Adding a `⤢` Maximize/Restore button in `.pnq-ov-p-head` and clamping viewport drag height/width avoids cramped long prefix/cost tables.

### 2.3 BGP Waterfall (`04`) — 4 Confirmed Bugs & Gaps (`BW-V2-BUG-01` .. `BW-V2-BUG-04`)

1. **`BW-V2-BUG-01` — Stale `.bw-enh-precheck` Warning Across Prefix Switches:**
   - `enhanceWaterfallView()` in `pnetlab-bgp-waterfall-enhancements.js` creates `.bw-enh-precheck` only when `!existingPre`. Switching from a prefix with unreachable (`valid === false`) paths to a clean prefix or another prefix with different invalid paths keeps the old warning text / fails to update or hide `.bw-enh-precheck`.
2. **`BW-V2-BUG-02` — Early-Fetch Race for `latestTable` / `latestPath`:**
   - If the modal chunk fetches before the `window.fetch` wrapper installs or reuses cached component data, Search/Export lack structured JSON; add DOM fallback extraction when cached JSON isn't captured.
3. **`BW-V2-BUG-03` — Solarized Light Contrast Override:**
   - Hardcoded `#ffffff` Light overrides break Solarized Light parchment (`#fdf6e3`); inherit `--pnq-panel-bg`, `--pnq-head-bg`, and `--pnq-panel-fg` uniformly across all Light/Dark profiles.
4. **`BW-V2-BUG-04` — Viewport Drag & Keyboard `Esc` Inside Inputs:**
   - Clamp modal width/height & `top >= 58px` on window resize and restore, and allow `Esc` to close cleanly (or clear search first if focused in `.bw-enh-search`, then close on second `Esc`).

### 2.4 Remaining Native Panels, Validation & Web Captures (`06`) — 6 Confirmed Bugs & Gaps (`NP-V2-BUG-01` .. `NP-V2-BUG-06`)

1. **`NP-V2-BUG-01` — RoCE Lab `#pnq-roce-summary` 15s Poll Wipes Out Injected Filter & Copy Button:**
   - Live `chunk.CB-H80Qq.js` function `j()` (run on `setInterval(F, 15e3)`) replaces `#pnq-roce-summary`'s `innerHTML`, erasing `.pnq-np-input` and `Copy Inventory` injected inside `#pnq-roce-summary` while `modal.dataset.npEnh === '1'` blocks re-injection. Move controls into a persistent sibling `.pnq-np-bar.pnq-roce-toolbar` directly after `#pnq-roce-summary`, re-apply active search filter on `#pnq-roce-inventory` mutations, and add **Copy Evidence** inside `#pnq-roce-run`.
2. **`NP-V2-BUG-02` — `#pnq-nh-panel` Wrong Close Selector `#pnq-nh-close` (Live Verified):**
   - Live DOM inspection on `R9-Master` showed Message History's close button is `<button type="button" class="pnq-nh-iconbtn" title="Close" aria-label="Close">×</button>` (no `#pnq-nh-close` ID!). Fix `pnetlab-native-panels-enhancements.js` Escape table selector to `.pnq-nh-iconbtn[aria-label="Close"]`.
3. **`NP-V2-BUG-03` — `#pnq-netem-panel` Stale Reorder Warning on Svelte `Clear`:**
   - Svelte's `Clear` button calls `L(true)` to reset reactive store state without firing DOM `input` events on child `<input>` elements, potentially leaving `.pnq-np-warn` visible after clearing. Hook `.clear` clicks with a microtask/timer re-check (`checkReorderWarn`) and ensure Preset status feedback (`Applied preset` / `Cleared`).
4. **`NP-V2-BUG-04` — `.pnq-ns-panel` Missing Numeric `Avg` Readout & Double-Fetch Refresh:**
   - Add numeric `Avg` readout derived from rendered SVG polyline coordinates/labels alongside `Peak` & point count (`meta`), and add clean visual spin + single-range refresh feedback.
5. **`NP-V2-BUG-05` — `captures-init.js` `Download PCAP` Container Boot Race:**
   - Clicking `Download PCAP` during the ~1–3s `pnet-capture-web` startup window (before `console.html?capture=1` mounts `iframe[src*="/console/http/"]`) only flashes `"Starting..."` and abandons the download. Add cancelable short poll/auto-trigger (up to 6s with live feedback) once the inner HTTP proxy iframe mounts, plus keep theme tokens synced cleanly.
6. **`NP-V2-BUG-06` — Theme-Token Alignment & Multi-Theme Check Guard (`patch-native-panels.py` + `pnetlab-native-panels.css`):**
   - Ensure `patch-native-panels.py`, `patch-rack-view.py`, `patch-bgp-waterfall.py`, and `patch-topology-overlays.py` only inject overlays into full topology theme directories containing `index.html` + `islands/js/` (skipping legacy `adminLTE` skin cleanly).

### 2.5 `eve-pnet` `v1.2.1–v1.2.7` UI, Split Console & Backend — 9 Confirmed Bugs & Gaps (`EP-V2-BUG-01` .. `EP-V2-BUG-09`)

1. **`EP-V2-BUG-01` — `loader.js` & `ext.css` Ignore `solarized-light` and Appliance Theme Profiles (Live Verified!):**
   - Live CDP on both `/lab/topology` and `/console/console.html` proved that in **Solarized Light** (`data-theme="light"`, `data-theme-profile="solarized-light"`), `console.html`'s native body background was `rgb(253, 246, 227)` while `#ep-split-toolbar` and `.ep-modal` painted stark white `rgba(255, 255, 255, 0.95)`!
   - Root cause: `detectHostTheme()` in `loader.js` only reads `data-theme` and `.pnq-dark`, ignoring `data-theme-profile` (`solarized-light`, `ocean-teal` Nord, `mint-teal` Catppuccin, `high-contrast`, `high-contrast-light`), and its `MutationObserver` only observes `['class', 'data-theme']` (omitting `'data-theme-profile'`). Also `loader.js` never exposed `window.__evePnetLoader`.
2. **`EP-V2-BUG-02` — `logicalmap.js` Opens `?nodes=` (Plural) Instead of `?node=` + Lacks Client URL Scheme Check:**
   - Line 138 opens `/console/console.html?nodes=${id}` (combined list instead of target node tab) and line 136 opens `hs.url` without validating `^https?://`.
3. **`EP-V2-BUG-03` — `bpf-builder.js` TAP Index Assumption & Broken `/pnq-prototrace.php` Tab Link:**
   - Line 61 derives TAP index from array iteration key instead of `ifObj.id` (`vunl<sess>_<ifObj.id>`), and line 168 calls `window.open('/pnq-prototrace.php?network_id=...', '_blank')` even though `/pnq-prototrace.php` is a JSON POST API, not an HTML page.
4. **`EP-V2-BUG-04` — `configsets.js` Unhandled Async Errors & Missing `Enter`/`Esc` in `promptInline`:**
   - `apply`, `live_push`, `diff`, `rename`, `delete` omit `try/catch` UI error handling; `promptInline` lacks `Enter` submit / `Escape` cancel.
5. **`EP-V2-BUG-05` — `firstmac.js` Missing `try/catch` UI Errors & `"Clear Node"` Unpin Action:**
   - `genOne`, `save`, `sync` omit `try/catch` user feedback, and users cannot clear a node's pinned MAC overrides from the modal.
6. **`EP-V2-BUG-06` — `split-workspace.js` Layout Persistence & Clean Console Integration:**
   - Persist chosen split layout (`1x1`, `1x2`, `2x1`, `1+2`, `2x2`) in `localStorage` per lab/session, keep `.ep-split-cell-hdr select` cleanly themed under all 8 appliance profiles, and guard pane restoration when tabs close or reorder.
7. **`EP-V2-BUG-07` — `smart-console.js` Diff Pane Picker/Empty State, Trigger Delete/Regex Validation, and Broadcast Reliability:**
   - `openDiffDrawer()` hardcodes `panes[0]` vs `panes[1]` (no `<select>` dropdowns when >2 panes are open), shows an empty scroll box when `ops.length === 0`, and lacks `Refresh`, `Changes Only`, and `Copy Diff` buttons.
   - `openTriggersDrawer()` appends append-only JSON without per-rule `Delete ×` buttons, client-side `new RegExp()` syntax validation, or error reporting.
   - `openBroadcastDrawer()` should pair `InputEvent('input', { inputType: 'insertText', data: ch })` / `\r` dispatch cleanly across both Chrome and Firefox alongside `Ctrl+Enter` shortcut.
8. **`EP-V2-BUG-08` — `main-ext` Navigation Consistency:**
   - In live Chrome navigation across `#/devices -> #/network -> #/system -> #/users`, `#eve-pnet-main-pill` accumulated buttons in visit order instead of deterministic placement. Load & register main admin actions cleanly regardless of initial hash route.
9. **`EP-V2-BUG-09` — `configsets.go` `PushLiveTelnet` JSON Result Inspection:**
   - `pnet-pushconfig.py` prints `{"ok":false,...}` while exiting `0` when IOS config lines report CLI syntax errors (`line 265`). Parse JSON `ok` field inside `PushLiveTelnet` so failed console pastes are accurately surfaced as `OK: false`.

---

## 3. Universal Implementation Plan (`Azam/Patches/` + `Azam/eve-pnet/`)

### 3.1 `Azam/Patches/` Upgrades
1. **`Azam/Patches/overlays/pnetlab-rack-view-enhancements.js` + `Azam/Patches/scripts/patch-rack-view.py`:**
   - Expose `window.__pnqRkEnhancer` alongside `window.__pnqRackEnhancer` for consistent diagnostics.
   - Fix `Bt(t)` in Rack View island chunk to inherit active Light/Dark/Solarized background instead of `#0f1115`, add `<title>` tooltips (`SrcPort ↔ DstPort (scope)`) on every `path.rv-cable`, embed theme-aware `<rect>` backdrop in `Download SVG`, fix Light + Solarized Light free-port/rail/delete CSS colors, add **`Reset`** (`Unassign All`) & **`Export JSON`**, and fix `Auto-Group by Role` DOM fallback.
   - Update `/opt/unetlab/scripts/pnet_racklayout.py`: dedicated management bay ordering for `mgmt*`/`fxp*`/`em*`/`Management*` + extend `classify()` for `ftd7`, `fmc7`, `pfsense`, `opnsense`, `c9800cl`/`wlc`, `catvedge`/`vmanage`/`vsmart`/`vbond`, `catc8k`, `ise`, `bigip`, `win*`, plus unit tests in `_selftest()`.
2. **`Azam/Patches/overlays/pnetlab-topology-overlays-enhancements.js` + `Azam/Patches/scripts/patch-topology-overlays.py`:**
   - Purge stopped nodes in `ensureRootRefresh()`, reset `latestResult` cleanly on `Clear` / `< back`, auto-refresh open `Paths / Costs` drawer, add `Escape`-to-close & `⤢` Maximize/Restore, and replace hardcoded `#ffffff` Light rules with `var(--pnq-panel-bg)` + Solarized Light tokens.
3. **`Azam/Patches/overlays/pnetlab-bgp-waterfall-enhancements.js` + `Azam/Patches/scripts/patch-bgp-waterfall.py`:**
   - Dynamically update or remove `.bw-enh-precheck` on every prefix/router switch, add DOM extraction fallback if early fetch completed before wrapper hook, align Light/Solarized CSS variables, and harden viewport drag bounds + `Esc` behavior.
4. **`Azam/Patches/overlays/pnetlab-native-panels.{css,js}` + `Azam/Patches/scripts/patch-native-panels.py`:**
   - Move RoCE search & `Copy Inventory` into persistent sibling `.pnq-roce-toolbar` + add `Copy Evidence` in Run Pair results; fix `#pnq-nh-panel` close selector to `.pnq-nh-iconbtn[aria-label="Close"]`; clear NetEm warning on `.clear` click; compute numeric `Avg` in `.pnq-ns-panel`; add cancelable container-boot retry on `captures-init.js` `Download PCAP`; skip legacy `adminLTE` skin cleanly when patching themes.
5. **Update `Azam/Patches/scripts/test-suite.py`:** Extend Tests 33–36 assertions to verify every V2 fix above (`cablesWithTitle`, new `classify()` appliances, mgmt slot separation, RoCE sibling toolbar, NH close selector, etc.).

### 3.2 `Azam/eve-pnet/` Upgrades (`v1.3.0-8.4.6`)
1. **`Azam/eve-pnet/ui/loader.js` & `Azam/eve-pnet/ui/ext.css`:**
   - Watch `data-theme-profile` alongside `class` & `data-theme`, expose `data-ep-profile` + `window.__evePnetLoader`, define clean CSS custom properties for `solarized-light`, `ocean-teal`, `mint-teal`, `high-contrast`, and `high-contrast-light`, and retire default `GAP-07` (`network-ipv6.js`) mount in favor of `8.4.6` native `pnet0` IPv6 (`eve_pnet_legacy_ipv6='1'` opt-in).
2. **`Azam/eve-pnet/ui/lab-ext/{logicalmap,bpf-builder,lab-ext,firstmac}.js`:**
   - Fix `logicalmap.js` `?node=` single-tab query + `^https?://` client guard.
   - Fix `bpf-builder.js` `ifObj.id` TAP resolution & replace dead `_blank` `/pnq-prototrace.php` link with safe JSON trace trigger / Protocol Inspector guide.
   - Retire default `GAP-01` (`configsets.js`) pill onto `8.4.6` native Config Sets (`eve_pnet_legacy_configsets='1'` opt-in).
   - Add `try/catch` + `"Clear Node"` button in `firstmac.js`.
3. **`Azam/eve-pnet/ui/console-ext/{split-workspace,smart-console}.js`:**
   - Persist split layout mode cleanly; upgrade Diff drawer with Left/Right pane `<select>`, `Refresh`, `Changes Only`, `Copy Diff`, and empty-state copy; upgrade Custom Triggers with per-rule `Delete ×`, regex syntax validation, and error feedback; harden Broadcast multi-browser dispatch.
4. **`Azam/eve-pnet/ui/main-ext/` & `Azam/eve-pnet/apply-eve-pnet.py`:**
   - Scope `system-subnets.js` (`GAP-06`) to `nat0` customization + collision scan alongside `8.4.6` native `docker_net`/`wg_net`, and auto-detect `role = satellite` from `/etc/pnetlab/role.conf`.

---

## 4. Automated Zero-Manual-Test Verification Plan

1. **Offline & Unit Verification:**
   - `go test ./...` inside `eve-pnet/go` + cross-compile `bin/pnet-extd` & `bin/pnet-extctl`.
   - Run sandboxed `--dry-run`, `--apply`, `--check`, and `--rollback` checks on all `Azam/Patches` (`patch-topology-overlays.py`, `patch-bgp-waterfall.py`, `patch-rack-view.py`, `patch-native-panels.py`) and `Azam/eve-pnet/test-eve-pnet.py --dry`.
   - Run Python parser self-tests (`pnet_racklayout.py`, `pnet_bgpparse.py`, `pnet_routeoverlay.py`, `pnet_validation_transport.py`).
   - Run headless **Chrome CDP + Firefox Marionette** offline fixture suite covering Solarized Light, Light, Dark, Split Console Diff/Triggers/Broadcast, Rack SVG tooltips/Light export, Overlays Esc/Refresh, BGP Precheck updates, and RoCE 15s refresh persistence.
2. **Cluster Deploy & Live Chrome + Firefox E2E (`R9-Master` + `R7-SAT`):**
   - Deploy `Azam/eve-pnet` + `Azam/Patches` cleanly to `R9-Master` (`192.168.1.23`) and `R7-SAT` (`192.168.1.18`), run `test-suite.py` (`36/36 PASS`) and all `--check` flags (`rc=0` zero drift).
   - Run live **Chrome CDP + Mozilla Firefox Marionette** E2E on `https://192.168.1.23` against a temporary test lab (cleanly deleted afterward) + `1-Scenario-1.unl`, verifying zero console errors, Solarized Light toolbar/modal colors, `?node=` console open, Split Console Diff, Rack View SVG `<title>` tooltips, Overlays `Esc` close, NH `Esc` close, RoCE persistence >15s, and NetEm preset/clear behavior.
