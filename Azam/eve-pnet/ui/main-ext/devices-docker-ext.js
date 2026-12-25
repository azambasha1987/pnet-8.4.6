// GAP-09: Docker Commit (Save As), .tar.zst Streaming Import/Export & Satellite Sync
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet128';

let mountedBtn = false;

export function mountDevicesDockerExt() {
  if (mountedBtn) return;
  mountedBtn = true;
  const bar = document.getElementById('eve-pnet-main-pill') || (() => {
    const b = document.createElement('div');
    b.id = 'eve-pnet-main-pill';
    b.className = 'ep-pillbar';
    document.body.appendChild(b);
    return b;
  })();
  const btn = document.createElement('button');
  btn.className = 'ep-btn ep-btn-primary';
  btn.dataset.epRoute = 'devices';
  btn.textContent = 'Docker Commit / Sync (GAP-09)';
  btn.onclick = openDockerExtModal;
  bar.appendChild(btn);
}

async function openDockerExtModal() {
  const { body } = createModal('Docker Commit (Save As), .tar.zst Import/Export & Satellite Sync');
  const card = document.createElement('div');
  card.className = 'ep-card';
  card.innerHTML = `
    <div class="ep-grid ep-grid-2">
      <div><label>Container Name / ID (Commit)</label><input id="ep-dk-ctr" class="ep-input" placeholder="e.g. docker1"></div>
      <div><label>Target Image (repo:tag)</label><input id="ep-dk-img" class="ep-input" placeholder="custom/frr:lab1"></div>
      <div><label>Privilege Tier</label><select id="ep-dk-tier" class="ep-select"><option value="standard">standard</option><option value="privileged">privileged (NET_ADMIN/NET_RAW)</option><option value="dind">dind (Docker-in-Docker)</option></select></div>
      <div><label>Satellite IPs (comma-sep sync)</label><input id="ep-dk-sats" class="ep-input" placeholder="192.168.1.31,192.168.1.32"></div>
    </div>
    <div class="ep-row" style="margin-top:10px">
      <button id="ep-dk-commit" class="ep-btn ep-btn-primary">Commit Container (Save As)</button>
      <button id="ep-dk-export" class="ep-btn">Export .tar.zst</button>
      <label class="ep-btn">Import .tar/.tar.zst<input id="ep-dk-import" type="file" accept=".tar,.zst" style="display:none"></label>
      <button id="ep-dk-sync" class="ep-btn">Sync to Satellites</button>
    </div>
    <pre id="ep-dk-out" style="font-size:11px;margin-top:8px;max-height:240px;overflow:auto"></pre>
  `;
  body.appendChild(card);
  const out = card.querySelector('#ep-dk-out');

  const refresh = async () => {
    try {
      const [imgs, ctrs, cl] = await Promise.all([
        apiJSON('/api/ext/docker/images'),
        apiJSON('/api/ext/docker/containers'),
        apiJSON('/cluster/api.php?action=status').catch(() => null),
      ]);
      const satsEl = card.querySelector('#ep-dk-sats');
      if (satsEl && !satsEl.value.trim() && cl) {
        const satList = (cl.satellites || (cl.data && cl.data.satellites) || []).filter((s) => s.host_status === 1 && s.host_ip).map((s) => s.host_ip);
        if (satList.length) satsEl.value = satList.join(',');
      }
      out.textContent = JSON.stringify({ containers: (ctrs.data || []).length, images: (imgs.data || []).map((i) => i.RepoTags).flat() }, null, 2);
    } catch (e) {
      out.textContent = e.message;
    }
  };
  await refresh();

  card.querySelector('#ep-dk-commit').onclick = async () => {
    const ref = card.querySelector('#ep-dk-img').value.trim();
    const slash = ref.lastIndexOf('/');
    const colon = ref.lastIndexOf(':');
    const repo = colon > slash ? ref.slice(0, colon) : ref;
    const tag = colon > slash ? (ref.slice(colon + 1) || 'latest') : 'latest';
    try {
      const r = await apiJSON('/api/ext/docker/commit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          container: card.querySelector('#ep-dk-ctr').value.trim(),
          repo, tag,
          tier: card.querySelector('#ep-dk-tier').value,
        }),
      });
      out.textContent = 'Committed cleanly: ' + JSON.stringify(r.data);
      await refresh();
    } catch (e) {
      out.textContent = e.message;
    }
  };

  card.querySelector('#ep-dk-export').onclick = () => {
    const ref = card.querySelector('#ep-dk-img').value.trim();
    if (!ref) return;
    window.open(`/api/ext/docker/export?image=${encodeURIComponent(ref)}&format=zst`, '_blank');
  };

  card.querySelector('#ep-dk-import').onchange = async (ev) => {
    const f = ev.target.files && ev.target.files[0];
    if (!f) return;
    out.textContent = `Streaming import ${f.name}...`;
    try {
      await apiJSON(`/api/ext/docker/import?filename=${encodeURIComponent(f.name)}`, {
        method: 'POST',
        body: f,
      });
      out.textContent = `Imported ${f.name} cleanly.`;
      await refresh();
    } catch (e) {
      out.textContent = e.message;
    }
  };

  card.querySelector('#ep-dk-sync').onclick = async () => {
    const sats = card.querySelector('#ep-dk-sats').value.split(',').map((x) => x.trim()).filter(Boolean);
    out.textContent = 'Syncing via zstd+ssh...';
    try {
      const r = await apiJSON('/api/ext/docker/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ image: card.querySelector('#ep-dk-img').value.trim(), satellites: sats }),
      });
      out.textContent = 'Synced cleanly: ' + JSON.stringify(r.data);
    } catch (e) {
      out.textContent = e.message;
    }
  };
}
