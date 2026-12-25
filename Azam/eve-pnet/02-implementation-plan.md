# Implementation Plan: Self-Contained Pure-Go Patch Bundle (`eve-pnet/`) for Selected Features (`GAP-01` – `GAP-11`)

**Target Platform:** `pnetlab-go 8.4.1resolute1` (Ubuntu 26.04 LTS "Resolute") + `Azam-Patches`  
**Scope:** Strictly the **11 user-selected items** (`GAP-01` – `GAP-11`) with zero-overhead Go optimizations and zero-blocker safeguards.  
**Core Isolation Rule:** **Zero modifications to existing repository code or packages** (`pnetlab-debs/`, `install-pnetlab-8.4.1-resolute.sh`, `Azam-Patches/`, `Azam-Docs/`, `oci-images.json`). All source code, binaries, UI overlays, systemd units, and the patch applier live exclusively inside `f:\pnet-go\eve-pnet\` and are deployed/reverted via an `Azam-Patches`-style patch engine (`apply-eve-pnet.sh` / `apply-eve-pnet.py`).  
**Performance & Blocker Guarantee:** `pnet-extd` runs at **`~6–10 MB` RSS** (`GOMEMLIMIT=16MiB`, `MemoryMax=32M`, `0.0%` idle CPU), all UI/console/CLI features add **0 MB permanent server RAM**, and an automatic **`OnFailure=eve-pnet-failsafe.service`** ensures PNETLab `:443` access can **never** be blocked.

---

## 1. Non-Invasive Patch-Bundle Architecture (`eve-pnet/` Isolation)

Just like `Azam-Patches/` applies hotfixes cleanly on top of the stock `pnetlab-go` `.deb` without altering upstream source, **`eve-pnet/` is a 100% self-contained, reversible feature pack**.

### 1.1 `eve-pnet/` Directory Layout
```text
eve-pnet/
├── README.md                              # Curated scope summary (11 items)
├── EVE-vs-PNETLab-Overview.docx           # Word overview
├── 01-missing-features-deep-analysis.md   # Technical gap breakdown
├── 01-Missing-Features-Deep-Analysis.docx # Word gap breakdown
├── 02-implementation-plan.md              # This plan
├── 02-Implementation-Plan.docx            # Word implementation plan
├── build.sh                               # Reproducible Go build + SHA-256 manifest generator
├── eve-pnet-manifest.json                 # Declarative manifest + SHA-256 hashes
├── apply-eve-pnet.sh                      # One-command applier (--apply/--dry-run/--check/--rollback/--quiesce-ingress/--reconcile/--satellite)
├── apply-eve-pnet.py                      # Idempotent patcher, ingress auto-detect, /var/lib/eve-pnet/backups/ & verifier
├── test-eve-pnet.py                       # Automated verification, failsafe, Azam-Patches coexistence & resource-budget suite
├── go/                                    # Pure-Go source module (GOOS=linux GOARCH=amd64 CGO_ENABLED=0)
│   ├── go.mod
│   ├── cmd/
│   │   ├── pnet-extd/                     # Single ultra-lean Go daemon (GOMEMLIMIT=16MiB, GOGC=25, MemoryMax=32M)
│   │   ├── pnet-extctl/                   # Zero-daemon Go CLI (subnets+collision scan, NAT/IPv6 reconcile, mac, docker, sat probe)
│   │   └── dc/                            # Fast Go CLI wrapper for Docker (GAP-09)
│   └── internal/
│       ├── auth/                          # Loopback 127.0.0.1:8024 /api/auth cache (3-5s TTL, max 256) + RBAC + policy
│       ├── proxy/                         # Raw net.Conn WebSocket splicer (32KB sync.Pool) + FlushInterval:-1 + in-memory /ext/loader.js HTML injector
│       ├── configsets/                    # GAP-01: Multi-config sets, tag apply, diff, lint, 2-worker opt-in push, pack export
│       ├── logicalmap/                    # GAP-03: Multi-tab SVG/PNG diagrams (/api/ext/logicalmap/image), hotspots, status LEDs
│       ├── firstmac/                      # GAP-04: Vendor OUI MAC generator + multi-NIC (eth0/eth1+) override
│       ├── bpfwatch/                      # GAP-05: Zero-copy kernel cBPF counters (getsockopt PACKET_STATISTICS)
│       ├── netadmin/                      # GAP-06 + GAP-07: Collision scan, udhcpd-pnet.conf nat0, daemon.json merge, interfaces.d IPv6 + TLS SAN
│       └── dockerext/                     # GAP-08 + GAP-09: /var/run/docker.sock streaming .tar/.tar.zst, commit, sat sync
├── bin/                                   # Pre-compiled static Linux x86_64 ELF binaries (-trimpath -ldflags="-s -w")
│   ├── pnet-extd
│   ├── pnet-extctl
│   └── dc
├── ui/                                    # Same-origin /ext/ Vanilla ES Modules (CSP-clean, zero disk edits to html/islands)
│   ├── loader.js                          # In-proxy injected lazy router attaching via verified DOM hooks (#pnq-html5-toggle, .svelte-flow__node.selected)
│   ├── main-ext/                          # Dashboard extensions (users.js, system.js, network.js, devices.js)
│   ├── lab-ext/                           # Lab canvas extensions (configsets, first-mac, logicalmap, bpf-builder, split-open)
│   └── console-ext/                       # GAP-10, GAP-11 (split presets, zero-drop reparent, diff, filters, VNC keystroke paste)
├── overlays/                              # Host runtime hooks deployed cleanly (backups in /var/lib/eve-pnet/backups/)
│   ├── eve-pnet-qemu-mac-hook             # Installed at /usr/local/sbin/; /opt/qemu-<ver>/bin/qemu-system-* symlinked -> execs /usr/bin/qemu-system-* (pnet-qemu-wrapper)
│   └── docker_dind.yml                    # GAP-08: Dormant 0-byte DinD template (--memory/--pids-limit, auto-signed via pnetlab-template-sign)
├── services/                              # Systemd units, failsafe, net-reconcile & upgrade self-healing
│   ├── pnet-extd.service                  # MemoryMax=32M, GOMEMLIMIT=16MiB, GOGC=25, ExecStartPre port check, OnFailure failsafe
│   ├── eve-pnet-failsafe.service          # Restores pnetlab-webd onto :443/:80 in <1s if pnet-extd ever fails
│   ├── eve-pnet-netapply.service          # After=pnetlab-ovfstartup.service docker.service (re-asserts nat0/wg0/IPv6 after ovfstartup & pnet-fwd-reconcile)
│   ├── 90-eve-pnet-nat.conf               # Docker ExecStartPost drop-in keeping custom nat0 FORWARD/MASQUERADE rules across Docker restarts
│   ├── eve-pnet-postupgrade.path          # TriggerLimitIntervalSec=0 watching pnetlab-go*/pnetlab-qemu* dpkg lists
│   └── eve-pnet-postupgrade.service       # Ordered After=pnet-azam-postupgrade.service (reconciles :443, QEMU symlinks, DinD signature)
└── system/                                # APT hook & self-heal helper
    ├── 99-eve-pnet-patches
    ├── 98-eve-pnet-ipv6.conf              # /etc/sysctl.d/98-eve-pnet-ipv6.conf (never touches zz-pnetlab-qemu.conf)
    └── eve-pnet-selfheal
