# WLC & AP Optimization: Before vs. After RAM Utilization Benchmark

**Lab:** `Cisco-ISE-Production-Wireless.unl` (`/opt/unetlab/tmp/1`)  
**Hosts Measured:** `R9-Master` (`192.168.1.23`, `pnetlab`, 31,406 MiB RAM, AMD `svm`) & `Desktop-SAT` (`192.168.1.8`, `r9-sat2`, 62,834 MiB RAM) *(Note: `R7-SAT` `192.168.1.18` was powered off during rollout)*  
**Before Capture:** `2026-12-16T05:43:41Z` (pre-patch running state on `8.4.1resolute1`)  
**After Capture:** `2026-12-16T06:42:30Z` (`R9-Master`) / `2026-12-16T06:42:40Z` (`Desktop-SAT`) after `apply-fixes.sh --host-only --no-apt`, `20/20` historical test-suite verification, and restarting all 8 WLC/AP/WiFi nodes.  
**8.4.6resolute1 Applicability:** All WLC/cVAP/WiFi template clamps (`c9800cl`/`cvap`/`cwificlient`), `pnet-qemu-wrapper` flags, rebased `config_cat9kv.py` Day-0 serial push, and `sanitize-labs.py` v14 debounces carry forward identically onto `8.4.6resolute1` (covered by `Test 20` in `Azam/Patches/scripts/test-suite.py`; `Test 30` validates Cert Track `iol`/`cat9kvuadp`/`ise`/`winserver` sanitizer v14 polish & idempotency). Live VM execution via `sudo bash Azam/Patches/apply-fixes.sh --verify-all` remains the runtime verification gate for `8.4.6resolute1`.

---

## 1. Executive Summary (Target Wireless Nodes)

| Metric (8 Target Nodes: 3x `c9800cl`, 3x `cvap`, 2x `cwificlient`) | Before | After | Delta / Notes |
| --- | --- | --- | --- |
| **Allocated Guest `-m` (Session 1)** | `24,576 MiB` (`24.00 GiB`) | `20,992 MiB` (`20.50 GiB`) | **`-3,584 MiB` (`-3.50 GiB`, `-14.6%`)** *(new `c9800cl.yml` labs also save `-4,096 MiB` per WLC vs `8192 MiB` stock)* |
| **Direct Resident RSS (8 Wireless Nodes)** | `15,453.2 MiB` (`15.09 GiB`) | `14,430.5 MiB` (`14.09 GiB`) | **`-1,022.7 MiB` (`-1.00 GiB`, `-6.6%`)** |
| **Allocated vCPUs (8 Wireless Nodes)** | `19 vCPU` | `11 vCPU` | **`-8 vCPU` (`-42.1%`)** |
| **R9-Master Host Load Average (1m)** | `11.61` | `6.07` | **`-47.7%`** |
| **R9-Master KSM Shared Savings (`pages_sharing`)** | `589,472` (`~2,302.6 MiB`) | `1,185,235` (`~4,629.8 MiB`) | **`+2,327.2 MiB` (`+101.1%`)** |
| **Desktop-SAT Target AP RSS (`AP-1`, `AP-2`, `AP-Flex`)** | `1,307.4 MiB` | `1,122.4 MiB` | **`-185.0 MiB` (`-14.1%`)** |
| **`virtio-balloon-pci` `free-page-reporting=on`** | `0 / 8` nodes | **`8 / 8` nodes** | Active kernel free-page reclaim |
| **`-cpu host,+invtsc,migratable=no`** | `3 / 8` nodes | **`8 / 8` nodes** | Injected on `cvap` & `cwificlient` |
| **Host ZRAM / Swap Used** | `0 B` | `0 B` | Zero swap pressure |

---

## 2. Per-Node Before vs. After Breakdown

### `R9-Master` (`192.168.1.23`) — Target Wireless Nodes

| Node (`tmp/1/<id>`) | Template | Before Flags & CPU | Before RSS | After Flags & CPU | After RSS | Delta RSS |
| --- | --- | --- | --- | --- | --- | --- |
| `C9800-CL` (`6`) | `c9800cl` | `-m=4096`, `4 vCPU`, `vmxnet3`, `fpr=False`, `CPU=118.0%` | `3,965.2 MiB` | `-m=4096`, `2 vCPU`, `cpulimit=0`, `virtio-net-pci+vhost`, `fpr=True`, `CPU=67.3%` | `3,766.8 MiB` | **`-198.4 MiB`** |
| `C9800-CL-Standby` (`20`) | `c9800cl` | `-m=4096`, `4 vCPU`, `vmxnet3`, `fpr=False`, `CPU=126.0%` | `3,960.1 MiB` | `-m=4096`, `2 vCPU`, `cpulimit=0`, `virtio-net-pci+vhost`, `fpr=True`, `CPU=65.8%` | `3,769.9 MiB` | **`-190.2 MiB`** |
| `C9800-CL-Anchor` (`21`) | `c9800cl` | `-m=4096`, `4 vCPU`, `vmxnet3`, `fpr=False`, `CPU=128.0%` | `3,955.2 MiB` | `-m=4096`, `2 vCPU`, `cpulimit=0`, `virtio-net-pci+vhost`, `fpr=True`, `CPU=66.2%` | `3,765.0 MiB` | **`-190.2 MiB`** |
| `WiFi-PC1` (`17`) | `cwificlient` | `-m=3072`, `2 vCPU`, `cpu=NONE`, `fpr=False`, `CPU=15.3%` | `1,141.0 MiB` | `-m=2048`, `1 vCPU`, `+invtsc`, `fpr=True`, `CPU=3.1%` | `1,003.3 MiB` | **`-137.7 MiB`** |
| `WiFi-PC2` (`18`) | `cwificlient` | `-m=3072`, `2 vCPU`, `cpu=NONE`, `fpr=False`, `CPU=14.9%` | `1,124.3 MiB` | `-m=2048`, `1 vCPU`, `+invtsc`, `fpr=True`, `CPU=3.0%` | `1,003.1 MiB` | **`-121.2 MiB`** |
| **Subtotal (5 Wireless Nodes)** | — | `18,432 MiB` `-m`, `16 vCPU` | **`14,145.8 MiB`** | `16,384 MiB` `-m`, `8 vCPU` | **`13,308.1 MiB`** | **`-837.7 MiB`** |

