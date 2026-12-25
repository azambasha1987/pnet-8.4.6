# Deep Gap Analysis: Selected Features in PNETLab Go (`8.4.6resolute1`) vs EVE-NG PE 7.10 & v7.4.0-1

**Benchmark Sources:**
- `C:\Users\azamb\Desktop\EVE-PE-BOOK-7.10-2026.pdf` (EVE-NG PE Professional Edition Cookbook v7.10, October 2026, 289 pages)
- *EVE-NG Professional v7.4.0-1 Official Release Notes* (HTML5 Console Workspace & Smarter Consoles — **not present in the v7.10 Cookbook**)

**Evaluated System:** `pnetlab-go 8.4.6resolute1` (`pnetlab-debs/pnetlab-go_8.4.6resolute1_amd64.deb`, `install-pnetlab-8.4.6-resolute.sh`, `Azam/Patches/`)  
**Scope:** Curated to the **11 features/options** selected by the user (`GAP-01` – `GAP-11`), updated for native `8.4.6` parity.

---

## Executive Index of Selected Gaps

| ID | Feature / Option | Source / Cookbook Ref | PNETLab `8.4.6` Status |
| :--- | :--- | :--- | :--- |
| **GAP-01** | Multi-Configuration Sets (named sets, per-node mixing, `.zip`/`.txt` import-export, script timeout) | Cookbook Ch. 4.3, 7.9.4, 7.9.7.8–10, 10.3 | **Native in `8.4.6`** (`/api/labs/session/multi_cfg/*` + `RUNNING_FILE`) |
| **GAP-02** | Forced Console Mode per User (`any` / `native` / `html5` / `html5-desktop`) | Cookbook Ch. 7.3.1.1 Step 6 | **Missing** |
| **GAP-03** | Custom Design Logical Topology Editor (upload PNG/JPG, map nodes & `CUSTOM` external links) | Cookbook Ch. 7.9.11, 10.2 | **Partial** |
| **GAP-04** | Custom First Ethernet MAC Address (`first_eth_mac`) per QEMU Node | Cookbook Ch. 8.1.1.1, 17.5 | **Missing** |
| **GAP-05** | Arbitrary PCAP/BPF Traffic Filters + Colored Directional Link Overlay + GPT Syntax Helper | Cookbook Ch. 7.9.6, Ch. 11 | **Partial** |
| **GAP-06** | Customizable `wg0` (Cluster), `docker0`, and `nat0` Subnets in System Settings | Cookbook Ch. 7.4.1 | **Partial in `8.4.6`** (`docker_net`/`wg_net` native; `nat0` + collision scan in `Azam/eve-pnet`) |
| **GAP-07** | IPv6 Management Interface Configuration in Network UI | Cookbook Ch. 7.4.1 | **Native in `8.4.6`** (`network.js` + `ovfstartup.sh`) |
| **GAP-08** | Docker-in-Docker (`dind`) Stack Builder Workflow & Privilege Name Tags | Cookbook Ch. 14.5, 14.6.2, 14.9 | **Partial** |
| **GAP-09** | UI/CLI Docker Container `Commit`, Image `Save/Load .tar`, & `dc` CLI Helper | Cookbook Ch. 14.6–14.10 | **Partial** |
| **GAP-10** | Redesigned HTML5 Console Workspace (integrated Telnet/VNC/RDP/capture, docked & floating, **split views**, resize, drag-drop tabs) | EVE-NG Pro v7.4.0-1 Release (**Not in Cookbook**) | **Partial (Split View Missing)** |
| **GAP-11** | Smarter, Customizable Consoles (device-aware syntax highlighting, themes/fonts/colors/prefs, enhanced VNC/clipboard/special keys) | EVE-NG Pro v7.4.0-1 Release (**Not in Cookbook**) | **Mostly Present (Minor Gaps)** |

---

## Detailed Feature Analysis (`GAP-01` – `GAP-11`)

### 1. Lab Configuration Lifecycle

#### GAP-01: Multi-Configuration Sets (`Default` + Custom Named Sets)
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 4.3, 7.9.4, 7.9.7.8–10, 10.3):**
  - Supports storing **multiple named configuration sets** inside a single lab (e.g., `Default`, `IP Addressing`, `IGP`, `BGP`, `Troubleshooting`), beyond a single startup-config slot.
  - Allows exporting running configs from a node, selected nodes, or all nodes into the active config set.
  - Supports creating, renaming, deleting, and duplicating custom config sets; exporting/importing a whole config set as `.zip` or an individual node's config as `.txt`.
  - Allows **mixing config sets per node** within the same lab (Node A boots from `Initial`, Node B boots from `BGP`, via `Nodes` table dropdown or `Edit Node`).
  - Exposes `Apply Config Set` (enable all nodes in set), `Config Reset` (set all to `none`), `Delete default startup-cfgs`, and **Lab Config Script Timeout** (seconds, default `600s` in Lab Properties) controlling how long boot waits for `config_*.py` push scripts.
