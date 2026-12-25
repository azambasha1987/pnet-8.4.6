/* pnetlab-network-watcher-enhancements.js — Universal UI Fixes & Telemetry Enhancements
 * Maintained in Azam/Patches/ for any PNetLab VM (standalone or cluster, any theme).
 * Fixes: quickbar/sidebar clearance, 2-row readable IP filter grid, button contrast,
 * ECMP/tab-close lifecycle; Adds: Quick Bundles, Live Active Flows (1-WAY, inline sample,
 * alarms, VLAN/DSCP/DROP badges, 15s sparkline, PPS<->Kbps, Inspect, Search/Sort),
 * Per-filter Eye mute, JSON profiles, Idle Auto-Stop, Dock<->Float, Row validation.
 */
(function () {
  'use strict';
  if (window.__pnqNwEnhancerLoaded) return;
  window.__pnqNwEnhancerLoaded = true;

  var DOCK_KEY = 'pnq.nw.docked_v1';
  var PROFILES_KEY = 'pnq.nw.profiles_v1';
  var UNIT_KEY = 'pnq.nw.unit_v1';
  var IDLE_KEY = 'pnq.nw.idle_min_v1';
  var STYLE_ID = 'pnq-nw-azam-fixes-css';
  var MUTE_STYLE_ID = 'pnq-nw-mute-css';
  var ENH_MARKER = '/* AZAM-PATCH:NW-UI */';

  var mutedFilterIds = new Set(); // stable canonical filter keys (expr#occ)
  var activeFilterKeysByFid = new Map(); // backend fid -> canonical filter key
  var flowState = new Map(); // key -> flow telemetry record
  var latestLinks = [];
  var latestSnap = null;
  var flowSort = 'pps'; // pps | total | alarms
  var flowUnit = 'pps'; // pps | kbps
  var flowQuery = '';
  var idleMinutes = 0; // 0 = off, 5, 15
  var lastTrafficAt = Date.now();
  var watchStartedAt = 0;
  var knownRunningCount = -1;
  var rearmBusy = false;

  try { flowUnit = localStorage.getItem(UNIT_KEY) === 'kbps' ? 'kbps' : 'pps'; } catch (_) {}
  try { idleMinutes = parseInt(localStorage.getItem(IDLE_KEY) || '0', 10) || 0; } catch (_) {}

  function ensureCss() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      ENH_MARKER,
      /* NW-BUG-01: Never sit under #pnetlab-quickbar (top ~58px) or #lab-sidebar */
      '.pnq-nw-panel.svelte-lbi1xc, .pnq-nw-panel {',
      '  width: 416px !important;',
      '  max-width: calc(100vw - 96px) !important;',
      '  max-height: calc(100vh - 84px) !important;',
      '  z-index: 100065 !important;',
      '}',
      '.pnq-nw-panel:not([data-pnq-dragged="1"]):not(.pnq-nw-docked) {',
      '  top: 68px !important;',
      '}',
      'body.leftmenu .pnq-nw-panel:not([data-pnq-dragged="1"]):not(.pnq-nw-docked) { left: 190px !important; }',
      'body:not(.leftmenu) .pnq-nw-panel:not([data-pnq-dragged="1"]):not(.pnq-nw-docked) { left: 64px !important; }',
      '.pnq-nw-panel.pnq-nw-docked {',
      '  position: fixed !important;',
      '  top: 68px !important;',
      '  right: 12px !important;',
      '  left: auto !important;',
      '}',
      /* NW-BUG-02 & NW-BUG-04: 2-line filter grid with readable IP inputs, zero horizontal scroll */
      '.pnq-nw-body { overflow-x: hidden !important; }',
      '.pnq-nw-adv {',
      '  display: flex !important;',
      '  flex-wrap: wrap !important;',
      '  gap: 5px !important;',
      '  padding-left: 22px !important;',
      '  overflow: visible !important;',
      '}',
      '.pnq-nw-ip {',
      '  flex: 1 1 140px !important;',
      '  min-width: 112px !important;',
      '  height: 24px !important;',
      '  font-size: 11px !important;',
      '}',
      '.pnq-nw-port, .pnq-nw-vlan, .pnq-nw-ipproto, .pnq-nw-proto, .pnq-nw-ver, .pnq-nw-sub, .pnq-nw-arg {',
      '  height: 24px !important;',
      '  font-size: 11px !important;',
      '}',
      '.pnq-nw-row select, .pnq-nw-row input { height: 24px !important; font-size: 11px !important; padding: 2px 5px !important; }',
      '.pnq-nw-row input[type="number"], .pnq-nw-adv input[type="number"] { -moz-appearance: textfield; appearance: textfield; }',
      '.pnq-nw-motion, .pnq-nw-inspector { margin-left: 0 !important; margin-right: 0 !important; }',
      '.pnq-nw-pause input[type="checkbox"] { accent-color: var(--pnq-primary-btn-bg, #3c708a); width: 13px; height: 13px; cursor: pointer; }',
      /* NW-BUG-03: Crisp button foreground contrast across Dark/Light/Solarized */
      '.pnq-nw-go { background: var(--pnq-primary-btn-bg, #3c708a) !important; color: #ffffff !important; border-color: var(--pnq-primary-btn-bg, #3c708a) !important; }',
      '.pnq-nw-go.pnq-nw-go--run { background: #b62324 !important; border-color: #da3633 !important; color: #ffffff !important; }',
      '.pnq-nw-head-acts { display: inline-flex; align-items: center; gap: 4px; margin-left: auto; }',
      '.pnq-nw-hbtn, .pnq-nw-mbtn {',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.16));',
      '  color: var(--pnq-panel-fg, #c9d1d9);',
      '  border: 1px solid var(--pnq-panel-border, #444c56);',
      '  border-radius: 4px;',
      '  font-size: 10px;',
      '  padding: 1px 6px;',
      '  cursor: pointer;',
      '  line-height: 1.4;',
      '}',
      '.pnq-nw-hbtn:hover, .pnq-nw-mbtn:hover { border-color: var(--pnq-accent, #3c708a); }',
      '.pnq-nw-hbtn.is-on, .pnq-nw-mbtn.is-on { background: var(--pnq-primary-btn-bg, #3c708a); color: #fff; border-color: var(--pnq-primary-btn-bg, #3c708a); }',
      '.pnq-nw-bundles { display: flex; align-items: center; gap: 5px; padding: 6px 10px 2px; flex-wrap: wrap; border-bottom: 1px solid var(--pnq-hover-bg, rgba(148,163,184,0.15)); }',
      '.pnq-nw-bundles span { font-size: 10px; color: var(--pnq-fg-dim, #8b949e); }',
      '.pnq-nw-eye { background: transparent; border: 1px solid var(--pnq-panel-border, #444c56); color: var(--pnq-panel-fg, #c9d1d9); border-radius: 4px; width: 20px; height: 20px; padding: 0; font-size: 11px; cursor: pointer; flex: 0 0 auto; }',
      '.pnq-nw-eye.is-muted { opacity: 0.45; border-style: dashed; }',
      '.pnq-nw-row-muted, .pnq-nw-row-muted + .pnq-nw-adv { opacity: 0.45; }',
      '.pnq-nw-row-invalid input, .pnq-nw-row-invalid select { border-color: #ef4444 !important; box-shadow: 0 0 0 1px rgba(239,68,68,0.45) !important; }',
      '.pnq-nw-row-err { color: #f87171; font-size: 10px; padding: 0 0 4px 22px; }',
      /* Live Active Flows telemetry table */
      '.pnq-nw-flows { margin: 4px 10px 6px; padding: 7px 8px; border: 1px solid var(--pnq-panel-border, #444c56); border-radius: 7px; background: var(--pnq-input-bg, rgba(13,17,23,0.55)); }',
      '.pnq-nw-flows-bar { display: flex; align-items: center; gap: 5px; margin-bottom: 6px; flex-wrap: wrap; }',
      '.pnq-nw-flows-bar strong { font-size: 11px; color: var(--pnq-fg-strong, #f0f6fc); margin-right: auto; }',
      '.pnq-nw-flows-q { width: 110px !important; height: 20px !important; font-size: 10px !important; padding: 1px 5px !important; border-radius: 4px; border: 1px solid var(--pnq-panel-border, #444c56); background: var(--pnq-panel-bg, #21262d); color: var(--pnq-panel-fg, #c9d1d9); }',
      '.pnq-nw-flows-list { max-height: 170px; overflow-y: auto; display: flex; flex-direction: column; gap: 4px; }',
      '.pnq-nw-flow-item { padding: 5px 6px; border: 1px solid var(--pnq-hover-bg, #30363d); border-radius: 5px; cursor: pointer; display: flex; flex-direction: column; gap: 2px; background: var(--pnq-panel-bg, rgba(33,38,45,0.75)); }',
      '.pnq-nw-flow-item:hover { border-color: var(--pnq-accent, #6ba3bf); }',
      '.pnq-nw-flow-top { display: flex; align-items: center; gap: 5px; font-size: 11px; }',
      '.pnq-nw-flow-dot { width: 7px; height: 7px; border-radius: 50%; flex: 0 0 auto; }',
      '.pnq-nw-flow-name { font-weight: 600; color: var(--pnq-fg-strong, #f0f6fc); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1 1 auto; }',
      '.pnq-nw-flow-rate { font-family: ui-monospace, Consolas, monospace; font-size: 10px; font-weight: 700; color: var(--pnq-accent, #6ba3bf); white-space: nowrap; }',
      '.pnq-nw-flow-meta { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; font-size: 9.5px; color: var(--pnq-fg-dim, #8b949e); }',
      '.pnq-nw-pill { padding: 0 4px; border-radius: 3px; font-weight: 600; font-size: 9px; border: 1px solid var(--pnq-panel-border, #444c56); }',
      '.pnq-nw-pill.warn { color: #fbbf24; border-color: rgba(245,158,11,0.55); background: rgba(245,158,11,0.12); }',
      '.pnq-nw-pill.alarm { color: #f87171; border-color: rgba(239,68,68,0.55); background: rgba(239,68,68,0.14); }',
      '.pnq-nw-pill.info { color: #38bdf8; border-color: rgba(56,189,248,0.45); background: rgba(56,189,248,0.12); }',
      '.pnq-nw-spark { width: 42px; height: 12px; flex: 0 0 auto; }',
      '.pnq-nw-sample-ln { font-family: ui-monospace, Consolas, monospace; font-size: 9.5px; color: var(--pnq-panel-fg, #c9d1d9); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }',
      '.pnq-nw-cluster-bar { padding: 2px 10px 4px; font-size: 10px; color: var(--pnq-fg-dim, #8b949e); display: flex; align-items: center; justify-content: space-between; gap: 6px; }',
      '.pnq-nw-prof-bar { display: flex; align-items: center; gap: 5px; padding: 4px 10px; border-top: 1px solid var(--pnq-hover-bg, #30363d); font-size: 10.5px; flex-wrap: wrap; }'
    ].join('\n');
    (document.head || document.documentElement).appendChild(st);
  }

  function canonicalFilterSig(spec) {
    if (!spec || typeof spec !== 'object') return '';
    var proto = String(spec.proto || '').trim().toLowerCase();
    if (proto === 'any') proto = '';
    var ipProto = spec.ip_proto == null ? '' : String(spec.ip_proto).trim();
    return [
      String(spec.preset || '').trim().toLowerCase(),
      String(spec.version || '').trim().toLowerCase(),
      String(spec.subtype || '').trim().toLowerCase(),
      String(spec.subtype_arg || '').trim().toLowerCase(),
      String(spec.src_ip || '').trim().toLowerCase(),
      String(spec.dst_ip || '').trim().toLowerCase(),
      spec.port == null ? '' : String(spec.port).trim(),
      spec.vlan_id == null ? '' : String(spec.vlan_id).trim(),
      ipProto,
      proto
    ].join('|');
  }

  function readRowFilterSpec(row) {
    var adv = row.nextElementSibling && row.nextElementSibling.classList.contains('pnq-nw-adv')
      ? row.nextElementSibling : null;
    var val = function (root, sel) {
      var el = root ? root.querySelector(sel) : null;
      return el && el.value != null ? String(el.value).trim() : '';
    };
    var ips = adv ? adv.querySelectorAll('.pnq-nw-ip') : [];
    return {
      preset: val(row, '.pnq-nw-preset'),
      version: val(row, '.pnq-nw-ver'),
      subtype: val(row, '.pnq-nw-sub'),
      subtype_arg: val(row, '.pnq-nw-arg'),
      src_ip: ips[0] && ips[0].value != null ? String(ips[0].value).trim() : '',
      dst_ip: ips[1] && ips[1].value != null ? String(ips[1].value).trim() : '',
      port: val(adv, '.pnq-nw-port'),
      vlan_id: val(adv, '.pnq-nw-vlan'),
      ip_proto: val(adv, '.pnq-nw-ipproto'),
      proto: val(adv, '.pnq-nw-proto')
    };
  }

  function syncActiveFilterMap(filters) {
    if (!Array.isArray(filters)) return;
    var next = new Map();
    var occ = Object.create(null);
    filters.forEach(function (spec, i) {
      if (!spec || typeof spec !== 'object') return;
      var fid = spec.id ? String(spec.id) : ('f' + i);
      var sig = canonicalFilterSig(spec);
      var n = occ[sig] || 0;
      occ[sig] = n + 1;
      next.set(fid, sig + '#' + n);
    });
    if (next.size > 0) activeFilterKeysByFid = next;
  }

  function rowFilterKeyMap(panel) {
    var map = new Map();
    var occ = Object.create(null);
    panel.querySelectorAll('.pnq-nw-row').forEach(function (row) {
      var sig = canonicalFilterSig(readRowFilterSpec(row));
      var n = occ[sig] || 0;
      occ[sig] = n + 1;
      map.set(row, sig + '#' + n);
    });
    return map;
  }

  function escapeCssAttr(val) {
    var s = String(val == null ? '' : val);
    if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') return CSS.escape(s);
    return s.replace(/["\\]/g, '\\$&');
  }

  function updateMuteCss() {
    var st = document.getElementById(MUTE_STYLE_ID);
    if (!st) {
      st = document.createElement('style');
      st.id = MUTE_STYLE_ID;
      (document.head || document.documentElement).appendChild(st);
    }
    var rules = [];
    mutedFilterIds.forEach(function (fidKey) {
      rules.push('.pnq-nw-row[data-pnq-fid="' + escapeCssAttr(fidKey) + '"] { opacity: 0.45; }');
    });
    st.textContent = rules.join('\n');
  }

  function syncRowMuteState(row, fidKey) {
    var muted = Boolean(fidKey) && mutedFilterIds.has(fidKey);
    var eye = row.querySelector('.pnq-nw-eye');
    if (eye) eye.classList.toggle('is-muted', muted);
    row.classList.toggle('pnq-nw-row-muted', muted);
  }

  function setNativeVal(el, val) {
    if (!el) return;
    el.value = String(val);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function validateAdvContainer(rowEl, advEl) {
    if (!rowEl || !advEl) return true;
    var errMsg = '';
    var ips = advEl.querySelectorAll('.pnq-nw-ip');
    var isValidIpOrCidr = function (raw) {
      var parts = raw.split('/');
      if (parts.length > 2) return false;
      var addr = parts[0];
      var pfx = parts.length === 2 ? parts[1] : null;
      if (addr.indexOf(':') >= 0) {
        if (!/^[0-9a-fA-F:]+$/.test(addr) || addr.indexOf(':::') >= 0 || !/[0-9a-fA-F]/.test(addr)) return false;
        if (pfx !== null && (!/^\d{1,3}$/.test(pfx) || Number(pfx) > 128)) return false;
        return true;
      }
      var octs = addr.split('.');
      if (octs.length !== 4) return false;
      for (var k = 0; k < 4; k++) {
        if (!/^\d{1,3}$/.test(octs[k]) || Number(octs[k]) > 255) return false;
      }
      if (pfx !== null && (!/^\d{1,2}$/.test(pfx) || Number(pfx) > 32)) return false;
      return true;
    };
    for (var i = 0; i < ips.length; i++) {
      var v = (ips[i].value || '').trim();
      if (v && !isValidIpOrCidr(v)) {
        errMsg = 'Invalid IP/CIDR: ' + v;
        break;
      }
    }
    var portEl = advEl.querySelector('.pnq-nw-port');
    if (!errMsg && portEl && portEl.value.trim() !== '') {
      var p = Number(portEl.value);
      if (!Number.isInteger(p) || p < 1 || p > 65535) errMsg = 'Port must be 1-65535';
    }
    var vlanEl = advEl.querySelector('.pnq-nw-vlan');
    if (!errMsg && vlanEl && vlanEl.value.trim() !== '') {
      var vl = Number(vlanEl.value);
      if (!Number.isInteger(vl) || vl < 1 || vl > 4094) errMsg = 'VLAN ID must be 1-4094';
    }
    var ipProtoEl = advEl.querySelector('.pnq-nw-ipproto');
    var l4El = advEl.querySelector('.pnq-nw-proto');
    if (!errMsg && ipProtoEl && ipProtoEl.value.trim() !== '') {
      var ipP = Number(ipProtoEl.value);
      if (!Number.isInteger(ipP) || ipP < 0 || ipP > 255) errMsg = 'IP proto must be 0-255';
      else if (l4El && l4El.value !== 'any') errMsg = 'Clear L4 proto when IP proto is set';
    }

    rowEl.classList.toggle('pnq-nw-row-invalid', !!errMsg);
    advEl.classList.toggle('pnq-nw-row-invalid', !!errMsg);
    var errNode = advEl.nextElementSibling && advEl.nextElementSibling.classList.contains('pnq-nw-row-err')
      ? advEl.nextElementSibling : null;
    if (errMsg) {
      if (!errNode) {
        errNode = document.createElement('div');
        errNode.className = 'pnq-nw-row-err';
        advEl.insertAdjacentElement('afterend', errNode);
      }
      errNode.textContent = errMsg;
    } else if (errNode) {
      errNode.remove();
    }
    return !errMsg;
  }

  function enhanceFilterRows(panel) {
    var rows = panel.querySelectorAll('.pnq-nw-row');
    var keyMap = rowFilterKeyMap(panel);
    rows.forEach(function (row) {
      var adv = row.nextElementSibling && row.nextElementSibling.classList.contains('pnq-nw-adv')
        ? row.nextElementSibling : null;

      // #17 Clearer placeholders
      if (adv) {
        var ips = adv.querySelectorAll('.pnq-nw-ip');
        if (ips[0] && ips[0].placeholder === 'src IP') ips[0].placeholder = 'src IP / CIDR';
        if (ips[1] && ips[1].placeholder === 'dst IP') ips[1].placeholder = 'dst IP / CIDR';
        var vl = adv.querySelector('.pnq-nw-vlan');
        if (vl) vl.placeholder = 'VLAN 1-4094';
        var ipP = adv.querySelector('.pnq-nw-ipproto');
        if (ipP) ipP.placeholder = '89 OSPF/47';

        if (!adv.dataset.pnqValBound) {
          adv.dataset.pnqValBound = '1';
          adv.addEventListener('input', function () { validateAdvContainer(row, adv); });
          adv.addEventListener('change', function () { validateAdvContainer(row, adv); });
        }
        validateAdvContainer(row, adv);
      }

      // #5 Per-filter mute Eye button keyed by stable expression signature (immune to row deletion shifts)
      var fidKey = keyMap.get(row) || '';
      row.setAttribute('data-pnq-fid', fidKey);
      if (!row.dataset.pnqKeyBound) {
        row.dataset.pnqKeyBound = '1';
        var onUserEdit = function (ev) {
          if (!ev || !ev.isTrusted) return;
          var prevKey = row.getAttribute('data-pnq-fid') || '';
          var nextKey = rowFilterKeyMap(panel).get(row) || '';
          if (prevKey && nextKey && prevKey !== nextKey && mutedFilterIds.has(prevKey)) {
            mutedFilterIds.delete(prevKey);
            mutedFilterIds.add(nextKey);
          }
          enhanceFilterRows(panel);
        };
        row.addEventListener('input', onUserEdit);
        row.addEventListener('change', onUserEdit);
        if (adv) {
          adv.addEventListener('input', onUserEdit);
          adv.addEventListener('change', onUserEdit);
        }
      }
      if (!row.querySelector('.pnq-nw-eye')) {
        var eye = document.createElement('button');
        eye.type = 'button';
        eye.className = 'pnq-nw-eye';
        eye.textContent = '👁';
        eye.title = 'Mute/unmute this filter visually without deleting it';
        var del = row.querySelector('.pnq-nw-del');
        if (del) row.insertBefore(eye, del);
        else row.appendChild(eye);

        eye.onclick = function (ev) {
          ev.stopPropagation();
          var curKey = row.getAttribute('data-pnq-fid') || '';
          if (!curKey) return;
          if (mutedFilterIds.has(curKey)) mutedFilterIds.delete(curKey);
          else mutedFilterIds.add(curKey);
          syncRowMuteState(row, curKey);
          updateMuteCss();
          renderFlows(panel);
        };
      }
      syncRowMuteState(row, fidKey);
    });
    updateMuteCss();
  }

  function applyQuickBundle(panel, specs) {
    var addBtn = panel.querySelector('.pnq-nw-add');
    if (!addBtn) return;
    // Remove extra existing rows beyond 1
    var safety = 0;
    while (panel.querySelectorAll('.pnq-nw-row').length > 1 && safety++ < 10) {
      var dels = panel.querySelectorAll('.pnq-nw-del');
      var lastDel = dels[dels.length - 1];
      if (!lastDel || lastDel.disabled) break;
      lastDel.click();
    }
    var ensureRows = function () {
      var rows = panel.querySelectorAll('.pnq-nw-row');
      if (rows.length < specs.length && !addBtn.disabled && safety++ < 12) {
        addBtn.click();
        setTimeout(ensureRows, 30);
        return;
      }
      var finalRows = panel.querySelectorAll('.pnq-nw-row');
      specs.forEach(function (sp, i) {
        var r = finalRows[i];
        if (!r) return;
        setNativeVal(r.querySelector('.pnq-nw-preset'), sp.preset);
        var colIn = r.querySelector('input[type="color"]');
        if (colIn && sp.color) setNativeVal(colIn, sp.color);
      });
      enhanceFilterRows(panel);
    };
    ensureRows();
  }

  function detectAlarm(sample) {
    if (!sample) return '';
    var p = String(sample.protocol || '').toLowerCase();
    var k = String(sample.kind || '').toLowerCase();
    if (p === 'tcp' && k === 'rst') return 'TCP RST';
    if (p === 'bgp' && k === 'notification') return 'BGP NOTIF';
    if (p.indexOf('icmp') >= 0 && (k.indexOf('unreach') >= 0 || k.indexOf('exceeded') >= 0)) return 'ICMP ERR';
    if ((p.indexOf('stp') >= 0 || p.indexOf('pvst') >= 0) && (k === 'tcn' || k === 'tc')) return 'STP TCN';
    return '';
  }

  function formatRate(rec) {
    if (flowUnit === 'kbps') {
      var k = Number(rec.kbps || 0);
      return k >= 1000 ? (k / 1000).toFixed(2) + ' Mbps' : k.toFixed(1) + ' Kbps';
    }
    return Number(rec.pps || 0).toFixed(1) + ' pps';
  }

  function sparklineSvg(hist, color) {
    var vals = hist && hist.length ? hist : [0];
    var max = Math.max(1, Math.max.apply(null, vals));
    var w = 42, h = 12;
    var pts = vals.map(function (v, idx) {
      var x = vals.length <= 1 ? w : (idx / (vals.length - 1)) * w;
      var y = h - 1 - (Math.min(max, v) / max) * (h - 2);
      return x.toFixed(1) + ',' + y.toFixed(1);
    }).join(' ');
    return '<svg class="pnq-nw-spark" viewBox="0 0 ' + w + ' ' + h + '"><polyline fill="none" stroke="' + (color || '#38bdf8') + '" stroke-width="1.4" points="' + pts + '"/></svg>';
  }

  function resolveClusterSummary() {
    var nodes = (window.PNQStore && window.PNQStore.state && window.PNQStore.state.nodes) || {};
    var keys = Object.keys(nodes);
    if (!keys.length) return 'Ready (Local TAPs)';
    var satCount = 0;
    for (var i = 0; i < keys.length; i++) {
      var h = Number(nodes[keys[i]].cluster_host || 0);
      if (h > 0 && Number(nodes[keys[i]].status) === 2) satCount++;
    }
    return satCount > 0 ? 'Cluster: Master TAPs + ' + satCount + ' Sat running' : 'Master Local TAPs';
  }

  function findEdgeElement(link) {
    if (!link) return null;
    var edges = document.querySelectorAll('.svelte-flow__edge[data-id]');
    var st = window.PNQStore && window.PNQStore.state && window.PNQStore.state.links;
    if (!st) return null;
    var srcId = link.src && link.src.node_id != null ? String(link.src.node_id) : '';
    var dstId = link.dst && link.dst.node_id != null ? String(link.dst.node_id) : '';
    for (var i = 0; i < edges.length; i++) {
      var id = edges[i].getAttribute('data-id');
      var rec = st[id];
      if (!rec) continue;
      if ((String(rec.source) === srcId && String(rec.target) === dstId) ||
          (String(rec.target) === srcId && String(rec.source) === dstId) ||
          (link.network_id != null && String(rec.netId) === String(link.network_id))) {
        return edges[i];
      }
    }
    return null;
  }

  function ingestWatchPayload(links, snap) {
    if (Array.isArray(links) && links.length) latestLinks = links;
    if (!snap || !snap.taps) return;
    latestSnap = snap;
    var nowMs = Date.now();
    var anyTraffic = false;
    var taps = snap.taps || {};
    var linkByTap = {};
    latestLinks.forEach(function (lk) { if (lk && lk.tap) linkByTap[lk.tap] = lk; });

    Object.keys(taps).forEach(function (tapName) {
      var lk = linkByTap[tapName] || { tap: tapName, src: { name: tapName, iface: '' }, dst: { name: '' } };
      var perFid = taps[tapName] || {};
      var tapDrop = (snap.drops && snap.drops[tapName]) || 0;
      var isCapped = Boolean(snap.capped && snap.capped[tapName]);

      var snapFids = Array.isArray(snap.filters) ? snap.filters : [];
      if (snapFids.length && typeof snapFids[0] === 'object') syncActiveFilterMap(snapFids);
      Object.keys(perFid).forEach(function (fid, sparseIdx) {
        var fPos = snapFids.length && typeof snapFids[0] !== 'object' ? snapFids.indexOf(fid) : sparseIdx;
        var fIdx = fPos >= 0 ? fPos : sparseIdx;
        var fKey = activeFilterKeysByFid.get(fid) || fid;
        var dirObj = perFid[fid] || {};
        var o = dirObj.out || {};
        var i = dirObj.in || {};
        var outPps = Number(o.pps || 0);
        var inPps = Number(i.pps || 0);
        var tot = Number(o.total || 0) + Number(i.total || 0);
        var kbps = Number(o.kbps || 0) + Number(i.kbps || 0);
        var best = (Number(o.last_ts || 0) >= Number(i.last_ts || 0)) ? o : i;
        var pps = outPps + inPps;
        if (pps > 0) anyTraffic = true;

        var key = tapName + '|' + fid;
        var cur = flowState.get(key) || {
          key: key, tap: tapName, fid: fid, fIdx: fIdx, fKey: fKey, link: lk,
          hist: [], peakPps: 0, peakKbps: 0, oneWaySince: 0, resetBase: 0
        };
        cur.fIdx = fIdx;
        cur.fKey = fKey;
        cur.link = lk;
        cur.pps = pps;
        cur.outPps = outPps;
        cur.inPps = inPps;
        cur.kbps = kbps;
        cur.total = Math.max(0, tot - cur.resetBase);
        cur.rawTotal = tot;
        cur.lastTs = Number(best.last_ts || 0);
        cur.sample = best.sample || null;
        cur.last = best.last || '';
        cur.alarm = detectAlarm(cur.sample);
        cur.vlan = cur.sample && cur.sample.vlan ? String(cur.sample.vlan) : '';
        cur.dscp = cur.sample && cur.sample.dscp ? String(cur.sample.dscp) : '';
        cur.drops = tapDrop;
        cur.capped = isCapped;

        // #1 Asymmetric 1-WAY detector (> 3s one direction active & reverse idle)
        var oneWay = (outPps > 0 && inPps === 0) || (inPps > 0 && outPps === 0);
        if (oneWay) {
          if (!cur.oneWaySince) cur.oneWaySince = nowMs;
          cur.oneWay = (nowMs - cur.oneWaySince) >= 3000;
          cur.oneWayDir = outPps > 0 ? '→' : '←';
        } else {
          cur.oneWaySince = 0;
          cur.oneWay = false;
        }

        cur.peakPps = Math.max(cur.peakPps, pps);
        cur.peakKbps = Math.max(cur.peakKbps, kbps);
        cur.hist.push(flowUnit === 'kbps' ? kbps : pps);
        if (cur.hist.length > 15) cur.hist.shift();
        flowState.set(key, cur);
      });
    });

    if (anyTraffic) lastTrafficAt = nowMs;

    // #9 Idle Auto-Stop Guard
    if (idleMinutes > 0 && watchStartedAt > 0 && (nowMs - lastTrafficAt) >= idleMinutes * 60000) {
      var stopBtn = document.querySelector('.pnq-nw-panel .pnq-nw-go--run');
      if (stopBtn) stopBtn.click();
    }

    var p = document.querySelector('.pnq-nw-panel');
    if (p) renderFlows(p);
  }

  function renderFlows(panel) {
    var box = panel.querySelector('#pnq-nw-flows-list');
    if (!box) return;
    var items = [];
    var rowColors = [];
    var rowColorByKey = new Map();
    panel.querySelectorAll('.pnq-nw-row').forEach(function (r) {
      var cb = r.querySelector('.pnq-nw-color');
      var c = (cb && cb.style.backgroundColor) || '#607d8b';
      rowColors.push(c);
      var k = r.getAttribute('data-pnq-fid') || '';
      if (k && !rowColorByKey.has(k)) rowColorByKey.set(k, c);
    });
    flowState.forEach(function (rec) {
      var fKey = rec.fKey || activeFilterKeysByFid.get(rec.fid) || rec.fid;
      if (mutedFilterIds.has(fKey)) return;
      var srcN = (rec.link.src && rec.link.src.name) || rec.tap;
      var dstN = (rec.link.dst && rec.link.dst.name) || 'Net';
      var lbl = srcN + ' ' + ((rec.link.src && rec.link.src.iface) || '') + ' ' + dstN + ' ' + ((rec.link.dst && rec.link.dst.iface) || '') + ' ' + (rec.last || '');
      if (flowQuery && lbl.toLowerCase().indexOf(flowQuery.toLowerCase()) < 0) return;
      items.push(rec);
    });

    items.sort(function (a, b) {
      if (flowSort === 'alarms') {
        var aa = (a.alarm ? 4 : 0) + (a.oneWay ? 2 : 0) + (a.drops > 0 ? 1 : 0);
        var bb = (b.alarm ? 4 : 0) + (b.oneWay ? 2 : 0) + (b.drops > 0 ? 1 : 0);
        if (bb !== aa) return bb - aa;
      } else if (flowSort === 'total') {
        if (b.total !== a.total) return b.total - a.total;
      }
      return (b.pps - a.pps) || (b.total - a.total);
    });

    if (!items.length) {
      box.innerHTML = '<div style="font-size:10px;color:var(--pnq-fg-dim,#8b949e);padding:4px 2px;">Start capture or send traffic to see live flows.</div>';
      return;
    }

    var escHtml = function (s) {
      return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
        return c === '&' ? '&amp;' : c === '<' ? '&lt;' : c === '>' ? '&gt;' : c === '"' ? '&quot;' : '&#39;';
      });
    };
    box.innerHTML = '';
    items.slice(0, 24).forEach(function (rec) {
      var fKey = rec.fKey || activeFilterKeysByFid.get(rec.fid) || rec.fid;
      var rawCol = String(rowColorByKey.get(fKey) || rowColors[rec.fIdx] || '#38bdf8');
      var col = /^(?:#[0-9a-fA-F]{3,8}|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+))?\s*\))$/.test(rawCol.trim()) ? rawCol.trim() : '#38bdf8';
      var srcStr = ((rec.link.src && rec.link.src.name) || rec.tap) + (rec.link.src && rec.link.src.iface ? ' ' + rec.link.src.iface : '');
      var dstStr = ((rec.link.dst && rec.link.dst.name) || 'Net') + (rec.link.dst && rec.link.dst.iface ? ' ' + rec.link.dst.iface : '');
      var ageSec = rec.lastTs > 0 ? Math.max(0, Math.round((Date.now() / 1000) - rec.lastTs)) + 's' : '-';
      var row = document.createElement('div');
      row.className = 'pnq-nw-flow-item';

      var badges = [];
      if (rec.oneWay) badges.push('<span class="pnq-nw-pill warn">1-WAY ' + escHtml(rec.oneWayDir) + '</span>');
      if (rec.alarm) badges.push('<span class="pnq-nw-pill alarm">' + escHtml(rec.alarm) + '</span>');
      if (rec.vlan) badges.push('<span class="pnq-nw-pill info">VLAN ' + escHtml(rec.vlan) + '</span>');
      if (rec.dscp) badges.push('<span class="pnq-nw-pill info">DSCP ' + escHtml(rec.dscp) + '</span>');
      if (rec.drops > 0) badges.push('<span class="pnq-nw-pill alarm">DROP +' + escHtml(rec.drops) + '</span>');
      if (rec.capped) badges.push('<span class="pnq-nw-pill warn">Flood capped</span>');

      row.innerHTML =
        '<div class="pnq-nw-flow-top">' +
          '<span class="pnq-nw-flow-dot" style="background:' + col + '"></span>' +
          '<span class="pnq-nw-flow-name">' + escHtml(srcStr) + ' ↔ ' + escHtml(dstStr) + '</span>' +
          sparklineSvg(rec.hist, col) +
          '<span class="pnq-nw-flow-rate">' + escHtml(formatRate(rec)) + '</span>' +
        '</div>' +
        '<div class="pnq-nw-flow-meta">' +
          '<span>' + escHtml(rec.total) + ' pkts · peak ' + escHtml(flowUnit === 'kbps' ? rec.peakKbps.toFixed(1) + 'K' : rec.peakPps.toFixed(1)) + ' · ' + escHtml(ageSec) + '</span>' +
          badges.join('') +
          '<button type="button" class="pnq-nw-mbtn pnq-nw-inspect-btn" style="margin-left:auto" title="Open in Protocol Inspector">Inspect</button>' +
        '</div>' +
        (rec.last ? '<div class="pnq-nw-sample-ln">' + escHtml(rec.last) + '</div>' : '');

      row.onclick = function (ev) {
        if (ev.target && ev.target.closest && ev.target.closest('.pnq-nw-inspect-btn')) return;
        var edge = findEdgeElement(rec.link);
        if (edge) {
          edge.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'center' });
          edge.classList.add('pnq-nw-pick-link');
          setTimeout(function () { edge.classList.remove('pnq-nw-pick-link'); }, 1800);
        }
      };

      var insp = row.querySelector('.pnq-nw-inspect-btn');
      if (insp) {
        insp.onclick = function (ev) {
          ev.stopPropagation();
          var srcId = rec.link && rec.link.src && rec.link.src.node_id != null ? String(rec.link.src.node_id) : '';
          var dstId = rec.link && rec.link.dst && rec.link.dst.node_id != null ? String(rec.link.dst.node_id) : '';
          var netId = rec.link && rec.link.network_id != null ? String(rec.link.network_id) : '';
          var protoGuess = String((rec.sample && rec.sample.protocol) || '').toLowerCase();
          if (srcId && dstId) {
            var a = document.createElement('a');
            a.className = 'action-protoinspect';
            a.href = 'javascript:void(0)';
            a.setAttribute('data-src', srcId);
            a.setAttribute('data-dst', dstId);
            if (netId) a.setAttribute('data-netid', netId);
            if (/^(bgp|ospf|eigrp|isis|stp|gre)$/.test(protoGuess)) a.setAttribute('data-proto', protoGuess);
            a.style.display = 'none';
            document.body.appendChild(a);
            a.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
            setTimeout(function () { if (a.parentNode) a.remove(); }, 2000);
          } else {
            window.open('/pnq-prototrace.php?network_id=' + encodeURIComponent(netId), '_blank');
          }
        };
      }
      box.appendChild(row);
    });
  }

  function enhancePanel(panel) {
    if (!panel || panel.dataset.pnqNwEnhanced === '1') return;
    panel.dataset.pnqNwEnhanced = '1';
    ensureCss();

    // Restore Docked state (#15)
    try {
      if (localStorage.getItem(DOCK_KEY) === '1') panel.classList.add('pnq-nw-docked');
    } catch (_) {}

    // Track drag so quickbar-safe top clamping always holds
    var head = panel.querySelector('.pnq-nw-head');
    if (head) {
      head.addEventListener('pointerdown', function () {
        if (!panel.classList.contains('pnq-nw-docked')) panel.dataset.pnqDragged = '1';
      });
      if (!window.__pnqNwGlobalClampBound) {
        window.__pnqNwGlobalClampBound = true;
        window.addEventListener('pointerup', function () {
          document.querySelectorAll('.pnq-nw-panel').forEach(function (p) {
            if (p.dataset.pnqDragged === '1' && parseFloat(p.style.top || '99') < 62) {
              p.style.top = '64px';
            }
          });
        });
      }

      // Add ⇄ Dock button next to Close ×
      var xBtn = head.querySelector('.pnq-nw-x');
      var acts = document.createElement('span');
      acts.className = 'pnq-nw-head-acts';
      var dockBtn = document.createElement('button');
      dockBtn.type = 'button';
      dockBtn.className = 'pnq-nw-hbtn';
      var syncDock = function () {
        var on = panel.classList.contains('pnq-nw-docked');
        dockBtn.textContent = on ? 'Float' : '⇄ Dock';
        dockBtn.classList.toggle('is-on', on);
      };
      syncDock();
      dockBtn.onclick = function (ev) {
        ev.stopPropagation();
        var next = !panel.classList.contains('pnq-nw-docked');
        panel.classList.toggle('pnq-nw-docked', next);
        if (next) delete panel.dataset.pnqDragged;
        try { localStorage.setItem(DOCK_KEY, next ? '1' : '0'); } catch (_) {}
        syncDock();
      };
      acts.appendChild(dockBtn);
      if (xBtn) {
        head.insertBefore(acts, xBtn);
        acts.appendChild(xBtn);
      } else {
        head.appendChild(acts);
      }
    }

    // Quick Debug Bundles Strip
    var body = panel.querySelector('.pnq-nw-body');
    if (body && !panel.querySelector('.pnq-nw-bundles')) {
      var bun = document.createElement('div');
      bun.className = 'pnq-nw-bundles';
      bun.innerHTML = '<span>Bundles:</span>';
      [
        ['OSPF+BGP', [{ preset: 'ospf', color: '#ff9800' }, { preset: 'bgp', color: '#2196f3' }]],
        ['STP+CDP+LLDP', [{ preset: 'stp', color: '#9c27b0' }, { preset: 'cdp', color: '#ff5722' }, { preset: 'lldp', color: '#26a69a' }]],
        ['ARP+ICMP', [{ preset: 'arp', color: '#795548' }, { preset: 'icmp', color: '#4caf50' }]],
      ].forEach(function (item) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'pnq-nw-mbtn';
        b.textContent = item[0];
        b.onclick = function () { applyQuickBundle(panel, item[1]); };
        bun.appendChild(b);
      });
      panel.insertBefore(bun, body);
    }

    // #7 Cluster Transparency + #9 Idle Auto-Stop + #8 JSON Profiles bar
    var statusEl = panel.querySelector('.pnq-nw-status');
    if (statusEl && !panel.querySelector('.pnq-nw-cluster-bar')) {
      var cbar = document.createElement('div');
      cbar.className = 'pnq-nw-cluster-bar';
      var cTxt = document.createElement('span');
      cTxt.textContent = resolveClusterSummary();
      var idleSel = document.createElement('select');
      idleSel.className = 'pnq-nw-mbtn';
      idleSel.title = 'Idle auto-stop timeout';
      [['0', 'Auto-Stop: Off'], ['5', 'Auto-Stop: 5m'], ['15', 'Auto-Stop: 15m']].forEach(function (opt) {
        var o = document.createElement('option');
        o.value = opt[0]; o.textContent = opt[1];
        if (String(idleMinutes) === opt[0]) o.selected = true;
        idleSel.appendChild(o);
      });
      idleSel.onchange = function () {
        idleMinutes = parseInt(idleSel.value, 10) || 0;
        try { localStorage.setItem(IDLE_KEY, String(idleMinutes)); } catch (_) {}
      };
      cbar.append(cTxt, idleSel);
      statusEl.insertAdjacentElement('beforebegin', cbar);
    }

    // #8 Save / Load JSON Filter Profiles
    var foot = panel.querySelector('.pnq-nw-foot');
    if (foot && !panel.querySelector('.pnq-nw-prof-bar')) {
      var pbar = document.createElement('div');
      pbar.className = 'pnq-nw-prof-bar';
      var expBtn = document.createElement('button');
      expBtn.type = 'button'; expBtn.className = 'pnq-nw-mbtn'; expBtn.textContent = 'Save Profile';
      expBtn.onclick = function () {
        var raw = localStorage.getItem('pnq.canvasflow.watch') || '[]';
        var profs = {};
        try { profs = JSON.parse(localStorage.getItem(PROFILES_KEY) || '{}'); } catch (_) {}
        var name = window.prompt('Profile name (or copy JSON):\n' + raw, 'Debug-Set-1');
        if (name && name.trim()) {
          try {
            profs[name.trim()] = JSON.parse(raw);
            localStorage.setItem(PROFILES_KEY, JSON.stringify(profs));
          } catch (e) {
            window.alert('Current watch filter JSON is invalid: ' + (e && e.message ? e.message : e));
          }
        }
      };
      var impBtn = document.createElement('button');
      impBtn.type = 'button'; impBtn.className = 'pnq-nw-mbtn'; impBtn.textContent = 'Load JSON';
      impBtn.onclick = function () {
        var profs = {};
        try { profs = JSON.parse(localStorage.getItem(PROFILES_KEY) || '{}'); } catch (_) {}
        var hint = Object.keys(profs).length ? 'Saved: ' + Object.keys(profs).join(', ') + '\nOr paste filter JSON array:' : 'Paste filter JSON array:';
        var val = window.prompt(hint, '');
        if (!val) return;
        try {
          var arr = profs[val.trim()] || JSON.parse(val);
          if (Array.isArray(arr) && arr.length) {
            applyQuickBundle(panel, arr.slice(0, 6));
          }
        } catch (_) {}
      };
      pbar.append(expBtn, impBtn);
      foot.insertAdjacentElement('afterend', pbar);
    }

    // Live Active Flows telemetry container (#1, #2, #3, #4, #6, #10, #12, #13, #14)
    if (!panel.querySelector('#pnq-nw-flows')) {
      var flows = document.createElement('div');
      flows.id = 'pnq-nw-flows';
      flows.className = 'pnq-nw-flows';
      flows.innerHTML =
        '<div class="pnq-nw-flows-bar">' +
          '<strong>Live Active Flows</strong>' +
          '<input id="pnq-nw-flow-q" class="pnq-nw-flows-q" placeholder="Filter node/if...">' +
          '<button type="button" id="pnq-nw-unit-btn" class="pnq-nw-mbtn">' + (flowUnit === 'kbps' ? 'Kbps' : 'PPS') + '</button>' +
          '<button type="button" id="pnq-nw-sort-btn" class="pnq-nw-mbtn">Sort: PPS</button>' +
          '<button type="button" id="pnq-nw-reset-btn" class="pnq-nw-mbtn">Reset</button>' +
          '<button type="button" id="pnq-nw-copy-btn" class="pnq-nw-mbtn">Copy</button>' +
        '</div>' +
        '<div id="pnq-nw-flows-list" class="pnq-nw-flows-list"></div>';
      var statusNode = panel.querySelector('.pnq-nw-status');
      if (statusNode) statusNode.insertAdjacentElement('beforebegin', flows);
      else panel.appendChild(flows);

      flows.querySelector('#pnq-nw-flow-q').oninput = function (e) {
        flowQuery = e.target.value || '';
        renderFlows(panel);
      };
      flows.querySelector('#pnq-nw-unit-btn').onclick = function (e) {
        flowUnit = flowUnit === 'kbps' ? 'pps' : 'kbps';
        e.target.textContent = flowUnit === 'kbps' ? 'Kbps' : 'PPS';
        try { localStorage.setItem(UNIT_KEY, flowUnit); } catch (_) {}
        renderFlows(panel);
      };
      var sortModes = ['pps', 'total', 'alarms'];
      flows.querySelector('#pnq-nw-sort-btn').onclick = function (e) {
        flowSort = sortModes[(sortModes.indexOf(flowSort) + 1) % sortModes.length];
        e.target.textContent = 'Sort: ' + flowSort.toUpperCase();
        renderFlows(panel);
      };
      flows.querySelector('#pnq-nw-reset-btn').onclick = function () {
        flowState.forEach(function (rec) {
          rec.resetBase = rec.rawTotal || 0;
          rec.total = 0; rec.peakPps = 0; rec.peakKbps = 0; rec.hist = [];
        });
        renderFlows(panel);
      };
      flows.querySelector('#pnq-nw-copy-btn').onclick = function (e) {
        var lines = [];
        flowState.forEach(function (rec) {
          var s = (rec.link.src && rec.link.src.name) || rec.tap;
          var d = (rec.link.dst && rec.link.dst.name) || 'Net';
          lines.push(s + ' <-> ' + d + ' | ' + formatRate(rec) + ' | total=' + rec.total + (rec.last ? ' | ' + rec.last : ''));
        });
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(lines.join('\n')).catch(function () {});
        }
        e.target.textContent = 'Copied!';
        setTimeout(function () { e.target.textContent = 'Copy'; }, 1200);
      };
      renderFlows(panel);
    }

    enhanceFilterRows(panel);
    if (typeof MutationObserver !== 'undefined') {
      var nwRowTimer = 0;
      new MutationObserver(function () {
        if (nwRowTimer) return;
        nwRowTimer = setTimeout(function () { nwRowTimer = 0; enhanceFilterRows(panel); }, 60);
      }).observe(panel.querySelector('.pnq-nw-body') || panel, { childList: true });
    }
  }

  // Intercept /pnq-linkwatch.php responses passively (feeds Live Active Flows + #5 Per-Filter Mute)
  var origFetch = window.fetch;
  if (typeof origFetch === 'function') {
    window.fetch = function (input, init) {
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      if (url.indexOf('/pnq-linkwatch.php') >= 0 && init && typeof init.body === 'string') {
        try {
          var reqBody = JSON.parse(init.body);
          if (reqBody && reqBody.action === 'start' && Array.isArray(reqBody.filters)) {
            syncActiveFilterMap(reqBody.filters);
          }
        } catch (_) {}
      }
      var p = origFetch.apply(this, arguments);
      if (url.indexOf('/pnq-linkwatch.php') < 0) return p;
      return p.then(function (resp) {
        if (!resp || !resp.ok) return resp;
        return resp.clone().json().then(function (j) {
          if (!j) return resp;
          if (j.status === 'started') {
            watchStartedAt = Date.now();
            lastTrafficAt = watchStartedAt;
          } else if (j.status === 'stopped') {
            watchStartedAt = 0;
          }
          if (Array.isArray(j.links) || j.snapshot) {
            ingestWatchPayload(j.links || null, j.snapshot || null);
          }
          if (mutedFilterIds.size > 0 && j.snapshot && j.snapshot.taps) {
            var taps = j.snapshot.taps;
            var changed = false;
            Object.keys(taps).forEach(function (t) {
              Object.keys(taps[t]).forEach(function (fid) {
                var fKey = activeFilterKeysByFid.get(fid) || fid;
                if (mutedFilterIds.has(fKey)) {
                  delete taps[t][fid];
                  changed = true;
                }
              });
            });
            if (changed) {
              var newHdrs = new Headers(resp.headers);
              newHdrs.delete('content-length');
              newHdrs.delete('content-encoding');
              return new Response(JSON.stringify(j), { status: resp.status, statusText: resp.statusText, headers: newHdrs });
            }
          }
          return resp;
        }).catch(function () { return resp; });
      });
    };
  }

  // NW-BUG-05: Instant sendBeacon cleanup when tab closes while watch is active
  window.addEventListener('pagehide', function () {
    var running = Boolean(document.querySelector('.pnq-nw-go--run'));
    if (running && navigator.sendBeacon) {
      try {
        navigator.sendBeacon('/pnq-linkwatch.php', new Blob([JSON.stringify({ action: 'stop' })], { type: 'application/json' }));
      } catch (_) {}
    }
  });

  // #11 Auto-Pick Up Newly Booted Routers when "Watch All nodes" is running
  function bindNodeBootWatcher() {
    if (!window.PNQStore || typeof window.PNQStore.subscribe !== 'function') return;
    window.PNQStore.subscribe(function () {
      var nodes = (window.PNQStore.state && window.PNQStore.state.nodes) || {};
      var runCnt = 0;
      Object.keys(nodes).forEach(function (k) { if (Number(nodes[k].status) === 2) runCnt++; });
      if (knownRunningCount >= 0 && runCnt > knownRunningCount && !rearmBusy) {
        var panel = document.querySelector('.pnq-nw-panel');
        var isRunning = panel && panel.querySelector('.pnq-nw-go--run');
        var pickText = panel && panel.querySelector('.pnq-nw-nodes-label') && panel.querySelector('.pnq-nw-nodes-label').textContent;
        if (isRunning && pickText && pickText.indexOf('All nodes') >= 0) {
          rearmBusy = true;
          var btn = panel.querySelector('.pnq-nw-go--run');
          if (btn) {
            btn.click();
            setTimeout(function () {
              var goBtn = panel.querySelector('.pnq-nw-go');
              if (goBtn) goBtn.click();
              setTimeout(function () { rearmBusy = false; }, 1000);
            }, 350);
          } else {
            rearmBusy = false;
          }
        }
      }
      knownRunningCount = runCnt;
    });
  }

  function scan() {
    ensureCss();
    var panel = document.querySelector('.pnq-nw-panel');
    if (panel) enhancePanel(panel);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
      scan();
      bindNodeBootWatcher();
    });
  } else {
    scan();
    bindNodeBootWatcher();
  }

  if (typeof MutationObserver !== 'undefined') {
    var nwScanTimer = 0;
    new MutationObserver(function () {
      if (nwScanTimer) return;
      nwScanTimer = setTimeout(function () { nwScanTimer = 0; scan(); }, 60);
    }).observe(document.documentElement, { childList: true, subtree: true });
  }

  window.__pnqNwEnhancer = {
    version: '1.0.0',
    ingestMock: ingestWatchPayload,
    getFlows: function () { return Array.from(flowState.values()); },
    validatePanel: function () {
      var p = document.querySelector('.pnq-nw-panel');
      if (p) enhanceFilterRows(p);
      return p ? !p.querySelector('.pnq-nw-row-invalid') : false;
    },
    setUnit: function (u) {
      flowUnit = u === 'kbps' ? 'kbps' : 'pps';
      var b = document.getElementById('pnq-nw-unit-btn');
      if (b) b.textContent = flowUnit === 'kbps' ? 'Kbps' : 'PPS';
      var p = document.querySelector('.pnq-nw-panel');
      if (p) renderFlows(p);
    },
  };
})();
