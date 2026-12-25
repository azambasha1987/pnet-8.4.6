# EVE-NG PE 7.10 & v7.4.0-1 vs PNETLab Go (`8.4.6resolute1`) — Selected Feature Scope

**Reference Benchmarks:**
- `EVE-PE-BOOK-7.10-2026.pdf` (*EVE-NG PE Professional Edition Cookbook, Version 7.10, October 2026*, 289 pages)
- *EVE-NG Professional v7.4.0-1 Official Release Notes* (HTML5 Console Workspace & Smarter Consoles — **not yet documented in the v7.10 Cookbook**)

**Target Baseline:** `pnetlab-go 8.4.6resolute1` / `pnetlab-go-docker 8.4.6resolute1` + `Azam/Patches` (`E:\pnet-8.4.6`)
**Updated:** `v1.3.0-8.4.6` — removed native `8.4.6` overlaps (Multi-Config Sets & IPv6 management UI), scoped `GAP-06` strictly to `nat0` + route collision scanning, and scoped `GAP-04` to Vendor OUI presets + Multi-NIC `e1..eN` MAC pinning complementing `8.4.6` native single-`eth0` `firstmac`.

---

## 1. Purpose

This folder (`Azam/eve-pnet/`) documents the **user-curated subset of 9 remaining EVE-NG Pro feature gaps** (from the v7.10 Cookbook + v7.4.0-1 Release Notes) that remain relevant on top of **PNETLab Go `8.4.6resolute1`** (`pnetlab-webd`, `pnetlab-execd`, `pnetlab-ctl`, Svelte islands, dashboard JS, `console/*`, and `Azam/Patches`).

*(Multi-Config Sets (`RUNNING_FILE` / `/api/labs/session/multi_cfg/*`), `docker_net`/`wg_net` System Settings, and `pnet0` IPv6 management shipped natively in `pnetlab-go 8.4.6resolute1`, so all redundant code for those features was removed from `Azam/eve-pnet`.)*

Every item recorded here was verified directly against:
- Extracted `pnetlab-go_8.4.6resolute1_amd64.deb` payloads (`opt/unetlab/html/doc/ai/openapi.yaml`, `main/js/*.js`, `themes/default/islands/js/*.js`, `console/*`, `opt/unetlab/scripts/*`, `control/postinst`)
- `usr/sbin/pnetlab-webd`, `usr/sbin/pnetlab-execd`, and `usr/sbin/pnetlab-ctl` symbol/string inspections
- `Azam/Patches/` and `Azam/Docs/PNETLab-Resolute-Master-Bugs-and-Fixes.md`

---

## 2. Documents in This Folder