### `Desktop-SAT` (`192.168.1.8`) — Target Access Point Nodes

| Node (`tmp/1/<id>`) | Template | Before Flags & CPU | Before RSS | After Flags & CPU | After RSS | Delta RSS |
| --- | --- | --- | --- | --- | --- | --- |
| `AP-1` (`15`) | `cvap` | `-m=2048`, `1 vCPU`, `cpu=NONE`, `fpr=False`, `CPU=5.7%` | `434.6 MiB` | `-m=1536`, `1 vCPU`, `+invtsc`, `fpr=True`, `CPU=13.1%` | `366.6 MiB` | **`-68.0 MiB`** |
| `AP-2` (`16`) | `cvap` | `-m=2048`, `1 vCPU`, `cpu=NONE`, `fpr=False`, `CPU=5.6%` | `434.3 MiB` | `-m=1536`, `1 vCPU`, `+invtsc`, `fpr=True`, `CPU=13.0%` | `379.7 MiB` | **`-54.6 MiB`** |
| `AP-Flex` (`23`) | `cvap` | `-m=2048`, `1 vCPU`, `cpu=NONE`, `fpr=False`, `CPU=5.9%` | `438.5 MiB` | `-m=1536`, `1 vCPU`, `+invtsc`, `fpr=True`, `CPU=13.0%` | `376.1 MiB` | **`-62.4 MiB`** |
| **Subtotal (3 AP Nodes)** | — | `6,144 MiB` `-m`, `3 vCPU` | **`1,307.4 MiB`** | `4,608 MiB` `-m`, `3 vCPU` | **`1,122.4 MiB`** | **`-185.0 MiB`** |

---

## 3. Whole-Host `free -m` Context (Non-Target Background VM Growth)

- **`R9-Master` (`free -m`):** Total used dropped from `18,726 MiB -> 18,554 MiB` (`-172 MiB`, `available: 12,679 -> 12,852 MiB`), absorbing `+2,839.8 MiB` of expected background boot growth from Windows clients `Corp-PC1` (`1,436.1 -> 2,974.6 MiB`) and `Corp-PC2` (`1,525.0 -> 2,826.4 MiB`).
- **`Desktop-SAT` (`free -m`):** Total used moved from `33,191 MiB -> 36,870 MiB` (`available: 29,642 -> 25,963 MiB`) strictly because background security appliances finished loading (`FMC-MGMT`: `4,012.1 -> 6,889.6 MiB`, `+2,877.5 MiB`; `ISE-2`: `13,230.3 -> 13,940.7 MiB`, `+710.4 MiB`), while all three `cVAP` nodes individually shed `-185.0 MiB` RSS and `-1,536 MiB` allocated `-m`.

---

## 4. Additional Findings Fixed / Verified Live

1. **`cvapvw` Guest NIC Driver Verification (`R9-Master`):** Mounted `/opt/unetlab/addons/qemu/cvapvw-6.0-flexdynamic/sataa.qcow2` read-only and inspected `initrd.img-6.8.0-117-generic` + `/lib/modules/6.8.0-117-generic/`. Only `e1000.ko.zst` is bundled (`virtio_net.ko` is absent). `cvapvw` is therefore kept on `qemu_nic: e1000` (`SKIP_VIRTIO_NET=1`) while tuning `ram: 1536`, `cpu: 1` (matching `cvap.yml` single-vCPU data-plane guidance), `-cpu host,+invtsc,migratable=no`, and `free-page-reporting=on`.
2. **`C9800-CL` `virtio-net-pci` Interface Verification:** Verified live via telnet console (`127.0.0.1:30006`) that `GigabitEthernet1..3` enumerate and show `up/up` natively under `virtio-net-pci` + `vhost=on`.
3. **Lab `.lock` Timeout & Sanitizer Churn Root Cause Fixed:** `pnet-lab-sanitizer.service` now waits `15s` in `ExecStartPost` (keeping `pnet-lab-sanitizer.path` at `TriggerLimitIntervalSec=0` so systemd never enters `failed (trigger-limit-hit)`), and `sanitize-labs.py` defers `.lock.flock` until a rewrite is confirmed and uses non-blocking `LOCK_EX | LOCK_NB`. Zero `pnetlab-webd` lock errors occurred across all 8 stop + 8 start API operations.
