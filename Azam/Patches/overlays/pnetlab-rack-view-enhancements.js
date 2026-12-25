/* pnetlab-rack-view-enhancements.js — Universal Rack View Fixes & Enhancements for Any PNetLab VM.
 * Maintained in Azam/Patches/ for Dark, Light, Solarized Light, Nord, Catppuccin & High-Contrast themes,
 * standalone or clustered, Chrome & Firefox, any .deb release.
 * Fixes:
 *   - RK-BUG-01 / RK-V2-BUG-01: z-index >= 100095, top >= 58px chrome clearance, Esc close, Maximize,
 *     Light / Solarized Light canvas + SVG ports/rails/export & Open-in-tab theme parity
 *   - RK-V2-BUG-02: Hover <title> tooltips on every path.rv-cable (Src:Port <-> Dst:Port + scope)
 *   - RK-V2-BUG-03: DOM fallback for Auto-Group by Role, Reset (Unassign All), Export JSON
 *   - RK-BUG-04: Per-lab localStorage scoping via window.__pnqRkKey
 */
(function () {
  'use strict';
  if (window.__pnqRkEnhancerLoaded) return;
  window.__pnqRkEnhancerLoaded = true;

  var STYLE_ID = 'pnq-rk-azam-css';
  var ENH_MARKER = '/* AZAM-PATCH:RK-UI */';
  var latestRackData = null;
  var rkQuery = '';
  var rkMo = null;
  var rkScanning = false;
  var rkScheduled = false;

  function labScopeSuffix() {
    try {
      var qs = new URLSearchParams(location.search || '');
      var urlLab = qs.get('lab') || qs.get('session') || qs.get('id') || '';
      var st = window.PNQStore && window.PNQStore.state;
      var raw = (st && (st.labId || st.id || st.path)) || window.LAB || urlLab || '';
      if (!raw) {
        var nodes = (st && st.nodes) || window.nodes || {};
        var first = Object.values(nodes)[0];
        if (first && first.session) raw = 's_' + first.session;
      }
      if (!raw) raw = location.pathname;
      var clean = String(raw).replace(/[^a-zA-Z0-9._-]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 64);
      return clean || 'default';
    } catch (_) {
      return 'default';
    }
  }

  /* Global helper called by patched Rack View island chunks for RK-BUG-04 per-lab isolation */
  window.__pnqRkKey = function (baseKey) {
    if (baseKey === 'pnq_rack_map' || baseKey === 'pnq_rack_extra') {
      return baseKey + '::' + labScopeSuffix();
    }
    return baseKey;
  };

  function getActivePalette() {
    var html = document.documentElement;
    var prof = (html && html.dataset && html.dataset.themeProfile) || '';
    var isDark = document.body.classList.contains('pnq-dark') ||
      ((html && html.dataset && html.dataset.theme) === 'dark' && prof !== 'solarized-light' && prof !== 'light' && prof !== 'high-contrast-light');
    if (prof === 'solarized-light' && !document.body.classList.contains('pnq-dark')) {
      return {
        mode: 'solarized-light',
        canvas: '#fdf6e3',
        panel: '#fdf6e3',
        chassis: '#eee8d5',
        freePort: '#fdf6e3',
        rail: '#93a1a1',
        delFill: '#fce8e6',
        text: '#073642',
        muted: '#586e75',
        portText: '#073642'
      };
    }
    if (!isDark) {
      return {
        mode: 'light',
        canvas: '#f8fafc',
        panel: '#ffffff',
        chassis: '#e2e8f0',
        freePort: '#f1f5f9',
        rail: '#cbd5e1',
        delFill: '#fee2e2',
        text: '#0f172a',
        muted: '#475569',
        portText: '#0f172a'
      };
    }
    return {
      mode: 'dark',
      canvas: '#0f1115',
      panel: '#161a20',
      chassis: '#262931',
      freePort: '#15171c',
      rail: '#3a3d44',
      delFill: '#2a1416',
      text: '#e6edf3',
      muted: '#9aa7b2',
      portText: '#cfd3da'
    };
  }

  function buildThemedSvgString(svgEl) {
    if (!svgEl) return '';
    var clone = svgEl.cloneNode(true);
    var pal = getActivePalette();
    if (pal.mode !== 'dark') {
      clone.querySelectorAll('[fill="#0f1115"]').forEach(function (el) { el.setAttribute('fill', pal.canvas); });
      clone.querySelectorAll('[fill="#e6edf3"]').forEach(function (el) { el.setAttribute('fill', pal.text); });
      clone.querySelectorAll('[fill="#9aa7b2"], [fill="#5f6b76"]').forEach(function (el) { el.setAttribute('fill', pal.muted); });
      clone.querySelectorAll('[fill="#262931"]').forEach(function (el) { el.setAttribute('fill', pal.chassis); });
      clone.querySelectorAll('[fill="#15171c"]').forEach(function (el) { el.setAttribute('fill', pal.freePort); });
      clone.querySelectorAll('[fill="#3a3d44"], [fill="#23262e"]').forEach(function (el) { el.setAttribute('fill', pal.rail); });
      clone.querySelectorAll('[stroke="#3a3d44"]').forEach(function (el) { el.setAttribute('stroke', pal.rail); });
      clone.querySelectorAll('[fill="#2a1416"]').forEach(function (el) { el.setAttribute('fill', pal.delFill); });
      clone.querySelectorAll('[fill="#cfd3da"]').forEach(function (el) { el.setAttribute('fill', pal.portText); });
    }
    var vb = clone.getAttribute('viewBox') || '';
    var parts = vb.trim().split(/\s+/);
    var bgRect = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    bgRect.setAttribute('x', parts.length === 4 ? parts[0] : '0');
    bgRect.setAttribute('y', parts.length === 4 ? parts[1] : '0');
    bgRect.setAttribute('width', parts.length === 4 ? parts[2] : (clone.getAttribute('width') || '100%'));
    bgRect.setAttribute('height', parts.length === 4 ? parts[3] : (clone.getAttribute('height') || '100%'));
    bgRect.setAttribute('fill', pal.canvas);
    clone.insertBefore(bgRect, clone.firstChild);
    if (!clone.getAttribute('xmlns')) clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
    return new XMLSerializer().serializeToString(clone);
  }

  window.__pnqRkOpenTab = function (rawSvg) {
    var svgHtml = '';
    try {
      var liveSvg = document.querySelector('#pnq-rack-panel .pnq-rack-canvas svg');
      if (liveSvg) svgHtml = buildThemedSvgString(liveSvg);
      else if (rawSvg) {
        var doc = new DOMParser().parseFromString(String(rawSvg), 'image/svg+xml');
        doc.querySelectorAll('script,foreignObject,iframe,object,embed').forEach(function (el) { el.remove(); });
        doc.querySelectorAll('*').forEach(function (el) {
          Array.from(el.attributes).forEach(function (a) {
            if (/^on/i.test(a.name) || (/^(?:xlink:)?href$/i.test(a.name) && /^\s*(?:javascript|data):/i.test(a.value))) {
              el.removeAttribute(a.name);
            }
          });
        });
        svgHtml = new XMLSerializer().serializeToString(doc.documentElement);
      }
    } catch (_) {}
    if (!svgHtml) return;
    var blob = new Blob([svgHtml], { type: 'image/svg+xml;charset=utf-8' });
    var url = URL.createObjectURL(blob);
    window.open(url, '_blank', 'noopener,noreferrer');
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  };

  function ensureCss() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      ENH_MARKER,
      /* RK-BUG-01: Stay above #pnq-nh-pill / .pnq-undo-bar (100050) and clamp cleanly inside viewport */
      '#pnq-rack-panel { z-index: 100095 !important; max-width: calc(100vw - 24px) !important; max-height: calc(100vh - 76px) !important; }',
      '#pnq-rack-panel.pnq-rk-max { left: 16px !important; top: 58px !important; width: calc(100vw - 32px) !important; height: calc(100vh - 74px) !important; right: auto !important; }',
      '.pnq-rk-enh-tools { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin: 4px 0 8px; }',
      '.pnq-rk-q {',
      '  flex: 1 1 180px; min-width: 140px; height: 28px; padding: 3px 9px; border-radius: 6px; font-size: 12px;',
      '  background: var(--pnq-input-bg, #0d1117); color: var(--pnq-panel-fg, #e6edf3);',
      '  border: 1px solid var(--pnq-panel-border, #444c56);',
      '}',
      '.pnq-rk-cnt { font-size: 11px; color: var(--pnq-fg-dim, #9aa7b2); white-space: nowrap; }',
      '.pnq-rk-btn {',
      '  cursor: pointer; background: var(--pnq-hover-bg, rgba(148,163,184,0.14)); color: var(--pnq-panel-fg, #e6edf3);',
      '  border: 1px solid var(--pnq-panel-border, #444c56); border-radius: 6px; padding: 4px 9px; font-size: 11.5px; line-height: 1.2;',
      '}',
      '.pnq-rk-btn:hover { border-color: var(--pnq-accent, #38bdf8); color: var(--pnq-accent, #38bdf8); }',
      '.pnq-rk-btn.primary { background: var(--pnq-primary-btn-bg, #185fa5); color: #ffffff; border-color: var(--pnq-accent, #378add); }',
      '.pnq-rk-btn.danger { color: var(--pnq-danger-fg, #fca5a5); }',
      '.rv-unit.pnq-rk-dim, .rv-cable.pnq-rk-dim { opacity: 0.22 !important; transition: opacity 0.15s; }',
      '.rv-unit.pnq-rk-hit > rect:first-child { stroke: #38bdf8 !important; stroke-width: 2.4px !important; }',
      'path.rv-cable { pointer-events: stroke; cursor: pointer; transition: stroke-width 0.12s; }',
      'path.rv-cable:hover { stroke-width: 4px !important; }',
      /* RK-V2-BUG-01: Light & Solarized Light theme readability for panel, canvas & ALL SVG sub-elements */
      'body:not(.pnq-dark) #pnq-rack-panel, html.pnq-light #pnq-rack-panel, .pnq-theme-light #pnq-rack-panel {',
      '  background: var(--pnq-panel-bg, #ffffff) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel .pnq-ov-head, html.pnq-light #pnq-rack-panel .pnq-ov-head, .pnq-theme-light #pnq-rack-panel .pnq-ov-head {',
      '  background: var(--pnq-head-bg, #f1f5f9) !important; border-bottom-color: var(--pnq-panel-border, #cbd5e1) !important; color: var(--pnq-panel-fg, #0f172a) !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel .pnq-ov-title, html.pnq-light #pnq-rack-panel .pnq-ov-title, .pnq-theme-light #pnq-rack-panel .pnq-ov-title { color: var(--pnq-fg-strong, #0f172a) !important; }',
      'body:not(.pnq-dark) #pnq-rack-panel .pnq-rack-in, body:not(.pnq-dark) #pnq-rack-panel .pnq-rk-q, body:not(.pnq-dark) #pnq-rack-panel .pnq-rack-ta,',
      'html.pnq-light #pnq-rack-panel .pnq-rack-in, html.pnq-light #pnq-rack-panel .pnq-rk-q, html.pnq-light #pnq-rack-panel .pnq-rack-ta,',
      '.pnq-theme-light #pnq-rack-panel .pnq-rack-in, .pnq-theme-light #pnq-rack-panel .pnq-rk-q, .pnq-theme-light #pnq-rack-panel .pnq-rack-ta {',
      '  background: var(--pnq-input-bg, #ffffff) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel .pnq-rack-add, body:not(.pnq-dark) #pnq-rack-panel .pnq-rk-btn, body:not(.pnq-dark) #pnq-rack-panel .pnq-ov-clear,',
      'html.pnq-light #pnq-rack-panel .pnq-rack-add, html.pnq-light #pnq-rack-panel .pnq-rk-btn, html.pnq-light #pnq-rack-panel .pnq-ov-clear,',
      '.pnq-theme-light #pnq-rack-panel .pnq-rack-add, .pnq-theme-light #pnq-rack-panel .pnq-rk-btn, .pnq-theme-light #pnq-rack-panel .pnq-ov-clear {',
      '  background: var(--pnq-hover-bg, #f8fafc) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel .pnq-rk-btn.primary, html.pnq-light #pnq-rack-panel .pnq-rk-btn.primary, .pnq-theme-light #pnq-rack-panel .pnq-rk-btn.primary {',
      '  background: var(--pnq-primary-btn-bg, #1d4ed8) !important; color: var(--pnq-primary-btn-fg, #ffffff) !important; border-color: var(--pnq-primary-btn-bg, #1d4ed8) !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel .pnq-rack-canvas, html.pnq-light #pnq-rack-panel .pnq-rack-canvas, .pnq-theme-light #pnq-rack-panel .pnq-rack-canvas {',
      '  background: var(--pnq-canvas-bg, #f8fafc) !important; border: 1px solid var(--pnq-panel-border, #cbd5e1) !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel svg rect[fill="#0f1115"], html.pnq-light #pnq-rack-panel svg rect[fill="#0f1115"], .pnq-theme-light #pnq-rack-panel svg rect[fill="#0f1115"],',
      'body:not(.pnq-dark) #pnq-rack-panel svg rect[fill="#15171c"], html.pnq-light #pnq-rack-panel svg rect[fill="#15171c"], .pnq-theme-light #pnq-rack-panel svg rect[fill="#15171c"] {',
      '  fill: #f1f5f9 !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel svg rect[fill="#3a3d44"], body:not(.pnq-dark) #pnq-rack-panel svg rect[fill="#23262e"],',
      'html.pnq-light #pnq-rack-panel svg rect[fill="#3a3d44"], html.pnq-light #pnq-rack-panel svg rect[fill="#23262e"],',
      '.pnq-theme-light #pnq-rack-panel svg rect[fill="#3a3d44"], .pnq-theme-light #pnq-rack-panel svg rect[fill="#23262e"] {',
      '  fill: #cbd5e1 !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel svg [stroke="#3a3d44"], html.pnq-light #pnq-rack-panel svg [stroke="#3a3d44"], .pnq-theme-light #pnq-rack-panel svg [stroke="#3a3d44"] {',
      '  stroke: #cbd5e1 !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel svg rect[fill="#2a1416"], html.pnq-light #pnq-rack-panel svg rect[fill="#2a1416"], .pnq-theme-light #pnq-rack-panel svg rect[fill="#2a1416"] {',
      '  fill: #fee2e2 !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel svg text[fill="#e6edf3"], html.pnq-light #pnq-rack-panel svg text[fill="#e6edf3"], .pnq-theme-light #pnq-rack-panel svg text[fill="#e6edf3"] {',
      '  fill: #0f172a !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel svg text[fill="#9aa7b2"], body:not(.pnq-dark) #pnq-rack-panel svg text[fill="#5f6b76"],',
      'html.pnq-light #pnq-rack-panel svg text[fill="#9aa7b2"], html.pnq-light #pnq-rack-panel svg text[fill="#5f6b76"],',
      '.pnq-theme-light #pnq-rack-panel svg text[fill="#9aa7b2"], .pnq-theme-light #pnq-rack-panel svg text[fill="#5f6b76"] {',
      '  fill: #475569 !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel svg rect[fill="#262931"], html.pnq-light #pnq-rack-panel svg rect[fill="#262931"], .pnq-theme-light #pnq-rack-panel svg rect[fill="#262931"] {',
      '  fill: #e2e8f0 !important;',
      '}',
      'body:not(.pnq-dark) #pnq-rack-panel svg text[fill="#cfd3da"], html.pnq-light #pnq-rack-panel svg text[fill="#cfd3da"], .pnq-theme-light #pnq-rack-panel svg text[fill="#cfd3da"] {',
      '  fill: #0f172a !important;',
      '}',
      /* Solarized Light specific parchment overrides */
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel, html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel .pnq-rack-canvas { background: #fdf6e3 !important; border-color: #d6ceb6 !important; color: #073642 !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel .pnq-ov-head { background: #eee8d5 !important; border-bottom-color: #d6ceb6 !important; color: #073642 !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel svg rect[fill="#0f1115"], html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel svg rect[fill="#15171c"] { fill: #fdf6e3 !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel svg rect[fill="#262931"] { fill: #eee8d5 !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel svg rect[fill="#3a3d44"], html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel svg rect[fill="#23262e"] { fill: #d6ceb6 !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel svg text[fill="#e6edf3"], html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel svg text[fill="#cfd3da"] { fill: #073642 !important; }',
      'html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel svg text[fill="#9aa7b2"], html[data-theme-profile="solarized-light"] body:not(.pnq-dark) #pnq-rack-panel svg text[fill="#5f6b76"] { fill: #586e75 !important; }'
    ].join('\n');
    (document.head || document.documentElement).appendChild(st);
  }

  function wrapFetchOnce() {
    if (typeof window.fetch !== 'function' || window.fetch.__pnqRkWrapped) return;
    var orig = window.fetch;
    var wrapped = function (input, init) {
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      var isRackPost = url.indexOf('/pnq-overlay.php') >= 0 && init && typeof init.body === 'string' && init.body.indexOf('"action":"rack"') >= 0;
      var p = orig.apply(this, arguments);
      if (isRackPost) {
        p.then(function (resp) {
          try {
            if (!resp || !resp.ok) return;
            resp.clone().json().then(function (j) {
              if (j && typeof j === 'object' && Array.isArray(j.racks)) {
                latestRackData = j;
                scheduleScan();
              }
            }).catch(function () {});
          } catch (_) {}
        }).catch(function () {});
      }
      return p;
    };
    wrapped.__pnqRkWrapped = true;
    window.fetch = wrapped;
  }

  function clampPanel(panel) {
    if (!panel || panel.classList.contains('pnq-rk-max')) return;
    var r = panel.getBoundingClientRect();
    var vw = window.innerWidth || 1280;
    var vh = window.innerHeight || 720;
    var curTop = parseFloat(panel.style.top);
    if (!isFinite(curTop)) curTop = r.top || 72;
    var clampedTop = Math.max(58, Math.min(vh - 120, curTop));
    if (parseFloat(panel.style.top) !== clampedTop) panel.style.top = Math.round(clampedTop) + 'px';
    if (panel.style.left) {
      var curLeft = parseFloat(panel.style.left);
      if (isFinite(curLeft)) {
        var clampedLeft = Math.max(12, Math.min(vw - 260, curLeft));
        if (curLeft !== clampedLeft) panel.style.left = Math.round(clampedLeft) + 'px';
      }
    }
  }

  /* RK-V2-BUG-02: Enrich every path.rv-cable with an informative <title> hover tooltip */
  function enrichCables(panel) {
    var svg = panel && panel.querySelector('.pnq-rack-canvas svg');
    if (!svg) return;
    var portLookup = {};
    svg.querySelectorAll('g.rv-unit').forEach(function (u) {
      var nid = String(u.getAttribute('data-node') || '');
      var texts = Array.from(u.children)
        .filter(function (el) { return el.tagName && el.tagName.toLowerCase() === 'text'; })
        .map(function (el) { return (el.textContent || '').trim(); })
        .filter(Boolean);
      var devName = texts.length ? texts[texts.length - 1] : ('Node ' + nid);
      u.querySelectorAll('rect.rv-port[data-pk]').forEach(function (pt) {
        var pk = pt.getAttribute('data-pk');
        var ifn = pt.getAttribute('data-if') || '';
        if (pk) portLookup[pk] = { dev: devName, ifname: ifn };
      });
    });

    svg.querySelectorAll('path.rv-cable').forEach(function (c) {
      if (c.querySelector('title')) return;
      var a = portLookup[c.getAttribute('data-a') || ''];
      var b = portLookup[c.getAttribute('data-b') || ''];
      var isDashed = !!c.getAttribute('stroke-dasharray');
      var stroke = String(c.getAttribute('stroke') || '');
      var scope = isDashed ? 'inter-site' : (stroke.indexOf('70') >= 0 || stroke.indexOf('94') >= 0 ? 'cable' : 'patch');
      var tip = a && b
        ? (a.dev + ' (' + (a.ifname || c.getAttribute('data-a')) + ') <-> ' + b.dev + ' (' + (b.ifname || c.getAttribute('data-b')) + ') [' + scope + ']')
        : ((c.getAttribute('data-a') || '?') + ' <-> ' + (c.getAttribute('data-b') || '?'));
      var t = document.createElementNS('http://www.w3.org/2000/svg', 'title');
      t.textContent = tip;
      c.appendChild(t);
    });
  }

  function filterUnits(panel) {
    if (!panel) return { shown: 0, total: 0 };
    var units = Array.from(panel.querySelectorAll('.pnq-rack-canvas g.rv-unit'));
    var cables = Array.from(panel.querySelectorAll('.pnq-rack-canvas path.rv-cable'));
    var q = rkQuery.trim().toLowerCase();
    var matchedKeys = new Set();
    var shown = 0;

    units.forEach(function (u) {
      var labels = Array.from(u.children).filter(function (el) { return el.tagName && el.tagName.toLowerCase() === 'text'; })
        .map(function (el) { return el.textContent || ''; }).join(' ');
      var ifNames = Array.from(u.querySelectorAll('rect.rv-port'))
        .map(function (pt) { return pt.getAttribute('data-if') || ''; }).join(' ');
      var text = (labels + ' ' + ifNames).toLowerCase();
      var nodeId = String(u.getAttribute('data-node') || '');
      var match = !q || text.indexOf(q) >= 0 || ('node ' + nodeId).indexOf(q) >= 0;
      u.classList.toggle('pnq-rk-dim', !!q && !match);
      u.classList.toggle('pnq-rk-hit', !!q && match);
      if (match) {
        shown++;
        u.querySelectorAll('rect.rv-port[data-pk]').forEach(function (pt) {
          matchedKeys.add(pt.getAttribute('data-pk'));
        });
      }
    });

    cables.forEach(function (c) {
      if (!q) { c.classList.remove('pnq-rk-dim'); return; }
      var a = c.getAttribute('data-a') || '';
      var b = c.getAttribute('data-b') || '';
      c.classList.toggle('pnq-rk-dim', !(matchedKeys.has(a) || matchedKeys.has(b)));
    });

    var cntEl = panel.querySelector('.pnq-rk-cnt');
    var nextTxt = shown + '/' + units.length + ' units';
    if (cntEl && cntEl.textContent !== nextTxt) cntEl.textContent = nextTxt;
    return { shown: shown, total: units.length };
  }

  function classifyUnitDom(u) {
    var txt = Array.from(u.children).filter(function (el) { return el.tagName && el.tagName.toLowerCase() === 'text'; })
      .map(function (el) { return el.textContent || ''; }).join(' ').toLowerCase();
    if (/firewall|palo|forti|asa|srx|ftd|fmc|pfsense|opnsense|bigip|checkpoint/.test(txt)) return 'firewall';
    if (/switch|iosvl2|iol-l2|nexus|catalyst|arista|sonic|\bsw\b/.test(txt)) return 'switch';
    if (/router|iosv|csr|c8000|ios-xr|juniper|frr|vyos|mikrotik|nokia|sr linux|sdwan|vmanage|vsmart|vbond|c9800|wlc|\br\d+\b/.test(txt)) return 'router';
    return 'generic';
  }

  function autoGroupMap(data, panel) {
    var d = data || latestRackData;
    var map = {};
    var roleCounters = {};
    var roleMap = {
      switch: { rack: 'Rack-SW', loc: 'Core / Access' },
      router: { rack: 'Rack-RTR', loc: 'WAN / Edge' },
      firewall: { rack: 'Rack-FW', loc: 'Security' },
      generic: { rack: 'Rack-Hosts', loc: 'Compute / Hosts' }
    };
    if (d && Array.isArray(d.racks)) {
      d.racks.forEach(function (rk) {
        (rk.units || []).forEach(function (u) {
          if (!u || typeof u.node !== 'number') return;
          var kind = (u.faceplate && u.faceplate.kind) || 'generic';
          var dest = roleMap[kind] || roleMap.generic;
          roleCounters[dest.rack] = (roleCounters[dest.rack] || 0) + 1;
          map[String(u.node)] = { rack: dest.rack, location: dest.loc, u: roleCounters[dest.rack] };
        });
      });
      if (Object.keys(map).length) return map;
    }
    var p = panel || document.getElementById('pnq-rack-panel');
    if (p) {
      p.querySelectorAll('.pnq-rack-canvas g.rv-unit[data-node]').forEach(function (u) {
        var nid = u.getAttribute('data-node');
        if (!nid) return;
        var kind = classifyUnitDom(u);
        var dest = roleMap[kind] || roleMap.generic;
        roleCounters[dest.rack] = (roleCounters[dest.rack] || 0) + 1;
        map[String(nid)] = { rack: dest.rack, location: dest.loc, u: roleCounters[dest.rack] };
      });
    }
    return map;
  }

  function buildMarkdown(data) {
    var d = data || latestRackData || { racks: [], uplinks: [], cables: [] };
    var lines = ['# Lab Rack Layout', ''];
    (d.racks || []).forEach(function (rk) {
      lines.push('## ' + rk.id + (rk.location ? ' (' + rk.location + ')' : ''));
      (rk.units || []).forEach(function (u) {
        var fp = u.faceplate || {};
        var activePorts = (fp.ports || []).filter(function (p) { return p.cabled; }).map(function (p) { return p.ifname; }).join(', ');
        lines.push('- U' + u.u + ': `' + u.name + '` (' + (fp.vendor || fp.kind || 'Node') + ')' + (activePorts ? ' — cabled: `' + activePorts + '`' : ''));
      });
      lines.push('');
    });
    if (Array.isArray(d.cables) && d.cables.length) {
      lines.push('- **Total Cables:** `' + d.cables.length + '` (' + d.cables.filter(function (c) { return c.scope === 'inter'; }).length + ' inter-rack)');
    }
    return lines.join('\n');
  }

  function bindHeaderTools(panel) {
    var head = panel.querySelector('.pnq-ov-head');
    if (!head || head.querySelector('.pnq-rk-maxbtn')) return;
    var actWrap = head.children[1];
    if (!actWrap) return;

    var maxBtn = document.createElement('button');
    maxBtn.type = 'button';
    maxBtn.className = 'pnq-ov-clear pnq-rk-maxbtn';
    maxBtn.textContent = '⤢';
    maxBtn.title = 'Maximize / Restore Rack View (Esc closes)';
    maxBtn.style.marginRight = '6px';
    maxBtn.onclick = function (ev) {
      ev.stopPropagation();
      var on = panel.classList.toggle('pnq-rk-max');
      maxBtn.textContent = on ? '⤡' : '⤢';
      if (!on) clampPanel(panel);
    };
    actWrap.insertBefore(maxBtn, actWrap.firstChild);
    head.addEventListener('dblclick', function (ev) {
      if (ev.target.closest('button')) return;
      maxBtn.click();
    });
  }

  function bindActionTools(panel) {
    if (!panel.querySelector('.pnq-rack-bar') || panel.querySelector('.pnq-rk-enh-tools')) return;
    var bar = panel.querySelector('.pnq-rack-bar');
    var tools = document.createElement('div');
    tools.className = 'pnq-rk-enh-tools';

    var q = document.createElement('input');
    q.type = 'search';
    q.className = 'pnq-rk-q';
    q.placeholder = 'Filter device name, vendor, or port (e.g. Et0/0)...';
    q.value = rkQuery;
    q.oninput = function () {
      rkQuery = q.value || '';
      filterUnits(panel);
    };

    var cnt = document.createElement('span');
    cnt.className = 'pnq-rk-cnt';

    var autoBtn = document.createElement('button');
    autoBtn.type = 'button';
    autoBtn.className = 'pnq-rk-btn primary';
    autoBtn.textContent = 'Auto-Group by Role';
    autoBtn.title = 'Automatically assign switches, routers, firewalls, and hosts into dedicated racks';
    autoBtn.onclick = function () {
      var mapped = autoGroupMap(latestRackData, panel);
      var ta = panel.querySelector('.pnq-rack-ta');
      var applyBtn = panel.querySelector('.pnq-pp-paint');
      if (ta && applyBtn && Object.keys(mapped).length) {
        ta.value = JSON.stringify(mapped, null, 2);
        ta.dispatchEvent(new Event('input', { bubbles: true }));
        ta.dispatchEvent(new Event('change', { bubbles: true }));
        applyBtn.click();
      }
    };

    var resetBtn = document.createElement('button');
    resetBtn.type = 'button';
    resetBtn.className = 'pnq-rk-btn danger';
    resetBtn.textContent = 'Reset';
    resetBtn.title = 'Unassign all devices back to Unassigned';
    resetBtn.onclick = function () {
      var ta = panel.querySelector('.pnq-rack-ta');
      var applyBtn = panel.querySelector('.pnq-pp-paint');
      if (ta && applyBtn) {
        ta.value = '{}';
        ta.dispatchEvent(new Event('input', { bubbles: true }));
        ta.dispatchEvent(new Event('change', { bubbles: true }));
        applyBtn.click();
      }
    };

    var svgBtn = document.createElement('button');
    svgBtn.type = 'button';
    svgBtn.className = 'pnq-rk-btn';
    svgBtn.textContent = 'Download SVG';
    svgBtn.onclick = function () {
      var svgEl = panel.querySelector('.pnq-rack-canvas svg');
      if (!svgEl) return;
      var xml = buildThemedSvgString(svgEl);
      var blob = new Blob([xml], { type: 'image/svg+xml' });
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url;
      a.download = 'pnetlab-rack-view.svg';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    };

    var mdBtn = document.createElement('button');
    mdBtn.type = 'button';
    mdBtn.className = 'pnq-rk-btn';
    mdBtn.textContent = 'Copy MD';
    mdBtn.onclick = function () {
      var md = buildMarkdown(latestRackData);
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(md).catch(function () {});
      }
      mdBtn.textContent = 'Copied!';
      setTimeout(function () { mdBtn.textContent = 'Copy MD'; }, 1200);
    };

    var jsonBtn = document.createElement('button');
    jsonBtn.type = 'button';
    jsonBtn.className = 'pnq-rk-btn';
    jsonBtn.textContent = 'Export JSON';
    jsonBtn.onclick = function () {
      var payload = latestRackData || { racks: [], map: autoGroupMap(null, panel) };
      var blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url;
      a.download = 'pnetlab-rack-layout.json';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    };

    tools.append(q, cnt, autoBtn, resetBtn, svgBtn, mdBtn, jsonBtn);
    bar.insertAdjacentElement('afterend', tools);
  }

  function scanAll() {
    if (rkScanning) return;
    rkScanning = true;
    try {
      ensureCss();
      wrapFetchOnce();
      var panel = document.getElementById('pnq-rack-panel');
      if (!panel) return;
      clampPanel(panel);
      bindHeaderTools(panel);
      bindActionTools(panel);
      enrichCables(panel);
      filterUnits(panel);
    } finally {
      rkScanning = false;
    }
  }

  function scheduleScan() {
    if (rkScheduled) return;
    rkScheduled = true;
    setTimeout(function () {
      rkScheduled = false;
      scanAll();
    }, 16);
  }

  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape') return;
    var panel = document.getElementById('pnq-rack-panel');
    if (!panel) return;
    var cls = Array.from(panel.querySelectorAll('.pnq-ov-head button')).find(function (b) { return b.textContent.trim() === 'Close'; });
    if (cls) cls.click();
  });

  function startObserver() {
    if (rkMo || !document.body) return;
    rkMo = new MutationObserver(function (muts) {
      for (var i = 0; i < muts.length; i++) {
        var m = muts[i];
        if (m.type !== 'childList') continue;
        var tgt = m.target;
        if (tgt && tgt.closest && tgt.closest('.pnq-rk-enh-tools, .pnq-rk-cnt')) continue;
        if (document.getElementById('pnq-rack-panel')) {
          scheduleScan();
          return;
        }
      }
    });
    rkMo.observe(document.body, { childList: true, subtree: true });
    scanAll();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startObserver);
  } else {
    startObserver();
  }

  var api = {
    version: 'azamrk2',
    scanAll: scanAll,
    autoGroupMap: autoGroupMap,
    buildMarkdown: buildMarkdown,
    buildThemedSvgString: buildThemedSvgString,
    filterUnits: filterUnits,
    setMockData: function (d) { latestRackData = d || null; },
    getState: function () { return { hasPanel: !!document.getElementById('pnq-rack-panel'), query: rkQuery, scope: labScopeSuffix() }; }
  };
  window.__pnqRkEnhancer = api;
  window.__pnqRackEnhancer = api;
})();
