/* pnetlab-topology-overlays-enhancements.js — Universal Topology Overlays Fixes & Enhancements
 * Maintained in Azam/Patches/ for any PNetLab VM (Dark, Light, Solarized Light & High-Contrast themes,
 * standalone or cluster, Chrome & Firefox, any .deb release).
 * Fixes:
 *   - OV-BUG-01 / OV-V2-BUG-03: top >= 58px clearance, viewport clamp, Maximize & Escape close
 *   - OV-BUG-04 / OV-V2-BUG-01: Root refresh syncs BOTH added & stopped nodes
 *   - OV-V2-BUG-02: Clear resets latestResult; open Paths/Costs drawer live-updates on overlay switch
 *   - OV-BUG-05 / OV-V2-BUG-04: Theme-var CSS supporting Light + Solarized Light + Dark uniformly
 */
(function () {
  'use strict';
  if (window.__pnqOvEnhancerLoaded) return;
  window.__pnqOvEnhancerLoaded = true;

  var STYLE_ID = 'pnq-ov-azam-css';
  var ENH_MARKER = '/* AZAM-PATCH:OV-UI */';
  var latestResult = null;
  var latestProto = '';
  var activeChip = 'ALL';
  var activeQuery = '';
  var ovMo = null;
  var ovScanning = false;

  function ensureCss() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      ENH_MARKER,
      /* OV-BUG-01: Clear .pnq-undo-bar & #pnq-nh-pill at top-right */
      '.pnq-ov-panel:not([data-pnq-dragged="1"]):not(.pnq-ov-max) { top: 58px !important; max-height: calc(100vh - 82px) !important; z-index: 100068 !important; }',
      '.pnq-ov-panel { width: 320px !important; max-width: calc(100vw - 24px) !important; }',
      '.pnq-ov-panel.pnq-ov-max { left: 16px !important; top: 58px !important; right: 16px !important; width: auto !important; max-width: none !important; max-height: calc(100vh - 76px) !important; z-index: 100068 !important; }',
      '.pnq-ov-p-hacts { display: inline-flex; align-items: center; gap: 4px; margin-left: auto; }',
      '.pnq-ov-p-maxbtn {',
      '  cursor: pointer; background: transparent; color: inherit; border: 1px solid var(--pnq-panel-border, #444c56);',
      '  border-radius: 5px; padding: 0 5px; font-size: 11px; line-height: 18px;',
      '}',
      '.pnq-ov-p-maxbtn:hover { border-color: var(--pnq-accent, #38bdf8); }',
      /* Root refresh button */
      '.pnq-ov-root-ref {',
      '  flex: 0 0 auto; height: 26px; padding: 0 7px; border-radius: 6px; cursor: pointer;',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.16)); color: var(--pnq-chip-fg, #e6edf3);',
      '  border: 1px solid var(--pnq-panel-border, #444c56); font-size: 12px; line-height: 1;',
      '}',
      '.pnq-ov-root-ref:hover { border-color: var(--pnq-accent, #38bdf8); color: var(--pnq-accent, #38bdf8); }',
      /* Picker live search + protocol filter chips */
      '.pnq-ov-enh-pick { margin: 6px 0 4px; display: flex; flex-direction: column; gap: 5px; }',
      '.pnq-ov-q-row { display: flex; align-items: center; gap: 6px; }',
      '.pnq-ov-q {',
      '  flex: 1 1 auto; min-width: 0; height: 25px; padding: 2px 8px; border-radius: 6px; font-size: 11px;',
      '  background: var(--pnq-input-bg, #0d1117); color: var(--pnq-chip-fg, #e6edf3);',
      '  border: 1px solid var(--pnq-panel-border, #444c56);',
      '}',
      '.pnq-ov-q-cnt { font-size: 10px; color: var(--pnq-fg-dim, #8b949e); white-space: nowrap; }',
      '.pnq-ov-chips { display: flex; gap: 4px; flex-wrap: wrap; }',
      '.pnq-ov-chip {',
      '  padding: 1px 7px; border-radius: 999px; font-size: 10px; font-weight: 600; cursor: pointer;',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.14)); color: var(--pnq-panel-fg, #c9d1d9);',
      '  border: 1px solid var(--pnq-panel-border, #444c56);',
      '}',
      '.pnq-ov-chip.is-on { background: var(--pnq-primary-btn-bg, #3c708a); color: #fff; border-color: var(--pnq-primary-btn-bg, #3c708a); }',
      '.pnq-ov-p-prow.pnq-ov-enh-hide { display: none !important; }',
      /* Legend distance drawer + export buttons */
      '.pnq-ov-acts { display: flex; gap: 5px; flex-wrap: wrap; margin-top: 6px; }',
      '.pnq-ov-act {',
      '  padding: 2px 8px; border-radius: 5px; font-size: 10.5px; cursor: pointer;',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.14)); color: var(--pnq-chip-fg, #e6edf3);',
      '  border: 1px solid var(--pnq-panel-border, #444c56);',
      '}',
      '.pnq-ov-act:hover { border-color: var(--pnq-accent, #38bdf8); }',
      '.pnq-ov-dist {',
      '  margin-top: 6px; padding: 6px 8px; border-radius: 6px; font-size: 10.5px; max-height: 140px; overflow-y: auto;',
      '  background: var(--pnq-input-bg, #0d1117); border: 1px solid var(--pnq-panel-border, #444c56);',
      '  font-family: ui-monospace, "SF Mono", Menlo, monospace;',
      '}',
      '.pnq-ov-dist-row { display: flex; justify-content: space-between; gap: 8px; padding: 1px 0; }',
      /* OV-V2-BUG-04: Theme-variable based Light & Solarized Light readability */
      'body:not(.pnq-dark) .pnq-ov-panel.pnq-eve-panel-shell, html.pnq-light .pnq-ov-panel.pnq-eve-panel-shell, .pnq-theme-light .pnq-ov-panel.pnq-eve-panel-shell { background: var(--pnq-panel-bg, #ffffff) !important; color: var(--pnq-panel-fg, #1f2328) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'body:not(.pnq-dark) .pnq-ov-p-head.pnq-eve-shell-header, html.pnq-light .pnq-ov-p-head.pnq-eve-shell-header, .pnq-theme-light .pnq-ov-p-head.pnq-eve-shell-header { background: var(--pnq-head-bg, #f1f5f9) !important; border-bottom-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'body:not(.pnq-dark) .pnq-ov-p-title, body:not(.pnq-dark) .pnq-ov-p-legtitle, html.pnq-light .pnq-ov-p-title, html.pnq-light .pnq-ov-p-legtitle, .pnq-theme-light .pnq-ov-p-title, .pnq-theme-light .pnq-ov-p-legtitle { color: var(--pnq-fg-strong, #0f172a) !important; }',
      'body:not(.pnq-dark) .pnq-ov-p-warn, body:not(.pnq-dark) .pnq-ov-p-off, body:not(.pnq-dark) .pnq-ov-p-reason, body:not(.pnq-dark) .pnq-ov-p-offhead,',
      'html.pnq-light .pnq-ov-p-warn, html.pnq-light .pnq-ov-p-off, html.pnq-light .pnq-ov-p-reason, html.pnq-light .pnq-ov-p-offhead,',
      '.pnq-theme-light .pnq-ov-p-warn, .pnq-theme-light .pnq-ov-p-off, .pnq-theme-light .pnq-ov-p-reason, .pnq-theme-light .pnq-ov-p-offhead { color: #9a5b00 !important; }',
      'body:not(.pnq-dark) .pnq-ov-p-ok, html.pnq-light .pnq-ov-p-ok, .pnq-theme-light .pnq-ov-p-ok { color: #15803d !important; }',
      'body:not(.pnq-dark) .pnq-ov-p-hint, body:not(.pnq-dark) .pnq-ov-p-pmeta, body:not(.pnq-dark) .pnq-ov-p-note, body:not(.pnq-dark) .pnq-ov-q-cnt,',
      'html.pnq-light .pnq-ov-p-hint, html.pnq-light .pnq-ov-p-pmeta, html.pnq-light .pnq-ov-p-note, html.pnq-light .pnq-ov-q-cnt,',
      '.pnq-theme-light .pnq-ov-p-hint, .pnq-theme-light .pnq-ov-p-pmeta, .pnq-theme-light .pnq-ov-p-note, .pnq-theme-light .pnq-ov-q-cnt { color: var(--pnq-fg-dim, #475569) !important; }',
      'body:not(.pnq-dark) .pnq-ov-q, body:not(.pnq-dark) .pnq-ov-dist, body:not(.pnq-dark) .pnq-ov-panel select,',
      'html.pnq-light .pnq-ov-q, html.pnq-light .pnq-ov-dist, html.pnq-light .pnq-ov-panel select,',
      '.pnq-theme-light .pnq-ov-q, .pnq-theme-light .pnq-ov-dist, .pnq-theme-light .pnq-ov-panel select { background: var(--pnq-input-bg, #ffffff) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'body:not(.pnq-dark) .pnq-ov-p-prow, body:not(.pnq-dark) .pnq-ov-chip, body:not(.pnq-dark) .pnq-ov-act, body:not(.pnq-dark) .pnq-ov-root-ref, body:not(.pnq-dark) .pnq-ov-p-back, body:not(.pnq-dark) .pnq-ov-p-clear, body:not(.pnq-dark) .pnq-ov-p-swap, body:not(.pnq-dark) .pnq-ov-p-legfoot button,',
      'html.pnq-light .pnq-ov-p-prow, html.pnq-light .pnq-ov-chip, html.pnq-light .pnq-ov-act, html.pnq-light .pnq-ov-root-ref, html.pnq-light .pnq-ov-p-back, html.pnq-light .pnq-ov-p-clear, html.pnq-light .pnq-ov-p-swap, html.pnq-light .pnq-ov-p-legfoot button,',
      '.pnq-theme-light .pnq-ov-p-prow, .pnq-theme-light .pnq-ov-chip, .pnq-theme-light .pnq-ov-act, .pnq-theme-light .pnq-ov-root-ref, .pnq-theme-light .pnq-ov-p-back, .pnq-theme-light .pnq-ov-p-clear, .pnq-theme-light .pnq-ov-p-swap, .pnq-theme-light .pnq-ov-p-legfoot button { background: var(--pnq-hover-bg, #f8fafc) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .pnq-ov-panel.pnq-eve-panel-shell { background: #fdf6e3 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .pnq-ov-p-head.pnq-eve-shell-header { background: #eee8d5 !important; border-bottom-color: #d6ceb6 !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .pnq-ov-q, html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .pnq-ov-dist, html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .pnq-ov-panel select { background: #fdf6e3 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .pnq-ov-p-prow, html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .pnq-ov-chip, html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .pnq-ov-act, html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .pnq-ov-root-ref, html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .pnq-ov-p-clear { background: #eee8d5 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'body:not(.pnq-dark) .pnq-ov-p-x, html.pnq-light .pnq-ov-p-x, .pnq-theme-light .pnq-ov-p-x { color: var(--pnq-fg-dim, #334155) !important; }',
      'body:not(.pnq-dark) .pnq-ov-p-x:hover, html.pnq-light .pnq-ov-p-x:hover, .pnq-theme-light .pnq-ov-p-x:hover { color: var(--pnq-fg-strong, #0f172a) !important; }'
    ].join('\n');
    (document.head || document.documentElement).appendChild(st);
  }

  function protoToken(meta) {
    var m = String(meta || '').trim().toUpperCase();
    if (!m) return '';
    if (m.indexOf('OSPF') >= 0 || /^O(\b|\*|\s|\/)/.test(m)) return 'O';
    if (m.indexOf('BGP') >= 0 || /^B(\b|\*|\s)/.test(m)) return 'B';
    if (m.indexOf('EIGRP') >= 0 || /^D(\b|\*|\s)/.test(m)) return 'D';
    if (m.indexOf('STATIC') >= 0 || /^S(\b|\*|\s)/.test(m)) return 'S';
    if (m.indexOf('DIRECT') >= 0 || m.indexOf('CONN') >= 0 || /^C(\b|\s)/.test(m)) return 'C';
    return '';
  }

  function applyPickerFilter(panel) {
    if (!panel) return;
    var list = panel.querySelector('.pnq-ov-p-list');
    if (!list) return;
    var rows = list.querySelectorAll('.pnq-ov-p-prow');
    var q = activeQuery.trim().toLowerCase();
    var shown = 0;
    rows.forEach(function (row) {
      var pfx = (row.querySelector('.pnq-ov-p-pfx') && row.querySelector('.pnq-ov-p-pfx').textContent) || '';
      var meta = (row.querySelector('.pnq-ov-p-pmeta') && row.querySelector('.pnq-ov-p-pmeta').textContent) || '';
      var text = (pfx + ' ' + meta).toLowerCase();
      var tok = protoToken(meta);
      var matchQ = !q || text.indexOf(q) >= 0;
      var matchP = activeChip === 'ALL' || tok === activeChip;
      var vis = matchQ && matchP;
      row.classList.toggle('pnq-ov-enh-hide', !vis);
      if (vis) shown++;
    });
    var cnt = panel.querySelector('.pnq-ov-q-cnt');
    var nextCnt = shown + ' / ' + rows.length;
    if (cnt && cnt.textContent !== nextCnt) cnt.textContent = nextCnt;
  }

  function ensurePickerBar(panel) {
    var list = panel.querySelector('.pnq-ov-p-list');
    if (!list) return;
    var bar = panel.querySelector('.pnq-ov-enh-pick');
    if (!bar) {
      bar = document.createElement('div');
      bar.className = 'pnq-ov-enh-pick';
      var qRow = document.createElement('div');
      qRow.className = 'pnq-ov-q-row';
      var inp = document.createElement('input');
      inp.type = 'text';
      inp.className = 'pnq-ov-q';
      inp.placeholder = 'Filter prefix, VLAN, proto, next-hop...';
      inp.value = activeQuery;
      inp.addEventListener('input', function () {
        activeQuery = inp.value;
        applyPickerFilter(panel);
      });
      var cnt = document.createElement('span');
      cnt.className = 'pnq-ov-q-cnt';
      qRow.append(inp, cnt);

      var chips = document.createElement('div');
      chips.className = 'pnq-ov-chips';
      ['ALL', 'O', 'B', 'D', 'S', 'C'].forEach(function (c) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'pnq-ov-chip' + (activeChip === c ? ' is-on' : '');
        b.dataset.chip = c;
        b.textContent = c === 'ALL' ? 'All' : c;
        b.onclick = function () {
          activeChip = c;
          chips.querySelectorAll('.pnq-ov-chip').forEach(function (x) {
            x.classList.toggle('is-on', x.dataset.chip === c);
          });
          applyPickerFilter(panel);
        };
        chips.appendChild(b);
      });
      bar.append(qRow, chips);
      list.parentNode.insertBefore(bar, list);
    }
    var hasProtos = false;
    list.querySelectorAll('.pnq-ov-p-pmeta').forEach(function (m) {
      if (protoToken(m.textContent)) hasProtos = true;
    });
    var chipsWrap = bar.querySelector('.pnq-ov-chips');
    if (chipsWrap) chipsWrap.style.display = hasProtos ? 'flex' : 'none';
    applyPickerFilter(panel);
  }

  /* OV-V2-BUG-01: Sync BOTH newly booted AND stopped/wiped running nodes in #pnq-ov-root */
  function ensureRootRefresh(panel) {
    var sel = panel.querySelector('#pnq-ov-root');
    if (!sel || sel.parentElement.querySelector('.pnq-ov-root-ref')) return;
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'pnq-ov-root-ref';
    btn.title = 'Refresh running console nodes (/pnq-overlay.php?list=1)';
    btn.textContent = '↻';
    btn.onclick = function () {
      btn.disabled = true;
      fetch('/pnq-overlay.php?list=1', { credentials: 'same-origin' })
        .then(function (r) { return r && r.ok ? r.json() : null; })
        .then(function (j) {
          if (!j || !Array.isArray(j.nodes)) return;
          var prev = String(sel.value || '');
          var liveIds = new Set(j.nodes.map(function (n) { return String(n.node_id); }));
          Array.from(sel.options).forEach(function (o) {
            if (!o.value || !liveIds.has(String(o.value))) o.remove();
          });
          var existing = new Set(Array.from(sel.options).map(function (o) { return String(o.value); }));
          j.nodes.forEach(function (n) {
            var id = String(n.node_id);
            if (!existing.has(id)) {
              var opt = document.createElement('option');
              opt.value = id;
              opt.textContent = n.name || ('Node ' + id);
              sel.appendChild(opt);
            }
          });
          if (j.nodes.length === 0) {
            var emptyOpt = document.createElement('option');
            emptyOpt.value = '';
            emptyOpt.textContent = '(no running console nodes)';
            sel.appendChild(emptyOpt);
            sel.value = '';
          } else if (prev && liveIds.has(prev)) {
            sel.value = prev;
          } else {
            sel.value = String(j.nodes[0].node_id);
          }
          sel.dispatchEvent(new Event('change', { bubbles: true }));
        })
        .catch(function () {})
        .finally(function () { btn.disabled = false; });
    };
    sel.insertAdjacentElement('afterend', btn);
  }

  function ensureHeaderTools(panel) {
    var head = panel.querySelector('.pnq-ov-p-head');
    var xBtn = head && head.querySelector('.pnq-ov-p-x');
    if (head && xBtn && !head.querySelector('.pnq-ov-p-maxbtn')) {
      var wrap = document.createElement('span');
      wrap.className = 'pnq-ov-p-hacts';
      var maxBtn = document.createElement('button');
      maxBtn.type = 'button';
      maxBtn.className = 'pnq-ov-p-maxbtn';
      maxBtn.textContent = '⤢';
      maxBtn.title = 'Maximize / Restore Overlays (Esc closes)';
      maxBtn.onclick = function (ev) {
        ev.stopPropagation();
        var on = panel.classList.toggle('pnq-ov-max');
        maxBtn.textContent = on ? '⤡' : '⤢';
      };
      head.insertBefore(wrap, xBtn);
      wrap.append(maxBtn, xBtn);
    }
    var clrBtn = panel.querySelector('.pnq-ov-p-clear');
    if (clrBtn && !clrBtn.dataset.ovResetBound) {
      clrBtn.dataset.ovResetBound = '1';
      clrBtn.addEventListener('click', function () {
        latestResult = null;
        var distDrawer = panel.querySelector('.pnq-ov-dist');
        if (distDrawer) { distDrawer.innerHTML = ''; distDrawer.style.display = 'none'; }
        var distBtn = panel.querySelector('.pnq-ov-act.is-on');
        if (distBtn) distBtn.classList.remove('is-on');
      });
    }
    var backBtn = panel.querySelector('.pnq-ov-p-back');
    if (backBtn && !backBtn.dataset.ovResetBound) {
      backBtn.dataset.ovResetBound = '1';
      backBtn.addEventListener('click', function () {
        latestResult = null;
      });
    }
  }

  function renderDistDrawer(panel) {
    var drawer = panel && panel.querySelector('.pnq-ov-dist');
    if (!drawer || drawer.style.display === 'none') return;
    var res = latestResult || {};
    var sig = '';
    try { sig = JSON.stringify(res); } catch (_) { sig = String(Date.now()); }
    if (drawer.dataset.pnqSig === sig && drawer.childNodes.length > 0) return;
    drawer.dataset.pnqSig = sig;
    drawer.innerHTML = '';
    var dist = res.dist || {};
    var keys = Object.keys(dist);
    if (keys.length) {
      keys.forEach(function (k) {
        var row = document.createElement('div');
        row.className = 'pnq-ov-dist-row';
        var l = document.createElement('span');
        l.textContent = 'Node ' + k;
        var r = document.createElement('strong');
        r.textContent = dist[k] == null ? 'unreachable' : String(dist[k]);
        row.append(l, r);
        drawer.appendChild(row);
      });
    } else if (Array.isArray(res.edges) && res.edges.length) {
      res.edges.filter(function (e) { return e.in_tree || e.in_path || e.forwarding || e.blocked || e.ecmp; }).forEach(function (e) {
        var row = document.createElement('div');
        row.className = 'pnq-ov-dist-row';
        row.textContent = e.a + (e.a_if ? ':' + e.a_if : '') + ' -> ' + e.b + (e.b_if ? ':' + e.b_if : '') + (e.metric != null ? ' (' + e.metric + ')' : '');
        drawer.appendChild(row);
      });
    } else {
      drawer.textContent = 'Active overlay summary loaded from live consoles.';
    }
  }

  function buildMarkdown(panel) {
    var title = (panel && panel.querySelector('.pnq-ov-p-legtitle') && panel.querySelector('.pnq-ov-p-legtitle').textContent.trim()) || 'Topology Overlay';
    var lines = ['# ' + title, ''];
    var res = latestResult || {};
    lines.push('- Protocol: `' + (res.proto || latestProto || 'unknown') + '`');
    lines.push('- Root Node ID: `' + (res.root != null ? res.root : '-') + '`');
    if (res.prefix) lines.push('- Prefix: `' + res.prefix + '`');
    if (res.vlan != null) lines.push('- VLAN: `' + res.vlan + '`');
    if (res.instance != null) lines.push('- MST Instance: `' + res.instance + '`');
    lines.push('');
    var edges = Array.isArray(res.edges) ? res.edges : [];
    if (edges.length) {
      lines.push('## Edges (' + edges.length + ')');
      edges.forEach(function (e) {
        var ifs = (e.a_if || e.b_if) ? ' [' + (e.a_if || '?') + ' <-> ' + (e.b_if || '?') + ']' : '';
        var flags = [];
        if (e.in_tree) flags.push('in_tree');
        if (e.in_path) flags.push('in_path');
        if (e.forwarding) flags.push('forwarding');
        if (e.backup) flags.push('backup');
        if (e.blocked) flags.push('blocked');
        if (e.ecmp || e.lb) flags.push('ECMP');
        lines.push('- Node `' + e.a + '` <-> Node `' + e.b + '`' + ifs + (flags.length ? ' — ' + flags.join(', ') : ''));
      });
      lines.push('');
    }
    if (res.dist && Object.keys(res.dist).length) {
      lines.push('## Distances');
      Object.keys(res.dist).sort().forEach(function (k) {
        lines.push('- Node `' + k + '`: `' + res.dist[k] + '`');
      });
      lines.push('');
    }
    if (Array.isArray(res.notes) && res.notes.length) {
      lines.push('## Notes & Warnings');
      res.notes.forEach(function (n) { lines.push('- ' + n); });
    }
    return lines.join('\n');
  }

  function ensureLegendTools(panel) {
    var leg = panel.querySelector('.pnq-ov-p-legend');
    if (!leg) return;
    var foot = leg.querySelector('.pnq-ov-p-legfoot');
    if (!foot || leg.querySelector('.pnq-ov-acts')) return;

    var acts = document.createElement('div');
    acts.className = 'pnq-ov-acts';

    var distBtn = document.createElement('button');
    distBtn.type = 'button';
    distBtn.className = 'pnq-ov-act';
    distBtn.textContent = 'Paths / Costs';

    var mdBtn = document.createElement('button');
    mdBtn.type = 'button';
    mdBtn.className = 'pnq-ov-act';
    mdBtn.textContent = 'Copy MD';
    mdBtn.onclick = function () {
      var md = buildMarkdown(panel);
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(md).catch(function () {});
      }
      mdBtn.textContent = 'Copied!';
      setTimeout(function () { mdBtn.textContent = 'Copy MD'; }, 1200);
    };

    var jsBtn = document.createElement('button');
    jsBtn.type = 'button';
    jsBtn.className = 'pnq-ov-act';
    jsBtn.textContent = 'Export JSON';
    jsBtn.onclick = function () {
      var blob = new Blob([JSON.stringify(latestResult || {}, null, 2)], { type: 'application/json' });
      var a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'topology-overlay-' + (latestProto || 'export') + '.json';
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    };

    var drawer = document.createElement('div');
    drawer.className = 'pnq-ov-dist';
    drawer.style.display = 'none';

    distBtn.onclick = function () {
      var show = drawer.style.display === 'none';
      drawer.style.display = show ? 'block' : 'none';
      distBtn.classList.toggle('is-on', show);
      if (show) renderDistDrawer(panel);
    };

    acts.append(distBtn, mdBtn, jsBtn);
    leg.insertBefore(acts, foot);
    leg.insertBefore(drawer, foot);
  }

  function enhancePanel(panel) {
    if (!panel) return;
    ensureCss();
    var rect = panel.getBoundingClientRect();
    if (rect.height > 0 && rect.top < 54 && panel.getAttribute('data-pnq-dragged') === '1') {
      panel.style.top = '58px';
    }
    ensureHeaderTools(panel);
    ensureRootRefresh(panel);
    ensurePickerBar(panel);
    ensureLegendTools(panel);
    renderDistDrawer(panel);
  }

  var origFetch = window.fetch;
  if (typeof origFetch === 'function') {
    window.fetch = function (input) {
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      var p = origFetch.apply(this, arguments);
      if (url.indexOf('/pnq-overlay.php') >= 0 && url.indexOf('list=1') < 0) {
        p.then(function (resp) {
          if (!resp || !resp.ok) return;
          resp.clone().json().then(function (j) {
            if (j && !j.error && (Array.isArray(j.edges) || j.dist)) {
              latestResult = j;
              latestProto = j.proto || latestProto;
              renderDistDrawer(document.querySelector('.pnq-ov-panel'));
            }
          }).catch(function () {});
        }).catch(function () {});
      }
      return p;
    };
  }

  /* OV-V2-BUG-03: Escape key closes .pnq-ov-panel cleanly (or clears search input first if non-empty) */
  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape') return;
    var panel = document.querySelector('.pnq-ov-panel');
    if (!panel) return;
    var active = document.activeElement;
    if (active && active.classList && active.classList.contains('pnq-ov-q') && active.value) {
      active.value = '';
      activeQuery = '';
      applyPickerFilter(panel);
      ev.preventDefault();
      return;
    }
    var closeBtn = panel.querySelector('.pnq-ov-p-x');
    if (closeBtn) {
      closeBtn.click();
      ev.preventDefault();
    }
  });

  function scan() {
    if (ovScanning) return;
    ovScanning = true;
    try {
      ensureCss();
      var panel = document.querySelector('.pnq-ov-panel');
      if (panel) enhancePanel(panel);
    } finally {
      if (ovMo) {
        try { ovMo.takeRecords(); } catch (_) {}
      }
      ovScanning = false;
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', scan);
  } else {
    scan();
  }
  if (typeof MutationObserver !== 'undefined') {
    var ovScanTimer = 0;
    ovMo = new MutationObserver(function () {
      if (ovScanTimer) return;
      ovScanTimer = setTimeout(function () { ovScanTimer = 0; scan(); }, 60);
    });
    ovMo.observe(document.documentElement, { childList: true, subtree: true });
  }

  window.__pnqOvEnhancer = {
    version: '1.1.0',
    ingestMockResult: function (res, proto) {
      latestResult = res || null;
      latestProto = proto || (res && res.proto) || '';
      scan();
    },
    applyPickerFilter: function (q, chip) {
      activeQuery = q != null ? String(q) : '';
      if (chip) activeChip = String(chip);
      var p = document.querySelector('.pnq-ov-panel');
      var inp = p && p.querySelector('.pnq-ov-q');
      if (inp) inp.value = activeQuery;
      applyPickerFilter(p);
    },
    buildMarkdown: function () {
      return buildMarkdown(document.querySelector('.pnq-ov-panel'));
    },
  };
})();
