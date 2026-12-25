// eve-pnet lazy same-origin loader (0 overhead on unused pages; CSP 'self' clean)

const THEME_MODES = ['auto', 'dark', 'light', 'solarized-light'];
let themeObserver = null;

function parseRgbLuminance(bg) {
  const m = String(bg || '').match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
  if (!m) return null;
  const [r, g, b] = [Number(m[1]), Number(m[2]), Number(m[3])];
  if (r > 235 && g > 230 && b >= 210 && b <= 238 && r - b >= 14) {
    return { kind: 'solarized-light', lum: 0.92 };
  }
  const lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  return { kind: lum > 0.62 ? 'light' : 'dark', lum };
}

export function normalizeThemeName(raw) {
  const s = String(raw || '').trim().toLowerCase();
  if (!s) return '';
  if (s.includes('solar')) return 'solarized-light';
  if (s.includes('light')) return 'light';
  if (s.includes('dark') || s.includes('night')) return 'dark';
  return '';
}

export function detectHostTheme() {
  try {
    const manual = localStorage.getItem('ep_theme_mode');
    if (manual && manual !== 'auto') {
      return normalizeThemeName(manual) || 'dark';
    }
    const htmlEl = document.documentElement;
    const bodyEl = document.body;
    const isCanvasDark = bodyEl && bodyEl.classList && bodyEl.classList.contains('pnq-dark');
    const isCanvasPage = !!(document.querySelector('#pnq-lab-page, .pnq-canvas-flow') || (bodyEl && bodyEl.className && bodyEl.className.includes('pnq-')));
    const profileCands = [
      htmlEl && htmlEl.dataset && htmlEl.dataset.themeProfile,
      htmlEl && htmlEl.getAttribute('data-theme-profile'),
      bodyEl && bodyEl.dataset && bodyEl.dataset.themeProfile,
      bodyEl && bodyEl.getAttribute('data-theme-profile'),
      localStorage.getItem('pnq.appearance.theme'),
    ];
    let prof = '';
    for (const p of profileCands) {
      if (p && String(p).trim()) { prof = String(p).trim().toLowerCase(); break; }
    }
    if (isCanvasPage && isCanvasDark) {
      return 'dark';
    }
    if (prof === 'solarized-light') {
      return 'solarized-light';
    }
    const attrs = [
      htmlEl && htmlEl.dataset && htmlEl.dataset.theme,
      htmlEl && htmlEl.getAttribute('data-theme'),
      bodyEl && bodyEl.dataset && bodyEl.dataset.theme,
      bodyEl && bodyEl.getAttribute('data-theme'),
      localStorage.getItem('pnq.canvasflow.theme'),
      localStorage.getItem('pnq_theme'),
      htmlEl && htmlEl.className,
      bodyEl && bodyEl.className,
    ];
    for (const cand of attrs) {
      const n = normalizeThemeName(cand);
      if (n) return n;
    }
    const target = document.querySelector('#pnq-lab-page, .svelte-flow, body') || bodyEl;
    if (target) {
      const cs = getComputedStyle(target);
      const parsed = parseRgbLuminance(cs.backgroundColor);
      if (parsed && cs.backgroundColor !== 'rgba(0, 0, 0, 0)') {
        return parsed.kind;
      }
    }
  } catch (_) {}
  return 'dark';
}

export function detectHostProfile() {
  try {
    const htmlEl = document.documentElement;
    const bodyEl = document.body;
    return String(
      (htmlEl && htmlEl.dataset && htmlEl.dataset.themeProfile)
      || (bodyEl && bodyEl.dataset && bodyEl.dataset.themeProfile)
      || localStorage.getItem('pnq.appearance.theme')
      || ''
    ).trim().toLowerCase();
  } catch (_) {
    return '';
  }
}

export function applyEpTheme(override) {
  if (override) {
    try { localStorage.setItem('ep_theme_mode', override); } catch (_) {}
  }
  const resolved = detectHostTheme();
  const prof = detectHostProfile();
  document.documentElement.setAttribute('data-ep-theme', resolved);
  if (prof) {
    document.documentElement.setAttribute('data-ep-profile', prof);
  } else {
    document.documentElement.removeAttribute('data-ep-profile');
  }
  return resolved;
}

export function cycleEpThemeMode() {
  let cur = 'auto';
  try { cur = localStorage.getItem('ep_theme_mode') || 'auto'; } catch (_) {}
  const idx = (THEME_MODES.indexOf(cur) + 1) % THEME_MODES.length;
  const next = THEME_MODES[idx];
  const resolved = applyEpTheme(next);
  return { mode: next, resolved };
}

