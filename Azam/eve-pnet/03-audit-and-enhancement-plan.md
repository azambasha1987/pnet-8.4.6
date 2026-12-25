# EVE-PNET Deep Code Audit & Enhancement Implementation Plan

**Scope:** Line-by-line audit of the Pure-Go `Azam/eve-pnet` bundle (`go/`, `ui/`, `overlays/`, `services/`, `system/`, `apply-eve-pnet.py`, `test-eve-pnet.py`) against PNETLab Go `8.4.6resolute1` + `Azam/Patches` on Master (`192.168.1.23`) and Satellites (`192.168.1.18`, `192.168.1.8`).  
**Constraint Alignment:** Keep `0` edits outside `Azam/eve-pnet/`, maintain `pnet-extd` `GOMEMLIMIT=16MiB` (`<12 MiB` idle RSS, `0.0%` idle CPU), preserve `36/36` `Azam/Patches`, and keep `GET /api/health` at `overall: "ok"`.

---

## 1. Issues Identified in Existing Features

| ID | Severity | Feature / File | Exact Root Cause & Observed Impact |
| :--- | :--- | :--- | :--- |
| **AUD-01** | **High** | `GAP-08` / `GAP-09` `go/internal/dockerext/dockerext.go` (`EnsureTemplateForImage`) | `"dind"` tier writes `--security-opt seccomp=unconfined --memory=2048m --pids-limit=256` into `dock_args`. PNETLab `pnetlab-execd` rejects `--security-opt` (`unsupported docker flag '--security-opt'`), so templates created via `dc commit ... dind` or UI Commit fail to boot (we fixed `overlays/docker_dind.yml`, not `dockerext.go`). |
| **AUD-02** | **High** | `GAP-04` `go/cmd/pnet-extd/main.go` (`refreshFirstMACSession`) + `overlays/eve-pnet-qemu-mac-hook` | (a) `by-session/<lab_session>.json` is written only on `firstmac/set` and `firstmac/sync`. Closing and reopening a lab assigns a new `<lab_session>`, causing `eve-pnet-qemu-mac-hook` to fall back to random stock MACs on Master & Satellites until the user re-opens Custom MAC and re-saves/syncs.<br>(b) Clearing all pinned MACs on a lab (`len(doc.Nodes) == 0`) hits early `return` in `refreshFirstMACSession`, leaving stale overrides active in `by-session/<lab_session>.json`.<br>(c) When MACs are pinned, the bash hook spawns `python3` plus a per-NIC `sed` subprocess inside a loop instead of fast Go rewriting. |
| **AUD-03** | **Medium-High** | `GAP-09` `go/cmd/pnet-extd/main.go` (`handleDockerAction`) + `ui/main-ext/devices-docker-ext.js` | (a) `/api/ext/docker/export` writes HTTP `200` + `Content-Disposition` headers before checking if Docker holds the image, causing invalid/missing refs to download corrupt 0-byte `.tar.zst` files instead of JSON `400/404`.<br>(b) `devices-docker-ext.js` uses `ref.split(':')`, breaking private registry references with a port (e.g., `registry.local:5000/img:v1`).<br>(c) `SyncToSatellite` transfers the Docker image tarball without copying/signing generated `templates/{intel,amd}/<stem>.yml` on Satellite hosts. |
| **AUD-04** | **Medium-High** | `GAP-01` `go/internal/configsets/configsets.go` + `ui/lab-ext/configsets.js` | (a) `SetScriptTimeout` persists `config_script_timeout` only inside `eve-pnet` `manifest.json`; it is never propagated to PNETLab's per-node `script_timeout` (`/api/labs/session/nodes/edit`).<br>(b) Button click handlers in `configsets.js` omit `try/catch`, failing silently in UI on server validation errors. |
| **AUD-05** | **Medium** | `GAP-10` / `GAP-11` `ui/console-ext/split-workspace.js` + `smart-console.js` | (a) `split-workspace.js` listens for `drop` on split cells reading `tabid`, but never sets `draggable="true"` or `dragstart` listeners on `.ctab` buttons.<br>(b) `dockCaptureFrame` clears `target.innerHTML = ''` on the final pane even when a live console occupies that cell.<br>(c) `smart-console.js` persists Custom Syntax Triggers via `/api/ext/syntax-profiles` (`pod_<pod>.json`), but never applies color highlights to `.xterm-rows`.<br>(d) `Broadcast Input` dispatches character `InputEvent` to `.xterm-helper-textarea`, which does not consistently drive xterm.js WebSocket `onData` across all terminal states; similarly VNC synthetic `KeyboardEvent` needs verification/fallback against noVNC/Guacamole VNC canvas. |
| **AUD-06** | **Medium** | `GAP-02` `go/internal/proxy/proxy.go` + `go/internal/auth/auth.go` + `ui/lab-ext/lab-ext.js` | (a) `enforceConsolePolicyRequest` inspects `?type=`, which is absent on `/console/console.html?nodes=...` or bare `/console/console.html`, so protocol-specific overrides (`vnc: native`, `telnet: html5`) only gate `/console/token_mint.php?type=...`.<br>(b) `CanEdit` checks `role == "editor"`, whereas PNETLab DB `users.role` stores numeric role IDs (`"0"` = admin).<br>(c) `applyConsolePolicyLock` uses a single `setTimeout(apply, 1200)` race instead of observing `#pnq-html5-toggle` mount. |
| **AUD-07** | **Medium** | `GAP-05` `ui/lab-ext/bpf-builder.js` + `go/internal/bpfwatch/bpf_linux.go` | (a) Modal expects raw `vunl<node_session>_<if>` typing (e.g., `vunl4022_0`), even though users only see node names & interface labels (`eth0`, `e0`).<br>(b) No live canvas badge overlays show active packet counts, no per-filter stop button exists, and Satellite-hosted TAP interfaces are not queried/started remotely. |
| **AUD-08** | **Medium** | `GAP-06` / `GAP-07` `go/cmd/pnet-extctl/main.go` + `go/internal/netadmin/netadmin.go` | (a) `subnets-apply` persists `wg0_cidr` without updating WireGuard configs when WireGuard is present.<br>(b) `revert-pending` restores `nat0` IP and `/etc/udhcpd-pnet.conf` without deleting temporary custom `MASQUERADE` / `PNETLAB-FWD` rules.<br>(c) `updatePnetTLSSAN` schedules `systemctl restart pnet-extd`, dropping active WebSocket consoles even though `pnet-extd`'s `tlsReloader` already reloads changed certs on disk automatically without restarting. |
| **AUD-09** | **Low** | `GAP-03` `ui/lab-ext/logicalmap.js` | Hotspot placement relies on blocking browser `prompt()` dialogs, lacks drag/delete hotspot controls, and the 5s LED poll replaces `<img src="...?t=...">`, refetching the diagram unnecessarily on every refresh tick. |

