// GAP-11: Smarter Consoles (Output Filters + Presets, Ordered LCS Split Diff, Targeted Broadcast, Custom Triggers, VNC Keystroke Paste)
import { apiJSON } from '/ext/loader.js?v=evepnet128';

let smartInitialized = false;
let activeTriggers = [];
let highlightObserver = null;
let highlightRAF = 0;

function applyCustomHighlights() {
  if (!activeTriggers.length) {
    document.querySelectorAll('.xterm-rows > div').forEach((row) => {
      if (row.style.borderLeft) {
        row.style.backgroundColor = '';
        row.style.borderLeft = '';
      }
    });
    return;
  }
  const compiled = [];
  for (const t of activeTriggers) {
    if (!t || !t.pattern) continue;
    try { compiled.push({ re: new RegExp(t.pattern, 'i'), color: t.color || '#f59e0b' }); } catch (_) {}
  }
  if (!compiled.length) return;
  document.querySelectorAll('.xterm-rows > div').forEach((row) => {
    const txt = row.textContent || '';
    const hit = compiled.find((c) => c.re.test(txt));
    if (hit) {
      row.style.backgroundColor = hit.color + '26';
      row.style.borderLeft = `3px solid ${hit.color}`;
    } else if (row.style.borderLeft) {
      row.style.backgroundColor = '';
      row.style.borderLeft = '';
    }
  });
}

function ensureHighlightObserver() {
  if (highlightObserver) return;
  const root = document.querySelector('.ctabs') || document.body;
  highlightObserver = new MutationObserver(() => {
    if (!activeTriggers.length || highlightRAF) return;
    highlightRAF = requestAnimationFrame(() => {
      highlightRAF = 0;
      applyCustomHighlights();
    });
  });
  highlightObserver.observe(root, { childList: true, subtree: true, characterData: true });
}

export function initSmartConsole() {
  if (smartInitialized) return;
  smartInitialized = true;
  apiJSON('/api/ext/syntax-profiles').then((r) => {
    activeTriggers = (r && r.data) || [];
    if (activeTriggers.length) {
      ensureHighlightObserver();
      applyCustomHighlights();
    }
  }).catch(() => {});

  let mountTries = 0;
  const tryMount = () => {
    const toolbar = document.getElementById('ep-split-toolbar');
    if (!toolbar) {
      if (++mountTries < 30) setTimeout(tryMount, 350);
      return;
    }
    const buttons = [
      ['Filters & Presets', openFilterDrawer],
      ['Split Output Diff', openDiffDrawer],
      ['Broadcast Input', openBroadcastDrawer],
      ['Custom Triggers', openTriggersDrawer],
      ['VNC Paste / Controls', openVNCControlsDrawer],
    ];
    for (const [label, fn] of buttons) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'ep-btn';
      b.textContent = label;
      b.onclick = () => fn();
      toolbar.appendChild(b);
    }
  };
  document.addEventListener('ep-open-filter', (ev) => {
    openFilterDrawer(ev && ev.detail && ev.detail.pane);
  });
  tryMount();
}

function createDrawer(title) {
  const old = document.getElementById('ep-smart-drawer');
  if (old) old.remove();
  const d = document.createElement('div');
  d.id = 'ep-smart-drawer';
  d.className = 'ep-smart-drawer';
  const head = document.createElement('div');
  head.className = 'ep-modal-head';
  const h = document.createElement('strong');
  h.textContent = title;
  const close = document.createElement('button');
  close.className = 'ep-btn';
  close.textContent = '×';
  close.onclick = () => {
    d.remove();
    window.dispatchEvent(new Event('resize'));
  };
  head.append(h, close);
  const body = document.createElement('div');
  d.append(head, body);
  const stage = document.getElementById('ep-console-stage');
  (stage || document.body).appendChild(d);
  window.dispatchEvent(new Event('resize'));
  return body;
}

function collectPaneTextLines(paneEl) {
  if (!paneEl) return [];
  const rows = paneEl.querySelectorAll('.xterm-rows > div');
  if (rows.length > 0) {
    return Array.from(rows).map((r) => r.textContent || '');
  }
  return (paneEl.innerText || '').split('\n');
}

