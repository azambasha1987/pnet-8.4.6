# PNetLab Go — Topology Overlays (`/pnq-overlay.php`, `pnet_routeoverlay.py`, `.pnq-ov-panel`) Deep Audit & Universal Enhancement Plan

> **Audit Scope & Design Principles:** 100% universal across any PNetLab Go VM, any user/lab layout, Dark & Light themes, standalone or multi-host clusters, and future `.deb` upgrades (`R9-Master` and `R7-SAT` are strictly test targets — zero VM-specific hacks or hardcoded chunk hashes). Zero extra background daemon overhead.

---

## 1. Live & Code Audit Findings

### 1.1 Confirmed Critical Bugs (`OV-BUG-01` .. `OV-BUG-05`)

1. **`OV-BUG-01` — Top-Right Panel Header & Close (`×`) Button Overlap (Live CDP Confirmed):**
   - In `lab-shell` (`.pnq-ov-panel`), the floating panel mounts at `position: absolute; top: 12px; right: 12px; width: 300px; z-index: 20`.
   - Meanwhile `.pnq-undo-bar` (`z-index: 100050`, `left: 1274..1348, top: 12..46`) and `#pnq-nh-pill` (`left: 1356..1410, top: 12..46`) float over the exact top-right corner (`panelRect: 1110..1412, top: 12`).
   - Result: On panel open, the Undo/Redo and Notification pills **completely cover the `Topology Overlays` drag bar and `×` close button**, making `×` unclickable and blocking header dragging.
2. **`OV-BUG-02` — Parallel / ECMP Links Collapsed in `spf_tree()`, `trace_bgp()`, `trace_eigrp()`, and `annotate_ospf_rib()`:**
   - `pnet_routeoverlay.py` already fixed parallel-link preservation inside `trace_stp()` (storing `a_if` and `b_if` per physical link), **but `spf_tree()` (`OSPF`), `trace_bgp()` (`BGP` / `Route Path`), `trace_eigrp()` (`EIGRP`), and `annotate_ospf_rib()` still deduplicate edges strictly by `(a, b)` node pair and omit `a_if` / `b_if`!**
   - `_edge_costs()` also keys `directed[(a, b)]` by `(u, v)` node pair, overwriting lower-cost links with whichever parallel link came last.
   - Inside `lab-shell`'s `KU()` painter (`D(H)`), `T(ve.a, ve.b, ve.a_if, ve.b_if, ge)` receives `undefined, undefined` and falls back to `ze[0]`, painting only the first edge on any parallel/ECMP pair.
3. **`OV-BUG-03` — Multi-Vendor & Dual-Stack Parser Gaps (`pnet_routeoverlay.py` & `pnet_topomap.py`):**
   - `canon_if()` misses Juniper (`ge-0/0/0`, `xe-0/0/0`, `et-0/0/0`) and Linux/FRR (`eth0`, `ens3`, `swp1`) spellings while normalizing `Eth1/1.20` subinterfaces unevenly.
   - `parse_ospf_if_brief()` skips Arista EOS (`Interface  Instance  VRF  Area  IP Address  Cost  State  Neighbors`) and FRR outputs, plus IPv6 OSPFv3 interface tables.
   - `parse_route_table()` misses FRR/EOS routes (`O>* 10.0.0.0/24 [110/20] via 10.1.12.2, eth0`) and IPv6 prefixes (`2001:db8::/32`).
4. **`OV-BUG-04` — Stale Running-Node Cache on Re-open (`Gi()` in `lab-shell`):**
   - Opening Topology Overlays calls `Gi()` (`/pnq-overlay.php?list=1`) **only when `Ka` is empty** (`!n(Ka).length`). If a user opens Overlays while routers are booting and later boots nodes or opens another session, `Root` stays stuck at `(no running console nodes)`.
5. **`OV-BUG-05` — Light Theme Readability & Picker Usability Gaps (`pnetlab-topology-overlay.css`, `.pnq-ov-panel`):**
   - Hardcoded dim yellow/grey hexes (e.g., `#d7c08a` in `.pnq-ov-p-off`, `#f0b429`) lack contrast on Light canvas themes, and `svg.pnq-ov-tree` legacy rules sit next to Svelte-Flow tokens.
   - Prefix picker (`BGP Best-Path`, `EIGRP Successor Map`, `Route Path`) and VLAN picker (`STP`/`MST`) render raw unbounded lists with **zero search input or protocol filter pills**, and the legend has **no Copy Markdown / Export JSON** or **Hop Cost / Distance Table** view.

---

## 2. Universal Implementation Plan (`Azam/Patches/`)

