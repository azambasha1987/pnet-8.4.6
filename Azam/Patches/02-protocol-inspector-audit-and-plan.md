# Protocol Inspector Deep Audit & Enhancement Implementation Plan (`Azam/Patches/`)

**Scope:** Universal bug fixes and enhancements for PNetLab Go's built-in **Protocol Inspector** (`/pnq-prototrace.php`, `pnetlab-prototracer.py`, `pnet_protodecode.py`, `chunk.*.js` island module, `pnetlab-protocol-inspector.css`) packaged cleanly inside `Azam/Patches/` for **any PNetLab VM, any user layout, standalone or clustered, current and future `.deb` releases**.  
**Design Rule:** Zero user-specific options, zero hardcoded VM IPs/hostnames, zero hardcoded single-build chunk hashes (uses regex AST/CSS matchers + stable `.pi-modal` DOM APIs).  
**Coexistence Guarantee:** Compatible with `pnetlab-go`, `pnet-azam-selfheal`, Network Watcher (`ca529c6`), and `eve-pnet`.

---

## 1. Deep Audit Findings (Verified Live on Test Cluster + Source Analysis)

### 1.1 What Works Correctly in Stock PNetLab Go
* **Protocol Dissectors & Derived FSM Engine (`pnet_protodecode.py`):** Zero-dependency dissectors and convergence FSMs pass built-in unit tests for `BGP` (`Idle -> Connect/Active -> OpenSent -> OpenConfirm -> Established` with RST causality reasoning), `OSPF` (`Down -> Init -> 2-Way -> ExStart -> Exchange -> Loading -> Full`, catching MTU-stuck `ExStart` & broadcast DR-wait delays accurately), `EIGRP`, `IS-IS`, `STP/RSTP/MSTP/PVST+`, and `GRE`.
* **Light & Dark Surface Tokens (`pnetlab-protocol-inspector.css`):** `.pi-modal` adopts `--pnq-panel-bg` cleanly (`rgb(255, 255, 255)` on Light).
* **Convergence Timeline Bar (`.pi-fsm`):** Smoothly scrubs ladder rows in lockstep with state transitions.

### 1.2 Confirmed Bugs Found
| ID | Severity | Live Measurement / Code Evidence | Root Cause |
| :--- | :--- | :--- | :--- |
| **PI-BUG-01** | **Critical (UI)** | Proven in `01-pi-live-dark.png` & `02-pi-live-light.png`: `Pause`, `Clear`, `See-Through`, and **`Close (×)` button completely disappear off the right edge** | `.pi-modal` enforces `width: 600px; overflow: hidden` while `.pi-bar` uses `white-space: nowrap` on `.pi-status` (`live · waiting for OSPF packets…`), shoving right-hand toolbar controls outside the modal box. |
| **PI-BUG-02** | **Critical (ECMP)** | Proven via `listLinks` (`network_id: 3 e0/0` & `network_id: 1 e1/0` share `a_node_id=1, b_node_id=2`) | `Wy()` in `lab-shell.*.js` passes only `data-src` & `data-dst` (dropping `netId`), and `chunk.*.js` indexes `?list=1` by `min(a,b)_max(a,b)` — overwriting parallel links so clicking Link #1 traces Link #2. |
| **PI-BUG-03** | **High (Cache)** | `fs.find()` in `chunk.*.js`: `if (n && n[g]) return { link: n[g] }` | Once loaded, the `/pnq-prototrace.php?list=1` map is cached forever without refresh on link/node edits until a full browser reload. |
| **PI-BUG-04** | **High (Decoder)** | `pnetlab-prototracer.py:117` (`recvfrom`) & `pnet_protodecode.py:64,104` | Lacks `SOL_PACKET, PACKET_AUXDATA` (`recvmsg_into`), so kernel-stripped 802.1Q VLAN tags are lost; `_ipv4()`/`_ip_tcp()` ignore QinQ `0x88A8` and IPv6 (`eth == 0x86DD`, preventing MP-BGP IPv6 & OSPFv3 decoding). |
| **PI-BUG-05** | **Medium (Lifecycle/Drag)** | `he()` clamps `top: Math.max(0, ...)` without `#pnetlab-quickbar` clearance; no `pagehide` beacon | Dragging `.pi-modal` to `top < 58px` buries it under `#pnetlab-quickbar`; closing a tab leaves `pnet-prototrace-*` running for `180 s`. |
| **PI-BUG-06** | **Medium (Integration)** | Network Watcher `Inspect` button opens `/pnq-prototrace.php?network_id=...` in `_blank` (raw JSON) | Instead of opening the live `.pi-modal` ladder dialog on the canvas with pre-selected `network_id` & `proto`. |