- **Historical `8.4.1` -> Resolved `8.4.6` State:**
  - On `8.4.1`, only `GET /api/labs/session/configs` and `POST /api/labs/session/configs/edit` existed and `lab-shell.BB9UCeDV.js` had `0` Config Set references.
  - **Resolved natively in `8.4.6resolute1`:** `8.4.6` added `/api/labs/session/multi_cfg/*` and `RUNNING_FILE` / `get_running` hooks across `config_*.py`, so `Azam/eve-pnet` retires the default `Config Sets` UI button (remaining opt-in via `localStorage.eve_pnet_legacy_configsets='1'`).
- **Impact:** Instructors and lab authors cannot maintain progressive lab checkpoints (e.g., Stage 1 Base -> Stage 2 OSPF -> Stage 3 BGP) inside a single `.unl` file without cloning the entire lab multiple times.

---

### 2. User Console Governance

#### GAP-02: Forced Console Mode per User
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 7.3.1.1 Step 6):**
  - Admin can set each user's allowed Console Type (`any`, `Native`, `HTML5`, `HTML5 Desktop`). When pinned to a specific mode, the user is locked to that console behavior after login and cannot override it.
- **PNETLab `8.4.6` Current State:**
  - Verified in `main/js/users.js` and `main/js/layout.js`: `users.js` has no console-mode policy field; users can freely toggle `HTML5 Console` via `POST /users/api.php?action=set_html5`.
- **Impact:** Admins cannot enforce standardized console behavior (e.g., forcing HTML5-only for browser-locked cohorts or Native-only for local SecureCRT/Wireshark users).

---

### 3. Lab Canvas, Hardware & Traffic Filtering

#### GAP-03: Custom Design Logical Topology Editor & External Device Links
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 7.9.11, 10.2):**
  - Sidebar `Logical Topology` (`Pictures`) lets authors upload custom `.png`/`.jpg` architectural or Visio diagrams, place clickable node markers onto the image, and map **`CUSTOM` external targets** (`telnet://`, `vnc://`, `rdp://`) with zoom and autofit controls.
- **PNETLab `8.4.6` Current State:**
  - Verified in `lab-shell.Dbu48uSd.js` (unchanged from `8.4.1` `lab-shell.BB9UCeDV.js`): legacy `.map_mark` rendering (`action-pictureget`, `action-mapdelete`) remains for pre-existing `.unl` `<picture>` entries, and `action-picturesget-li` hides itself when empty, **but the upload/creation/mapping editor (`Add Logical Topology` / `Edit Image Map` / `CUSTOM` external protocol mapping) is missing from the UI**.
- **Impact:** Lab authors cannot build clickable high-level Visio/architectural logical maps or link external devices into a single logical view inside PNETLab.

#### GAP-04: Custom First Ethernet MAC Address (`first_eth_mac`) per QEMU Node
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 8.1.1.1 #20, 17.5):**
  - Add/Edit QEMU Node modal includes a **`First Eth MAC`** field (`xx:xx:xx:xx:xx:xx`) to pin `eth0`/`e0`'s MAC address for MAC-locked vendor appliances (F5 BIG-IP, Cisco Firepower, Citrix NetScaler, etc.).
- **PNETLab `8.4.6` Current State:**
  - Verified in `pnetlab-webd` and `lab-shell.Dbu48uSd.js`: `first_eth_mac` / `custom_mac` / `mac_address` do not exist. Node MACs are deterministically derived from `pod` + `node_id` (`36-69-%02x-%02x-%02x-...` observed in `pnetlab-webd`).
- **Impact:** Appliances whose evaluation/node-locked licenses bind to `eth0` MAC cannot preserve their license across different node IDs, PODs, or imported labs.

#### GAP-05: Arbitrary PCAP/BPF Traffic Filters & Colored Directional Link Flow
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 7.9.6, Ch. 11):**
  - Sidebar `Traffic Filters` lets users create multiple named filters using **full arbitrary PCAP/BPF syntax** (e.g., `ether proto 0x8809`, `(vlan 201 and udp port 53)`, `udp port 1985 and dst host 224.0.0.2`), assign per-filter colors and display timeouts (ms), view live colored directional highlights on matching links, and inspect detailed captured hit counts + GPT syntax guidance.
