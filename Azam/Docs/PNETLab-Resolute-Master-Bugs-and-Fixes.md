# PNETLab Resolute (`8.4.6resolute1`): Active Bugs, Hypervisor Optimizations & Patches Dossier

**Author / Lead Systems Tester:** Azam Basha (AzamLabs)  
**Target Releases:** `pnetlab-go 8.4.6resolute1` / `pnetlab-go-docker 8.4.6resolute1`  
**Host Platform:** Ubuntu 26.04 LTS ("Resolute")  
**Last Updated:** December 25, 2026  

---

## 1. Executive Summary & `8.4.6resolute1` Baseline

PNETLab `8.4.6resolute1` runs on three native Go binaries (`/usr/sbin/pnetlab-webd`, `/usr/sbin/pnetlab-execd`, `/usr/sbin/pnetlab-ctl`), an embedded WAL-mode SQLite database (`/var/lib/pnetlab/db/pnetlab.db`), and Ed25519 mTLS + `rrsync` + optional WireGuard (`wg_net`) multi-node orchestration, alongside native Multi-Config Sets (`/api/labs/session/multi_cfg/*`), native `pnet0` IPv6 management, `docker_net`/`wg_net` UI settings, `trusted_proxies`/`real_ip_header`, and a 44-tool MCP server.

This document records **the active bugs, upstream `8.4.6` resolutions, packaging gaps, and non-conflicting hypervisor/RAM optimizations audited against `8.4.6resolute1`** and handled by `Azam/Patches/`, `Azam/Customization/`, and `Azam/eve-pnet/`:
- Core `Azam/Patches` hypervisor & RAM stack (`~6.8–7.6 GB` `nxosv9k` host RAM reduction via `cache=none` + `MALLOC_ARENA_MAX=2`, `ZRAM`, `THP=never` for 4 KB KSM merging, and `pnet-ksm-burst` 75s boot-burst `10000/10ms -> 2000/20ms`), while deliberately preserving `8.4.x`'s built-in static KSM (`use_zero_pages=1`), `vm.swappiness=10` (`99-pnetlab-perf.conf`), and `pnetlab-execd` native QEMU CPU management so zero upstream performance or steady-state CPU regressions occur.
- Remaining unfixed Go engine, UI, provisioning, installer, and host-OS defects verified directly against `pnetlab-go_8.4.6resolute1_amd64.deb`, `pnetlab-go-docker_8.4.6resolute1_amd64.deb`, and `install-pnetlab-8.4.6-resolute.sh`.
- **Solution 1 Self-Healing Engine** ensuring all patches, skins (`Azam/Customization`), and extensions (`Azam/eve-pnet`) survive future `apt`, `dpkg`, `pnetlab-update`, and Satellite `.deb` syncs.

---

## 2. Active Upstream Go Engine Bugs (`pnetlab-webd`, `pnetlab-execd`)

### Bug 1: Legacy Lab XML UUID Unmarshaling Crash (`Error 20003`)
- **Severity:** CRITICAL
- **Component:** `/usr/sbin/pnetlab-webd` (`POST /api/labs/session/factory/create`)
- **8.4.6resolute1 Status:** **UNFIXED** (`"Cannot load lab, invalid XML document (20003)."` still present in `pnetlab-webd`)
- **Root Cause:** Strict RFC 4122 `uuid.Parse` on `<lab id="...">` rejects legacy PNetLab/EVE-NG `.unl` files where `id` is omitted, empty (`""`), or numeric (`id="1"`), returning HTTP 400.
- **Applied Fix:** [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py) (deployed to `/usr/local/bin/pnet-sanitize-labs.py`, guarded by `/run/lock/pnet-lab-sanitizer.lock` + per-lab `.unl.flock`, mtime+size cache, centralized backups in `/var/backups/pnetlab/labs/`, plus `pnet-lab-sanitizer.path` and 5-minute `pnet-lab-sanitizer.timer`) deterministically injects UUIDv5 identifiers (`uuid.uuid5(uuid.NAMESPACE_URL, rel_path)`), strips embedded `<pdf>` payloads, enforces `cpulimit="1"` (except IOSv/IOSvL2), and converts non-legacy NICs to `virtio-net-pci`.
- **Upstream Fix Needed:** Tolerate missing/non-UUID `<lab id>` on load and assign an in-memory UUID automatically.

### Bug 2: `internal/labname` Path Validators Reject Dots (`.`), Ampersands (`&`), and Symbols (`Error 60009`, `Invalid path`)
- **Severity:** CRITICAL (Blocks folder navigation, rename/move, and dot-named/ampersand labs)
- **Component:** `/usr/sbin/pnetlab-webd` (`pnetlab/go/internal/labname`)
- **8.4.6resolute1 Status:** **UNFIXED** (Refactored into `internal/labname`, still restrictive)
- **Exact `8.4.6resolute1` Binary Regex Locations:**
  1. `labname.NewFolder`: `^[A-Za-z0-9_ -]+\z` (`0xb455cf`, 18 bytes)
  2. `labname.Browse`: `^[/A-Za-z0-9_ -]*\z` (`0xb46e4b`, 19 bytes)
  3. `labname.Folder`: `^/[/A-Za-z0-9_ -]*\z` (`0xb48523`, 20 bytes)
  4. `labname.Name`: `^[A-Za-z0-9_ -]+\.unl\z` (`0xb4cd1e`, 23 bytes)
  5. `labname.Secure`: `^[A-Za-z0-9 ._()\[\]+,/-]*\z` (`0xb545d5`, 28 bytes — still lacks `&` and `@`)
- **Applied Fix:** [patch-path-validator.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-path-validator.py) performs unique equal-length (`data.count(old_b) == 1`) in-place binary substitutions permitting `.`, `&`, `()`, `+`, `,`, `@` while keeping `internal/labname.HasDots` / `Clean` directory traversal jailing intact, validates `--version` before atomic `os.replace`, and restarts `pnetlab-webd`.

### Bug 3: Workspace ZIP Archive Export & Import Hard-Capped (`Error 80074` & `"unsafe archive: N directory records"`)
- **Severity:** HIGH (Blocks root/collection workspace exports and large ZIP imports like `> 10,000` directory records / `> 256 MiB` unpacked)
- **Component:** `/usr/sbin/pnetlab-webd` (`api/labs.(*zipOut).addDir`, `addFile`, `readUploadAs`, `checkDirectory`, `importEntries`)
- **8.4.6resolute1 Status:** **PARTIAL / CAPS UNFIXED** (`13` caps still present at `0x98fcf4`–`0x9946a3`: `10k` record/item caps in `addDir`, `addFile`, `checkDirectory`, `64 MiB` single-file / `256 MiB` total unpacked caps in `importEntries`, and `1 GiB` upload/export size caps remain)
- **Applied Fix:** [patch-export-limits.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-export-limits.py) dynamically parses 64-bit `EM_X86_64` ELF `.gopclntab` function boundaries and validates x86-64 `cmp`/`mov` encodings (including `[REX] B8..BF`), expands all `13` export & import item/size/directory caps (`addDir`, `addFile`, `readUploadAs`, `checkDirectory`, `importEntries`) up to `~2.14B`, stops/restarts `pnetlab-webd` atomically, and cleans aged unlocked `.lock.flock` / `.orig` debris via `--clean`.

### Bug 4: Native Console Tab Naming, Fit View Centering, & Decoration Styles (`lab-shell.Dbu48uSd.js`)
- **Severity:** MEDIUM
- **Component:** `/opt/unetlab/html/themes/default/islands/js/lab-shell.Dbu48uSd.js`
- **8.4.6resolute1 Status:** **PARTIAL** (`lab-shell.Dbu48uSd.js` native console tab dispatcher, asymmetric Fit View centering + unmeasured off-screen refresh, and `customText` `border`/`box-shadow`/`box-sizing` stripping still require patching)
- **Applied Fix:**
  - [patch-console-names.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-console-names.py) patches `lab-shell.*.js` `Tv()` native telnet dispatcher so browser console tabs carry clean node/lab names across direct and proxied consoles.
  - [patch-canvas-fitview.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-canvas-fitview.py) patches `lab-shell.*.js` `bk()` to return clean symmetric padding (so `[ ]` Fit View centers the topology in the true canvas center even when `#pnq-sysmon` or `.svelte-flow__minimap` are visible) and patches `j_()` to preserve `.measured` dimensions across node refreshes when `onlyRenderVisibleElements=true`, bumping the `themes/*/index.html` cache-buster to `?v=azam3`.
  - [patch-deco-styles.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-deco-styles.py) uses Rollup/Terser-agnostic regexes (matching both `8.4.1` `lab-shell.BB9UCeDV.js` and `8.4.6` `lab-shell.Dbu48uSd.js`) to preserve `border`, `box-shadow`, and `box-sizing` on `customText` SVG/HTML decorations.

