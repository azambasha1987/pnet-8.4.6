# Network Watcher Deep Audit & Enhancement Implementation Plan (`Azam/Patches/`)

**Scope:** Universal bug fixes and enhancements for PNetLab Go's built-in **Network Watcher** (`/pnq-linkwatch.php`, `pnetlab-linkwatchd.py`, `lab-shell.*.js`, `pnetlab-network-watcher.css`) packaged cleanly inside `Azam/Patches/` for **any PNetLab VM, any user layout, standalone or clustered, current and future `.deb` releases**.  
**Design Rule:** Zero user-specific options, zero hardcoded VM IPs/hostnames, zero hardcoded single-build filename hashes (uses wildcard globs + regex AST/CSS matchers like existing `Azam/Patches` scripts).  
**Coexistence Guarantee:** Compatible with `pnetlab-go`, `pnet-azam-selfheal`, Apache or Pure-Go ingress, and `eve-pnet`.

---

## 1. Deep Audit Findings (Verified Live on `R9-Master` + `R7-SAT`)

### 1.1 Universal Compatibility Across Any PNetLab VM
- Works identically across **any theme** (`themes/*/index.html`, Dark, Light, Solarized, High-Contrast), **any sidebar state** (collapsed or expanded `leftmenu`), **any viewport resolution**, and **any cluster topology** (single-host VM or multi-host Master + Satellites).
- Dynamic glob targeting (`/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js`) ensures future `pnetlab-go` package upgrades re-patch automatically via `pnet-azam-postupgrade.service`.

### 1.2 What Already Works Correctly in Stock PNetLab Go
* **Kernel-Level cBPF Filtering (`pnetlab-linkwatchd.py` + `pnet_bpfcompile.py`):** Attaches classic BPF via `SO_ATTACH_FILTER` on an unbound protocol-`0` `AF_PACKET` socket before `bind()` (zero unfiltered packet race), reads kernel-stripped outer 802.1Q VLAN tags via `PACKET_AUXDATA`, bounds flood CPU via `MAX_READS_PER_TICK = 400`, supports non-destructive `SIGHUP` reload diffing without resetting surviving filter counters, and decodes L2/L3 protocols cleanly (`OSPF`, `BGP`, `EIGRP`, `IS-IS`, `VXLAN`, `MPLS`, `LLDP`, `STP/RSTP/PVST+`, `DHCP`).
* **Input Validation & Teardown (`pnetlab-webd` `/pnq-linkwatch.php`):** Rejects out-of-range `vlan_id` (`400`) and conflicting `ip_proto + proto` (`400`), resolves Master (`vunl...`) + Docker TAPs (`dockerOnly` `200`), and stops `pnet-linkwatch-*` immediately on explicit `{action: "stop"}`.
* **Sidebar & Toolbar Hooks (`lab-shell.Dbu48uSd.js`):** Both `#pnq-netwatch` in `#lab-sidebar` and `.pnq-watch-toggle` in `#pnetlab-quickbar` open Network Watcher cleanly.

### 1.3 Confirmed Bugs Found During Live Audit
| ID | Severity | Live Measurement / Evidence | Root Cause |
| :--- | :--- | :--- | :--- |
| **NW-BUG-01** | **Critical (UI)** | Panel spawns at `top: 12px; left: 190px; z-index: 20`; `#pnetlab-quickbar` covers `bottom: 58px`; **`closeBtnOverlap: true`** | `.pnq-nw-panel.svelte-lbi1xc` spawns directly underneath `#pnetlab-quickbar`, completely hiding the header's **`×` Close button** so users cannot close the panel with `×`. |
| **NW-BUG-02** | **Critical (UI)** | Measured **`srcIpWidth: 12px`** (`12 px` vertical slit!) + horizontal scrollbar inside filter list | Panel width (`340px`) is too narrow for `.pnq-nw-adv`'s single-row 6-field flex layout (`src IP`, `dst IP`, `port`, `VLAN`, `IP proto`, `proto`), crushing IP text inputs to ~12 px and overflowing horizontally. |
| **NW-BUG-03** | **High (Contrast/CSS)** | Measured **`Start` button `bg: rgb(10,132,255)` / `Stop` `bg: rgb(182,35,36)` with `fg: rgb(0, 23, 46)`** dark navy text; filter selects forced to `height: 30px` | Legacy `/themes/default/css/pnetlab-network-watcher.css` (`!important` rules) + `pnetlab-enhance-v2.css` collide with Svelte component CSS (`svelte-lbi1xc`), breaking `.pnq-nw-go` text contrast and inflating selects. |
| **NW-BUG-04** | **Medium (UX Bleed)** | Scrollbar/content clipping on left/right edges; `Pause on first draw` fades into background; `-10px` margin bleed | `.pnq-nw-motion` & `.pnq-nw-inspector` use `margin: 0 -10px`, checkbox lacks visible accent styling, and `.pnq-nw-body` horizontal overflow clips left buttons. |
| **NW-BUG-05** | **Medium (Functional)** | Strict `===` interface label check in `Me()` (`lab-shell.Dbu48uSd.js`); `180s` linger after tab close | Parallel/ECMP links fall back to `V[0]` whenever normalized TAP labels (`e0/0` vs `Ethernet0/0`) differ; closing tab without pressing `Stop` leaves `pnetlab-linkwatchd.py` running until `hb_timeout` (`180 s`). |