function openFilterDrawer(targetPane = null) {
  const body = createDrawer('Per-Pane Output Filter (Zero Server RAM)');
  body.innerHTML = `
    <div class="ep-row">
      <button class="ep-btn ep-preset" data-re="(error|traceback|fail|crit|alert|emerg)">Errors / Tracebacks</button>
      <button class="ep-btn ep-preset" data-re="(bgp|ospf|neighbor|adjchg|established)">BGP / OSPF</button>
      <button class="ep-btn ep-preset" data-re="(down|administratively down|link-3-updown)">Interface Down</button>
    </div>
    <div class="ep-row"><input id="ep-flt-re" class="ep-input" placeholder="Regex pattern e.g. 10\\.0\\.|bgp"></div>
    <div id="ep-flt-res" style="max-height:300px;overflow:auto;margin-top:8px"></div>
  `;
  const runFilter = () => {
    const pat = body.querySelector('#ep-flt-re').value;
    const out = body.querySelector('#ep-flt-res');
    out.innerHTML = '';
    let re;
    try { re = new RegExp(pat || '.', 'i'); } catch (e) { out.textContent = e.message; return; }
    const active = targetPane
      || document.querySelector('.ep-split-cell.is-active .ctab-pane')
      || Array.from(document.querySelectorAll('.ctab-pane')).find((p) => p.style.display !== 'none')
      || document.querySelector('.ctab-pane');
    const lines = collectPaneTextLines(active).filter((ln) => re.test(ln));
    for (const ln of lines.slice(-200)) {
      const div = document.createElement('div');
      div.className = 'ep-filter-line';
      div.textContent = ln;
      out.appendChild(div);
    }
    if (!lines.length) out.textContent = 'No matching lines in visible terminal buffer.';
  };
  body.querySelectorAll('.ep-preset').forEach((b) => {
    b.onclick = () => { body.querySelector('#ep-flt-re').value = b.dataset.re; runFilter(); };
  });
  body.querySelector('#ep-flt-re').oninput = runFilter;
  runFilter();
}