### Bug 5: Multi-Node Cluster `rrsync` Lock Serialization & Post-Join Self-Heal
- **Severity:** HIGH
- **Component:** `/opt/unetlab/scripts/pnet-satellite-join`, `/usr/bin/rrsync`
- **8.4.6resolute1 Status:** **UNFIXED** (`pnet-satellite-join` still sets `RRSYNC = "/usr/bin/rrsync"`, while UI Wireshark capture is handled natively in `pnetlab-webd` `api/capture`)
- **Applied Fix:**
  - [pnet-rrsync](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-rrsync) (`flock`-serialized wrapper wired into `pnet-satellite-join` and `/root/.ssh/authorized_keys`) prevents concurrent Master-to-Satellite sync lock collisions.
  - `apply-fixes.py` step 9 also hooks both `/usr/local/sbin/pnet-azam-selfheal --force` and `/usr/local/sbin/eve-pnet-selfheal` into `pnet-satellite-join` after `pnetlab-webd` restart so newly joined Satellites reconcile automatically.

### Bug 6: Port 443 Socket Collision, `trust_forwarded`, & Lab Layout Settings Sync
- **Severity:** HIGH
- **Component:** `/lib/systemd/system/pnetlab-webd.socket`, `/etc/pnetlab/webd.conf`, `/opt/unetlab/html/assets-common/js/pnq-layout-prefs.js`
- **8.4.6resolute1 Status:** **PARTIAL (`pnq-layout-prefs.js` RESOLVED UPSTREAM / Ingress Policy UNFIXED)** — `8.4.6resolute1` natively rewrote `pnq-layout-prefs.js` with `/api/user/layout-prefs` server synchronization (and removed legacy `pnetlab-sidebar-tools.js` / `pnetlab-egress-glow.js`), so `patch-lab-layout.py` was **removed** in `Azam/Patches`; meanwhile `pnetlab-webd.socket` (`443/80`) and `#trust_forwarded = no` (alongside `trusted_proxies`/`real_ip_header`) still need role/proxy reconciliation.
- **Applied Fix:**
  - [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py) implements `_is_apache_reverse_proxy()`, `_is_pnet_extd_reverse_proxy()`, and `_reconcile_web_ingress()`: when `apache2` proxies `:8024`/`:8029` it sets `pnetlab-webd.socket` to `127.0.0.1:8029` + `trust_forwarded = yes`; when `Azam/eve-pnet` `pnet-extd` terminates `:443/:80` on a Pure Go host it keeps `pnetlab-webd.socket` on `127.0.0.1:8443/:8080` + `trust_forwarded = yes`; on standalone Pure Go hosts it enforces `:443/:80` socket ownership and `trust_forwarded = no`.

### Bug 7: Auxiliary Packaging Defects (`pnet_bgpparse.py` Shebang & Missing `iourc` in `.deb` `postinst`)
- **Severity:** MEDIUM
- **Component:** `/opt/unetlab/scripts/pnet_bgpparse.py`, `pnetlab-go` `.deb` `postinst`
- **8.4.6resolute1 Status:** **UNFIXED** (`pnet_bgpparse.py` line 1 lacks `#!/usr/bin/env python3`; `postinst` does not invoke `CiscoIOUKeygen3.py`)
- **Applied Fix:** `apply-fixes.py` injects `#!/usr/bin/env python3` into executable helper scripts missing a shebang.

---

## 3. Installer Hardening (`install-pnetlab-8.4.6-resolute.sh`)