---

## 2. Implementation Plan Inside `Azam/Patches/`

### 2.1 Files Added / Updated
| File | Role |
| :--- | :--- |
| `Azam/Patches/scripts/patch-protocol-inspector.py` | Idempotent `--apply` / `--dry-run` / `--check` / `--rollback` / `--root <dir>` patcher updating: (1) `lab-shell.*.js` (`Wy()` passes `data-netid` onto `.action-protoinspect`), (2) `themes/*/islands/js/chunk.*.js` (resolves `data-netid` exact `network_id` first before falling back to `a_b`, plus fresh `?list=1` cache re-query), (3) `themes/*/css/pnetlab-protocol-inspector.css` (responsive `.pi-bar` wrapping/ellipsis, min/flex shrinking so `Close ×` is never clipped), (4) `themes/*/index.html` + `overlays/pnetlab-protocol-inspector-enhancements.js` (UI enhancements + `pagehide` cleanup), and (5) `pnetlab-prototracer.py` & `pnet_protodecode.py` (`PACKET_AUXDATA` VLAN, QinQ `0x88A8`, IPv6 BGP + OSPFv3 support). |
| `Azam/Patches/overlays/pnetlab-protocol-inspector-enhancements.js` | Companion Vanilla JS module enhancing `.pi-modal` (no minified variable assumptions; future `.deb` safe). |
| `Azam/Patches/overlays/pnetlab-network-watcher-enhancements.js` | Updates `Inspect` row button to launch `.action-protoinspect` with `data-src`, `data-dst`, `data-netid`, and auto-matched protocol right on the canvas. |
| `Azam/Patches/apply-fixes.py` & `Azam/Patches/scripts/test-suite.py` | Registers `patch-protocol-inspector.py` in `HOST_PATCH_SCRIPTS` and adds **Optimization 32: Universal Protocol Inspector Fixes, IPv6/VLAN Decoding & Ladder Enhancements**. |

---

## 3. Detailed Fixes & Enhancements

### Phase 1 — Fix All 6 Confirmed Bugs
1. **Unblock Toolbar Buttons (`PI-BUG-01`):** Make `.pi-bar` flex cleanly (`min-width: 0`), give `.pi-status` `flex: 1 1 80px; min-width: 0; overflow: hidden; text-overflow: ellipsis;`, widen default `.pi-modal` to `680px` (`max-width: 96vw`), and keep `.pi-btn` controls `flex: 0 0 auto` so `Pause`, `Clear`, `Ghost`, and **`×` Close** are always visible and clickable.
2. **Exact Parallel/ECMP Link Matching + Fresh Topology Sync (`PI-BUG-02` & `PI-BUG-03`):**
   - Pass `data-netid` in `Wy()` inside `lab-shell.*.js`.
   - In `chunk.*.js`, check `data-netid` against `list.links` (`g.network_id === netId`) first and bypass stale cache whenever `data-netid` misses or `?list=1` refreshes cleanly.