---

## 2. Implementation Plan Inside `Azam/Patches/`

All fixes and enhancements are packaged as an idempotent `Azam/Patches` module integrated cleanly with `apply-fixes.py`, `pnet-azam-postupgrade.service`, and `test-suite.py`.

### 2.1 New & Updated Files in `Azam/Patches/`
| File | Role |
| :--- | :--- |
| `Azam/Patches/scripts/patch-network-watcher.py` | Idempotent `--apply` / `--dry-run` / `--check` / `--rollback` patcher updating: (1) `lab-shell.*.js` (`JK` styles, `Me()` interface normalization, `pagehide`/`beforeunload` beacon teardown, quick presets & mini top-flows counter), (2) `themes/default/css/pnetlab-network-watcher.css` (neutralizes conflicting `30px` `!important` / `680px` overrides cleanly + dynamic `?v=azam-<sha8>` cache-bust on `themes/default/index.html`), and (3) `/opt/unetlab/scripts/pnetlab-linkwatchd.py` (mode-aware decode fast-path + flood/dropped telemetry). |
| `Azam/Patches/apply-fixes.py` | Registers `("patch-network-watcher.py", "Network Watcher UI/lifecycle fixes & enhancements")` in `HOST_PATCH_SCRIPTS` so `--check`, `--rollback`, `--host-only`, and APT post-upgrade reconcile run it automatically. |
| `Azam/Patches/scripts/test-suite.py` | Adds **Optimization 31: Universal Network Watcher Fixes & Telemetry** to verify patch presence and runtime health. |

---

## 3. Detailed Fix & Enhancement Specifications

### Phase 1 — Fix All 5 Confirmed Bugs
1. **Unblock Header, Quickbar & Sidebar Clearance on Any Viewport (`NW-BUG-01`):**
   - Set `.pnq-nw-panel.svelte-lbi1xc` default spawn to `top: 68px; z-index: 30` (safely clear below `#pnetlab-quickbar`), with sidebar-aware horizontal offset (`left: 190px` when `body.leftmenu` is open, `left: 64px` when collapsed) and viewport-safe `max-height: calc(100vh - 84px)`, plus clamping drag stop positions so `×` can never get trapped under top chrome on any monitor.
2. **2-Row Filter Grid + Wider Elastic Panel (`NW-BUG-02` & `NW-BUG-04`):**
   - Widen `.pnq-nw-panel.svelte-lbi1xc` to `width: 416px; max-width: calc(100vw - 96px);`.
   - Convert `.pnq-nw-adv` into a clean wrapping 2-line grid (`flex-wrap: wrap; gap: 5px; padding-left: 22px`):
     - Line 1: `src IP` & `dst IP` (`flex: 1 1 140px; min-width: 110px;`) — full IPv4/IPv6 strings legible with zero horizontal scrolling.
     - Line 2: `port`, `VLAN`, `IP proto`, `L4 proto` compactly aligned (`width` proportional, `height: 24px`).
   - Remove negative `margin: 0 -10px` bleeds and add clear `accent-color: var(--pnq-primary-btn-bg, #3c708a)` on `.pnq-nw-pause input`.
3. **Fix Button Contrast & Neutralize CSS Collisions (`NW-BUG-03`):**
   - Enforce high-contrast `.pnq-nw-go` (`color: var(--pnq-primary-btn-fg, #ffffff) !important;`) and `.pnq-nw-go--run` (`background: #b62324 !important; border-color: #da3633 !important; color: #ffffff !important;`).
   - Scope/clean legacy `pnetlab-network-watcher.css` overrides so Svelte `--pnq-*` dark/light/solarized variables govern `.pnq-nw-panel` cleanly without `height: 30px !important` bloat or navy text on dark buttons.
