# PNetLab Go — Full Visual + Functional Test Suite Plan (`Desktop\Tests\`)

> **Goal:** Prove with **real live browser screenshots (Chrome + Mozilla Firefox)** and zero-error runtime assertions that **every single existing option and V2 enhancement** across `Azam/eve-pnet` (`v1.3.0-8.4.6`) and `Azam/Patches` (`8.4.6` V2) works cleanly on live `R9-Master` (`192.168.1.23`) and `R7-SAT` (`192.168.1.18`). Any visual or functional defect discovered while inspecting the screenshots is fixed immediately in source, redeployed, and re-captured before closing.

---

## 1. Mother Folder Layout (`C:\Users\azamb\Desktop\Tests\`)

Every feature gets its own dedicated folder under `C:\Users\azamb\Desktop\Tests\` containing both **Chrome** (`chrome_*.png`) and **Firefox** (`firefox_*.png`) snapshots of **existing native controls + our enhancements**, across Dark / Light / Solarized Light themes where applicable:

```
C:\Users\azamb\Desktop\Tests\
├── 00-Summary\
│   ├── RESULTS.md                  (Pass/Fail table across all 15 suites + Chrome/Firefox parity)
│   └── metrics-and-errors.json     (Bounding boxes, theme RGBs, API statuses, console errors)
├── 01-Link-Hover-HUD\
│   ├── {chrome,firefox}_01_running_slash31_ips.png
│   ├── {chrome,firefox}_02_ecmp_1x2_warning.png
│   ├── {chrome,firefox}_03_pinned_dragged_tether_light.png
│   ├── {chrome,firefox}_04_l2_trunk_stopped_and_cloud.png
│   └── {chrome,firefox}_05_satellite_hud_solarized.png
├── 02-Network-Watcher\
│   ├── {chrome,firefox}_01_live_traffic_glow_bps_pps.png
│   ├── {chrome,firefox}_02_flow_table_search_sort_dscp.png
│   ├── {chrome,firefox}_03_protocol_mix_and_exports.png
│   └── {chrome,firefox}_04_light_and_solarized_theme.png
├── 03-Protocol-Inspector\
│   ├── {chrome,firefox}_01_ospf_bgp_live_decode_and_fsm.png
│   ├── {chrome,firefox}_02_ecmp_link_and_ghost_compare.png
│   └── {chrome,firefox}_03_light_theme_and_scrubber.png
├── 04-UI-Theme-Sync\
│   ├── {chrome,firefox}_01_lab_dark_macos.png
│   ├── {chrome,firefox}_02_lab_light.png
│   ├── {chrome,firefox}_03_lab_solarized_light.png
│   ├── {chrome,firefox}_04_console_solarized_and_nord.png
│   └── {chrome,firefox}_05_main_admin_themes.png
├── 05-Split-Console-and-Smart-Tools\
│   ├── {chrome,firefox}_01_split_1x2_62_38_gutter_tabs.png
│   ├── {chrome,firefox}_02_split_2x2_maximized_cell.png
│   ├── {chrome,firefox}_03_smart_filters_and_presets.png
│   ├── {chrome,firefox}_04_split_diff_selectors_and_changes_only.png
│   ├── {chrome,firefox}_05_broadcast_input_and_custom_triggers_delete.png
│   └── {chrome,firefox}_06_vnc_paste_and_capture_dock.png
├── 06-Native-Config-Sets\  (retired custom overlay — native 8.4.6 feature)
│   ├── {chrome,firefox}_01_list_save_and_node_filter.png
│   ├── {chrome,firefox}_02_diff_vs_running_plus_minus.png
│   ├── {chrome,firefox}_03_timeout_apply_rename_and_live_push.png
│   └── {chrome,firefox}_04_reset_and_2step_delete_arm.png
├── 07-Logical-Topology-Map\
│   ├── {chrome,firefox}_01_upload_svg_and_add_hotspots.png
│   ├── {chrome,firefox}_02_drag_hotspot_and_url_scheme_guard.png
│   └── {chrome,firefox}_03_hotspot_single_node_console_open.png
├── 08-Custom-NIC-MAC-Pinning\
│   ├── {chrome,firefox}_01_vendor_preset_multinic_and_dice.png
│   ├── {chrome,firefox}_02_save_pin_and_sat_sync.png
│   └── {chrome,firefox}_03_clear_node_override.png
├── 09-Kernel-BPF-Filters\
│   ├── {chrome,firefox}_01_tap_selector_presets_and_attach.png
│   ├── {chrome,firefox}_02_live_packets_pps_drops.png
│   └── {chrome,firefox}_03_stop_single_and_stop_all.png
├── 10-Admin-Docker-Subnets-Policy\  (IPv6 mgmt retired onto native 8.4.6 feature)
│   ├── {chrome,firefox}_01_docker_commit_sync_export.png
│   ├── {chrome,firefox}_02_internal_subnets_collision_scan.png
│   └── {chrome,firefox}_03_forced_console_policy.png
├── 11-Topology-Overlays\
│   ├── {chrome,firefox}_01_ospf_spf_tree_and_ecmp_canvas.png
│   ├── {chrome,firefox}_02_bgp_prefix_picker_filter_and_chips.png
│   ├── {chrome,firefox}_03_eigrp_stp_mst_port_roles.png
│   ├── {chrome,firefox}_04_paths_costs_drawer_maximize_and_esc.png
│   └── {chrome,firefox}_05_light_and_solarized_theme.png
├── 12-BGP-Best-Path-Waterfall\
│   ├── {chrome,firefox}_01_prefix_picker_multi_ecmp_rib_chips.png
│   ├── {chrome,firefox}_02_waterfall_decision_ladder_and_precheck.png
│   ├── {chrome,firefox}_03_precheck_switch_clean_prefix.png
│   └── {chrome,firefox}_04_light_and_solarized_theme.png
├── 13-Rack-View\
│   ├── {chrome,firefox}_01_racks_faceplates_and_cable_tooltip.png
│   ├── {chrome,firefox}_02_search_filter_and_autogroup.png
│   ├── {chrome,firefox}_03_reset_export_json_and_maximize.png
│   └── {chrome,firefox}_04_light_and_solarized_svg_and_open_tab.png
├── 14-Native-Panels\
│   ├── {chrome,firefox}_01_node_resource_graph_avg_dots_export.png
│   ├── {chrome,firefox}_02_ai_lab_builder_presets_copy_clear.png
│   ├── {chrome,firefox}_03_lab_tasks_validation_export_md_json.png
│   ├── {chrome,firefox}_04_notification_history_chips_search_esc.png
│   ├── {chrome,firefox}_05_smart_annotations_clamp_and_esc.png
│   ├── {chrome,firefox}_06_netem_wan_presets_reorder_warn_and_clear.png
│   └── {chrome,firefox}_07_roce_lab_persistent_toolbar_after_poll.png
└── 15-Web-Captures-PCAP\
    ├── {chrome,firefox}_01_active_capture_wireshark_iframe.png
    ├── {chrome,firefox}_02_download_pcap_verified_bytes.png
    └── {chrome,firefox}_03_dock_capture_and_stop_all.png
