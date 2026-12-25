# Implementation Plan: Self-Contained Pure-Go Patch Bundle (`Azam/eve-pnet/` `v1.3.0-8.4.6`)

**Target Platform:** `pnetlab-go 8.4.6resolute1` (Ubuntu 26.04 LTS "Resolute") + `Azam/Patches`
**Scope:** Strictly the **9 active feature gaps** remaining on `8.4.6resolute1` (`GAP-02`–`GAP-06`, `GAP-08`–`GAP-11`). Redundant modules (`configsets` and `ipv6`) whose capabilities shipped natively in `pnetlab-go 8.4.6` were removed completely from both code and docs; `GAP-06` is scoped to `nat0` + collision scanning, and `GAP-04` complements `8.4.6` native single-`eth0` `firstmac` with Vendor OUI presets and Multi-NIC `e1..eN` MAC pinning.
**Core Isolation Rule:** **Zero modifications to existing upstream packages or unrelated directories** (`pnetlab-debs/`, `oci-images.json`). All source code, binaries, UI overlays, systemd units, and the patch applier live exclusively inside `E:\pnet-8.4.6\Azam\eve-pnet\` and are deployed/reverted via `apply-eve-pnet.sh` / `apply-eve-pnet.py`, hooked post-verification in `install-pnetlab-8.4.6-resolute.sh`.
**Performance & Blocker Guarantee:** `pnet-extd` runs at **`~6–10 MB` RSS** (`GOMEMLIMIT=16MiB`, `MemoryMax=32M`, `0.0%` idle CPU), all UI/console/CLI features add **0 MB permanent server RAM**, and an automatic **`OnFailure=eve-pnet-failsafe.service`** ensures PNETLab `:443` access can **never** be blocked.

---

## 1. Non-Invasive Patch-Bundle Architecture (`Azam/eve-pnet/` Isolation)

Just like `Azam/Patches/` applies hotfixes cleanly on top of the stock `pnetlab-go` `.deb` without altering upstream source, **`Azam/eve-pnet/` is a 100% self-contained, reversible feature pack**.

### 1.1 `eve-pnet/` Directory Layout (`v1.3.0-8.4.6`)
```text
eve-pnet/
├── README.md                              # Curated scope summary (9 active gaps)
├── EVE-vs-PNETLab-Overview.docx           # Word overview
├── 01-missing-features-deep-analysis.md   # Technical gap breakdown
├── 01-Missing-Features-Deep-Analysis.docx # Word gap breakdown
├── 02-implementation-plan.md              # This plan
├── 02-Implementation-Plan.docx            # Word implementation plan
├── build.sh                               # Reproducible Go build + SHA-256 manifest generator (version 1.3.0-8.4.6)
├── eve-pnet-manifest.json                 # Declarative manifest + 27 SHA-256 hashes
├── apply-eve-pnet.sh                      # One-command applier (--apply/--dry-run/--check/--rollback/--quiesce-ingress/--reconcile/--satellite)
├── apply-eve-pnet.py                      # Idempotent patcher, ingress auto-detect, /var/lib/eve-pnet/backups/ & verifier
├── test-eve-pnet.py                       # Automated verification, failsafe, Azam/Patches coexistence & resource-budget suite
├── go/                                    # Pure-Go source module (GOOS=linux GOARCH=amd64 CGO_ENABLED=0)
│   ├── go.mod
│   ├── cmd/
│   │   ├── pnet-extd/                     # Single ultra-lean Go daemon (GOMEMLIMIT=16MiB, GOGC=25, MemoryMax=32M)
│   │   ├── pnet-extctl/                   # Zero-daemon Go CLI (nat0 + collision scan, mac exec/sync, docker, sat probe)
│   │   └── dc/                            # Fast Go CLI wrapper for Docker (GAP-09)
│   └── internal/
│       ├── common/                        # Shared validators, atomic JSON helpers, session/lab path sanitizers
│       ├── auth/                          # Loopback 127.0.0.1:8024 /api/auth cache (3-5s TTL, max 256) + FetchSessionNodes + RBAC + policy
│       ├── proxy/                         # Raw net.Conn WebSocket splicer (32KB sync.Pool) + FlushInterval:-1 + in-memory /ext/loader.js HTML injector
│       ├── logicalmap/                    # GAP-03: Multi-tab SVG/PNG diagrams (/api/ext/logicalmap/image), hotspots, status LEDs
│       ├── firstmac/                      # GAP-04: Vendor OUI MAC generator + multi-NIC (eth0/e1..eN) override
│       ├── bpfwatch/                      # GAP-05: Zero-copy kernel cBPF counters (getsockopt PACKET_STATISTICS)
│       ├── netadmin/                      # GAP-06: Collision scan, udhcpd-pnet.conf nat0, NAT reconcile
│       └── dockerext/                     # GAP-08 + GAP-09: /var/run/docker.sock streaming .tar/.tar.zst, commit, sat sync
├── bin/                                   # Pre-compiled static Linux x86_64 ELF binaries (-trimpath -ldflags="-s -w")
│   ├── pnet-extd
│   ├── pnet-extctl
│   └── dc
├── ui/                                    # Same-origin /ext/ Vanilla ES Modules (CSP-clean, zero disk edits to html/islands)
│   ├── loader.js                          # In-proxy injected lazy router attaching via verified DOM hooks (#pnq-html5-toggle, .svelte-flow__node.selected)
│   ├── main-ext/                          # Dashboard extensions (users-console-policy.js, system-subnets.js [nat0], devices-docker-ext.js)
│   ├── lab-ext/                           # Lab canvas extensions (lab-ext.js, firstmac.js, logicalmap.js, bpf-builder.js, link-hover.js)
│   └── console-ext/                       # GAP-10, GAP-11 (split-workspace.js, smart-console.js)
├── overlays/                              # Host runtime hooks deployed cleanly (backups in /var/lib/eve-pnet/backups/)
│   ├── eve-pnet-qemu-mac-hook             # Installed at /usr/local/sbin/; /opt/qemu-<ver>/bin/qemu-system-* symlinked -> execs /usr/bin/qemu-system-* (pnet-qemu-wrapper)
│   └── docker_dind.yml                    # GAP-08: Dormant 0-byte DinD template (--memory/--pids-limit, auto-signed via pnetlab-template-sign)
├── services/                              # Systemd units, failsafe, net-reconcile & upgrade self-healing
│   ├── pnet-extd.service                  # MemoryMax=32M, GOMEMLIMIT=16MiB, GOGC=25, ExecStartPre port check, OnFailure failsafe
│   ├── eve-pnet-failsafe.service          # Restores pnetlab-webd onto :443/:80 in <1s if pnet-extd ever fails
│   ├── eve-pnet-netapply.service          # After=pnetlab-ovfstartup.service docker.service (re-asserts nat0 rules after ovfstartup & pnet-fwd-reconcile)
│   ├── 90-eve-pnet-nat.conf               # Docker ExecStartPost drop-in keeping custom nat0 FORWARD/MASQUERADE rules across Docker restarts
│   ├── eve-pnet-postupgrade.path          # TriggerLimitIntervalSec=0 watching pnetlab-go*/pnetlab-qemu* dpkg lists
│   └── eve-pnet-postupgrade.service       # Ordered After=pnet-azam-postupgrade.service (reconciles :443, QEMU symlinks, DinD signature)
└── system/                                # APT hook & self-heal helper
    ├── 99-eve-pnet-patches  (deployed as /etc/apt/apt.conf.d/99-zz-eve-pnet-patches)
    └── eve-pnet-selfheal
