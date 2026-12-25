// GAP-10: IDE-Style Resizable Split Console Workspace
// Features: 1x1, 1x2, 2x1, 1+2, 2x2 layouts, draggable resize gutters (62% | 38%),
// OS color-coded tab chips, zero-drop DOM reparenting, per-pane Maximize (Esc to restore),
// capture docking, and live Theme Sync.
import { applyEpTheme, cycleEpThemeMode } from '/ext/loader.js?v=evepnet128';

const RATIO_STORAGE_KEY = 'ep_split_ratios_v1';
const VALID_MODES = ['single', '1x2', '2x1', '1p2', '2x2'];

let splitInitialized = false;
let currentMode = 'single';
let maxCellIdx = null;
let keyBound = false;

export function classifyConsoleOS(label = '') {
  const s = String(label || '').toLowerCase();
  if (!s) return 'os-linux';
  if (s.includes('capture') || s.includes('pcap') || s.includes('wireshark')) return 'os-cap';
  if (/(junos|vsrx|vmx|vjunos|vjrouter|leaf)/.test(s)) return 'os-junos';
  if (/(asav|ftd|palo|panos|forti|checkpoint|fw)/.test(s)) return 'os-fw';
  if (/(vnc|rdp|win|windows|desktop|gui)/.test(s)) return 'os-vnc';
  if (/(eos|arista|ios|nxos|csr|xrv|cat|spine|cisco|switch)/.test(s)) return 'os-eos';
  return 'os-linux';
}

function loadRatios() {
  const fallback = {
    '1x2': { col: 50, row: 50 },
    '2x1': { col: 50, row: 50 },
    '1p2': { col: 62, row: 50 },
    '2x2': { col: 50, row: 50 },
  };
  try {
    const raw = JSON.parse(localStorage.getItem(RATIO_STORAGE_KEY) || '{}');
    for (const k of Object.keys(fallback)) {
      if (raw[k] && typeof raw[k].col === 'number') fallback[k].col = clampPct(raw[k].col);
      if (raw[k] && typeof raw[k].row === 'number') fallback[k].row = clampPct(raw[k].row);
    }
  } catch (_) {}
  return fallback;
}

function saveRatio(mode, axis, pct) {
  try {
    const ratios = loadRatios();
    ratios[mode] = ratios[mode] || { col: 50, row: 50 };
    ratios[mode][axis] = clampPct(pct);
    localStorage.setItem(RATIO_STORAGE_KEY, JSON.stringify(ratios));
  } catch (_) {}
}

function clampPct(v) {
  return Math.max(20, Math.min(80, Math.round(Number(v) || 50)));
}

function themeButtonLabel() {
  let mode = 'auto';
  try { mode = localStorage.getItem('ep_theme_mode') || 'auto'; } catch (_) {}
  const resolved = applyEpTheme();
  return mode === 'auto' ? `Theme: Auto (${resolved})` : `Theme: ${mode}`;
}

export function decorateConsoleTabs() {
  document.querySelectorAll('.ctab').forEach((tab) => {
    if (tab.querySelector('.ep-os-dot')) return;
    const dot = document.createElement('span');
    dot.className = `ep-os-dot ${classifyConsoleOS(tab.textContent || '')}`;
    dot.style.marginRight = '5px';
    tab.insertBefore(dot, tab.firstChild);
  });
}

function ensureStageWrapper(panesHost) {
  let stage = document.getElementById('ep-console-stage');
  let main = document.getElementById('ep-console-main');
  if (!stage) {
    stage = document.createElement('div');
    stage.id = 'ep-console-stage';
    stage.className = 'ep-console-stage';
    main = document.createElement('div');
    main.id = 'ep-console-main';
    main.className = 'ep-console-main';
    panesHost.parentNode.insertBefore(stage, panesHost);
    main.appendChild(panesHost);
    stage.appendChild(main);
  }
  return { stage, main };
}

let splitMountTries = 0;