```

---

## 2. Live Multi-Scenario Test Lab Design (Temporary & Self-Cleaning)

To ensure **real router data** (not mocks) across all 15 folders without touching user labs:

1. Create temporary lab `/_FULL_SUITE_E2E_VISUAL.unl` on `R9-Master` (`192.168.1.23`):
   - **`R1` (`iol` L3 `x86_64_crb_linux-adventerprisek9-ms.17.18.02.bin`, Master `cluster_host=0`)**: OSPF area 0 + eBGP AS 65001 + EIGRP AS 100 + parallel ECMP links `e0/0`, `e0/1` to `R2` and `R3`.
   - **`R2` (`iol` L3, Master `cluster_host=0`)**: OSPF + eBGP AS 65002 + EIGRP, advertising multiple candidate paths so **BGP Waterfall** renders candidate chips, AS-path / MED / IGP ties, AND ECMP.
   - **`R3` (`iol` L3, Satellite `R7-SAT` `cluster_host=1`)**: Tests cross-cluster Link Hover HUD (`[S]` badge), Satellite `[Cap]` web capture routing, and multi-host Rack View inter-site cables.
   - **`SW1` & `SW2` (`iol` L2 `x86_64_crb_linux_l2-adventerprisek9-ms.17.18.02.bin`)**: Parallel L2 trunks + STP root/blocked ports + stopped host (`PC-1`) + `pnet0` cloud link for L2/Stopped/Cloud Hover HUD + STP/MST Overlay.
   - **`Q1` (`csr1000vng` or lightweight `vios` placeholder node, stopped)**: Pre-boot QEMU node for validating **Custom NIC MAC Pinning (`FirstMAC`)** multi-NIC save/clear/sync without needing multi-minute VM boot.
2. **Traffic Generation for Live Capture/Watcher/Inspector/BPF:**
   - Send real continuous ping + OSPF Hello/LSA + BGP OPEN/KEEPALIVE/UPDATE between `R1` <-> `R2` <-> `R3` so **Network Watcher** shows real `bps`/`pps`/protocol slices, **Protocol Inspector** decodes live OSPF & BGP FSM transitions, **Kernel BPF Filters** count non-zero matched `icmp`/`bgp`/`ospf` packets + live `pps`, and **Web Captures** produces a non-empty downloadable `.pcap` (> 24 bytes)!

---

## 3. Additional Automated Assertions & Visual Quality Suggestions

1. **Automated Geometry & Overlap Assertions (Every Screenshot):**
   - Assert every floating panel/modal (`#pnq-rack-panel`, `.pnq-ov-panel`, `.bw-modal`, `#pnq-ai-panel`, `.pnq-sa-panel`, `#pnq-netem-panel`, `.pnq-lt-panel`, `#pnq-nh-panel`, `.ep-modal`) satisfies `rect.top >= 58` (never overlapped by `#pnetlab-quickbar`, `.pnq-undo-bar`, or `#pnq-nh-pill`), `rect.right <= window.innerWidth`, and non-zero close-button hit-testing (`document.elementFromPoint`).
