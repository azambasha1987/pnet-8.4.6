// Compact 4E-4 Link Hover HUD + Zero-Polling Diagnostics (PNetLab Go + eve-pnet)
import { apiJSON } from '/ext/loader.js?v=evepnet128';

const KEY_ENABLED = 'ep_link_hover_enabled';
const KEY_DELAY = 'ep_link_hover_delay';
const PINS_PREFIX = 'ep_link_pins::';

// Precompiled NOS Startup-Config regexes
const RE_IPV4_MASK = /^\s*ip(?:v4)?\s+address\s+(\d{1,3}(?:\.\d{1,3}){3})\s+(\d{1,3}(?:\.\d{1,3}){3})/i;
const RE_IPV4_CIDR = /^\s*(?:ip(?:v4)?\s+)?address(?:=|\s+)(\d{1,3}(?:\.\d{1,3}){3}\/\d{1,2})/i;
const RE_IPV6_CIDR = /^\s*ipv6\s+address\s+([0-9a-f:]+\/\d{1,3})/i;
const RE_VRF = /^\s*(?:ip\s+)?vrf\s+(?:forwarding|member)\s+(\S+)/i;
const RE_CHAN = /^\s*channel-group\s+(\d+)/i;
const RE_VLAN = /^\s*(?:encapsulation\s+dot1[qQ]\s+|switchport\s+(?:access|trunk\s+allowed)\s+vlan\s+(?:add\s+)?)(\d{1,4})/i;
const RE_SW = /^\s*switchport(?:\s|$)/i;
const RE_NO_SW = /^\s*no\s+switchport(?:\s|$)/i;
const RE_DESC = /^\s*description\s+(.+)$/i;
const RE_MTU = /^\s*mtu\s+(\d{2,5})/i;

export function maskToPrefix(maskStr) {
  const parts = String(maskStr || '').trim().split('.');
  if (parts.length !== 4) return null;
  let bits = 0;
  let zeroSeen = false;
  for (const p of parts) {
    const n = Number(p);
    if (!Number.isInteger(n) || n < 0 || n > 255) return null;
    for (let b = 7; b >= 0; b--) {
      if ((n & (1 << b)) !== 0) {
        if (zeroSeen) return null;
        bits++;
      } else {
        zeroSeen = true;
      }
    }
  }
  return bits;
}

export function normalizeIfKey(name) {
  let s = String(name || '').trim().toLowerCase();
  s = s.replace(/^gigabitethernet(?=\d)/, 'gi')
    .replace(/^tengigabitethernet(?=\d)/, 'te')
    .replace(/^fastethernet(?=\d)/, 'fa')
    .replace(/^(?:ethernet|eth)(?=\d)/, 'e')
    .replace(/^port-channel(?=\d)/, 'po')
    .replace(/\.0$/, '');
  return s;
}

function defaultIfEntry() {
  return { ipv4: '', ipv6: '', l2: false, po: '', vlan: '', vrf: '', desc: '', mtu: 0 };
}

function filterFe80(entry) {
  if (entry.ipv6 && /^fe80:/i.test(entry.ipv6) && entry.ipv4) {
    entry.ipv6 = '';
  }
  return entry;
}

/**
 * Parse all interface blocks from Cisco IOS/EOS/NX-OS, Juniper Junos (hierarchical & set), or Linux/FRR text.
 */