- **PNETLab `8.4.6` Current State:**
  - Verified in `openapi.yaml` (`/pnq-linkwatch.php`): PNETLab's Network Watcher supports structured presets (`all`, `dot1q`, `custom`) with `src_ip`, `dst_ip`, `port`, `proto`, `vlan_id`, `ip_proto`, **not arbitrary libpcap BPF filter expressions** (`ether proto`, boolean `or`/`and` groupings, multicast/L2 protocols) and does not render per-filter colored directional animations on the topology links.
- **Impact:** Multi-condition L2/L3 protocol filtering (e.g., LACP `0x8809`, HSRP multicast, tagged-or-untagged DNS/ICMP) cannot be visualized directly on topology links.

---

### 4. System & Network Configuration UI

#### GAP-06: Customizable `wg0` (Cluster), `docker0`, and `nat0` Subnets in System Settings
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 7.4.1):**
  - System Settings UI allows editing the prefix octets of:
    - **Cluster VPN Network** (`A.B.C.0/24` on `wg0`)
    - **Docker Network** (`A.B.0.0/16` on `docker0`)
    - **NAT Network** (`A.B.C.0/24` on `nat0`, gateway `.254` + DHCP)
- **PNETLab `8.4.6` State (`docker_net`/`wg_net` Native):**
  - On `8.4.1`, all three subnets required manual CLI edits. **`8.4.6resolute1`** natively exposed `docker_net` and `wg_net` in System Settings, while `nat0` customization and cross-interface route collision checks are retained in `Azam/eve-pnet` (`system-subnets.js` + `pnet-extctl`).
- **Impact:** Labs or corporate networks that already use the default `docker0` or `nat0` or `wg0` ranges hit routing conflicts with no UI way to renumber them.

#### GAP-07: IPv6 Management Interface Configuration in Network UI
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 7.4.1):**
  - System Settings allows enabling and configuring IPv6 on the management interface (`pnet0`).
- **Resolved Native in `8.4.6` (`network.js` + `ovfstartup.sh`):**
  - On `8.4.1`, `network.js` validated IPv4 only (`isIPv4()`). **`8.4.6resolute1`** natively implements `pnet0` IPv6 management in `network.js` and `ovfstartup.sh`, so `Azam/eve-pnet` retires the default `network-ipv6.js` UI mount (`localStorage.eve_pnet_legacy_ipv6='1'` opt-in only).
- **Impact:** Dual-stack or IPv6-only management environments cannot configure `pnet0` IPv6 addressing/DNS from the Web UI.

---

### 5. Docker Ecosystem & Workflow Parity

#### GAP-08: Docker-in-Docker (`dind`) Stack Builder Workflow & Privilege Name Tags
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 14.5, 14.6.2, 14.9):**
  - Provides `eve-dind` container + documented workflow to run `docker-compose` multi-container stacks (e.g., LibreNMS + DB) inside a single lab node, then commit it cleanly.
  - Supports image naming convention / tags for 3 privilege tiers: Standard (`<name>`), Privileged (`privileged`), and DinD.
- **PNETLab `8.4.6` Current State:**
  - PNETLab has `/opt/unetlab/scripts/docker-privileged-images` (static list) and pre-built `rspnet/pnet-librenms`, `pnet-netdevops`, etc. in `pnetlab-docker-managed.json`, **but no DinD stack builder workflow or UI privilege-tier selector** for custom ad-hoc Docker images.
- **Impact:** Users cannot build and persist custom multi-service `docker-compose` stacks directly inside a lab node or assign privilege tiers to custom images from the UI.

#### GAP-09: UI/CLI Container `Commit`, Image `Save/Load .tar`, & `dc` CLI Wrapper
- **EVE-NG PE 7.10 Behavior (Cookbook Ch. 14.6–14.10):**
  - `dc` CLI wrapper (pre-configured alias/helper for Docker operations) for `dc images`, `dc pull`, `dc container commit <id> <newimage>`, `dc image save -o file.tar`, `dc image load -i file.tar`, `dc tag`, `dc rmi`.
- **PNETLab `8.4.6` Current State:**
  - Verified in `main/js/devices.js`: PNETLab UI supports ad-hoc `docker pull`, catalog install/remove, and `docker rmi`, **but has no UI action to Commit a running/stopped Docker node into a reusable custom image or Export/Import Docker `.tar` archives** (unlike QEMU `nodes.commit`), and no `dc` CLI helper.
- **Impact:** Customizing a Docker lab node with extra tools/packages and reusing or migrating it across offline servers requires manual `docker` CLI work.

---

### 6. EVE-NG Pro v7.4.0-1 Console Workspace & Terminal Enhancements