2. **Automated Theme & Color Contrast Gate:**
   - Capture explicit **Dark**, **Light**, and **Solarized Light** snapshots and verify computed styles:
     - `solarized-light`: `rgb(253, 246, 227)` / `rgb(238, 232, 213)` parchment surfaces (never flat `#ffffff` or dark `#15171c` ports in Rack View!).
     - Zero dark-text-on-dark-bg or white-text-on-light-bg contrast collapses.
3. **Browser Error & Network Trap:**
   - Hook `window.addEventListener('error')`, `unhandledrejection`, `console.error`, and API `status >= 400` in **both Chrome CDP and Firefox Marionette**; fail any test that produces unexpected JS exceptions or broken asset requests (`404`/`500`).
4. **Visual Self-Inspection & Fix-Retest Loop:**
   - After capturing all folders, inspect key representative and edge-case PNGs directly (`read_file`) to catch any subtle visual misalignment, text clipping, badge overlap, or Firefox CSS rendering discrepancy.
   - If **any** issue appears, fix it immediately in `Azam/Patches/` or `Azam/eve-pnet/`, run offline + `--check`, redeploy to `R9-Master` + `R7-SAT`, and **re-run the affected feature suite + re-capture clean Chrome & Firefox screenshots**.
5. **Strict Environment Cleanup:**
   - Restore original appliance theme profile (`macos-26-dark`), clear temporary `localStorage` overrides (`ep_theme_mode`, `ep_console_split_mode`, `_FULL_SUITE_E2E_VISUAL`), stop & delete `/_FULL_SUITE_E2E_VISUAL.unl`, and leave `1-Scenario-1.unl` and cluster VMs spotless.