| File | Description |
| :--- | :--- |
| [README.md](file:///E:/pnet-8.4.6/Azam/eve-pnet/README.md) / [EVE-vs-PNETLab-Overview.docx](file:///E:/pnet-8.4.6/Azam/eve-pnet/EVE-vs-PNETLab-Overview.docx) | Executive summary, curated parity matrix (`9` active gaps: `GAP-02`–`GAP-06` & `GAP-08`–`GAP-11`), and PNETLab-unique strengths to preserve |
| [01-missing-features-deep-analysis.md](file:///E:/pnet-8.4.6/Azam/eve-pnet/01-missing-features-deep-analysis.md) / [01-Missing-Features-Deep-Analysis.docx](file:///E:/pnet-8.4.6/Azam/eve-pnet/01-Missing-Features-Deep-Analysis.docx) | Detailed technical breakdown of the 9 remaining feature gaps evaluated against `8.4.6resolute1` |
| [02-implementation-plan.md](file:///E:/pnet-8.4.6/Azam/eve-pnet/02-implementation-plan.md) / [02-Implementation-Plan.docx](file:///E:/pnet-8.4.6/Azam/eve-pnet/02-Implementation-Plan.docx) | Pure-Go `v1.3.0-8.4.6` bundle architecture, coexistence rules, and automated verification plan |

---

## 3. Curated Scope Summary (9 Active Items in `v1.3.0-8.4.6`)

- **Remaining Missing / Partial EVE-NG Pro Features Implemented:** `9` (`GAP-02`, `GAP-03`, `GAP-04`, `GAP-05`, `GAP-06`, `GAP-08`, `GAP-09`, `GAP-10`, `GAP-11`)

| Domain | Selected EVE-NG Pro Capabilities | PNETLab Go `8.4.6` Native vs. `Azam/eve-pnet` Scope | Priority |
| :--- | :--- | :--- | :--- |
| **Consoles & User Policy** | Forced Console Mode per User (`GAP-02`: `any` / `native` / `html5` / `html5-desktop`) | **Missing** (users freely toggle `set_html5`) -> enforced by `pnet-extd` + `users-console-policy.js` | P1 |
| **Lab Canvas & Hardware** | Custom Design Logical Topology Editor (`GAP-03`), Vendor OUI Presets & Multi-NIC MAC Pinning (`GAP-04`) | **Partial** (`pictures` editor removed; `8.4.6` added single-`eth0` `firstmac` only -> `eve-pnet` adds Vendor OUI presets + multi-NIC `e1..eN` MAC pinning) | P1–P2 |
| **Traffic Filtering** | Arbitrary PCAP/BPF Traffic Filters + Colored Directional Link Overlay (`GAP-05`) | **Partial** (`/pnq-linkwatch.php` supports structured presets only, no raw BPF) | P2 |
| **Networking & Subnets UI** | Customizable `nat0` Subnet & Cross-Interface Collision Scanner (`GAP-06`) | **Partial** (`docker_net` & `wg_net` native in `8.4.6`; `eve-pnet` provides `nat0` customization + collision scan) | P2–P3 |
| **Docker Ecosystem** | `dind` Stack Builder & Privilege Name Tags (`GAP-08`), UI/CLI Container `Commit`, Image `Save/Load .tar.zst` & `dc` CLI Helper (`GAP-09`) | **Partial** (catalog/ad-hoc pull/`rmi` exist; no `dind` workflow, UI commit, `.tar` save/load, or `dc` helper) | P2 |
| **HTML5 Console Workspace (v7.4.0-1)** | Redesigned HTML5 Console Workspace (`GAP-10`: split views, zero-drop tab drag, unified capture docking) | **Partial (Split View Missing)** — PNETLab already has docked/floating, resize, drag-drop tabs; `eve-pnet` adds multi-pane split views & capture docking | P1 |
| **Smarter Consoles (v7.4.0-1)** | Smarter, Customizable Consoles (`GAP-11`: pane output filters, split output diff, custom highlight triggers, VNC keystroke paste) | **Mostly Present (Minor Gaps)** — PNETLab already has 10-profile syntax highlighting, themes/fonts/colors, `vkbd`; `eve-pnet` adds custom triggers, pane filter, split diff & VNC paste | P2 |

---

## 4. PNETLab-Unique Strengths to Preserve

When implementing these selected features, **do not regress or replace** capabilities where PNETLab Go `8.4.6` + `Azam/Patches` already exceeds EVE-NG Pro:
- **Native Go Engine & SQLite WAL:** `/usr/sbin/pnetlab-webd`, `pnetlab-execd`, `pnetlab-ctl` (zero PHP runtime overhead).
- **Native `8.4.6` Features:** Multi-Config Sets (`/api/labs/session/multi_cfg/*` + `RUNNING_FILE`), `docker_net`/`wg_net` System Settings, `pnet0` IPv6 management, and single-`eth0` `firstmac`.
- **AI Lab Builder & 44-Tool MCP Server:** `/mcp/`, `/api/labs/session/ai/{plan,build}`, OpenAPI drift-gated docs (`/doc/ai/`).
- **Observability Suite:** Protocol Inspector (`/pnq-prototrace.php`), BGP Best-Path Waterfall (`/pnq-bgppath.php`), Live Topology Overlays (`ospf`/`bgp`/`eigrp`/`stp`/`mst`/`route`), Live Per-Node Telemetry (`/pnq-telemetry.php`, `/pnq-nodestats.php`), and Wi-Fi RF Painter (`/pnq-wifi.php`).
- **Lab Validation & Assessment Engine:** YAML-backed server-executed node checks (`/api/labs/session/validation`) and Task PDF attachments (`/api/labs/session/tasks/pdf`).
- **Node Disk Commit / Save-As:** `nodes.commit` (`commit` to base image or `save_as` new QEMU image directory).
- **Smart Tag-Driven Annotations:** Hull/rect/pill dynamic group overlays around tagged nodes (`smart_annotations`).
- **Lab PKI & Mail/Self-Service Reset:** Built-in CA/cert issuance (`/pki/api.php`), SMTP templates, and token password resets.
- **Azam/Patches Hypervisor Stack:** `cache=none`, `MALLOC_ARENA_MAX=2`, `THP=never`, `pnet-ksm-burst`, ZRAM, ISE VirtIO initramfs auto-heal, SD-WAN/WLC/Cat9Kv RAM tuning, and Solution 1 `dpkg` self-healing.
