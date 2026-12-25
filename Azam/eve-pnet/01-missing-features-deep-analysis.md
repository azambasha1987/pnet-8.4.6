# Deep Gap Analysis: Selected Features in PNETLab Go (`8.4.6resolute1`) vs EVE-NG PE 7.10 & v7.4.0-1

**Benchmark Sources:**
- `EVE-PE-BOOK-7.10-2026.pdf` (EVE-NG PE Professional Edition Cookbook v7.10, October 2026, 289 pages)
- *EVE-NG Professional v7.4.0-1 Official Release Notes* (HTML5 Console Workspace & Smarter Consoles — **not present in the v7.10 Cookbook**)

**Evaluated System:** `pnetlab-go 8.4.6resolute1` (`pnetlab-debs/pnetlab-go_8.4.6resolute1_amd64.deb`, `install-pnetlab-8.4.6-resolute.sh`, `Azam/Patches/`)
**Scope:** Curated to the **9 active feature gaps** remaining on `8.4.6resolute1` (`GAP-02`–`GAP-06`, `GAP-08`–`GAP-11`). Redundant modules whose features shipped natively in `8.4.6` (Multi-Config Sets and `pnet0` IPv6 management UI) were removed from `Azam/eve-pnet`.

---

## Executive Index of Remaining Gaps (`v1.3.0-8.4.6`)

| ID | Feature / Option | Source / Cookbook Ref | PNETLab `8.4.6` Status |
| :--- | :--- | :--- | :--- |
| **GAP-02** | Forced Console Mode per User (`any` / `native` / `html5` / `html5-desktop`) | Cookbook Ch. 7.3.1.1 Step 6 | **Missing** |
| **GAP-03** | Custom Design Logical Topology Editor (upload PNG/JPG, map nodes & `CUSTOM` external links) | Cookbook Ch. 7.9.11, 10.2 | **Partial** |
| **GAP-04** | Vendor OUI Presets & Multi-NIC (`e1..eN`) MAC Pinning complementing `8.4.6` single-`eth0` `firstmac` | Cookbook Ch. 8.1.1.1, 17.5 | **Partial** (`8.4.6` supports single `eth0` `firstmac` only) |
| **GAP-05** | Arbitrary PCAP/BPF Traffic Filters + Colored Directional Link Overlay + Offline Chip Builder | Cookbook Ch. 7.9.6, Ch. 11 | **Partial** |
| **GAP-06** | Customizable `nat0` Subnet & Cross-Interface Route Collision Scanner | Cookbook Ch. 7.4.1 | **Partial** (`docker_net` & `wg_net` native in `8.4.6`; `nat0` + collision scan in `eve-pnet`) |
| **GAP-08** | Docker-in-Docker (`dind`) Stack Builder Workflow & Privilege Name Tags | Cookbook Ch. 14.5, 14.6.2, 14.9 | **Partial** |
| **GAP-09** | UI/CLI Docker Container `Commit`, Image `Save/Load .tar.zst`, & `dc` CLI Helper | Cookbook Ch. 14.6–14.10 | **Partial** |
| **GAP-10** | Redesigned HTML5 Console Workspace (integrated Telnet/VNC/RDP/capture, docked & floating, **split views**, resize, zero-drop drag-drop tabs) | EVE-NG Pro v7.4.0-1 Release (**Not in Cookbook**) | **Partial (Split View Missing)** |
| **GAP-11** | Smarter, Customizable Consoles (per-pane filter, split output diff, custom highlight triggers, VNC keystroke paste & controls) | EVE-NG Pro v7.4.0-1 Release (**Not in Cookbook**) | **Mostly Present (Minor Gaps)** |

---

## Detailed Feature Analysis

### 1. User Console Governance

#### GAP-02: Forced Console Mode per User
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 7.3.1.1 Step 6):**
  - Admin can set each user's allowed Console Type (`any`, `Native`, `HTML5`, `HTML5 Desktop`). When pinned to a specific mode, the user is locked to that console behavior after login and cannot override it.
- **PNETLab `8.4.6` Current State:**
  - Verified in `main/js/users.js` and `main/js/layout.js`: `users.js` has no console-mode policy field; users can freely toggle `HTML5 Console` via `POST /users/api.php?action=set_html5`.
- **Impact:** Admins cannot enforce standardized console behavior (e.g., forcing HTML5-only for browser-locked cohorts or Native-only for local SecureCRT/Wireshark users).

---

### 2. Lab Canvas, Hardware & Traffic Filtering

