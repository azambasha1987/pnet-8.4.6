// GAP-01: Config Sets UI (Zero RAM standby slots, selective live push, 2-step delete confirm, safe DOM builders)
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet128';

export async function openConfigSetsModal() {
  const { backdrop, body } = createModal('Startup Config Sets (Zero-RAM Lab Snapshots)');
  const root = document.createElement('div');
  root.className = 'ep-card';
  root.innerHTML = `
    <div class="ep-row">
      <input id="ep-cs-name" class="ep-input" style="max-width:210px" placeholder="New set name e.g. bgp-base">
      <button id="ep-cs-save" class="ep-btn ep-btn-primary">Save Current as Set</button>
      <button id="ep-cs-reset" class="ep-btn ep-btn-warn">Reset Lab to Pre-Apply</button>
      <label class="ep-btn">Import ZIP<input id="ep-cs-imp" type="file" accept=".zip" style="display:none"></label>
    </div>
    <div class="ep-row">
      <label>Startup Script Timeout (s):</label>
      <input id="ep-cs-to" class="ep-input" type="number" min="30" max="1800" style="max-width:90px" value="300">
      <button id="ep-cs-to-save" class="ep-btn">Save Timeout</button>
      <span id="ep-cs-msg" class="ep-status-note"></span>
    </div>
  `;

  const targetsCard = document.createElement('div');
  targetsCard.className = 'ep-card';
  targetsCard.innerHTML = `
    <div class="ep-row" style="justify-content:space-between">
      <strong>Target Nodes for Apply / Live Push</strong>
      <span class="ep-row" style="margin:0">
        <button id="ep-cs-sel-all" class="ep-btn">All</button>
        <button id="ep-cs-sel-run" class="ep-btn">Running Only</button>
        <button id="ep-cs-sel-none" class="ep-btn">None</button>
      </span>
    </div>
    <div id="ep-cs-nodes" class="ep-row" style="max-height:96px;overflow:auto"></div>
  `;

  const listCard = document.createElement('div');
  listCard.className = 'ep-card';
  listCard.innerHTML = '<strong>Saved Config Sets</strong><div id="ep-cs-list"></div><pre id="ep-cs-out" style="display:none;max-height:220px;overflow:auto;font-size:11px;margin-top:8px"></pre>';
  body.append(root, targetsCard, listCard);

  const msgEl = root.querySelector('#ep-cs-msg');
  const outEl = listCard.querySelector('#ep-cs-out');
  const nodesBox = targetsCard.querySelector('#ep-cs-nodes');
  let sessionNodes = [];

  const loadSessionNodes = async () => {
    nodesBox.textContent = 'Loading nodes...';
    try {
      const resp = await apiJSON('/api/labs/session/nodes');
      const raw = (resp && resp.data && (resp.data.nodes || resp.data)) || {};
      sessionNodes = Object.entries(raw).map(([id, n]) => ({
        id: String((n && n.id) || id),
        name: (n && n.name) || ('Node ' + id),
        status: Number((n && n.status) || 0),
      }));
    } catch (_) {
      sessionNodes = [];
    }
    nodesBox.innerHTML = '';
    if (!sessionNodes.length) {
      nodesBox.textContent = 'No lab nodes found (apply/push will target all saved configs).';
      return;
    }
    for (const n of sessionNodes) {
      const lbl = document.createElement('label');
      lbl.className = 'ep-check-chip';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.className = 'ep-cs-node-cb';
      cb.value = n.id;
      cb.dataset.running = n.status > 0 ? '1' : '0';
      cb.checked = true;
      const dot = document.createElement('span');
      dot.className = 'ep-led ' + (n.status > 0 ? 'running' : 'stopped');
      const txt = document.createElement('span');
      txt.textContent = `${n.id}:${n.name}`;
      lbl.append(cb, dot, txt);
      nodesBox.appendChild(lbl);
    }
  };

  const getSelectedNodeIDs = () => {
    const cbs = Array.from(nodesBox.querySelectorAll('.ep-cs-node-cb'));
    if (!cbs.length) return [];
    const checked = cbs.filter((c) => c.checked).map((c) => c.value);
    return checked;
  };

  targetsCard.querySelector('#ep-cs-sel-all').onclick = () => {
    nodesBox.querySelectorAll('.ep-cs-node-cb').forEach((c) => { c.checked = true; });
  };
  targetsCard.querySelector('#ep-cs-sel-run').onclick = () => {
    nodesBox.querySelectorAll('.ep-cs-node-cb').forEach((c) => { c.checked = c.dataset.running === '1'; });
  };
  targetsCard.querySelector('#ep-cs-sel-none').onclick = () => {
    nodesBox.querySelectorAll('.ep-cs-node-cb').forEach((c) => { c.checked = false; });
  };

  const refresh = async () => {
    try {
      const resp = await apiJSON('/api/ext/configsets');
      const d = resp.data || {};
      const manifest = d.manifest || {};
      root.querySelector('#ep-cs-to').value = manifest.script_timeout || 300;
      const sets = d.sets || [];
      const listEl = listCard.querySelector('#ep-cs-list');
      listEl.innerHTML = '';
      if (!sets.length) {
        const empty = document.createElement('p');
        empty.className = 'ep-status-note';
        empty.textContent = 'No Config Sets saved yet.';
        listEl.appendChild(empty);
        return;
      }

      const activeTag = document.createElement('div');
      activeTag.className = 'ep-status-note';
      activeTag.style.marginBottom = '6px';
      activeTag.textContent = 'Active Set: ';
      const activeBold = document.createElement('strong');
      activeBold.textContent = manifest.active_set || 'none';
      activeTag.appendChild(activeBold);
      listEl.appendChild(activeTag);

      for (const s of sets) {
        const row = document.createElement('div');
        row.className = 'ep-row';
        row.style.cssText = 'justify-content:space-between;border-top:1px solid var(--ep-border-subtle);padding-top:6px';

        const meta = document.createElement('span');
        const titleB = document.createElement('strong');
        titleB.textContent = String(s.name || '');
        meta.appendChild(titleB);
        meta.appendChild(document.createTextNode(` (${s.file_count || 0} nodes)`));

        const acts = document.createElement('span');
        acts.className = 'ep-row';
        acts.style.margin = '0';

        const mkBtn = (label, cls, fn) => {
          const b = document.createElement('button');
          b.type = 'button';
          b.className = cls ? `ep-btn ${cls}` : 'ep-btn';
          b.textContent = label;
          b.onclick = fn;
          return b;
        };

        const applyBtn = mkBtn('Apply to Startup', 'ep-btn-primary', async () => {
          try {
            const nodeIds = getSelectedNodeIDs();
            const r = await postAction('apply', { name: s.name, node_ids: nodeIds });
            msgEl.textContent = `Applied '${s.name}' to ${(r.data && r.data.applied_nodes && r.data.applied_nodes.length) || 0} node(s) in startup slots.`;
            await refresh();
          } catch (e) { msgEl.textContent = 'Error: ' + e.message; }
        });

        const pushBtn = mkBtn('Push Live (Telnet)', '', async () => {
          try {
            const nodeIds = getSelectedNodeIDs();
            if (sessionNodes.length > 0 && nodeIds.length === 0) {
              msgEl.textContent = 'Select at least 1 target node above.';
              return;
            }
            msgEl.textContent = `Pushing '${s.name}' via 2-worker Telnet...`;
            const r = await postAction('live_push', { name: s.name, node_ids: nodeIds, save_nvram: false });
            outEl.style.display = 'block';
            const items = Array.isArray(r.data) ? r.data : [];
            const okCount = items.filter((it) => it && it.ok).length;
            outEl.textContent = `Live Push Summary (${okCount}/${items.length} succeeded):\n` + JSON.stringify(r.data, null, 2);
            msgEl.textContent = `Live push finished (${okCount}/${items.length} OK).`;
          } catch (e) { msgEl.textContent = 'Error: ' + e.message; }
        });

        const diffBtn = mkBtn('Diff vs Running', '', async () => {
          try {
            const nodeIds = getSelectedNodeIDs();
            const nid = nodeIds[0] || (sessionNodes[0] && sessionNodes[0].id) || '1';
            const r = await postAction('diff', { left_set: s.name, node_id: nid });
            outEl.style.display = 'block';
            outEl.textContent = (r.data || []).map((l) => {
              const mark = l.op === '+' || l.kind === 'add' ? '+' : (l.op === '-' || l.kind === 'del' ? '-' : ' ');
              return `${mark} ${l.text}`;
            }).join('\n') || '(No differences)';
          } catch (e) { msgEl.textContent = 'Error: ' + e.message; }
        });

        const expBtn = mkBtn('Export ZIP', '', () => {
          window.open(`/api/ext/configsets/export_pack?name=${encodeURIComponent(s.name)}`, '_blank');
        });

        const renBtn = mkBtn('Rename', '', async () => {
          try {
            const nextName = await promptInline(backdrop, 'Rename Config Set', s.name);
            if (!nextName || nextName === s.name) return;
            await postAction('rename', { old_name: s.name, new_name: nextName });
            await refresh();
          } catch (e) { msgEl.textContent = 'Error: ' + e.message; }
        });

        let delArmed = false;
        let delTimer = null;
        const delBtn = mkBtn('Delete', 'ep-btn-danger', async () => {
          if (!delArmed) {
            delArmed = true;
            delBtn.textContent = 'Sure? (3s)';
            delBtn.classList.add('ep-btn-warn');
            delTimer = setTimeout(() => {
              delArmed = false;
              delBtn.textContent = 'Delete';
              delBtn.classList.remove('ep-btn-warn');
            }, 3500);
            return;
          }
          clearTimeout(delTimer);
          try {
            await postAction('delete', { name: s.name });
            msgEl.textContent = `Deleted set '${s.name}'.`;
            await refresh();
          } catch (e) { msgEl.textContent = 'Error: ' + e.message; }
        });

        acts.append(applyBtn, pushBtn, diffBtn, expBtn, renBtn, delBtn);
        row.append(meta, acts);
        listEl.appendChild(row);
      }
    } catch (e) {
      msgEl.textContent = e.message;
    }
  };

  const postAction = async (act, payload) => {
    const r = await apiJSON(`/api/ext/configsets/${act}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return r;
  };

  root.querySelector('#ep-cs-save').onclick = async () => {
    const name = root.querySelector('#ep-cs-name').value.trim();
    if (!name) { msgEl.textContent = 'Enter a config set name first.'; return; }
    try {
      await postAction('create', { name, seed_from_live: true });
      msgEl.textContent = `Saved '${name}' from live startup configs.`;
      await refresh();
    } catch (e) { msgEl.textContent = e.message; }
  };

  root.querySelector('#ep-cs-reset').onclick = async () => {
    try {
      await postAction('reset', {});
      msgEl.textContent = 'Restored _pre_apply backup to startup slots.';
      await refresh();
    } catch (e) { msgEl.textContent = e.message; }
  };

  root.querySelector('#ep-cs-to-save').onclick = async () => {
    const val = Number(root.querySelector('#ep-cs-to').value) || 300;
    try {
      await postAction('timeout', { timeout: val });
      msgEl.textContent = `Script timeout updated to ${val}s.`;
    } catch (e) { msgEl.textContent = e.message; }
  };

  root.querySelector('#ep-cs-imp').onchange = async (ev) => {
    const file = ev.target.files && ev.target.files[0];
    if (!file) return;
    const setName = root.querySelector('#ep-cs-name').value.trim() || file.name.replace(/\.zip$/i, '');
    try {
      await apiJSON(`/api/ext/configsets/import_pack?name=${encodeURIComponent(setName)}`, {
        method: 'POST',
        body: file,
      });
      msgEl.textContent = `Imported config pack '${setName}'.`;
      await refresh();
    } catch (e) { msgEl.textContent = e.message; }
  };

  await Promise.all([loadSessionNodes(), refresh()]);
}

function promptInline(host, title, initial) {
  return new Promise((resolve) => {
    const { modal, body, close } = createModal(title);
    modal.style.maxWidth = '380px';
    const input = document.createElement('input');
    input.className = 'ep-input';
    input.value = initial;
    const row = document.createElement('div');
    row.className = 'ep-row';
    row.style.marginTop = '10px';
    const ok = document.createElement('button');
    ok.className = 'ep-btn ep-btn-primary';
    ok.textContent = 'Save';
    ok.onclick = () => { close(); resolve(input.value.trim()); };
    const cancel = document.createElement('button');
    cancel.className = 'ep-btn';
    cancel.textContent = 'Cancel';
    cancel.onclick = () => { close(); resolve(null); };
    input.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') { ev.preventDefault(); ok.click(); }
      else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); cancel.click(); }
    });
    row.append(ok, cancel);
    body.append(input, row);
    input.focus();
  });
}
