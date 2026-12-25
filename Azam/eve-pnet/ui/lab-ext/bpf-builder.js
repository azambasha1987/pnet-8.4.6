// GAP-05: Kernel cBPF Traffic Filters (PPS rate telemetry, per-filter Stop, satellite-aware UI)
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet128';

export async function openBPFFiltersModal(opts = {}) {
  const { backdrop, body } = createModal('Kernel cBPF Wire Counters & Color Filters');
  const card = document.createElement('div');
  card.className = 'ep-card';
  card.innerHTML = `
    <div class="ep-grid ep-grid-2">
      <div><label>Target Interface / Link</label><select id="ep-bpf-if" class="ep-select"></select></div>
      <div><label>BPF Filter Expression</label><input id="ep-bpf-expr" class="ep-input" placeholder="e.g. tcp port 179 or icmp"></div>
      <div><label>Highlight Color</label><input id="ep-bpf-color" type="color" value="#38bdf8" style="height:30px;width:72px"></div>
      <div><label>Auto-Expire Timeout (ms)</label><input id="ep-bpf-to" class="ep-input" type="number" min="1000" max="300000" value="60000"></div>
    </div>
    <div class="ep-row" style="margin-top:8px">
      <button class="ep-btn ep-preset" data-expr="icmp">ICMP</button>
      <button class="ep-btn ep-preset" data-expr="tcp port 179">BGP (179)</button>
      <button class="ep-btn ep-preset" data-expr="proto 89">OSPF (89)</button>
      <button class="ep-btn ep-preset" data-expr="udp port 500 or udp port 4500">IPsec</button>
      <button class="ep-btn ep-preset" data-expr="arp">ARP</button>
      <button class="ep-btn ep-preset" data-expr="vlan">802.1Q VLAN</button>
    </div>
    <div class="ep-row" style="margin-top:10px">
      <button id="ep-bpf-start" class="ep-btn ep-btn-primary">Attach Kernel BPF Filter</button>
      <button id="ep-bpf-stopall" class="ep-btn ep-btn-danger">Stop All Filters</button>
      <button id="ep-bpf-proto" class="ep-btn">Open Protocol Inspector</button>
    </div>
    <div id="ep-bpf-msg" class="ep-status-note"></div>
    <div id="ep-bpf-list" style="margin-top:10px"></div>
  `;
  body.appendChild(card);

  const msgEl = card.querySelector('#ep-bpf-msg');
  const listEl = card.querySelector('#ep-bpf-list');
  const prevSamples = new Map();

  const populateIfaces = async () => {
    const sel = card.querySelector('#ep-bpf-if');
    sel.innerHTML = '';
    const seen = new Set();
    const addOpt = (val, label, disabled = false) => {
      if (!val || seen.has(val)) return;
      seen.add(val);
      const o = document.createElement('option');
      o.value = val;
      o.textContent = label;
      if (disabled) o.disabled = true;
      sel.appendChild(o);
    };

    const initIface = opts.iface || opts.prefillIface || '';
    if (initIface) {
      addOpt(initIface, opts.label || initIface);
    }
    try {
      const top = await apiJSON('/api/labs/session/topology').catch(() => null);
      const nodes = (top && top.data && top.data.nodes) || {};
      for (const [nid, n] of Object.entries(nodes)) {
        const satHost = Number(n.cluster_host || 0);
        const nodeSess = Number(n.session || 0);
        const eths = (n.ethernets || n.interfaces || {});
        for (const [ifKey, ifObj] of Object.entries(eths)) {
          const rawId = (ifObj && ifObj.id != null) ? ifObj.id : String(ifKey).replace(/[^0-9]/g, '');
          const idx = String(rawId !== '' ? rawId : '0');
          const tap = nodeSess > 0 ? `vunl${nodeSess}_${idx}` : `unstarted_${nid}_${idx}`;
          const ifaceName = (ifObj && ifObj.name) || ('eth' + idx);
          if (satHost !== 0) {
            addOpt(tap, `${n.name || ('R' + nid)} ${ifaceName} (Satellite host #${satHost} — use Link HUD Cap)`, true);
          } else if (nodeSess <= 0 || Number(n.status || 0) === 0) {
            addOpt(tap, `${n.name || ('R' + nid)} ${ifaceName} (Stopped — start node first)`, true);
          } else {
            addOpt(tap, `${n.name || ('R' + nid)} ${ifaceName} (${tap})`);
          }
        }
      }
    } catch (_) {}
    if (!sel.options.length) {
      addOpt('vunl0_1', 'Default TAP (vunl0_1)');
    }
    if (initIface) sel.value = initIface;
  };
  await populateIfaces();

  card.querySelectorAll('.ep-preset').forEach((b) => {
    b.onclick = () => { card.querySelector('#ep-bpf-expr').value = b.dataset.expr; };
  });

  const renderFilters = (items) => {
    listEl.innerHTML = '';
    const now = Date.now();
    if (!Array.isArray(items) || !items.length) {
      const empty = document.createElement('div');
      empty.className = 'ep-status-note';
      empty.textContent = 'No active kernel BPF filters on this lab.';
      listEl.appendChild(empty);
      return;
    }

    for (const f of items) {
      const prev = prevSamples.get(f.id);
      let ppsText = '0 pps';
      if (prev && now > prev.ts && f.packets >= prev.packets) {
        const pps = ((f.packets - prev.packets) * 1000) / (now - prev.ts);
        ppsText = `${pps >= 10 ? pps.toFixed(0) : pps.toFixed(1)} pps`;
      }
      prevSamples.set(f.id, { packets: f.packets || 0, ts: now });

      const row = document.createElement('div');
      row.className = 'ep-bpf-row';
      const swatch = document.createElement('span');
      swatch.className = 'ep-bpf-swatch';
      swatch.style.background = /^#[0-9a-fA-F]{6}$/.test(f.color || '') ? f.color : '#38bdf8';

      const info = document.createElement('div');
      info.className = 'ep-bpf-meta';
      const topLine = document.createElement('strong');
      topLine.textContent = `${f.interface || f.link_key || '-'}  ·  ${f.expression || ''}`;
      const subLine = document.createElement('div');
      subLine.className = 'ep-status-note';
      const ttl = f.expires_at ? Math.max(0, Math.round((new Date(f.expires_at).getTime() - now) / 1000)) : 0;
      subLine.textContent = `${f.packets || 0} pkts · ${ppsText} · ${f.drops || 0} drops · expires in ${ttl}s`;
      info.append(topLine, subLine);

      const stopBtn = document.createElement('button');
      stopBtn.type = 'button';
      stopBtn.className = 'ep-btn ep-btn-danger';
      stopBtn.textContent = 'Stop';
      stopBtn.onclick = async () => {
        try {
          await apiJSON('/api/ext/bpf/stop', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id: f.id }),
          });
          prevSamples.delete(f.id);
          await poll();
        } catch (e) {
          subLine.textContent = 'Stop error: ' + (e.message || e);
        }
      };

      row.append(swatch, info, stopBtn);
      listEl.appendChild(row);
    }
  };

  const poll = async () => {
    try {
      const resp = await apiJSON('/api/ext/bpf/poll');
      renderFilters(resp.data || []);
    } catch (e) {
      msgEl.textContent = 'Poll error: ' + e.message;
    }
  };

  card.querySelector('#ep-bpf-start').onclick = async () => {
    msgEl.textContent = '';
    try {
      const sel = card.querySelector('#ep-bpf-if');
      if (sel.selectedOptions[0] && sel.selectedOptions[0].disabled) {
        msgEl.textContent = 'Satellite links must be captured via Link Hover HUD [Cap] or Wireshark.';
        return;
      }
      await apiJSON('/api/ext/bpf/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          interface: sel.value.trim(),
          link_key: sel.value.trim(),
          expression: card.querySelector('#ep-bpf-expr').value.trim(),
          color: card.querySelector('#ep-bpf-color').value,
          timeout_ms: Number(card.querySelector('#ep-bpf-to').value) || 60000,
        }),
      });
      await poll();
    } catch (e) {
      msgEl.textContent = 'Error: ' + e.message;
    }
  };

  card.querySelector('#ep-bpf-stopall').onclick = async () => {
    try {
      await apiJSON('/api/ext/bpf/stop', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      prevSamples.clear();
      await poll();
    } catch (e) {
      msgEl.textContent = 'Error: ' + e.message;
    }
  };

  card.querySelector('#ep-bpf-proto').onclick = () => {
    msgEl.textContent = 'Tip: Right-click any link cable on the lab canvas and choose "Protocol Inspector" to open live FSM decoding.';
  };

  await poll();
  const timer = setInterval(() => {
    if (!document.body.contains(backdrop)) { clearInterval(timer); return; }
    poll();
  }, 1500);
}
