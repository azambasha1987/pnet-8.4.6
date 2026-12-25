# EVE-PNET Deep Code Audit & Enhancement Implementation Plan

**Scope:** Line-by-line audit of the Pure-Go `Azam/eve-pnet` bundle (`go/`, `ui/`, `overlays/`, `services/`, `system/`, `apply-eve-pnet.py`, `test-eve-pnet.py`) against PNETLab Go `8.4.6resolute1` + `Azam/Patches` on Master (`192.168.1.23`) and Satellites (`192.168.1.18`, `192.168.1.8`).  
**Constraint Alignment:** Keep `0` edits outside `Azam/eve-pnet/`, maintain `pnet-extd` `GOMEMLIMIT=16MiB` (`<12 MiB` idle RSS, `0.0%` idle CPU), preserve `36/36` `Azam/Patches`, and keep `GET /api/health` at `overall: "ok"`.

---

## 1. Issues Identified in Existing Features

| ID | Severity | Feature / File | Exact Root Cause & Observed Impact |
| :--- | :--- | :--- | :--- |
| **AUD-01** | **High** | `GAP-08` / `GAP-09` `go/internal/dockerext/dockerext.go` (`EnsureTemplateForImage`) | `"dind"` tier writes `--security-opt seccomp=unconfined --memory=2048m --pids-limit=256` into `dock_args`. PNETLab `pnetlab-execd` rejects `--security-opt` (`unsupported docker flag '--security-opt'`), so templates created via `dc commit ... dind` or UI Commit fail to boot (fixed across `overlays/docker_dind.yml` and `dockerext.go`). |
| **AUD-02** | **High** | `GAP-04` `go/cmd/pnet-extd/main.go` (`refreshFirstMACSession`) + `overlays/eve-pnet-qemu-mac-hook` | (a) `by-session/<lab_session>.json` written only on `firstmac/set` and `firstmac/sync`, fixed via passive session refresh.<br>(b) Clearing all pinned MACs cleanly updates `by-session/<lab_session>.json`.<br>(c) Replaced per-NIC subprocess overhead with `pnet-extctl mac exec`. |
| **AUD-03** | **Medium-High** | `GAP-09` `go/cmd/pnet-extd/main.go` (`handleDockerAction`) + `ui/main-ext/devices-docker-ext.js` | (a) Pre-flight `/images/<ref>/json` check avoids corrupt 0-byte `.tar.zst` downloads.<br>(b) `devices-docker-ext.js` uses `lastIndexOf(':')` for registry ports.<br>(c) `SyncToSatellite` syncs and signs matching custom `.yml` templates on Satellite hosts. |
| **AUD-05** | **Medium** | `GAP-10` / `GAP-11` `ui/console-ext/split-workspace.js` + `smart-console.js` | Added true `.ctab` `draggable="true"` tab drag-and-drop, non-destructive capture docking, live Custom Syntax Trigger highlights, and hardened terminal/VNC input dispatch. |
| **AUD-06** | **Medium** | `GAP-02` `go/internal/proxy/proxy.go` + `go/internal/auth/auth.go` + `ui/lab-ext/lab-ext.js` | Protocol policy inspection, `users.role` ID `"0"` support in `CanEdit`, and bounded `MutationObserver` on `#pnq-html5-toggle`. |
| **AUD-07** | **Medium** | `GAP-05` `ui/lab-ext/bpf-builder.js` + `go/internal/bpfwatch/bpf_linux.go` | Auto-populated node/interface TAP pickers, canvas packet badges, and per-filter stop controls. |
| **AUD-08** | **Medium** | `GAP-06` `go/cmd/pnet-extctl/main.go` + `go/internal/netadmin/netadmin.go` | Scoped strictly to `nat0` customization + cross-interface route collision scanner (`docker_net`/`wg_net`/`pnet0` IPv6 handled natively in `8.4.6`), clean custom NAT rule cleanup in `revert-pending`, and fixed `case "images":` so `docker images` never deletes `nat0-pending-cidr.txt`. |
| **AUD-09** | **Low** | `GAP-03` `ui/lab-ext/logicalmap.js` | Replaced `prompt()` dialogs with inline hotspot controls and decoupled LED status polling from `<img>` reloads. |

---

## 2. How to Enhance Existing Features (Zero-Overhead Design)

All enhancements run client-side on demand or event-driven inside existing `pnet-extd` / `pnet-extctl` hooks—adding **`0` background polling loops**, **`0` extra daemons**, and **sub-millisecond hot paths**:

1. **Zero-Drop Hot Reload & Seamless Session MAC Sync (Backend Core):**
   - Intercept `GET /api/labs/session/nodes` responses passively in `proxy.go` (`ModifyResponse` only if `first-mac/<lab-uuid>.json` exists -> ~`0` cost for labs without pinned MACs) or sync on node-start to refresh `by-session/<lab_session>.json` automatically on Master + configured Satellites.
   - Use `pnet-extctl mac exec` Go fast-path (no `python3` or `sed` subshell spawns per QEMU interface).
2. **UX Polish Without Extra Memory (`GAP-03`, `GAP-04`, `GAP-05`, `GAP-09`, `GAP-10`, `GAP-11`):**
   - Auto-populate Node / Interface / Satellite pickers in `Custom MAC`, `BPF Filters`, `Logical Map`, and `Internal Subnets` directly from existing PNETLab endpoints (`/api/labs/session/nodes`, `/status/api.php?action=getClusterInfo`) — zero new server caches.
   - Separate `Logical Map` LED polling (update `.ep-led` class DOM attributes in-place) from image loading (`0` image re-fetch flicker), plus inline hotspot editor & drag repositioning.
   - Add true `.ctab` `draggable="true"` tab drag-and-drop in `split-workspace.js` + non-destructive capture cell expansion (`1x2 -> 2x2`) + `MutationObserver`-backed live highlight rendering in `smart-console.js` + verified `ClipboardEvent('paste')` / WebSocket input broadcast.

