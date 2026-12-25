# Implementation Plan: Compact 4E-4 Link Hover HUD (`eve-pnet/`)

**Selected Appearance:** **Compact 4E-4 — Narrow Two-Tier Micro Box** (`~236–300 px` elastic narrow width, all decided details included)  
**Approved Scope:** **Base 4E-4 + Upgrades #1–#5 + Refinements (VLAN/VRF/LAG/Rate pills, MTU/Carrier check, Live/Cfg dot + `[↻]` re-probe, On-Hover Traffic Heartbeat, Interface Description sub-hint, Parallel Link `◀ 1/3 ▶` Switcher, Drag/Pan Guard + Trigger Delay Selector, Anti-Overlap Placement & Light/High-Contrast Sync)**  
**Architecture:** **Go + Vanilla JS/CSS Hybrid** (`pnet-extd` on-demand endpoint + `ui/lab-ext/link-hover.js` ES Module + `ui/ext.css`), zero edits to upstream `lab-shell.*.js` or `Azam/Patches/`, protected by `AbortController` sweep cancellation, 1-shot node interface caching, MAC-direction disambiguation, and a `sync.Pool` max-2 concurrency limiter.

---

## 1. Visual Design (Compact 4E-4 Locked)

Target layout specification: `COMPACT 4E-4` (verified in [link-hover.js](file:///E:/pnet-8.4.6/Azam/eve-pnet/ui/lab-ext/link-hover.js) and [test-hud-e2e.py](file:///E:/pnet-8.4.6/Azam/eve-pnet/test-hud-e2e.py))

```text
▲ 🟢 spine-s1 [M]       eth1/2
  v100 · Po1      10.10.1.1/31 ●
──────────────────────────────
▼ 🟢 leaf-s2 [R7]       eth1/1
  VRF:RED         10.10.1.2/31 ○
  TO-LEAF-S2-CORE ↔ TO-SPINE-S1
──────────────────────────────
● UP·/31 ✓ ◀1/3▶  [↻][Pin][1×2][Cap][Dly][Sus]
```

* **Narrow Two-Tier Micro Layout (`~244 px` default):** Keeps horizontal footprint narrow over dense vertical Spine-Leaf cables (`min-width: 236px; width: max-content; max-width: 310px` with `white-space: nowrap` + graceful ellipsis so names never mid-wrap).
* **Smart Spatial Ordering (#3):** Compares `.svelte-flow__node` screen coordinates (`Y`, then `X` for horizontal wires) so **`▲` is always the top/left device** and **`▼` is always the bottom/right device**—regardless of wire creation order.
* **Host, VLAN/VRF, LAG/Rate, Clear Port States & Description Awareness (#5 + Inline Tags):** Shows live running LED (`green`/`grey`/`amber`), muted Satellite host tag (`[M]` Master, `[R7]` R7-SAT, `[DSK]` Desktop-SAT), optional subline `v<vlan>`, `VRF:<name>`, Port-Channel/LAG (`Po1` / `ae0`), or Netem rate (`100M`) tags when configured (hidden on plain default links), a single truncated `description` line (only rendered when set), clickable device names, and clickable IPv4/IPv6 CIDR badges with `live` (`●` cyan) vs `cfg` (`○` slate) freshness dot (auto-filtering unsolicited `fe80::` link-local noise when only IPv4/explicit configs exist). Unaddressed ports show unambiguous status labels (**`L2 / trunk`** for switchports, **`-> Po1`** for LAG members, **`stopped`** for powered-off VMs skipping probes, or **`no IP`** with a helpful tooltip **`No startup IP · click [↻] for live wire scan`** on running VMs).
* **Parallel Link Bundle Switcher (`◀ 1/3 ▶`):** When multiple parallel cables connect the same two nodes (e.g., ECMP or LAG), mouse-wheel or `←`/`→` cycles cleanly across sibling cables inside the same HUD.
* **Zoom-Compensated Hit Padding & Drag/Pan Guard:** Dynamically scales `.svelte-flow__edge-interaction` hit padding via CSS when zoomed out (`30–50%` Spine-Leaf views) so hovering thin cables stays effortless without enlarging visible wires; automatically pauses HUD popups while dragging nodes, marquee-selecting, or panning/zooming `.svelte-flow`, with configurable **`0 ms` / `80 ms` / `200 ms`** trigger speed persisted in `localStorage`.
* **On-Hover Traffic Heartbeat:** Strictly while hovered or pinned (immediately torn down on `pointerout` / `Esc`), `▲` and `▼` arrows softly pulse from real Tx/Rx counters via `bpfwatch` (`PACKET_STATISTICS`)—zero background polling when idle.
* **Compact Subnet, MTU & Impairment Diagnostics:**
  * Matching point-to-point subnet -> `● UP·/31 ✓`.
  * Mask/subnet mismatch -> amber highlight on offending IP + `⚠ SUBNET MISMATCH`.
  * MTU or Linux TAP carrier mismatch (`/sys/class/net/<tap>/mtu` & `carrier` + config MTU) -> amber footer badge (`⚠ MTU 9000≠1500` / `NO CARRIER`).
  * Active Netem / Suspended link -> amber footer badge (`⚡ 50ms·1%` / `⏸ SUSP`).
  * Cloud / Bridge (`pnet0`, `Bridge`) -> bottom `▼` tier shows `☁ pnet0 (Bridge)` + expandable `N peers`.
* **Smart Anti-Overlap Placement, Diagonal Safe Corridor, Draggable Pinned Cards & Footer Actions:**
  * Offsets the HUD perpendicular to the cable angle while avoiding `#pnetlab-quickbar`, `#eve-pnet-lab-bar`, and both endpoints; follows Dark, Light, Solarized Light, and High-Contrast CSS tokens.
  * **Diagonal "Safe Corridor" Grace:** When the pointer moves from a sloped wire diagonally toward `#ep-link-hud`'s bounding box, a geometric safe-triangle lock prevents crossing neighbor cables from hijacking the card mid-reach.
  * **Draggable Persistent Pinned Cards + Subtle Dashed Tether Line:** Pinned cards (`[Pin]` / `P`) persist per lab across browser reloads in `localStorage` (`ep_link_pins::<lab>`), restore at saved coordinates cleanly, become freely **draggable** anywhere on screen with a per-card **`×` dismiss pill** (plus `Esc` to close all); hovering a dragged pinned card draws a faint dashed cyan SVG leader tether back to its cable midpoint so card-to-wire ownership stays unmistakable.
  * **Bidirectional Row-to-Canvas Pulse & Console Focus Sync:** Hovering the **`▲`** or **`▼`** device tier inside 4E-4 softly glows that exact router's icon on `.svelte-flow`; likewise, switching/focusing a router tab in PNetLab's docked split console subtly highlights any pinned 4E-4 card attached to that node.
  * **Satellite-Smart `[Cap]` Routing & Inline Footer Guard:** Clicking `[Cap]` inspects both endpoints' `cluster_host` and automatically picks the local Master TAP (`cluster_host == 0`) on cross-host `Master ↔ SAT` cables (or displays an explicit inline note when both ends live on a Satellite) so packet captures never silently return `0` packets. Action results render cleanly inside 4E-4's own `14 px` footer status slot for `1.2 s` (`✓ Copied 10.10.1.1`, `⏸ Suspended`, `No live traffic seen`) instead of noisy global popups; **`[↻]` spins cleanly** during the `<= 600 ms` `linkprobe` check, and **`[Sus]` uses a 2-step amber `Confirm?` guard (`2 s` window)** before suspending or resuming a link so accidental misclicks never drop live BGP/OSPF adjacencies.
  * **Strict Event Isolation (`stopPropagation`):** All `pointerdown`, `click`, `dblclick`, and `wheel` events inside `#ep-link-hud` stop propagation/default canvas zooming so cycling **`◀ 1/3 ▶`**, clicking `[Pin]`/`[Sus]`, or copying an IP never triggers underlying wire selection, modals, or unwanted viewport zooms.

---

## 2. Language Split & File Plan Inside `eve-pnet/`

| Component | Language | Target File | Exact Responsibility |
| :--- | :--- | :--- | :--- |
| **Hover Engine & HUD** | **Vanilla ES2022 JS** | `eve-pnet/ui/lab-ext/link-hover.js` | Single delegated edge listener, spatial sort, `ipCache`, CIDR/subnet check, `Alt`/`P`/`Esc`/`←`/`→` hotkeys, 4E-4 micro-DOM builder. |
| **Theme-Aware Glass UI** | **Pure CSS** | `eve-pnet/ui/ext.css` | Compact 4E-4 two-tier styles (`--pnq-*` dark/light variables), cyan `.ep-edge-hover-lit`, `Alt` focus-dimming, amber mismatch/netem tints. |
| **UI Registration** | **Vanilla ES2022 JS** | `eve-pnet/ui/lab-ext/lab-ext.js` | Lazy-loads `link-hover.js` and adds `Link HUD: On/Off` + trigger delay menu in `#eve-pnet-lab-bar`. |
| **BPF / Split Integration** | **Vanilla ES2022 JS** | `eve-pnet/ui/lab-ext/bpf-builder.js` | Accepts optional pre-filled TAP (`vunl<session>_<ifIdx>`) from 4E-4 `[Cap]` button. |
| **On-Demand Live IP API** | **Pure Go** (`CGO_ENABLED=0`) | `eve-pnet/go/internal/linkprobe/` + `eve-pnet/go/cmd/pnet-extd/main.go` | `GET /api/ext/link-info` (on-demand TAP/Docker/Satellite IP, MTU/carrier & packet helper—zero polling loops). |
| **Test Runner Additions** | **Go + Python** | `eve-pnet/go/internal/linkprobe/*_test.go` + `eve-pnet/test-eve-pnet.py` + `eve-pnet/test-hud-e2e.py` | Dry (`D0`–`D2`) & Chrome CDP E2E live checks (`L1`–`L3`) + visual snapshot export integrated into `build.sh` & `test-eve-pnet.py`. |

---

## 3. Data Flow & Live IP Resolution (Zero Background Polling)

1. **Instant `0 ms` Layer (`window.PNQStore.state`):** Reads `links[edgeId]`, `nodes[id]`, and `networks[netId]` in browser RAM (`0` HTTP requests).
2. **Browser Startup-Config Lazy Cache (1-Shot Full-Node Pre-Parse + Reboot Auto-Purge + `AbortController`):** First hover of node `id` checks `ipCache.get(id)`. On miss, fetches `GET /api/labs/session/configs?id=<id>` (both endpoints in parallel) and parses **every** interface block of both nodes in `< 0.5 ms`—caching IP/prefix, switchport/trunk mode, `channel-group`/`ae0`, VLAN, VRF, `description`, and MTU so hovering any of the other uplinks on the same router hits `ipCache` with `0` extra HTTP calls. Subscribes passively to `window.PNQStore` node status changes so **rebooting, stopping, or wiping a node immediately purges both `ipCache` and `liveCache`** for that node (never showing stale pre-reboot IPs); also auto-invalidates on `/configs/edit` and `/configs/export`. An `AbortController` cancels any prior edge's pending probe immediately during fast mouse sweeps.
3. **Go Live Runtime IP, Carrier & MTU Fallback (`GET /api/ext/link-info` inside `pnet-extd`):**
   - Called **only on demand** when a running link lacks a Startup-Config IP (or on footer `[↻]`), cached per session until explicit refresh/stop, and gated behind a **max-2 in-flight semaphore** + pooled **`sync.Pool` `2 KB` header slices** so rapid edge sweeps cannot pile up memory or sockets.
   - **Docker nodes:** Queries `/var/run/docker.sock` (`NetworkSettings`) in `< 1 ms`.
   - **QEMU / IOL nodes (`vunl<session>_<ifIdx>`):** Reads `/sys/class/net/<tap>/mtu` and `carrier` (`< 0.1 ms`), checks `/proc/net/arp`, and opens a short-lived Go `AF_PACKET` socket (`<= 600 ms` timeout, `4 KB` ring buffer, BPF `arp or ether proto 0x88cc or ip`)—closing immediately upon first valid unicast IPv4/LLDP match (filtering out `0.0.0.0`, `169.254.0.0/16` APIPA, unsolicited `fe80::` link-local noise, and `224.0.0.0/4` multicast chatter) and **matching source vs neighbor MAC** (`firstmac`/TAP peer MAC) so each IP is pinned to the exact `▲` vs `▼` endpoint.
   - **Satellites (`R7-SAT`, `Desktop-SAT`):** Dispatches on demand when `cluster_host != 0`.

---

## 4. Optimization & Resource Impact Budget

| Dimension | Impact | Guarantee |
| :--- | :--- | :--- |
| **Server CPU (Master & Satellites)** | **`0.0%` idle** | Zero background pollers, zero guest CLI/SSH logins; Go `AF_PACKET` opens only on cache-miss hover / manual `[↻]` and closes within `<= 600 ms`. |
| **Server RAM (`pnet-extd`)** | **`~0 MB` delta** (`GOMEMLIMIT=16MiB`, `< 12 MiB` RSS preserved) | Pooled `2 KB` `sync.Pool` slices + max-2 concurrent probe semaphore; `ipCache` stays in Chrome/Edge tab RAM. |
| **Browser Canvas FPS** | **Constant `60 fps`** | **1** delegated pointer listener on `.svelte-flow__edges`, **1** reused HUD node (`display: none` when idle), `AbortController` sweep cancellation, drag/pan suppression. |

---

## 5. 100% Automated Verification Matrix (Zero Manual Testing Needed)

To ensure **every single option, edge case, and UX interaction** is tested automatically—so you don't have to manually test anything—all assertions run via `build.sh`, `test-eve-pnet.py --dry`, and a headless Chrome CDP E2E runner (`test-hud-e2e.py` using `chrome.exe` / Playwright/CDP against a real PNetLab lab). Every option maps 1-to-1 to a hard pass/fail assertion plus saved verification screenshots.

### 5.1 Stage 1 — Automated Dry Tests (Offline / Pre-Deploy, `0` VM Required)
Integrated into `build.sh` and `test-eve-pnet.py --dry`:

* **`D0` — Go Unit & Stress Tests (`go vet ./... && go test -count=1 ./...` in `eve-pnet/go`):**
  * **Frame Decoders & MAC Direction (`internal/linkprobe`):** Synthetic raw Ethernet+ARP, IPv4, and LLDP TLV packets verify exact IP/prefix/neighbor extraction, source-MAC vs peer-MAC attribution (`▲` vs `▼`), and rejection of APIPA (`169.254.x.x`), `0.0.0.0`, unsolicited `fe80::`, and multicast chatter.
  * **Timeout, Semaphore & Pool Safety:** Run 20 concurrent simulated probes against a max-2 semaphore and silent `600 ms` context timeout; verify max concurrent active sockets `<= 2`, clean cancellation, `sync.Pool` slice reuse, and `0` leaked goroutines/file descriptors.
  * **Security Input Sanitization:** Reject `?iface=../../etc/passwd` and shell metacharacters with HTTP `400`; accept only `^vunl[0-9]+_[0-9]+$` and valid Docker IDs.
  * **Sysfs & ARP Fixtures:** Verify `/sys/class/net/<tap>/mtu` (`1500` vs `9000`), `carrier` (`0`/`1`), and `/proc/net/arp` parser.
* **`D1` — JavaScript Logic + Offline Mock-Canvas Chrome CDP Suite (`test-eve-pnet.py --dry`):**
  * ES syntax check on `link-hover.js`, `lab-ext.js`, `bpf-builder.js`.
  * **Multi-NOS Config Parser Suite:** Assert IPv4/IPv6 CIDR, switchport/trunk (`L2 / trunk`), LAG (`channel-group` / `ae0` -> `-> Po1`), `v<vlan>`, `VRF:<name>`, `description`, and `mtu` extraction across Cisco IOS/IOS-XE/NX-OS, Arista EOS, Juniper Junos (hierarchical & `set`), and Linux/FRR fixtures—and confirm unsolicited `fe80::` is hidden when IPv4/explicit IPv6 exists.
  * **CIDR Math, Diagnostics & Spatial Geometry:** Assert `/31` RFC 3021 match, `/30` match, `/31` vs `/30` mismatch, disparate subnets, MTU mismatch (`9000≠1500`), bidirectional `A->B` / `B->A` / horizontal `▲`/`▼` ordering, and anti-overlap clamping against `#pnetlab-quickbar` & `#eve-pnet-lab-bar`.
  * **Mocked Headless Chrome Interaction Harness:** Mount `link-hover.js` on a lightweight offline HTML mock `.svelte-flow` canvas to pre-verify compact `236–310 px` box sizing (no mid-word wrap), trigger delays (`0/80/200 ms`), drag/pan guard, diagonal Safe Corridor lock, `stopPropagation` (`wheel`/clicks), ECMP `◀ 1/3 ▶` cycling, `Alt` dim, and draggable pin + `localStorage` restore before touching any VM.
* **`D2` — Sandboxed Applier Cycle (`apply-eve-pnet.py` + `test-eve-pnet.py --dry`):**
  * Cross-compile static Linux `amd64` binaries (`CGO_ENABLED=0`), regenerate `eve-pnet-manifest.json`, and run sandboxed `--apply -> --check -> --rollback`, confirming zero edits to `lab-shell.*.js` or `index.html`.

### 5.2 Stage 2 — Automated Live VM & Browser E2E Suite (`R9-Master` + `R7-SAT`)
*(Executed end-to-end by the automated runner against **`R9-Master (192.168.1.23)`** and **`R7-SAT (192.168.1.18)`** on a dedicated multi-scenario test lab—no manual clicks needed. Because **`Desktop-SAT (192.168.1.8)`** is offline until Jan 1, its catch-up apply/live checks will be appended to the Desktop runbook alongside implementation.)*

* **`L1` — Host, Satellite, Live-Wire IP & Security Verification:**
  * Apply bundle via `apply-eve-pnet.py --apply` on Master & R7-SAT; assert `GET /api/ext/health` = `ok`, `GET /api/health` = `overall: "ok"`, and `Azam/Patches/scripts/test-suite.py` = `36/36` PASS.
  * Spin up a live verification topology containing: (a) Router A ↔ Router B with saved Startup-Config (`cfg`), (b) Router C with live unsaved CLI/Docker IP (`live` via `AF_PACKET` / Docker socket), (c) Cross-host Master `[M]` ↔ R7-SAT `[R7]` link, (d) Subnet-mismatched + Jumbo-MTU mismatched (`9000≠1500`) pair, (e) 3x parallel ECMP links, (f) L2 trunk / Po1 / stopped node, and (g) Cloud `pnet0` bridge with 2+ peers.
  * Probe `GET /api/ext/link-info`: verify live vs cfg discrimination, Master vs R7-SAT probe accuracy, HTTP `401` unauthenticated, and HTTP `400` on invalid `?iface=`.
* **`L2` — Automated Chrome CDP Test Matrix (1-to-1 Verification of Every Feature):**
  * Drives real Chrome DevTools mouse, wheel, drag, and keyboard events on `https://192.168.1.23` (with **Link Labels OFF**) and asserts every single feature programmatically:
    1. **Compact 4E-4 Layout & Non-Wrap:** Assert `#ep-link-hud` renders within `236–310 px` wide, no hostname truncation mid-word, conditional pills hidden on plain links and visible (`v100`, `VRF`, `Po1`, `description`) only where configured.
    2. **Spatial `▲/▼`, Port Labels & Mismatch Alerts:** Assert `▲` matches visual upper/left node regardless of draw order; verify `L2 / trunk`, `-> Po1`, `stopped` (with `0` `link-info` requests), `no IP` + `Click [↻]` tooltip, `live` (`●`) vs `cfg` (`○`), `UP·/31 ✓`, `⚠ SUBNET MISMATCH`, `⚠ MTU 9000≠1500`, `NO CARRIER`, and Netem `⚡`.
    3. **1-Shot Cache, Reboot Purge & Sweep Cancellation:** Verify second link on same router triggers `0` duplicate `configs` calls; inspect Chrome Network panel during rapid 10-edge sweep to assert `AbortController` cancels stale probes; stop/restart a node via API and verify `ipCache`/`liveCache` auto-purges cleanly.
    4. **Zoom Hit-Padding, Drag/Pan Guard & Delay Selector:** Zoom canvas to `40%`, hover thin edge cleanly; drag a node across a wire and confirm HUD suppresses; assert `0/80/200 ms` delay timing.
    5. **Diagonal Safe Corridor & Event Isolation (`stopPropagation`):** Sweep pointer diagonally from sloped edge to `[Cap]` across a neighboring edge -> confirm HUD does not switch mid-reach; fire `wheel` & clicks inside HUD -> verify canvas zoom and underlying wire selection do not change.
    6. **ECMP `◀ 1/3 ▶` & `Alt` Focus-Dim:** Cycle `1/3 -> 2/3 -> 3/3` via click, `ArrowRight`, and `wheel`; hold `Alt` -> verify unrelated edges dim (`opacity <= 0.25`) and restore cleanly.
    7. **Persistent Draggable Pins + Tether + Sync:** Press `P`, drag pinned card `(dx: +200, dy: -100)`, hover card -> assert dashed SVG tether connects to wire midpoint; `page.reload()` -> assert pinned card restores at exact saved `(x, y)` in `localStorage`; hover `▲` row -> assert canvas node pulses; switch docked console tab -> assert matching pinned card highlights; dismiss 1 via `×` and rest via `Esc`.
    8. **Footer Actions & Safety Guards:** Click IP -> assert bare host IP copied to clipboard + inline `1.2 s` `✓ Copied` status; click node row & `[1×2]` -> verify console/split target URLs; click `[Cap]` on `Master ↔ R7-SAT` -> verify Master-side TAP auto-selected in `bpf-builder`; hover with `bpfwatch` active -> verify `▲/▼` traffic heartbeat & clean teardown; click `[↻]` -> assert spin class; click `[Sus]` once -> assert `Confirm?` amber guard without dropping link, then wait `> 2s` (reverts) and double-click -> assert suspend toggles + reverts cleanly.
    9. **Multi-Theme & Desktop Visual Snapshot Folder:** Capture high-DPI screenshots across Dark, Light, mismatch state, `pnet0` peer expansion, and dragged pinned cards into a Desktop verification folder (`link-hover-4e4-tests`) and inspect every screenshot visually.
* **`L3` — Resource Budget, Concurrency & Socket Leak Verification:**
  * Measure `pnet-extd` RSS (`< 12 MiB` / `< 32 MiB` budget) and `0.0%` idle CPU after 30s.
  * After sweeping 30+ edges and pinning/unpinning heartbeat monitors, assert **`0` leaked `AF_PACKET` / `bpfwatch` sockets** (`ss -0` + `GET /api/ext/bpf/poll`) and `0` dropped WebSocket consoles.