function startThemeSync() {
  applyEpTheme();
  if (themeObserver || typeof MutationObserver === 'undefined') return;
  const onMut = () => applyEpTheme();
  themeObserver = new MutationObserver(onMut);
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'data-theme', 'data-theme-profile', 'style'] });
  if (document.body) {
    themeObserver.observe(document.body, { attributes: true, attributeFilter: ['class', 'data-theme', 'data-theme-profile', 'style'] });
  }
  window.addEventListener('storage', (ev) => {
    if (!ev.key || ev.key.includes('theme') || ev.key === 'ep_theme_mode') {
      applyEpTheme();
    }
  });
  window.addEventListener('pnq:theme-change', onMut);
  window.addEventListener('pnq:theme-changed', onMut);
}

function ensureCSS() {
  if (document.getElementById('eve-pnet-css')) return;
  const link = document.createElement('link');
  link.id = 'eve-pnet-css';
  link.rel = 'stylesheet';
  link.href = '/ext/ext.css?v=evepnet128';
  document.head.appendChild(link);
}

export async function apiJSON(url, opts = {}) {
  const res = await fetch(url, Object.assign({ credentials: 'same-origin' }, opts));
  const txt = await res.text();
  let json = null;
  try { json = JSON.parse(txt); } catch (_) {}
  if (!res.ok) {
    throw new Error((json && json.message) || txt || `HTTP ${res.status}`);
  }
  return json;
}

export function createModal(title) {
  ensureCSS();
  const backdrop = document.createElement('div');
  backdrop.className = 'ep-modal-backdrop';
  const modal = document.createElement('div');
  modal.className = 'ep-modal';
  const head = document.createElement('div');
  head.className = 'ep-modal-head';
  const h3 = document.createElement('h3');
  h3.textContent = title;
  const close = document.createElement('button');
  close.className = 'ep-btn';
  close.textContent = 'Close';
  const onKey = (ev) => {
    if (ev.key === 'Escape') {
      const backs = document.querySelectorAll('.ep-modal-backdrop');
      if (backs.length && backs[backs.length - 1] === backdrop) {
        doClose();
      }
    }
  };
  const doClose = () => {
    document.removeEventListener('keydown', onKey);
    backdrop.remove();
  };
  close.onclick = doClose;
  head.append(h3, close);
  const body = document.createElement('div');
  modal.append(head, body);
  backdrop.append(modal);
  backdrop.addEventListener('click', (e) => {
    if (e.target === backdrop) doClose();
  });
  document.addEventListener('keydown', onKey);
  document.body.appendChild(backdrop);
  return { backdrop, modal, body, close: doClose };
}

window.__evePnetLoader = { version: 'evepnet128', detectHostTheme, detectHostProfile, applyEpTheme };

async function boot() {
  const path = location.pathname || '/';
  ensureCSS();
  startThemeSync();

  if (path.startsWith('/console/')) {
    const [{ initSplitWorkspace }, { initSmartConsole }] = await Promise.all([
      import('/ext/console-ext/split-workspace.js?v=evepnet128'),
      import('/ext/console-ext/smart-console.js?v=evepnet128'),
    ]);
    initSplitWorkspace();
    initSmartConsole();
    return;
  }

  if (path.startsWith('/themes/') || path === '/lab' || path.startsWith('/lab/') || document.querySelector('#pnq-lab-page')) {
    const { initLabExt } = await import('/ext/lab-ext/lab-ext.js?v=evepnet128');
    initLabExt();
    return;
  }

  // Main SPA routes (/main/ or /)
  const routeMain = async () => {
    document.querySelectorAll('.ep-modal-backdrop').forEach((el) => el.remove());
    const h = location.hash || '';
    let activeRoute = '';
    if (h.includes('users') || h.includes('roles')) {
      activeRoute = 'users';
      const m = await import('/ext/main-ext/users-console-policy.js?v=evepnet128');
      m.mountUsersConsolePolicy();
    } else if (h.includes('system')) {
      activeRoute = 'system';
      const m = await import('/ext/main-ext/system-subnets.js?v=evepnet128');
      m.mountSystemSubnets();
    } else if (h.includes('network')) {
      // GAP-07 (pnet0 IPv6) is native in PNETLab 8.4.6 (/api/network/ipv6); opt-in only for legacy override.
      if (localStorage.getItem('eve_pnet_legacy_ipv6') === '1') {
        activeRoute = 'network';
        const m = await import('/ext/main-ext/network-ipv6.js?v=evepnet128');
        m.mountNetworkIPv6();
      }
    } else if (h.includes('devices')) {
      activeRoute = 'devices';
      const m = await import('/ext/main-ext/devices-docker-ext.js?v=evepnet128');
      m.mountDevicesDockerExt();
    }
    const bar = document.getElementById('eve-pnet-main-pill');
    if (bar) {
      let visibleCount = 0;
      bar.querySelectorAll('button[data-ep-route]').forEach((b) => {
        const show = b.dataset.epRoute === activeRoute;
        b.style.display = show ? '' : 'none';
        if (show) visibleCount++;
      });
      bar.style.display = visibleCount > 0 ? '' : 'none';
    }
  };
  window.addEventListener('hashchange', routeMain);
  routeMain();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', boot);
} else {
  boot();
}