function computeLineDiff(leftLines, rightLines) {
  const a = leftLines.filter((l) => l.trim() !== '').slice(-250);
  const b = rightLines.filter((l) => l.trim() !== '').slice(-250);
  const m = a.length, n = b.length;
  const dp = Array.from({ length: m + 1 }, () => new Uint16Array(n + 1));
  for (let i = m - 1; i >= 0; i--) {
    for (let j = n - 1; j >= 0; j--) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const ops = [];
  let i = 0, j = 0;
  while (i < m && j < n) {
    if (a[i] === b[j]) { ops.push({ kind: 'eq', line: a[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { ops.push({ kind: 'del', line: a[i] }); i++; }
    else { ops.push({ kind: 'add', line: b[j] }); j++; }
  }
  while (i < m) ops.push({ kind: 'del', line: a[i++] });
  while (j < n) ops.push({ kind: 'add', line: b[j++] });
  return ops;
}

function openDiffDrawer() {
  const body = createDrawer('Side-by-Side Split Output Diff');
  const collectCandidates = () => {
    const cellPanes = Array.from(document.querySelectorAll('.ep-split-cell')).map((cell, i) => {
      const pane = cell.querySelector('.ctab-pane');
      return pane ? { pane, label: cell.dataset.paneLabel || `Pane ${i + 1}` } : null;
    }).filter(Boolean);
    if (cellPanes.length >= 2) return cellPanes;
    const tabs = Array.from(document.querySelectorAll('.ctabs-bar .ctab'));
    return Array.from(document.querySelectorAll('.ctabs-panes .ctab-pane')).map((pane, i) => ({
      pane,
      label: pane.dataset.epLabel || (tabs[i] && tabs[i].textContent.trim()) || `Tab ${i + 1}`,
    }));
  };

  const candidates = collectCandidates();
  if (candidates.length < 2) {
    body.textContent = 'Open at least 2 terminal panes (or switch to 1x2 / 2x2 split) to compare outputs.';
    return;
  }

  body.innerHTML = `
    <div class="ep-row" style="gap:6px;flex-wrap:wrap;margin-bottom:6px">
      <select id="ep-diff-left" class="ep-select" style="flex:1;min-width:110px"></select>
      <span style="font-size:11px;opacity:.7">vs</span>
      <select id="ep-diff-right" class="ep-select" style="flex:1;min-width:110px"></select>
    </div>
    <div class="ep-row" style="gap:6px;flex-wrap:wrap;margin-bottom:6px">
      <label class="ep-check-chip"><input type="checkbox" id="ep-diff-only"><span>Changes Only</span></label>
      <button id="ep-diff-ref" class="ep-btn">↻ Refresh</button>
      <button id="ep-diff-copy" class="ep-btn">Copy Diff</button>
    </div>
    <div id="ep-diff-out" style="max-height:320px;overflow:auto"></div>
  `;
  const selL = body.querySelector('#ep-diff-left');
  const selR = body.querySelector('#ep-diff-right');
  candidates.forEach((c, idx) => {
    const o1 = document.createElement('option');
    o1.value = String(idx);
    o1.textContent = c.label;
    selL.appendChild(o1);
    const o2 = document.createElement('option');
    o2.value = String(idx);
    o2.textContent = c.label;
    selR.appendChild(o2);
  });
  selL.value = '0';
  selR.value = String(candidates.length > 1 ? 1 : 0);

  let lastDiffText = '';
  const renderDiff = () => {
    const out = body.querySelector('#ep-diff-out');
    out.innerHTML = '';
    const leftC = candidates[Number(selL.value)] || candidates[0];
    const rightC = candidates[Number(selR.value)] || candidates[1];
    const onlyChanges = body.querySelector('#ep-diff-only').checked;
    const ops = computeLineDiff(collectPaneTextLines(leftC.pane), collectPaneTextLines(rightC.pane));
    const shown = onlyChanges ? ops.filter((op) => op.kind !== 'eq') : ops;
    lastDiffText = shown.map((op) => `${op.kind === 'eq' ? '  ' : op.kind === 'del' ? '- ' : '+ '}${op.line}`).join('\n');
    if (!shown.length) {
      const empty = document.createElement('div');
      empty.className = 'ep-status-note';
      empty.textContent = ops.length ? 'Selected terminals have identical output.' : 'No non-empty output lines captured in selected panes yet.';
      out.appendChild(empty);
      return;
    }
    for (const op of shown) {
      const span = document.createElement('span');
      span.className = op.kind === 'eq' ? 'ep-diff-eq' : op.kind === 'del' ? 'ep-diff-del' : 'ep-diff-add';
      span.textContent = (op.kind === 'eq' ? '  ' : op.kind === 'del' ? '- ' : '+ ') + op.line;
      out.appendChild(span);
    }
  };
  selL.onchange = renderDiff;
  selR.onchange = renderDiff;
  body.querySelector('#ep-diff-only').onchange = renderDiff;
  body.querySelector('#ep-diff-ref').onclick = renderDiff;
  body.querySelector('#ep-diff-copy').onclick = () => {
    const copyBtn = body.querySelector('#ep-diff-copy');
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(lastDiffText || '').catch(() => {});
    }
    copyBtn.textContent = 'Copied!';
    setTimeout(() => { if (copyBtn.isConnected) copyBtn.textContent = 'Copy Diff'; }, 1200);
  };
  renderDiff();
}

function openBroadcastDrawer() {
  const body = createDrawer('Broadcast Input Across Selected Terminal Panes');
  const inputs = Array.from(document.querySelectorAll('.xterm-helper-textarea'));
  const targetHTML = inputs.map((ta, idx) => {
    const cell = ta.closest('.ep-split-cell');
    const lbl = (cell && cell.dataset.paneLabel) || `Terminal ${idx + 1}`;
    return `<label class="ep-check-chip"><input type="checkbox" class="ep-bc-target" data-idx="${idx}" checked><span>${lbl.replace(/[<>&]/g, '')}</span></label>`;
  }).join('');
  body.innerHTML = `
    <div class="ep-row" id="ep-bc-targets">${targetHTML || '<span class="ep-status-note">No active xterm terminals detected.</span>'}</div>
    <textarea id="ep-bc-txt" class="ep-textarea" rows="4" placeholder="Enter commands to send to checked terminal panes..."></textarea>
    <div class="ep-row" style="margin-top:8px">
      <button id="ep-bc-send" class="ep-btn ep-btn-primary">Send to Checked Panes</button>
      <span id="ep-bc-msg" class="ep-status-note"></span>
    </div>
  `;
  let bcArmed = false;
  let bcTimer = null;
  const sendBtn = body.querySelector('#ep-bc-send');
  sendBtn.onclick = () => {
    const raw = body.querySelector('#ep-bc-txt').value;
    if (!raw.trim()) return;
    const checkedIdxs = Array.from(body.querySelectorAll('.ep-bc-target:checked')).map((c) => Number(c.dataset.idx));
    if (!checkedIdxs.length) {
      body.querySelector('#ep-bc-msg').textContent = 'Check at least 1 terminal target above.';
      return;
    }
    if (checkedIdxs.length > 1 && !bcArmed) {
      bcArmed = true;
      sendBtn.textContent = `Confirm Send to ${checkedIdxs.length} Panes?`;
      sendBtn.classList.add('ep-btn-warn');
      clearTimeout(bcTimer);
      bcTimer = setTimeout(() => { bcArmed = false; sendBtn.textContent = 'Send to Checked Panes'; sendBtn.classList.remove('ep-btn-warn'); }, 3500);
      return;
    }
    clearTimeout(bcTimer);
    bcTimer = null;
    bcArmed = false;
    sendBtn.textContent = 'Send to Checked Panes';
    sendBtn.classList.remove('ep-btn-warn');
    const payload = raw.endsWith('\n') ? raw : raw + '\n';
    let sent = 0;
    for (const idx of checkedIdxs) {
      const ta = inputs[idx];
      if (!ta || !ta.isConnected) continue;
      try {
        ta.focus();
        let dispatchedPaste = false;
        if (typeof ClipboardEvent === 'function' && typeof DataTransfer === 'function') {
          try {
            const dt = new DataTransfer();
            dt.setData('text/plain', payload);
            const ev = new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true });
            ta.dispatchEvent(ev);
            dispatchedPaste = !ev.defaultPrevented ? false : true;
          } catch (_) {}
        }
        if (!dispatchedPaste) {
          for (const ch of payload) {
            if (ch === '\n') {
              ta.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
              ta.dispatchEvent(new InputEvent('input', { inputType: 'insertLineBreak', data: '\r', bubbles: true }));
            } else {
              ta.value = ch;
              ta.dispatchEvent(new InputEvent('input', { inputType: 'insertText', data: ch, bubbles: true }));
            }
          }
        }
        sent++;
      } catch (_) {}
    }
    body.querySelector('#ep-bc-msg').textContent = `Broadcast dispatched to ${sent} terminal(s).`;
  };
  body.querySelector('#ep-bc-txt').addEventListener('keydown', (ev) => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') {
      ev.preventDefault();
      sendBtn.click();
    }
  });
}