#### GAP-03: Custom Design Logical Topology Editor & External Device Links
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 7.9.11, 10.2):**
  - Sidebar `Logical Topology` (`Pictures`) lets authors upload custom `.png`/`.jpg` architectural or Visio diagrams, place clickable node markers onto the image, and map **`CUSTOM` external targets** (`telnet://`, `vnc://`, `rdp://`) with zoom and autofit controls.
- **PNETLab `8.4.6` Current State:**
  - Verified in `lab-shell.Dbu48uSd.js`: legacy `.map_mark` rendering (`action-pictureget`, `action-mapdelete`) remains for pre-existing `.unl` `<picture>` entries, and `action-picturesget-li` hides itself when empty, **but the upload/creation/mapping editor (`Add Logical Topology` / `Edit Image Map` / `CUSTOM` external protocol mapping) is missing from the UI**.
- **Impact:** Lab authors cannot build clickable high-level Visio/architectural logical maps or link external devices into a single logical view inside PNETLab.

#### GAP-04: Vendor OUI Presets & Multi-NIC MAC Pinning (Extending `8.4.6` `firstmac`)
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 8.1.1.1 #20, 17.5):**
  - Add/Edit QEMU Node modal includes custom MAC assignment (`xx:xx:xx:xx:xx:xx`) to pin NIC MAC addresses for MAC-locked vendor appliances and HA clusters.
- **PNETLab `8.4.6` Current State (Partial):**
  - Verified in `device/qemu.yml`, `device/vios.yml`, `chunk.BuJ2yKos.js`, `lab-shell.Dbu48uSd.js`, `pnetlab-webd` (`firstMacClash`), and `pnetlab-execd` (`qemuAttrs.firstMac`): **`8.4.6` natively added a single-NIC (`eth0`) `firstmac` field (`"First MAC"`)** which increments sequentially from `firstmac` across secondary interfaces.
  - **Remaining Gap:** Native `8.4.6` `firstmac` lacks **Vendor OUI MAC Generators** (Cisco/F5/PaloAlto/VMware presets) and **independent per-interface (`e1..eN`) custom MAC overrides** needed by dual-homed HA firewalls (`ASAv`/`FTD`/`PA`/`vSRX`) and multi-NIC virtual appliances.
- **Scope in `Azam/eve-pnet`:** Complements native `eth0` `firstmac` cleanly by adding Vendor OUI generation + multi-NIC (`e1..eN`) pinning via `pnet-extctl mac exec` symlinked in `/opt/qemu-<ver>/bin/`.

#### GAP-05: Arbitrary PCAP/BPF Traffic Filters & Colored Directional Link Flow
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 7.9.6, Ch. 11):**
  - Sidebar `Traffic Filters` lets users create multiple named filters using **full arbitrary PCAP/BPF syntax** (e.g., `ether proto 0x8809`, `(vlan 201 and udp port 53)`, `udp port 1985 and dst host 224.0.0.2`), assign per-filter colors and display timeouts (ms), view live colored directional highlights on matching links, and inspect detailed captured hit counts.
- **PNETLab `8.4.6` Current State:**
  - Verified in `openapi.yaml` (`/pnq-linkwatch.php`): PNETLab's Network Watcher supports structured presets (`all`, `dot1q`, `custom`) with `src_ip`, `dst_ip`, `port`, `proto`, `vlan_id`, `ip_proto`, **not arbitrary libpcap BPF filter expressions** (`ether proto`, boolean `or`/`and` groupings, multicast/L2 protocols) and does not render per-filter colored directional animations on the topology links.
- **Impact:** Multi-condition L2/L3 protocol filtering (e.g., LACP `0x8809`, HSRP multicast, tagged-or-untagged DNS/ICMP) cannot be visualized directly on topology links.

---

### 3. System & Network Configuration UI

#### GAP-06: `nat0` Subnet Customization & Route Collision Scanner
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 7.4.1):**
  - System Settings UI allows editing the prefix octets of Cluster VPN (`wg0`), Docker (`docker0`), and **NAT Network** (`A.B.C.0/24` on `nat0`, gateway `.254` + DHCP).
- **PNETLab `8.4.6` Current State (Partial):**
  - **`8.4.6resolute1`** natively exposed `docker_net` (`system.js`) and `wg_net` (`clusters.DvDiVcFY.js`) in System Settings (alongside native `pnet0` IPv6 in `network.js`), **but still lacks UI customization for `nat0` (`/etc/network/interfaces` + `/etc/udhcpd-pnet.conf`) and cross-interface RFC1918 route collision checking** against host routes, `pnet0..9`, Docker pools, and Satellites.
