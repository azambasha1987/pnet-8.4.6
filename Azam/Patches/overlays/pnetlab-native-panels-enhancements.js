/* AZAM-PATCH:NP-JS — Universal Enhancements for Native PNetLab Panels
 * Enhances Node Resource Graph (.pnq-ns-panel), AI Lab Builder (#pnq-ai-panel),
 * Lab Tasks/Validation (.pnq-lt-panel / .pnq-vw-content), Notification History (#pnq-nh-panel),
 * Smart Annotations (.pnq-sa-panel), NetEm WAN (#pnq-netem-panel), and RoCE Lab (#pnq-roce-modal).
 * 100% pure Vanilla JS, zero background polling, Chrome & Firefox compatible.
 */
(function () {
  'use strict';
  if (window.__pnqNativePanels) return;

  var TOP_MIN = 58;

  function makeEl(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    return el;
  }

  function copyText(text, btn) {
    var done = function () {
      if (!btn) return;
      var orig = btn.dataset.origLabel || btn.textContent;
      btn.dataset.origLabel = orig;
      btn.textContent = 'Copied!';
      setTimeout(function () {
        if (btn && btn.isConnected) btn.textContent = orig;
      }, 1400);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () {
        fallbackCopy(text);
        done();
      });
    } else {
      fallbackCopy(text);
      done();
    }
  }

  function fallbackCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.cssText = 'position:fixed;left:-9999px;top:-9999px;opacity:0;';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) {}
    ta.remove();
  }

  function downloadFile(filename, mime, text) {
    var blob = new Blob([text], { type: mime });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
  }

  function clampTop(panel) {
    if (!panel || !panel.isConnected) return;
    var r = panel.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return;
    if (r.top < TOP_MIN) {
      var curTop = parseFloat(panel.style.top);
      panel.style.top = (Number.isFinite(curTop) ? Math.max(TOP_MIN, curTop) : TOP_MIN) + 'px';
    }
  }

  function makeDraggable(panel, handleSelector, ignoreSelector) {
    if (!panel || panel.dataset.npDrag === '1') return;
    var handle = panel.querySelector(handleSelector);
    if (!handle) return;
    panel.dataset.npDrag = '1';
    handle.addEventListener('mousedown', function (e) {
      if (e.button !== 0) return;
      if (ignoreSelector && e.target.closest(ignoreSelector)) return;
      e.preventDefault();
      var r = panel.getBoundingClientRect();
      var startX = e.clientX;
      var startY = e.clientY;
      var baseLeft = r.left;
      var baseTop = Math.max(TOP_MIN, r.top);
      panel.style.right = 'auto';
      panel.style.bottom = 'auto';
      panel.style.left = baseLeft + 'px';
      panel.style.top = baseTop + 'px';
      function onMove(ev) {
        var nx = Math.max(8, Math.min(window.innerWidth - Math.min(r.width, 160), baseLeft + (ev.clientX - startX)));
        var ny = Math.max(TOP_MIN, Math.min(window.innerHeight - 44, baseTop + (ev.clientY - startY)));
        panel.style.left = nx + 'px';
        panel.style.top = ny + 'px';
      }
      function onUp() {
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
      }
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
    });
  }

  function attachTopClampObserver(panel) {
    if (!panel || panel.dataset.npClamp === '1') return;
    panel.dataset.npClamp = '1';
    clampTop(panel);
    if (!window.__pnqNpGlobalClampBound) {
      window.__pnqNpGlobalClampBound = true;
      var clampAll = function () {
        document.querySelectorAll('.pnq-ns-panel, .pnq-lt-panel, .pnq-sa-panel').forEach(clampTop);
      };
      document.addEventListener('mouseup', clampAll);
      document.addEventListener('pointerup', clampAll);
    }
  }

  function syncSingleSampleDots(nsPanel) {
    var svgs = nsPanel.querySelectorAll('.pnq-ns-chart svg');
    svgs.forEach(function (svg) {
      var pl = svg.querySelector('polyline');
      var pts = pl ? String(pl.getAttribute('points') || '').trim().split(/\s+/).filter(Boolean) : [];
      var existing = svg.querySelector('.pnq-ns-dot');
      if (pts.length === 1) {
        var xy = pts[0].split(',');
        if (xy.length === 2) {
          var isMem = pl.classList.contains('pnq-ns-line--mem');
          var wantCls = 'pnq-ns-dot ' + (isMem ? 'pnq-ns-dot--mem' : 'pnq-ns-dot--cpu');
          if (existing && existing.getAttribute('cx') === xy[0] && existing.getAttribute('cy') === xy[1] && existing.getAttribute('class') === wantCls) {
            return;
          }
          if (existing) existing.remove();
          var dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
          dot.setAttribute('class', wantCls);
          dot.setAttribute('cx', xy[0]);
          dot.setAttribute('cy', xy[1]);
          dot.setAttribute('r', '3.5');
          svg.appendChild(dot);
          return;
        }
      }
      if (existing) existing.remove();
    });
  }

  function enhanceNodeResourceGraph(panel) {
    if (!panel || panel.dataset.npEnh === '1') return;
    panel.dataset.npEnh = '1';
    attachTopClampObserver(panel);

    var bar = makeEl('div', 'pnq-np-bar');
    var btnRef = makeEl('button', 'pnq-np-btn', '↻ Refresh');
    btnRef.type = 'button';
    btnRef.title = 'Trigger active range refresh';
    var btnCsv = makeEl('button', 'pnq-np-btn', 'Export CSV');
    btnCsv.type = 'button';
    var btnJson = makeEl('button', 'pnq-np-btn', 'JSON');
    btnJson.type = 'button';
    var meta = makeEl('span', 'pnq-np-meta', '');
    bar.append(btnRef, btnCsv, btnJson, meta);

    var ranges = panel.querySelector('.pnq-ns-ranges');
    if (ranges && ranges.parentNode) {
      ranges.parentNode.insertBefore(bar, ranges.nextSibling);
    } else {
      panel.appendChild(bar);
    }

    function readSnapshot() {
      var titleEl = panel.querySelector('.pnq-ns-title');
      var nodeName = titleEl ? titleEl.textContent.trim() : 'node';
      var activeChip = panel.querySelector('.pnq-ns-chip--on');
      var range = activeChip ? activeChip.textContent.trim() : '15m';
      var metrics = [];
      panel.querySelectorAll('.pnq-ns-chart').forEach(function (ch) {
        var name = (ch.querySelector('.pnq-ns-metric') || {}).textContent || '';
        var now = (ch.querySelector('.pnq-ns-now') || {}).textContent || '';
        var peak = (ch.querySelector('.pnq-ns-peak') || {}).textContent || '';
        var pl = ch.querySelector('polyline');
        var ptsArr = pl ? String(pl.getAttribute('points') || '').trim().split(/\s+/).filter(Boolean) : [];
        var peakNum = parseFloat(String(peak).replace(/[^0-9.]+/g, ''));
        var avgStr = '';
        if (ptsArr.length > 0 && Number.isFinite(peakNum) && peakNum > 0) {
          var ys = ptsArr.map(function (pt) { return parseFloat((pt.split(',')[1] || '')); }).filter(Number.isFinite);
          if (ys.length > 0) {
            var vb = (ch.querySelector('svg') && ch.querySelector('svg').getAttribute('viewBox')) || '';
            var vh = parseFloat((vb.split(/\s+/)[3] || '48')) || 48;
            var meanY = ys.reduce(function (a, b) { return a + b; }, 0) / ys.length;
            var est = Math.max(0, ((vh - meanY) / vh) * peakNum);
            avgStr = est.toFixed(1);
          }
        }
        metrics.push({ metric: name.trim(), current: now.trim(), peak: peak.trim(), avg: avgStr, points: ptsArr.length });
      });
      return { node: nodeName, range: range, capturedAt: new Date().toISOString(), metrics: metrics };
    }

    var updating = false;
    function updateDetails() {
      if (updating) return;
      updating = true;
      try {
        syncSingleSampleDots(panel);
        var snap = readSnapshot();
        var pts = snap.metrics.length ? snap.metrics[0].points : 0;
        var avgs = snap.metrics.filter(function (m) { return m.avg; }).map(function (m) {
          return (m.metric.split(/\s+/)[0] || '') + ' avg ' + m.avg;
        }).join(' · ');
        var nextMeta = pts ? ((avgs ? avgs + ' · ' : '') + pts + ' pt' + (pts === 1 ? '' : 's')) : 'idle';
        if (meta.textContent !== nextMeta) meta.textContent = nextMeta;
        var empty = panel.querySelector('.pnq-ns-empty');
        if (empty && !empty.querySelector('.pnq-np-hint')) {
          var hint = makeEl('div', 'pnq-np-hint', 'Note: Host telemetry polls master-hosted QEMU/Docker nodes every 30s (satellite nodes omit proc telemetry).');
          empty.appendChild(hint);
        }
      } finally {
        updating = false;
      }
    }

    btnRef.addEventListener('click', function () {
      var chips = Array.prototype.slice.call(panel.querySelectorAll('.pnq-ns-chip'));
      var onIdx = chips.findIndex(function (c) { return c.classList.contains('pnq-ns-chip--on'); });
      if (onIdx >= 0 && chips[onIdx]) {
        btnRef.textContent = 'Refreshing...';
        chips[onIdx].click();
        setTimeout(function () { if (btnRef && btnRef.isConnected) btnRef.textContent = '↻ Refresh'; }, 600);
      }
    });

    btnCsv.addEventListener('click', function () {
      var s = readSnapshot();
      var csvEsc = function (v) {
        var str = String(v == null ? '' : v);
        return /[",\r\n]/.test(str) ? '"' + str.replace(/"/g, '""') + '"' : str;
      };
      var lines = ['node,range,captured_at,metric,current,peak,samples'];
      s.metrics.forEach(function (m) {
        lines.push([s.node, s.range, s.capturedAt, m.metric, m.current, m.peak, m.points].map(csvEsc).join(','));
      });
      downloadFile('telemetry-' + (s.node.replace(/[^\w.-]+/g, '_') || 'node') + '.csv', 'text/csv', lines.join('\n') + '\n');
    });

    btnJson.addEventListener('click', function () {
      var s = readSnapshot();
      downloadFile('telemetry-' + (s.node.replace(/[^\w.-]+/g, '_') || 'node') + '.json', 'application/json', JSON.stringify(s, null, 2));
    });

    var nsObsTimer = 0;
    var obs = new MutationObserver(function () {
      if (nsObsTimer) return;
      nsObsTimer = setTimeout(function () { nsObsTimer = 0; updateDetails(); }, 80);
    });
    obs.observe(panel, { childList: true, subtree: true, attributes: true, attributeFilter: ['points'] });
    updateDetails();
  }

  function enhanceAiBuilder(panel) {
    if (!panel || panel.dataset.npEnh === '1') return;
    panel.dataset.npEnh = '1';
    makeDraggable(panel, 'header', 'button, span.x, span.det, .pnq-np-headbtn');

    var hdr = panel.querySelector('header');
    var det = panel.querySelector('#pnq-ai-details');
    if (hdr) {
      var copyBtn = makeEl('button', 'pnq-np-headbtn', 'Copy');
      copyBtn.type = 'button';
      copyBtn.title = 'Copy AI build log';
      var clrBtn = makeEl('button', 'pnq-np-headbtn', 'Clear');
      clrBtn.type = 'button';
      clrBtn.title = 'Clear displayed log';
      copyBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        var logEl = panel.querySelector('#pnq-ai-log');
        copyText(logEl ? logEl.innerText.trim() : '', copyBtn);
      });
      clrBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        var logEl = panel.querySelector('#pnq-ai-log');
        if (logEl) logEl.textContent = '';
      });
      if (det && det.parentNode === hdr) {
        hdr.insertBefore(copyBtn, det);
        hdr.insertBefore(clrBtn, det);
      } else {
        hdr.append(copyBtn, clrBtn);
      }
    }

    var foot = panel.querySelector('#pnq-ai-foot');
    var ta = panel.querySelector('#pnq-ai-prompt');
    if (foot && ta) {
      var presets = [
        ['OSPF', '3-router OSPF area 0 topology on R1-R3 with loopbacks and point-to-point /30 links; verify adjacency and routes.'],
        ['BGP', '2-AS eBGP topology (AS 65001, AS 65002) with loopback peering and advertised /24 prefixes.'],
        ['Dual-Stack', '2-router dual-stack IPv4 + IPv6 topology with OSPFv2 and OSPFv3 over connected links.'],
        ['Security', 'DMZ firewall topology with Inside LAN, DMZ server, and Outside ISP router with NAT/ACL policy.']
      ];
      var row = makeEl('div', 'pnq-np-presets');
      presets.forEach(function (pair) {
        var b = makeEl('button', 'pnq-np-btn', pair[0]);
        b.type = 'button';
        b.title = pair[1];
        b.addEventListener('click', function () {
          ta.value = pair[1];
          ta.dispatchEvent(new Event('input', { bubbles: true }));
          ta.focus();
        });
        row.appendChild(b);
      });
      foot.insertBefore(row, ta);

      ta.addEventListener('keydown', function (e) {
        if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
          e.preventDefault();
          var targetBtn = e.shiftKey ? panel.querySelector('#pnq-ai-build') : panel.querySelector('#pnq-ai-plan');
          if (targetBtn && !targetBtn.disabled) targetBtn.click();
        }
      });
    }
  }

  function enhanceNotifHistory(panel) {
    if (!panel || panel.dataset.npEnh === '1') return;
    panel.dataset.npEnh = '1';

    var activeSev = 'all';
    var searchQuery = '';

    var bar = makeEl('div', 'pnq-np-bar');
    var chips = {};
    [['all', 'All'], ['danger', 'Errors'], ['warning', 'Warn'], ['info', 'Info'], ['success', 'OK']].forEach(function (pair) {
      var b = makeEl('button', 'pnq-np-btn' + (pair[0] === 'all' ? ' pnq-np-btn--on' : ''), pair[1]);
      b.type = 'button';
      b.dataset.sev = pair[0];
      b.addEventListener('click', function () {
        activeSev = pair[0];
        Object.keys(chips).forEach(function (k) {
          chips[k].classList.toggle('pnq-np-btn--on', k === activeSev);
        });
        applyFilter();
      });
      chips[pair[0]] = b;
      bar.appendChild(b);
    });

    var inp = makeEl('input', 'pnq-np-input');
    inp.type = 'search';
    inp.placeholder = 'Filter logs...';
    inp.setAttribute('aria-label', 'Filter notifications');
    inp.addEventListener('input', function () {
      searchQuery = inp.value.trim().toLowerCase();
      applyFilter();
    });

    var btnCopy = makeEl('button', 'pnq-np-btn', 'Copy');
    btnCopy.type = 'button';
    btnCopy.addEventListener('click', function () {
      var lines = [];
      panel.querySelectorAll('#pnq-nh-list .pnq-nh-row').forEach(function (row) {
        if (row.style.display === 'none') return;
        var t = (row.querySelector('.pnq-nh-text') || {}).textContent || '';
        var tm = (row.querySelector('.pnq-nh-time') || {}).textContent || '';
        lines.push((tm ? '[' + tm + '] ' : '') + t);
      });
      copyText(lines.join('\n'), btnCopy);
    });

    bar.append(inp, btnCopy);
    var head = panel.querySelector('.pnq-nh-head');
    if (head && head.parentNode) {
      head.parentNode.insertBefore(bar, head.nextSibling);
    } else {
      panel.insertBefore(bar, panel.firstChild);
    }

    function applyFilter() {
      var list = panel.querySelector('#pnq-nh-list');
      if (!list) return;
      list.querySelectorAll('.pnq-nh-row').forEach(function (row) {
        var sevOk = activeSev === 'all' || row.classList.contains('pnq-nh-row-' + activeSev);
        var txt = (row.textContent || '').toLowerCase();
        var qOk = !searchQuery || txt.indexOf(searchQuery) !== -1;
        row.style.display = (sevOk && qOk) ? '' : 'none';
      });
    }

    var listEl = panel.querySelector('#pnq-nh-list');
    if (listEl) {
      new MutationObserver(applyFilter).observe(listEl, { childList: true });
    }
  }

  function enhanceLabTasksPanel(panel) {
    if (!panel) return;
    attachTopClampObserver(panel);
    var actions = panel.querySelector('.pnq-vw-actions');
    if (actions && actions.dataset.npEnh !== '1') {
      actions.dataset.npEnh = '1';
      var collect = function () {
        var items = [];
        panel.querySelectorAll('.pnq-vw-content article').forEach(function (art) {
          var title = ((art.querySelector('h3') || {}).textContent || '').trim();
          var ctype = ((art.querySelector('.pnq-vw-check-type') || {}).textContent || '').trim();
          var state = ((art.querySelector('.pnq-vw-check-state') || {}).textContent || '').trim();
          var details = {};
          art.querySelectorAll('dl > div').forEach(function (d) {
            var dt = ((d.querySelector('dt') || {}).textContent || '').trim();
            var dd = ((d.querySelector('dd') || {}).textContent || '').trim();
            if (dt) details[dt] = dd;
          });
          items.push({ title: title, type: ctype, state: state, details: details });
        });
        return items;
      };
      var btnCopy = makeEl('button', 'pnq-np-btn', 'Copy Report');
      btnCopy.type = 'button';
      var btnMd = makeEl('button', 'pnq-np-btn', 'Export MD');
      btnMd.type = 'button';
      var btnJson = makeEl('button', 'pnq-np-btn', 'JSON');
      btnJson.type = 'button';

      var toMarkdown = function (items) {
        var out = ['# PNetLab Validation Report', 'Generated: ' + new Date().toISOString(), ''];
        items.forEach(function (it, i) {
          out.push((i + 1) + '. **' + (it.title || 'Check') + '** (' + (it.type || '-') + ') — `' + (it.state || 'pending') + '`');
          Object.keys(it.details).forEach(function (k) {
            out.push('   - ' + k + ': ' + it.details[k]);
          });
        });
        return out.join('\n') + '\n';
      };

      btnCopy.addEventListener('click', function () { copyText(toMarkdown(collect()), btnCopy); });
      btnMd.addEventListener('click', function () { downloadFile('validation-report.md', 'text/markdown', toMarkdown(collect())); });
      btnJson.addEventListener('click', function () { downloadFile('validation-report.json', 'application/json', JSON.stringify(collect(), null, 2)); });
      actions.append(btnCopy, btnMd, btnJson);
    }
  }

  function enhanceNetemPanel(panel) {
    if (!panel || panel.dataset.npEnh === '1') return;
    panel.dataset.npEnh = '1';
    makeDraggable(panel, '.hdr', 'button, input, select');

    var presets = [
      { label: 'WAN 30ms', vals: { delay: '30', jitter: '4', loss: '0', reorder: '', bandwidth: '100000' } },
      { label: 'Long 80ms', vals: { delay: '80', jitter: '10', loss: '0.1', reorder: '', bandwidth: '50000' } },
      { label: 'Loss 2%', vals: { delay: '20', jitter: '5', loss: '2', reorder: '', bandwidth: '' } },
      { label: 'VoIP Jitter', vals: { delay: '45', jitter: '25', loss: '0.5', reorder: '', dist: 'normal' } },
      { label: 'Sat 600ms', vals: { delay: '600', jitter: '30', loss: '0.2', reorder: '', bandwidth: '10000' } }
    ];

    var row = makeEl('div', 'pnq-np-presets');
    var warnEl = makeEl('div', 'pnq-np-warn', '');
    warnEl.style.display = 'none';

    function findInputs() {
      var labels = panel.querySelectorAll('label');
      var map = {};
      labels.forEach(function (lb) {
        var txt = (lb.textContent || '').toLowerCase();
        var ctrl = lb.querySelector('input, select');
        if (!ctrl) return;
        if (txt.indexOf('bandwidth') !== -1) map.bandwidth = ctrl;
        else if (txt.indexOf('delay correlation') !== -1) map.delay_corr = ctrl;
        else if (txt.indexOf('jitter distribution') !== -1) map.dist = ctrl;
        else if (txt.indexOf('jitter') !== -1) map.jitter = ctrl;
        else if (txt.indexOf('reorder') !== -1) map.reorder = ctrl;
        else if (txt.indexOf('delay') !== -1) map.delay = ctrl;
        else if (txt.indexOf('loss correlation') !== -1) map.loss_corr = ctrl;
        else if (txt.indexOf('loss model') !== -1) map.loss_mode = ctrl;
        else if (txt.indexOf('loss') !== -1) map.loss = ctrl;
      });
      return map;
    }

    function checkReorderWarn() {
      var m = findInputs();
      var rVal = m.reorder ? parseFloat(m.reorder.value || '0') : 0;
      var dVal = m.delay ? parseFloat(m.delay.value || '0') : 0;
      if (rVal > 0 && (!Number.isFinite(dVal) || dVal <= 0)) {
        warnEl.textContent = 'Heads up: Reorder (%) requires Delay (ms) > 0 on Linux tc/netem.';
        warnEl.style.display = '';
      } else {
        warnEl.style.display = 'none';
      }
    }

    presets.forEach(function (p) {
      var b = makeEl('button', 'pnq-np-btn', p.label);
      b.type = 'button';
      b.addEventListener('click', function () {
        var m = findInputs();
        Object.keys(p.vals).forEach(function (k) {
          if (m[k]) {
            m[k].value = p.vals[k];
            m[k].dispatchEvent(new Event('input', { bubbles: true }));
            m[k].dispatchEvent(new Event('change', { bubbles: true }));
          }
        });
        checkReorderWarn();
      });
      row.appendChild(b);
    });

    var hdr = panel.querySelector('.hdr');
    if (hdr && hdr.parentNode) {
      hdr.parentNode.insertBefore(row, hdr.nextSibling);
      row.parentNode.insertBefore(warnEl, row.nextSibling);
    }
    panel.addEventListener('input', checkReorderWarn);
    panel.addEventListener('change', checkReorderWarn);
    var clrBtn = panel.querySelector('button.clear');
    if (clrBtn) {
      clrBtn.addEventListener('click', function () {
        setTimeout(checkReorderWarn, 25);
        setTimeout(checkReorderWarn, 120);
      });
    }
  }

  function enhanceRoceModal(modal) {
    if (!modal || modal.dataset.npEnh === '1') return;
    modal.dataset.npEnh = '1';

    var activeQuery = '';
    var summary = modal.querySelector('#pnq-roce-summary');
    var body = modal.querySelector('#pnq-roce-body');
    var applyInvFilter = function () {
      var q = activeQuery.trim().toLowerCase();
      modal.querySelectorAll('#pnq-roce-inventory tbody tr').forEach(function (tr) {
        tr.style.display = (!q || tr.textContent.toLowerCase().indexOf(q) !== -1) ? '' : 'none';
      });
    };

    /* NP-V2-BUG-01: Insert persistent sibling toolbar AFTER #pnq-roce-summary so 15s polling j() never wipes it out */
    if (summary && summary.parentNode && !modal.querySelector('.pnq-roce-toolbar')) {
      var bar = makeEl('div', 'pnq-np-bar pnq-roce-toolbar');
      var inp = makeEl('input', 'pnq-np-input');
      inp.type = 'search';
      inp.placeholder = 'Filter RoCE endpoints...';
      inp.style.maxWidth = '220px';
      inp.addEventListener('input', function () {
        activeQuery = inp.value || '';
        applyInvFilter();
      });

      var copyInvBtn = makeEl('button', 'pnq-np-btn', 'Copy Inventory');
      copyInvBtn.type = 'button';
      copyInvBtn.addEventListener('click', function () {
        var rows = [];
        modal.querySelectorAll('#pnq-roce-inventory tbody tr').forEach(function (tr) {
          if (tr.style.display === 'none') return;
          var cells = Array.prototype.map.call(tr.querySelectorAll('td'), function (td) {
            return td.innerText.replace(/\s+/g, ' ').trim();
          });
          if (cells.length) rows.push(cells.join(' | '));
        });
        copyText(rows.join('\n'), copyInvBtn);
      });

      var copyEvBtn = makeEl('button', 'pnq-np-btn', 'Copy Evidence');
      copyEvBtn.type = 'button';
      copyEvBtn.addEventListener('click', function () {
        var runPanel = modal.querySelector('#pnq-roce-run');
        var evText = runPanel ? runPanel.innerText.trim() : '';
        copyText(evText || modal.innerText.slice(0, 4000), copyEvBtn);
      });

      bar.append(inp, copyInvBtn, copyEvBtn);
      summary.parentNode.insertBefore(bar, body || summary.nextSibling);

      var invEl = modal.querySelector('#pnq-roce-inventory');
      if (invEl) {
        var invTimer = 0;
        new MutationObserver(function () {
          if (invTimer) return;
          invTimer = setTimeout(function () { invTimer = 0; applyInvFilter(); }, 80);
        }).observe(invEl, { childList: true, subtree: true });
      }
    }
  }

  function enhanceAll() {
    var ns = document.querySelector('.pnq-ns-panel');
    if (ns) enhanceNodeResourceGraph(ns);

    var ai = document.getElementById('pnq-ai-panel');
    if (ai) enhanceAiBuilder(ai);

    var lt = document.querySelector('.pnq-lt-panel');
    if (lt) enhanceLabTasksPanel(lt);

    var nh = document.getElementById('pnq-nh-panel');
    if (nh) enhanceNotifHistory(nh);

    var sa = document.querySelector('.pnq-sa-panel');
    if (sa) attachTopClampObserver(sa);

    var ne = document.getElementById('pnq-netem-panel');
    if (ne) enhanceNetemPanel(ne);

    var rc = document.getElementById('pnq-roce-modal');
    if (rc) enhanceRoceModal(rc);
  }

  // Global Escape-to-close handler for open native panels (only closes topmost visible native panel)
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    var active = document.activeElement;
    if (active && /^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName) && !active.classList.contains('pnq-np-input')) {
      return;
    }
    var candidates = [
      { sel: '#pnq-roce-modal:not([hidden])', btn: '.pnq-roce-minimize' },
      { sel: '#pnq-nh-panel', isVisible: function (el) { return el.style.display !== 'none'; }, btn: '.pnq-nh-iconbtn[aria-label="Close"]' },
      { sel: '.pnq-lt-panel', btn: '.pnq-lt-icon-btn[aria-label="Close"]' },
      { sel: '#pnq-netem-panel', btn: 'button.close' },
      { sel: '#pnq-ai-panel', isVisible: function (el) { return el.style.display !== 'none'; }, btn: 'header .x' },
      { sel: '.pnq-sa-panel', btn: '.pnq-sa-x' },
      { sel: '.pnq-ns-panel', btn: '.pnq-ns-x' }
    ];
    for (var i = 0; i < candidates.length; i++) {
      var c = candidates[i];
      var el = document.querySelector(c.sel);
      if (!el) continue;
      if (c.isVisible && !c.isVisible(el)) continue;
      var closeBtn = el.querySelector(c.btn);
      if (closeBtn) {
        closeBtn.click();
        e.preventDefault();
        return;
      }
    }
  });

  var moTimer = null;
  var rootObs = new MutationObserver(function () {
    if (moTimer) return;
    moTimer = setTimeout(function () {
      moTimer = null;
      enhanceAll();
    }, 30);
  });

  if (document.body) {
    rootObs.observe(document.body, { childList: true, subtree: true });
    enhanceAll();
  } else {
    document.addEventListener('DOMContentLoaded', function () {
      rootObs.observe(document.body, { childList: true, subtree: true });
      enhanceAll();
    });
  }

  window.__pnqNativePanels = {
    version: '1.0.0',
    enhanceAll: enhanceAll,
    topMin: TOP_MIN
  };
})();