export function initSplitWorkspace() {
  if (splitInitialized) return;
  splitInitialized = true;

  const root = document.querySelector('.ctabs') || document.body;
  const panesHost = document.querySelector('.ctabs-panes');
  if (!panesHost) {
    if (++splitMountTries < 30) {
      setTimeout(() => { splitInitialized = false; initSplitWorkspace(); }, 400);
    }
    return;
  }

  ensureStageWrapper(panesHost);
  decorateConsoleTabs();

  const toolbar = document.createElement('div');
  toolbar.id = 'ep-split-toolbar';
  toolbar.className = 'ep-split-toolbar';

  const lbl = document.createElement('strong');
  lbl.textContent = 'Layout:';
  toolbar.appendChild(lbl);

  const labels = { single: '1x1', '1x2': '1x2', '2x1': '2x1', '1p2': '1+2', '2x2': '2x2' };
  for (const mode of VALID_MODES) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'ep-btn';
    btn.dataset.splitMode = mode;
    btn.textContent = labels[mode];
    btn.onclick = () => applySplitLayout(mode, panesHost);
    toolbar.appendChild(btn);
  }

  const dockCapBtn = document.createElement('button');
  dockCapBtn.type = 'button';
  dockCapBtn.className = 'ep-btn ep-btn-primary';
  dockCapBtn.textContent = '+ Dock Capture';
  dockCapBtn.onclick = () => dockCaptureFrame(panesHost);
  toolbar.appendChild(dockCapBtn);

  const themeBtn = document.createElement('button');
  themeBtn.type = 'button';
  themeBtn.id = 'ep-theme-sync-btn';
  themeBtn.className = 'ep-btn';
  themeBtn.textContent = themeButtonLabel();
  themeBtn.title = 'Cycle theme mode: Auto (follow host) -> Dark -> Light -> Solarized Light';
  themeBtn.onclick = () => {
    cycleEpThemeMode();
    themeBtn.textContent = themeButtonLabel();
  };
  const syncThemeLabel = () => {
    if (themeBtn.isConnected) themeBtn.textContent = themeButtonLabel();
  };
  window.addEventListener('storage', syncThemeLabel);
  window.addEventListener('pnq:theme-change', syncThemeLabel);
  window.addEventListener('pnq:theme-changed', syncThemeLabel);
  toolbar.appendChild(themeBtn);

  root.insertBefore(toolbar, root.firstChild);
  syncToolbarActive(currentMode);

  if (!keyBound) {
    keyBound = true;
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && maxCellIdx !== null) {
        setMaximizedCell(null);
      }
    });
  }

  const qp = new URLSearchParams(location.search);
  const reqNodes = (qp.get('nodes') || '').split(',').map((s) => s.trim()).filter(Boolean);
  if (reqNodes.length > 0) {
    const waitAndOpen = (tries) => {
      const list = document.getElementById('node-list');
      const ready = list && reqNodes.some((id) => list.querySelector(`[data-nid="${CSS.escape(id)}"]`));
      if (ready) {
        reqNodes.forEach((id) => {
          const btn = list.querySelector(`[data-nid="${CSS.escape(id)}"] button, button[data-nid="${CSS.escape(id)}"], [data-nid="${CSS.escape(id)}"]`);
          if (btn) btn.click();
        });
        decorateConsoleTabs();
        const urlMode = qp.get('split');
        const startMode = (urlMode && VALID_MODES.includes(urlMode)) ? urlMode : '2x2';
        setTimeout(() => applySplitLayout(startMode, panesHost), 650);
      } else if (tries > 0) {
        setTimeout(() => waitAndOpen(tries - 1), 250);
      }
    };
    waitAndOpen(20);
    return;
  }

  const urlMode = qp.get('split');
  const savedMode = localStorage.getItem('ep_console_split_mode') || 'single';
  const startMode = (urlMode && VALID_MODES.includes(urlMode)) ? urlMode : savedMode;
  if (startMode !== 'single') {
    setTimeout(() => applySplitLayout(startMode, panesHost), 500);
  }
}

function syncToolbarActive(mode) {
  document.querySelectorAll('#ep-split-toolbar [data-split-mode]').forEach((b) => {
    b.classList.toggle('is-active', b.dataset.splitMode === mode);
  });
}