export function parseConfigInterfaces(rawText) {
  const map = new Map();
  if (!rawText || typeof rawText !== 'string') return map;
  const lines = rawText.split(/\r?\n/);

  const ensure = (ifName) => {
    const k = normalizeIfKey(ifName);
    if (!k) return null;
    if (!map.has(k)) map.set(k, defaultIfEntry());
    return map.get(k);
  };

  let cur = null;
  let inJunosIfaces = false;
  let junosCurIf = '';
  let junosDepth = 0;

  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i];
    const trimmed = raw.trim();
    if (!trimmed || trimmed.startsWith('#')) continue;
    if (trimmed.startsWith('!')) {
      cur = null;
      continue;
    }
    if (!/^\s/.test(raw) && /^(?:router|policy-map|class-map|vrf\s+definition|route-map|control-plane|line|banner|crypto|ip\s+access-list|ipv6\s+access-list|snmp-server|aaa)\b/i.test(trimmed)) {
      cur = null;
    }

    // Junos flat `set` syntax
    let m = trimmed.match(/^set\s+interfaces\s+(\S+)\s+(.*)$/i);
    if (m) {
      const ent = ensure(m[1]);
      if (ent) {
        const rest = m[2];
        const am = rest.match(/family\s+inet6?\s+address\s+(\S+)/i);
        if (am) {
          if (am[1].includes(':')) { if (!/^fe80:/i.test(am[1])) ent.ipv6 = am[1]; }
          else ent.ipv4 = am[1];
        }
        const dm = rest.match(/description\s+"?([^"]+)"?$/i);
        if (dm) ent.desc = dm[1].trim();
        const mm = rest.match(/\bmtu\s+(\d{2,5})/i);
        if (mm) ent.mtu = Number(mm[1]);
        const vm = rest.match(/\bvlan-id\s+(\d{1,4})/i);
        if (vm) ent.vlan = vm[1];
        const aem = rest.match(/802\.3ad\s+(ae\d+)/i);
        if (aem) ent.po = aem[1];
      }
      continue;
    }
    m = trimmed.match(/^set\s+routing-instances\s+(\S+)\s+interface\s+(\S+)/i);
    if (m) {
      const ent = ensure(m[2]);
      if (ent) ent.vrf = m[1];
      continue;
    }

    // Junos hierarchical `interfaces { ge-0/0/1 { ... } }`
    if (/^interfaces\s*\{/i.test(trimmed)) {
      inJunosIfaces = true;
      junosDepth = 1;
      continue;
    }
    if (inJunosIfaces) {
      const opens = (trimmed.match(/\{/g) || []).length;
      const closes = (trimmed.match(/\}/g) || []).length;
      if (junosDepth === 1 && opens > 0) {
        const im = trimmed.match(/^([a-z][a-z0-9\-/.]*)\s*\{/i);
        if (im) junosCurIf = im[1];
      } else if (junosCurIf) {
        const ent = ensure(junosCurIf);
        if (ent) {
          const am = trimmed.match(/^address\s+(\d+\.\d+\.\d+\.\d+\/\d+)/);
          if (am) ent.ipv4 = am[1];
          const a6 = trimmed.match(/^address\s+([0-9a-f:]+\/\d+)/i);
          if (a6 && !/^fe80:/i.test(a6[1])) ent.ipv6 = a6[1];
          const dm = trimmed.match(/^description\s+"?([^";]+)"?;?$/i);
          if (dm) ent.desc = dm[1].trim();
          const mm = trimmed.match(/^mtu\s+(\d{2,5});?$/i);
          if (mm) ent.mtu = Number(mm[1]);
          const vm = trimmed.match(/^vlan-id\s+(\d{1,4});?$/i);
          if (vm) ent.vlan = vm[1];
          if (/ethernet-switching/i.test(trimmed)) ent.l2 = true;
        }
      }
      junosDepth += opens - closes;
      if (junosDepth <= 1 && closes > 0) junosCurIf = '';
      if (junosDepth <= 0) { inJunosIfaces = false; junosDepth = 0; }
      continue;
    }

    // Cisco IOS / EOS / NX-OS / Linux interfaces
    m = raw.match(/^(?:interface|iface)\s+(\S+)/i);
    if (m) {
      cur = ensure(m[1]);
      if (cur && m[1].includes('.')) {
        const sub = m[1].split('.').pop();
        if (/^\d{1,4}$/.test(sub) && !cur.vlan) cur.vlan = sub;
      }
      continue;
    }
    if (trimmed === 'exit' || trimmed === 'end') {
      cur = null;
      continue;
    }
    // VPCS standalone IP config (`ip 192.168.1.150 192.168.1.1 24`, `ip 10.10.1.10/24`, `ip6 ...`)
    if (!cur) {
      let vm = trimmed.match(/^ip\s+(\d+\.\d+\.\d+\.\d+\/\d+)/i);
      if (vm) {
        const ent = ensure('eth0');
        if (ent) ent.ipv4 = vm[1];
        continue;
      }
      vm = trimmed.match(/^ip\s+(\d+\.\d+\.\d+\.\d+)(?:\s+\d+\.\d+\.\d+\.\d+)?\s+(\d{1,2}|\d+\.\d+\.\d+\.\d+)(?:\s|$)/i);
      if (vm) {
        const ent = ensure('eth0');
        if (ent) {
          const plen = vm[2].includes('.') ? maskToPrefix(vm[2]) : Number(vm[2]);
          ent.ipv4 = plen != null && plen >= 0 && plen <= 32 ? `${vm[1]}/${plen}` : vm[1];
        }
        continue;
      }
      vm = trimmed.match(/^(?:ip6|ipv6)\s+([0-9a-f:]+\/\d+)/i);
      if (vm && !/^fe80:/i.test(vm[1])) {
        const ent = ensure('eth0');
        if (ent) ent.ipv6 = vm[1];
        continue;
      }
      continue;
    }

    if ((m = raw.match(RE_IPV4_MASK))) {
      const plen = maskToPrefix(m[2]);
      cur.ipv4 = plen != null ? `${m[1]}/${plen}` : m[1];
    } else if ((m = raw.match(RE_IPV4_CIDR))) {
      cur.ipv4 = m[1];
    } else if ((m = raw.match(RE_IPV6_CIDR))) {
      if (!/^fe80:/i.test(m[1])) cur.ipv6 = m[1];
      else if (!cur.ipv4 && !cur.ipv6) cur.ipv6 = m[1];
    } else if (RE_NO_SW.test(raw)) {
      cur.l2 = false;
    } else if (RE_SW.test(raw)) {
      cur.l2 = true;
    } else if ((m = raw.match(RE_CHAN))) {
      cur.po = `Po${m[1]}`;
    } else if ((m = raw.match(RE_VLAN))) {
      cur.vlan = m[1];
    } else if ((m = raw.match(RE_VRF))) {
      cur.vrf = m[1];
    } else if ((m = raw.match(RE_DESC))) {
      cur.desc = m[1].trim().replace(/^["']|["']$/g, '');
    } else if ((m = raw.match(RE_MTU))) {
      cur.mtu = Number(m[1]);
    } else if ((m = raw.match(/^\s*up\s+ip\s+addr(?:ess)?\s+add\s+(\d+\.\d+\.\d+\.\d+\/\d+)/i))) {
      cur.ipv4 = m[1];
    }
  }

  for (const [k, ent] of map.entries()) {
    map.set(k, filterFe80(ent));
  }
  return map;
}

function ipToInt32(ip) {
  const p = String(ip || '').split('.');
  if (p.length !== 4) return null;
  let val = 0;
  for (const part of p) {
    const n = Number(part);
    if (!Number.isInteger(n) || n < 0 || n > 255) return null;
    val = ((val << 8) | n) >>> 0;
  }
  return val;
}

/**
 * Evaluate two IPv4/CIDR strings for same subnet + mask match.
 */
export function checkSubnetPair(cidrA, cidrB) {
  const parse = (s) => {
    const m = String(s || '').trim().match(/^(\d+\.\d+\.\d+\.\d+)\/(\d{1,2})$/);
    if (!m) return null;
    const n = ipToInt32(m[1]);
    const len = Number(m[2]);
    if (n === null || len < 0 || len > 32) return null;
    const mask = len === 0 ? 0 : (0xffffffff << (32 - len)) >>> 0;
    return { raw: s, ip: n, len, mask, net: (n & mask) >>> 0 };
  };
  const a = parse(cidrA);
  const b = parse(cidrB);
  if (!a || !b) return { state: 'unknown', label: '' };
  if (a.len !== b.len) {
    return { state: 'mismatch', reason: `/${a.len}≠/${b.len}` };
  }
  if (a.net !== b.net) {
    return { state: 'mismatch', reason: 'SUBNET MISMATCH' };
  }
  return { state: 'match', label: `/${a.len} ✓` };
}

/**
 * Order endpoints so ▲ is visually top/left and ▼ is bottom/right regardless of creation direction.
 */
export function spatialOrderEndpoints(epA, epB, rectA, rectB) {
  if (!rectA || !rectB) return [epA, epB];
  const cyA = rectA.top + rectA.height / 2;
  const cyB = rectB.top + rectB.height / 2;
  if (Math.abs(cyA - cyB) > 8) {
    return cyA < cyB ? [epA, epB] : [epB, epA];
  }
  const cxA = rectA.left + rectA.width / 2;
  const cxB = rectB.left + rectB.width / 2;
  return cxA <= cxB ? [epA, epB] : [epB, epA];
}

/**
 * Offset HUD perpendicular to edge angle cleanly while avoiding chrome bars & viewport boundaries.
 */
export function clampHudRect(anchorX, anchorY, wireAngleRad, hudW, hudH, avoidRects = [], vw = window.innerWidth, vh = window.innerHeight) {
  const pad = 10;
  const nx = -Math.sin(wireAngleRad || 0);
  const ny = Math.cos(wireAngleRad || 0);
  const candidates = [
    { x: anchorX + nx * 24 - hudW / 2, y: anchorY + ny * 24 - hudH / 2 },
    { x: anchorX - nx * 24 - hudW / 2, y: anchorY - ny * 24 - hudH / 2 },
    { x: anchorX + 18, y: anchorY + 14 },
    { x: anchorX - hudW - 18, y: anchorY - hudH - 14 },
  ];

  const overlapArea = (x, y) => {
    let area = 0;
    for (const r of avoidRects) {
      if (!r) continue;
      const ox = Math.max(0, Math.min(x + hudW, r.right) - Math.max(x, r.left));
      const oy = Math.max(0, Math.min(y + hudH, r.bottom) - Math.max(y, r.top));
      area += ox * oy;
    }
    return area;
  };

  let best = null;
  let bestScore = Infinity;
  for (const c of candidates) {
    const cx = Math.max(pad, Math.min(vw - hudW - pad, c.x));
    const cy = Math.max(pad, Math.min(vh - hudH - pad, c.y));
    const score = overlapArea(cx, cy) + Math.abs(cx - c.x) * 2 + Math.abs(cy - c.y) * 2;
    if (score < bestScore) {
      bestScore = score;
      best = { x: Math.round(cx), y: Math.round(cy) };
    }
  }
  return best || { x: pad, y: pad };
}

function pointInTriangle(px, py, ax, ay, bx, by, cx, cy) {
  const sign = (x1, y1, x2, y2, x3, y3) => (x1 - x3) * (y2 - y3) - (x2 - x3) * (y1 - y3);
  const d1 = sign(px, py, ax, ay, bx, by);
  const d2 = sign(px, py, bx, by, cx, cy);
  const d3 = sign(px, py, cx, cy, ax, ay);
  const hasNeg = d1 < 0 || d2 < 0 || d3 < 0;
  const hasPos = d1 > 0 || d2 > 0 || d3 > 0;
  return !(hasNeg && hasPos);
}

function satelliteBadge(hostId) {
  const n = Number(hostId || 0);
  if (n === 0) return 'M';
  if (n === 1) return 'R7';
  if (n === 2) return 'DSK';
  return `S${n}`;
}

let hudInitialized = false;

export function initLinkHoverHUD() {
  if (hudInitialized) return;
  hudInitialized = true;

  const ipCache = new Map();       // nodeId -> Map<normIfKey, entry>
  const rawConfigCache = new Map();// nodeId -> true (attempted)
  const liveCache = new Map();     // `${nodeId}:${ifIdx}` -> ProbeResult
  const lastStatusMap = new Map(); // nodeId -> last seen status
  const pinnedCards = new Map();   // edgeId -> { edgeId, x, y, el, activeHeartbeatId }
  let satHostMap = {};             // host_id -> sat_ip

  let enabled = localStorage.getItem(KEY_ENABLED) !== '0';
  let hoverDelay = Number(localStorage.getItem(KEY_DELAY) || 80);
  if (![0, 80, 200].includes(hoverDelay)) hoverDelay = 80;

  let activeEdgeId = null;
  let activeAbort = null;
  let activeHeartbeat = null;
  let enterTimer = null;
  let leaveTimer = null;
  let lastPtr = { x: 0, y: 0 };
  let corridorUntil = 0;
  let draggingCanvas = false;
  let altFocus = false;
  let ecmpIndexMap = new Map();    // pairKey -> index

  const labKey = () => String(window.LAB || window.lab?.id || 'default');

  // Shared floating hover HUD element (reused single node -> 0 leak)
  const hoverEl = document.createElement('div');
  hoverEl.id = 'ep-link-hud';
  hoverEl.className = 'ep-link-hud';
  hoverEl.style.display = 'none';
  document.body.appendChild(hoverEl);

  // Dashed cyan SVG tether layer for hovered dragged pinned cards
  const tetherSvg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  tetherSvg.id = 'ep-link-tether-svg';
  tetherSvg.setAttribute('class', 'ep-link-tether-svg');
  const tetherLine = document.createElementNS('http://www.w3.org/2000/svg', 'line');
  tetherLine.style.display = 'none';
  tetherSvg.appendChild(tetherLine);
  document.body.appendChild(tetherSvg);

  // Fetch cluster host IPs once lazily if needed (matches /cluster/api.php?action=status)
  apiJSON('/cluster/api.php?action=status').then((r) => {
    const sats = r?.satellites || r?.data?.satellites || r?.data?.hosts || [];
    if (Array.isArray(sats)) {
      for (const h of sats) {
        if (h?.id != null && (h?.host_ip || h?.ip) && (h?.host_status == null || Number(h.host_status) === 1)) {
          satHostMap[String(h.id)] = String(h.host_ip || h.ip);
        }
      }
    }
  }).catch(() => {});

  // Event isolation inside HUD & pinned cards (wheel never zooms canvas, clicks don't select wires)
  const isolateEvents = (el) => {
    for (const evName of ['pointerdown', 'click', 'dblclick', 'wheel']) {
      el.addEventListener(evName, (ev) => {
        ev.stopPropagation();
        if (evName === 'wheel') ev.preventDefault();
      }, { passive: evName !== 'wheel' });
    }
  };
  isolateEvents(hoverEl);

  hoverEl.addEventListener('pointerenter', () => {
    clearTimeout(leaveTimer);
    corridorUntil = 0;
  });
  hoverEl.addEventListener('pointerleave', () => {
    scheduleHide(150);
  });

  // Passively watch node restarts & config saves to auto-purge stale IPs
  const purgeNodeCaches = (nodeId) => {
    const sid = String(nodeId);
    ipCache.delete(sid);
    rawConfigCache.delete(sid);
    for (const k of liveCache.keys()) {
      if (k.startsWith(sid + ':')) liveCache.delete(k);
    }
  };

  let storeBound = false;
  const bindStoreSync = () => {
    if (storeBound || !window.PNQStore || typeof window.PNQStore.subscribe !== 'function') return false;
    storeBound = true;
    window.PNQStore.subscribe(() => {
      const nodes = window.PNQStore?.state?.nodes || {};
      for (const [id, n] of Object.entries(nodes)) {
        const st = Number(n?.status ?? 0);
        if (lastStatusMap.has(id) && lastStatusMap.get(id) !== st) {
          purgeNodeCaches(id);
        }
        lastStatusMap.set(id, st);
      }
      if (typeof restorePins === 'function') restorePins();
    });
    return true;
  };
  if (!bindStoreSync()) {
    const storePoll = setInterval(() => {
      if (bindStoreSync()) clearInterval(storePoll);
    }, 100);
    setTimeout(() => clearInterval(storePoll), 10000);
  }

  // Wrap fetch passively to purge cache on Startup-Config edits/exports
  if (!window.__epLinkHoverFetchWrapped) {
    window.__epLinkHoverFetchWrapped = true;
    const origFetch = window.fetch.bind(window);
    window.fetch = function (input, init) {
      const url = typeof input === 'string' ? input : (input?.url || '');
      const p = origFetch(input, init);
      if (url.includes('/api/labs/session/configs/edit') || url.includes('/api/labs/session/configs/export')) {
        p.then(() => { ipCache.clear(); rawConfigCache.clear(); }).catch(() => {});
      }
      return p;
    };
  }

  // Zoom-compensated hit padding + Drag/Pan guard
  const updateZoomHitPadding = () => {
    const vp = document.querySelector('.svelte-flow__viewport');
    if (!vp) return;
    const m = (vp.style.transform || '').match(/scale\(([\d.]+)\)/);
    const scale = m ? parseFloat(m[1]) : 1;
    const px = scale < 0.7 ? Math.min(36, Math.round(12 / Math.max(0.25, scale))) : 16;
    document.documentElement.style.setProperty('--ep-edge-hit-w', `${px}px`);
  };
  const bindZoomObserver = () => {
    const vpEl = document.querySelector('.svelte-flow__viewport');
    if (!vpEl || vpEl.dataset.epZoomObserved) return Boolean(vpEl);
    vpEl.dataset.epZoomObserved = '1';
    new MutationObserver(updateZoomHitPadding).observe(vpEl, { attributes: true, attributeFilter: ['style'] });
    updateZoomHitPadding();
    return true;
  };
  if (!bindZoomObserver() && typeof MutationObserver !== 'undefined') {
    const vpWait = new MutationObserver(() => {
      if (bindZoomObserver()) vpWait.disconnect();
    });
    vpWait.observe(document.documentElement, { childList: true, subtree: true });
    setTimeout(() => vpWait.disconnect(), 12000);
  }

  document.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    if (e.target.closest('.ep-link-hud, .ep-pillbar')) return;
    if (e.target.closest('.svelte-flow__node, .svelte-flow__pane, .svelte-flow__selection')) {
      draggingCanvas = true;
      hideHoverNow();
    }
  }, true);
  const resetDrag = () => { draggingCanvas = false; };
  document.addEventListener('pointerup', resetDrag, true);
  document.addEventListener('pointercancel', resetDrag, true);
  document.addEventListener('contextmenu', resetDrag, true);
  window.addEventListener('blur', resetDrag);

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Alt') {
      altFocus = true;
      applyFocusDim();
    } else if ((e.key === 'p' || e.key === 'P') && activeEdgeId && !e.target.matches('input,textarea,select')) {
      e.preventDefault();
      pinActiveEdge(activeEdgeId);
    } else if (e.key === 'Escape') {
      clearAllPins();
      hideHoverNow();
    } else if ((e.key === 'ArrowRight' || e.key === 'ArrowLeft') && activeEdgeId && !e.target.matches('input,textarea,select')) {
      cycleParallelEdge(activeEdgeId, e.key === 'ArrowRight' ? 1 : -1);
    }
  });
  document.addEventListener('keyup', (e) => {
    if (e.key === 'Alt') {
      altFocus = false;
      applyFocusDim();
    }
  });

  function getStoreData() {
    const st = window.PNQStore?.state || {};
    const winNodes = window.nodes || {};
    const rawNodes = st.nodes || {};
    const nodes = {};
    for (const id of new Set([...Object.keys(winNodes), ...Object.keys(rawNodes)])) {
      nodes[id] = Object.assign({ id }, winNodes[id] || {}, rawNodes[id] || {});
    }
    return {
      nodes,
      links: st.links || {},
      networks: st.networks || {},
    };
  }

  function findParallelEdges(linksMap, edgeObj) {
    if (!edgeObj) return [];
    const a = String(edgeObj.source || '');
    const b = String(edgeObj.target || edgeObj.netId || '');
    const pair = [a, b].sort().join('::');
    const out = [];
    for (const [id, l] of Object.entries(linksMap)) {
      if (!l) continue;
      const la = String(l.source || '');
      const lb = String(l.target || l.netId || '');
      if ([la, lb].sort().join('::') === pair) out.push(id);
    }
    return out;
  }

  function cycleParallelEdge(edgeId, delta) {
    const { links } = getStoreData();
    const sibs = findParallelEdges(links, links[edgeId]);
    if (sibs.length < 2) return;
    const curIdx = Math.max(0, sibs.indexOf(edgeId));
    const nextIdx = (curIdx + delta + sibs.length) % sibs.length;
    const nextId = sibs[nextIdx];
    showEdgeHUD(nextId, lastPtr.x, lastPtr.y, true);
  }

  function applyFocusDim() {
    const edges = document.querySelectorAll('.svelte-flow__edge[data-id]');
    edges.forEach((g) => {
      const id = g.getAttribute('data-id');
      const isLit = id === activeEdgeId || pinnedCards.has(id);
      g.classList.toggle('ep-edge-hover-lit', isLit);
      g.classList.toggle('ep-edge-dimmed', altFocus && activeEdgeId != null && !isLit);
    });
  }

  let heartbeatSeq = 0;
  function stopHeartbeat() {
    heartbeatSeq += 1;
    if (activeHeartbeat) {
      const id = activeHeartbeat;
      activeHeartbeat = null;
      apiJSON('/api/ext/bpf/stop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id }),
      }).catch(() => {});
    }
  }

  function startHeartbeat(nodeObj, ifIdx, el) {
    stopHeartbeat();
    if (!nodeObj || Number(nodeObj.status) !== 2 || !nodeObj.session || Number(nodeObj.cluster_host || 0) !== 0 || window.LOCK) return;
    const mySeq = heartbeatSeq;
    const tap = `vunl${nodeObj.session}_${ifIdx}`;
    apiJSON('/api/ext/bpf/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ interface: tap, link_key: tap, expression: 'ip or arp', color: '#38bdf8', timeout_ms: 8000 }),
    }).then((r) => {
      const rid = r?.data?.id;
      if (!rid) return;
      if (mySeq !== heartbeatSeq || (!activeEdgeId && !pinnedCards.size)) {
        apiJSON('/api/ext/bpf/stop', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id: rid }),
        }).catch(() => {});
        return;
      }
      activeHeartbeat = rid;
      el.querySelectorAll('.ep-lh-arr').forEach((a) => a.classList.add('is-pulse'));
    }).catch(() => {});
  }

  async function ensureNodeConfigParsed(nodeId) {
    const sid = String(nodeId);
    if (!sid || ipCache.has(sid) || rawConfigCache.has(sid)) return;
    rawConfigCache.set(sid, true);
    try {
      const resp = await apiJSON(`/api/labs/session/configs?id=${encodeURIComponent(sid)}`);
      const raw = resp?.data?.data ?? resp?.data ?? '';
      const text = typeof raw === 'string' ? raw : '';
      ipCache.set(sid, parseConfigInterfaces(text));
    } catch (_) {
      ipCache.set(sid, new Map());
    }
  }

  async function fetchLiveProbe(nodeObj, ifIdx, localMAC, forceRaw, signal) {
    if (!nodeObj || Number(nodeObj.status) !== 2) return null;
    const nid = String(nodeObj.id || '');
    const key = `${nid}:${ifIdx}`;
    if (!forceRaw && liveCache.has(key)) return liveCache.get(key);

    const params = new URLSearchParams();
    if (nodeObj.session) params.set('iface', `vunl${nodeObj.session}_${ifIdx}`);
    if (localMAC) params.set('mac', localMAC);
    if (Number(nodeObj.cluster_host || 0) !== 0 && satHostMap[String(nodeObj.cluster_host)]) {
      params.set('sat_ip', satHostMap[String(nodeObj.cluster_host)]);
    }
    if (String(nodeObj.type || '').toLowerCase() === 'docker') {
      params.set('docker_key', `docker${nodeObj.session || nid}`);
      params.set('if_idx', String(ifIdx));
    }
    if (forceRaw) params.set('raw', '1');

    try {
      const res = await fetch(`/api/ext/link-info?${params.toString()}`, { credentials: 'same-origin', signal });
      if (!res.ok) return null;
      const json = await res.json();
      const data = json?.data || null;
      if (data) liveCache.set(key, data);
      return data;
    } catch (_) {
      return null;
    }
  }

  function resolveEndpointDisplay(nodeId, ifName, ifIdx, isBridgeTarget, netObj, nodesMap, linksMap, netId) {
    if (isBridgeTarget) {
      const peers = [];
      for (const l of Object.values(linksMap)) {
        if (l && String(l.netId) === String(netId)) {
          const sn = nodesMap[String(l.source)];
          if (sn) peers.push(`${sn.name || 'Node'}:${l.src_if || 'e' + (l.srcIfId ?? 0)}`);
        }
      }
      return {
        isBridge: true,
        name: netObj?.name || `pnet${netId}`,
        ifName: `${peers.length} peers`,
        peers,
        status: 2,
      };
    }

    const n = nodesMap[String(nodeId)] || {};
    const status = Number(n.status ?? 0);
    const parsedMap = ipCache.get(String(nodeId));
    const parsed = parsedMap ? parsedMap.get(normalizeIfKey(ifName)) : null;
    const live = liveCache.get(`${nodeId}:${ifIdx}`);

    let ip = '';
    let freshness = '';
    let ipStateLabel = '';
    if (parsed?.ipv4) {
      ip = parsed.ipv4;
      freshness = 'cfg';
    } else if (parsed?.ipv6) {
      ip = parsed.ipv6;
      freshness = 'cfg';
    } else if (live?.local_ip) {
      ip = live.local_ip;
      freshness = 'live';
    } else if (live?.peer_ip) {
      ip = `peer ${live.peer_ip}`;
      freshness = 'live';
    } else if (status === 0) {
      ipStateLabel = 'stopped';
    } else if (parsed?.po) {
      ipStateLabel = `-> ${parsed.po}`;
    } else if (parsed?.l2) {
      ipStateLabel = 'L2 / trunk';
    } else {
      ipStateLabel = 'no IP';
    }

    return {
      isBridge: false,
      id: String(nodeId),
      node: n,
      name: n.name || `Node-${nodeId}`,
      hostTag: satelliteBadge(n.cluster_host),
      ifName: ifName || `e${ifIdx}`,
      ifIdx,
      status,
      ip,
      freshness,
      ipStateLabel,
      vlan: parsed?.vlan || '',
      vrf: parsed?.vrf || '',
      po: parsed?.po || '',
      desc: parsed?.desc || '',
      mtu: live?.mtu || parsed?.mtu || 0,
      carrier: live?.carrier,
    };
  }

  function renderHudInto(containerEl, edgeId, isPinned = false) {
    const { nodes, links, networks } = getStoreData();
    const link = links[edgeId];
    if (!link) return;

    const srcId = String(link.source || '');
    const isBridge = link.kind === 'network' || !link.target || !nodes[String(link.target)];
    const dstId = isBridge ? String(link.netId || '0') : String(link.target);

    const rectA = document.querySelector(`.svelte-flow__node[data-id="${CSS.escape(srcId)}"]`)?.getBoundingClientRect();
    const rectB = !isBridge ? document.querySelector(`.svelte-flow__node[data-id="${CSS.escape(dstId)}"]`)?.getBoundingClientRect() : null;

    let epTop = resolveEndpointDisplay(srcId, link.src_if, link.srcIfId ?? 0, false, null, nodes, links, link.netId);
    let epBot = resolveEndpointDisplay(dstId, link.dst_if, link.dstIfId ?? 0, isBridge, networks[dstId], nodes, links, link.netId);

    if (!isBridge) {
      [epTop, epBot] = spatialOrderEndpoints(epTop, epBot, rectA, rectB);
    }

    // Apply live peer IP fallback from opposite probe if local didn't have IP
    const sibs = findParallelEdges(links, link);
    const ecmpText = sibs.length > 1 ? `◀ ${sibs.indexOf(edgeId) + 1}/${sibs.length} ▶` : '';

    // Diagnostics
    const susp = String(link.srcSuspend) === '1' || String(link.dstSuspend) === '1';
    const subCheck = (!epTop.isBridge && !epBot.isBridge) ? checkSubnetPair(epTop.ip, epBot.ip) : { state: 'unknown' };
    const mtuMismatch = epTop.mtu > 0 && epBot.mtu > 0 && epTop.mtu !== epBot.mtu;
    const carrierDown = epTop.carrier === false || epBot.carrier === false;
    const hasNetem = Boolean(link.netemActive || link.netemRate);
    const bothStopped = !epTop.isBridge && !epBot.isBridge && epTop.status === 0 && epBot.status === 0;
    const isWarn = !bothStopped && (susp || subCheck.state === 'mismatch' || mtuMismatch || carrierDown || hasNetem);

    containerEl.classList.toggle('ep-hud-warn', isWarn);
    containerEl.innerHTML = '';

    const buildTier = (ep, arrowGlyph) => {
      const blk = document.createElement('div');
      blk.className = 'ep-lh-blk';

      const top = document.createElement('div');
      top.className = 'ep-lh-top';

      const nBtn = document.createElement('button');
      nBtn.type = 'button';
      nBtn.className = 'ep-lh-node';
      nBtn.title = ep.isBridge ? 'Shared bridge network' : `Open ${ep.name} console`;
      const arr = document.createElement('span');
      arr.className = 'ep-lh-arr';
      arr.textContent = arrowGlyph;
      const led = document.createElement('span');
      led.className = `ep-lh-led ${ep.isBridge ? 'cloud' : ep.status === 2 ? 'up' : ep.status === 0 ? 'down' : 'warn'}`;
      const nm = document.createElement('span');
      nm.className = 'ep-lh-name';
      nm.textContent = ep.isBridge ? `☁ ${ep.name}` : ep.name;
      nBtn.append(arr, led, nm);
      if (!ep.isBridge && ep.hostTag) {
        const ht = document.createElement('span');
        ht.className = 'ep-lh-host';
        ht.textContent = `[${ep.hostTag}]`;
        nBtn.appendChild(ht);
      }

      if (!ep.isBridge) {
        nBtn.onclick = () => window.open(`/console/console.html?nodes=${encodeURIComponent(ep.id)}`, '_blank');
        nBtn.onpointerenter = () => document.querySelector(`.svelte-flow__node[data-id="${CSS.escape(ep.id)}"]`)?.classList.add('ep-node-pulse');
        nBtn.onpointerleave = () => document.querySelector(`.svelte-flow__node[data-id="${CSS.escape(ep.id)}"]`)?.classList.remove('ep-node-pulse');
      }

      const ifEl = document.createElement('span');
      ifEl.className = 'ep-lh-if mono';
      ifEl.textContent = ep.ifName;
      if (ep.isBridge && ep.peers?.length) {
        ifEl.title = ep.peers.join(' · ');
      }
      top.append(nBtn, ifEl);

      const sub = document.createElement('div');
      sub.className = 'ep-lh-sub';
      const tags = [];
      if (ep.vlan) tags.push(`v${ep.vlan}`);
      if (ep.po) tags.push(ep.po);
      if (ep.vrf) tags.push(`VRF:${ep.vrf}`);
      if (link.netemRate) tags.push(link.netemRate);

      const tagSpan = document.createElement('span');
      tagSpan.className = 'ep-lh-tags mono';
      tagSpan.textContent = tags.join(' · ');

      const ipBtn = document.createElement('button');
      ipBtn.type = 'button';
      ipBtn.className = 'ep-lh-ip mono';
      if (ep.ip) {
        ipBtn.textContent = ep.ip;
        if (subCheck.state === 'mismatch') ipBtn.classList.add('is-bad');
        const dot = document.createElement('span');
        dot.className = `ep-lh-fdot ${ep.freshness === 'live' ? 'live' : 'cfg'}`;
        dot.title = ep.freshness === 'live' ? 'Live wire discovery' : 'Startup-Config saved IP';
        ipBtn.appendChild(dot);
        ipBtn.title = 'Click to copy bare IP';
        ipBtn.onclick = () => {
          const bare = ep.ip.split('/')[0];
          navigator.clipboard?.writeText(bare).catch(() => {});
          flashFooterStatus(containerEl, `✓ Copied ${bare}`);
        };
      } else if (!ep.isBridge) {
        ipBtn.textContent = ep.ipStateLabel;
        ipBtn.classList.add('is-muted');
        if (ep.ipStateLabel === 'no IP') {
          ipBtn.title = 'No startup IP · click [↻] for live wire scan';
        }
      }
      sub.append(tagSpan, ipBtn);
      blk.append(top, sub);
      return blk;
    };

    const div = document.createElement('div');
    div.className = 'ep-lh-div';

    containerEl.append(buildTier(epTop, '▲'), div, buildTier(epBot, '▼'));

    const descStr = [epTop.desc, epBot.desc].filter(Boolean).join(' ↔ ');
    if (descStr) {
      const descEl = document.createElement('div');
      descEl.className = 'ep-lh-desc mono';
      descEl.textContent = descStr;
      descEl.title = descStr;
      containerEl.appendChild(descEl);
    }

    // Footer bar
    const foot = document.createElement('div');
    foot.className = 'ep-lh-foot';

    const statusSlot = document.createElement('span');
    statusSlot.className = `ep-lh-status ${bothStopped ? 'down' : isWarn ? 'warn' : 'ok'}`;
    if (bothStopped) statusSlot.textContent = subCheck.state === 'mismatch' ? `○ OFF · ⚠ ${subCheck.reason}` : '○ STOPPED';
    else if (susp) statusSlot.textContent = '⏸ SUSP';
    else if (subCheck.state === 'mismatch') statusSlot.textContent = `⚠ ${subCheck.reason}`;
    else if (mtuMismatch) statusSlot.textContent = `⚠ MTU ${epTop.mtu}≠${epBot.mtu}`;
    else if (carrierDown) statusSlot.textContent = '⚠ NO CARRIER';
    else if (hasNetem) statusSlot.textContent = `⚡ ${link.netemRate || 'Netem'}`;
    else statusSlot.textContent = `● UP${subCheck.label ? '·' + subCheck.label : ''}`;
    statusSlot.dataset.defaultText = statusSlot.textContent;

    const leftGrp = document.createElement('div');
    leftGrp.className = 'ep-lh-fleft';
    leftGrp.appendChild(statusSlot);

    if (ecmpText) {
      const ecmpBtn = document.createElement('button');
      ecmpBtn.type = 'button';
      ecmpBtn.className = 'ep-lh-ecmp mono';
      ecmpBtn.textContent = ecmpText;
      ecmpBtn.title = 'Cycle parallel links (←/→ or scroll)';
      ecmpBtn.onclick = () => cycleParallelEdge(edgeId, 1);
      leftGrp.appendChild(ecmpBtn);
    }

    const acts = document.createElement('div');
    acts.className = 'ep-lh-acts';

    const mkBtn = (role, txt, title, fn) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'ep-lh-ab';
      b.dataset.epRole = role;
      b.textContent = txt;
      b.title = title;
      b.onclick = fn;
      return b;
    };

    const refBtn = mkBtn('refresh', '↻', 'Re-probe live wire IPs', async () => {
      refBtn.classList.add('is-spin');
      purgeNodeCaches(srcId);
      if (!isBridge) purgeNodeCaches(dstId);
      const probeSig = isPinned ? undefined : activeAbort?.signal;
      await Promise.all([
        ensureNodeConfigParsed(srcId),
        !isBridge ? ensureNodeConfigParsed(dstId) : Promise.resolve(),
        fetchLiveProbe(epTop.node, epTop.ifIdx, '', true, probeSig),
        !isBridge ? fetchLiveProbe(epBot.node, epBot.ifIdx, '', true, probeSig) : Promise.resolve(),
      ]);
      refBtn.classList.remove('is-spin');
      renderHudInto(containerEl, edgeId, isPinned);
    });

    const pinBtn = mkBtn('pin', isPinned ? '×' : 'Pin', isPinned ? 'Unpin card' : 'Pin card (P)', () => {
      if (isPinned) removePinnedCard(edgeId);
      else pinActiveEdge(edgeId);
    });

    const splitBtn = mkBtn('split', '1×2', 'Open both endpoints in split console', () => {
      if (isBridge) {
        window.open(`/console/console.html?nodes=${encodeURIComponent(srcId)}`, '_blank');
      } else {
        window.open(`/console/console.html?split=1x2&nodes=${encodeURIComponent(srcId + ',' + dstId)}`, '_blank');
      }
    });

    const capBtn = mkBtn('cap', 'Cap', 'Attach cBPF capture filter', async () => {
      // Satellite-smart capture routing: prefer Master TAP if one endpoint lives on Master
      let capNode = epTop.node;
      let capIdx = epTop.ifIdx;
      if (Number(capNode?.cluster_host || 0) !== 0 && !epBot.isBridge && Number(epBot.node?.cluster_host || 0) === 0) {
        capNode = epBot.node;
        capIdx = epBot.ifIdx;
      }
      if (Number(capNode?.cluster_host || 0) !== 0) {
        flashFooterStatus(containerEl, 'SAT link: probe on satellite');
        return;
      }
      const tap = capNode?.session ? `vunl${capNode.session}_${capIdx}` : '';
      const mod = await import('/ext/lab-ext/bpf-builder.js?v=evepnet128');
      mod.openBPFFiltersModal({ iface: tap, prefillIface: tap });
    });

    const dlyBtn = mkBtn('dly', 'Dly', 'Edit link delay/loss', () => {
      const g = document.querySelector(`.svelte-flow__edge[data-id="${CSS.escape(edgeId)}"]`);
      g?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: lastPtr.x, clientY: lastPtr.y }));
    });

    let susConfirmTimer = null;
    const susBtn = mkBtn('sus', susp ? 'Res' : 'Sus', 'Suspend / resume link (2-step confirm)', async () => {
      if (!susBtn.classList.contains('is-confirm')) {
        susBtn.classList.add('is-confirm');
        susBtn.textContent = 'Sure?';
        susConfirmTimer = setTimeout(() => {
          susBtn.classList.remove('is-confirm');
          susBtn.textContent = susp ? 'Res' : 'Sus';
        }, 2000);
        return;
      }
      clearTimeout(susConfirmTimer);
      susBtn.classList.remove('is-confirm');
      try {
        await apiJSON('/api/labs/session/interfaces/edit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ node_id: srcId, data: { [String(link.srcIfId ?? 0)]: { suspend: susp ? 0 : 1 } } }),
        });
        flashFooterStatus(containerEl, susp ? '▶ Resumed' : '⏸ Suspended');
      } catch (_) {
        flashFooterStatus(containerEl, 'Edit locked/failed');
      }
    });

    acts.append(refBtn, pinBtn, splitBtn, capBtn, dlyBtn, susBtn);
    foot.append(leftGrp, acts);
    containerEl.appendChild(foot);
  }

  function flashFooterStatus(el, msg) {
    const slot = el.querySelector('.ep-lh-status');
    if (!slot) return;
    slot.textContent = msg;
    setTimeout(() => {
      if (document.body.contains(slot) && slot.dataset.defaultText) {
        slot.textContent = slot.dataset.defaultText;
      }
    }, 1200);
  }

  async function showEdgeHUD(edgeId, px, py, immediate = false) {
    if (!enabled || draggingCanvas || pinnedCards.has(edgeId)) return;
    activeEdgeId = edgeId;
    applyFocusDim();

    if (activeAbort) activeAbort.abort();
    activeAbort = new AbortController();

    const { nodes, links } = getStoreData();
    const link = links[edgeId];
    if (!link) return;
    const srcId = String(link.source || '');
    const isBridge = link.kind === 'network' || !link.target || !nodes[String(link.target)];
    const dstId = isBridge ? '' : String(link.target);

    renderHudInto(hoverEl, edgeId, false);
    hoverEl.style.display = 'block';

    const edgeEl = document.querySelector(`.svelte-flow__edge[data-id="${CSS.escape(edgeId)}"] path.svelte-flow__edge-path`);
    const er = edgeEl?.getBoundingClientRect();
    const angle = er ? Math.atan2(er.height, er.width) : 0;
    const avoid = [
      document.getElementById('pnetlab-quickbar')?.getBoundingClientRect(),
      document.getElementById('eve-pnet-lab-bar')?.getBoundingClientRect(),
    ];
    const pos = clampHudRect(px, py, angle, hoverEl.offsetWidth || 244, hoverEl.offsetHeight || 96, avoid);
    hoverEl.style.left = `${pos.x}px`;
    hoverEl.style.top = `${pos.y}px`;
    corridorUntil = Date.now() + 220;

    // 1-shot lazy config parse + on-demand live probe fallback (non-blocking UI)
    await Promise.all([
      ensureNodeConfigParsed(srcId),
      dstId ? ensureNodeConfigParsed(dstId) : Promise.resolve(),
    ]);
    if (activeEdgeId !== edgeId) return;
    renderHudInto(hoverEl, edgeId, false);

    // Trigger live Go probe ONLY if either running side has no saved config IP
    const srcNode = nodes[srcId];
    const dstNode = dstId ? nodes[dstId] : null;
    const srcParsed = ipCache.get(srcId)?.get(normalizeIfKey(link.src_if));
    const dstParsed = dstId ? ipCache.get(dstId)?.get(normalizeIfKey(link.dst_if)) : null;

    const tasks = [];
    if (srcNode && Number(srcNode.status) === 2 && !srcParsed?.ipv4 && !srcParsed?.l2 && !srcParsed?.po) {
      tasks.push(fetchLiveProbe(srcNode, link.srcIfId ?? 0, srcNode.firstmac || '', false, activeAbort.signal));
    }
    if (dstNode && Number(dstNode.status) === 2 && !dstParsed?.ipv4 && !dstParsed?.l2 && !dstParsed?.po) {
      tasks.push(fetchLiveProbe(dstNode, link.dstIfId ?? 0, dstNode.firstmac || '', false, activeAbort.signal));
    }
    if (tasks.length > 0) {
      await Promise.all(tasks);
      if (activeEdgeId === edgeId) renderHudInto(hoverEl, edgeId, false);
    }
    if (!immediate) startHeartbeat(srcNode, link.srcIfId ?? 0, hoverEl);
  }

  function hideHoverNow() {
    clearTimeout(enterTimer);
    clearTimeout(leaveTimer);
    if (activeAbort) activeAbort.abort();
    stopHeartbeat();
    activeEdgeId = null;
    hoverEl.style.display = 'none';
    applyFocusDim();
  }

  function scheduleHide(ms = 150) {
    clearTimeout(leaveTimer);
    leaveTimer = setTimeout(() => {
      if (!hoverEl.matches(':hover')) hideHoverNow();
    }, ms);
  }

  // Draggable persistent pinned cards
  function makeDraggable(cardEl, edgeId) {
    let startX = 0, startY = 0, origL = 0, origT = 0, moving = false;
    cardEl.addEventListener('pointerdown', (e) => {
      if (e.target.closest('button')) return;
      moving = true;
      startX = e.clientX;
      startY = e.clientY;
      origL = parseFloat(cardEl.style.left) || cardEl.getBoundingClientRect().left;
      origT = parseFloat(cardEl.style.top) || cardEl.getBoundingClientRect().top;
      cardEl.setPointerCapture(e.pointerId);
    });
    cardEl.addEventListener('pointermove', (e) => {
      if (!moving) return;
      const nx = Math.max(8, Math.min(window.innerWidth - cardEl.offsetWidth - 8, origL + (e.clientX - startX)));
      const ny = Math.max(8, Math.min(window.innerHeight - cardEl.offsetHeight - 8, origT + (e.clientY - startY)));
      cardEl.style.left = `${Math.round(nx)}px`;
      cardEl.style.top = `${Math.round(ny)}px`;
      updateTether(edgeId, cardEl);
    });
    cardEl.addEventListener('pointerup', () => {
      if (!moving) return;
      moving = false;
      const entry = pinnedCards.get(edgeId);
      if (entry) {
        entry.x = parseFloat(cardEl.style.left) || entry.x;
        entry.y = parseFloat(cardEl.style.top) || entry.y;
        savePins();
      }
    });
  }

  function updateTether(edgeId, cardEl) {
    const pathEl = document.querySelector(`.svelte-flow__edge[data-id="${CSS.escape(edgeId)}"] path.svelte-flow__edge-path`);
    if (!pathEl || !cardEl) { tetherLine.style.display = 'none'; return; }
    const er = pathEl.getBoundingClientRect();
    const cr = cardEl.getBoundingClientRect();
    tetherLine.setAttribute('x1', String(Math.round(cr.left + cr.width / 2)));
    tetherLine.setAttribute('y1', String(Math.round(cr.top + cr.height / 2)));
    tetherLine.setAttribute('x2', String(Math.round(er.left + er.width / 2)));
    tetherLine.setAttribute('y2', String(Math.round(er.top + er.height / 2)));
    tetherLine.style.display = 'block';
  }

  function savePins() {
    try {
      const list = Array.from(pinnedCards.values()).map((p) => ({ edgeId: p.edgeId, x: p.x, y: p.y }));
      localStorage.setItem(PINS_PREFIX + labKey(), JSON.stringify(list));
    } catch (_) {}
  }

  function pinActiveEdge(edgeId, forcedX = null, forcedY = null) {
    if (pinnedCards.has(edgeId)) return;
    const x = forcedX ?? (parseFloat(hoverEl.style.left) || 120);
    const y = forcedY ?? (parseFloat(hoverEl.style.top) || 120);
    const card = document.createElement('div');
    card.className = 'ep-link-hud ep-link-hud-pin';
    card.dataset.edgeId = edgeId;
    card.style.left = `${x}px`;
    card.style.top = `${y}px`;
    isolateEvents(card);
    makeDraggable(card, edgeId);

    card.addEventListener('pointerenter', () => updateTether(edgeId, card));
    card.addEventListener('pointerleave', () => { tetherLine.style.display = 'none'; });

    renderHudInto(card, edgeId, true);
    document.body.appendChild(card);
    pinnedCards.set(edgeId, { edgeId, x, y, el: card });
    savePins();
    hideHoverNow();
    applyFocusDim();

    // Hydrate configs/live probe for restored or newly-pinned cards
    const { nodes, links } = getStoreData();
    const link = links[edgeId];
    if (link) {
      const sId = String(link.source || '');
      const isBr = link.kind === 'network' || !link.target || !nodes[String(link.target)];
      const dId = isBr ? '' : String(link.target);
      Promise.all([
        sId ? ensureNodeConfigParsed(sId) : Promise.resolve(),
        dId ? ensureNodeConfigParsed(dId) : Promise.resolve(),
      ]).then(() => {
        if (pinnedCards.has(edgeId)) renderHudInto(card, edgeId, true);
      }).catch(() => {});
    }
  }

  function removePinnedCard(edgeId) {
    const p = pinnedCards.get(edgeId);
    if (!p) return;
    p.el.remove();
    pinnedCards.delete(edgeId);
    tetherLine.style.display = 'none';
    savePins();
    applyFocusDim();
  }

  function clearAllPins() {
    for (const p of pinnedCards.values()) p.el.remove();
    pinnedCards.clear();
    tetherLine.style.display = 'none';
    savePins();
    applyFocusDim();
  }

  // Restore saved pinned cards cleanly once links load (handles slow/large labs too)
  let pinsRestored = false;
  function restorePins() {
    if (pinsRestored) return;
    try {
      const raw = localStorage.getItem(PINS_PREFIX + labKey());
      if (!raw) { pinsRestored = true; return; }
      const list = JSON.parse(raw);
      if (!Array.isArray(list) || list.length === 0) { pinsRestored = true; return; }
      const { links } = getStoreData();
      if (Object.keys(links).length === 0) return;
      pinsRestored = true;
      for (const item of list) {
        if (item?.edgeId && links[item.edgeId]) {
          pinActiveEdge(item.edgeId, item.x, item.y);
        }
      }
    } catch (_) {}
  };
  if (window.PNQStore && typeof window.PNQStore.subscribe === 'function') {
    window.PNQStore.subscribe(restorePins);
  }
  setTimeout(restorePins, 900);

  // Console Tab Focus Sync with pinned cards
  document.addEventListener('click', (e) => {
    const tab = e.target.closest('.ctab[data-node-id], .ctab');
    if (!tab) return;
    const nodeName = tab.dataset.nodeId || (tab.textContent || '').trim().split(/\s+/)[0];
    const { links, nodes } = getStoreData();
    for (const p of pinnedCards.values()) {
      const l = links[p.edgeId];
      const match = l && (String(l.source) === nodeName || String(l.target) === nodeName ||
        nodes[l.source]?.name === nodeName || nodes[l.target]?.name === nodeName);
      p.el.classList.toggle('ep-hud-console-sync', !!match);
    }
  });

  // Single delegated pointer monitor on document for .svelte-flow__edge[data-id]
  const isRealDeviceNode = (el) => {
    const nd = el?.closest?.('.svelte-flow__node');
    if (!nd) return false;
    // Decorative text/shape containers wrap entire lab scenarios (e.g. Domain Container) and must NOT block link hover.
    if (nd.classList.contains('svelte-flow__node-pnqShape') || nd.classList.contains('svelte-flow__node-pnqText')) return false;
    if (String(nd.getAttribute('data-id') || '').startsWith('deco_')) return false;
    return true;
  };

  const distPointToSegSq = (px, py, ax, ay, bx, by) => {
    const dx = bx - ax;
    const dy = by - ay;
    const l2 = dx * dx + dy * dy;
    if (l2 === 0) return (px - ax) * (px - ax) + (py - ay) * (py - ay);
    const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / l2));
    const cx = ax + t * dx;
    const cy = ay + t * dy;
    return (px - cx) * (px - cx) + (py - cy) * (py - cy);
  };

  const distToEdgePathPx = (ed, px, py, pad) => {
    const p = ed.querySelector('.svelte-flow__edge-path');
    if (!p) return Infinity;
    const r = p.getBoundingClientRect();
    if (!r || (r.width === 0 && r.height === 0)) return Infinity;
    if (px < r.left - pad || px > r.right + pad || py < r.top - pad || py > r.bottom + pad) return Infinity;
    try {
      if (typeof p.getTotalLength === 'function' && typeof p.getPointAtLength === 'function' && typeof p.getScreenCTM === 'function') {
        const L = p.getTotalLength();
        const ctm = p.getScreenCTM();
        if (L > 0 && ctm) {
          const steps = Math.min(24, Math.max(8, Math.ceil(L / 22)));
          let prev = p.getPointAtLength(0).matrixTransform(ctm);
          let minSq = Infinity;
          for (let i = 1; i <= steps; i++) {
            const cur = p.getPointAtLength((L * i) / steps).matrixTransform(ctm);
            const dSq = distPointToSegSq(px, py, prev.x, prev.y, cur.x, cur.y);
            if (dSq < minSq) minSq = dSq;
            prev = cur;
          }
          return Math.sqrt(minSq);
        }
      }
    } catch (_) {}
    const dx = Math.max(r.left - px, 0, px - r.right);
    const dy = Math.max(r.top - py, 0, py - r.bottom);
    return Math.hypot(dx, dy);
  };

  const findEdgeUnderPointer = (e) => {
    const direct = e.target.closest?.('.svelte-flow__edge[data-id]');
    if (direct) return direct;
    if (e.target.closest?.('#ep-link-hud, .ep-link-hud-pin, .ep-pillbar')) return null;
    const onIfLabel = Boolean(e.target.closest?.('.pnq-edge-iflabel, .svelte-flow__edge-label, .pnq-edge-linklabel'));
    if (!onIfLabel && isRealDeviceNode(e.target)) return null;

    if (!onIfLabel && typeof document.elementsFromPoint === 'function') {
      const stack = document.elementsFromPoint(e.clientX, e.clientY);
      for (const el of stack) {
        if (isRealDeviceNode(el)) break;
        const found = el.closest?.('.svelte-flow__edge[data-id]');
        if (found) return found;
      }
    }

    const maxDist = onIfLabel ? 28 : 16;
    let best = null;
    let bestD = maxDist;
    document.querySelectorAll('.svelte-flow__edge[data-id]').forEach((ed) => {
      const d = distToEdgePathPx(ed, e.clientX, e.clientY, maxDist + 6);
      if (d <= bestD) {
        bestD = d;
        best = ed;
      }
    });
    return best;
  };

  document.addEventListener('pointermove', (e) => {
    if ((e.buttons & 1) === 0) draggingCanvas = false;
    const prev = lastPtr;
    lastPtr = { x: e.clientX, y: e.clientY };
    if (!enabled || draggingCanvas) return;

    // Diagonal Safe Corridor check: keep active HUD if moving toward its box
    if (activeEdgeId && hoverEl.style.display === 'block' && Date.now() < corridorUntil) {
      const hr = hoverEl.getBoundingClientRect();
      if (pointInTriangle(e.clientX, e.clientY, prev.x, prev.y, hr.left, hr.top, hr.right, hr.bottom)) {
        clearTimeout(leaveTimer);
        return;
      }
    }

    const edgeEl = findEdgeUnderPointer(e);
    if (!edgeEl) {
      if (activeEdgeId && !e.target.closest?.('#ep-link-hud')) {
        scheduleHide(150);
      }
      return;
    }

    const eid = edgeEl.getAttribute('data-id');
    clearTimeout(leaveTimer);
    if (eid === activeEdgeId && hoverEl.style.display === 'block') return;

    clearTimeout(enterTimer);
    enterTimer = setTimeout(() => showEdgeHUD(eid, e.clientX, e.clientY, false), hoverDelay);
  }, { passive: true });

  window.addEventListener('beforeunload', stopHeartbeat);

  return {
    toggleEnabled: () => {
      enabled = !enabled;
      localStorage.setItem(KEY_ENABLED, enabled ? '1' : '0');
      if (!enabled) hideHoverNow();
      return enabled;
    },
    cycleDelay: () => {
      const order = [80, 200, 0];
      hoverDelay = order[(order.indexOf(hoverDelay) + 1) % order.length];
      localStorage.setItem(KEY_DELAY, String(hoverDelay));
      return hoverDelay;
    },
    getState: () => ({ enabled, hoverDelay, pins: pinnedCards.size }),
  };
}
