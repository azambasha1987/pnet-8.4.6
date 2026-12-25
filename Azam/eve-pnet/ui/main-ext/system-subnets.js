// GAP-06: nat0 Subnet Customization + Route Collision Scanner + 60s Confirm
// (PNETLab 8.4.6 natively manages docker_net / wg_net in System Settings.)
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet128';

let mountedBtn = false;

export function mountSystemSubnets() {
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
  btn.dataset.epRoute = 'system';
  btn.textContent = 'nat0 & Collision Scan';
  btn.onclick = openSubnetsModal;
  bar.appendChild(btn);
}

async function openSubnetsModal() {
  const { body } = createModal('nat0 Cloud Subnet & Route Collision Scanner (8.4.6)');
  const card = document.createElement('div');
  card.className = 'ep-card';
  card.innerHTML = `
    <div style="font-size:11px;opacity:0.85;margin-bottom:8px">
      Note: PNETLab 8.4.6 natively manages <code>docker_net</code> and <code>wg_net</code> in System Settings.
      Use this tool for <code>nat0</code> customization and cross-interface route collision checks.
    </div>
    <div class="ep-grid ep-grid-2">
      <div><label>nat0 Cloud Subnet CIDR</label><input id="ep-sub-nat0" class="ep-input" placeholder="10.0.137.0/24"></div>
      <div><label>nat0 DHCP DNS Server</label><input id="ep-sub-dns" class="ep-input" placeholder="8.8.8.8"></div>
      <div><label>docker0 Bridge BIP (8.4.6 native aware)</label><input id="ep-sub-docker" class="ep-input" placeholder="172.17.0.1/16"></div>
      <div><label>Docker Address Pool (8.4.6 native aware)</label><input id="ep-sub-pool" class="ep-input" placeholder="10.177.0.0/16"></div>
      <div><label>pnwg0 WireGuard CIDR (8.4.6 native aware)</label><input id="ep-sub-wg0" class="ep-input" placeholder="10.250.250.0/24"></div>
      <div><label>Satellite IPs (comma-sep collision check)</label><input id="ep-sub-sats" class="ep-input" placeholder="192.168.1.31,192.168.1.32"></div>
    </div>
    <div class="ep-row" style="margin-top:10px">
      <button id="ep-sub-scan" class="ep-btn">Scan Route Collisions</button>
      <button id="ep-sub-apply" class="ep-btn ep-btn-primary">Apply Subnets (60s Safety Timer)</button>
      <button id="ep-sub-confirm" class="ep-btn ep-btn-warn" style="display:none">Confirm Connectivity (Cancel Revert)</button>
    </div>
    <pre id="ep-sub-out" style="font-size:11px;margin-top:8px;white-space:pre-wrap"></pre>
  `;
  body.appendChild(card);

  const out = card.querySelector('#ep-sub-out');
  try {
    const resp = await apiJSON('/api/ext/subnets');
    const s = (resp.data && resp.data.subnets) || {};
    card.querySelector('#ep-sub-nat0').value = s.nat0_cidr || '10.0.137.0/24';
    card.querySelector('#ep-sub-dns').value = s.nat0_dns || '8.8.8.8';
    card.querySelector('#ep-sub-docker').value = s.docker0_bip || '172.17.0.1/16';
    card.querySelector('#ep-sub-pool').value = s.docker_pool || '10.177.0.0/16';
    card.querySelector('#ep-sub-wg0').value = s.wg0_cidr || '10.250.250.0/24';
    card.querySelector('#ep-sub-sats').value = (s.satellite_ips || []).join(',');
    out.textContent = 'Host Routes Snapshot:\n' + JSON.stringify(resp.data.routes, null, 2);
  } catch (e) {
    out.textContent = e.message;
  }

  const readForm = () => ({
    nat0_cidr: card.querySelector('#ep-sub-nat0').value.trim(),
    nat0_dns: card.querySelector('#ep-sub-dns').value.trim(),
    docker0_bip: card.querySelector('#ep-sub-docker').value.trim(),
    docker_pool: card.querySelector('#ep-sub-pool').value.trim(),
    wg0_cidr: card.querySelector('#ep-sub-wg0').value.trim(),
    satellite_ips: card.querySelector('#ep-sub-sats').value.split(',').map((x) => x.trim()).filter(Boolean),
  });

  card.querySelector('#ep-sub-scan').onclick = async () => {
    const payload = readForm();
    const checks = [
      { cidr: payload.nat0_cidr, ignore: 'nat0' },
      { cidr: payload.docker0_bip, ignore: 'docker0' },
      { cidr: payload.docker_pool, ignore: 'docker-pool' },
      { cidr: payload.wg0_cidr, ignore: 'pnwg0' },
    ];
    const results = [];
    for (const c of checks) {
      if (!c.cidr) continue;
      const r = await apiJSON('/api/ext/subnets/check', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(c),
      });
      results.push(r.data);
    }
    out.textContent = JSON.stringify(results, null, 2);
  };

  let revertTimer = null;
  const startCountdown = () => {
    clearInterval(revertTimer);
    let left = 60;
    const btn = card.querySelector('#ep-sub-confirm');
    btn.style.display = 'inline-block';
    btn.textContent = `Confirm Connectivity (Revert in ${left}s)`;
    revertTimer = setInterval(() => {
      left -= 1;
      if (!document.body.contains(btn) || left <= 0) {
        clearInterval(revertTimer);
        if (left <= 0) { btn.style.display = 'none'; out.textContent = '60s safety window elapsed (auto-reverted if unconfirmed).'; }
        return;
      }
      btn.textContent = `Confirm Connectivity (Revert in ${left}s)`;
    }, 1000);
  };

  card.querySelector('#ep-sub-apply').onclick = async () => {
    try {
      const r = await apiJSON('/api/ext/subnets/apply', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(readForm()),
      });
      out.textContent = 'Applied cleanly! Click Confirm within 60s to keep:\n' + JSON.stringify(r.data, null, 2);
      startCountdown();
    } catch (e) {
      out.textContent = 'Blocked / Error: ' + e.message;
    }
  };

  card.querySelector('#ep-sub-confirm').onclick = async () => {
    clearInterval(revertTimer);
    await apiJSON('/api/ext/subnets/confirm', { method: 'POST', body: '{}' });
    out.textContent = 'Confirmed! 60s dead-man revert timer cancelled.';
    card.querySelector('#ep-sub-confirm').style.display = 'none';
  };
}