function setMaximizedCell(cellIdx) {
  const grid = document.getElementById('ep-split-grid');
  if (!grid) return;
  maxCellIdx = cellIdx;
  grid.classList.toggle('has-max', cellIdx !== null);
  grid.querySelectorAll('.ep-split-cell').forEach((c) => {
    const match = cellIdx !== null && c.dataset.cellIdx === String(cellIdx);
    c.classList.toggle('is-maximized', match);
    const btn = c.querySelector('.ep-pane-max-btn');
    if (btn) {
      btn.classList.toggle('is-max', match);
      btn.textContent = match ? '⤡' : '⤢';
      btn.title = match ? 'Restore split panes (Esc)' : 'Maximize pane';
    }
  });
  window.dispatchEvent(new Event('resize'));
}

function activateCell(cell) {
  document.querySelectorAll('.ep-split-cell.is-active').forEach((c) => c.classList.remove('is-active'));
  if (!cell) return;
  cell.classList.add('is-active');
  const name = (cell.dataset.paneLabel || '').trim();
  if (name) {
    try { localStorage.setItem('ep_console_active_node', name); } catch (_) {}
  }
}

function createGutter(axis, mode, grid) {
  const g = document.createElement('div');
  g.className = `ep-split-gutter ep-split-gutter-${axis}`;
  g.dataset.axis = axis;
  g.title = 'Drag to resize · Double-click to reset 50%';

  g.addEventListener('dblclick', () => {
    const prop = axis === 'v' ? '--ep-col-ratio' : '--ep-row-ratio';
    grid.style.setProperty(prop, '50%');
    saveRatio(mode, axis === 'v' ? 'col' : 'row', 50);
    window.dispatchEvent(new Event('resize'));
  });

  g.addEventListener('pointerdown', (startEv) => {
    startEv.preventDefault();
    g.classList.add('is-dragging');
    const rect = grid.getBoundingClientRect();
    let pill = document.getElementById('ep-split-ratio-pill');
    if (!pill) {
      pill = document.createElement('div');
      pill.id = 'ep-split-ratio-pill';
      pill.className = 'ep-split-ratio-pill';
      document.body.appendChild(pill);
    }

    let raf = 0;
    let lastPct = 50;
    const applyPos = (ev) => {
      const rawPct = axis === 'v'
        ? ((ev.clientX - rect.left) / Math.max(1, rect.width)) * 100
        : ((ev.clientY - rect.top) / Math.max(1, rect.height)) * 100;
      lastPct = clampPct(rawPct);
      const prop = axis === 'v' ? '--ep-col-ratio' : '--ep-row-ratio';
      grid.style.setProperty(prop, `${lastPct}%`);
      pill.textContent = `${lastPct}% | ${100 - lastPct}%`;
      pill.style.left = `${Math.min(window.innerWidth - 96, Math.max(12, ev.clientX + 12))}px`;
      pill.style.top = `${Math.min(window.innerHeight - 34, Math.max(12, ev.clientY - 14))}px`;
      if (!raf) {
        raf = requestAnimationFrame(() => {
          raf = 0;
          window.dispatchEvent(new Event('resize'));
        });
      }
    };

    applyPos(startEv);
    const onMove = (ev) => applyPos(ev);
    const onUp = () => {
      g.classList.remove('is-dragging');
      if (pill) pill.remove();
      saveRatio(mode, axis === 'v' ? 'col' : 'row', lastPct);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      window.removeEventListener('blur', onUp);
      window.dispatchEvent(new Event('resize'));
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
    window.addEventListener('blur', onUp);
  });

  return g;
}

function updateCellHeaderMeta(cell, paneName) {
  const titleEl = cell.querySelector('.ep-pane-title');
  const dotEl = cell.querySelector('.ep-os-dot');
  const clean = String(paneName || '').replace('×', '').trim();
  cell.dataset.paneLabel = clean;
  if (titleEl) {
    titleEl.textContent = clean || `Pane ${Number(cell.dataset.cellIdx || 0) + 1}`;
  }
  if (dotEl) {
    dotEl.className = `ep-os-dot ${classifyConsoleOS(clean)}`;
  }
}

export function applySplitLayout(mode, panesHost) {
  currentMode = mode;
  maxCellIdx = null;
  syncToolbarActive(mode);
  try { localStorage.setItem('ep_console_split_mode', mode); } catch (_) {}

  const { main } = ensureStageWrapper(panesHost);
  decorateConsoleTabs();
  let grid = document.getElementById('ep-split-grid');
  const panes = Array.from(panesHost.querySelectorAll('.ctab-pane'));

  if (mode === 'single') {
    if (grid) {
      grid.querySelectorAll('.ctab-pane').forEach((p) => {
        if (p.dataset.epCapture) p.remove();
        else panesHost.appendChild(p);
      });
      grid.remove();
    }
    panesHost.style.display = '';
    window.dispatchEvent(new Event('resize'));
    return;
  }

  const cellCount = mode === '2x2' ? 4 : mode === '1p2' ? 3 : 2;
  if (!grid) {
    grid = document.createElement('div');
    grid.id = 'ep-split-grid';
    main.appendChild(grid);
  }
  grid.className = `ep-split-grid mode-${mode}`;
  const ratios = loadRatios()[mode] || { col: 50, row: 50 };
  grid.style.setProperty('--ep-col-ratio', `${ratios.col}%`);
  grid.style.setProperty('--ep-row-ratio', `${ratios.row}%`);
  panesHost.style.display = 'none';

  const existingPanes = Array.from(grid.querySelectorAll('.ctab-pane'));
  const allPanes = [...new Set([...existingPanes, ...panes])];
  const tabBtns = Array.from(document.querySelectorAll('.ctab'));
  tabBtns.forEach((b, idx) => {
    const k = b.dataset.tabid || b.dataset.epTabKey || (b.dataset.epTabKey = `tab_${idx}_${(b.textContent || '').trim()}`);
    b.setAttribute('draggable', 'true');
    if (!b.dataset.epDragBound) {
      b.dataset.epDragBound = '1';
      b.addEventListener('dragstart', (ev) => {
        if (ev.dataTransfer) {
          ev.dataTransfer.setData('text/plain', k);
          ev.dataTransfer.effectAllowed = 'move';
        }
      });
    }
  });

  grid.innerHTML = '';
  const cells = [];
  for (let i = 0; i < cellCount; i++) {
    const cell = document.createElement('div');
    cell.className = 'ep-split-cell';
    if (i === 0) cell.classList.add('is-active');
    cell.dataset.cellIdx = String(i);

    const head = document.createElement('div');
    head.className = 'ep-split-cell-head';

    const titleWrap = document.createElement('span');
    titleWrap.className = 'ep-pane-title-wrap';
    const dot = document.createElement('span');
    dot.className = 'ep-os-dot';
    const title = document.createElement('span');
    title.className = 'ep-pane-title';
    title.textContent = `Pane ${i + 1}`;
    titleWrap.append(dot, title);

    const acts = document.createElement('span');
    acts.className = 'ep-pane-acts';

    const fltBtn = document.createElement('button');
    fltBtn.type = 'button';
    fltBtn.className = 'ep-pane-btn';
    fltBtn.textContent = '⌕';
    fltBtn.title = 'Filter output of this pane';
    fltBtn.onclick = (ev) => {
      ev.stopPropagation();
      activateCell(cell);
      const paneEl = body.querySelector('.ctab-pane');
      document.dispatchEvent(new CustomEvent('ep-open-filter', { detail: { pane: paneEl } }));
    };

    const maxBtn = document.createElement('button');
    maxBtn.type = 'button';
    maxBtn.className = 'ep-pane-btn ep-pane-max-btn';
    maxBtn.textContent = '⤢';
    maxBtn.title = 'Maximize pane (Esc to restore)';
    maxBtn.onclick = (ev) => {
      ev.stopPropagation();
      activateCell(cell);
      setMaximizedCell(maxCellIdx === i ? null : i);
    };

    acts.append(fltBtn, maxBtn);
    head.append(titleWrap, acts);

    const body = document.createElement('div');
    body.className = 'ep-split-cell-body';
    cell.append(head, body);
    cell.addEventListener('pointerdown', () => activateCell(cell));

    // Zero-drop drag-and-drop between panes
    cell.addEventListener('dragover', (ev) => {
      ev.preventDefault();
      cell.classList.add('drag-over');
    });
    cell.addEventListener('dragleave', () => cell.classList.remove('drag-over'));
    cell.addEventListener('drop', (ev) => {
      ev.preventDefault();
      cell.classList.remove('drag-over');
      const tabId = ev.dataTransfer && ev.dataTransfer.getData('text/plain');
      if (!tabId) return;
      const btns = Array.from(document.querySelectorAll('.ctab'));
      const idx = btns.findIndex((b) => b.dataset.tabid === tabId || b.dataset.epTabKey === tabId);
      if (idx < 0) return;
      const btn = btns[idx];
      const paneList = [...new Set([...Array.from(grid.querySelectorAll('.ctab-pane')), ...Array.from(panesHost.querySelectorAll('.ctab-pane'))])].filter((p) => !p.dataset.epCapture);
      const wantId = btn.dataset.tabid || '';
      let targetPane = wantId ? paneList.find((p) => p.dataset.tabid === wantId || p.id === wantId || p.dataset.epTabKey === tabId) : null;
      if (!targetPane) {
        const wantLbl = (btn.textContent || '').trim();
        targetPane = paneList.find((p) => p.dataset.epLabel && p.dataset.epLabel === wantLbl);
      }
      if (!targetPane) targetPane = paneList[idx];
      if (targetPane) {
        Array.from(body.querySelectorAll('.ctab-pane')).forEach((oldPane) => {
          if (oldPane !== targetPane && !oldPane.dataset.epCapture) {
            oldPane.style.display = 'none';
            panesHost.appendChild(oldPane);
          } else if (oldPane !== targetPane) {
            oldPane.remove();
          }
        });
        const staleUndock = acts.querySelector('.ep-undock-cap');
        if (staleUndock) staleUndock.remove();
        targetPane.style.display = '';
        body.appendChild(targetPane);
        updateCellHeaderMeta(cell, btn.textContent || tabId);
        activateCell(cell);
        window.dispatchEvent(new Event('resize'));
      }
    });

    if (allPanes[i]) {
      allPanes[i].style.display = '';
      body.appendChild(allPanes[i]);
      if (allPanes[i].dataset.epCapture) {
        const ubtn = document.createElement('button');
        ubtn.className = 'ep-pane-btn ep-undock-cap';
        ubtn.textContent = '×';
        ubtn.title = 'Undock capture pane';
        ubtn.onclick = (ev) => {
          ev.stopPropagation();
          body.querySelectorAll('.ctab-pane').forEach((p) => {
            if (p.dataset.epCapture) p.remove();
            else { p.style.display = 'none'; panesHost.appendChild(p); }
          });
          ubtn.remove();
          updateCellHeaderMeta(cell, `Pane ${Number(cell.dataset.cellIdx || 0) + 1}`);
        };
        acts.appendChild(ubtn);
      }
      const paneTitle = allPanes[i].dataset.epLabel
        || (allPanes[i].dataset.epCapture ? 'pnet-capture · eth0' : '')
        || (tabBtns[i] && tabBtns[i].textContent)
        || `Pane ${i + 1}`;
      updateCellHeaderMeta(cell, paneTitle);
    }
    cells.push(cell);
  }
  for (let j = cellCount; j < allPanes.length; j++) {
    if (allPanes[j]) {
      if (allPanes[j].dataset.epCapture) allPanes[j].remove();
      else panesHost.appendChild(allPanes[j]);
    }
  }

  // Place cells + resizable CSS grid gutters cleanly
  if (mode === '1x2') {
    cells[0].style.cssText = 'grid-column:1;grid-row:1;';
    const gv = createGutter('v', mode, grid);
    gv.style.cssText = 'grid-column:2;grid-row:1;';
    cells[1].style.cssText = 'grid-column:3;grid-row:1;';
    grid.append(cells[0], gv, cells[1]);
  } else if (mode === '2x1') {
    cells[0].style.cssText = 'grid-column:1;grid-row:1;';
    const gh = createGutter('h', mode, grid);
    gh.style.cssText = 'grid-column:1;grid-row:2;';
    cells[1].style.cssText = 'grid-column:1;grid-row:3;';
    grid.append(cells[0], gh, cells[1]);
  } else if (mode === '1p2') {
    cells[0].style.cssText = 'grid-column:1;grid-row:1 / span 3;';
    cells[1].style.cssText = 'grid-column:3;grid-row:1;';
    cells[2].style.cssText = 'grid-column:3;grid-row:3;';
    const gv = createGutter('v', mode, grid);
    gv.style.cssText = 'grid-column:2;grid-row:1 / span 3;';
    const gh = createGutter('h', mode, grid);
    gh.style.cssText = 'grid-column:3;grid-row:2;';
    grid.append(cells[0], gv, cells[1], gh, cells[2]);
  } else {
    cells[0].style.cssText = 'grid-column:1;grid-row:1;';
    cells[1].style.cssText = 'grid-column:3;grid-row:1;';
    cells[2].style.cssText = 'grid-column:1;grid-row:3;';
    cells[3].style.cssText = 'grid-column:3;grid-row:3;';
    const gv = createGutter('v', mode, grid);
    gv.style.cssText = 'grid-column:2;grid-row:1 / span 3;';
    const gh = createGutter('h', mode, grid);
    gh.style.cssText = 'grid-column:1 / span 3;grid-row:2;';
    grid.append(cells[0], cells[1], cells[2], cells[3], gv, gh);
  }

  let savedActive = '';
  try { savedActive = localStorage.getItem('ep_console_active_node') || ''; } catch (_) {}
  const activeMatch = (savedActive && cells.find((c) => c.dataset.paneLabel === savedActive)) || cells[0];
  if (activeMatch) activateCell(activeMatch);

  window.dispatchEvent(new Event('resize'));
}

function dockCaptureFrame(panesHost) {
  if (currentMode === 'single') {
    applySplitLayout('1x2', panesHost);
  } else if (currentMode === '1x2') {
    const emptyExists = Array.from(document.querySelectorAll('.ep-split-cell-body')).some((b) => !b.querySelector('.ctab-pane'));
    if (!emptyExists) applySplitLayout('1p2', panesHost);
  }
  let bodies = Array.from(document.querySelectorAll('.ep-split-cell-body'));
  let target = bodies.find((b) => !b.querySelector('.ctab-pane'));
  if (!target && currentMode !== '2x2') {
    applySplitLayout('2x2', panesHost);
    bodies = Array.from(document.querySelectorAll('.ep-split-cell-body'));
    target = bodies.find((b) => !b.querySelector('.ctab-pane'));
  }
  if (!target) {
    target = bodies[bodies.length - 1];
  }
  if (!target) return;

  const cell = target.closest('.ep-split-cell');
  const acts = cell && cell.querySelector('.ep-pane-acts');
  if (acts && !acts.querySelector('.ep-undock-cap')) {
    const ubtn = document.createElement('button');
    ubtn.className = 'ep-pane-btn ep-undock-cap';
    ubtn.textContent = '×';
    ubtn.title = 'Undock capture pane';
    ubtn.onclick = (ev) => {
      ev.stopPropagation();
      target.querySelectorAll('.ctab-pane').forEach((p) => {
        if (p.dataset.epCapture) p.remove();
        else { p.style.display = 'none'; panesHost.appendChild(p); }
      });
      ubtn.remove();
      updateCellHeaderMeta(cell, `Pane ${Number(cell.dataset.cellIdx || 0) + 1}`);
    };
    acts.appendChild(ubtn);
  }

  const wrap = document.createElement('div');
  wrap.className = 'ctab-pane';
  wrap.dataset.epCapture = '1';
  wrap.dataset.epLabel = 'pnet-capture · eth0';
  wrap.style.cssText = 'width:100%;height:100%;display:block;';
  const ifr = document.createElement('iframe');
  ifr.src = '/console/captures.html';
  ifr.style.cssText = 'width:100%;height:100%;border:0;background:transparent;';
  wrap.appendChild(ifr);
  Array.from(target.querySelectorAll('.ctab-pane')).forEach((oldPane) => {
    if (!oldPane.dataset.epCapture) {
      oldPane.style.display = 'none';
      panesHost.appendChild(oldPane);
    } else {
      oldPane.remove();
    }
  });
  target.appendChild(wrap);
  updateCellHeaderMeta(cell, 'pnet-capture · eth0');
}