- **Scope in `Azam/eve-pnet`:** Scopes `system-subnets.js` + `pnet-extctl net` strictly to `nat0` customization + cross-interface route collision scanning with 60s dead-man auto-revert.

---

### 4. Docker Ecosystem & Workflow Parity

#### GAP-08: Docker-in-Docker (`dind`) Stack Builder Workflow & Privilege Name Tags
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 14.5, 14.6.2, 14.9):**
  - Provides `eve-dind` container + workflow to run `docker-compose` multi-container stacks (e.g., LibreNMS + DB) inside a single lab node, then commit cleanly.
  - Supports image naming convention / privilege tiers: Standard (`<name>`), Privileged (`privileged`), and DinD.
- **PNETLab `8.4.6` Current State:**
  - PNETLab has `/opt/unetlab/scripts/docker-privileged-images` (static list) and pre-built images in `pnetlab-docker-managed.json`, **but no DinD template or UI privilege-tier selector** for custom ad-hoc Docker images.
- **Impact:** Users cannot run multi-service `docker-compose` stacks directly inside a lab node or assign privilege tiers to custom images from the UI.

#### GAP-09: UI/CLI Container `Commit`, Image `Save/Load .tar.zst`, & `dc` CLI Wrapper
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 14.6–14.10):**
  - `dc` CLI wrapper for `dc images`, `dc pull`, `dc container commit <id> <newimage>`, `dc image save -o file.tar`, `dc image load -i file.tar`, `dc tag`, `dc rmi`.
- **PNETLab `8.4.6` Current State:**
  - Verified in `main/js/devices.js`: PNETLab UI supports ad-hoc `docker pull`, catalog install/remove, and `docker rmi`, **but has no UI action to Commit a running/stopped Docker node into a reusable custom image or Export/Import Docker `.tar`/`.tar.zst` archives** (unlike QEMU `nodes.commit`), and no `dc` CLI helper.
- **Impact:** Customizing a Docker lab node with extra tools/packages and reusing or migrating it across offline servers or Satellites requires manual `docker` CLI work.

---

### 5. EVE-NG Pro v7.4.0-1 Console Workspace & Terminal Enhancements

> **Cookbook Status Note:** Verified by full-text search across all 289 pages of `EVE-PE-BOOK-7.10-2026.pdf`: neither **split-pane HTML5 console workspaces** nor **device-aware console syntax highlighting** appear in the v7.10 Cookbook. These two items come from the **EVE-NG Pro v7.4.0-1** release notes.

#### GAP-10: Redesigned HTML5 Console Workspace (Split Views & Unified Capture Integration)
- **EVE-NG Pro v7.4.0-1 Behavior:**
  - Integrated Telnet, VNC, RDP, and packet capture directly inside the lab workspace with **side-by-side split views** (independent tab groups and draggable split dividers), resizing, drag-and-drop tab reordering, and unified tab management.
- **PNETLab `8.4.6` Current State (Mostly Present — Split View & Unified Capture Docking Missing):**
  - **Already Present in PNETLab `8.4.6`:** Integrated Telnet (`xterm.js`), VNC (`noVNC`), RDP (`guacamole-common.js`), HTTP reverse-proxy consoles, **Docked Console** (`pnq_docked_console`), **Floating in-lab windows** (`pnqOpenConsoleWindow` + pop-out), resizing, drag-and-drop tab reordering, and `Console All`.
  - **Missing vs EVE-NG v7.4.0-1:** **Multi-Pane Split Views** (`1x2`, `2x1`, `2x2`) inside a console container, zero-drop cross-pane tab dragging, and **Unified Capture Docking** (`R1 | R2 | Capture`).

#### GAP-11: Smarter, Customizable Consoles (Filters, Split Diff, Custom Triggers & VNC Controls)
- **EVE-NG Pro v7.4.0-1 Behavior:**
  - Device-aware syntax highlighting, custom terminal themes/fonts/colors/prefs, enhanced VNC controls, clipboard integration, and special-key support.
- **PNETLab `8.4.6` Current State (Mostly Present — Minor UX Gaps):**
  - **Already Present in PNETLab `8.4.6`:** 10-profile 24-bit syntax highlighting, custom terminal themes/fonts/colors/prefs (`addon-search.js` `.term-find`), and VNC/RDP `.vkbd` virtual keyboard.
  - **Missing / Minor Enhancements vs EVE-NG v7.4.0-1:** Per-pane output filter presets (`Errors/Tracebacks`, `BGP/OSPF`, `Interface Down`), Side-by-Side Split Output Diff + Broadcast input, UI-editable Custom Highlight Triggers, and **VNC "Type Paste Text" keystroke macro + Scaling/Quality/Clipboard controls**.
