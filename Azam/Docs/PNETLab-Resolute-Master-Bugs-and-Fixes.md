# PNETLab Resolute (`8.4.6resolute1`): Active Bugs, Hypervisor Optimizations & Patches Dossier

**Author / Lead Systems Tester:** Azam Basha (AzamLabs)  
**Target Releases:** `pnetlab-go 8.4.6resolute1` / `pnetlab-go-docker 8.4.6resolute1`  
**Host Platform:** Ubuntu 26.04 LTS ("Resolute")  
**Last Updated:** December 25, 2026  

---

## 1. Executive Summary & `8.4.6resolute1` Baseline

PNETLab `8.4.6resolute1` runs on three native Go binaries (`/usr/sbin/pnetlab-webd`, `/usr/sbin/pnetlab-execd`, `/usr/sbin/pnetlab-ctl`), an embedded WAL-mode SQLite database (`/var/lib/pnetlab/db/pnetlab.db`), and Ed25519 mTLS + `rrsync` + optional WireGuard (`wg_net`) multi-node orchestration, alongside native Multi-Config Sets (`/api/labs/session/multi_cfg/*`), native `pnet0` IPv6 management, `docker_net`/`wg_net` UI settings, `trusted_proxies`/`real_ip_header`, single-`eth0` `firstmac`, and a 44-tool MCP server.

