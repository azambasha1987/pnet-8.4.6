// Lab Canvas coordinator loaded lazily from /ext/loader.js (zero edits to lab-shell.*.js)
import { apiJSON } from '/ext/loader.js?v=evepnet128';

let initialized = false;

export async function initLabExt() {
  if (initialized) return;
  initialized = true;

  // GAP-02: Enforce #pnq-html5-toggle UI lock state from /api/auth
  applyConsolePolicyLock();

  // Compact bottom-right lab toolbar
  const bar = document.createElement('div');
  bar.id = 'eve-pnet-lab-bar';
  bar.className = 'ep-pillbar';

  const actions = [
    ['Logical Map', () => import('/ext/lab-ext/logicalmap.js?v=evepnet128').then((m) => m.openLogicalMapModal())],
    ['Custom MAC', () => import('/ext/lab-ext/firstmac.js?v=evepnet128').then((m) => m.openFirstMACModal())],
    ['BPF Filters', () => import('/ext/lab-ext/bpf-builder.js?v=evepnet128').then((m) => m.openBPFFiltersModal())],
    ['Split Console', () => openSelectedNodesSplit()],
  ];
  // GAP-01 (Config Sets) is native in PNETLab 8.4.6 (/api/labs/session/multi_cfg/*).
  if (localStorage.getItem('eve_pnet_legacy_configsets') === '1') {
    actions.unshift(['Config Sets (Legacy)', () => import('/ext/lab-ext/configsets.js?v=evepnet128').then((m) => m.openConfigSetsModal())]);
  }

  for (const [label, handler] of actions) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'ep-btn';
    b.textContent = label;
    b.onclick = handler;
    bar.appendChild(b);
  }
  document.body.appendChild(bar);

  // Compact 4E-4 Link Hover HUD + toggle button in #eve-pnet-lab-bar
  import('/ext/lab-ext/link-hover.js?v=evepnet128').then((m) => {
    const api = m.initLinkHoverHUD();
    const hudBtn = document.createElement('button');
    hudBtn.type = 'button';
    hudBtn.id = 'ep-link-hud-toggle';
    hudBtn.className = 'ep-btn';
    const syncLabel = () => {
      const st = api.getState();
      hudBtn.textContent = st.enabled ? `Link HUD: ${st.hoverDelay}ms` : 'Link HUD: Off';
      hudBtn.title = 'Click: toggle Link HUD On/Off · Right-click: cycle delay (80ms / 200ms / 0ms)';
    };
    syncLabel();
    hudBtn.onclick = () => { api.toggleEnabled(); syncLabel(); };
    hudBtn.oncontextmenu = (ev) => { ev.preventDefault(); api.cycleDelay(); syncLabel(); };
    bar.appendChild(hudBtn);
  }).catch(() => {});

  // GAP-10: Multi-select .svelte-flow__node.selected[data-id] right-click pill
  document.addEventListener('contextmenu', () => {
    const selected = getSelectedNodeIDs();
    if (selected.length < 2) return;
    showSplitSelectionToast(selected);
  });
}

function getSelectedNodeIDs() {
  return Array.from(document.querySelectorAll('.svelte-flow__node.selected[data-id]'))
    .map((el) => el.getAttribute('data-id'))
    .filter(Boolean);
}

function openSelectedNodesSplit(preset) {
  const ids = getSelectedNodeIDs();
  const mode = preset || (ids.length <= 2 ? '1x2' : '2x2');
  const q = new URLSearchParams();
  q.set('split', mode);
  if (ids.length > 0) q.set('nodes', ids.slice(0, 4).join(','));
  window.open(`/console/console.html?${q.toString()}`, '_blank');
}

function showSplitSelectionToast(ids) {
  let toast = document.getElementById('ep-split-sel-toast');
  if (toast) toast.remove();
  toast = document.createElement('div');
  toast.id = 'ep-split-sel-toast';
  toast.className = 'ep-pillbar';
  toast.style.bottom = '54px';
  const lbl = document.createElement('span');
  lbl.textContent = `${ids.length} selected:`;
  toast.appendChild(lbl);
  for (const preset of ['1x2', '2x1', '2x2']) {
    const b = document.createElement('button');
    b.className = 'ep-btn ep-btn-primary';
    b.textContent = `Split ${preset}`;
    b.onclick = () => { toast.remove(); openSelectedNodesSplit(preset); };
    toast.appendChild(b);
  }
  const dismiss = document.createElement('button');
  dismiss.className = 'ep-btn';
  dismiss.textContent = '×';
  dismiss.onclick = () => toast.remove();
  toast.appendChild(dismiss);
  document.body.appendChild(toast);
  setTimeout(() => toast && toast.remove(), 8000);
}

async function applyConsolePolicyLock() {
  try {
    const resp = await apiJSON('/api/auth');
    const pol = resp.data && resp.data.console_policy;
    if (!pol || !pol.locked) return;
    const apply = () => {
      const tgl = document.querySelector('#pnq-html5-toggle');
      if (!tgl) return false;
      tgl.disabled = true;
      tgl.title = `Console mode locked by administrator policy (${pol.default})`;
      if (!document.getElementById('ep-console-lock-badge')) {
        const badge = document.createElement('span');
        badge.id = 'ep-console-lock-badge';
        badge.className = 'ep-badge-lock';
        badge.textContent = `Policy: ${pol.default}`;
        tgl.insertAdjacentElement('afterend', badge);
      }
      return true;
    };
    if (apply()) return;
    const obs = new MutationObserver(() => {
      if (apply()) obs.disconnect();
    });
    obs.observe(document.body, { childList: true, subtree: true });
    setTimeout(() => obs.disconnect(), 10000);
  } catch (_) {}
}