### Bug 8: Offline `apt-get update` Abort, Static IP Overwrite, `noble.log` Name, & Bundle Check Hooks
- **Severity:** HIGH
- **Component:** [install-pnetlab-8.4.6-resolute.sh](file:///E:/pnet-8.4.6/install-pnetlab-8.4.6-resolute.sh), [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py)
- **8.4.6resolute1 Status:** **PARTIAL / STILL NEEDS PATCHING** (Line 52 sets `LOG="/var/log/install-pnetlab-noble.log"`; line 572 calls `apt-get update ... || die`; fresh runs overwrite `/etc/network/interfaces` with DHCP `pnet0`; `verify_bundle()` rejects extra `Azam/` and `.git/` repo directories)
- **Applied Fix:** `apply-fixes.py` updates `LOG` to `resolute.log`, softens initial `apt-get update` failure to a warning, injects active routing/Netplan introspection to preserve static `pnet0` IPs, symlinks `/usr/local/sbin/pnet-satellite-join`, excludes `.git/` and `Azam/` from `verify_bundle()`, hooks **`Azam/Patches/apply-fixes.sh` pre-verification** (before `log "=== Verification ==="`) plus **`Azam/Customization/scripts/install-azam-skins.py --apply` and `Azam/eve-pnet/apply-eve-pnet.sh` post-verification** (after upstream checks so `webd_holds_web_ports` passes cleanly), and updates [SHA256SUMS](file:///E:/pnet-8.4.6/SHA256SUMS).

---

## 4. Host OS, Hypervisor, RAM & Cluster Runtime Hardening

### Bug 9: `pnetlab-execd` Hardcoded `cache=writeback` / Missing `cache=none` & Guest NIC/RAM Safeguards
- **Severity:** CRITICAL (`~6.8–7.6 GB` host RAM bloat per `nxosv9k` node + legacy NIC panics)
- **Components:** [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py)
- **8.4.6resolute1 Status:** **UNFIXED** (`pnetlab-execd` still passes `cache=writeback`, lacks `cache=none` `O_DIRECT`, and lacks `MALLOC_ARENA_MAX=2`)
- **Applied Fix:**
  - `pnet-qemu-wrapper` (`dpkg-divert`ed over `/usr/bin/qemu-system-{x86_64,i386}`): enforces `cache=none` on disk-backed filesystems (eliminating `~7.44 GiB` Linux page-cache double-buffering per `nxosv9k` switch), sets `MALLOC_ARENA_MAX=2`, clamps `nxosv9k` default `10240 -> 5120 MB`, blocks `aio=io_uring` on AHCI/SATA and `virtio-balloon` on unsupported guests, enforces `cache=writethrough` + `e1000` + `768 MB` high-NIC floor on `IOSv`/`IOSvL2`, strips headless `usb-tablet` `1,000 Hz` polling, enables `+invtsc` / `hpet=off` / `vhost=on` safely for verified appliances, and guards against `QEMU 10.x` deprecated flags (`-realtime`, `svm=on`, `-nodefconfig`).

### Bug 10: `ovfstartup.sh` Resetting `halt_poll_ns` & Cgroup v1 `release_agent`, `70-eve-*` Udev Rules, `host-tune` Ownership, & LVM `/dev/nbd*`
- **Severity:** HIGH (Boot errors, `pnetlab-host-tune` SHA-256 conflicts, KVM latency regression, host LVM scanning guest `qcow2` LVs)
- **Components:** [apply-optimizations.sh](file:///E:/pnet-8.4.6/Azam/Patches/apply-optimizations.sh), [transparent-hugepage.conf](file:///E:/pnet-8.4.6/Azam/Patches/system/transparent-hugepage.conf), [pnet-ksm-burst.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/pnet-ksm-burst.py), [pnet-post-ovfstartup.sh](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-post-ovfstartup.sh), [module-setup.sh](file:///E:/pnet-8.4.6/Azam/Patches/system/99pnetlabclean/module-setup.sh), [99-pnetlab-qemu.conf](file:///E:/pnet-8.4.6/Azam/Patches/system/99-pnetlab-qemu.conf), [setup-zram.sh](file:///E:/pnet-8.4.6/Azam/Patches/scripts/setup-zram.sh)
- **8.4.6resolute1 Status:** **UNFIXED** (`70-eve-*` udev rules, `ovfstartup.sh` `halt_poll_ns=10000` + unguarded `/sys/fs/cgroup/*/release_agent` writes, `THP=madvise` blocking KSM via 2 MB `AnonHugePages`, `30s` KSM idle-wake lag during bulk boots, and `pnet-host-tuning` `33554432`/`size=30%` remain in `8.4.6` `.deb`; static KSM + `use_zero_pages=1` and `vm.swappiness=10` ship upstream and are left untouched)
- **Applied Fix:**
  - Diverts `70-eve-*` udev rules, masks auxiliary `systemd-networkd*` units, keeps `80-ifupdown.rules` cleanly under `pnetlab-host-tune` SHA-256 ownership while stripping it inside initramfs only (`99pnetlabclean` dracut + `initramfs-tools` hook), and creates system group `netdev`.
  - Sets `/etc/sysctl.d/zz-pnetlab-qemu.conf` (`fs.inotify.max_user_watches=1048576`, `gc_thresh3=8192`, `vfs_cache_pressure=50`, leaving `8.4.x`'s `vm.swappiness=10` intact), `/etc/tmpfiles.d/transparent-hugepage.conf` + `pnetlab-perf.service.d/99-thp-never.conf` (`THP=never` + `defrag=never` for KSM cross-VM merging), `pnet-ksm-burst` (`PathChanged=/run/pnetlab/ksm-burst/trigger`, temporarily accelerating KSM to `10000/10ms` for `75s` after QEMU starts then restoring `2000/20ms`), `05-pnetlab-coredump.conf` (`fs.suid_dumpable=0`) + Apport masking, `ExecStartPost` `pnet-post-ovfstartup.sh` (`halt_poll_ns=0`), cgroup v2 guards in `ovfstartup.sh`, `ZRAM` (`50%` RAM, `zstd`), Docker `local` log driver + `overlay2`, LVM `global_filter = [ "r|^/dev/nbd.*|" ]`, and `pnet-host-tuning` `<=32 GiB` (`16777216`, `size=25%`) tmpfs allowance.

### Bug 11: IOSv `no shutdown` Config Preservation, `iol-cmd.py`, & Satellite Orphan Cleanup
- **Severity:** HIGH
- **Components:** [iol-cmd.py](file:///E:/pnet-8.4.6/Azam/Patches/overlays/iol-cmd.py), [vios_config_normalizer.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/vios_config_normalizer.py), `Azam/Patches/overlays/config_{vios,viosl2,asav}.py`, `createdosdisk*.sh`, [pnet-sat-orphan-cleanup.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/pnet-sat-orphan-cleanup.py)
- **8.4.6resolute1 Status:** **PARTIAL (`config_asav.py` Day-0 two-boot ISO added upstream / `no shutdown` & `EOF` guards still needed)** — All 7 `config_*.py` overlays (`config_{vios,viosl2,asav,vtedge,c8000vcm,csr1000v,cat9kv}.py`) are rebased onto `8.4.6resolute1`, preserving upstream Multi-Config Sets (`RUNNING_FILE`/`get_running`), `config_asav` Day-0 ISO boot, and `config_cat9kv` `boot_deadline=900` while retaining `no shutdown`, `secret=''`, and `pexpect.EOF` CPU spin guards.
- **Applied Fix:**
  - Normalizes un-shut configured IOSv interfaces (`no shutdown`) safely across `createdosdisk*.sh` and `config_vios*.py`, guards `config_*.py` against `pexpect.EOF` 100% CPU spin loops, and hardens `iol-cmd.py` Telnet IAC + pagination handling.
  - Runs `pnet-sat-orphan-cleanup.timer` every `5m` (`120s` grace) on Satellite hosts to sweep stale `vunl*` / `vxp*` / empty `vnet*` / `dead` containers while preserving saved node configs.

---

## 5. Persistent Upgrade Resilience (`Solution 1` Self-Healing Engine)

### Bug 12: Package Upgrade & Satellite Push Regression — Persistent Self-Healing Engine (`Solution 1`)
- **Severity:** HIGH
- **Components:** [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal), [pnet-azam-postupgrade.path](file:///E:/pnet-8.4.6/Azam/Patches/services/pnet-azam-postupgrade.path), [pnet-azam-postupgrade.service](file:///E:/pnet-8.4.6/Azam/Patches/services/pnet-azam-postupgrade.service), `/etc/apt/apt.conf.d/99-pnetlab-azam-patches`
- **How It Works:** Stages `Azam/Patches/` into `/usr/local/lib/pnet-azam-patches/` (and `Azam/Customization/` into `/usr/local/lib/pnet-azam-customization/` + `Azam/eve-pnet/` into `/usr/local/lib/eve-pnet/`), triggers automatically on both `DPkg::Post-Invoke` and `PathChanged=/var/lib/dpkg/info/pnetlab-go*.list`, serializes via `/run/lock/pnet-azam-patches.lock` (`flock`), purges stale `.orig` / `.backup-*` backups on `pnetlab-go` version changes, re-applies `apply-fixes.sh --host-only --no-apt`, and caches SHA-256 fingerprints in `/var/lib/pnet-azam-patches/applied.state`.

### Bug 13: Cisco ISE (`ise-3.5.0`) VirtIO Initramfs Boot Stall, `qemu64` CPU Fallback, & `ise.yml` Template Defaults
- **Severity:** CRITICAL (ISE `3.5.0` hangs indefinitely during boot in `if=virtio` QEMU guests and launches without `-cpu host`)
- **Components:** [fix-ise-virtio.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/fix-ise-virtio.py), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py)
- **8.4.6resolute1 & Image Status:** **UNFIXED**
  1. `Cisco-vISE-300-3.5.0.527.qcow2` (`/opt/unetlab/addons/qemu/ise-3.5.0/virtioa.qcow2`) ships with RHEL 8.10 `initramfs` built in VMware host-only mode (`ata_piix`, `vmw_pvscsi`, `nvme`) — omitting `virtio_blk.ko.xz` and `virtio_scsi.ko.xz` even though `virtio_blk`, `virtio_scsi`, `virtio_net`, and `virtio_balloon` exist in `/lib/modules/...`, stalling PNETLab `if=virtio` boots indefinitely at Plymouth.
  2. Upstream `/opt/unetlab/html/templates/{intel,amd}/ise.yml` defaults to `console: vnc` (while ISE GRUB sets `console=ttyS0,9600n8` without `tty0`, leaving VNC black during boot), `ram: 8192`, stale `qemu_version: 2.12.0` / `pc-1.0`, no `qemu_nic: virtio-net-pci`, and no `-cpu host`, causing QEMU 10.2.1 to fall back to `qemu64`. Furthermore `optimize-templates.py` previously skipped `ise.yml` due to `console: vnc`.
- **Applied Fix:**
  - `fix-ise-virtio.py` (`/usr/local/bin/pnet-fix-ise-virtio.py`, invoked in `apply-optimizations.sh` and `pnet-lab-sanitizer.service` `ExecStartPre`) scans `/opt/unetlab/addons/qemu/ise-*/virtioa.qcow2` using a `(size, mtime_ns)` `.pnet-virtio-initrd` stamp + open-handle/`mtime` safety guards, and automatically rebuilds `initramfs` via `dracut --force --no-hostonly --add-drivers "virtio_blk virtio_scsi virtio_net virtio_balloon"` (boot verified in `24.2s` to Cisco ISE `3.5.0.527` `setup` / `login:`, `1.2s` clean ACPI shutdown).
  - `optimize-templates.py` updates `intel/ise.yml` & `amd/ise.yml` to `console: telnet`, `ram: 16384`, `qemu_nic: virtio-net-pci`, drops stale `qemu_version: 2.12.0` & `pc-1.0`, strips `-serial mon:stdio` / `-display none` / `-vga std`, and sets `-vga none -nographic -cpu host,+invtsc,migratable=no -device virtio-balloon-pci`.
  - `pnet-qemu-wrapper` injects `-cpu host,+invtsc,migratable=no` at runtime whenever `IS_ISE=1` lacks `-cpu` on x86 KVM, and `sanitize-labs.py` (`SANITIZER_VERSION=4`) heals unset/legacy `ise` node `qemu_nic` values to `virtio-net-pci`.

### Bug 14: SD-WAN Appliance Resource Bloat, `qemu64` CPU Fallback, `e1000`/`vmxnet3` NICs, & Config Script Defects
- **Severity:** HIGH (`catmanager` `32768 MB` / `10 vCPU` host exhaustion, `catmanager`/`catcontrol`/`catvalid`/`silveredge`/`silverorch` running on `qemu64` without AES-NI, `vmxnet3`/`e1000` bypassing `vhost-net`, and `config_vtedge.py` `NameError`/`EOF` spin/config truncation bugs)
- **Components:** [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py), [config_vtedge.py](file:///E:/pnet-8.4.6/Azam/Patches/overlays/config_vtedge.py), [config_c8000vcm.py](file:///E:/pnet-8.4.6/Azam/Patches/overlays/config_c8000vcm.py), [config_csr1000v.py](file:///E:/pnet-8.4.6/Azam/Patches/overlays/config_csr1000v.py)
- **8.4.6resolute1 Status:** **UNFIXED** (`config_*.py` overlays rebased onto `8.4.6resolute1` preserving `RUNNING_FILE`/`get_running`)
  1. `catmanager.yml` defaults to `cpu: 10, ram: 32768`, `catcontrol.yml` to `ram: 4096`, `catc1k.yml` to `ram: 8192`, `veloorch.yml` to `cpu: 4, ram: 16384`, `velogw.yml` & `128T.yml` to `cpu: 4, ram: 8192`; `catmanager`/`catcontrol`/`catvalid`/`silveredge`/`silverorch` omit `-cpu host` (falling back to `qemu64`); legacy Viptela/Catalyst/VeloCloud/Versa/SilverPeak headless templates retain `-vga std -usbdevice tablet`, duplicate `-cpu host` flags, and stale `qemu_version` values; `vtedge`/`catvedge`/`128T` use `e1000` and `c8000v*`/`catc*`/`isrv` use `vmxnet3`.
  2. `config_vtedge.py` references undefined `secret` (`NameError`), truncates exported configs via greedy `re.sub('.*#', '\n', ...)`, races `commit`/`end`, and spins at 100% CPU on `pexpect.EOF` (shared with `config_c8000vcm.py` and `config_csr1000v.py`).
- **Applied Fix:**
  - `optimize-templates.py` tunes `catmanager` (`24576 MB` / `4 vCPU` to stay above the `<16.0 GiB` Neo4j Metaspace OOM tier while saving `8 GB` vs `32768 MB`), `catcontrol` (`2048 MB`), `catc1k` (`4096 MB`), `veloorch` (`8192 MB` / `2 vCPU`), `velogw` & `128T` (`4096 MB` / `2 vCPU`), converts all headless templates from `-vga std`/`-usbdevice tablet` to `-vga none -nographic`, deduplicates `-cpu`, injects `-cpu host,+invtsc,migratable=no` + `-device virtio-balloon-pci`, strips stale `qemu_version`, and upgrades `vtedge`/`catvedge`/`128T` (`e1000`) and `c8000v*`/`catc*`/`csr8000v`/`csr1000vng`/`isrv` (`vmxnet3`) to `virtio-net-pci`.
  - `pnet-qemu-wrapper` & `sanitize-labs.py` (`SANITIZER_VERSION=5`) enforce runtime `-cpu host,+invtsc,migratable=no`, `free-page-reporting=on,deflate-on-oom=on`, `virtio-net-pci` + `vhost=on`, and `catmanager` `[16384..32768] -> 24576 MB` (`vtmgmt`/`viptela-vmanage` `>16384 -> 16384 MB`) clamp (`PNET_KEEP_SDWAN_RAM=1` override).
  - Hardened `config_vtedge.py`, `config_c8000vcm.py`, and `config_csr1000v.py` overlays resolve the `NameError`, `pexpect.EOF` loops, greedy regex truncation, and `commit`/`end` race.

### Bug 15: WLC (`c9800cl`/`vwlc`), Virtual AP (`cvap`/`cvapvw`), & WiFi Client Bloat + Sanitizer `.lock` Churn
- **Severity:** HIGH (`c9800cl` `8192 MB` / `4 vCPU` / `cpulimit=1` cgroup throttling, `vmxnet3` NICs, & `config_cat9kv.py` Day-0 stall at `Enter your selection:` leaving `C9800-CL` unconfigured at VLAN 1; `cvap`/`cvapvw` `2048 MB` and `cwificlient`/`wificlient` `3072 MB` missing `-cpu host` & `free-page-reporting=on`; `pnet-lab-sanitizer.path` re-firing every `~3s` on lab `.lock` activity with blocking `LOCK_EX`)
- **Components:** [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [config_cat9kv.py](file:///E:/pnet-8.4.6/Azam/Patches/overlays/config_cat9kv.py), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py), [pnet-lab-sanitizer.path](file:///E:/pnet-8.4.6/Azam/Patches/services/pnet-lab-sanitizer.path), [pnet-lab-sanitizer.service](file:///E:/pnet-8.4.6/Azam/Patches/services/pnet-lab-sanitizer.service), [pnet-ksm-burst.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/pnet-ksm-burst.py), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal), [WLC_AP_Before_After_RAM_Benchmark.md](file:///E:/pnet-8.4.6/Azam/Docs/WLC_AP_Before_After_RAM_Benchmark.md)
- **8.4.6resolute1 Status:** **PARTIAL (`config_cat9kv.py` updated upstream with `boot_deadline=900`/`apply_saved`, template bloat & `c9800cl` serial push still needed)**
  1. `c9800cl.yml` defaults to `8192 MB` / `4 vCPU` / `cpulimit: 1` / `qemu_nic: vmxnet3` / stale `qemu_version: 2.12.0`; `vwlc.yml` retains `qemu_version: 2.4.0` and omits `-cpu host`; `cvap.yml`/`cvapvw.yml` allocate `2048 MB` (`cvapvw` also sets `cpu: 2`, risking AP TCP downlink stalls, and bundles `e1000.ko.zst` only without `virtio_net.ko`); `cwificlient.yml`/`wificlient.yml` allocate `3072 MB` and omit `-cpu host` (`qemu64` fallback).
  2. Upstream `config_cat9kv.py` does not handle IOS-XE `Enter your selection:` in `config_put()`, hardcodes `Switch>` instead of `WLC>`, and fails on `c9800cl` (no `config.iso`), leaving C9800-CL controllers stuck at `.lock` (`status=1/3`) and unconfigured in default VLAN 1.
  3. `pnet-lab-sanitizer.service` (`ExecStartPost=/bin/sleep 2`) re-triggers repeatedly during PNetLab `.lock` polling, and `sanitize-labs.py` acquires blocking `fcntl.flock(LOCK_EX)` even when no rewrite is required.
- **Applied Fix:**
  - `optimize-templates.py` tunes `c9800cl` (`4096 MB` / `2 vCPU` / `cpulimit: 0` / `virtio-net-pci`), `cvap` & `cvapvw` (`1536 MB` / `1 vCPU`, keeping `cvapvw` on `e1000`), `cwificlient` & `wificlient` (`2048 MB` / `1 vCPU`, keeping `vnc` + tablet/VGA), and injects `-cpu host,+invtsc,migratable=no` + strips stale `qemu_version` across `c9800cl`, `vwlc`, `cvap`, `cvapvw`, `cwificlient`, `wificlient`, `wifiap`, `wifista`.
  - Hardened `config_cat9kv.py` overlay handles `[0] ... Enter your selection:`, keeps `cat9kv` `config.iso` Day-0 copy when present, and pushes `c9800cl` `startup-config` cleanly via `conf t` + `write memory` + NVRAM hostname verification (tracked via `CC9KV_SHA` in `pnet-azam-selfheal`).
  - `pnet-qemu-wrapper` adds `IS_WLC_OR_AP` / `IS_C9800CL` / `IS_CVAP` / `IS_WIFICLIENT` runtime `-m` clamps (`PNET_KEEP_WLC_RAM=1` override), `c9800cl` `vmxnet3 -> virtio-net-pci`, `cvapvw` `SKIP_VIRTIO_NET=1`, `-cpu host,+invtsc,migratable=no`, and `virtio-balloon-pci` `free-page-reporting=on,deflate-on-oom=on`.
  - `sanitize-labs.py` (`SANITIZER_VERSION=8`) applies matching `.unl` upgrades, unthrottles `c9800cl` (`cpulimit="0"`), defers `.lock.flock` acquisition until a rewrite is needed, and uses bounded non-blocking `LOCK_EX | LOCK_NB` (`_LabBusyError`), while `pnet-lab-sanitizer.service` debounces via `ExecStartPost=/bin/sleep 15` (`pnet-lab-sanitizer.path` keeps `TriggerLimitIntervalSec=0` so it never enters `trigger-limit-hit`), `pnet-ksm-burst.py` adds WLC/AP/WiFi burst triggers, and `pnet-azam-selfheal` tracks `WLC_WIFI_YML_SHA`.
  - Live verified in [WLC_AP_Before_After_RAM_Benchmark.md](file:///E:/pnet-8.4.6/Azam/Docs/WLC_AP_Before_After_RAM_Benchmark.md): `-3,584 MiB` (`-3.50 GiB`) allocated `-m` & `-1,022.7 MiB` direct RSS across 8 wireless nodes, `-8 vCPU`, `R9-Master` load `11.61 -> 6.07` (`-47.7%`), `+2,327.2 MiB` KSM sharing, and `0` `webd` lock errors.

### Bug 16: `pnetlab-execd` Builds Empty `config.iso` for `cvap` & Missing `WLC_DHCP_OPT43` Option
- **Severity:** CRITICAL (Virtual AP PNetLab settings `WLC_IP`, `CAPWAP_VER`, `AP_TYPE`, `RADIO_BASE_MAC`, and `AP_SERIAL` are silently dropped on boot, breaking FlexConnect Option 43 discovery)
- **Components:** `/usr/sbin/pnetlab-execd` (`vapPrepare` / `cidataPrepare`), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **8.4.6resolute1 Status:** **UNFIXED**
  1. `pnetlab-execd` writes `apvirtual.env` (115 B) alongside `config.iso` (`Volume id: cidata`, `GENISOIMAGE`), yet kernel ISO-9660 mounts (`mount -o loop`) and `isoinfo` confirm `config.iso` contains **zero files** (`.` and `..` only). `vap-vm-prepare.sh` fails to mount `apvirtual.env` and falls back to `/etc/vap.defaults` (`WLC_IP=10.10.100.254`, `WLC_DHCP_OPT43=0`).
  2. `WLC_DHCP_OPT43=0` causes `S80apvirtualCBoot` to run `udhcpc` without `-O 43`; Cisco IOS DHCP (`BRANCH-R`) obeys DHCP Option 55 Parameter Request List and omits Option 43, preventing `AP-Flex` from discovering `192.168.1.208`.
- **Applied Fix:**
  - `pnet-qemu-wrapper` (Pass 3.5) inspects `$PWD/config.iso` whenever `$PWD/apvirtual.env` exists; if `apvirtual.env` is absent from `config.iso`, it appends `WLC_DHCP_OPT43=1` (when unset) and atomically rebuilds `config.iso` with `genisoimage -quiet -volid cidata -joliet -rock`.

### Bug 17: `optimize-templates.py` `ftd7.yml` `cpu: 2` Regression (FTDv `10.0.0` Post-EULA Snort3 Deadlock)
- **Severity:** CRITICAL (`ftd7-10.0.0` hangs indefinitely during post-EULA Snort3/DPDK initialization when assigned `cpu: 2`)
- **Components:** [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py#L350-L355), [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **Status:** **RESOLVED UPSTREAM IN `8.4.6resolute1` (`cpu: 4`) + GUARDED IN `Azam/Patches`**
  - `8.4.6resolute1` `ftd7.yml` now ships `cpu: 4` natively; `optimize-templates.py` enforces **`cpu: 4`** (`cpu: 1|2 -> 4`), `ram: 8192`, `virtio-net-pci`, `-cpu host`, and PCI-accurate `eth_name` slots `0..7` on `amd/ftd7.yml` and `intel/ftd7.yml`.

### Bug 18: `POST /api/labs/session/nodes/edit` Overwrites `.unl` XML `cluster_host` to `"0"` & Leaves Stale Master Dirs
- **Severity:** HIGH (Editing node attributes resets `cluster_host="2"` back to `"0"` in `.unl` XML while SQLite `cluster_placements` still holds `2`, risking Master OOM if exported/re-imported; migrated nodes also leave stale `/opt/unetlab/tmp/<lid>/<nid>` dirs on Master)
- **Components:** `/usr/sbin/pnetlab-webd` (`nodesedit.WriteDevice` / `EditNode`), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py) (`SANITIZER_VERSION = 9`)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:**
  - `sanitize-labs.py` (`_get_db_placements()`) queries `/var/lib/pnetlab/db/pnetlab.db` in read-only mode (`mode=ro`, `timeout=1.0`) for `cluster_placements` and automatically restores missing/`"0"` `cluster_host` attributes in active `.unl` XML files.

### Bug 19: `Timed out acquiring lock: unetlab/labs/1.lock` Under Concurrent Cluster Actions & Overlay Drift Tracking
- **Severity:** HIGH / MEDIUM (5 stacked lock-timeout banners observed in live UI during concurrent Satellite operations & polling; `config_cat9kv.py` / `config_asav.py` overlays lacked drift checks in `apply-fixes.py`)
- **Components:** `/usr/sbin/pnetlab-webd` (`unl.LockFileCtx`, `api/labread`, `api/session`), [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py)
- **Status:**
  - Disassembly of `pnetlab-webd` (`unl.LockFileCtx` + `labread.lockShared` + `session.LockFile`) confirmed lock timeouts are driven by exclusive `.lock.flock` retention across remote Satellite HTTP RPCs + caller request deadlines rather than a safe universal static duration constant — documented below for upstream Go refactor (release `.lock.flock` before blocking Satellite RPCs; use shared read locks for UI refreshes), while `sanitize-labs.py` uses non-blocking `LOCK_EX | LOCK_NB` with 15s debounce so it adds zero lock contention.
  - Automated overlay parity enforcement (`config_cat9kv.py`, `config_asav.py`, `config_vios*.py`, `config_vtedge.py`, `config_c8000vcm.py`, `config_csr1000v.py`, all rebased onto `8.4.6`) runs in `apply-fixes.py` (`_apply_host_app_hardening`).

### Bug 20: Windows Guests Omitting KVM Hyper-V Enlightenments (~32% Idle CPU Burn) & Unoptimized Templates
- **Severity:** HIGH (`Corp-PC1` and `Corp-PC2` without per-node `hv_*` options ran with only `-cpu host,+fsgsbase,+invtsc,migratable=no`, pinning `31.4%`–`31.9%` host CPU at idle due to Windows HAL PM-timer/APIC VM-exits; `win10.yml` / `win11.yml` / `winserver.yml` lacked `hv_*` enlightenments and `win`/`win10` defaulted to `cpu: 4`/`ram: 4096` and legacy `qemu_version: 4.1.0`)
- **Components:** [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **Status:** **FIXED IN `Azam/Patches`**
  - `pnet-qemu-wrapper` `_transform_cpu()` now automatically appends `hv_relaxed,hv_spinlocks=0x1fff,hv_vapic,hv_time,hv_vpindex,hv_synic,hv_stimer` whenever `IS_WINDOWS=1` runs on x86 KVM with `-cpu host*` or `-cpu max*` without existing `hv_time`/`hv_relaxed`.
  - `optimize-templates.py` adds `win`, `win10`, and `win11` to `_GRAPHICAL_TUNE_TEMPLATES`, injects Hyper-V enlightenments across all Windows templates (`win`/`win10`/`win11`/`winserver`), strips legacy `4.1.0` QEMU pins, and sets `win`/`win10` defaults to `cpu: 2`, `ram: 2048`.
  - `sanitize-labs.py` (`SANITIZER_VERSION = 10`) resolves omitted `console=""` attributes from template YAML defaults (`_get_template_console()`) instead of defaulting to `"telnet"`, preventing Windows/graphical nodes (e.g. `Corp-PC2`) from being rewritten to `-vga none -nographic`.

### Bug 21: `pnet-imgsync.sh` Docker Sync Degrades Satellite `/opt/unetlab` Permissions to `0700`
- **Severity:** CRITICAL (Historically caused `/opt/unetlab` `0700 root:root` regression on `8.4.1`, breaking `pnq-telemetryd` and `www-data` reads)
- **Component:** `/opt/unetlab/scripts/pnet-imgsync.sh` (`docker)` case), [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py), [pnet-sat-orphan-cleanup.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/pnet-sat-orphan-cleanup.py), [apply-optimizations.sh](file:///E:/pnet-8.4.6/Azam/Patches/apply-optimizations.sh)
- **8.4.6resolute1 Status:** **RESOLVED UPSTREAM IN `8.4.6resolute1`**
- **Details:** `8.4.6resolute1` `pnet-imgsync.sh` replaced `( cd "$STAGE" && rsync -a -R ... "./$DST_REL" )` with explicit `"$STAGE/./$DST_REL"` source notation so `$STAGE`'s `0700` mode is never pushed onto Satellite's `/opt/unetlab`. `apply-fixes.py` retired step 12 while `apply-optimizations.sh` (`[9/10]`) and `test-suite.py` Test 24 guard `/opt/unetlab` `0755` non-regression.

### Bug 22: `docker_image_watcher.sh` Legacy `chown pnet:pnet` Reference
- **Severity:** MEDIUM (Historically logged `chown: invalid user: 'pnet:pnet'` on `8.4.1` Satellite Docker tar loads)
- **Component:** `/opt/unetlab/config_scripts/docker_image_watcher.sh`, [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **8.4.6resolute1 Status:** **RESOLVED UPSTREAM IN `8.4.6resolute1`**
- **Details:** `8.4.6resolute1` `docker_image_watcher.sh` removed the legacy `chown -R pnet:pnet` call and delegates catch-up loading to `/opt/unetlab/scripts/pnet-host-tuning docker-load`. `apply-fixes.py` retired step 13 while `test-suite.py` Test 25 guards against any `pnet:pnet` regression and enforces `config_*.py` overlay parity.

### Bug 23: `pnetlab-execd` `DockerExec` Runs `/node_shell.sh` Chmod Without `--user 0` on Non-Root Containers
- **Severity:** HIGH (Containers defaulting to a non-root user, e.g., `splunk:9.4` with `User=ansible`, fail `docker exec chmod +x /node_shell.sh`: `Operation not permitted`, `rc=1`)
- **Component:** `/usr/sbin/pnetlab-execd` (`DockerExec.argv` / `dockerExec`)
- **8.4.6resolute1 Status:** **UNFIXED** (Binary kept untouched under Policy 1A; Upstream Go Patch Spec §6.2)

### Bug 24: `dockerFamily.Start` (`eth0` Bridge Collision, `mtu: 9000` & Minimal-Container `ip` Dependency) + `device/docker.yml` Defaults
- **Severity:** HIGH (Containers attached on `docker` `bridge` network fail `netns_move guest="eth0"`: `RTNETLINK answers: File exists`, `rc=254`; minimal images like `splunk:9.4` lack `iproute2`; `device/docker.yml` defaults `mtu: 9000` and `console_2nd: rdp`)
- **Components:** `/usr/sbin/pnetlab-execd`, `/opt/unetlab/html/templates/device/docker.yml`, [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py)
- **8.4.6resolute1 Status:** **UNFIXED UPSTREAM** (Template defaults fixed in `Azam/Patches`; Go runtime logged in Upstream Go Patch Spec §6.2)
- **Applied Fix:** `optimize-templates.py` (`optimize_device_templates()`) hardens `device/docker.yml` defaults to **`mtu: 1500`** and **`console_2nd: telnet`** via O(N) single-pass YAML block updater.

### Bug 25: `pnetlab-execd` Lacks `nodeKillOrphanIol` Parity (`iol_wrapper` / `i86bi_*` Orphan Leaks on Master)
- **Severity:** HIGH (`pnetlab-execd` provides `nodeKillOrphanQemu` only; abnormal stops or `factory/create` teardowns leave stray `iol_wrapper` / `i86bi_*` processes and unheld `vunl*` TAPs on Master; `pnet-sat-orphan-cleanup.py` previously skipped Master)
- **Components:** `/usr/sbin/pnetlab-execd`, [pnet-sat-orphan-cleanup.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/pnet-sat-orphan-cleanup.py), [pnet-sat-orphan-cleanup.service](file:///E:/pnet-8.4.6/Azam/Patches/services/pnet-sat-orphan-cleanup.service), [apply-optimizations.sh](file:///E:/pnet-8.4.6/Azam/Patches/apply-optimizations.sh)
- **Applied Fix:**
  - Extended `pnet-sat-orphan-cleanup.py` with `--master-safe` mode (fail-closed read-only SQLite query against `/var/lib/pnetlab/db/pnetlab.db?mode=ro` checking `node_sessions.node_session_running != 0`): only reaps IOL processes (`iol_wrapper`/`i86bi_*`) whose `(lab_session, node_session)` has stopped/vanished and unheld `DOWN` `vunl*` TAPs after a `>= 120s` two-sweep confirmation window (`MASTER_STATE_FILE=/run/pnet-master-iol-cleanup.json`).
  - Enabled `pnet-sat-orphan-cleanup.timer` on both Master (`--master-safe`) and Satellite roles cleanly.

### Bug 26: `pnetlab-webd` `session.LockFile` 25s Contention & Stale `*.lock.flock` Debris
- **Severity:** HIGH (Exclusive per-lab `.lock.flock` acquisition across blocking calls causes 25s HTTP 400 timeouts on `linkstats`/`placements`/`wifi`/`annotations`/`nodes/start` and accumulates zero-byte `*.lock.flock` debris)
- **Components:** `/usr/sbin/pnetlab-webd` (`session.LockFile`), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py)
- **Applied Fix:** `sanitize-labs.py` (`SANITIZER_VERSION = 11`) adds `_cleanup_stale_lab_locks()` (`flock(LOCK_EX | LOCK_NB)` non-blocking probe, unlinking only unlocked zero-byte `*.lock.flock` debris older than `300s`); Go concurrency fix recorded in §6.2.

### Bug 27: `pnetlab-webd` SQLite `store.Open` `SetMaxOpenConns(8)` (`"sqlite3: database is locked"`)
- **Severity:** HIGH (`store.Open` configures WAL + `busy_timeout(5000)` alongside `SetMaxOpenConns(8)`, triggering `webauth: session renew failed for "admin": sqlite3: database is locked` under concurrent writer bursts)
- **Component:** `/usr/sbin/pnetlab-webd` (`store.Open`)
- **8.4.6resolute1 Status:** **UNFIXED** (Binary kept untouched under Policy 1A; Upstream Go Patch Spec §6.2)

### Bug 28: Cat9Kv Doppler XML `<port_count>` Mismatch & Missing `shutdown: 1` (`cat9kv*`, `c9800cl`)
- **Severity:** HIGH (`prep_cat9kvuadp.sh`, `init_cat9kvuadp.sh`, `prep_cat9kvq200.sh` declare `<port_count>24` while looping `$(seq 1 25)` — `init_cat9kv.sh` declares `<port_count>8`; `cat9kvuadp`, `cat9kvq200`, `c9800cl` omit `shutdown: 1`, degrading graceful poweroff)
- **Components:** `/opt/unetlab/config_scripts/{prep,init}_cat9k*.sh`, `/opt/unetlab/html/templates/intel/{cat9kvuadp,cat9kvq200,c9800cl}.yml`, [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py), [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py)
- **Applied Fix:**
  - `apply-fixes.py` (step 12) enforces `<port_count>25</port_count>` across `prep_cat9kvuadp.sh`, `init_cat9kvuadp.sh`, `prep_cat9kvq200.sh`, and `init_cat9kv.sh`.
  - `optimize-templates.py` adds `shutdown: 1` to `cat9kvuadp.yml`, `cat9kvq200.yml`, and `c9800cl.yml` (tracked via `pnet-azam-selfheal`).

### Bug 29: `vios` / `viosl2` Omit `qemu_nic: e1000`, `device/vios.yml` Defaults `first_nic: ''`, & `asav`/`vios*` Omit `shutdown: 1`
- **Severity:** HIGH (`intel/{vios,viosl2}.yml` omitted `qemu_nic` while `device/vios.yml` defaulted `first_nic: ''`, leaving room for mismatched NIC assignments; `vios`/`viosl2`/`asav` lacked `shutdown: 1`)
- **Components:** `/opt/unetlab/html/templates/{intel/{vios,viosl2,asav}.yml,device/vios.yml}`, [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py)
- **Applied Fix:** `optimize-templates.py` explicitly sets `qemu_nic: e1000` + `shutdown: 1` on `vios.yml`/`viosl2.yml`, `shutdown: 1` on `asav.yml`, and sets `first_nic.value: e1000` in `device/vios.yml`.

### Bug 30: `ftd7.yml` `eth_name` Interface Mislabelling (`eth2` Mapped as `G0/2` Instead of `Gi0/0`)
- **Severity:** MEDIUM (`intel/ftd7.yml` listed `['eth0/mgmt', 'Not in Use']` with `eth_format: G0/{0}`, labeling FTDv's `Gi0/0` data interface `eth2` as `G0/2`, causing repeated wiring confusion in topologies)
- **Components:** `/opt/unetlab/html/templates/intel/ftd7.yml`, [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py)
- **Applied Fix:** `optimize-templates.py` (`_set_ftd7_eth_names()`) sets explicit 8-entry PCI-accurate interface labels (`Mgmt0/0 (eth0)`, `Diagnostic0/0 (Unused)`, `Gi0/0 (Data1)` through `Gi0/5 (Data6)`).

### Bug 31: IOL L2 VLAN Persistence Loss (`vlan.dat` / `vtp mode transparent`) & Legacy `8.4.x` IOL NVRAM Script Regexes
- **Severity:** HIGH (`fix_iol_nvram.sh` and `recover_iol_nvram.sh` only matched legacy `/opt/unetlab/tmp/<pod>/<uuid>/<node_id>/nvram_*` paths and failed `8.4.x` numeric `/opt/unetlab/tmp/<session>/<node_session>/nvram_*`; IOL L2 switches defining VLANs without `vtp mode transparent` lose custom VLANs across wipe because `vlan.dat` is not exported)
- **Components:** `/opt/unetlab/scripts/fix_iol_nvram.sh`, `/opt/unetlab/scripts/recover_iol_nvram.sh`, [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py)
- **Applied Fix:**
  - `apply-fixes.py` (step 13) updates `fix_iol_nvram.sh` and `recover_iol_nvram.sh` to handle both `8.4.x` numeric `/opt/unetlab/tmp/<session>/<node_session>/nvram_NNNNN` and legacy UUID paths cleanly.
  - `sanitize-labs.py` (`SANITIZER_VERSION = 11`, `ensure_iol_l2_vtp_transparent()`) injects `vtp mode transparent` automatically into IOL L2 startup configs that define custom VLANs (`vlan <id>`) without an explicit `vtp mode ...` directive.

### Bug 32: `test-suite.py` Verification Gap (`22` -> `36` Checks) & Live `ebtables` Enforcement (`Bug 15`)
- **Severity:** MEDIUM (`test-suite.py` previously lacked checks for `Bug 15` (`PNETLAB-GW-GUARD`), `Bugs 21–40`; `apply-optimizations.sh` copied `pnet-post-ovfstartup.sh` without running it live when `PNETLAB-GW-GUARD` was absent in `FORWARD`)
- **Components:** [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py), [apply-optimizations.sh](file:///E:/pnet-8.4.6/Azam/Patches/apply-optimizations.sh)
- **Applied Fix:**
  - Expanded `test-suite.py` to **36 tests** (`Tests 1–36`), updated Test 17 for `--master-safe` active timer on Master, updated `apply-optimizations.sh` to apply `PNETLAB-GW-GUARD` live if missing, and updated Tests 24–25 to remain compatible with `8.4.6` upstream fixes while guarding against regressions.

### Bug 33: Cert Track Pending Appliances (`Splunk 9.4`, `Cat9Kv`, `ASAv`, `IOL L2`, `vIOSL2`, `NetDevOps`, `Linux`) & `splunk.yml` Manifest Lock
- **Severity:** HIGH (`splunk:9.4` failed `chmod_node_shell` (`Bug 23`), lacked `iproute2` (`Bug 24`), and modifying `intel/splunk.yml` invalidated `/opt/unetlab/scripts/docker-template-manifest.sha256` (`rc=80083`); `cat9kvuadp`/`cat9kvq200` and `linux.yml` ran on `qemu64` without `-cpu host` or `free-page-reporting=on` (`cpulimit: 1` throttling Doppler boot); `asav.yml` kept redundant `-display none` / `-serial mon:stdio`; `viosl2.yml` retained `qemu_version: 2.4.0`; `iol.yml` & `netdevops.yml` over-reserved `ram: 1024` / `4096`)
- **Components:** [Dockerfile](file:///E:/pnet-8.4.6/Azam/Patches/docker/splunk-pnet/Dockerfile), [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [pnet-ksm-burst.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/pnet-ksm-burst.py), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py) (`SANITIZER_VERSION = 12`), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal)
- **Applied Fix & Live Benchmark Results:**
  - **`splunk:9.4` (Docker):** Kept official `intel/splunk.yml` untouched (preserving SHA-256 `70bfbdb9...` in `docker-template-manifest.sha256`); built thin layered `splunk:9.4` adding `iproute2` + `/sbin/ip`, `/node_shell.sh` (`0755`), `USER root` (so `chmod_node_shell` succeeds `rc=0`), `/opt/splunk/bin/splunk` `status` privilege-drop wrapper, and `/sbin/pnet-entrypoint.sh` (`exec sudo -E -H -u ansible /sbin/entrypoint.sh "$@"`). Live PNetLab test (`Session 22` `docker161`): booted to `started` in **`31.0s`**, `eth1 UP` (`10.10.10.50/24`), `:8000`/`:30161` -> `HTTP 303`, `553.6 MiB` RAM, `chmod_node_shell -> rc=0`.
  - **Catalyst 9000v (`cat9kvuadp`, `cat9kvq200`):** Kept `18432 MB` safety floor (`12288 MB` OOM-kills `run_cima.sh`), injected `-cpu host,+invtsc,migratable=no`, set `cpulimit: 0`, enabled `free-page-reporting=on,deflate-on-oom=on`, and added `cat9kv` to `pnet-ksm-burst.py` heavy convergence. Live PNetLab test (`Session 23` `SW1-Cat9Kv`): booted cleanly with `25x virtio-net-pci` (`vhost=on`), `ksm-burst` active, **`3.18 GiB` (`3,339,632 KB`) host RSS** at `55s`.
  - **Cisco ASAv (`asav`):** Stripped redundant `-display none` & `-serial mon:stdio` from `intel/asav.yml` while preserving `Mgmt0/0` + `Gi0/{0}` slot indexing; live `Session 2` `ASAv-PRI` booted cleanly (`-cpu host,+invtsc,migratable=no`, `cache=none`, `vhost=on`, `2.04 GiB` RSS).
  - **Cisco IOL L2 (`iol`), IOSvL2 (`viosl2`), NetDevOps (`netdevops`), QEMU Linux (`linux`):** Lowered `iol.yml` `ram: 1024 -> 512` (`vtp mode transparent` verified on live `SW1#` at `-m 512`), stripped stale `qemu_version: 2.4.0` from `viosl2.yml`, aligned `netdevops.yml` `ram: 4096 -> 2048` (`HTTP 302/303`, `185.4 MiB` RSS), and tuned `linux.yml` (`ram: 4096 -> 2048`, `-cpu host,+invtsc,migratable=no`, `free-page-reporting=on`; `linux-alpine-base` booted in `.unl` `512 MB` at **`168.7 MiB` (`172,764 KB`) RSS**).
  - **Sanitizer v12 & Windows/ISE `.unl` Polish:** Normalized Cert Track `.unl` `ise` (`cpu="4"`, `cpulimit="0"`), `cat9k*` (`cpulimit="0"`, `-cpu host,+invtsc`), `iol` (`ram="512"`), and `win`/`winserver` (`-vga qxl`, `adcs` `virtio-net-pci`).

### Bug 34: Virtual-Switch `virtio-net-pci` TX Checksum Corruption (`Cat9Kv`/`IOL`) & `winserver-S2012-R2-x64-adcs` `e1000` Driver Guard
- **Severity:** CRITICAL (QEMU appliances using `virtio-net-pci` with default `VIRTIO_NET_F_CSUM` offload emitted partial TCP checksums `0x8462` across `Cat9Kv`/`IOL`, dropping TCP handshakes; `winserver-S2012-R2-x64-adcs` lacked a bound `NetKVM` virtio NIC driver)
- **Components:** [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py) (`SANITIZER_VERSION = 13`), [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **Applied Fix & Live Verification:**
  - `_maybe_rewrite_nic()` in `pnet-qemu-wrapper` appends `,csum=off,gso=off` to every emitted `virtio-net-pci` device (when `csum=` is absent), forcing valid software TCP/UDP checksums across virtual switches while preserving `vhost=on`.
  - `_classify_token_identity()` (`*winserver*` -> `SKIP_VIRTIO_NET=1`) and `sanitize-labs.py` (`SANITIZER_VERSION = 13`, `VIOS_NIC_TEMPLATES = {"vios", "viosl2", "winserver"}`) heal `winserver` cleanly back to `e1000`.

### Bugs 35–40: Universal Native Panels, Observability Tools, ECMP Matching, & Validation Dual-Stack Fixes (Tests 31–36)
- **Severity:** HIGH / MEDIUM (Cross-theme UI clipping, ECMP parallel-link label mismatches, stripped VLAN/QinQ tags, IPv6/EOS/FRR parser blind spots, Light-theme contrast issues, and validation IPv6/Jumbo command blocks on `8.4.x`)
- **Components & Applied Fixes (`Azam/Patches/scripts/`):**
  - **Bug 35 — Network Watcher (`patch-network-watcher.py`, Test 31):** Responsive 2-row filter grid, ECMP `e0/0` <-> `Ethernet0/0` normalization (`/* AZAM-PATCH:NW-NORM */`), DSCP/byte telemetry in `pnetlab-linkwatchd.py`, and `pnetlab-network-watcher-enhancements.js`.
  - **Bug 36 — Protocol Inspector (`patch-protocol-inspector.py`, Test 32):** Toolbar clipping fix (`PI-BUG-01`), parallel/ECMP `data-netid` disambiguation (`PI-BUG-02/03`), kernel `PACKET_AUXDATA` VLAN tag recovery, and QinQ/dual-stack IPv6 decode (`PI-BUG-04`).
  - **Bug 37 — Topology Overlays (`patch-topology-overlays.py`, Test 33):** Generalized Rollup-safe `zi()` table normalizer for `8.4.6` `lab-shell.Dbu48uSd.js`, ECMP/EOS/FRR/IPv6 overlay parsing, and Light-theme readable SVG edges.
  - **Bug 38 — BGP Best-Path Waterfall (`patch-bgp-waterfall.py`, Test 34):** Dual-stack IPv6 prefixes/next-hops in `pnet_bgpparse.py`, EOS/FRR/Confederation support, `.bw-modal` z-index clearance, and search/export UX (`pnetlab-bgp-waterfall-enhancements.js`).
  - **Bug 39 — Rack View (`patch-rack-view.py`, Test 35):** `#pnq-rack-panel` z-index/drag-clamp (`RK-BUG-01`), Light/Solarized theme readability (`RK-BUG-02`), multi-vendor `pnet_racklayout.py` classify (`RK-BUG-03`), and per-lab `localStorage` isolation (`RK-BUG-04`).
  - **Bug 40 — Native Panels, Dual-Stack/Jumbo Validation & Captures (`patch-native-panels.py`, Test 36):** RoCE sibling toolbar, dual-stack IPv6 + Jumbo MTU (`ping`/`trace`/`tcp connect`) allowlists in `pnet_validation_transport.py`, and `captures-init.js` PCAP controls.

---

## 6. Verification Suite & Upstream Remediation Priorities

### 6.1 36-Point Verification Coverage ([test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py))
Validates QEMU wrapper & diversions, `vhost_net` + TAP queues, upstream `8.4.x` static KSM + `use_zero_pages=1` + `pnet-ksm-burst`, `pnet-sanitize-labs.py`, ARP neighbor scale, VFS/`8.4.x` `swappiness <= 10`, `guacd`, SQLite `www-data` WAL/SHM ownership, Docker `local`/`overlay2`, udev/initramfs cleanliness, `zz-pnetlab-qemu`/KVM/`THP=never`/masks/`host-tune`/dracut, Solution 1 self-healing + `webd`/UI checks, SSH/rrsync hygiene, LVM `/dev/nbd*` isolation, coredump/apport/`ovfstartup`, IOSv `no shutdown` + `config_*.py` integrity, `8.4.x` cluster UI + Master/Satellite orphan cleanup, Cisco ISE VirtIO initramfs + `ise/fmc7/ftd7` templates, SD-WAN optimizations, WLC/AP/WiFi optimizations + lock debounce, Test 21 (`ftd7 cpu=4`, `cVAP` empty `config.iso` + `OPT43` self-heal, `cluster_host` DB↔XML sync & overlay parity), Test 22 (Windows KVM Hyper-V enlightenments & `win`/`win10`/`win11`/`winserver` template tuning), Test 23 (`pnet0` `ebtables PNETLAB-GW-GUARD`), Test 24 (`pnet-imgsync.sh` `0755` & `pnq-telemetryd`), Test 25 (`docker_image_watcher.sh` ownership & config parity), Test 26 (`vios`/`ftd7`/`asav`/`cat9k*`/`docker` templates, `cat9k` XML `<port_count>25</port_count>`, `8.4.x` IOL NVRAM), Test 27 (`sanitizer v11` IOL `vtp mode transparent` + stale `.lock.flock` GC + Master SQLite IOL reaper), Test 28 (`cat9k*`/`asav`/`viosl2`/`iol`/`netdevops`/`linux` templates & wrapper flags), Test 29 (`splunk:9.4` PNetLab image + `splunk.yml` manifest SHA-256), Test 30 (`sanitizer v13` Cert Track XML polish, `winserver -> e1000` & idempotency), and **Tests 31–36 (`patch-network-watcher.py`, `patch-protocol-inspector.py`, `patch-topology-overlays.py`, `patch-bgp-waterfall.py`, `patch-rack-view.py`, & `patch-native-panels.py` + `pnet_validation_transport.py`)**. Companion suites cover `Azam/Customization` ([test-azam-skins.py](file:///E:/pnet-8.4.6/Azam/Customization/scripts/test-azam-skins.py)) and `Azam/eve-pnet` ([test-eve-pnet.py](file:///E:/pnet-8.4.6/Azam/eve-pnet/test-eve-pnet.py), with `GAP-01`/`GAP-07` retired onto `8.4.6` native features and `GAP-06` narrowed to `nat0` + route collision scanning).

### 6.2 Upstream Remediation Roadmap for Core Developers
1. **Auto-assign UUIDs on legacy `.unl` load (`Error 20003`)** instead of rejecting non-UUID `<lab id>`.
2. **Permit `.` and `&` in `pnetlab/go/internal/labname`** while keeping `HasDots`/`Clean` traversal jailing.
3. **Raise `0x2710` (10,000 items) / `0x40000000` (1 GiB) caps** in `api/labs.(*zipOut)` and `importEntries`.
4. **Add `cache=none` (`O_DIRECT`) on disk-backed QEMU drives + `MALLOC_ARENA_MAX=2` + `nxosv9k` `5120 MB` clamp + ISE `-cpu host` + KVM `hv_*` enlightenments** inside `pnetlab-execd` and templates.
5. **Fix `pnetlab-execd` `vapPrepare`/`cidataPrepare` (`config.iso`)** so `apvirtual.env` (with `WLC_DHCP_OPT43` option) is actually written inside the `cidata` ISO rather than leaving `config.iso` empty.
6. **Fix `pnetlab-webd` `nodesedit` & `unl.LockFileCtx`:** preserve XML `cluster_host` during `POST /api/labs/session/nodes/edit`, purge moved-node runtime dirs cleanly, release `.lock.flock` before awaiting Satellite RPCs, and use shared read locks for UI canvas/telemetry reads.
7. **Fix `install-pnetlab-8.4.6-resolute.sh` & `.deb` hygiene:** set `LOG` to `resolute.log`, allow offline `apt-get update` fallback, preserve static `pnet0` IPs on fresh installs, add `#!/usr/bin/env python3` to `pnet_bgpparse.py`, run `CiscoIOUKeygen3.py` in `postinst`, remove `70-eve-*` udev rules, keep `halt_poll_ns=0`, and fix `pnet-host-tuning` `<=32 GiB` tmpfs threshold.
8. **`pnet-rrsync` locking, `IOSv` `no shutdown` normalization, and Cisco `ise.yml` template modernization (`console: telnet`, `ram: 16384`, `qemu_nic: virtio-net-pci`, `-cpu host`).**
9. **Remaining Go Upstream Engine Fixes (`Bugs 23–27`):**
   - `pnetlab-execd` (`DockerExec` / `dockerFamily.Start` / `nodeKillOrphanIol`): pass `--user 0` on `/node_shell.sh` `chmod`, skip `veth_attach`/`netns_move guest="eth0"` when running on default Docker `bridge` network or skip `ip` calls when absent in minimal containers, and implement `nodeKillOrphanIol` alongside `nodeKillOrphanQemu`.
   - `pnetlab-webd` (`store.Open` & `session.LockFile`): set `SetMaxOpenConns(1)` on the SQLite WAL pool (eliminating `database is locked` during `webauth` session renew), release `.lock.flock` before awaiting Satellite HTTP RPCs, and use shared read locks (`RLock`) for UI canvas polling (`linkstats`/`placements`/`wifi`/`annotations`).
   - *(Note: `Bugs 6` (`pnq-layout-prefs.js`), `17` (`ftd7.yml cpu: 4`), `21` (`pnet-imgsync.sh` `$STAGE/./$DST_REL`), and `22` (`docker_image_watcher.sh`) were already fixed upstream in `8.4.6resolute1`.)*
