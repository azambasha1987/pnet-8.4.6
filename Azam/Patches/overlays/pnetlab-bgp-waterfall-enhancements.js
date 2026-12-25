/* pnetlab-bgp-waterfall-enhancements.js — Universal BGP Best-Path Finder Fixes & Enhancements
 * Maintained in Azam/Patches/ for any PNetLab VM (Dark, Light, Solarized Light, Nord, Catppuccin,
 * High Contrast, standalone or cluster, Chrome & Firefox, any .deb release).
 * Fixes:
 *   - BW-BUG-04 / BW-V2-BUG-03: z-index >= 100095, theme-var Light & Solarized Light contrast
 *   - BW-BUG-03: accurate multi-path tiebreak wording vs false "Only candidate"
 *   - BW-V2-BUG-01: dynamic .bw-enh-precheck update/removal across prefix switches
 *   - BW-V2-BUG-02 & 04: DOM extraction fallback + Esc filter/close + viewport resize clamp
 * Zero background timers; zero runtime cost unless .bw-modal is mounted.
 */
(function () {
  'use strict';
  if (window.__pnqBwEnhancerLoaded) return;
  window.__pnqBwEnhancerLoaded = true;

  var STYLE_ID = 'pnq-bw-azam-css';
  var ENH_MARKER = '/* AZAM-PATCH:BW-UI */';
  var latestTable = null;
  var latestPath = null;
  var activeChip = 'ALL';
  var activeQuery = '';
  var bwMo = null;
  var bwScanning = false;

  function ensureCss() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      ENH_MARKER,
      /* BW-BUG-04: Stay above #pnq-nh-pill / .pnq-undo-bar (100050) and clamp cleanly inside viewport */
      '.bw-modal { z-index: 100095 !important; max-width: calc(100vw - 24px) !important; max-height: calc(100vh - 76px) !important; }',
      '.bw-toast { z-index: 100110 !important; }',
      '.bw-modal.bw-enh-max { left: 16px !important; top: 58px !important; width: calc(100vw - 32px) !important; height: calc(100vh - 74px) !important; }',
      /* Toolbar search + filter bar */
      '.bw-enh-toolbar { display: flex; flex-direction: column; gap: 6px; margin-bottom: 10px; }',
      '.bw-enh-qrow { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }',
      '.bw-enh-q {',
      '  flex: 1 1 200px; min-width: 0; height: 28px; padding: 3px 10px; border-radius: 7px; font-size: 12px;',
      '  background: var(--pnq-input-bg, #0d1117); color: var(--pnq-panel-fg, #e6edf3);',
      '  border: 1px solid var(--pnq-panel-border, rgba(255,255,255,0.18));',
      '}',
      '.bw-enh-qcnt { font-size: 11px; color: var(--pnq-fg-dim, #9fb6cc); white-space: nowrap; }',
      '.bw-enh-chips { display: flex; gap: 5px; flex-wrap: wrap; }',
      '.bw-enh-chip {',
      '  padding: 2px 9px; border-radius: 999px; font-size: 11px; font-weight: 600; cursor: pointer;',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.14)); color: var(--pnq-panel-fg, #c9d1d9);',
      '  border: 1px solid var(--pnq-panel-border, rgba(255,255,255,0.16));',
      '}',
      '.bw-enh-chip.is-on { background: var(--pnq-primary-btn-bg, #185fa5); color: #ffffff; border-color: var(--pnq-accent, #378add); }',
      '.bw-prefix-row.bw-enh-hide { display: none !important; }',
      '.bw-enh-precheck {',
      '  display: flex; align-items: center; gap: 8px; padding: 6px 10px; border-radius: 8px; margin-bottom: 8px;',
      '  font-size: 12px; background: rgba(248, 81, 73, 0.14); color: var(--pnq-danger-fg, #ffaba6);',
      '  border: 1px solid rgba(248, 81, 73, 0.35);',
      '}',
      '.bw-enh-acts { display: flex; gap: 6px; flex-wrap: wrap; margin-left: auto; }',
      /* BW-V2-BUG-03: Theme-variable based Light & Solarized Light overrides */
      'body:not(.pnq-dark) .bw-modal, html.pnq-light .bw-modal, .pnq-theme-light .bw-modal {',
      '  background: var(--pnq-panel-bg, #ffffff) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important;',
      '}',
      'body:not(.pnq-dark) .bw-bar, html.pnq-light .bw-bar, .pnq-theme-light .bw-bar {',
      '  background: var(--pnq-head-bg, #f1f5f9) !important; border-bottom-color: var(--pnq-panel-border, #cbd5e1) !important; color: var(--pnq-panel-fg, #0f172a) !important;',
      '}',
      'body:not(.pnq-dark) .bw-btn, body:not(.pnq-dark) .bw-nodes .bw-node, body:not(.pnq-dark) .bw-enh-chip,',
      'html.pnq-light .bw-btn, html.pnq-light .bw-nodes .bw-node, html.pnq-light .bw-enh-chip,',
      '.pnq-theme-light .bw-btn, .pnq-theme-light .bw-nodes .bw-node, .pnq-theme-light .bw-enh-chip {',
      '  background: var(--pnq-hover-bg, #f8fafc) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important;',
      '}',
      'body:not(.pnq-dark) .bw-nodes .bw-node.on, body:not(.pnq-dark) .bw-enh-chip.is-on,',
      'html.pnq-light .bw-nodes .bw-node.on, html.pnq-light .bw-enh-chip.is-on,',
      '.pnq-theme-light .bw-nodes .bw-node.on, .pnq-theme-light .bw-enh-chip.is-on {',
      '  background: var(--pnq-primary-btn-bg, #1d4ed8) !important; color: var(--pnq-primary-btn-fg, #ffffff) !important; border-color: var(--pnq-primary-btn-bg, #1d4ed8) !important;',
      '}',
      'body:not(.pnq-dark) .bw-enh-q, body:not(.pnq-dark) .bw-raw pre,',
      'html.pnq-light .bw-enh-q, html.pnq-light .bw-raw pre,',
      '.pnq-theme-light .bw-enh-q, .pnq-theme-light .bw-raw pre {',
      '  background: var(--pnq-input-bg, #ffffff) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important;',
      '}',
      'body:not(.pnq-dark) .bw-prefix-row, body:not(.pnq-dark) .bw-c-paths, body:not(.pnq-dark) .bw-chip-id,',
      'html.pnq-light .bw-prefix-row, html.pnq-light .bw-c-paths, html.pnq-light .bw-chip-id,',
      '.pnq-theme-light .bw-prefix-row, .pnq-theme-light .bw-c-paths, .pnq-theme-light .bw-chip-id { color: var(--pnq-panel-fg, #0f172a) !important; }',
      'body:not(.pnq-dark) .bw-c-prefix, body:not(.pnq-dark) .bw-crumbs a,',
      'html.pnq-light .bw-c-prefix, html.pnq-light .bw-crumbs a,',
      '.pnq-theme-light .bw-c-prefix, .pnq-theme-light .bw-crumbs a { color: var(--pnq-accent, #1d4ed8) !important; }',
      'body:not(.pnq-dark) .bw-lhead, body:not(.pnq-dark) .bw-c-nh, body:not(.pnq-dark) .bw-status, body:not(.pnq-dark) .bw-crumbs,',
      'body:not(.pnq-dark) .bw-chip .nh, body:not(.pnq-dark) .bw-chip-b, body:not(.pnq-dark) .bw-rung-name .sub, body:not(.pnq-dark) .bw-rung-verdict,',
      'html.pnq-light .bw-lhead, html.pnq-light .bw-c-nh, html.pnq-light .bw-status, html.pnq-light .bw-crumbs,',
      'html.pnq-light .bw-chip .nh, html.pnq-light .bw-chip-b, html.pnq-light .bw-rung-name .sub, html.pnq-light .bw-rung-verdict,',
      '.pnq-theme-light .bw-lhead, .pnq-theme-light .bw-c-nh, .pnq-theme-light .bw-status, .pnq-theme-light .bw-crumbs,',
      '.pnq-theme-light .bw-chip .nh, .pnq-theme-light .bw-chip-b, .pnq-theme-light .bw-rung-name .sub, .pnq-theme-light .bw-rung-verdict {',
      '  color: var(--pnq-fg-dim, #475569) !important;',
      '}',
      'body:not(.pnq-dark) .bw-src.ebgp, body:not(.pnq-dark) .bw-pill.in,',
      'html.pnq-light .bw-src.ebgp, html.pnq-light .bw-pill.in,',
      '.pnq-theme-light .bw-src.ebgp, .pnq-theme-light .bw-pill.in { background: rgba(29,78,216,0.12) !important; color: #1e40af !important; }',
      'body:not(.pnq-dark) .bw-src.ibgp, body:not(.pnq-dark) .bw-pill.out,',
      'html.pnq-light .bw-src.ibgp, html.pnq-light .bw-pill.out,',
      '.pnq-theme-light .bw-src.ibgp, .pnq-theme-light .bw-pill.out { background: #e2e8f0 !important; color: #334155 !important; }',
      'body:not(.pnq-dark) .bw-pill.win, body:not(.pnq-dark) .bw-flag.ecmp,',
      'html.pnq-light .bw-pill.win, html.pnq-light .bw-flag.ecmp,',
      '.pnq-theme-light .bw-pill.win, .pnq-theme-light .bw-flag.ecmp { background: rgba(21,128,61,0.14) !important; color: #166534 !important; }',
      'body:not(.pnq-dark) .bw-flag.rib, body:not(.pnq-dark) .bw-enh-precheck,',
      'html.pnq-light .bw-flag.rib, html.pnq-light .bw-enh-precheck,',
      '.pnq-theme-light .bw-flag.rib, .pnq-theme-light .bw-enh-precheck { background: rgba(185,28,28,0.12) !important; color: #991b1b !important; }',
      'body:not(.pnq-dark) .bw-winner .h, body:not(.pnq-dark) .bw-winner .s, body:not(.pnq-dark) .bw-winner i,',
      'html.pnq-light .bw-winner .h, html.pnq-light .bw-winner .s, html.pnq-light .bw-winner i,',
      '.pnq-theme-light .bw-winner .h, .pnq-theme-light .bw-winner .s, .pnq-theme-light .bw-winner i { color: #14532d !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .bw-modal { background: #fdf6e3 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .bw-bar { background: #eee8d5 !important; border-bottom-color: #d6ceb6 !important; color: #073642 !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .bw-btn, html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .bw-nodes .bw-node, html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .bw-enh-chip, html[data-theme-profile="solarized-light"] body:not(.pnq-dark) .bw-enh-q { background: #eee8d5 !important; color: #073642 !important; border-color: #d6ceb6 !important; }'
    ].join('\n');
    (document.head || document.documentElement).appendChild(st);
  }

  function wrapFetchOnce() {
    if (typeof window.fetch !== 'function' || window.fetch.__pnqBwWrapped) return;
    var origFetch = window.fetch;
    var wrapped = function (input, init) {
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      var p = origFetch.apply(this, arguments);
      if (url.indexOf('/pnq-bgppath.php') >= 0) {
        p.then(function (resp) {
          try {
            if (!resp || !resp.ok) return;
            resp.clone().json().then(function (j) {
              if (!j || typeof j !== 'object') return;
              if (Array.isArray(j.picker)) latestTable = j;
              if (Array.isArray(j.waterfall) || j.decision) latestPath = j;
              setTimeout(scanAll, 30);
            }).catch(function () {});
          } catch (_) {}
        }).catch(function () {});
      }
      return p;
    };
    wrapped.__pnqBwWrapped = true;
    window.fetch = wrapped;
  }

  function clampModal(modal) {
    if (!modal || modal.classList.contains('bw-enh-max')) return;
    var r = modal.getBoundingClientRect();
    var vw = window.innerWidth || 1280;
    var vh = window.innerHeight || 720;
    var w = Math.min(r.width || 640, vw - 24);
    var h = Math.min(r.height || 540, vh - 76);
    var left = Math.max(12, Math.min(vw - w - 12, parseFloat(modal.style.left) || r.left || 80));
    var top = Math.max(58, Math.min(vh - Math.min(h, vh - 80), parseFloat(modal.style.top) || r.top || 72));
    if (parseFloat(modal.style.left) !== left) modal.style.left = Math.round(left) + 'px';
    if (parseFloat(modal.style.top) !== top) modal.style.top = Math.round(top) + 'px';
  }

  function bindModalChrome(modal) {
    if (!modal || modal.dataset.bwEnhBound === '1') return;
    modal.dataset.bwEnhBound = '1';
    clampModal(modal);

    var bar = modal.querySelector('.bw-bar');
    var closeBtn = modal.querySelector('.bw-close');
    if (bar && !bar.querySelector('.bw-enh-maxbtn') && closeBtn) {
      var maxBtn = document.createElement('button');
      maxBtn.type = 'button';
      maxBtn.className = 'bw-btn bw-enh-maxbtn';
      maxBtn.textContent = '⤢';
      maxBtn.title = 'Maximize / Restore (Esc closes)';
      maxBtn.onclick = function (ev) {
        ev.stopPropagation();
        var on = modal.classList.toggle('bw-enh-max');
        maxBtn.textContent = on ? '⤡' : '⤢';
        if (!on) clampModal(modal);
      };
      bar.insertBefore(maxBtn, closeBtn);
      bar.addEventListener('dblclick', function (ev) {
        if (ev.target.closest('.bw-btn,.bw-node')) return;
        maxBtn.click();
      });
    }

    if (!window.__pnqBwGlobalClampBound) {
      window.__pnqBwGlobalClampBound = true;
      document.addEventListener('mouseup', function () {
        document.querySelectorAll('.bw-modal').forEach(clampModal);
      });
      window.addEventListener('resize', function () {
        document.querySelectorAll('.bw-modal').forEach(clampModal);
      });
    }
  }

  function applyPickerFilter(modal) {
    var list = modal.querySelector('.bw-list');
    if (!list) return;
    var rows = Array.from(list.querySelectorAll('.bw-prefix-row'));
    var q = activeQuery.trim().toLowerCase();
    var shown = 0;
    rows.forEach(function (row) {
      var pref = (row.querySelector('.bw-c-prefix') && row.querySelector('.bw-c-prefix').textContent || '').trim().toLowerCase();
      var cnt = parseInt((row.querySelector('.bw-c-paths') && row.querySelector('.bw-c-paths').textContent || '0').trim(), 10) || 0;
      var nh = (row.querySelector('.bw-c-nh') && row.querySelector('.bw-c-nh').textContent || '').trim().toLowerCase();
      var isRib = !!row.querySelector('.bw-flag.rib');
      var isEc = !!row.querySelector('.bw-flag.ecmp');

      var chipOk = true;
      if (activeChip === 'MULTI') chipOk = cnt > 1;
      else if (activeChip === 'ECMP') chipOk = isEc;
      else if (activeChip === 'RIB') chipOk = isRib;

      var qOk = !q || pref.indexOf(q) >= 0 || nh.indexOf(q) >= 0;
      var match = chipOk && qOk;
      row.classList.toggle('bw-enh-hide', !match);
      if (match) shown++;
    });
    var cntEl = modal.querySelector('.bw-enh-qcnt');
    var nextCnt = shown + '/' + rows.length + ' shown';
    if (cntEl && cntEl.textContent !== nextCnt) cntEl.textContent = nextCnt;
  }

  function ensurePickerBar(modal) {
    var body = modal.querySelector('.bw-body');
    var list = modal.querySelector('.bw-list');
    if (!body || !list) return;
    var bar = body.querySelector('.bw-enh-toolbar');
    if (!bar) {
      bar = document.createElement('div');
      bar.className = 'bw-enh-toolbar';

      var qrow = document.createElement('div');
      qrow.className = 'bw-enh-qrow';
      var qIn = document.createElement('input');
      qIn.type = 'search';
      qIn.className = 'bw-enh-q';
      qIn.placeholder = 'Filter prefix or next-hop (e.g. 10.0. or 2001:db8)...';
      qIn.value = activeQuery;
      qIn.oninput = function () {
        activeQuery = qIn.value || '';
        applyPickerFilter(modal);
      };
      var qCnt = document.createElement('span');
      qCnt.className = 'bw-enh-qcnt';
      qrow.append(qIn, qCnt);

      var chips = document.createElement('div');
      chips.className = 'bw-enh-chips';
      [['ALL', 'All'], ['MULTI', 'Multi-Path (>1)'], ['ECMP', 'ECMP'], ['RIB', 'RIB-Failure']].forEach(function (pair) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'bw-enh-chip' + (activeChip === pair[0] ? ' is-on' : '');
        b.dataset.chip = pair[0];
        b.textContent = pair[1];
        b.onclick = function () {
          activeChip = pair[0];
          Array.from(chips.children).forEach(function (c) { c.classList.toggle('is-on', c.dataset.chip === activeChip); });
          applyPickerFilter(modal);
        };
        chips.appendChild(b);
      });

      bar.append(qrow, chips);
      body.insertBefore(bar, list);
    }
    applyPickerFilter(modal);
  }

  function extractPathDomFallback(modal) {
    var pref = (modal.querySelector('.bw-crumbs b') && modal.querySelector('.bw-crumbs b').textContent.trim()) || '';
    var chips = Array.from(modal.querySelectorAll('.bw-chip')).map(function (ch) {
      return {
        id: (ch.querySelector('.bw-chip-id') && ch.querySelector('.bw-chip-id').textContent.trim()) || '',
        next_hop: (ch.querySelector('.nh') && ch.querySelector('.nh').textContent.trim()) || '',
        source: (ch.querySelector('.bw-src:last-child') && ch.querySelector('.bw-src:last-child').textContent.trim()) || '',
        winner: ch.classList.contains('win'),
        detail: (ch.querySelector('.bw-chip-b') && ch.querySelector('.bw-chip-b').textContent.replace(/\s+/g, ' ').trim()) || ''
      };
    });
    var rungs = Array.from(modal.querySelectorAll('.bw-rung')).map(function (rg) {
      return {
        step: (rg.querySelector('.bw-rung-n') && rg.querySelector('.bw-rung-n').textContent.trim()) || '',
        name: (rg.querySelector('.bw-rung-name b') && rg.querySelector('.bw-rung-name b').textContent.trim()) || '',
        verdict: (rg.querySelector('.bw-rung-verdict') && rg.querySelector('.bw-rung-verdict').textContent.trim()) || '',
        decided: rg.classList.contains('decided')
      };
    });
    return { prefix: pref, paths: chips, rungs: rungs };
  }

  function buildWaterfallMarkdown(modal) {
    var pref = (modal.querySelector('.bw-crumbs b') && modal.querySelector('.bw-crumbs b').textContent.trim()) || (latestPath && latestPath.prefix) || 'BGP Prefix';
    var lines = ['# BGP Best-Path Trace: `' + pref + '`', ''];
    var winnerH = modal.querySelector('.bw-winner .h');
    var winnerS = modal.querySelector('.bw-winner .s');
    if (winnerH) lines.push('- **Result:** ' + winnerH.textContent.trim());
    if (winnerS) lines.push('- **Reason:** ' + winnerS.textContent.trim());
    lines.push('');

    var chips = Array.from(modal.querySelectorAll('.bw-chip'));
    if (chips.length) {
      lines.push('## Candidate Paths (' + chips.length + ')');
      chips.forEach(function (ch) {
        var id = (ch.querySelector('.bw-chip-id') && ch.querySelector('.bw-chip-id').textContent.trim()) || '';
        var nh = (ch.querySelector('.nh') && ch.querySelector('.nh').textContent.trim()) || '';
        var src = (ch.querySelector('.bw-src:last-child') && ch.querySelector('.bw-src:last-child').textContent.trim()) || '';
        var body = (ch.querySelector('.bw-chip-b') && ch.querySelector('.bw-chip-b').textContent.replace(/\s+/g, ' ').trim()) || '';
        lines.push('- `' + id + '` (' + src + ', next-hop `' + nh + '`)' + (ch.classList.contains('win') ? ' **[WINNER]**' : '') + ': ' + body);
      });
      lines.push('');
    }

    var rungs = Array.from(modal.querySelectorAll('.bw-rung'));
    if (rungs.length) {
      lines.push('## Decision Ladder');
      rungs.forEach(function (rg) {
        var n = (rg.querySelector('.bw-rung-n') && rg.querySelector('.bw-rung-n').textContent.trim()) || '';
        var name = (rg.querySelector('.bw-rung-name b') && rg.querySelector('.bw-rung-name b').textContent.trim()) || '';
        var verdict = (rg.querySelector('.bw-rung-verdict') && rg.querySelector('.bw-rung-verdict').textContent.trim()) || '';
        var mark = rg.classList.contains('decided') ? ' **[DECIDED]**' : (rg.classList.contains('skip') ? ' *(skipped)*' : '');
        lines.push('- ' + n + '. ' + name + ': ' + verdict + mark);
      });
    }
    return lines.join('\n');
  }

  function enhanceWaterfallView(modal) {
    var crumbs = modal.querySelector('.bw-crumbs');
    var chips = modal.querySelectorAll('.bw-chip');
    var rungsHost = modal.querySelector('.bw-chips');

    /* Fix BW-BUG-03: Never falsely claim "Only candidate — best by default." when 2+ paths exist */
    if (chips.length > 1) {
      var winSub = modal.querySelector('.bw-winner .s');
      if (winSub && winSub.textContent.indexOf('Only candidate') >= 0) {
        winSub.textContent = winSub.textContent.replace(
          'Only candidate — best by default.',
          'All modeled attributes tied — resolved by router tiebreaker (oldest path / lowest neighbor IP).'
        );
      }
    }

    /* Inject Export/Copy buttons once on breadcrumbs row */
    if (crumbs && !crumbs.querySelector('.bw-enh-acts')) {
      crumbs.style.display = 'flex';
      crumbs.style.alignItems = 'center';
      crumbs.style.flexWrap = 'wrap';
      crumbs.style.gap = '6px';

      var acts = document.createElement('span');
      acts.className = 'bw-enh-acts';
      var mdBtn = document.createElement('button');
      mdBtn.type = 'button';
      mdBtn.className = 'bw-btn';
      mdBtn.textContent = 'Copy MD';
      mdBtn.onclick = function () {
        var md = buildWaterfallMarkdown(modal);
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(md).catch(function () {});
        }
        mdBtn.textContent = 'Copied!';
        setTimeout(function () { mdBtn.textContent = 'Copy MD'; }, 1200);
      };

      var jsBtn = document.createElement('button');
      jsBtn.type = 'button';
      jsBtn.className = 'bw-btn';
      jsBtn.textContent = 'Export JSON';
      jsBtn.onclick = function () {
        var curPref = (crumbs.querySelector('b') && crumbs.querySelector('b').textContent.trim()) || '';
        var basePayload = (latestPath && (!curPref || latestPath.prefix === curPref)) ? latestPath : extractPathDomFallback(modal);
        var payload = Object.assign({}, basePayload, { markdown: buildWaterfallMarkdown(modal) });
        var blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = 'bgp-bestpath-' + String((payload.prefix || curPref || 'trace').replace(/[^A-Za-z0-9._-]+/g, '_')) + '.json';
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
      };
      acts.append(mdBtn, jsBtn);
      crumbs.appendChild(acts);
    }

    /* BW-V2-BUG-01: Update OR remove .bw-enh-precheck on EVERY prefix switch instead of keeping stale text */
    var existingPre = modal.querySelector('.bw-enh-precheck');
    var curPrefix = (crumbs && crumbs.querySelector('b') && crumbs.querySelector('b').textContent.trim()) || '';
    if (rungsHost && latestPath && Array.isArray(latestPath.waterfall) && (!curPrefix || !latestPath.prefix || latestPath.prefix === curPrefix)) {
      var bad = latestPath.waterfall.filter(function (p) { return p && p.valid === false; }).map(function (p) { return p.id; });
      if (bad.length > 0) {
        var nextText = '0 · Next-Hop Reachability Pre-Check: Excluded invalid/unusable path(s): ' + bad.join(', ');
        if (!existingPre) {
          existingPre = document.createElement('div');
          existingPre.className = 'bw-enh-precheck';
          rungsHost.insertAdjacentElement('afterend', existingPre);
        }
        if (existingPre.textContent !== nextText) existingPre.textContent = nextText;
      } else if (existingPre) {
        existingPre.remove();
      }
    } else if (existingPre && (!latestPath || (curPrefix && latestPath.prefix && latestPath.prefix !== curPrefix))) {
      existingPre.remove();
    }
  }

  function scanAll() {
    if (bwScanning) return;
    bwScanning = true;
    try {
      ensureCss();
      wrapFetchOnce();
      document.querySelectorAll('.bw-modal').forEach(function (modal) {
        bindModalChrome(modal);
        if (modal.querySelector('.bw-list')) ensurePickerBar(modal);
        if (modal.querySelector('.bw-crumbs') || modal.querySelector('.bw-chips')) enhanceWaterfallView(modal);
      });
    } finally {
      bwScanning = false;
    }
  }

  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape') return;
    var modals = document.querySelectorAll('.bw-modal');
    if (!modals.length) return;
    var topModal = modals[modals.length - 1];
    var active = document.activeElement;
    if (active && active.classList && active.classList.contains('bw-enh-q') && active.value) {
      active.value = '';
      activeQuery = '';
      applyPickerFilter(topModal);
      ev.preventDefault();
      return;
    }
    var cls = topModal.querySelector('.bw-close');
    if (cls) {
      cls.click();
      ev.preventDefault();
    }
  });

  var bwScheduled = false;

  function scheduleScan() {
    if (bwScheduled) return;
    bwScheduled = true;
    setTimeout(function () {
      bwScheduled = false;
      scanAll();
    }, 16);
  }

  function startObserver() {
    if (bwMo || !document.body) return;
    bwMo = new MutationObserver(function (muts) {
      for (var i = 0; i < muts.length; i++) {
        var m = muts[i];
        if (m.type !== 'childList') continue;
        var tgt = m.target;
        if (tgt && tgt.closest && tgt.closest('.bw-enh-toolbar, .bw-enh-acts, .bw-enh-precheck, .bw-enh-qcnt')) continue;
        if (document.querySelector('.bw-modal') || document.querySelector('.bw-list')) {
          scheduleScan();
          return;
        }
      }
    });
    bwMo.observe(document.body, { childList: true, subtree: true });
    scanAll();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startObserver);
  } else {
    startObserver();
  }

  window.__pnqBwEnhancer = {
    version: 'azambw2',
    scanAll: scanAll,
    clampModal: clampModal,
    buildWaterfallMarkdown: buildWaterfallMarkdown,
    setMockData: function (tbl, path) { latestTable = tbl || null; latestPath = path || null; },
    getState: function () { return { activeChip: activeChip, activeQuery: activeQuery, modals: document.querySelectorAll('.bw-modal').length }; }
  };
})();