4. **Normalize ECMP Interface Names & Instant Tab-Close Stop (`NW-BUG-05`):**
   - Inside `Me(ie, Ae)` in `lab-shell.*.js`, apply interface canonicalization (`ethernet|eth` -> `e`, `gigabitethernet` -> `gi`, `tengigabitethernet` -> `te`, strip `.0`) before matching parallel cables so multi-link bundles light the exact wire carrying traffic.
   - Register `window.addEventListener('pagehide', ...)` calling `navigator.sendBeacon('/pnq-linkwatch.php', JSON.stringify({ action: 'stop' }))` when `To` (`watchRunning`) is true, eliminating the `180 s` orphaned socket linger on browser navigation/close.

### Phase 2 — High-Value Universal Enhancements (`#1–#9`)
1. **Asymmetric / One-Way Flow Detector (`#1`, `1-WAY →` Blackhole Alert):** Track `in` vs `out` `pps` / `last_ts` per flow inside `lab-shell` so pairs where `out > 0 && in == 0` (or reverse) for `> 3 s` on `ICMP`, `OSPF`, `BGP`, or `ARP` display a **`1-WAY`** warning pill in `Live Active Flows` and link tooltips—exposing ACL drops, missing return routes, or VLAN mismatches immediately.
2. **Inline Decoded Samples & Control-Plane Alarm Badges (`#2`):** Surface the latest decoded summary (`10.1.12.1 -> 224.0.0.5 OSPF Hello · 82B`) directly inside `Live Active Flows` even when in default `Moving dashes` mode, and badge alarms (`TCP RST`, `ICMP Unreachable`, `BGP NOTIFICATION`, `STP TCN`) with a distinct warning tint.
3. **Live `VLAN <id>` Trunk Tag Pill (`#3`):** Read `sample.vlan` (`PACKET_AUXDATA` kernel metadata) dynamically into active link chips & `Live Active Flows` so 802.1Q trunk debugging immediately confirms which VLAN tags actually traverse each wire.
4. **1-Click Escalation to Protocol Inspector / Wireshark (`#4`):** Add a micro `Inspect` / `Capture` button on each `Live Active Flows` row launching PNETLab's native `/pnq-prototrace.php` or packet capture targeted directly to that exact node, interface, and filter.
5. **Per-Filter Mute Eye Toggle (`#5`, `👁`):** Let users mute/unmute individual filter rows client-side (`opacity: 0.45`, animations hidden in `0 ms`) without deleting the filter or losing configured IP/VLAN/color criteria.
6. **15-Second Sparkline + `Peak PPS` & `Last Seen` Age (`#6`):** Maintain a `< 1 KB` client-side ring buffer per active link showing a tiny sparkline (`▁▃▇▂`), `peak pps`, and `last seen` age (`2s ago`), plus **`Reset`** and **`Copy Summary`** buttons so brief ping/convergence bursts are never missed.
7. **Cluster / Host Transparency Indicator (`#7`):** Read `Hosts` / node `cluster_host` status in the panel status bar so users running multi-host PNetLab clusters immediately see whether selected links sit on the local Master TAPs or span remote Satellite hosts.
8. **Save / Load JSON Filter Profiles (`#8`):** Export and import multi-filter sets via lightweight JSON copy/paste or named `localStorage` slots (`Default`, `BGP Debug`, `L2 Loops`) with zero server storage.
9. **Idle Auto-Stop Guard (`#9`, `5m / 15m / Off`) + Tab-Hidden Backoff:** Pair `pagehide` `sendBeacon` teardown with a configurable idle auto-stop safety timer in the panel footer so forgotten capture sessions cannot waste CPU on shared/multi-user PNetLab servers.
10. **QoS / DSCP Marking Tag (`#10`):** Read `(tos >> 2)` inside `pnetlab-linkwatchd.py`'s `describe_packet()` (`2` CPU instructions) and attach `"dscp"` cleanly when `!= 0` (rendering crisp `DSCP EF (46)` / `CS6` / `AF41` badges on QoS labs).
11. **Auto-Pick Up Newly Booted Routers (`#11`):** Passively observe `PNQStore` node status transitions (`stopped -> running`) when `Watch: All nodes` is active and invoke `reconfigure()` cleanly so newly booted taps join via `SIGHUP` without resetting existing counters.
12. **Kernel TAP Drop / Queue Telemetry (`#12`):** Sample `/sys/class/net/<iface>/statistics/{rx_dropped,tx_dropped}` inside `write_snapshot()` (`< 0.05 ms`/tick) so links shedding packets under Netem loss, queue congestion, or link faults surface a clear `DROP +N` badge.
13. **Live Flow Search & Sort Pill (`#13`):** Add a compact client-side filter box (`Filter node/iface...`) and sort switcher (`PPS` | `Total` | `Alarms`) inside `Live Active Flows` so 25+ node topologies stay effortless to scan.
14. **Throughput Mode Toggle (`#14`, `PPS` ↔ `Kbps / Mbps`):** Sum existing `wirelen` (`MSG_TRUNC`) bytes alongside packet counts inside `pnetlab-linkwatchd.py` so users can toggle **`Live Active Flows`** cleanly between **packet rate (`pps`)** and **bandwidth (`Kbps`/`Mbps`)**.
15. **Dock-Right vs Float Snap Toggle (`#15`, `⇄ Dock`):** Add a header micro-button letting users snap `.pnq-nw-panel` flush to the right edge (`right: 12px`) or keep it draggable floating (`top: 68px`), keeping left-hand Spine-Leaf routers unobstructed.
16. **Inline Per-Row Validation Highlight (`#16`):** Highlight the specific invalid filter row with a subtle red outline and inline hint if invalid IP/VLAN/proto combos are entered, instead of letting one bad row fail all other active filters.
17. **Clearer Protocol Examples & Placeholders (`#17`):** Replace cryptic placeholders cleanly (`src IP` -> `IP or CIDR`, `VLAN` -> `1-4094 tagged`, `IP proto` -> `89 OSPF / 47 GRE`) so any user configures complex filters without guessing.