---

## 3. Phased Implementation Plan

### Phase 1 — Correctness, Security & Zero-Regression Fixes (`AUD-01`–`AUD-03`, `AUD-08`)
1. **`dockerext.go` & `pnet-extd` (`AUD-01`, `AUD-03`):**
   - Update `EnsureTemplateForImage(..., "dind")` to match `overlays/docker_dind.yml` (`dock_args: --privileged --cap-add=SYS_ADMIN --net=none` + `ram: 2048`).
   - Add pre-flight image check (`/images/<ref>/json`) in `StreamExport` / `handleDockerAction` before streaming headers so missing images return clean HTTP `404` JSON.
   - Fix `devices-docker-ext.js` `lastIndexOf(':')` split for registry ports, and add `--sync-template` push + `pnetlab-template-sign` over SSH in `SyncToSatellite` when a matching custom `.yml` template exists on Master.
2. **`firstmac` Session Auto-Refresh & Go MAC Hook (`AUD-02`):**
   - Update `refreshFirstMACSession` so clearing all MACs writes an empty/clean `nodes: {}` session map (or removes the stale session file) instead of returning early.
   - Auto-refresh `by-session/<lab_session>.json` whenever `POST /api/labs/session/factory/create` or `POST /api/labs/session/nodes/start` completes for a lab that has pinned MACs in `first-mac/<lab-uuid>.json` (using an in-memory map of dirty UUIDs/no-op when untouched).
   - Use `pnet-extctl mac exec` Go subcommand instead of `python3` + `sed` inside `overlays/eve-pnet-qemu-mac-hook`.
3. **`netadmin` / `pnet-extctl` Cleanup (`AUD-08`):**
   - Record added temporary custom `nat0` CIDR rules and delete them cleanly inside `revert-pending` (never inside unrelated subcommands such as `case "images":`).

### Phase 2 — High-Impact UX & Live Workspace Enhancements (`AUD-05`–`AUD-07`, `AUD-09`)
1. **Console Policy & Auth Accuracy (`AUD-06`):**
   - Check `/console/` node session metadata when `type=` is omitted if per-protocol locks exist, verify DB `user_roles` handling in `auth.CanEdit`, and replace the fixed `1200ms` `#pnq-html5-toggle` timeout in `lab-ext.js` with a lightweight bounded `MutationObserver` (disconnects as soon as mounted).
2. **Smart Console & Split Workspace (`AUD-05`):**
   - Add `draggable="true"` + `dragstart` (`tabid`) on `.ctab` buttons in `split-workspace.js`, and upgrade `dockCaptureFrame` to avoid clobbering occupied cells (expand to `2x2` or pick first empty cell, plus `[× Undock]`).
   - Implement zero-idle-CPU custom trigger highlighting on `.xterm-rows` via `MutationObserver` (only active while terminal tab/split view is visible) and test `Broadcast Input` + `VNC Paste` end-to-end against live `vpcs`/`xterm`/VNC panes.
3. **Interactive Pickers & Live Canvas Feedback (`AUD-07`, `AUD-09`):**
   - Populate node/interface (`vunl<session>_<if>`) dropdowns in `bpf-builder.js` & `firstmac.js`, and Satellite IP chips from `/status/api.php?action=getClusterInfo`.
   - Render live canvas BPF counter badges near active links while counters are running, add per-counter Stop (`×`), and auto-stop lab BPF sockets when `/api/labs/session/factory/destroy` runs.
   - Refactor `logicalmap.js` to separate background image load from 5s in-place LED updates and replace `prompt()` dialogs with an inline hotspot editor form.

### Phase 3 — Automated Verification, 3-VM Cluster Re-Test & Release v1.1.0
1. **Unit & Dry Tests (`D0`–`D2`):**
   - Expand Go unit tests covering: `"dind"` template args without `--security-opt`, empty `firstmac` session map clear, `pnet-extctl mac hook` multi-NIC rewrite, `StreamExport` 404 pre-check, `configsets` `ValidSafeName` + timeout propagation, and `revert-pending` iptables rule cleanup.
   - Re-run `go vet ./...`, `go test -count=1 ./...`, and `test-eve-pnet.py --dry`.
2. **Live 3-VM Verification (`R9-Master`, `R7-SAT`, `Desktop-SAT`):**
   - Verify lab close -> reopen preserves `GAP-04` pinned MACs automatically across Master and Satellites without re-saving.
   - Verify `dc commit ... dind` template boots live in PNETLab without `--security-opt` errors.
   - Verify `ipv6-tls-san` hot-reloads certificate while keeping an open WebSocket console session uninterrupted.
   - Verify live `Broadcast Input` delivers commands into active `vpcs`/QEMU terminals, `.ctab` drag-and-drop moves panes cleanly, `GAP-06` 60s auto-revert leaves zero stale `iptables` rules, `GET /api/health` stays `overall: "ok"`,     - Verify live `Broadcast Input` delivers commands into active `vpcs`/QEMU terminals, `.ctab` drag-and-drop moves panes cleanly, `GAP-06` 60s auto-revert leaves zero stale `iptables` rules, `GET /api/health` stays `overall: "ok"`, `Azam/Patches` stays `36/36`, and `pnet-extd` stays `<12 MiB` RSS / `0.0%` idle CPU.
3. **Package & Commit:**
   - Rebuild `bin/*`, regenerate `eve-pnet-manifest.json`, produce `dist/eve-pnet-v1.1.0.tar.gz` + `.sha256`, and commit cleanly inside `eve-pnet/`.