---

## 2. How to Enhance Existing Features (Zero-Overhead Design)

All enhancements run client-side on demand or event-driven inside existing `pnet-extd` / `pnet-extctl` hooks—adding **`0` background polling loops**, **`0` extra daemons**, and **sub-millisecond hot paths**:

1. **Zero-Drop Hot Reload & Seamless Session MAC Sync (Backend Core):**
   - Remove unnecessary `systemctl restart pnet-extd` from `ipv6-tls-san` (rely on `tlsReloader` mtime check; send `SIGHUP` log notice only -> zero dropped consoles).
   - Intercept `GET /api/labs/session/nodes` responses passively in `proxy.go` (`ModifyResponse` only if `first-mac/<lab-uuid>.json` exists -> ~`0` cost for labs without pinned MACs) or sync on node-start to refresh `by-session/<lab_session>.json` automatically on Master + configured Satellites.
   - Add a `pnet-extctl mac hook` Go fast-path (no `python3` or `sed` subshell spawns per QEMU interface).
2. **UX Polish Without Extra Memory (`GAP-01`, `GAP-03`, `GAP-04`, `GAP-05`, `GAP-09`, `GAP-10`, `GAP-11`):**
   - Auto-populate Node / Interface / Satellite pickers in `Custom MAC`, `BPF Filters`, `Logical Map`, and `Internal Subnets` directly from existing PNETLab endpoints (`/api/labs/session/nodes`, `/status/api.php?action=getClusterInfo`) — zero new server caches.
   - Separate `Logical Map` LED polling (update `.ep-led` class DOM attributes in-place) from image loading (`0` image re-fetch flicker), plus inline hotspot editor & drag repositioning.
   - Propagate `ConfigScriptTimeout` into PNETLab's per-node `script_timeout` field during `apply` / `tag_apply` / `timeout` save.
   - Add true `.ctab` `draggable="true"` tab drag-and-drop in `split-workspace.js` + non-destructive capture cell expansion (`1x2 -> 2x2`) + `MutationObserver`-backed live highlight rendering in `smart-console.js` + verified `ClipboardEvent('paste')` / WebSocket input broadcast.

---

## 3. Phased Implementation Plan

### Phase 1 — Correctness, Security & Zero-Regression Fixes (`AUD-01`–`AUD-04`, `AUD-08`)
1. **`dockerext.go` & `pnet-extd` (`AUD-01`, `AUD-03`):**
   - Update `EnsureTemplateForImage(..., "dind")` to match `overlays/docker_dind.yml` (`dock_args: --privileged --cap-add=SYS_ADMIN --net=none` + `ram: 2048`).
   - Add pre-flight image check (`/images/<ref>/json`) in `StreamExport` / `handleDockerAction` before streaming headers so missing images return clean HTTP `404` JSON.
   - Fix `devices-docker-ext.js` `lastIndexOf(':')` split for registry ports, and add `--sync-template` push + `pnetlab-template-sign` over SSH in `SyncToSatellite` when a matching custom `.yml` template exists on Master.
2. **`firstmac` Session Auto-Refresh & Go MAC Hook (`AUD-02`):**
   - Update `refreshFirstMACSession` so clearing all MACs writes an empty/clean `nodes: {}` session map (or removes the stale session file) instead of returning early.
   - Auto-refresh `by-session/<lab_session>.json` whenever `POST /api/labs/session/factory/create` or `POST /api/labs/session/nodes/start` completes for a lab that has pinned MACs in `first-mac/<lab-uuid>.json` (using an in-memory map of dirty UUIDs/no-op when untouched).
   - Add `pnet-extctl mac hook` Go subcommand and replace the `python3` + `sed` block inside `overlays/eve-pnet-qemu-mac-hook`.
3. **`netadmin` / `pnet-extctl` Cleanup & Zero-Drop TLS Reload (`AUD-08`):**
   - Remove `systemctl restart pnet-extd` from `updatePnetTLSSAN` (send `systemctl kill -s HUP pnet-extd` for audit logging; `tlsReloader` hot-reloads on next TLS handshake with `0` console drops).
   - Record added temporary custom `nat0` CIDR rules and delete them cleanly inside `revert-pending`; wire `Wg0CIDR` update hook only when `/etc/wireguard` / `pnwg0` exists, and display host readiness in `subnets` response.
4. **`configsets` Timeout & UI Errors (`AUD-04`):**
   - Apply saved `ConfigScriptTimeout` to matching nodes via `/api/labs/session/nodes/edit` (`script_timeout`), add `ValidSafeName` validation on `export_pack`, and wrap all `configsets.js` handlers in `try/catch` with visible status feedback.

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