async function openTriggersDrawer() {
  const body = createDrawer('Custom User Syntax Highlight Triggers');
  body.innerHTML = `
    <div class="ep-row" style="gap:6px;flex-wrap:wrap">
      <input id="ep-tr-pat" class="ep-input" style="flex:1;min-width:140px" placeholder="Regex e.g. 65001|VRF-CORE">
      <input id="ep-tr-col" type="color" value="#f59e0b">
      <button id="ep-tr-add" class="ep-btn ep-btn-primary">Add & Save</button>
    </div>
    <div id="ep-tr-msg" class="ep-status-note" style="margin-top:4px"></div>
    <div id="ep-tr-list" style="margin-top:8px;max-height:260px;overflow:auto"></div>
  `;
  const msgEl = body.querySelector('#ep-tr-msg');
  const listEl = body.querySelector('#ep-tr-list');
  let items = [];
  try {
    const r = await apiJSON('/api/ext/syntax-profiles');
    items = r.data || [];
  } catch (e) {
    msgEl.textContent = 'Load failed: ' + e.message;
  }

  const persist = async () => {
    await apiJSON('/api/ext/syntax-profiles', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(items),
    });
    activeTriggers = items.slice();
    ensureHighlightObserver();
    applyCustomHighlights();
  };

  const render = () => {
    listEl.innerHTML = '';
    if (!items.length) {
      const empty = document.createElement('div');
      empty.className = 'ep-status-note';
      empty.textContent = 'No custom syntax triggers saved.';
      listEl.appendChild(empty);
      return;
    }
    items.forEach((it, idx) => {
      const row = document.createElement('div');
      row.className = 'ep-row';
      row.style.cssText = 'justify-content:space-between;padding:4px 6px;border:1px solid var(--ep-border-subtle);border-radius:6px;margin-bottom:4px;';
      const sw = document.createElement('span');
      sw.className = 'ep-bpf-swatch';
      sw.style.background = it.color || '#f59e0b';
      const code = document.createElement('code');
      code.style.cssText = 'flex:1;margin:0 8px;overflow:hidden;text-overflow:ellipsis;';
      code.textContent = it.pattern || '';
      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'ep-btn ep-btn-danger';
      del.textContent = '×';
      del.title = 'Delete trigger';
      del.onclick = async () => {
        const [removed] = items.splice(idx, 1);
        try {
          await persist();
          msgEl.textContent = 'Removed trigger.';
          render();
        } catch (e) {
          items.splice(idx, 0, removed);
          msgEl.textContent = 'Error: ' + e.message;
        }
      };
      row.append(sw, code, del);
      listEl.appendChild(row);
    });
  };
  render();

  body.querySelector('#ep-tr-add').onclick = async () => {
    const pat = body.querySelector('#ep-tr-pat').value.trim();
    if (!pat) return;
    try { new RegExp(pat, 'i'); } catch (e) {
      msgEl.textContent = 'Invalid regex: ' + e.message;
      return;
    }
    try {
      items.push({ pattern: pat, color: body.querySelector('#ep-tr-col').value });
      await persist();
      body.querySelector('#ep-tr-pat').value = '';
      msgEl.textContent = 'Trigger saved cleanly.';
      render();
    } catch (e) {
      items.pop();
      msgEl.textContent = 'Save error: ' + e.message;
    }
  };
}