```

### 1.2 Apply, Full `pnet-go` & `Azam-Patches` Coexistence, and Zero-Blocker Rollback
1. **No Existing Repo Files Modified:** `Azam-Patches/`, `install-pnetlab-8.4.1-resolute.sh`, and `pnetlab-debs/` remain completely untouched in `f:\pnet-go`. *(Fresh-install order: run `install-pnetlab-8.4.1-resolute.sh` first before copying/applying `eve-pnet/`, so `verify_bundle()` does not flag `eve-pnet/` files.)*
2. **Deep-Audit Conflict Elimination Matrix (`pnetlab-go 8.4.1resolute1` + `Azam-Patches`):**
   - **Zero Disk Edits to Fingerprinted Upstream UI/Binaries (`pnet-azam-selfheal` Safe):** `Azam-Patches` tracks SHA-256 hashes (`IDX_SHA`, `THM_IDX_SHA`, `LAB_SHELL_SHA`, `WEBD_SHA`) of `main/index.html`, `themes/default/index.html`, `themes/default/islands/js/lab-shell.*.js`, and `/usr/sbin/pnetlab-webd`, AND deletes all `*.orig` files under `/opt/unetlab/html/`, `/opt/unetlab/scripts/`, and `/opt/ovf/` during upgrades. Therefore, `eve-pnet`:
     - Makes **zero disk edits** to any HTML file, `lab-shell.*.js`, or `/usr/sbin/pnetlab-webd`. Instead, `pnet-extd` injects `<script type="module" src="/ext/loader.js?v=..."></script>` **in-memory** on HTML responses for `main/index.html`, `themes/default/index.html`, and `console/console.html` (`<0.05 ms`, uncompressed upstream fetch from `127.0.0.1:8024`). All backups go strictly to **`/var/lib/eve-pnet/backups/`** (never `.orig` inside `/opt/unetlab/`).
     - Keeps all `Azam-Patches` JS (`patch-console-names.py`, `patch-canvas-fitview.py`, `patch-deco-styles.py`, `patch-lab-layout.py`) and ELF (`patch-path-validator.py`, `patch-export-limits.py`) `--check` gates 100% green and preserves `#<node_name>` URL fragments, Fit View centering, and `window.PnqLayout`.
   - **Symlink Rule for `pnet-qemu-wrapper` (`apply-optimizations.sh` Safe):** `Azam-Patches` skips symlinks (`if [ -L "$_qopt" ]; then continue; fi`) inside `/opt/qemu-*/bin/qemu-system-*` and checks byte-equality of `/usr/bin/qemu-system-x86_64` against `pnet-qemu-wrapper`. Putting a regular file at `/opt/qemu-<ver>/bin/qemu-system-*` would cause `Azam-Patches` to wrap it inside `pnet-qemu-wrapper` as `.real`! Therefore, `eve-pnet` installs `eve-pnet-qemu-mac-hook` at `/usr/local/sbin/eve-pnet-qemu-mac-hook` and points `/opt/qemu-<ver>/bin/qemu-system-{x86_64,i386}` to it as a **symlink** (`ln -sfn`), leaving `/usr/bin/qemu-system-*` byte-identical to `pnet-qemu-wrapper` and keeping `99-pnet-tap.rules` + `vhost=on`/`mq=on` optimizations intact.
   - **Preventing `Azam-Patches` `:443` Ingress Contention:** `Azam-Patches` `_reconcile_web_ingress()` resets `trust_forwarded = no` and unmasks `pnetlab-webd.socket` onto `:443/:80` when `apache2` is inactive:
     - On **APT upgrades**, `eve-pnet-postupgrade.service` runs `After=pnet-azam-postupgrade.service` and runs `--reconcile` (re-masking `pnetlab-webd.socket`, restoring `trust_forwarded = yes`, re-verifying QEMU symlinks, and re-signing `docker_dind.yml`).
     - On **manual `Azam-Patches/apply-fixes.sh` runs**, run `sudo bash eve-pnet/apply-eve-pnet.sh --quiesce-ingress` first (so `pnet-extd` temporarily yields `:443` while `apply-fixes.py` finishes cleanly), then `sudo bash eve-pnet/apply-eve-pnet.sh --reconcile` afterward.
   - **Protecting `pnetlab-host-tune`, `zz-pnetlab-qemu.conf`, & `.unl` Sanitizer:** `eve-pnet` never touches `/etc/udev/rules.d/80-ifupdown.rules`, CPU affinity units (`pnetlab-host-tune plan`), `/etc/sysctl.d/zz-pnetlab-qemu.conf`, `halt_poll_ns`, `THP`, or `systemd-networkd` masks. All per-lab `eve-pnet` state lives outside `.unl` XML in `/opt/unetlab/data/eve-pnet/` keyed by `<lab-uuid>`, so `pnet-sanitize-labs.py` (`SANITIZER_VERSION >= 8`) can never strip or collide with `eve-pnet` metadata, and all `eve-pnet` lab writes acquire `<lab>.unl.lock.flock` identically to `pnetlab-webd`.
   - **Docker Manifest Signing & `netcfg` / `ovfstartup` Boot Ordering:** Verified in Sections `GAP-06`, `GAP-07`, and `GAP-08` below (auto-signing `docker_dind.yml` via `pnetlab-template-sign`, JSON-merging `daemon.json` with `default-address-pools`, reconciling `nat0` across `pnet-fwd-reconcile.sh`, and placing IPv6 in `/etc/network/interfaces.d/90-eve-pnet-ipv6` so `pnetlab-netcfg.sh`'s single-stanza `pnet0` assertion never fails).
3. **Apply on Master (`sudo bash eve-pnet/apply-eve-pnet.sh`):**
   - Verifies SHA-256 hashes against `eve-pnet-manifest.json`.
   - Auto-detects Apache ingress: if `apache2` is active on `:443`, binds `pnet-extd` on `127.0.0.1:8028 -> 127.0.0.1:8024`; on Pure-Go hosts, binds `pnet-extd` on `:443`/`:80`, masks/stops `pnetlab-webd.socket`, and sets `trust_forwarded = yes` in `/etc/pnetlab/webd.conf` (`pnetlab-webd.service` stays active natively on `127.0.0.1:8024`).
   - Installs `bin/*` (`pnet-extd`, `pnet-extctl`, `dc`), installs `/usr/local/sbin/eve-pnet-qemu-mac-hook` + symlinks `/opt/qemu-<ver>/bin/qemu-system-{x86_64,i386}`, deploys `/opt/unetlab/html/ext/`, deploys `docker_dind.yml` + runs `pnetlab-template-sign`, and installs systemd units (`pnet-extd`, `eve-pnet-failsafe`, `eve-pnet-netapply`, `eve-pnet-postupgrade`).
4. **Zero-Blocker Failsafe (`OnFailure=eve-pnet-failsafe.service`):**
   - If `pnet-extd.service` ever fails to bind or crashes, `eve-pnet-failsafe.service` automatically unmasks and restarts `pnetlab-webd.socket` directly onto `:443/:80` (`<1s`) so PNETLab itself is **never inaccessible**.
5. **Apply on Satellites (`--satellite`) & Clean Rollback (`--rollback`):**
   - `--satellite` deploys only `pnet-extctl` and `eve-pnet-qemu-mac-hook` symlinks (zero web daemon on Satellites; never creates `/dev/shm/pnet-trace/` or `vunl*`/`vnet*` orphans).
   - `--rollback` stops `pnet-extd`, restores every backed-up file from `/var/lib/eve-pnet/backups/` (including QEMU symlinks, `webd.conf`, network configs, and `pnetlab-webd.socket`), removes `/usr/local/lib/eve-pnet/` and `/opt/unetlab/html/ext/`, and puts `pnetlab-webd` back on `:443/:80`.

---

## 2. Pure-Go Strategy & True Resource Footprint

### 2.1 Why Pure Go + Browser-Side Execution Keeps CPU/RAM Near Zero
| Component | Execution Model | Permanent Server RAM | Idle Server CPU |
| :--- | :--- | :--- | :--- |
| **`pnet-extd` (only resident binary)** | Compiled Go (`GOMEMLIMIT=16MiB`, `GOGC=25`, `MemoryMax=32M`), raw WebSocket splicing (`32KB sync.Pool`), `FlushInterval:-1`, 3–5s loopback `127.0.0.1:8024/api/auth` cache (`max 256` entries, zero SQLite driver) | **~6–10 MB RSS** | **0.0%** |
| **`GAP-10` & `GAP-11` (Split views, zero-drop reparent, filters, diff, syntax, VNC paste)** | **100% Client-Side Browser JS** (reusing existing `180 KB` capped `logBuf`) | **0 MB** | **0.0%** |
| **`GAP-04`, `GAP-06`, `GAP-07`, `GAP-08`, `GAP-09`** | **On-Demand CLI / Hook** (`pnet-extctl`, `dc`, `eve-pnet-qemu-mac-hook`, dormant `docker_dind.yml`) | **0 MB** | **0.0%** |
| **`GAP-01`, `GAP-02`, `GAP-03`** | **Event-Driven File/JSON Reads** (zero background timers/loops; explicit light pack export instead of re-zipping 1 GB+ lab archives) | **0 MB** | **0.0%** |
| **`GAP-05` (Kernel cBPF Traffic Filters)** | **Zero-Copy `getsockopt(PACKET_STATISTICS)`** (`16` bytes/sec while drawer open; `SO_RCVBUFFORCE=4096`; auto-closes on drawer close / `timeout_ms`) | **<1 MB active** (`0 MB` closed) | **~0.01% active** (`0.0%` closed) |

### 2.2 Security & Safety Guardrails
1. **Strict RBAC & Lock Enforcement:** Admin-only gates on `GAP-02`, `GAP-06`, `GAP-07`, `GAP-08`, `GAP-09`; lab edit permission + `lock == 0` enforcement on `GAP-01`, `GAP-03`, `GAP-04`, `GAP-05`.
2. **Sandboxed Kernel cBPF (`GAP-05`):** `tcpdump -d` validation under `NoNewPrivileges=yes` (no shell, max 256 chars, max 128 BPF instructions, max 8 active filters/lab, max 300s timeout, auto-socket cleanup on session destroy/logout).
3. **Isolated DinD & Streaming Docker (`GAP-08`, `GAP-09`):** `docker_dind.yml` runs isolated internal `dockerd` with `--memory` and `--pids-limit` caps (never mounting host `/var/run/docker.sock` inside a lab node); `save`/`load` stream via `io.Copy` over UNIX socket with free-disk pre-check.
4. **Dead-Man Network Auto-Revert (`GAP-06`, `GAP-07`):** Applying `pnet0` IPv6 or `wg0`/`nat0` changes arms a 60s transient systemd revert timer cancelled only upon browser `/api/health` confirmation.

---

## 3. Feature-by-Feature Implementation Blueprint (`GAP-01` – `GAP-11`)

### Phase 1 (P0) — Core Patch Engine, Multi-Config Sets & Custom NIC MACs

#### Foundation: `eve-pnet` Patch Engine, `build.sh` & `pnet-extd`
- Build `eve-pnet/build.sh` (`CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w"`) + `eve-pnet-manifest.json` SHA-256 generator.
- Build `go/cmd/pnet-extd` (raw WebSocket splicing, `GOMEMLIMIT=16MiB`, failsafe unit), `apply-eve-pnet.py`, `apply-eve-pnet.sh`, and self-healing hooks.

#### `GAP-01`: Multi-Configuration Sets (Zero-Wipe Option + Tag Apply)
- **Go (`internal/configsets`):** Store sets in `/opt/unetlab/data/eve-pnet/configsets/<lab-uuid>/<set-name>/<node-id>.cfg` + `manifest.json` (`active_set`, `per_node_set`, `config_script_timeout`).
- **Endpoints:** `GET /api/ext/configsets`, `POST /api/ext/configsets/{create,rename,delete,apply,reset,export_pack,import_pack,node_set,tag_apply,timeout,diff,live_push}`.
- **PNETLab Go Enhancements:**
  - **Default Zero-RAM Apply:** Writes `.cfg` files directly to PNETLab's startup-config slot (`0 MB`, `<2 ms`).
  - **Tag-Based Apply:** Filter target nodes by PNETLab's existing node `tags` (`smart_annotations`, e.g., apply `BGP-Fault` only to `core` nodes).
  - **Opt-In Live Push (No Heavy VM Reboot):** Optional manual **"Live Apply"** button using `pnet-pushconfig.py` / `config_*.py`, capped by a **2-worker Go semaphore** so heavy `nxosv9k`/`cat9kv` VMs aren't rebooted and Python workers never spike RAM.
  - **Safety & Portability:** Auto-snapshot current configs into `_pre_apply` before overwrite; lint `.txt`/`.zip` imports against lab nodes/interfaces; export/import lightweight **Config-Set Packs** (`.zip`/`.json`, **0 ms impact** on normal `/api/export`).
- **UI (`ui/lab-ext/configsets.js`):** Config Set toolbar (`+ New`, `Rename`, `Delete`, `Diff`, `Apply by Tag`, `Live Push`, `Import/Export Pack`, `Reset`, `Script Timeout`) + per-node dropdown.

#### `GAP-04`: Custom NIC MAC Pinning (`first_eth_mac` + Multi-NIC)
- **Go (`internal/firstmac`):** Validate strict unicast IEEE MAC, provide **"Generate Valid MAC"** with vendor OUI presets (Cisco/F5/PaloAlto/VMware), and allow optional MAC pinning on **`eth0` and secondary NICs (`eth1`+)** for HA firewalls (`ASAv`/`FTD`/`PA`/`vSRX`). Stored outside `.unl` XML in `/opt/unetlab/data/eve-pnet/first-mac/<lab-uuid>.json` (immune to `pnet-sanitize-labs.py`) and synced to Satellites before node start.
- **Runtime Hook (`overlays/eve-pnet-qemu-mac-hook`):** Installed at `/usr/local/sbin/eve-pnet-qemu-mac-hook` and symlinked from `/opt/qemu-<ver>/bin/qemu-system-{x86_64,i386}` (`apply-optimizations.sh` explicitly skips symlinks, and `/usr/bin/qemu-system-*` stays byte-identical to `pnet-qemu-wrapper` so `Azam-Patches/scripts/test-suite.py` stays green). Resolves `(pod, lab_uuid, node_id)` from `$(pwd)`, rewrites matching `netdev=net<idx>` `mac=` args while preserving `vhost=on`/`mq=on`/`virtio-net-pci`/`e1000`, sets `_EVE_PNET_MAC_DONE=1`, and `exec`s `/usr/bin/qemu-system-*` (`<0.5 ms`, `0 MB` RAM).
- **UI (`ui/lab-ext/firstmac.js`):** `Custom MAC (eth0 / ethN)` fields + OUI generator button in QEMU Add/Edit Node modal.

---

### Phase 2 (P1) — Split Console Workspace, Forced Console Policy & Logical Topology

#### `GAP-10`: Redesigned HTML5 Console Workspace (Split Views & Capture Docking)
- **UI (`ui/console-ext/split-workspace.js`):** Non-destructive split controller attached via in-proxy `/ext/loader.js` on `/console/console.html` + `/themes/default/` (**0 MB server RAM / 0% server CPU**, zero edits to `lab-shell.*.js`):
  - **Canvas Multi-Select -> "Open in Split View":** Right-click 2–4 `.svelte-flow__node.selected[data-id]` nodes on the lab canvas to open them side-by-side in `1x2`, `2x1`, or `2x2` grid presets (persisted per lab in `localStorage`).
  - **Zero-Drop Tab Dragging:** Drag tabs within or between split panes by reparenting the live `xterm`/`noVNC` DOM container and WebSocket **without disconnecting**.
  - **Unified Capture Docking:** Drag or dock `pnet-capture-web` iframes side-by-side in any split pane next to the routers (`R1 | R2 | Capture`).

#### `GAP-11`: Smarter Consoles (Filters, Split Diff, Custom Triggers & VNC Keystroke Paste)
- **UI (`ui/console-ext/smart-console.js`) + Go (`/api/ext/syntax-profiles`):**
  - **Per-Pane Output Filter + Presets:** Client-side search/regex over existing capped `logBuf` with 1-click presets (`Errors/Tracebacks`, `BGP/OSPF`, `Interface Down`).
  - **Side-by-Side Split Output Diff + Broadcast Input:** Compare `show` output between Left and Right split panes, plus optional broadcast-command toggle across visible panes.
  - **Custom User Highlight Triggers:** Pin lab-specific ASNs, VRFs, or peer IPs in `console-syntax.js` (per-pod custom JSON `<10 KB`).
  - **VNC "Type Paste Text" Macro + Controls:** Inject pasted config lines as clean keystrokes for BIOS/GRUB/firewalls where VNC clipboard isn't supported, plus Scaling (`Fit`/`1:1`/`Remote Resize`), Quality slider, and Clipboard drawer in `.rdp-toolbar`.

#### `GAP-02`: Forced Console Mode per User (`any` / `native` / `html5`)
- **Go (`internal/auth`):** Admin-only `POST /api/ext/users/console-policy` supporting `any | native | html5` **plus per-protocol rules** (e.g., force `html5` for Telnet/Serial while allowing `native` VNC/RDP) and **Role-level defaults**. Blocks `POST /users/api.php?action=set_html5` and `/console/` launches (`403`) when locked to `native`, and enriches `GET /api/auth` (`html5` field used by `lab-shell.*.js` `window.HTML5`) without modifying `lab-shell.*.js` (`patch-console-names.py` `#<node_name>` URL fragments stay intact).
- **UI (`ui/main-ext/users-console-policy.js`):** Policy selectors in Users & Roles modals + `#pnq-html5-toggle` lock badge via `/ext/loader.js`.

#### `GAP-03`: Custom Design Logical Topology Editor (+ Live LEDs, SVG & Multi-Tab)
- **Go (`internal/logicalmap`):** Support **sanitized vector SVG** + high-DPI PNG/JPG uploads (max 10 MB) and **multiple diagram tabs per lab** (`Physical`, `L3 Routing`, etc.) with hotspot JSON (`node` or `custom` `telnet://`/`ssh://`/`rdp://`/`vnc://`/`https://`). Serve diagrams exclusively from same-origin `/api/ext/logicalmap/image?...` (`X-Content-Type-Options: nosniff`, never `blob:` URLs, matching `pnetlab-webd`'s `img-src 'self' data:` CSP).
- **UI (`ui/lab-ext/logicalmap.js`):** Interactive viewer/editor with zoom/autofit, **live green/grey/red node status LEDs** wired to existing `/api/labs/session/nodestatus` polling, and **one-click console/link launch**.

---

### Phase 3 (P2) — Zero-Copy Kernel cBPF Filters, Subnets & Docker Parity

#### `GAP-05`: Arbitrary PCAP/BPF Traffic Filters (+ Offline Builder & Protocol Inspector Link)
- **Go (`internal/bpfwatch`):** Sandboxed `tcpdump -d` compiler + **zero-copy kernel cBPF counters** (`SO_ATTACH_FILTER` + `SO_RCVBUFFORCE=4096` + `getsockopt(PACKET_STATISTICS)` reading `16` bytes/sec only while drawer open; auto-closes on drawer close or `timeout_ms`; no continuous Satellite SSH polling).
- **UI (`ui/lab-ext/traffic-filters.js`):**
  - **Offline Interactive BPF Chip Builder** (Protocol / VLAN / IP / Port -> live syntax preview, zero external GPT dependency) + custom raw BPF input, color picker, timeout (ms), and animated colored edge pulses.
  - **"Open in Protocol Inspector" Link:** Jump directly from any active colored link into PNETLab's native `/pnq-prototrace.php` ladder view.

#### `GAP-06`: Customizable `wg0`, `docker0`, and `nat0` Subnets (+ Collision Scanner)
- **Go (`internal/netadmin` in `pnet-extctl`):**
  - **Pre-Apply Route Collision Scanner:** Reads host `ip route`, `pnet0..9` bridges, Docker `"default-address-pools"` (`10.177.0.0/16` in `Azam-Patches/system/docker-daemon.json`), and Satellite IPs to block overlapping RFC1918 CIDRs before touching configs.
  - Atomically JSON-merges `/etc/docker/daemon.json` (`bip` + `default-address-pools`, preserving `log-driver: local`, `storage-driver: overlay2`, `live-restore: true`), updates `nat0` (`10.0.137.254/24` default in `/etc/network/interfaces` + `/etc/udhcpd-pnet.conf` `start`/`end`/`opt router`/`opt dns`/`option subnet`), `iptables` `MASQUERADE` + `PNETLAB-FWD` rules, and `pnwg0` WireGuard subnet with **60s dead-man auto-revert**.
  - **Boot & Docker Restart Persistence:** `eve-pnet-netapply.service` (`After=pnetlab-ovfstartup.service docker.service`) + `/etc/systemd/system/docker.service.d/90-eve-pnet-nat.conf` (`ExecStartPost=-/usr/local/sbin/pnet-extctl net reconcile`) re-assert custom `nat0` & `wg0` state cleanly after `pnet-bridges.sh`, `ovfstartup.sh`, and `/opt/ovf/pnet-fwd-reconcile.sh` without modifying upstream scripts.
- **UI (`ui/main-ext/system-subnets.js`):** **Internal Subnets** card on `#/system`.

#### `GAP-08` & `GAP-09`: Docker `dind` Template, Commit `Save As`, `.tar.zst` Streaming & `dc` CLI
- **Go (`internal/dockerext` + `cmd/dc`):**
  - Direct `/var/run/docker.sock` UNIX socket client:
    - **Commit (`Save As` Parity):** `Overwrite Tag` or `Save As New Image` (auto-registering template + privilege tier `standard`|`privileged`|`dind`) + `docker save | zstd | ssh sat docker load` satellite sync (preserving `patch-netdevops-proxy.py` markers inside committed `pnet-netdevops` containers).
    - **Streaming `.tar` & `.tar.zst` Export/Import:** On-the-fly streaming `io.Copy` with `zstd` compression (50–70% smaller archives, zero full-image RAM buffering, disk pre-check).
  - **Minimal-Overhead `GAP-08` + Template Signing:** `overlays/docker_dind.yml` ships as a **0-byte dormant template** with `--memory` and `--pids-limit` cgroup guardrails (no heavy compose-orchestrator daemon in `pnet-extd`). Because `pnetlab-execd` fails closed unless free-form `dock_args` templates are hashed in `/opt/unetlab/scripts/docker-template-manifest.sha256` (which resets on `.deb` upgrades), `apply-eve-pnet.sh` and `eve-pnet-postupgrade.service` run `/opt/unetlab/scripts/pnetlab-template-sign {intel,amd}/docker_dind.yml` automatically (and honor `docker-privileged-images.local` allowlists) + deploy `/usr/local/bin/dc`.
- **UI (`ui/main-ext/devices-docker-ext.js`, `ui/lab-ext/docker-commit.js`):** `Commit Image`, `Export .tar/.tar.zst`, `Import`, `Sync to Satellites`, and `Privilege Tier` controls.

---

### Phase 4 (P3) — IPv6 Management Networking & Final Verification

#### `GAP-07`: IPv6 Management Interface (`pnet0`) (+ Live Banner & 1-Click TLS SAN)
- **Go (`internal/netadmin`):** Dual-stack IPv6 (`disabled`|`slaac`|`dhcpv6`|`static`, `netip.ParsePrefix`) writer using **`/etc/network/interfaces.d/90-eve-pnet-ipv6`** (keeping `/etc/network/interfaces` containing strictly one IPv4 `iface pnet0` stanza so `pnetlab-netcfg.sh`'s `grep -cE '^iface[[:space:]]+pnet0[[:space:]]' == 1` guard never aborts) + `/etc/sysctl.d/98-eve-pnet-ipv6.conf` (`disable_ipv6=0` when enabled, never editing `zz-pnetlab-qemu.conf`) + `/etc/resolv.conf` with **60s systemd transient dead-man auto-revert** and `After=pnetlab-ovfstartup.service` persistence (preventing `ovfstartup.sh`'s boot-time `disable_ipv6=1` reset).
- **UI (`ui/main-ext/network-ipv6.js`):** Collapsible **IPv6 Addressing** card on `#/network` with **live kernel global/link-local mismatch banner** (matching `liveNotice()`) and 1-click **"Add IPv6 to HTTPS Certificate SAN"** via `/status/api.php?action=tls_cert_set`.

---

## 4. Testing, 3-VM Cluster Verification & Visual Snapshot Plan

Verification executes in **three mandatory stages**: (1) **Dry Tests** (offline unit tests + sandboxed filesystem dry-run), (2) **Real 3-VM Cluster Tests** (live deployment across **Master**, **Satellite-1**, and **Satellite-2** covering both new features and non-regression of existing PNETLab / `Azam-Patches` behavior), and (3) **Real Visual Snapshot Capture** to a new folder on the Windows Desktop for manual inspection.

### 4.1 Stage 1 — Dry Tests (Offline Unit, Race-Free Go, Sanitizer & Mocked Rootfs Tests)
Run completely offline before touching any live VM:

| Test ID | Target | Dry Verification Scope & Pass Criteria |
| :--- | :--- | :--- |
| **D0 — Isolation & Go Build/Unit Suite** | `git status`, `build.sh`, `go test ./...` | Zero modified files outside `eve-pnet/`; reproducible `CGO_ENABLED=0 GOOS=linux GOARCH=amd64` static builds; unit tests cover HTML in-memory `/ext/loader.js` injection (header/CSP/idempotency preservation), WebSocket HTTP `101` raw splicer leak check, `configsets` lint/tag-filter/`_pre_apply`/path-traversal guards, `firstmac` unicast OUI + multi-NIC CLI rewrite, `bpfwatch` shell-injection blocklist (`;`, backticks, `$()`, `>256` chars, `>128` insns), `logicalmap` SVG `<script>`/`<foreignObject>`/`on*` XSS stripper, `netadmin` `daemon.json` deep merge + route collision math, and `dockerext` DinD schema validation |
| **D1 — QEMU Hook & `pnet-qemu-wrapper` Chain** | `overlays/eve-pnet-qemu-mac-hook` | Mocked invocation inside sample `/opt/unetlab/tmp/<pod>/<uuid>/<nid>` CWD rewrites `mac=` for `net0` & `net1+`, sets `_EVE_PNET_MAC_DONE=1`, preserves `-device virtio-net-pci` / `vhost=on` / `mq=on`, and passes cleanly to a mock `pnet-qemu-wrapper` (`<0.5 ms`) |
| **D2 — Sandboxed Applier Cycle (`--dry-run` / `--check` / `--rollback`)** | `apply-eve-pnet.py --root <sandbox>` | Run against a staged sandbox root containing `pnetlab-go` + `Azam-Patches` fixtures (`webd.conf`, `interfaces`, `udhcpd-pnet.conf`, `daemon.json`, `docker-template-manifest.sha256`, `/opt/qemu-9.2.4/bin/qemu-system-x86_64` symlink): confirm SHA-256 manifest verification, `/var/lib/eve-pnet/backups/` creation (zero `.orig` under `/opt/unetlab/`), zero edits to `index.html`/`lab-shell.*.js`/`pnetlab-webd`/`zz-pnetlab-qemu.conf`, mocked single-stanza `pnetlab-netcfg.sh` assertion pass, and **byte-for-byte restoration** after `--rollback` |

### 4.2 Stage 2 — Real 3-VM Cluster Tests (Master + Satellite-1 + Satellite-2)
Executed live across the real **3-VM cluster** (**Master**, **Satellite-1**, **Satellite-2**), orchestrated by `sudo python3 eve-pnet/test-eve-pnet.py`:

#### A. Cluster Deployment, Coexistence & Existing Feature Non-Regression (All 3 VMs)
| Gate | Scope across Master, Sat-1, Sat-2 | Pass Criteria |
| :--- | :--- | :--- |
| **V0 — Baseline & Role Deployment** | Record pre-patch CPU/RAM/`pnetlab-host-tune plan` -> apply Master (`--apply`) & Satellites (`--satellite`) | Master runs `pnet-extd` on `:443/:80` (`127.0.0.1:8024` upstream); **Sat-1 & Sat-2 install only `pnet-extctl` + QEMU MAC symlinks** (`0` web daemons listening, `0 MB` idle RAM added on Satellites) |
| **V1 — `Azam-Patches` & Core PNETLab Integrity** | `Azam-Patches/scripts/test-suite.py` + `--check` scripts + `pnetlab-netcfg` + native labs | **All `20/20` `Azam-Patches` tests pass on Master, Sat-1, and Sat-2**; `patch-{console-names,canvas-fitview,deco-styles,path-validator,export-limits}.py --check` exit `0`; `pnetlab-host-tune plan` reports zero outside drift; existing QEMU/IOL/Docker labs start, link, console, and wipe cleanly |
| **V2 — Ingress Failsafe, Quiesce & Post-Upgrade** | `--quiesce-ingress` -> `apply-fixes.sh --host-only` -> `--reconcile`, simulated crash, & reboot | Simulated `pnet-extd` kill triggers `OnFailure=eve-pnet-failsafe.service` restoring `pnetlab-webd` on `:443` in **`<1s`**; `eve-pnet-postupgrade.service` re-asserts `:443`, QEMU symlinks, and `docker_dind.yml` signature; reboot across all 3 VMs preserves `nat0`, `wg0`, `pnet0` IPv6, and `pnetlab-ovfstartup` harmony |
| **V3 — Strict CPU & RAM Budget** | Idle + active lab stress across Master, Sat-1, Sat-2 | `pnet-extd` **`<12 MB` RSS**, **`0.0%` idle CPU**, `<0.2 ms` WS proxy latency; `GAP-05` active **`<0.1%` CPU / `<1 MB` RAM** (`0 MB` closed); `GAP-10`/`GAP-11` **`0 MB` server RAM** |

#### B. End-to-End Verification of All 11 New Features + Extended Diagnostic Tests
| Feature | Live 3-VM Cluster & Extended Verification Cases |
| :--- | :--- |
| **`GAP-01` (Multi-Config Sets)** | Create/rename/delete/diff sets; apply by `tags`; run **2-worker Live Push** simultaneously across nodes hosted on Master, Sat-1, and Sat-2 without VM reboot; verify `_pre_apply` rollback snapshot; export/import light `.zip` Config-Set Pack and verify normal `/api/export` remains unaffected; test script timeout override |
| **`GAP-02` (Forced Console Policy)** | Admin sets user/role/per-protocol (`telnet=html5`, `vnc=native`) policies; verify non-admin receives `403` on `set_html5` & `/console/` when locked `native`, `#pnq-html5-toggle` locks in UI, and native `telnet://ip:port#<name>` still preserves SecureCRT/PuTTY node names |
| **`GAP-03` (Logical Topology Editor)** | Upload multi-tab sanitized SVG + PNG map (`Physical` + `L3`); attach node & `CUSTOM` links (`telnet://`, `https://`); confirm image loads strictly from same-origin `/api/ext/logicalmap/image` (no CSP errors); start/stop nodes across Master/Sat-1/Sat-2 and confirm **live green/grey/red status LEDs** update accurately; probe SVG upload with injected `<script>` and confirm server strips it |
| **`GAP-04` (Custom MAC Pinning)** | Assign OUI-generated `eth0` + `eth1` MACs to QEMU nodes scheduled explicitly on **Master**, **Satellite-1**, and **Satellite-2**; verify inside live guest OS (`ip link` / CLI) that exact pinned MACs match `eth0`/`eth1` while `vhost=on` stays active; verify `pnet-sanitize-labs.py` run does not erase stored MACs |
| **`GAP-05` (Kernel cBPF Filters)** | Build BPF expression via offline UI chip builder (`icmp` / `tcp port 179`), activate on Master & Satellite node links, generate packet flow and verify live animated colored counters, click **"Open in Protocol Inspector"** -> `/pnq-prototrace.php`, close drawer and verify socket terminates cleanly (`0` leftover FDs); probe invalid/shell BPF (`; id`) -> rejected `400/403` |
| **`GAP-06` (`wg0`, `docker0`, `nat0` Subnets)** | Probe collision scanner with overlapping `10.177.0.0/16` / `pnet0` / Satellite IP -> blocked before applying; apply valid non-overlapping `nat0` (`udhcpd-pnet.conf` + DHCP lease to test node), `docker0`, and `pnwg0`; run `systemctl restart docker` (triggering `pnet-fwd-reconcile.sh`) and confirm NAT/forwarding still works; test **60s dead-man auto-revert** when confirmation is withheld |
| **`GAP-07` (IPv6 Management `pnet0`)** | Configure `static` (and test `slaac` toggle) IPv6 on `pnet0`; verify `pnetlab-netcfg status` and IPv4 changes still pass (`1` `pnet0` stanza in `/etc/network/interfaces`); verify live mismatch/verified banner, 1-click **Add IPv6 to HTTPS TLS SAN**, live `https://[<ipv6>]/` login, reboot persistence after `ovfstartup.sh`, and **60s auto-revert** test |
| **`GAP-08` (`docker_dind` Template)** | Verify `pnetlab-template-sign` validation passes `pnetlab-execd`; boot `docker_dind` lab node; confirm internal `docker ps` works inside node with enforced `--memory`/`--pids-limit` caps and **zero access to host `/var/run/docker.sock`** |
| **`GAP-09` (Docker Commit, `.tar.zst` & `dc` CLI)** | Modify running container -> **Commit (`Save As New Image`)** -> export streaming `.tar.zst` -> delete/re-import -> **Sync from Master to Sat-1 & Sat-2** -> boot committed image on **Satellite-2**; verify `pnet-netdevops` proxy markers survive commit; verify `dc` Go CLI parity |
| **`GAP-10` (Split Console Workspace)** | Select 3–4 running nodes on canvas (across Master + Satellites) -> right-click **"Open in Split View"** (`1x2`, `2x2`); dock `pnet-capture-web` iframe next to Telnet consoles (`R1 | R2 | Capture`); drag live tab between panes and verify **zero WebSocket disconnect/drop** (`uptime`/prompt intact) |
| **`GAP-11` (Smarter Consoles)** | Filter active terminal buffer with regex + 1-click presets (`BGP/OSPF`, `Errors/Tracebacks`); run **Side-by-Side Split Diff** between two routers; broadcast a command across visible panes; add custom ASN/IP highlight trigger; execute **VNC "Type Paste Text"** keystroke macro + Scaling/Quality/Clipboard controls on a VNC node |
| **V4 — Cluster Rollback & Clean Re-Apply** | Run `--rollback` across Sat-1, Sat-2, and Master -> confirm exact restoration -> run `--apply` again before final snapshot capture |

### 4.3 Stage 3 — Real Visual Snapshot Capture to Windows Desktop (`Desktop\EVE-PNET-Snapshots\`)
Only after all Stage 2 checks pass across Master, Satellite-1, and Satellite-2 with zero regressions, automated browser capture (real live UI screenshots, never mockups) saves high-resolution PNG snapshots into a dedicated new folder on the Desktop:

- **Desktop Output Folder:** `C:\Users\azamb\Desktop\EVE-PNET-Snapshots\`
- **Manual Review Index (`00-INDEX.md` + `README.txt` inside folder):** Lists every snapshot file, tested VM (`Master` / `Sat-1` / `Sat-2`), feature ID, and what to visually inspect:
  1. `01-GAP01-ConfigSets-Toolbar-TagApply-Diff.png` — Config Set toolbar, tag selector, diff modal, and live-push indicator.
  2. `02-GAP02-Forced-Console-Policy-Users-And-Lock.png` — Users/Roles Console Policy modal (`any`/`native`/`html5` + per-protocol rules) and locked `#pnq-html5-toggle` badge.
  3. `03-GAP03-Logical-Topology-MultiTab-LiveLEDs.png` — Multi-tab Logical Map (`Physical`/`L3`) with live green/grey/red node LEDs and `CUSTOM` external link hotspot.
  4. `04-GAP04-Custom-MAC-Modal-And-Guest-Verify.png` — Node Edit OUI MAC fields (`eth0`/`eth1`) alongside live guest console `ip link` proof on Master & Satellite.
  5. `05-GAP05-BPF-ChipBuilder-And-ProtocolInspector.png` — Offline BPF Chip Builder + animated colored link pulse counters + `/pnq-prototrace.php` jump.
  6. `06-GAP06-System-Internal-Subnets-Collision-Scan.png` — `#/system` Internal Subnets panel showing `wg0`/`docker0`/`nat0` + collision check + `nat0` DHCP verification.
  7. `07-GAP07-Network-IPv6-Banner-And-TLSSAN.png` — `#/network` IPv6 card, live status banner, and HTTPS certificate IPv6 SAN confirmation.
  8. `08-GAP08-Docker-DinD-Node-Running.png` — `docker_dind` node running isolated inner `docker ps` with cgroup limits verified.
  9. `09-GAP09-Docker-Commit-Zstd-And-SatelliteSync.png` — Docker `Commit / Save As`, `.tar.zst` export/import, `dc` CLI, and Satellite-2 synced container running.
  10. `10-GAP10-Split-Console-2x2-And-Docked-Capture.png` — Canvas multi-select context menu + `2x2` split HTML5 workspace with `R1 | R2 | Capture` docked side-by-side.
  11. `11-GAP11-Smart-Console-Filters-SplitDiff-And-VNCPaste.png` — Per-pane filter presets, side-by-side split output diff, custom highlight triggers, and VNC keystroke paste/scaling bar.
  12. `12-Cluster-Health-3VM-Resources-And-TestSuite.png` — Terminal/telemetry view of Master + Sat-1 + Sat-2 RSS/CPU (`pnet-extd <12 MB`, `0.0%` idle) + `20/20` `Azam-Patches` + `test-eve-pnet.py` pass output.
