/* pnetlab-protocol-inspector-enhancements.js — Universal Protocol Inspector Fixes & Enhancements
 * Maintained in Azam/Patches/ for any PNetLab VM (standalone or cluster, any theme, future .deb safe).
 * Fixes: toolbar clipping of Close(×)/Pause/Clear/Ghost on narrow/600px modals (PI-BUG-01),
 * quickbar drag overlap & pagehide sendBeacon teardown (PI-BUG-05).
 * Adds: interface pair labels R1 (e0/0), Hide Heartbeats & event search, Copy Markdown /
 * Export JSON trace, Relative/+Clock timestamps + stall alerts (Δ>5s), VLAN <id> chips.
 */
(function () {
  'use strict';
  if (window.__pnqPiEnhancerLoaded) return;
  window.__pnqPiEnhancerLoaded = true;

  var STYLE_ID = 'pnq-pi-azam-css';
  var ENH_MARKER = '/* AZAM-PATCH:PI-UI */';
  var STALL_GAP_SEC = 5.0;

  var cachedLinks = [];
  var activeEventsByNet = {}; // netId -> events[]
  var lastLaunchedMeta = null; // {src, dst, netid, proto, ts}

  function ensureCss() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      ENH_MARKER,
      /* PI-BUG-01: Keep Close(×), Pause, Clear, and Ghost always visible inside modal */
      '.pi-modal { width: 680px !important; max-width: 96vw !important; min-width: 440px !important; z-index: 100072 !important; }',
      '.pi-bar { display: flex !important; align-items: center !important; gap: 5px !important; min-width: 0 !important; flex-wrap: nowrap !important; }',
      '.pi-title, .pi-proto, .pi-fsm-badge, .pi-btn { flex: 0 0 auto !important; }',
      '.pi-status { flex: 1 1 80px !important; min-width: 0 !important; overflow: hidden !important; text-overflow: ellipsis !important; white-space: nowrap !important; }',
      '.pi-sp { flex: 0 1 8px !important; min-width: 0 !important; }',
      /* Universal filter & export toolbar row */
      '.pi-enh-bar {',
      '  display: flex; align-items: center; gap: 6px; padding: 5px 11px; flex-wrap: wrap;',
      '  background: var(--pnq-head-bg, rgba(255,255,255,0.04));',
      '  border-bottom: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.22));',
      '  font-size: 11px;',
      '}',
      '.pi-enh-q {',
      '  flex: 1 1 140px; min-width: 110px; height: 22px !important; padding: 2px 7px !important;',
      '  background: var(--pnq-input-bg, #0d1117) !important; color: var(--pnq-panel-fg, #e2e8f0) !important;',
      '  border: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.3)) !important; border-radius: 5px; font-size: 11px !important;',
      '}',
      '.pi-enh-btn {',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.14)); color: var(--pnq-panel-fg, #e2e8f0);',
      '  border: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.3)); border-radius: 5px;',
      '  padding: 2px 8px; font-size: 11px; cursor: pointer; line-height: 1.4;',
      '}',
      '.pi-enh-btn.is-on { background: var(--pnq-primary-btn-bg, #3c708a); color: #fff; border-color: var(--pnq-primary-btn-bg, #3c708a); }',
      '.pi-vlan-pill {',
      '  display: inline-block; margin-left: 6px; padding: 0 5px; border-radius: 4px;',
      '  background: rgba(56, 189, 248, 0.18); color: #38bdf8; border: 1px solid rgba(56,189,248,0.45);',
      '  font-size: 9px; font-weight: 700; vertical-align: middle;',
      '}',
      '.pi-stall-div {',
      '  margin: 4px 14%; padding: 2px 8px; text-align: center; font-size: 10px; font-weight: 600;',
      '  color: #f59e0b; background: rgba(245,158,11,0.1); border: 1px dashed rgba(245,158,11,0.4); border-radius: 5px;',
      '}',
      '.pi-evtwrap.pi-enh-hidden { display: none !important; }'
    ].join('\n');
    (document.head || document.documentElement).appendChild(st);
  }

  function isHeartbeatRow(wrapEl) {
    var chip = wrapEl.querySelector('.pi-chip');
    var label = (chip ? chip.textContent : '').trim().toLowerCase();
    var cls = (wrapEl.querySelector('.pi-evt') && wrapEl.querySelector('.pi-evt').className) || '';
    if (cls.indexOf('sev-warn') >= 0 || cls.indexOf('sev-event') >= 0) return false;
    return label === 'keepalive' || label === 'hello' || label === 'iih' || label === 'config bpdu' || label === 'rst bpdu';
  }

  function applyRowFilters(modal) {
    if (!modal || modal._piApplying) return;
    modal._piApplying = true;
    var mo = modal._pnqLadderMo;
    if (mo) {
      try { mo.takeRecords(); mo.disconnect(); } catch (_) {}
    }
    try {
      var hideHb = modal.dataset.piHideHb === '1';
      var q = (modal.dataset.piQuery || '').trim().toLowerCase();
      var clockMode = modal.dataset.piClock === '1';
      var wraps = modal.querySelectorAll('.pi-evtwrap');
      var prevTs = null;

      modal.querySelectorAll('.pi-stall-div').forEach(function (el) { el.remove(); });

      wraps.forEach(function (w) {
        var hidden = false;
        if (hideHb && isHeartbeatRow(w)) hidden = true;
        if (!hidden && q) {
          var txt = (w.textContent || '').toLowerCase();
          if (txt.indexOf(q) < 0) hidden = true;
        }
        w.classList.toggle('pi-enh-hidden', hidden);

        var tsAttr = parseFloat(w.getAttribute('data-ts') || '0');
        var timeEl = w.querySelector('.pi-time');
        if (timeEl && tsAttr > 0) {
          if (!timeEl.dataset.piRel) timeEl.dataset.piRel = timeEl.textContent;
          if (clockMode) {
            var d = new Date(tsAttr * 1000);
            timeEl.textContent = d.toTimeString().slice(0, 8);
          } else {
            timeEl.textContent = timeEl.dataset.piRel;
          }
        }

        if (!hidden && tsAttr > 0) {
          if (prevTs !== null && (tsAttr - prevTs) >= STALL_GAP_SEC) {
            var div = document.createElement('div');
            div.className = 'pi-stall-div';
            div.textContent = '⏸ +' + (tsAttr - prevTs).toFixed(1) + 's silence / stall gap';
            w.parentNode.insertBefore(div, w);
          }
          prevTs = tsAttr;
        }

        // Attach VLAN pill if matched in stored event map
        var chip = w.querySelector('.pi-chip');
        if (chip && !chip.querySelector('.pi-vlan-pill') && tsAttr > 0) {
          var ev = findMatchingEvent(tsAttr, chip.textContent);
          if (ev && ev.fields && ev.fields.vlan) {
            var vp = document.createElement('span');
            vp.className = 'pi-vlan-pill';
            vp.textContent = 'VLAN ' + ev.fields.vlan;
            chip.appendChild(vp);
          }
        }
      });
    } finally {
      if (mo && modal._pnqLadderEl) {
        try {
          mo.takeRecords();
          mo.observe(modal._pnqLadderEl, { childList: true });
        } catch (_) {}
      }
      modal._piApplying = false;
    }
  }

  function findMatchingEvent(ts, chipLabel) {
    var nets = Object.keys(activeEventsByNet);
    for (var i = 0; i < nets.length; i++) {
      var arr = activeEventsByNet[nets[i]] || [];
      for (var j = 0; j < arr.length; j++) {
        if (Math.abs((arr[j].ts || 0) - ts) < 0.01 && (!chipLabel || chipLabel.indexOf(arr[j].label) === 0)) {
          return arr[j];
        }
      }
    }
    return null;
  }

  function findLinkForModal(modal) {
    var aEl = modal.querySelector('.pi-head-a');
    var bEl = modal.querySelector('.pi-head-b');
    var aName = aEl ? (aEl.dataset.piBaseName || aEl.textContent.trim()) : '';
    var bName = bEl ? (bEl.dataset.piBaseName || bEl.textContent.trim()) : '';
    if (lastLaunchedMeta && lastLaunchedMeta.netid != null && (Date.now() - lastLaunchedMeta.ts < 8000)) {
      var exact = cachedLinks.find(function (l) { return String(l.network_id) === String(lastLaunchedMeta.netid); });
      if (exact) return exact;
    }
    return cachedLinks.find(function (l) {
      return (l.a === aName && l.b === bName) || (l.a === bName && l.b === aName);
    }) || null;
  }

  function buildMarkdownReport(modal) {
    var title = (modal.querySelector('.pi-title') && modal.querySelector('.pi-title').textContent.trim()) || 'Protocol Inspector';
    var proto = (modal.querySelector('.pi-proto') && modal.querySelector('.pi-proto').value) || '';
    var fsm = (modal.querySelector('.pi-fsm-badge') && modal.querySelector('.pi-fsm-badge').textContent.trim()) || '';
    var aHead = (modal.querySelector('.pi-head-a') && modal.querySelector('.pi-head-a').textContent.trim()) || 'A';
    var bHead = (modal.querySelector('.pi-head-b') && modal.querySelector('.pi-head-b').textContent.trim()) || 'B';
    var lines = ['# ' + title + ' (' + String(proto).toUpperCase() + (fsm ? ' — ' + fsm : '') + ')', ''];
    lines.push('| Time | Direction | Message | Detail |');
    lines.push('| :--- | :--- | :--- | :--- |');
    modal.querySelectorAll('.pi-evtwrap:not(.pi-enh-hidden)').forEach(function (w) {
      var tm = (w.querySelector('.pi-time') && w.querySelector('.pi-time').textContent.trim()) || '';
      var evt = w.querySelector('.pi-evt');
      var dir = evt && evt.classList.contains('ab') ? aHead + ' -> ' + bHead : bHead + ' -> ' + aHead;
      var msg = (w.querySelector('.pi-chip') && w.querySelector('.pi-chip').textContent.trim()) || '';
      var why = (w.querySelector('.pi-why') && w.querySelector('.pi-why').textContent.trim()) || '';
      lines.push('| ' + tm + ' | ' + dir + ' | ' + msg + ' | ' + why.replace(/\|/g, '/') + ' |');
    });
    return lines.join('\n');
  }

  function enhanceModal(modal) {
    if (!modal || modal.dataset.pnqPiEnhanced === '1') return;
    modal.dataset.pnqPiEnhanced = '1';
    ensureCss();

    // Drag safety clamp below #pnetlab-quickbar (PI-BUG-05)
    var bar = modal.querySelector('.pi-bar');
    if (bar && !window.__pnqPiGlobalClampBound) {
      window.__pnqPiGlobalClampBound = true;
      window.addEventListener('mouseup', function () {
        document.querySelectorAll('.pi-modal').forEach(function (m) {
          if (parseFloat(m.style.top || '99') < 62) m.style.top = '64px';
        });
      });
    }

    // Apply preselected protocol if launched from Network Watcher
    if (lastLaunchedMeta && lastLaunchedMeta.proto && (Date.now() - lastLaunchedMeta.ts < 5000)) {
      var pSel = modal.querySelector('.pi-proto');
      if (pSel) {
        for (var i = 0; i < pSel.options.length; i++) {
          if (pSel.options[i].value === lastLaunchedMeta.proto) {
            pSel.value = lastLaunchedMeta.proto;
            pSel.dispatchEvent(new Event('change', { bubbles: true }));
            break;
          }
        }
      }
    }

    // Inject interface pair subtitles in .pi-head-a / .pi-head-b
    var lk = findLinkForModal(modal);
    var headA = modal.querySelector('.pi-head-a');
    var headB = modal.querySelector('.pi-head-b');
    if (headA && !headA.dataset.piBaseName) headA.dataset.piBaseName = headA.textContent.trim();
    if (headB && !headB.dataset.piBaseName) headB.dataset.piBaseName = headB.textContent.trim();
    if (lk) {
      modal.dataset.piNetId = String(lk.network_id || '');
      var aIf = lk.a_iface || lk.a_if || '';
      var bIf = lk.b_iface || lk.b_if || '';
      var applyHeads = function () {
        if (headA && aIf && headA.textContent.indexOf('(') < 0) headA.textContent = (lk.a || headA.dataset.piBaseName) + ' (' + aIf + ')';
        if (headB && bIf && headB.textContent.indexOf('(') < 0) headB.textContent = (lk.b || headB.dataset.piBaseName) + ' (' + bIf + ')';
      };
      applyHeads();
      setTimeout(applyHeads, 60);
    }

    // Add universal Filter & Export bar between .pi-heads and .pi-fsm/.pi-ladder
    var heads = modal.querySelector('.pi-heads');
    if (heads && !modal.querySelector('.pi-enh-bar')) {
      var eb = document.createElement('div');
      eb.className = 'pi-enh-bar';

      var qIn = document.createElement('input');
      qIn.type = 'text';
      qIn.className = 'pi-enh-q';
      qIn.placeholder = 'Filter IP, RID, AS, error...';
      qIn.oninput = function () {
        modal.dataset.piQuery = qIn.value || '';
        applyRowFilters(modal);
      };

      var hbBtn = document.createElement('button');
      hbBtn.type = 'button';
      hbBtn.className = 'pi-enh-btn';
      hbBtn.textContent = 'Hide Heartbeats';
      hbBtn.title = 'Hide repetitive KEEPALIVE / Hello / steady BPDUs';
      hbBtn.onclick = function () {
        var on = modal.dataset.piHideHb !== '1';
        modal.dataset.piHideHb = on ? '1' : '0';
        hbBtn.classList.toggle('is-on', on);
        applyRowFilters(modal);
      };

      var tmBtn = document.createElement('button');
      tmBtn.type = 'button';
      tmBtn.className = 'pi-enh-btn';
      tmBtn.textContent = '+0.0s';
      tmBtn.title = 'Toggle relative (+0.0s) vs wall-clock (HH:MM:SS) timestamps';
      tmBtn.onclick = function () {
        var on = modal.dataset.piClock !== '1';
        modal.dataset.piClock = on ? '1' : '0';
        tmBtn.classList.toggle('is-on', on);
        tmBtn.textContent = on ? 'Clock' : '+0.0s';
        applyRowFilters(modal);
      };

      var cpBtn = document.createElement('button');
      cpBtn.type = 'button';
      cpBtn.className = 'pi-enh-btn';
      cpBtn.textContent = 'Copy MD';
      cpBtn.onclick = function () {
        var md = buildMarkdownReport(modal);
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(md).catch(function () {});
        }
        cpBtn.textContent = 'Copied!';
        setTimeout(function () { cpBtn.textContent = 'Copy MD'; }, 1200);
      };

      var exBtn = document.createElement('button');
      exBtn.type = 'button';
      exBtn.className = 'pi-enh-btn';
      exBtn.textContent = 'Export JSON';
      exBtn.onclick = function () {
        var keys = Object.keys(activeEventsByNet);
        var nid = modal.dataset.piNetId || (activeEventsByNet['default'] ? 'default' : (keys.length === 1 ? keys[0] : 'default'));
        var data = { title: (modal.querySelector('.pi-title') && modal.querySelector('.pi-title').textContent.trim()) || '', events: activeEventsByNet[nid] || [] };
        var blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'prototrace-net' + nid + '.json';
        a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
      };

      eb.append(qIn, hbBtn, tmBtn, cpBtn, exBtn);
      heads.insertAdjacentElement('afterend', eb);
    }

    var ladder = modal.querySelector('.pi-ladder');
    if (ladder && typeof MutationObserver !== 'undefined') {
      modal._pnqLadderEl = ladder;
      modal._pnqLadderMo = new MutationObserver(function () { applyRowFilters(modal); });
      modal._pnqLadderMo.observe(ladder, { childList: true });
    }
  }

  // Passive fetch interceptor to capture ?list=1 link metadata and per-event VLAN/fields cleanly
  var origFetch = window.fetch;
  if (typeof origFetch === 'function') {
    window.fetch = function (input) {
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      var p = origFetch.apply(this, arguments);
      if (url.indexOf('/pnq-prototrace.php') >= 0) {
        p.then(function (resp) {
          if (!resp || !resp.ok) return;
          resp.clone().json().then(function (j) {
            if (!j) return;
            if (Array.isArray(j.links)) cachedLinks = j.links;
            if (Array.isArray(j.events)) {
              var m = url.match(/network_id=(\d+)/);
              var nid = (m && m[1]) || 'default';
              var cur = activeEventsByNet[nid] || [];
              var seen = new Set(cur.map(function (e) { return e.seq; }));
              j.events.forEach(function (ev) {
                if (ev.seq == null || !seen.has(ev.seq)) {
                  if (ev.seq != null) seen.add(ev.seq);
                  cur.push(ev);
                  if (cur.length > 2000) cur.shift();
                }
              });
              activeEventsByNet[nid] = cur;
              document.querySelectorAll('.pi-modal').forEach(applyRowFilters);
            }
          }).catch(function () {});
        }).catch(function () {});
      }
      return p;
    };
  }

  // Record launch metadata from .action-protoinspect clicks
  document.addEventListener('click', function (ev) {
    var tr = ev.target && ev.target.closest && ev.target.closest('.action-protoinspect');
    if (tr) {
      lastLaunchedMeta = {
        src: tr.getAttribute('data-src'),
        dst: tr.getAttribute('data-dst'),
        netid: tr.getAttribute('data-netid'),
        proto: tr.getAttribute('data-proto') || '',
        ts: Date.now()
      };
    }
  }, true);

  // PI-BUG-05: Stop active pnet-prototrace-* daemon on tab close / navigation
  window.addEventListener('pagehide', function () {
    var active = document.querySelector('.pi-modal .pi-start.on');
    if (active && navigator.sendBeacon) {
      var m = active.closest('.pi-modal');
      var nid = m && m.dataset.piNetId ? parseInt(m.dataset.piNetId, 10) : 0;
      try {
        navigator.sendBeacon('/pnq-prototrace.php', new Blob([JSON.stringify({ action: 'stop', network_id: nid })], { type: 'application/json' }));
      } catch (_) {}
    }
  });

  function scan() {
    ensureCss();
    document.querySelectorAll('.pi-modal').forEach(enhanceModal);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', scan);
  } else {
    scan();
  }
  if (typeof MutationObserver !== 'undefined') {
    var piScanTimer = 0;
    new MutationObserver(function () {
      if (piScanTimer) return;
      piScanTimer = setTimeout(function () { piScanTimer = 0; scan(); }, 60);
    }).observe(document.documentElement, { childList: true, subtree: true });
  }

  window.__pnqPiEnhancer = {
    version: '1.0.0',
    applyFiltersNow: function () { document.querySelectorAll('.pi-modal').forEach(applyRowFilters); },
    buildMarkdown: function () {
      var m = document.querySelector('.pi-modal');
      return m ? buildMarkdownReport(m) : '';
    },
    ingestMockEvents: function (nid, evs, links) {
      if (Array.isArray(links)) cachedLinks = links;
      activeEventsByNet[String(nid)] = evs || [];
      document.querySelectorAll('.pi-modal').forEach(applyRowFilters);
    }
  };
})();
