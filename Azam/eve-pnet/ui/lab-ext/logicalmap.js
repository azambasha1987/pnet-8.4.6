// GAP-03: Multi-Tab Logical Topology Editor (Drag-to-Reposition Hotspots, 2-Step Tab Delete, Safe DOM Builders)
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet128';

export async function openLogicalMapModal() {
  const { body, backdrop } = createModal('Logical Topology Map (Multi-Tab + Live LEDs)');
  const bar = document.createElement('div');
  bar.className = 'ep-row';
  bar.innerHTML = `
    <select id="ep-lm-tabs" class="ep-select" style="max-width:180px"></select>
    <input id="ep-lm-title" class="ep-input" style="max-width:160px" placeholder="Tab title (e.g. L3 Routing)">
    <label class="ep-btn ep-btn-primary">Upload SVG/PNG/JPG<input id="ep-lm-file" type="file" accept=".svg,.png,.jpg,.jpeg" style="display:none"></label>
    <button id="ep-lm-add-node" class="ep-btn">+ Add Node Hotspot</button>
    <button id="ep-lm-add-custom" class="ep-btn">+ Add Custom URL</button>
    <button id="ep-lm-del" class="ep-btn ep-btn-danger">Delete Tab</button>
  `;
  const editor = document.createElement('div');
  editor.className = 'ep-card';
  editor.style.display = 'none';
  const stage = document.createElement('div');
  stage.className = 'ep-map-stage';
  const msg = document.createElement('div');
  msg.style.fontSize = '11px';
  body.append(bar, editor, stage, msg);

  let doc = { tabs: [] };
  let activeTab = null;
  let addMode = null;
  let pendingCoords = null;
  let labNodes = {};

  apiJSON('/api/labs/session/nodes').then((r) => { labNodes = (r && r.data) || {}; }).catch(() => {});

  const fetchStatuses = async () => {
    try {
      const nResp = await apiJSON('/api/labs/session/nodestatus');
      return nResp.data || {};
    } catch (_) {
      return {};
    }
  };

  const applyLEDStatuses = (statuses) => {
    stage.querySelectorAll('.ep-hotspot[data-node-id]').forEach((box) => {
      const nid = box.getAttribute('data-node-id');
      const led = box.querySelector('.ep-led');
      if (!led) return;
      led.classList.remove('running', 'stopped', 'error');
      const st = Number(statuses[nid] ?? 0);
      led.classList.add(st === 2 ? 'running' : st === 0 ? 'stopped' : 'error');
    });
  };

  const saveHotspots = async (nextList) => {
    const r = await apiJSON('/api/ext/logicalmap/hotspots', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tab_id: activeTab.tab_id, title: activeTab.title, hotspots: nextList }),
    });
    doc = r.data;
    activeTab = doc.tabs.find((t) => t.tab_id === activeTab.tab_id) || doc.tabs[0];
    await renderStage();
  };

  const renderStage = async () => {
    stage.innerHTML = '';
    if (!activeTab) {
      stage.textContent = 'No logical map uploaded yet for this lab.';
      return;
    }
    const img = document.createElement('img');
    img.src = `/api/ext/logicalmap/image?tab_id=${encodeURIComponent(activeTab.tab_id)}&v=${encodeURIComponent(activeTab.updated_at || '')}`;
    stage.appendChild(img);

    const statuses = await fetchStatuses();

    for (const hs of activeTab.hotspots || []) {
      const box = document.createElement('div');
      box.className = 'ep-hotspot';
      box.style.left = hs.x + '%';
      box.style.top = hs.y + '%';
      box.style.width = hs.width + '%';
      box.style.height = hs.height + '%';
      if (hs.kind === 'node' && hs.node_id) box.setAttribute('data-node-id', hs.node_id);

      const led = document.createElement('span');
      led.className = 'ep-led';
      if (hs.kind === 'node') {
        const st = Number(statuses[hs.node_id] ?? 0);
        led.classList.add(st === 2 ? 'running' : st === 0 ? 'stopped' : 'error');
      } else {
        led.style.background = '#38bdf8';
      }
      const lbl = document.createElement('span');
      lbl.textContent = hs.label || hs.node_id || hs.url;
      lbl.style.flex = '1';
      lbl.style.overflow = 'hidden';
      lbl.style.textOverflow = 'ellipsis';

      const delBtn = document.createElement('span');
      delBtn.textContent = '×';
      delBtn.title = 'Remove hotspot';
      delBtn.style.cssText = 'opacity:0.7;padding:0 3px;font-weight:bold;';
      delBtn.onclick = async (ev) => {
        ev.stopPropagation();
        const next = (activeTab.hotspots || []).filter((x) => x.id !== hs.id);
        try {
          await saveHotspots(next);
        } catch (e) {
          msg.textContent = 'Delete failed: ' + (e.message || e);
        }
      };

      box.append(led, lbl, delBtn);

      let moved = false;
      box.onpointerdown = (ev) => {
        if (ev.target === delBtn || addMode) return;
        ev.stopPropagation();
        moved = false;
        const startX = ev.clientX, startY = ev.clientY;
        const initX = Number(hs.x) || 0, initY = Number(hs.y) || 0;
        const sRect = stage.getBoundingClientRect();
        const onMove = (mev) => {
          const dx = mev.clientX - startX, dy = mev.clientY - startY;
          if (!moved && Math.hypot(dx, dy) < 5) return;
          moved = true;
          const nx = Math.max(0, Math.min(88, initX + (dx / Math.max(1, sRect.width)) * 100));
          const ny = Math.max(0, Math.min(90, initY + (dy / Math.max(1, sRect.height)) * 100));
          hs.x = Math.round(nx * 10) / 10;
          hs.y = Math.round(ny * 10) / 10;
          box.style.left = hs.x + '%';
          box.style.top = hs.y + '%';
        };
        const onUp = async () => {
          window.removeEventListener('pointermove', onMove);
          window.removeEventListener('pointerup', onUp);
          window.removeEventListener('pointercancel', onUp);
          window.removeEventListener('blur', onUp);
          if (moved) {
            msg.textContent = `Moved '${hs.label || hs.node_id}' to (${Math.round(hs.x)}%, ${Math.round(hs.y)}%)`;
            try {
              await saveHotspots(activeTab.hotspots || []);
            } catch (e) {
              msg.textContent = 'Save failed: ' + (e.message || e);
            }
          }
        };
        window.addEventListener('pointermove', onMove);
        window.addEventListener('pointerup', onUp);
        window.addEventListener('pointercancel', onUp);
        window.addEventListener('blur', onUp);
      };

      box.onclick = (ev) => {
        ev.stopPropagation();
        if (moved) { moved = false; return; }
        if (hs.kind === 'custom' && hs.url) {
          const u = String(hs.url).trim();
          if (!/^(https?|telnet|ssh|rdp|vnc|spice):\/\//i.test(u)) {
            msg.textContent = 'Blocked unsupported URL scheme.';
            return;
          }
          window.open(u, '_blank', 'noopener,noreferrer');
        } else if (hs.kind === 'node') {
          window.open(`/console/console.html?nodes=${encodeURIComponent(hs.node_id)}`, '_blank');
        }
      };
      stage.appendChild(box);
    }
  };

  const openInlineEditor = (x, y) => {
    pendingCoords = { x, y };
    editor.style.display = 'block';
    if (addMode === 'node') {
      editor.innerHTML = `
        <div class="ep-row">
          <strong>Place Node Hotspot (${Math.round(x)}%, ${Math.round(y)}%)</strong>
          <select id="ep-hs-nid" class="ep-select" style="max-width:200px"></select>
          <input id="ep-hs-lbl" class="ep-input" style="max-width:160px" placeholder="Label (optional)">
          <button id="ep-hs-ok" class="ep-btn ep-btn-primary">Save</button>
          <button id="ep-hs-cancel" class="ep-btn">Cancel</button>
        </div>`;
      const hsSel = editor.querySelector('#ep-hs-nid');
      const entries = Object.entries(labNodes);
      if (entries.length) {
        for (const [id, n] of entries) {
          const opt = document.createElement('option');
          opt.value = String(n.id || id);
          opt.textContent = `${String(n.id || id)}: ${n.name || 'Node'}`;
          hsSel.appendChild(opt);
        }
      } else {
        const opt = document.createElement('option');
        opt.value = '1';
        opt.textContent = 'Node 1';
        hsSel.appendChild(opt);
      }
    } else {
      editor.innerHTML = `
        <div class="ep-row">
          <strong>Place Custom Link (${Math.round(x)}%, ${Math.round(y)}%)</strong>
          <input id="ep-hs-url" class="ep-input" style="max-width:240px" placeholder="https:// / telnet:// / ssh://">
          <input id="ep-hs-lbl" class="ep-input" style="max-width:150px" placeholder="Link label">
          <button id="ep-hs-ok" class="ep-btn ep-btn-primary">Save</button>
          <button id="ep-hs-cancel" class="ep-btn">Cancel</button>
        </div>`;
    }
    editor.querySelector('#ep-hs-cancel').onclick = () => {
      editor.style.display = 'none';
      addMode = null;
      msg.textContent = '';
    };
    editor.querySelector('#ep-hs-ok').onclick = async () => {
      try {
        let hs;
        const lblVal = editor.querySelector('#ep-hs-lbl').value.trim();
        if (addMode === 'node') {
          const nid = editor.querySelector('#ep-hs-nid').value.trim();
          const nObj = labNodes[nid];
          hs = { kind: 'node', node_id: nid, label: lblVal || (nObj && nObj.name) || ('R' + nid), x: pendingCoords.x, y: pendingCoords.y, width: 14, height: 8 };
        } else {
          const url = editor.querySelector('#ep-hs-url').value.trim();
          hs = { kind: 'custom', url, label: lblVal || 'Link', x: pendingCoords.x, y: pendingCoords.y, width: 16, height: 8 };
        }
        await saveHotspots([...(activeTab.hotspots || []), hs]);
        editor.style.display = 'none';
        addMode = null;
        msg.textContent = '';
      } catch (e) {
        msg.textContent = 'Error: ' + (e.message || e);
      }
    };
  };

  stage.addEventListener('click', (ev) => {
    if (!addMode || !activeTab) return;
    const rect = stage.getBoundingClientRect();
    const x = Math.max(0, Math.min(88, ((ev.clientX - rect.left) / rect.width) * 100));
    const y = Math.max(0, Math.min(90, ((ev.clientY - rect.top) / rect.height) * 100));
    openInlineEditor(x, y);
  });

  const refresh = async () => {
    const prevTabId = activeTab && activeTab.tab_id;
    const resp = await apiJSON('/api/ext/logicalmap');
    doc = resp.data || { tabs: [] };
    const sel = bar.querySelector('#ep-lm-tabs');
    sel.innerHTML = '';
    for (const t of doc.tabs || []) {
      const o = document.createElement('option');
      o.value = t.tab_id;
      o.textContent = t.title;
      sel.appendChild(o);
    }
    if (prevTabId && doc.tabs.some((t) => t.tab_id === prevTabId)) {
      sel.value = prevTabId;
    }
    activeTab = doc.tabs.find((t) => t.tab_id === sel.value) || doc.tabs[0] || null;
    await renderStage();
  };
  await refresh();

  bar.querySelector('#ep-lm-tabs').onchange = async (e) => {
    activeTab = doc.tabs.find((t) => t.tab_id === e.target.value) || null;
    await renderStage();
  };
  bar.querySelector('#ep-lm-file').onchange = async (ev) => {
    const f = ev.target.files && ev.target.files[0];
    if (!f) return;
    try {
      const title = bar.querySelector('#ep-lm-title').value.trim() || f.name.replace(/\.[^.]+$/, '');
      await apiJSON(`/api/ext/logicalmap/upload?title=${encodeURIComponent(title)}`, { method: 'POST', body: f });
      await refresh();
    } catch (e) {
      msg.textContent = 'Upload failed: ' + (e.message || e);
    } finally {
      ev.target.value = '';
    }
  };
  bar.querySelector('#ep-lm-add-node').onclick = () => {
    addMode = 'node';
    msg.textContent = 'Click anywhere on the diagram to place Node Hotspot...';
  };
  bar.querySelector('#ep-lm-add-custom').onclick = () => {
    addMode = 'custom';
    msg.textContent = 'Click anywhere on the diagram to place Custom URL Hotspot...';
  };
  let delArmed = false;
  let delTimer = null;
  const delBtn = bar.querySelector('#ep-lm-del');
  delBtn.onclick = async () => {
    if (!activeTab) return;
    if (!delArmed) {
      delArmed = true;
      delBtn.textContent = 'Confirm Del? (3s)';
      delBtn.classList.add('ep-btn-warn');
      delTimer = setTimeout(() => {
        delArmed = false;
        delBtn.textContent = 'Delete Tab';
        delBtn.classList.remove('ep-btn-warn');
      }, 3500);
      return;
    }
    clearTimeout(delTimer);
    delArmed = false;
    delBtn.textContent = 'Delete Tab';
    delBtn.classList.remove('ep-btn-warn');
    try {
      await apiJSON('/api/ext/logicalmap/delete_tab', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tab_id: activeTab.tab_id }),
      });
      await refresh();
    } catch (e) {
      msg.textContent = 'Delete failed: ' + (e.message || e);
    }
  };

  // Update LED statuses in-place every 5s without refetching diagram image bytes.
  const timer = setInterval(async () => {
    if (!document.body.contains(backdrop)) { clearInterval(timer); return; }
    if (activeTab && !addMode) applyLEDStatuses(await fetchStatuses());
  }, 5000);
}