### Phase 3 — UI Quick Bundles & Backend Fast-Path (`Azam/Patches` Scope)
1. **1-Click Quick Debug Bundles:** Top chip strip (`OSPF+BGP`, `STP+CDP+LLDP`, `ARP+ICMP`) populating multi-filter setups in one click inside `.pnq-nw-panel`.
2. **`pnetlab-linkwatchd.py` Smart Decode Fast-Path + Burst Telemetry:** Check `now - st["last_sum_ts"] >= self.interval` **before** slicing/copying `self.buf[:min(wirelen, SNAPLEN)]` or calling `describe_packet()`, eliminating per-packet decode overhead between sample windows while preserving exact `pps` / `total` / `last_ts`, and emit `"capped": {t: True for t in self.capped_taps}` if `MAX_READS_PER_TICK` saturates so the UI shows `⚠ Flood capped`.

---

## 4. Automated Verification Matrix

1. **Dry Verification (`python3 Azam/Patches/scripts/patch-network-watcher.py --check` + unit fixtures):**
   - Verify patch application, idempotency (`--check` exit `0`), and byte-identical restoration (`--rollback` against `.orig`).
   - Run Python unit tests on `pnetlab-linkwatchd.py` (`drain()` rate-limit decode skip + `capped` flood indicator).
   - Verify offline Chrome CDP geometry & behavior: `closeBtnOverlap === false`, `srcIpWidth >= 110px`, `.pnq-nw-go` foreground luminance contrast `>= 4.5:1`, normalized `Me()` ECMP match, `pagehide` beacon fire, `1-WAY` asymmetric alert badge, `👁` mute filter toggle, `peak pps` sparkline update, JSON profile import/export, idle auto-stop timer, `DSCP` badge, `DROP +N` badge, live-boot node `reconfigure()`, `Live Active Flows` search/sort, `PPS ↔ Kbps/Mbps` toggle, `Dock ↔ Float` toggle, and inline row validation.
2. **Live Verification (`--url <target-pnetlab-url>`, standalone or Master+Satellite):**
   - Run `python3 Azam/Patches/apply-fixes.py --host-only --check` + `test-suite.py` (`36/36` / `Optimization 31` PASS) + `eve-pnet` coexistence check (`apply-eve-pnet.sh --check` clean if installed).
   - Drive headless Chrome CDP against a live test lab on any PNetLab instance: confirm live packet capture across parallel & bridge links, verify Dark + Light themes visually, confirm instant `pnet-linkwatch-*` termination on page navigation, and clean up temporary test labs afterward.