### 2.1 Files to Add / Update (Strictly Inside `Azam/Patches/`)
1. **`Azam/Patches/scripts/patch-topology-overlays.py`** (supports `--dry-run`, `--check`, `--rollback`, `--root <dir>`):
   - **Backend (`pnet_routeoverlay.py` + `pnet_topomap.py`):**
     - Upgrade `spf_tree()`, `_edge_costs()`, `annotate_ospf_rib()`, `trace_bgp()`, and `trace_eigrp()` to compute over physical adjacencies `(a, b, a_if, b_if)`, emit `"a_if"` and `"b_if"` on every output edge, and compute per-link shortest/equal-cost selection without overwriting parallel links.
     - Extend `canon_if()` for `ge-`/`xe-`/`et-`, `eth`/`ens`/`swp`, and `.subif` normalization; extend `parse_ospf_if_brief()` and `parse_route_table()` for Arista EOS, FRR/Linux, and IPv6 prefixes.
     - Preserve all existing self-tests and add comprehensive parallel-link + EOS/FRR/IPv6 assertions.
   - **Frontend Bundle & CSS (`lab-shell.*.js`, `pnetlab-topology-overlay.css`, `themes/*/index.html`):**
     - Adjust `.pnq-ov-panel` default `top` to `58px` and `max-height: calc(100% - 70px)` in `lab-shell` / overlay CSS so it cleanly clears `.pnq-undo-bar` and `#pnq-nh-pill`.
     - Ensure `Gi()` refreshes `/pnq-overlay.php?list=1` cleanly when opening `.pnq-ov-panel` even if nodes booted earlier (`OV-BUG-04`).
     - Deploy `Azam/Patches/overlays/pnetlab-topology-overlays-enhancements.js` (`?v=azamov1`) cleanly into `themes/*/js/` and `themes/*/index.html`, preserving existing `?v=...` tags (`?v=azam3`, `?v=azampi1`).
2. **`Azam/Patches/overlays/pnetlab-topology-overlays-enhancements.js`** (100% Pure Vanilla JS + scoped CSS, zero runtime CPU/RAM when idle):
   - `OV-BUG-01` CSS/DOM safety clamp (`top: 58px` initial + drag clamp `>= 58px`, never clipped behind Undo/Notifications).
   - **Live Prefix / VLAN Filter Input + Protocol Chips** (`All` / `O` / `B` / `D` / `S` / `C`) injected into `.pnq-ov-p-list` when choosing prefixes/VLANs.
   - **Expandable SPF / Path Summary Drawer** (shows node distances, ECMP ties, unreachable nodes, off-canvas exits, and warnings clearly inside the legend).
   - **`Copy MD` & `Export JSON`** buttons in `.pnq-ov-p-legfoot` (formats the active overlay edges, distances, roles, and warnings into Markdown/JSON).
   - **Root Refresh (`↻`) + Watch Counter (`Watching`)** + **`Light`-Theme Contrast CSS** tokens (`body:not(.pnq-dark)` / `.pnq-theme-light`).
   - `window.__pnqOvEnhancer` test hook for automated offline & live CDP verification.
3. **`Azam/Patches/apply-fixes.py` & `Azam/Patches/scripts/test-suite.py`:**
   - Register `patch-topology-overlays.py` in `HOST_PATCH_SCRIPTS` and add `Optimization 33` verification check.

---

## 3. Verification Plan (Zero Manual Testing Needed)
1. **Offline Dry Suite (`scratch/test_ov_dry.py`):**
   - Sandbox test against extracted `lab-shell.Dbu48uSd.js` (`8.4.6`) / `lab-shell.BB9UCeDV.js` (`8.4.1`), `pnet_routeoverlay.py`, `pnet_topomap.py`, `pnetlab-topology-overlay.css`, and `index.html`: pre `--check` != 0 -> apply -> `--check` == 0 -> preserve `?v=azam3` & `?v=azampi1` -> `--rollback` restores exact SHA-256 hashes.
   - Run `pnet_topomap.py` and `pnet_routeoverlay.py` built-in self-tests + new unit tests for **parallel OSPF/BGP/EIGRP links (`Gi0/1` cost 10 vs `Gi0/2` cost 10 ECMP & `Gi0/2` cost 100)**, **EOS & FRR `show ip ospf interface brief`**, **FRR/IPv6 `show ip route`**, and **clustered/multi-node `annotate_ospf_rib`**.
   - Offline Chrome CDP DOM test validating `.pnq-ov-panel` top clearance (`top >= 58`), Light-theme contrast, Prefix/Protocol live search filtering, `Copy MD` / `Export JSON`, and SPF Distance drawer.
2. **Deploy & Live Verify (`R9-Master` `192.168.1.23` & `R7-SAT` `192.168.1.18`):**
   - Deploy cleanly via `apply-eve-pnet.sh --quiesce-ingress` -> `apply-fixes.sh --host-only` -> `--check` -> `--reconcile`.
   - Live Chrome CDP check on `192.168.1.23` verifying `.pnq-ov-panel` clears `.pnq-undo-bar` & `#pnq-nh-pill` (`panelRect.top >= 58`, `×` button clickable!), prefix filter bar, Dark & Light snapshots saved to Desktop (`C:\Users\azamb\Desktop\Azam-Patches-OV-Snapshots\`), and zero leaked temporary labs.