```

### 1.2 Apply, Full `pnet-8.4.6` & `Azam/Patches` Coexistence, and Zero-Blocker Rollback
1. **Installer Execution Ordering & Bundle Verification:** `pnetlab-debs/` remains untouched in `E:\pnet-8.4.6`. Inside `install-pnetlab-8.4.6-resolute.sh`, `verify_bundle()` excludes `.git/` and `Azam/`, `Azam/Patches/apply-fixes.sh` executes **pre-verification**, and `Azam/Customization` + `Azam/eve-pnet/apply-eve-pnet.sh` execute **post-verification** (after `webd_holds_web_ports` passes cleanly).
2. **Deep-Audit Conflict Elimination Matrix (`pnetlab-go 8.4.6resolute1` + `Azam/Patches`):**
   - **Zero Disk Edits to Fingerprinted Upstream UI/Binaries (`pnet-azam-selfheal` Safe):** `Azam/Patches` tracks SHA-256 hashes (`IDX_SHA`, `THM_IDX_SHA`, `LAB_SHELL_SHA`, `WEBD_SHA`) of `main/index.html`, `themes/default/index.html`, `themes/default/islands/js/lab-shell.*.js`, and `/usr/sbin/pnetlab-webd`, AND deletes all `*.orig` files under `/opt/unetlab/html/`, `/opt/unetlab/scripts/`, and `/opt/ovf/` during upgrades. Therefore, `eve-pnet` makes **zero disk edits** to any HTML file, `lab-shell.*.js`, or `/usr/sbin/pnetlab-webd`; `pnet-extd` injects `<script type="module" src="/ext/loader.js?v=..."></script>` **in-memory** on HTML responses, and all backups live strictly in `/var/lib/eve-pnet/backups/`.
   - **Symlink Rule for `pnet-qemu-wrapper` (`apply-optimizations.sh` Safe):** `Azam/Patches` skips symlinks inside `/opt/qemu-*/bin/qemu-system-*` and checks byte-equality of `/usr/bin/qemu-system-x86_64` against `pnet-qemu-wrapper`. `eve-pnet` installs `eve-pnet-qemu-mac-hook` at `/usr/local/sbin/eve-pnet-qemu-mac-hook` and points `/opt/qemu-<ver>/bin/qemu-system-{x86_64,i386}` to it as a **symlink** (`ln -sfn`).
   - **Preventing `Azam/Patches` `:443` Ingress Contention:** `Azam/Patches` `_is_pnet_extd_reverse_proxy()` and `_reconcile_web_ingress()` detect active `pnet-extd.service` / `/etc/systemd/system/pnetlab-webd.socket.d/override.conf`, set `trust_forwarded = yes`, and preserve `pnet-extd` ownership on `:443/:80` without reclaiming `pnetlab-webd.socket`. On APT upgrades, `eve-pnet-postupgrade.service` runs `After=pnet-azam-postupgrade.service` and invokes `eve-pnet-selfheal`.
   - **Protecting `pnetlab-host-tune`, `zz-pnetlab-qemu.conf`, & `.unl` Sanitizer:** `eve-pnet` never modifies `/etc/udev/rules.d/80-ifupdown.rules`, CPU affinity units (`pnetlab-host-tune plan`), `/etc/sysctl.d/zz-pnetlab-qemu.conf`, `halt_poll_ns`, `THP`, or `systemd-networkd` masks. All per-lab `eve-pnet` state lives outside `.unl` XML in `/opt/unetlab/data/eve-pnet/` keyed by `<lab-uuid>`, immune to `pnet-sanitize-labs.py`.
   - **Docker Manifest Signing & `nat0` Boot Ordering:** `apply-eve-pnet.sh` and `eve-pnet-postupgrade.service` sign `docker_dind.yml` via `pnetlab-template-sign`; `eve-pnet-netapply.service` (`After=pnetlab-ovfstartup.service docker.service`) + `90-eve-pnet-nat.conf` reconcile custom `nat0` forwarding after `/opt/ovf/pnet-fwd-reconcile.sh`.
3. **Apply on Master (`sudo bash eve-pnet/apply-eve-pnet.sh`):** Verifies SHA-256 hashes against `eve-pnet-manifest.json`, configures `pnet-extd` (`:443/:80` in Pure Go mode or `127.0.0.1:8028` behind Apache), deploys `bin/*`, `ui/*`, hooks, `docker_dind.yml`, and systemd units.
4. **Zero-Blocker Failsafe (`OnFailure=eve-pnet-failsafe.service`):** If `pnet-extd.service` ever fails to bind or crashes, `eve-pnet-failsafe.service` automatically unmasks and restarts `pnetlab-webd.socket` directly onto `:443/:80` (`<1s`).
5. **Apply on Satellites (`--satellite` / Auto-Detected `/etc/pnetlab/role.conf`) & Clean Rollback (`--rollback`):** Satellites deploy only `pnet-extctl` and `eve-pnet-qemu-mac-hook` symlinks (zero web daemon). `--rollback` restores backed-up files from `/var/lib/eve-pnet/backups/` and restores direct `pnetlab-webd` ingress.

---

## 2. Pure-Go Strategy & True Resource Footprint

### 2.1 Why Pure Go + Browser-Side Execution Keeps CPU/RAM Near Zero
| Component | Execution Model | Permanent Server RAM | Idle Server CPU |
| :--- | :--- | :--- | :--- |
| **`pnet-extd` (only resident binary)** | Compiled Go (`GOMEMLIMIT=16MiB`, `GOGC=25`, `MemoryMax=32M`), raw WebSocket splicing (`32KB sync.Pool`), `FlushInterval:-1`, 3–5s loopback `127.0.0.1:8024/api/auth` cache (`max 256` entries, zero SQLite driver) | **~6–10 MB RSS** | **0.0%** |
| **`GAP-10` & `GAP-11` (Split views, zero-drop reparent, filters, diff, syntax, VNC paste)** | **100% Client-Side Browser JS** (reusing existing `180 KB` capped `logBuf`) | **0 MB** | **0.0%** |
| **`GAP-04`, `GAP-06`, `GAP-08`, `GAP-09`** | **On-Demand CLI / Hook** (`pnet-extctl`, `dc`, `eve-pnet-qemu-mac-hook`, dormant `docker_dind.yml`) | **0 MB** | **0.0%** |
| **`GAP-02`, `GAP-03`** | **Event-Driven File/JSON Reads** (zero background timers/loops) | **0 MB** | **0.0%** |
| **`GAP-05` (Kernel cBPF Traffic Filters)** | **Zero-Copy `getsockopt(PACKET_STATISTICS)`** (`16` bytes/sec while drawer open; `SO_RCVBUFFORCE=4096`; auto-closes on drawer close / `timeout_ms`) | **<1 MB active** (`0 MB` closed) | **~0.01% active** (`0.0%` closed) |

### 2.2 Security & Safety Guardrails
1. **Strict RBAC & Lock Enforcement:** Admin-only gates on `GAP-02`, `GAP-06`, `GAP-08`, `GAP-09`; lab edit permission + `lock == 0` enforcement on `GAP-03`, `GAP-04`, `GAP-05`.
2. **Sandboxed Kernel cBPF (`GAP-05`):** `tcpdump -d` validation under `NoNewPrivileges=yes` (no shell, max 256 chars, max 128 BPF instructions, max 8 active filters/lab, max 300s timeout, auto-socket cleanup on session destroy/logout).
3. **Isolated DinD & Streaming Docker (`GAP-08`, `GAP-09`):** `docker_dind.yml` runs isolated internal `dockerd` with `--memory` and `--pids-limit` caps (never mounting host `/var/run/docker.sock` inside a lab node); `save`/`load` stream via `io.Copy` over UNIX socket with free-disk pre-check.
4. **Dead-Man Network Auto-Revert (`GAP-06`):** Applying `nat0` changes arms a 60s transient systemd revert timer (`eve-pnet-netrevert`) cancelled only upon browser confirmation.

---

## 3. Feature-by-Feature Implementation Blueprint (`9` Active Gaps)

### Phase 1 — Core Patch Engine & Custom Multi-NIC MACs
- **Foundation (`build.sh`, `pnet-extd`, `apply-eve-pnet.py`):** Reproducible `CGO_ENABLED=0 GOOS=linux GOARCH=amd64` static builds + 27-entry `eve-pnet-manifest.json` (`1.3.0-8.4.6`).
- **`GAP-04`: Vendor OUI Presets & Multi-NIC MAC Pinning:** Complements `8.4.6` native single-`eth0` `firstmac` by validating strict unicast IEEE MACs, providing Vendor OUI generators (Cisco/F5/PaloAlto/VMware), and allowing independent per-interface (`e0..eN`) pinning in `/opt/unetlab/data/eve-pnet/first-mac/<lab-uuid>.json` enforced cleanly by `pnet-extctl mac exec` via `/usr/local/sbin/eve-pnet-qemu-mac-hook`.

### Phase 2 — Split Console Workspace, Forced Console Policy & Logical Topology
- **`GAP-10`: Redesigned HTML5 Console Workspace (`split-workspace.js`):** Canvas multi-select -> `"Open in Split View"` (`1x2`, `2x1`, `2x2`), zero-drop cross-pane tab dragging, and unified capture docking (`R1 | R2 | Capture`).
- **`GAP-11`: Smarter Consoles (`smart-console.js`):** Per-pane output filter + presets, side-by-side split diff + broadcast input, custom user highlight triggers, and VNC "Type Paste Text" keystroke macro + Scaling/Quality/Clipboard controls.
- **`GAP-02`: Forced Console Mode per User (`internal/auth`, `users-console-policy.js`):** Admin-only `POST /api/ext/users/console-policy` (`any | native | html5` + per-protocol rules), role defaults, `403` enforcement on unauthorized `set_html5` / `/console/`, and live lock badge on `#pnq-html5-toggle`.
- **`GAP-03`: Custom Design Logical Topology Editor (`internal/logicalmap`, `logicalmap.js`):** Sanitized vector SVG + PNG/JPG uploads (`<= 10 MB`), multi-tab diagrams, inline hotspot placement (`node` + `CUSTOM` external links), live green/grey/red node status LEDs decoupled from `<img>` fetches, and same-origin `/api/ext/logicalmap/image` CSP-clean delivery.

### Phase 3 — Zero-Copy Kernel cBPF Filters, `nat0` Subnets & Docker Parity
- **`GAP-05`: Arbitrary PCAP/BPF Traffic Filters (`internal/bpfwatch`, `bpf-builder.js`):** Sandboxed `tcpdump -d` compiler + zero-copy `getsockopt(PACKET_STATISTICS)` + offline BPF chip builder & animated colored canvas links.
- **`GAP-06`: `nat0` Subnet Customization & Route Collision Scanner (`internal/netadmin` in `pnet-extctl`, `system-subnets.js`):** Scans host `ip route`, `pnet0..9` bridges, Docker pools, and Satellite IPs before modifying `/etc/network/interfaces` + `/etc/udhcpd-pnet.conf` for `nat0`, with 60s dead-man auto-revert and Docker `90-eve-pnet-nat.conf` + `eve-pnet-netapply.service` persistence. (Fixes `AUD-08`: `case "images":` inside `pnet-extctl` no longer clears `nat0-pending-cidr.txt`.)
- **`GAP-08` & `GAP-09`: Docker `dind` Template, Commit `Save As`, `.tar.zst` Streaming & `dc` CLI (`internal/dockerext`, `cmd/dc`, `devices-docker-ext.js`):** Direct `/var/run/docker.sock` client for Commit (`Overwrite` / `Save As`), `.tar`/`.tar.zst` streaming Export/Import, Satellite image + signed `.yml` template sync, dormant `docker_dind.yml` auto-signed via `pnetlab-template-sign`, and `/usr/local/bin/dc`.

---

## 4. Verification Plan (`Stage 1` Dry + `Stage 2` Live Cluster)

### 4.1 Stage 1 — Dry Tests (`go test`, `test-eve-pnet.py --dry`)
| Test ID | Target | Verified Scope |
| :--- | :--- | :--- |
| **D0 — Isolation & Go Build/Unit Suite** | `go vet ./...`, `go test -v ./...`, `bin/*` | Reproducible `CGO_ENABLED=0 GOOS=linux GOARCH=amd64` static builds; unit tests pass across `cmd/pnet-extd` + all `9` internal packages (`auth`, `bpfwatch`, `common`, `dockerext`, `firstmac`, `linkprobe`, `logicalmap`, `netadmin`, `proxy`) |
| **D1 — QEMU Hook & CDP UI E2E** | `overlays/eve-pnet-qemu-mac-hook`, `test-hud-e2e.py --dry` | Mocked QEMU hook multi-NIC MAC rewrite + Chrome CDP dry E2E suite (link-hover HUD width, theme sync + split console) |
| **D2 — Sandboxed Applier Cycle** | `apply-eve-pnet.py --root <sandbox>` | Manifest verification, `/var/lib/eve-pnet/backups/`, zero edits to `index.html`/`lab-shell.*.js`/`pnetlab-webd`, `role = satellite` auto-detection without `--satellite`, and byte-for-byte rollback |

### 4.2 Stage 2 — Live Cluster Verification (`test-eve-pnet.py --live`)
- Verify Master `pnet-extd` `< 12 MiB` RSS & `0.0%` idle CPU, zero `pnetlab-host-tune` drift, **`36/36` `Azam/Patches` `test-suite.py` pass**, `OnFailure=eve-pnet-failsafe.service` `< 1s` failover, Satellite daemon-free deployment (`pnet-extctl` + hook symlinks only), and end-to-end checks for all 9 active `GAP` features (`GAP-02`–`GAP-06`, `GAP-08`–`GAP-11`) alongside `8.4.6` native Multi-Config Sets, `docker_net`/`wg_net`, `pnet0` IPv6, and `eth0` `firstmac`.