This document records **the 44 active stock `8.4.6resolute1` bugs, packaging gaps, and non-conflicting hypervisor/RAM optimizations verified directly against all `2,568` regular payload files (`2,566` in `pnetlab-go_8.4.6resolute1_amd64.deb` + `2` in `pnetlab-go-docker_8.4.6resolute1_amd64.deb`)** and mitigated across `Azam/Patches/`, `Azam/Customization/`, and `Azam/eve-pnet/`:
- **Hypervisor & RAM Stack (`Azam/Patches/`):** Cuts `nxosv9k` host RAM by `~6.8–7.6 GB` via `cache=none` + `MALLOC_ARENA_MAX=2`, `ZRAM`, `THP=never` for 4 KB KSM merging, and `pnet-ksm-burst` 75s boot-burst (`10000/10ms -> 2000/20ms`), while deliberately preserving `8.4.6`'s built-in static KSM (`use_zero_pages=1`), `vm.swappiness=10` (`99-pnetlab-perf.conf`), and `pnetlab-execd` native QEMU CPU management so zero upstream performance or steady-state CPU regressions occur.
- **Unfixed Stock `8.4.6resolute1` Defects (`Bugs 1–44`):** Remaining Go engine, UI, provisioning, template, Python 3.12+ compatibility, and host-OS defects present in the upstream `8.4.6resolute1` `.deb` packages. Already-resolved upstream or internal repo items (`install-pnetlab-8.4.6-resolute.sh` installer hardening already shipped in this repository and enforced by [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py) / [SHA256SUMS](file:///E:/pnet-8.4.6/SHA256SUMS), internal `test-suite.py` parity, and `Azam/eve-pnet` cleanup) are excluded from the active bug catalog.
- **Solution 1 Self-Healing Infrastructure:** Stages `Azam/Patches/` into `/usr/local/lib/pnet-azam-patches/` (plus `Azam/Customization/` and `Azam/eve-pnet/`), triggers automatically via `DPkg::Post-Invoke` + [pnet-azam-postupgrade.path](file:///E:/pnet-8.4.6/Azam/Patches/services/pnet-azam-postupgrade.path) (`PathChanged=/var/lib/dpkg/info/pnetlab-go*.list`), serializes under `/run/lock/pnet-azam-patches.lock`, purges stale `.orig`/`.backup-*` backups via [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal), and tracks SHA-256 fingerprints in `/var/lib/pnet-azam-patches/applied.state` so all patches survive future `apt`, `dpkg`, `pnetlab-update`, and Satellite `.deb` syncs.

---

## 2. Active Upstream Go Engine & UI Bugs (`pnetlab-webd`, `pnetlab-execd`, `lab-shell`)

### Bug 1: Legacy Lab XML UUID Unmarshaling Crash (`Error 20003`)
- **Severity:** CRITICAL
- **Component:** `/usr/sbin/pnetlab-webd` (`POST /api/labs/session/factory/create`)
- **8.4.6resolute1 Status:** **UNFIXED** (`"Cannot load lab, invalid XML document (20003)."` still present in `pnetlab-webd`)
- **Root Cause:** Strict RFC 4122 `uuid.Parse` on `<lab id="...">` rejects legacy PNetLab/EVE-NG `.unl` files where `id` is omitted, empty (`""`), or numeric (`id="1"`), returning HTTP 400.
- **Applied Fix:** [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py) (deployed to `/usr/local/bin/pnet-sanitize-labs.py`, guarded by `/run/lock/pnet-lab-sanitizer.lock` + per-lab `.unl.flock`, mtime+size cache, centralized backups in `/var/backups/pnetlab/labs/`, plus `pnet-lab-sanitizer.path` and 5-minute `pnet-lab-sanitizer.timer`) deterministically injects UUIDv5 identifiers (`uuid.uuid5(uuid.NAMESPACE_URL, rel_path)`), strips embedded `<pdf>` payloads, enforces `cpulimit="0"` where appropriate, and converts non-legacy NICs to `virtio-net-pci`.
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
- **Applied Fix:** [patch-path-validator.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-path-validator.py) performs unique equal-length (`data.count(old_b) == 1`) in-place binary substitutions permitting `.`, `&`, `()`, `+`, `,`, `@` (and `~`, `=`, `[]`, `%`, `!`, `;`, `'`, `/` on `labname.Secure`) while keeping `internal/labname.HasDots` / `Clean` directory traversal jailing intact, validates `--version` before atomic `os.replace`, and restarts `pnetlab-webd`.

### Bug 3: Workspace ZIP Archive Export & Import Hard-Capped (`Error 80074` & `"unsafe archive: N directory records"`)
- **Severity:** HIGH (Blocks root/collection workspace exports and large ZIP imports like `> 10,000` directory records / `> 256 MiB` unpacked)
- **Component:** `/usr/sbin/pnetlab-webd` (`api/labs.(*zipOut).addDir`, `addFile`, `readUploadAs`, `checkDirectory`, `importEntries`)
- **8.4.6resolute1 Status:** **UNFIXED** (`13` caps still present at `0x98fcf4`–`0x9946a3`: `"labs: unsafe archive"` + separate `"%w: %d directory records"` error strings, `10k` record/item caps in `addDir`, `addFile`, `checkDirectory`, `64 MiB` single-file / `256 MiB` total unpacked caps in `importEntries`, and `1 GiB` upload/export size caps remain)
- **Applied Fix:** [patch-export-limits.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-export-limits.py) dynamically parses 64-bit `EM_X86_64` ELF `.gopclntab` function boundaries and validates x86-64 `cmp`/`mov` encodings (including `[REX] B8..BF`), expands all `13` export & import item/size/directory caps (`addDir`, `addFile`, `readUploadAs`, `checkDirectory`, `importEntries`) up to `~2.14B`, stops/restarts `pnetlab-webd` atomically, and cleans aged unlocked `.lock.flock` / `.orig` debris via `--clean`.

### Bug 4: Native Console Tab Naming, Fit View Centering, & Decoration Styles (`lab-shell.Dbu48uSd.js`)
- **Severity:** MEDIUM
- **Component:** `/opt/unetlab/html/themes/default/islands/js/lab-shell.Dbu48uSd.js`
- **8.4.6resolute1 Status:** **UNFIXED** (`lab-shell.Dbu48uSd.js` native console tab dispatcher, asymmetric Fit View centering + unmeasured off-screen refresh, and `customText` `border`/`box-shadow`/`box-sizing` stripping still require patching)
- **Applied Fix:**
  - [patch-console-names.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-console-names.py) patches `lab-shell.*.js` `Tv()` native telnet dispatcher so browser console tabs carry clean node/lab names across direct and proxied consoles.
  - [patch-canvas-fitview.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-canvas-fitview.py) patches `lab-shell.*.js` `bk()` to return clean symmetric padding (so `[ ]` Fit View centers the topology in the true canvas center even when `#pnq-sysmon` or `.svelte-flow__minimap` are visible) and patches `j_()` to preserve `.measured` dimensions across node refreshes when `onlyRenderVisibleElements=true`, bumping the `themes/*/index.html` cache-buster to `?v=azam-<sha8>`.
  - [patch-deco-styles.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-deco-styles.py) uses Rollup/Terser-agnostic regexes (`lab-shell.Dbu48uSd.js`) to preserve `border`, `box-shadow`, and `box-sizing` on `customText` SVG/HTML decorations.

### Bug 5: Multi-Node Cluster `rrsync` Lock Serialization & Post-Join Self-Heal
- **Severity:** HIGH
- **Component:** `/opt/unetlab/scripts/pnet-satellite-join`, `/usr/bin/rrsync`
- **8.4.6resolute1 Status:** **UNFIXED** (`pnet-satellite-join` still sets `RRSYNC = "/usr/bin/rrsync"`)
- **Applied Fix:**
  - [pnet-rrsync](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-rrsync) (`flock`-serialized wrapper wired into `pnet-satellite-join` and `/root/.ssh/authorized_keys`) prevents concurrent Master-to-Satellite sync lock collisions.
  - `apply-fixes.py` step 9 also hooks both `/usr/local/sbin/pnet-azam-selfheal --force` and `/usr/local/sbin/eve-pnet-selfheal` into `pnet-satellite-join` after `pnetlab-webd` restart so newly joined Satellites reconcile automatically.

### Bug 6: Port 443 Socket Collision & `trust_forwarded` Ingress Policy Reconciliation
- **Severity:** HIGH
- **Component:** `/lib/systemd/system/pnetlab-webd.socket`, `/etc/pnetlab/webd.conf`, `/etc/systemd/system/pnetlab-webd.socket.d/override.conf`
- **8.4.6resolute1 Status:** **UNFIXED** (`pnetlab-webd.socket` owns `:443/:80` with `#trust_forwarded = no`, colliding with Apache or `Azam/eve-pnet` `pnet-extd` reverse proxies unless reconciled)
- **Applied Fix:**
  - [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py) implements `_is_apache_reverse_proxy()`, `_is_pnet_extd_reverse_proxy()`, and `_reconcile_web_ingress()`:
    - When `apache2` proxies `:8024`/`:8029`, sets `pnetlab-webd.socket` to `127.0.0.1:8029` + `trust_forwarded = yes`.
    - When `Azam/eve-pnet` `pnet-extd` owns `:443/:80` (active service or `/etc/systemd/system/pnetlab-webd.socket.d/override.conf`), sets `trust_forwarded = yes` and preserves `pnet-extd` `:443/:80` ownership without reclaiming `pnetlab-webd.socket` (while preserving prior `ok=False` `--check` status).
    - On standalone Pure Go hosts, enforces `:443/:80` socket ownership and `trust_forwarded = no`.

### Bug 7: Auxiliary Packaging Gaps (`pnet_*.py` Library Modules Missing Shebangs & Direct `dpkg -i` `iourc` Safeguard)
- **Severity:** MEDIUM
- **Component:** `/opt/unetlab/scripts/pnet_*.py` (`0o644` library modules), `/opt/unetlab/addons/iol/bin/CiscoIOUKeygen3.py`, [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py)
- **8.4.6resolute1 Status:** **UNFIXED IN `.deb` PAYLOAD** (`pnet_bgpparse.py`, `pnet_enginedb.py`, `pnet_protodecode.py`, and `pnet_validation_transport.py` ship as `0o644` non-executable library modules without `#!/usr/bin/env python3`, and direct `.deb` `postinst` does not run `CiscoIOUKeygen3.py` if `/opt/unetlab/addons/iol/bin/iourc` is absent outside `install-pnetlab-8.4.6-resolute.sh` or `pnetlab-execd` `iolLicenseEnsure`)
- **Applied Fix:** `apply-fixes.py` injects `#!/usr/bin/env python3` into helper scripts missing a shebang and ensures `/opt/unetlab/addons/iol/bin/iourc` exists via `CiscoIOUKeygen3.py` when absent or missing `[license]`. (For the 3 **executable `0o755`** `prep_*.sh` scripts missing shebangs, see `Bug 43`.)

---

## 3. Host OS, Hypervisor, RAM & Cluster Runtime Hardening

### Bug 8: `pnetlab-execd` Hardcoded `cache=writeback` / Missing `cache=none` & Guest NIC/RAM Safeguards
- **Severity:** CRITICAL (`~6.8–7.6 GB` host RAM bloat per `nxosv9k` node + legacy NIC panics)
- **Components:** [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py)
- **8.4.6resolute1 Status:** **UNFIXED** (`pnetlab-execd` still passes `cache=writeback`, lacks `cache=none` `O_DIRECT`, and lacks `MALLOC_ARENA_MAX=2`)
- **Applied Fix:**
  - `pnet-qemu-wrapper` (`dpkg-divert`ed over `/usr/bin/qemu-system-{x86_64,i386}`): enforces `cache=none` on disk-backed filesystems (eliminating `~7.44 GiB` Linux page-cache double-buffering per `nxosv9k` switch), sets `MALLOC_ARENA_MAX=2`, clamps `nxosv9k` default `10240 -> 5120 MB`, blocks `aio=io_uring` on AHCI/SATA and `virtio-balloon` on unsupported guests, enforces `cache=writethrough` + `e1000` + `768 MB` high-NIC floor on `IOSv`/`IOSvL2`, strips headless `usb-tablet` `1,000 Hz` polling, enables `+invtsc` / `hpet=off` / `vhost=on` safely for verified appliances, and guards against `QEMU 10.x` deprecated flags (`-realtime`, `svm=on`, `-nodefconfig`).

### Bug 9: `ovfstartup.sh` Resetting `halt_poll_ns` & Cgroup v1 `release_agent`, `70-eve-*` Udev Rules, `host-tune` Ownership, & LVM `/dev/nbd*`
- **Severity:** HIGH (Boot errors, `pnetlab-host-tune` SHA-256 conflicts, KVM latency regression, host LVM scanning guest `qcow2` LVs)
- **Components:** [apply-optimizations.sh](file:///E:/pnet-8.4.6/Azam/Patches/apply-optimizations.sh), [transparent-hugepage.conf](file:///E:/pnet-8.4.6/Azam/Patches/system/transparent-hugepage.conf), [pnet-ksm-burst.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/pnet-ksm-burst.py), [pnet-post-ovfstartup.sh](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-post-ovfstartup.sh), [module-setup.sh](file:///E:/pnet-8.4.6/Azam/Patches/system/99pnetlabclean/module-setup.sh), [99-pnetlab-qemu.conf](file:///E:/pnet-8.4.6/Azam/Patches/system/99-pnetlab-qemu.conf), [setup-zram.sh](file:///E:/pnet-8.4.6/Azam/Patches/scripts/setup-zram.sh)
- **8.4.6resolute1 Status:** **UNFIXED** (`70-eve-*` udev rules, `ovfstartup.sh` `halt_poll_ns=10000` + unguarded `/sys/fs/cgroup/*/release_agent` writes, `THP=madvise` blocking KSM via 2 MB `AnonHugePages`, `30s` KSM idle-wake lag during bulk boots, and `pnet-host-tuning` `33554432`/`size=30%` remain in `8.4.6` `.deb`; static KSM + `use_zero_pages=1` and `vm.swappiness=10` ship upstream and are left untouched)
- **Applied Fix:**
  - Diverts `70-eve-*` udev rules, masks auxiliary `systemd-networkd*` units, keeps `80-ifupdown.rules` cleanly under `pnetlab-host-tune` SHA-256 ownership while stripping it inside initramfs only (`99pnetlabclean` dracut + `initramfs-tools` hook), and creates system group `netdev`.
  - Sets `/etc/sysctl.d/zz-pnetlab-qemu.conf` (`fs.inotify.max_user_watches=1048576`, `gc_thresh3=8192`, `vfs_cache_pressure=50`, leaving `8.4.6`'s `vm.swappiness=10` intact), `/etc/tmpfiles.d/transparent-hugepage.conf` + `pnetlab-perf.service.d/99-thp-never.conf` (`THP=never` + `defrag=never` for KSM cross-VM merging), `pnet-ksm-burst` (`PathChanged=/run/pnetlab/ksm-burst/trigger`, temporarily accelerating KSM to `10000/10ms` for `75s` after QEMU starts then restoring `2000/20ms`), `05-pnetlab-coredump.conf` (`fs.suid_dumpable=0`) + Apport masking, `ExecStartPost` `pnet-post-ovfstartup.sh` (`halt_poll_ns=0`), cgroup v2 guards in `ovfstartup.sh`, `ZRAM` (`50%` RAM, `zstd`), Docker `local` log driver + `overlay2`, LVM `global_filter = [ "r|^/dev/nbd.*|" ]`, and `pnet-host-tuning` `<=32 GiB` (`16777216`, `size=25%`) tmpfs allowance.

### Bug 10: IOSv `no shutdown` Config Preservation, `iol-cmd.py`, & Satellite Orphan Cleanup
- **Severity:** HIGH
- **Components:** [iol-cmd.py](file:///E:/pnet-8.4.6/Azam/Patches/overlays/iol-cmd.py), [vios_config_normalizer.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/vios_config_normalizer.py), `Azam/Patches/overlays/config_{vios,viosl2,asav}.py`, `createdosdisk*.sh`, [pnet-sat-orphan-cleanup.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/pnet-sat-orphan-cleanup.py)
- **8.4.6resolute1 Status:** **PARTIAL (`config_asav.py` Day-0 two-boot ISO added upstream / `no shutdown` & `EOF` spin guards still needed)** — All 7 `config_*.py` overlays (`config_{vios,viosl2,asav,vtedge,c8000vcm,csr1000v,cat9kv}.py`) are rebased onto `8.4.6resolute1`, preserving upstream Multi-Config Sets (`RUNNING_FILE`/`get_running` in `config_vtedge.py`), `config_asav.py` Day-0 ISO boot, and `config_cat9kv.py` `boot_deadline=900`/`apply_saved`, while `apply-fixes.py` Step 10 hardens **all remaining `config_*.py` & `wrconf_*.py` scripts** (`while ... == -1`, `while ... in (-1, ...)`, and `TIMEOUT`-only loops) against 100% CPU `pexpect.EOF` spins (`pnet-azam-selfheal` tracks `config_*.py` and `wrconf_*.py` in `cfgscripts_sig`).
- **Applied Fix:**
  - Normalizes un-shut configured IOSv interfaces (`no shutdown`) safely across `createdosdisk*.sh` and `config_vios*.py`, guards all `config_*.py` and `wrconf_*.py` scripts against `pexpect.EOF` 100% CPU spin loops, and hardens `iol-cmd.py` Telnet IAC + pagination handling.
  - Runs `pnet-sat-orphan-cleanup.timer` every `2m` (`120s` grace) on Master (`--master-safe`) & Satellite hosts to sweep stale `vunl*` / `vxp*` / empty `vnet*` / `dead` containers while preserving saved node configs.

---

## 4. Appliance Template, Engine Lifecycle & UI Bugs

### Bug 11: Cisco ISE (`ise-3.5.0`) VirtIO Initramfs Boot Stall, `qemu64` CPU Fallback, & `ise.yml` Template Defaults
- **Severity:** CRITICAL (ISE `3.5.0` hangs indefinitely during boot in `if=virtio` QEMU guests and launches without `-cpu host`)
- **Components:** [fix-ise-virtio.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/fix-ise-virtio.py), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py)
- **8.4.6resolute1 & Image Status:** **UNFIXED**
  1. `Cisco-vISE-300-3.5.0.527.qcow2` (`/opt/unetlab/addons/qemu/ise-3.5.0/virtioa.qcow2`) ships with RHEL 8.10 `initramfs` built in VMware host-only mode (`ata_piix`, `vmw_pvscsi`, `nvme`) — omitting `virtio_blk.ko.xz` and `virtio_scsi.ko.xz` even though `virtio_blk`, `virtio_scsi`, `virtio_net`, and `virtio_balloon` exist in `/lib/modules/...`, stalling PNETLab `if=virtio` boots indefinitely at Plymouth.
  2. Upstream `/opt/unetlab/html/templates/{intel,amd}/ise.yml` still defaults to `console: telnet`, `cpulimit: 0`, `cpu: 4`, `shutdown: 1`, `qemu_nic: virtio-net-pci`, `ram: 8192`, and `-machine type=pc,accel=kvm -smbios type=1,product=KVM -nographic -no-user-config` — missing `-cpu host`, `+invtsc`, `virtio-balloon-pci`, and `ram: 16384`.
- **Applied Fix:**
  - `fix-ise-virtio.py` (`/usr/local/bin/pnet-fix-ise-virtio.py`, invoked in `apply-optimizations.sh`, `pnet-lab-sanitizer.service` `ExecStartPre`, and **immediately on-demand by `pnet-qemu-wrapper` Pass 3.6 whenever a freshly uploaded `ise-*` backing disk lacks `.pnet-virtio-initrd`**) scans `ise-*/virtioa.qcow2` using a `(size, mtime_ns)` `.pnet-virtio-initrd` stamp + open-handle/`mtime` safety guards, and automatically rebuilds `initramfs` via `dracut --force --no-hostonly --add-drivers "virtio_blk virtio_scsi virtio_net virtio_balloon"` (boot verified in `24.2s` to Cisco ISE `3.5.0.527` `setup` / `login:`, `1.2s` clean ACPI shutdown).
  - `optimize-templates.py` updates `intel/ise.yml` & `amd/ise.yml` to `console: telnet`, `ram: 16384`, `qemu_nic: virtio-net-pci`, drops stale display flags, and sets `-vga none -nographic -cpu host,+invtsc,migratable=no -device virtio-balloon-pci`.
  - `pnet-qemu-wrapper` injects `-cpu host,+invtsc,migratable=no` at runtime whenever `IS_ISE=1` lacks `-cpu` on x86 KVM, and `sanitize-labs.py` (`SANITIZER_VERSION >= 4`) heals unset/legacy `ise` node `qemu_nic` values to `virtio-net-pci`.

### Bug 12: SD-WAN Appliance Resource Bloat, `qemu64` CPU Fallback, `e1000`/`vmxnet3` NICs, & Config Script Defects
- **Severity:** HIGH (`catmanager` `10 vCPU` & missing `-cpu host`, `catcontrol`/`catvalid`/`silveredge`/`silverorch` running on `qemu64` without AES-NI, `vmxnet3`/`e1000` bypassing `vhost-net`, and `config_vtedge.py` `NameError`/`EOF` spin/config truncation bugs)
- **Components:** [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py), [config_vtedge.py](file:///E:/pnet-8.4.6/Azam/Patches/overlays/config_vtedge.py), [config_c8000vcm.py](file:///E:/pnet-8.4.6/Azam/Patches/overlays/config_c8000vcm.py), [config_csr1000v.py](file:///E:/pnet-8.4.6/Azam/Patches/overlays/config_csr1000v.py)
- **8.4.6resolute1 Status:** **PARTIAL (`catmanager.yml` sets `ram: 24576`/`cpulimit: 0` upstream, still defaults `cpu: 10` without `-cpu host`; `config_*.py` & remaining templates unfixed)**
- **Applied Fix:**
  - `optimize-templates.py` tunes `catmanager` (`24576 MB` / `4 vCPU` to stay above the `<16.0 GiB` Neo4j Metaspace OOM tier), `catcontrol` (`2048 MB`), `catc1k` (`4096 MB`), `veloorch` (`8192 MB` / `2 vCPU`), `velogw` & `128T` (`4096 MB` / `2 vCPU`), converts all headless templates from `-vga std`/`-usbdevice tablet` to `-vga none -nographic`, deduplicates `-cpu`, injects `-cpu host,+invtsc,migratable=no` + `-device virtio-balloon-pci`, strips stale `qemu_version`, and upgrades `vtedge`/`catvedge`/`128T` (`e1000`) and `c8000v*`/`catc*`/`csr8000v`/`csr1000vng`/`isrv` (`vmxnet3`) to `virtio-net-pci`.
  - `pnet-qemu-wrapper` & `sanitize-labs.py` (`SANITIZER_VERSION >= 5`) enforce runtime `-cpu host,+invtsc,migratable=no`, `free-page-reporting=on,deflate-on-oom=on`, `virtio-net-pci` + `vhost=on`, and `catmanager` `[16384..32768] -> 24576 MB` (`vtmgmt`/`viptela-vmanage` `>16384 -> 16384 MB`) clamp (`PNET_KEEP_SDWAN_RAM=1` override).
  - Hardened `config_vtedge.py`, `config_c8000vcm.py`, and `config_csr1000v.py` overlays (rebased onto `8.4.6` preserving `RUNNING_FILE`/`get_running`) resolve the `NameError`, `pexpect.EOF` loops, greedy regex truncation, and `commit`/`end` race.

### Bug 13: WLC (`c9800cl`/`vwlc`), Virtual AP (`cvap`/`cvapvw`), & WiFi Client Bloat + Sanitizer `.lock` Churn + `pnet0` `ebtables` Guard
- **Severity:** HIGH (`c9800cl` `8192 MB` / `4 vCPU` / `cpulimit=1` cgroup throttling, `vmxnet3` NICs, stale `qemu_version: 2.12.0`, & `config_cat9kv.py` Day-0 stall at `Enter your selection:`; `cvap`/`cvapvw` `2048 MB` and `cwificlient`/`wificlient` `3072 MB` missing `-cpu host` & `free-page-reporting=on`; `pnet-lab-sanitizer.path` re-firing every `~3s` on lab `.lock` activity with blocking `LOCK_EX`; missing `pnet0` `PNETLAB-GW-GUARD`)
- **Components:** [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [config_cat9kv.py](file:///E:/pnet-8.4.6/Azam/Patches/overlays/config_cat9kv.py), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py), [pnet-lab-sanitizer.path](file:///E:/pnet-8.4.6/Azam/Patches/services/pnet-lab-sanitizer.path), [pnet-lab-sanitizer.service](file:///E:/pnet-8.4.6/Azam/Patches/services/pnet-lab-sanitizer.service), [pnet-post-ovfstartup.sh](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-post-ovfstartup.sh), [pnet-ksm-burst.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/pnet-ksm-burst.py), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal), [WLC_AP_Before_After_RAM_Benchmark.md](file:///E:/pnet-8.4.6/Azam/Docs/WLC_AP_Before_After_RAM_Benchmark.md)
- **8.4.6resolute1 Status:** **PARTIAL (`config_cat9kv.py` updated upstream with `boot_deadline=900`/`apply_saved`, template bloat & `c9800cl` serial push still needed)**
- **Applied Fix:**
  - `optimize-templates.py` tunes `c9800cl` (`4096 MB` / `2 vCPU` / `cpulimit: 0` / `virtio-net-pci`), `cvap` & `cvapvw` (`1536 MB` / `1 vCPU`, keeping `cvapvw` on `e1000`), `cwificlient` & `wificlient` (`2048 MB` / `1 vCPU`, keeping `vnc` + tablet/VGA), and injects `-cpu host,+invtsc,migratable=no` + strips stale `qemu_version` across `c9800cl`, `vwlc`, `cvap`, `cvapvw`, `cwificlient`, `wificlient`, `wifiap`, `wifista`.
  - Hardened `config_cat9kv.py` overlay handles `[0] ... Enter your selection:`, keeps `cat9kv` `config.iso` Day-0 copy when present, and pushes `c9800cl` `startup-config` cleanly via `conf t` + `write memory` + NVRAM hostname verification (tracked via `CC9KV_SHA` in `pnet-azam-selfheal`).
  - `pnet-qemu-wrapper` adds `IS_WLC_OR_AP` / `IS_C9800CL` / `IS_CVAP` / `IS_WIFICLIENT` runtime `-m` clamps (`PNET_KEEP_WLC_RAM=1` override), `c9800cl` `vmxnet3 -> virtio-net-pci`, `cvapvw` `SKIP_VIRTIO_NET=1`, `-cpu host,+invtsc,migratable=no`, and `virtio-balloon-pci` `free-page-reporting=on,deflate-on-oom=on`.
  - `sanitize-labs.py` (`SANITIZER_VERSION >= 8`) applies matching `.unl` upgrades, unthrottles `c9800cl` (`cpulimit="0"`), defers `.lock.flock` acquisition until a rewrite is needed, and uses bounded non-blocking `LOCK_EX | LOCK_NB` (`_LabBusyError`), while `pnet-lab-sanitizer.service` debounces via `ExecStartPost=/bin/sleep 15`, `pnet-post-ovfstartup.sh` installs `ebtables PNETLAB-GW-GUARD` (dynamic default gateway `$GW_IP` via `ip -4 route show default` + UDP/67), and `pnet-azam-selfheal` tracks `WLC_WIFI_YML_SHA`.
  - Live verified in [WLC_AP_Before_After_RAM_Benchmark.md](file:///E:/pnet-8.4.6/Azam/Docs/WLC_AP_Before_After_RAM_Benchmark.md): `-3,584 MiB` (`-3.50 GiB`) allocated `-m` & `-1,022.7 MiB` direct RSS across 8 wireless nodes, `-8 vCPU`, `R9-Master` load `11.61 -> 6.07` (`-47.7%`), `+2,327.2 MiB` KSM sharing, and `0` `webd` lock errors.

### Bug 14: `pnetlab-execd` Builds Empty `config.iso` for `cvap` & Missing `WLC_DHCP_OPT43` Option
- **Severity:** CRITICAL (Virtual AP PNetLab settings `WLC_IP`, `CAPWAP_VER`, `AP_TYPE`, `RADIO_BASE_MAC`, and `AP_SERIAL` are silently dropped on boot, breaking FlexConnect Option 43 discovery)
- **Components:** `/usr/sbin/pnetlab-execd` (`vapPrepare` / `cidataPrepare`), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:**
  - `pnet-qemu-wrapper` (Pass 3.5) inspects `$PWD/config.iso` whenever `$PWD/apvirtual.env` exists; if `apvirtual.env` is absent from `config.iso`, it appends `WLC_DHCP_OPT43=1` (when unset) and atomically rebuilds `config.iso` with `genisoimage -quiet -volid cidata -joliet -rock`.

### Bug 15: `POST /api/labs/session/nodes/edit` Overwrites `.unl` XML `cluster_host` to `"0"` & Leaves Stale Master Dirs
- **Severity:** HIGH (Editing node attributes resets `cluster_host="2"` back to `"0"` in `.unl` XML while SQLite `cluster_placements` still holds `2`, risking Master OOM if exported/re-imported; migrated nodes also leave stale `/opt/unetlab/tmp/<lid>/<nid>` dirs on Master)
- **Components:** `/usr/sbin/pnetlab-webd` (`nodesedit.WriteDevice` / `EditNode`), [proxy.go](file:///E:/pnet-8.4.6/Azam/eve-pnet/go/internal/proxy/proxy.go) (`OnNodeEditSync`), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py) (`SANITIZER_VERSION >= 14`)
- **8.4.6resolute1 Status:** **UNFIXED UPSTREAM / FIXED AT PROXY & SANITIZER LAYER**
- **Applied Fix:**
  - When `pnet-extd` fronts `pnetlab-webd`, [proxy.go](file:///E:/pnet-8.4.6/Azam/eve-pnet/go/internal/proxy/proxy.go) (`OnNodeEditSync`) intercepts `POST /api/labs/session/nodes/edit` and `/api/labs/session/cluster/*` and **synchronously** runs `pnet-sanitize-labs.py` before returning the HTTP 200 response to the browser (zero drift window).
  - `sanitize-labs.py` (`SANITIZER_VERSION >= 14`, `_get_db_placements()` + `_cleanup_stale_master_placement_dirs()`) queries `/var/lib/pnetlab/db/pnetlab.db` in read-only mode (`mode=ro`, `timeout=1.0`), restores drifted `cluster_host` attributes in active `.unl` files, and removes unheld stopped `/opt/unetlab/tmp/<lab_session>/<node_session>` Master workspace dirs belonging to Satellite-placed nodes.

### Bug 16: `Timed out acquiring lock: unetlab/labs/1.lock` Under Concurrent Cluster Actions & Overlay Drift Tracking
- **Severity:** HIGH / MEDIUM (5 stacked lock-timeout banners observed in live UI during concurrent Satellite operations & polling; `config_cat9kv.py` / `config_asav.py` overlays lacked drift checks in `apply-fixes.py`)
- **Components:** `/usr/sbin/pnetlab-webd` (`unl.LockFileCtx`, `api/labread`, `api/session`), [proxy.go](file:///E:/pnet-8.4.6/Azam/eve-pnet/go/internal/proxy/proxy.go), [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py)
- **8.4.6resolute1 Status:** **UNFIXED IN `pnetlab-webd` / MITIGATED AT PROXY & SANITIZER LAYER** (`unl.LockFileCtx` retains `.lock.flock` across remote Satellite HTTP RPCs)
- **Applied Fix:**
  - [proxy.go](file:///E:/pnet-8.4.6/Azam/eve-pnet/go/internal/proxy/proxy.go) applies in-flight `GET` `singleflight` coalescing on polling endpoints (`linkstats`, `placements`, `wifi`, `annotations`, `nodes`, `networks`, `links`) plus 64-shard per-session mutex serialization on mutating `/api/labs/session/*` writes so overlapping UI bursts cannot exhaust `webd`'s 25s lock wait.
  - `sanitize-labs.py` uses non-blocking `LOCK_EX | LOCK_NB` with 15s debounce; upstream Go refactor specification recorded in §5.2.
  - Automated overlay parity enforcement (`config_cat9kv.py`, `config_asav.py`, `config_vios*.py`, `config_vtedge.py`, `config_c8000vcm.py`, `config_csr1000v.py`, all rebased onto `8.4.6`) runs in `apply-fixes.py` (`_apply_host_app_hardening`).

### Bug 17: Windows Guests Omitting KVM Hyper-V Enlightenments (~32% Idle CPU Burn) & Unoptimized Templates
- **Severity:** HIGH (`Corp-PC1` and `Corp-PC2` without per-node `hv_*` options ran with only `-cpu host,+fsgsbase,+invtsc,migratable=no`, pinning `31.4%`–`31.9%` host CPU at idle due to Windows HAL PM-timer/APIC VM-exits; `win10.yml` / `win11.yml` / `winserver.yml` lack `hv_*` enlightenments and `win`/`win10` default to `cpu: 4`/`ram: 4096` and legacy `qemu_version: 4.1.0`)
- **Components:** [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **8.4.6resolute1 Status:** **UNFIXED** (Verified in `8.4.6`: `amd/win.yml` (`cpu: 2`, `ram: 4096`), `{intel,amd}/win10.yml` (`cpu: 4`, `ram: 4096`), `{intel,amd}/win11.yml` (`amd/win11.yml` uses `-cpu Skylake-Server,-waitpkg,-hle,-rtm,-mpx`), and `{intel,amd}/winserver.yml` lack `hv_*`; `intel/win.yml` ships `hv_time`/`hv_relaxed`, `cpu: 2`, `ram: 2048` and also retains `qemu_version: 4.1.0` alongside `intel/win10.yml` and `intel/winserver.yml`)
- **Applied Fix:**
  - `pnet-qemu-wrapper` `_transform_cpu()` automatically appends `hv_relaxed,hv_spinlocks=0x1fff,hv_vapic,hv_time,hv_vpindex,hv_synic,hv_stimer` whenever `IS_WINDOWS=1` runs on x86 KVM with `-cpu host*` or `-cpu max*` without existing `hv_time`/`hv_relaxed`.
  - `optimize-templates.py` adds `win`, `win10`, and `win11` to `_GRAPHICAL_TUNE_TEMPLATES`, injects Hyper-V enlightenments across all Windows templates (`win`/`win10`/`win11`/`winserver`), strips legacy `4.1.0` QEMU pins, and sets `win`/`win10` defaults to `cpu: 2`, `ram: 2048`.
  - `sanitize-labs.py` (`SANITIZER_VERSION >= 10`) resolves omitted `console=""` attributes from template YAML defaults (`_get_template_console()`) instead of defaulting to `"telnet"`, preventing Windows/graphical nodes from being rewritten to `-vga none -nographic`.

### Bug 18: `pnetlab-execd` `DockerExec` Runs `/node_shell.sh` Chmod Without `--user 0` on Non-Root Containers
- **Severity:** HIGH (Containers defaulting to a non-root user, e.g., `splunk:9.4` with `User=ansible`, fail `docker exec chmod +x /node_shell.sh`: `Operation not permitted`, `rc=1`)
- **Components:** `/usr/sbin/pnetlab-execd` (`chmod_node_shell` at `0x44a516`), [pnet-docker-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-docker-wrapper), [apply-optimizations.sh](file:///E:/pnet-8.4.6/Azam/Patches/apply-optimizations.sh)
- **8.4.6resolute1 Status:** **UNFIXED IN `pnetlab-execd` / FIXED AT RUNTIME BY `pnet-docker-wrapper`**
- **Applied Fix:** [pnet-docker-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-docker-wrapper) (`dpkg-divert`ed over `/usr/bin/docker` -> `/usr/bin/docker.real`) intercepts `docker exec` invocations running `chmod` on `/node_shell.sh` without an explicit `-u`/`--user` flag and automatically injects `-u 0` so non-root containers initialize cleanly; upstream `pnetlab-execd` remediation remains tracked in §5.2.

### Bug 19: `dockerFamily.Start` (`eth0` Bridge Collision, `mtu: 9000` & Minimal-Container `ip` Dependency) + `device/docker.yml` Defaults
- **Severity:** HIGH (Containers attached on `docker` `bridge` network fail `guestNameFree`/`netns_move guest="eth0"`: `RTNETLINK answers: File exists`, `rc=254`; minimal images like `splunk:9.4` lack `iproute2`; `device/docker.yml` defaults `mtu: 9000` and `console_2nd: rdp`)
- **Components:** `/usr/sbin/pnetlab-execd`, [pnet-nsenter-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-nsenter-wrapper), [pnet-docker-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-docker-wrapper), `/opt/unetlab/html/templates/device/docker.yml`, [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py)
- **8.4.6resolute1 Status:** **UNFIXED IN `pnetlab-execd` / FIXED AT RUNTIME BY WRAPPERS & TEMPLATE HARDENING**
- **Applied Fix:**
  - [pnet-nsenter-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-nsenter-wrapper) (`dpkg-divert` `/usr/bin/nsenter -> /usr/bin/nsenter.real`) brings UP `eth0` down before `guestNameFree`'s `ip link set dev eth0 name mgmt*` rename (restoring `UP` on the renamed interface cleanly without `EBUSY`/`File exists`), and strips `-m`/`--mount` when executing `ip` inside minimal containers lacking `/sbin/ip` so host `/usr/sbin/ip` configures the container netns directly.
  - [pnet-docker-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-docker-wrapper) falls back to host `nsenter -t <pid> -n` if non-interactive `docker exec <cid> ip ...` exits `126/127` in minimal containers, and `optimize-templates.py` hardens `device/docker.yml` defaults to **`mtu: 1500`** and **`console_2nd: telnet`**.

### Bug 20: `pnetlab-execd` Lacks `nodeKillOrphanIol` Parity (`iol_wrapper` / `i86bi_*` Orphan Leaks on Master)
- **Severity:** HIGH (`pnetlab-execd` provides `nodeKillOrphanQemu` only; abnormal stops or `factory/create` teardowns leave stray `iol_wrapper` / `i86bi_*` processes and unheld `vunl*` TAPs on Master)
- **Components:** `/usr/sbin/pnetlab-execd`, [proxy.go](file:///E:/pnet-8.4.6/Azam/eve-pnet/go/internal/proxy/proxy.go) (`OnLabTeardown`), [pnet-sat-orphan-cleanup.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/pnet-sat-orphan-cleanup.py), [pnet-sat-orphan-cleanup.service](file:///E:/pnet-8.4.6/Azam/Patches/services/pnet-sat-orphan-cleanup.service), [apply-optimizations.sh](file:///E:/pnet-8.4.6/Azam/Patches/apply-optimizations.sh)
- **Applied Fix:**
  - Extended `pnet-sat-orphan-cleanup.py` with `--master-safe` mode (fail-closed read-only SQLite query against `/var/lib/pnetlab/db/pnetlab.db?mode=ro` checking `node_sessions.node_session_running != 0`): only reaps IOL processes (`iol_wrapper`/`i86bi_*`) whose `(lab_session, node_session)` has stopped/vanished and unheld `DOWN` `vunl*` TAPs.
  - [proxy.go](file:///E:/pnet-8.4.6/Azam/eve-pnet/go/internal/proxy/proxy.go) triggers `pnet-sat-orphan-cleanup.py --master-safe --immediate` immediately on `2xx` teardown (`nodes/{stop,wipe,delete}`, `factory/create`), backed by a `2m` `pnet-sat-orphan-cleanup.timer` sweep (`>=120s` two-sweep confirmation) on both Master and Satellite roles cleanly.

### Bug 21: `pnetlab-webd` `session.LockFile` 25s Contention & Stale `*.lock.flock` Debris
- **Severity:** HIGH (Exclusive per-lab `.lock.flock` acquisition across blocking calls causes 25s HTTP 400 timeouts on `linkstats`/`placements`/`wifi`/`annotations`/`nodes/start` and accumulates zero-byte `*.lock.flock` debris)
- **Components:** `/usr/sbin/pnetlab-webd` (`session.LockFile`), [proxy.go](file:///E:/pnet-8.4.6/Azam/eve-pnet/go/internal/proxy/proxy.go), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py)
- **Applied Fix:** [proxy.go](file:///E:/pnet-8.4.6/Azam/eve-pnet/go/internal/proxy/proxy.go) eliminates concurrent polling & mutating lock contention via `singleflight` GET coalescing and 64-shard per-session POST serialization; `sanitize-labs.py` (`SANITIZER_VERSION >= 14`) removes aged unlocked zero-byte `*.lock.flock` debris (`>300s`).

### Bug 22: `pnetlab-webd` SQLite `store.Open` `SetMaxOpenConns(8)` (`"sqlite3: database is locked"`)
- **Severity:** HIGH (`store.Open` at `0x4142b6` passes `8` to `SetMaxOpenConns` alongside WAL + `busy_timeout(5000)`, triggering `webauth: session renew failed for "admin": sqlite3: database is locked` under concurrent writer bursts)
- **Components:** `/usr/sbin/pnetlab-webd` (`store.Open`), [patch-webd-sqlite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-webd-sqlite.py)
- **8.4.6resolute1 Status:** **UNFIXED UPSTREAM / BINARY-PATCHED BY `patch-webd-sqlite.py`**
- **Applied Fix:** [patch-webd-sqlite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/patch-webd-sqlite.py) parses x86-64 `.gopclntab` function boundaries for `pnetlab/go/internal/store.Open`, validates the single `call database/sql.(*DB).SetMaxOpenConns` call site, and atomically patches `mov $8, %ebx` -> `mov $1, %ebx` (`0x4142b7`), enforcing single-writer SQLite WAL pool serialization without rebuilding `pnetlab-webd`.

### Bug 23: Cat9Kv Doppler XML `<port_count>` Mismatch (All 6 Scripts), `cat9kv.yml` Resource Bloat, & Missing `shutdown: 1` (`cat9kv*`, `c9800cl`)
- **Severity:** HIGH (All 6 Cat9Kv scripts — `prep_cat9kv.sh` `<port_count>8`, `init_cat9kv.sh` `<port_count>8`, `prep_cat9kvuadp.sh` `<port_count>24`, `init_cat9kvuadp.sh` `<port_count>24`, `prep_cat9kvq200.sh` `<port_count>24`, and `init_cat9kvq200.sh` `<port_count>24` — disagree with `$(seq 1 25)`; base `cat9kv.yml` retains `cpulimit: 1`, `-vga std -usbdevice tablet`, no `shutdown: 1`, no `-cpu host`, and no `virtio-balloon-pci`; `cat9kvuadp`, `cat9kvq200`, `c9800cl` omit `shutdown: 1`)
- **Components:** `/opt/unetlab/config_scripts/{prep,init}_cat9k*.sh`, `/opt/unetlab/html/templates/{intel,amd}/{cat9kv,cat9kvuadp,cat9kvq200,c9800cl}.yml`, [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py), [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal)
- **8.4.6resolute1 Status:** **UNFIXED** (All 6 scripts and base `cat9kv.yml` bloat confirmed in `8.4.6`)
- **Applied Fix:**
  - `apply-fixes.py` (step 12) enforces `<port_count>25</port_count>` across **all 6** scripts (`prep_cat9kv.sh`, `init_cat9kv.sh`, `prep_cat9kvuadp.sh`, `init_cat9kvuadp.sh`, `prep_cat9kvq200.sh`, `init_cat9kvq200.sh`), verified by `test-suite.py` Test 26.
  - `optimize-templates.py`, `sanitize-labs.py`, and `pnet-azam-selfheal` now include base `cat9kv` alongside `cat9kvuadp`/`cat9kvq200`/`c9800cl`: enforcing `cpulimit: 0`, `shutdown: 1`, `-cpu host,+invtsc,migratable=no`, `virtio-balloon-pci` (`free-page-reporting=on,deflate-on-oom=on`), and stripping `-vga std -usbdevice tablet` / stale `qemu_version`.

### Bug 24: `vios` / `viosl2` Omit `qemu_nic: e1000`, `device/vios.yml` Defaults `first_nic: ''`, & `asav`/`vios*` Omit `shutdown: 1`
- **Severity:** HIGH (`intel/{vios,viosl2}.yml` omitted `qemu_nic` while `device/vios.yml` defaulted `first_nic: ''`, leaving room for mismatched NIC assignments; `vios`/`viosl2`/`asav` lacked `shutdown: 1`)
- **Components:** `/opt/unetlab/html/templates/{intel/{vios,viosl2,asav}.yml,device/vios.yml}`, [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:** `optimize-templates.py` explicitly sets `qemu_nic: e1000` + `shutdown: 1` on `vios.yml`/`viosl2.yml`, `shutdown: 1` on `asav.yml`, and sets `first_nic.value: e1000` in `device/vios.yml`.

### Bug 25: `ftd7.yml` `eth_name` Interface Mislabelling (`eth2` Mapped as `G0/2` Instead of `Gi0/0`)
- **Severity:** MEDIUM (`intel/ftd7.yml` still lists `['eth0/mgmt', 'Not in Use']` with `eth_format: G0/{0}`, labeling FTDv's `Gi0/0` data interface `eth2` as `G0/2` while shipping `8.4.6` native `cpu: 4` and `ram: 8192`)
- **Components:** `/opt/unetlab/html/templates/intel/ftd7.yml`, [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py)
- **8.4.6resolute1 Status:** **UNFIXED** (`eth_name` array still 2 entries in `8.4.6`)
- **Applied Fix:** `optimize-templates.py` (`_set_ftd7_eth_names()`) preserves upstream `8.4.6` `cpu: 4` / `ram: 8192` / `qemu_nic: virtio-net-pci` / `-cpu host` and adds explicit 8-entry PCI-accurate interface labels (`Mgmt0/0 (eth0)`, `Diagnostic0/0 (Unused)`, `Gi0/0 (Data1)` through `Gi0/5 (Data6)`).

### Bug 26: IOL L2 VLAN Persistence Loss (`vlan.dat` / `vtp mode transparent`) & Legacy `8.4.x` IOL NVRAM Script Regexes
- **Severity:** HIGH (`fix_iol_nvram.sh` and `recover_iol_nvram.sh` in `8.4.6` still only match legacy `/opt/unetlab/tmp/<pod>/<uuid>/<node_id>/nvram_*` paths and fail `8.4.x` numeric `/opt/unetlab/tmp/<session>/<node_session>/nvram_*`; IOL L2 switches defining VLANs without `vtp mode transparent` lose custom VLANs across wipe)
- **Components:** `/opt/unetlab/scripts/fix_iol_nvram.sh`, `/opt/unetlab/scripts/recover_iol_nvram.sh`, [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:**
  - `apply-fixes.py` (step 13) updates `fix_iol_nvram.sh` and `recover_iol_nvram.sh` to handle both `8.4.x` numeric `/opt/unetlab/tmp/<session>/<node_session>/nvram_NNNNN` and legacy UUID paths cleanly.
  - `sanitize-labs.py` (`SANITIZER_VERSION >= 11`, `ensure_iol_l2_vtp_transparent()`) injects `vtp mode transparent` automatically into IOL L2 startup configs that define custom VLANs (`vlan <id>`) without an explicit `vtp mode ...` directive.

### Bug 27: Cert Track Pending Appliances (`Splunk 9.4`, `Cat9Kv`, `ASAv`, `IOL L2`, `vIOSL2`, `NetDevOps`, `Linux`) & `splunk.yml` Manifest Lock
- **Severity:** HIGH (`splunk:9.4` failed `chmod_node_shell` (`Bug 18`), lacked `iproute2` (`Bug 19`), and modifying `intel/splunk.yml` invalidated `/opt/unetlab/scripts/docker-template-manifest.sha256` (`rc=80083`); `cat9k*` lacked `-cpu host` / `free-page-reporting=on` / `cpulimit: 0`; `linux.yml` lacked `+invtsc,migratable=no` / `free-page-reporting=on` / `ram: 2048`; `asav.yml` kept `-display none` / `-serial mon:stdio`; `viosl2.yml` retained `qemu_version: 2.4.0`; `iol.yml` & `netdevops.yml` over-reserved `ram: 1024` / `4096`)
- **Components:** [Dockerfile](file:///E:/pnet-8.4.6/Azam/Patches/docker/splunk-pnet/Dockerfile), [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [pnet-ksm-burst.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/pnet-ksm-burst.py), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py) (`SANITIZER_VERSION >= 12`)
- **Applied Fix & Live Benchmark Results:**
  - **`splunk:9.4` (Docker):** Upstream `8.4.6` `intel/splunk.yml` already calls `/opt/splunk/bin/splunk status 2>/dev/null` directly and is hashed in `docker-template-manifest.sha256`; `optimize-templates.py` leaves `splunk.yml` byte-identical, while the layered `splunk:9.4` image adds `iproute2` + `/sbin/ip`, `/node_shell.sh` (`0755`), `USER root` (so `chmod_node_shell` succeeds `rc=0`), `/opt/splunk/bin/splunk` `status` privilege-drop wrapper, and `/sbin/pnet-entrypoint.sh` (`exec sudo -E -H -u ansible /sbin/entrypoint.sh "$@"`).
  - **Catalyst 9000v (`cat9kv`, `cat9kvuadp`, `cat9kvq200`), `asav`, `iol`, `viosl2`, `netdevops`, `linux`:** Preserved `18432 MB` safety floor on `cat9k*`, injected `-cpu host,+invtsc,migratable=no`, set `cpulimit: 0` + `shutdown: 1` + `free-page-reporting=on,deflate-on-oom=on`, stripped `-display none`/`-serial mon:stdio` on `asav`, lowered `iol` (`512 MB`), `netdevops` (`2048 MB`), and `linux` (`2048 MB`).

### Bug 28: Virtual-Switch `virtio-net-pci` TX Checksum Corruption (`Cat9Kv`/`IOL`) & `winserver-S2012-R2-x64-adcs` `e1000` Driver Guard
- **Severity:** CRITICAL (QEMU appliances using `virtio-net-pci` with default `VIRTIO_NET_F_CSUM` offload emitted partial TCP checksums `0x8462` across `Cat9Kv`/`IOL`, dropping TCP handshakes — `8.4.6` `pnetlab-execd` only sets `-global virtio-net-pci.guest_csum=off` guest RX flags, omitting per-device TX `csum=off,gso=off`; `winserver-S2012-R2-x64-adcs` lacked a bound `NetKVM` virtio NIC driver)
- **Components:** [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [sanitize-labs.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/sanitize-labs.py) (`SANITIZER_VERSION >= 13`), [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **Applied Fix:** `_maybe_rewrite_nic()` in `pnet-qemu-wrapper` appends `,csum=off,gso=off` to every emitted `virtio-net-pci` device (when `csum=` is absent), while `_classify_token_identity()` (`*winserver*` -> `SKIP_VIRTIO_NET=1`) and `sanitize-labs.py` (`VIOS_NIC_TEMPLATES = {"vios", "viosl2", "winserver"}`) heal `winserver` cleanly back to `e1000`.

### Bugs 29–34: Universal Native Panels, Observability Tools, ECMP Matching, & Validation Dual-Stack Fixes (Tests 31–36)
- **Severity:** HIGH / MEDIUM (Cross-theme UI clipping, ECMP parallel-link label mismatches, stripped VLAN/QinQ tags, IPv6/EOS/FRR parser blind spots, Light-theme contrast issues, and validation IPv6/Jumbo command blocks on `8.4.6`)
- **Components & Applied Fixes (`Azam/Patches/scripts/`):**
  - **Bug 29 — Network Watcher (`patch-network-watcher.py`, Test 31):** Responsive 2-row filter grid, ECMP `e0/0` <-> `Ethernet0/0` normalization (`/* AZAM-PATCH:NW-NORM */`), DSCP/byte telemetry in `pnetlab-linkwatchd.py`, and `pnetlab-network-watcher-enhancements.js`.
  - **Bug 30 — Protocol Inspector (`patch-protocol-inspector.py`, Test 32):** Toolbar clipping fix (`PI-BUG-01`), parallel/ECMP `data-netid` disambiguation (`PI-BUG-02/03`), kernel `PACKET_AUXDATA` VLAN tag recovery, and QinQ/dual-stack IPv6 decode (`PI-BUG-04`).
  - **Bug 31 — Topology Overlays (`patch-topology-overlays.py`, Test 33):** Generalized Rollup-safe `zi()` table normalizer for `8.4.6` `lab-shell.Dbu48uSd.js`, ECMP/EOS/FRR/IPv6 overlay parsing, and Light-theme readable SVG edges.
  - **Bug 32 — BGP Best-Path Waterfall (`patch-bgp-waterfall.py`, Test 34):** Dual-stack IPv6 prefixes/next-hops in `pnet_bgpparse.py`, EOS/FRR/Confederation support, `.bw-modal` z-index clearance, and search/export UX (`pnetlab-bgp-waterfall-enhancements.js`).
  - **Bug 33 — Rack View (`patch-rack-view.py`, Test 35):** `#pnq-rack-panel` z-index/drag-clamp (`RK-BUG-01`), Light/Solarized theme readability (`RK-BUG-02`), multi-vendor `pnet_racklayout.py` classify (`RK-BUG-03`), and per-lab `localStorage` isolation (`RK-BUG-04`).
  - **Bug 34 — Native Panels, Dual-Stack/Jumbo Validation & Captures (`patch-native-panels.py`, Test 36):** RoCE sibling toolbar, shared IPv4/IPv6 `ip()` helper + Jumbo MTU `ping` (`-s 0..9188` IPv4 / `-s 0..9168` IPv6) in `pnet_validation_transport.py`, and `captures-init.js` PCAP controls.

### Bug 35: Ubuntu 26.04 Python 3.12+ Invalid Escape `SyntaxWarning` in Upstream `config_ceos.py` & `config_junosvex.py`
- **Severity:** MEDIUM (Upstream `config_ceos.py` contains 3 unescaped `\$` / `\(` literals and `config_junosvex.py` contains 12 unescaped `\w` regex literals inside double-quoted strings, emitting noisy `SyntaxWarning` diagnostics on every Python 3.12+ execution on Ubuntu 26.04)
- **Components:** `/opt/unetlab/config_scripts/config_ceos.py`, `/opt/unetlab/config_scripts/config_junosvex.py`, [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py), [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:** `apply-fixes.py` (`_normalize_config_script_escapes()`, Step 10) token-safely normalizes invalid escape sequences in non-raw string literals of `config_ceos.py` and `config_junosvex.py` so every config script compiles cleanly under `python3 -W error::SyntaxWarning -m py_compile` (enforced by `test-suite.py` `test_opt18_vios_noshut_and_config_scripts`).

### Bug 36: `xrdvr.yml` & `pnetlab-execd` Emit Abstract `-device virtio-balloon` on x86_64 Without `-pci`
- **Severity:** HIGH (Upstream `/opt/unetlab/html/templates/{intel,amd}/xrdvr.yml` sets `qemu_options` with `-machine type=q35,accel=kvm... -device virtio-balloon`, and `/usr/sbin/pnetlab-execd` itself also contains a hardcoded `-device virtio-balloon` string; on x86_64, abstract `virtio-balloon` omits the `-pci` suffix and fails QEMU startup unless normalized to `virtio-balloon-pci`)
- **Components:** `/opt/unetlab/html/templates/{intel,amd}/xrdvr.yml`, [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal), [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:** `optimize-templates.py` (`_rewrite_qemu_options()`) normalizes `-device[= ](driver=)?virtio-balloon` -> `virtio-balloon-pci` across `{intel,amd}/xrdvr.yml` (verified zero YAML errors), `pnet-qemu-wrapper` `_rewrite_balloon()` rewrites abstract `(driver=)?virtio-balloon(,.*)?` -> `virtio-balloon-pci` when `IS_X86 -eq 1` (preventing broken launches from unoptimized `.unl` XML), and `pnet-azam-selfheal` tracks `xrdvr.yml` in `ise_yml_sig` alongside Test 1 & Test 28 regression coverage in `test-suite.py`.

### Bug 37: `i86bi_linux.yml` & `iol2.yml` (`type: iol`) Retain `ram: 1024` Over-Allocation *(New `8.4.6` Audit Finding)*
- **Severity:** LOW (`{intel,amd}/i86bi_linux.yml` and `{intel,amd}/iol2.yml` define `type: iol` with `ram: 1024`, doubling soft memory overhead vs `iol.yml` `ram: 512` across IOL topologies)
- **Components:** `/opt/unetlab/html/templates/{intel,amd}/{i86bi_linux,iol2}.yml`, [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal), [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:** `optimize-templates.py` (`optimize_misc_templates()`) includes both `i86bi_linux.yml` and `iol2.yml` alongside `iol.yml` (`ram: 1024 -> 512`), tracked in `pnet-azam-selfheal` `ise_yml_sig` and verified in `test-suite.py` Test 28.

### Bug 38: `amd/vjunosevo*.yml` Invalid `-machine type=pc,svm=on,accel=kvm` Property *(Round 2 `8.4.6` Audit Finding)*
- **Severity:** MEDIUM (Stock `amd/vjunosevo.yml` and `amd/vjunosevo23.yml` pass `svm=on` inside `-machine type=pc,svm=on,accel=kvm`; `svm=on` is not a valid QEMU `-machine` property and breaks launches unless stripped)
- **Components:** `/opt/unetlab/html/templates/amd/{vjunosevo,vjunosevo23}.yml`, [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [pnet-qemu-wrapper](file:///E:/pnet-8.4.6/Azam/Patches/overlays/pnet-qemu-wrapper), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal), [test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:** `pnet-qemu-wrapper` `translate_machine()` strips `svm=(on|off)` at runtime; `optimize-templates.py` (`_rewrite_qemu_options()`) now also strips `svm=(on|off)` directly from `-machine` across all templates (moving `-machine`/`-M` handling outside the headless-migrate guard), tracked in `pnet-azam-selfheal` (`ise_yml_sig` + `qemuwrap_hash`) and asserted in `test-suite.py` Test 28.

### Bug 39: `init_ceos.sh` Dead `tcp://127.0.0.1:4243` Endpoint & Legacy 3-Segment Docker Naming *(Round 4 `8.4.6` Audit Finding)*
- **Severity:** HIGH (`init_ceos.sh:35` connects to retired `tcp://127.0.0.1:4243` under `set -euo pipefail`, and `init_ceos.sh:29` builds legacy 3-segment container names instead of `8.4.x` `docker<node_session>`; `config_ceos.py` also builds legacy 3-segment names and ignores `-i docker_id` in `config_get`)
- **Components:** `/opt/unetlab/config_scripts/init_ceos.sh`, `/opt/unetlab/config_scripts/config_ceos.py`, [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:** `apply-fixes.py` Step 15b patches `init_ceos.sh` to use the local Docker Unix socket and detect `8.4.x` numeric 2-segment paths (`docker<node_session>`) with legacy 3-segment fallback, and Step 15i patches `config_ceos.py` for 2-segment `docker<node_session>` naming and `-i docker_id` forwarding in `config_get()` (tracked in `pnet-azam-selfheal` `cfgscripts_sig`).

### Bug 40: `prep_c8000vcm.sh` Appends `startup-config` After MIME Closing Boundary & Mutates It In Place *(Round 4 `8.4.6` Audit Finding)*
- **Severity:** HIGH (`prep_c8000vcm.sh:51-52` permanently indents `$1/startup-config` with `sed -i` and appends it *after* `--====================================--` via `\$e cat`, so cloud-init ignores user startup configs)
- **Components:** `/opt/unetlab/config_scripts/prep_c8000vcm.sh`, [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:** `apply-fixes.py` Step 15c rewrites `prep_c8000vcm.sh` with safe quoting, non-destructive indentation streaming to `ciscosdwan_cloud_init.cfg` (retaining upstream `sed -i` insertion of `username eveconfigscraper` when absent), and insertion **before** `--====================================--`.

### Bug 41: `prep_junosvex.sh` `cleanup_failed` Runs `rm -rfv /virtiob.qcow2` *(Round 4 `8.4.6` Audit Finding)*
- **Severity:** HIGH (`cleanup_failed()` runs `rm -rfv $1/virtiob.qcow2`, yet lines 22/27/32 call `cleanup_failed` with no arguments so `$1` expands empty to `/virtiob.qcow2`)
- **Components:** `/opt/unetlab/config_scripts/prep_junosvex.sh`, [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:** `apply-fixes.py` Step 15d replaces `prep_junosvex.sh` to bind `NODE_DIR` explicitly, guard `[ -n "$NODE_DIR" ]`, and quote all variables (`$STAGING`, `$MNTDIR`, `$LOOPDEV`, `$NODE_DIR`).

### Bug 42: `ovfstartup.sh` Relative `release_agent` Path, Boot Deletion of `Exports/*`, & `logrotate.d/unetlab` `rotate 0` *(Round 4 `8.4.6` Audit Finding)*
- **Severity:** HIGH (`opt/ovf/ovfstartup.sh:335` omits leading `/` on `sys/fs/cgroup/memory/release_agent`; line 144 deletes `/opt/unetlab/data/Exports/*` whenever `OVFSTARTUP_PURGE_LOGS=1` (default when `ovfstartup.conf` is absent); line 251 uses an unquoted `group_fwd_mask` glob; line 284 runs `rm` without `-f`; `/etc/logrotate.d/unetlab` deletes `/opt/unetlab/data/Exports/*.zip` weekly with `rotate 0` and no `su` directive)
- **Components:** `/opt/ovf/ovfstartup.sh`, `/etc/logrotate.d/unetlab`, [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:** `apply-fixes.py` Step 15e–f fixes the leading `/`, removes `/opt/unetlab/data/Exports/*` from boot cleanup, guards `group_fwd_mask`, adds `rm -f`, and hardens `/etc/logrotate.d/unetlab` with `su www-data www-data`, `notifempty`, `maxsize 500M`, `rotate 4`, and `nocompress` (both tracked in `pnet-azam-selfheal` `ovf_sig`).

### Bug 43: Executable (`0o755`) `prep_{cat9kvq200,cat9kvuadp,isrv}.sh` Missing Shebangs, `prep_xrd.sh`, `nicorder.sh`, `pnet-host-tuning`, & Systemd Ordering *(Round 4 `8.4.6` Audit Finding)*
- **Severity:** HIGH / MEDIUM (`prep_cat9kvq200.sh`, `prep_cat9kvuadp.sh`, and `prep_isrv.sh` ship `0o755` with no `#!` line; `prep_xrd.sh` duplicates `XR_FIRST_BOOT_CONFIG`; `nicorder.sh` performs unguarded indirect expansion; `pnet-host-tuning` `docker_load()` skips `*.tar.xz`; `pnetlab-netcfg-firstboot.service` orders after nonexistent `ovfstartup.service`; `pnet-token-janitor.service` skips `/dev/shm/pnet-http-tokens` when `/dev/shm/pnet-tokens` is absent; `pnetlab-go-docker` `postinst` aborts on valid non-object JSON in `/etc/docker/daemon.json`)
- **Components:** `/opt/unetlab/config_scripts/{prep_cat9kvq200,prep_cat9kvuadp,prep_isrv,prep_xrd}.sh`, `/opt/unetlab/scripts/{nicorder.sh,pnet-host-tuning}`, systemd drop-ins, [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py), [pnet-azam-selfheal](file:///E:/pnet-8.4.6/Azam/Patches/system/pnet-azam-selfheal)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:** `apply-fixes.py` Step 15a, 15g, and 15h prepend `#!/bin/bash`, deduplicate `XR_FIRST_BOOT_CONFIG`, guard `nicorder.sh`, add `*.tar.xz` to `pnet-host-tuning`, and install systemd drop-ins for `pnetlab-netcfg-firstboot.service` (`After=pnetlab-ovfstartup.service network.target`) and `pnet-token-janitor.service` (`ConditionPathExists=`). `apply-optimizations.sh` refuses overwriting malformed/non-object `/etc/docker/daemon.json`.

### Bug 44: Stock Template Syntax/Flag Defects (`osx.yml` `--machine`, `vsrx30/vsrxng` `pclmulqdq`, `cips.yml` Missing KVM, `device/vios.yml` `width: 6,`, `Router.png`, `macos*.yml`, `createjundisk.sh`) *(Round 4–5 `8.4.6` Audit Finding)*
- **Severity:** HIGH / MEDIUM (`{intel,amd}/osx.yml` use invalid `--machine`; `{intel,amd}/vsrx30.yml` and `amd/vsrxng.yml` omit `+` on `pclmulqdq`; `{intel,amd}/cips.yml` omit `accel=kvm`; `device/vios.yml` line 133 contains trailing comma `width: 6,`; 31 templates reference `Router.png` instead of lowercase `router.png`; `macos*.yml` use bare `readonly` in `-drive`; `createjundisk.sh` lacks `nbd` check, `partprobe` wait, and cleanup trap)
- **Components:** `/opt/unetlab/html/templates/{intel,amd}/{osx,vsrx30,cips,macos*}.yml`, `amd/vsrxng.yml`, `device/vios.yml`, 31 `Router.png` templates, `/opt/unetlab/scripts/createjundisk.sh`, [optimize-templates.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/optimize-templates.py), [apply-fixes.py](file:///E:/pnet-8.4.6/Azam/Patches/apply-fixes.py)
- **8.4.6resolute1 Status:** **UNFIXED**
- **Applied Fix:** `optimize-templates.py` normalizes `--machine` -> `-machine`, `pclmulqdq` -> `+pclmulqdq`, appends `,accel=kvm` on `cips.yml`, fixes `device/vios.yml` `width: 6,` -> `width: 6`, lowercases `Router.png` -> `router.png` (31 templates), and fixes `macos*.yml` `readonly` -> `readonly=on`; `apply-fixes.py` Step 15j hardens `createjundisk.sh` (`nbd` check, `partprobe`, `udevadm settle`, `EXIT` trap). *(Remaining low-severity stock items noted for upstream: duplicate keys in `device/{vpcs,vpcs-ng}.yml`, ASA5520 `-nodefconfig`/`accel=tcg` defaults in `device/{vios,qemu,timos*}.yml`, `pnet_info.sh`/`pnetlab-node-scope-migrate`/`opt/unetlab/version` stale refs, and `install-pnetlab-8.4.6-resolute.sh:1545` `postup` typo fixed in this repo + `SHA256SUMS`.)*

---

## 5. Verification Suite & Upstream Remediation Priorities

### 5.1 36-Point Verification Coverage ([test-suite.py](file:///E:/pnet-8.4.6/Azam/Patches/scripts/test-suite.py))
Validates QEMU wrapper & diversions, `vhost_net` + TAP queues, upstream `8.4.6` static KSM + `use_zero_pages=1` + `pnet-ksm-burst`, `pnet-sanitize-labs.py`, ARP neighbor scale, VFS/`8.4.6` `swappiness <= 10`, `guacd`, SQLite `www-data` WAL/SHM ownership, Docker `local`/`overlay2`, udev/initramfs cleanliness, `zz-pnetlab-qemu`/KVM/`THP=never`/masks/`host-tune`/dracut, Solution 1 self-healing + `webd`/UI checks, SSH/rrsync hygiene, LVM `/dev/nbd*` isolation, coredump/apport/`ovfstartup`, IOSv `no shutdown` + `config_*.py`/`wrconf_*.py` integrity + Python 3.12+ `SyntaxWarning` checks, `8.4.6` cluster UI + Master/Satellite orphan cleanup, Cisco ISE VirtIO initramfs + `ise/fmc7/ftd7` templates, SD-WAN optimizations, WLC/AP/WiFi optimizations + lock debounce, Test 21 (`cVAP` empty `config.iso` + `OPT43` self-heal, `cluster_host` DB↔XML sync & overlay parity), Test 22 (Windows KVM Hyper-V enlightenments & `win`/`win10`/`win11`/`winserver` template tuning), Test 23 (`pnet0` `ebtables PNETLAB-GW-GUARD`), Test 24 (`pnq-telemetryd` DB health), Test 25 (`config_*.py` overlay parity), Test 26 (`vios`/`ftd7`/`asav`/`cat9kv`/`cat9kvuadp`/`cat9kvq200`/`c9800cl`/`docker` templates, all 6 `cat9k` XML `<port_count>25</port_count>`, `8.4.x` IOL NVRAM), Test 27 (`sanitizer v11` IOL `vtp mode transparent` + stale `.lock.flock` GC + Master SQLite IOL reaper), Test 28 (`cat9k*`/`asav`/`viosl2`/`iol`/`i86bi_linux`/`xrdvr`/`netdevops`/`linux` templates & wrapper flags), Test 29 (`splunk:9.4` PNetLab image + untouched `splunk.yml` manifest SHA-256), Test 30 (`sanitizer v13` Cert Track XML polish, `winserver -> e1000` & idempotency), and **Tests 31–36 (`patch-network-watcher.py`, `patch-protocol-inspector.py`, `patch-topology-overlays.py`, `patch-bgp-waterfall.py`, `patch-rack-view.py`, & `patch-native-panels.py` + `pnet_validation_transport.py`)**. Companion suites cover `Azam/Customization` ([test-azam-skins.py](file:///E:/pnet-8.4.6/Azam/Customization/scripts/test-azam-skins.py)) and `Azam/eve-pnet` ([test-eve-pnet.py](file:///E:/pnet-8.4.6/Azam/eve-pnet/test-eve-pnet.py)), all runnable on live VMs via `sudo bash Azam/Patches/apply-fixes.sh --verify-all`.

### 5.2 Upstream Remediation Roadmap for Core Developers
1. **Auto-assign UUIDs on legacy `.unl` load (`Error 20003`)** instead of rejecting non-UUID `<lab id>`.
2. **Permit `.` and `&` in `pnetlab/go/internal/labname`** while keeping `HasDots`/`Clean` traversal jailing.
3. **Raise `0x2710` (10,000 items) / `0x40000000` (1 GiB) caps** in `api/labs.(*zipOut)` and `importEntries`.
4. **Add `cache=none` (`O_DIRECT`) on disk-backed QEMU drives + `MALLOC_ARENA_MAX=2` + `nxosv9k` `5120 MB` clamp + ISE `-cpu host` + KVM `hv_*` enlightenments** inside `pnetlab-execd` and templates.
5. **Fix `pnetlab-execd` `vapPrepare`/`cidataPrepare` (`config.iso`)** so `apvirtual.env` (with `WLC_DHCP_OPT43` option) is actually written inside the `cidata` ISO rather than leaving `config.iso` empty.
6. **Fix `pnetlab-webd` `nodesedit`, `unl.LockFileCtx`, & `store.Open` (`Bugs 15, 16, 21, 22`):** preserve XML `cluster_host` during `POST /api/labs/session/nodes/edit`, purge moved-node runtime dirs cleanly, set `SetMaxOpenConns(1)` on SQLite WAL pool, release `.lock.flock` before awaiting Satellite RPCs, and use shared read locks (`RLock`) for UI refreshes.
7. **Fix `pnetlab-execd` Docker & IOL Lifecycle (`Bugs 18, 19, 20`):** pass `--user 0` on `/node_shell.sh` `chmod`, skip `veth_attach`/`netns_move guest="eth0"` on Docker `bridge` network or missing `ip`, and implement `nodeKillOrphanIol`.
8. **Fix `.deb` Config Scripts, Templates, & Host Packaging Hygiene (`Bugs 7, 9, 23–26, 35–44`):** add `#!/bin/bash` to executable `prep_{cat9kvq200,cat9kvuadp,isrv}.sh`, escape Python 3.12+ regex literals in `config_ceos.py`/`config_junosvex.py`, fix `init_ceos.sh`/`config_ceos.py` Docker socket & 2-segment naming, fix `prep_c8000vcm.sh` MIME boundary & `prep_junosvex.sh` `cleanup_failed`, fix `ovfstartup.sh` leading `/` + `Exports/*` wipe & `logrotate.d/unetlab` `rotate 0`, run `CiscoIOUKeygen3.py` in `.deb` `postinst`, fix `<port_count>25</port_count>` in all 6 `cat9k*.sh` scripts, fix `8.4.x` `fix_iol_nvram.sh`/`recover_iol_nvram.sh`, modernize `ise.yml`/`cat9kv.yml`/`c9800cl.yml`/`xrdvr.yml`/`i86bi_linux.yml`/`iol2.yml`/`vjunosevo*.yml`/`osx.yml`/`vsrx30.yml`/`cips.yml`/`ftd7.yml`/`device/vios.yml`, remove hardcoded `-device virtio-balloon` from `pnetlab-execd`, remove `70-eve-*` udev rules, keep `halt_poll_ns=0`, fix `pnet-host-tuning` `<=32 GiB` tmpfs threshold & `*.tar.xz`, and fix `pnetlab-netcfg-firstboot.service` / `pnet-token-janitor.service` / `pnetlab-go-docker` `postinst` JSON check.