3. **Quickbar-Safe Drag Clamp & `pagehide` Instant Teardown (`PI-BUG-05`):** Clamp `.pi-modal` top `>= 64px` after drag, and register `pagehide` `navigator.sendBeacon('/pnq-prototrace.php', ...)` when active so leaving the lab kills `pnet-prototrace-*` immediately.
4. **`PACKET_AUXDATA` VLAN + QinQ + IPv6 Dissection (`PI-BUG-04`):** Upgrade `pnetlab-prototracer.py` to `SOL_PACKET, PACKET_AUXDATA` (`recvmsg_into`) and extend `pnet_protodecode.py` `_ipv4`/`_ip_tcp`/`_llc_base`/`decode_ospf` to walk `0x8100`/`0x88A8` tags and `0x86DD` IPv6 headers (decoding MP-BGP over IPv6 and OSPFv3 IP proto `89`).
5. **Network Watcher `Inspect` Launch Bridge (`PI-BUG-06`):** Wire Network Watcher's `Inspect` row button cleanly into `.action-protoinspect` with `data-src`, `data-dst`, and `data-netid` so clicking `Inspect` launches the ladder UI directly without leaving the topology.

### Phase 2 — High-Value Universal Enhancements
1. **Interface Pair Subtitle Inside Ladder Rails (`R1 (e0/0) ↔ R2 (e0/0)`):** Inject `a_iface` / `b_iface` from `?list=1` into `.pi-head-a` and `.pi-head-b` so parallel-link sessions are unmistakably labeled.
2. **`Hide Heartbeats` Filter + Quick Search (`Errors / State Changes Only`):** Add a `[Hide Heartbeats]` toggle (suppressing repetitive `KEEPALIVE` / steady `Hello` rows client-side without touching ring buffers) + a compact text search box (`filter IP, RID, AS, error...`) cleanly inside `.pi-modal`.
3. **1-Click Copy / Export Ladder (`Markdown / JSON`):** Copy or download the captured timeline transitions + packet sequence table cleanly for troubleshooting notes or lab verification.
4. **Wall-Clock / Relative Time Toggle + Stall Gap Alert (`Δ > 5s`):** Toggle row timestamps between `+0.0s` relative and `HH:MM:SS.ms`, and badge long inter-packet silence gaps (`⏸ +12.4s stall`) right inside `.pi-ladder` when timers expire cleanly.
5. **VLAN Tag Chips (`VLAN <id>`) on Tagged Frames:** Render `VLAN 20` micro-pills inside ladder arrows whenever `fields.vlan` is captured via `PACKET_AUXDATA` or `0x8100`/`0x88A8`.

---

## 4. Automated Verification Matrix

1. **Dry Verification (`patch-protocol-inspector.py --root <sandbox> --check` + Python unit tests + Offline Chrome CDP):**
   - Verify apply -> `--check` -> `--rollback` byte-for-byte identity across `lab-shell.*.js`, `chunk.*.js`, `pnetlab-protocol-inspector.css`, `index.html`, `pnetlab-prototracer.py`, and `pnet_protodecode.py`.
   - Unit-test existing `pnet_protodecode.py` self-test suite **plus** new synthetic IPv6 BGP (`OPEN`/`NOTIFICATION`/`RST`), OSPFv3 Hello/DBD over IPv6, and outer `PACKET_AUXDATA` VLAN 20 + QinQ `0x88A8` frames.
   - Offline Chrome CDP: verify `Close ×` & `Pause` buttons remain strictly inside `.pi-modal` bounding rect (`right <= modalRect.right`) even with a 60-char status message, verify `Hide Heartbeats` suppresses `KEEPALIVE`, verify `data-netid` disambiguates two `1_2` ECMP links cleanly, verify Markdown export & `pagehide` beacon fire.
2. **Live Verification (`--url <target-pnetlab-url>`):**
   - Run `apply-fixes.py --host-only --check` + `test-suite.py` (`Optimization 32` PASS) + `eve-pnet` coexistence check.
   - Drive headless Chrome CDP against a running 2-router parallel-link lab (OSPF + BGP): confirm right-clicking Link 1 vs Link 2 opens distinct `network_id`s with `a_iface`/`b_iface` labels, capture live Dark & Light screenshots, confirm `0` leaked `pnet-prototrace-*` processes, and clean up test labs.
