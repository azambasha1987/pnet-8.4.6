// GAP-04: Multi-NIC MAC Address Pinning & Vendor OUI Presets (complements 8.4.6 native eth0 First MAC) + Satellite Sync
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet128';

export async function openFirstMACModal() {
  const { body } = createModal('Multi-NIC MAC Pinning & Vendor OUI Generator (Pre-Boot QEMU)');
  const card = document.createElement('div');
  card.className = 'ep-card';
  card.innerHTML = `
    <div class="ep-grid ep-grid-2">
      <div><label>Target QEMU Node</label><select id="ep-mac-nid" class="ep-select"></select></div>
      <div><label>Vendor OUI Preset</label>
        <select id="ep-mac-vendor" class="ep-select">
          <option value="cisco">Cisco (00:0c:29)</option>
          <option value="cisco-nx">Cisco NX-OS (00:2a:6a)</option>
          <option value="paloalto">Palo Alto (00:1b:17)</option>
          <option value="f5">F5 BIG-IP (00:01:d7)</option>
          <option value="fortinet">Fortinet (00:09:0f)</option>
          <option value="juniper">Juniper (00:05:85)</option>
          <option value="vmware">VMware (00:50:56)</option>
          <option value="eve-laa">Locally Administered (02:50:00)</option>
        </select>
      </div>
    </div>
    <div id="ep-mac-nic-list" class="ep-grid ep-grid-2" style="margin-top:8px"></div>
    <div class="ep-row" style="margin-top:8px">
      <button id="ep-mac-addnic" class="ep-btn">+ Add NIC</button>
      <button id="ep-mac-gen" class="ep-btn">Generate Random OUI (eth0)</button>
      <button id="ep-mac-gen-all" class="ep-btn">Randomize All Listed NICs</button>
      <button id="ep-mac-save" class="ep-btn ep-btn-primary">Save Pinned MACs</button>
      <button id="ep-mac-clear" class="ep-btn ep-btn-danger">Clear Node</button>
    </div>
    <div class="ep-row">
      <input id="ep-mac-sats" class="ep-input" style="max-width:260px" placeholder="Satellites comma-sep e.g. 192.168.1.31">
      <label class="ep-check-chip"><input id="ep-mac-autosync" type="checkbox"><span>Auto-sync on Save</span></label>
      <button id="ep-mac-sync" class="ep-btn">Sync to Satellites</button>
    </div>
    <div id="ep-mac-summary" class="ep-status-note"></div>
    <pre id="ep-mac-out" style="font-size:11px;max-height:200px;overflow:auto;margin-top:8px"></pre>
  `;
  body.appendChild(card);

  const sel = card.querySelector('#ep-mac-nid');
  const nicListEl = card.querySelector('#ep-mac-nic-list');
  const sumEl = card.querySelector('#ep-mac-summary');
  const out = card.querySelector('#ep-mac-out');
  let macDoc = { nodes: {} };
  let nodeMap = {};
  let maxNicIdx = 2;

  const loadAll = async () => {
    const saveBtn = card.querySelector('#ep-mac-save');
    const clearBtn = card.querySelector('#ep-mac-clear');
    if (saveBtn) saveBtn.disabled = true;
    if (clearBtn) clearBtn.disabled = true;
    const [top, saved] = await Promise.all([
      apiJSON('/api/labs/session/topology').catch(() => null),
      apiJSON('/api/ext/firstmac').catch(() => ({ data: { nodes: {} } })),
    ]);
    macDoc = (saved && saved.data) || { nodes: {} };
    nodeMap = (top && top.data && top.data.nodes) || {};

    sel.innerHTML = '';
    for (const [id, n] of Object.entries(nodeMap)) {
      if (n.type !== 'qemu') continue;
      const o = document.createElement('option');
      o.value = String(n.id || id);
      const pinned = macDoc.nodes && macDoc.nodes[o.value];
      o.textContent = `${o.value}: ${n.name || 'Node'}${pinned ? ' [Pinned]' : ''}`;
      sel.appendChild(o);
    }
    if (!sel.options.length) {
      const o = document.createElement('option');
      o.value = '1';
      o.textContent = 'Node 1 (QEMU)';
      sel.appendChild(o);
    }
    if (!sel.value && sel.options.length) sel.selectedIndex = 0;
    const pinnedCount = Object.keys(macDoc.nodes || {}).length;
    sumEl.textContent = `Pinned QEMU nodes in this lab: ${pinnedCount}`;
    renderNICInputs();
    out.textContent = JSON.stringify(macDoc, null, 2);
    if (saveBtn) saveBtn.disabled = false;
    if (clearBtn) clearBtn.disabled = false;

    // Load cluster satellite hints asynchronously so node selector never waits on slow probes
    apiJSON('/cluster/api.php?action=status').then((cl) => {
      if (cl && !card.querySelector('#ep-mac-sats').value.trim()) {
        const sats = (cl.satellites || (cl.data && cl.data.satellites) || [])
          .filter((s) => s.host_status === 1 && s.host_ip)
          .map((s) => s.host_ip);
        if (sats.length) {
          card.querySelector('#ep-mac-sats').value = sats.join(',');
          card.querySelector('#ep-mac-autosync').checked = true;
        }
      }
    }).catch(() => {});
  };

  const genOne = async () => {
    const v = card.querySelector('#ep-mac-vendor').value;
    const r = await apiJSON(`/api/ext/firstmac/generate?vendor=${encodeURIComponent(v)}`);
    return r.data.mac;
  };

  const renderNICInputs = (extraCount = 0) => {
    const nid = sel.value.trim();
    const curNode = nodeMap[nid] || {};
    const savedNode = (macDoc.nodes && macDoc.nodes[nid]) || {};
    const savedIfaces = savedNode.interfaces || {};
    let highest = 2;
    const ethKeys = Object.keys(curNode.ethernets || curNode.interfaces || {}).map((k) => Number(String(k).replace(/[^0-9]/g, ''))).filter(Number.isFinite);
    const savedKeys = Object.keys(savedIfaces).map((k) => Number(k)).filter(Number.isFinite);
    for (const k of [...ethKeys, ...savedKeys]) if (k > highest) highest = k;
    maxNicIdx = Math.min(15, Math.max(highest, extraCount));

    nicListEl.innerHTML = '';
    for (let idx = 0; idx <= maxNicIdx; idx++) {
      const wrap = document.createElement('div');
      const lbl = document.createElement('label');
      lbl.textContent = idx === 0 ? 'eth0 Custom MAC (00:0c:29:xx:xx:xx)' : `eth${idx} MAC (optional)`;
      const row = document.createElement('div');
      row.className = 'ep-row';
      row.style.margin = '2px 0 0';

      const inp = document.createElement('input');
      inp.id = `ep-mac-${idx}`;
      inp.dataset.nicIdx = String(idx);
      inp.className = 'ep-input ep-mac-inp';
      inp.style.flex = '1';
      inp.placeholder = idx === 0 ? 'auto' : 'leave blank for default';
      inp.value = idx === 0 ? (savedIfaces['0'] || savedNode.first_mac || '') : (savedIfaces[String(idx)] || '');

      const dieBtn = document.createElement('button');
      dieBtn.type = 'button';
      dieBtn.className = 'ep-btn';
      dieBtn.textContent = '🎲';
      dieBtn.title = `Generate vendor MAC for eth${idx}`;
      dieBtn.onclick = async () => {
        try { inp.value = await genOne(); }
        catch (e) { sumEl.textContent = 'Generate error: ' + e.message; }
      };

      row.append(inp, dieBtn);
      wrap.append(lbl, row);
      nicListEl.appendChild(wrap);
    }
  };

  sel.onchange = () => renderNICInputs(0);

  card.querySelector('#ep-mac-addnic').onclick = () => {
    renderNICInputs(Math.min(15, maxNicIdx + 1));
  };

  card.querySelector('#ep-mac-gen').onclick = async () => {
    try {
      const first = card.querySelector('#ep-mac-0');
      if (first) first.value = await genOne();
    } catch (e) { sumEl.textContent = 'Error: ' + e.message; }
  };

  card.querySelector('#ep-mac-gen-all').onclick = async () => {
    try {
      const inps = Array.from(nicListEl.querySelectorAll('.ep-mac-inp'));
      for (const inp of inps) {
        inp.value = await genOne();
      }
    } catch (e) { sumEl.textContent = 'Error: ' + e.message; }
  };

  card.querySelector('#ep-mac-save').onclick = async () => {
    try {
      const interfaces = {};
      for (const inp of nicListEl.querySelectorAll('.ep-mac-inp')) {
        const val = inp.value.trim();
        if (val) interfaces[inp.dataset.nicIdx] = val;
      }
      const r = await apiJSON('/api/ext/firstmac/set', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          node_id: sel.value.trim(),
          first_mac: (card.querySelector('#ep-mac-0') && card.querySelector('#ep-mac-0').value.trim()) || '',
          interfaces,
        }),
      });
      macDoc = r.data || macDoc;
      out.textContent = JSON.stringify(macDoc, null, 2);
      if (card.querySelector('#ep-mac-autosync').checked) {
        const sats = card.querySelector('#ep-mac-sats').value.split(',').map((x) => x.trim()).filter(Boolean);
        if (sats.length) {
          const sr = await apiJSON('/api/ext/firstmac/sync', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ satellites: sats }),
          });
          sumEl.textContent = `Saved & synced to satellites (${sats.join(', ')}): ${sr.data}`;
          return;
        }
      }
      sumEl.textContent = `Saved pinned MACs for Node ${sel.value.trim()} (${Object.keys(interfaces).length} NICs).`;
    } catch (e) { sumEl.textContent = 'Save error: ' + e.message; }
  };

  card.querySelector('#ep-mac-clear').onclick = async () => {
    try {
      const r = await apiJSON('/api/ext/firstmac/set', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ node_id: sel.value.trim(), first_mac: '', interfaces: {} }),
      });
      macDoc = r.data || macDoc;
      renderNICInputs(0);
      out.textContent = JSON.stringify(macDoc, null, 2);
      sumEl.textContent = `Cleared custom MAC overrides for Node ${sel.value.trim()}.`;
    } catch (e) { sumEl.textContent = 'Clear error: ' + e.message; }
  };

  card.querySelector('#ep-mac-sync').onclick = async () => {
    try {
      const sats = card.querySelector('#ep-mac-sats').value.split(',').map((x) => x.trim()).filter(Boolean);
      const r = await apiJSON('/api/ext/firstmac/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ satellites: sats }),
      });
      out.textContent = String(r.data);
      sumEl.textContent = 'Satellite MAC sync complete.';
    } catch (e) { sumEl.textContent = 'Sync error: ' + e.message; }
  };

  await loadAll();
}