function openVNCControlsDrawer() {
  const body = createDrawer('VNC Keystroke Paste Macro & Scaling Controls');
  body.innerHTML = `
    <div class="ep-row">
      <button class="ep-btn ep-scale" data-scale="fit">Scale: Fit</button>
      <button class="ep-btn ep-scale" data-scale="1:1">Scale: 1:1</button>
    </div>
    <textarea id="ep-vnc-txt" class="ep-textarea" rows="5" placeholder="Paste commands for BIOS / GRUB / Firewall VNC console..."></textarea>
    <div class="ep-row" style="margin-top:8px">
      <button id="ep-vnc-type" class="ep-btn ep-btn-primary">Type Paste Text as Keystrokes</button>
      <span id="ep-vnc-msg"></span>
    </div>
  `;
  body.querySelectorAll('.ep-scale').forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll('.ctab-pane canvas').forEach((c) => {
        if (b.dataset.scale === 'fit') {
          c.style.width = '100%';
          c.style.height = '100%';
          c.style.objectFit = 'contain';
        } else {
          c.style.width = '';
          c.style.height = '';
          c.style.objectFit = '';
        }
      });
    };
  });
  let vncTyping = false;
  body.querySelector('#ep-vnc-type').onclick = async () => {
    if (vncTyping) return;
    const txt = body.querySelector('#ep-vnc-txt').value;
    const target = Array.from(document.querySelectorAll('.ctab-pane canvas, .ctab-pane[tabindex="0"]'))
      .find((el) => el.offsetParent !== null);
    if (!target) {
      body.querySelector('#ep-vnc-msg').textContent = 'No active VNC/RDP pane found.';
      return;
    }
    vncTyping = true;
    const typeBtn = body.querySelector('#ep-vnc-type');
    typeBtn.disabled = true;
    try {
      target.focus();
      for (const ch of txt) {
        const key = ch === '\n' ? 'Enter' : ch;
        target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
        target.dispatchEvent(new KeyboardEvent('keyup', { key, bubbles: true }));
        await new Promise((r) => setTimeout(r, 8));
      }
      body.querySelector('#ep-vnc-msg').textContent = `Typed ${txt.length} keystrokes cleanly.`;
    } finally {
      vncTyping = false;
      typeBtn.disabled = false;
    }
  };
}