> **Cookbook Status Note:** Verified by full-text search across all 289 pages of `EVE-PE-BOOK-7.10-2026.pdf`: neither **split-pane HTML5 console workspaces** nor **device-aware console syntax highlighting** appear in the v7.10 Cookbook (`0` hits for `7.4.0`, `split`, `floating`, `reorder`, or terminal `syntax` highlighting; Chapter 6.2 still documents the legacy Apache Guacamole `Pane`/`Window` console model). These two items come from the **EVE-NG Pro v7.4.0-1** release notes.

#### GAP-10: Redesigned HTML5 Console Workspace (Split Views & Unified Capture Integration)
- **EVE-NG Pro v7.4.0-1 Behavior:**
  - Integrated Telnet, VNC, RDP, and packet capture directly inside the lab workspace.
  - Docked bottom drawer and floating console windows, **side-by-side split views** (e.g., dual/multi split panes with independent tab groups and draggable split dividers), resizing, drag-and-drop tab reordering, and unified tab management.
- **PNETLab `8.4.6` Current State (Mostly Present — Split View & Unified Capture Docking Missing):**
  - **Already Present in PNETLab `8.4.6`:** Verified in `console/console.html`, `console/console-tabs.js`, and `lab-shell.Dbu48uSd.js`: PNETLab already has integrated Telnet (`xterm.js`), VNC (`noVNC`), RDP (`guacamole-common.js`), HTTP reverse-proxy consoles, **Docked Console** (`pnq_docked_console`), **Floating in-lab windows** (`pnqOpenConsoleWindow` + pop-out), resizing, **drag-and-drop tab reordering** (`.ctab-dragging`, `.ctab-drag-over`), and unified tab management (`Console All`).
  - **Missing vs EVE-NG v7.4.0-1:**
    1. **Multi-Pane Split Views:** `console-tabs.js` supports only a single active tab pane at a time inside a console container (`display:none` on inactive panes); there is **no side-by-side horizontal/vertical split view** (like `isp-pe1 | isp-pe2` with independent tab strips and draggable splitter inside the docked drawer or popped-out console tab).
    2. **Unified Capture Docking inside Split Workspace:** Packet captures currently launch into a separate `captures.html` aggregator window/container rather than docking as native split-capable tabs inside the main console workspace.
- **Impact:** Operators troubleshooting two routers side-by-side in the docked bottom drawer must pop one out into a separate floating window instead of splitting the docked console pane.

#### GAP-11: Smarter, Customizable Consoles (Syntax Highlighting, Themes, Filters & VNC Controls)
- **EVE-NG Pro v7.4.0-1 Behavior:**
  - Device-aware syntax highlighting for commands, interfaces, IP addresses, and protocols.
  - Custom terminal themes, fonts, colors, and preferences.
  - Enhanced VNC controls, clipboard integration, and special-key support.
- **PNETLab `8.4.6` Current State (Mostly Present — Minor UX Gaps):**
  - **Already Present in PNETLab `8.4.6`:** Verified in `console/console-syntax.js`, `console/syntax/manifest.json`, `console/console-term-prefs.js`, `console/console-term-menu.js`, and `console/console-tabs.js` (plus `8.4.6` `addon-search.js` `.term-find`):
    - **Device-aware 24-bit syntax highlighting** across 10 profiles (`cisco`, `cisco-nxos`, `cisco-xr`, `cisco-asa`, `juniper-junos`, `arista-eos`, `paloalto`, `linux-shell`, `generic`) coloring commands, interfaces, IP addresses, protocols, prompts, ok/warning/error states with automatic light-background contrast adjustment.
    - **Custom terminal themes, font size, font family, italic, see-through mode, custom bg/fg color pickers, and per-terminal vs global preferences** (`Default`, `Dark`, `Light`, `Solarized Dark`, `Green`).
    - **VNC/RDP toolbar** with `Ctrl+Alt+Del`, on-screen virtual keyboard (`.vkbd`) for special keys, and clipboard write/paste-dialog support.
  - **Missing / Minor Enhancements vs EVE-NG v7.4.0-1:**
    1. **Per-Pane Output Filter / Search Bar** (as seen in the v7.4.0-1 console toolbar `Filters` button) to search/filter terminal scrollback live.
    2. **UI-Editable Syntax Highlighting Profiles:** PNETLab's 10 `console/syntax/profiles/*.json` files are static assets on disk with no UI editor to add/customize highlight keywords per user.
    3. **Enhanced VNC Controls:** Expose VNC scaling mode (`local` vs `remote` resize), quality/compression slider, and a direct bidirectional VNC clipboard drawer in the `.rdp-toolbar` pill.
