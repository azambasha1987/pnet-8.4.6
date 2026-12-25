// GAP-07: Dual-Stack IPv6 Management (pnet0) + Live Kernel Banner + 1-Click TLS SAN
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet128';

let mountedBtn = false;

export function mountNetworkIPv6() {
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
  btn.dataset.epRoute = 'network';
  btn.textContent = 'IPv6 Addressing (GAP-07)';
  btn.onclick = openIPv6Modal;
  bar.appendChild(btn);
}

async function openIPv6Modal() {
  const { body } = createModal('IPv6 Management Addressing (pnet0)');
  const banner = document.createElement('div');
  banner.className = 'ep-card';
  const card = document.createElement('div');
  card.className = 'ep-card';
  card.innerHTML = `
    <div class="ep-grid ep-grid-2">
      <div><label>IPv6 Mode</label><select id="ep-v6-mode" class="ep-select"><option value="disabled">disabled</option><option value="slaac">slaac (Router Advertisement)</option><option value="dhcpv6">dhcpv6</option><option value="static">static</option></select></div>
      <div><label>Static IPv6 CIDR</label><input id="ep-v6-addr" class="ep-input" placeholder="2001:db8::10/64"></div>
      <div><label>IPv6 Gateway</label><input id="ep-v6-gw" class="ep-input" placeholder="2001:db8::1"></div>
      <div><label>IPv6 DNS</label><input id="ep-v6-dns" class="ep-input" placeholder="2001:4860:4860::8888"></div>
    </div>
    <div class="ep-row" style="margin-top:10px">
      <button id="ep-v6-apply" class="ep-btn ep-btn-primary">Apply IPv6 (60s Safety Timer)</button>
      <button id="ep-v6-confirm" class="ep-btn ep-btn-warn" style="display:none">Confirm Connectivity</button>
      <button id="ep-v6-san" class="ep-btn">Add IPv6 to HTTPS Certificate SAN</button>
    </div>
    <pre id="ep-v6-out" style="font-size:11px;margin-top:8px;white-space:pre-wrap"></pre>
  `;
  body.append(banner, card);
  const out = card.querySelector('#ep-v6-out');

  const loadLive = async () => {
    try {
      const resp = await apiJSON('/api/ext/ipv6');
      const d = resp.data || {};
      const st = (d.state && d.state.ipv6) || {};
      card.querySelector('#ep-v6-mode').value = st.mode || 'disabled';
      card.querySelector('#ep-v6-addr').value = st.address || '';
      card.querySelector('#ep-v6-gw').value = st.gateway || '';
      card.querySelector('#ep-v6-dns').value = st.dns || '';
      const globalList = d.global || [];
      const linkLocal = d.link_local || [];
      const mismatch = (st.mode === 'static' && st.address && !globalList.some((g) => g.startsWith(st.address.split('/')[0])));
      banner.innerHTML = `<strong>Live Kernel pnet0 IPv6:</strong> Global: ${(globalList.join(', ') || 'none')} | Link-Local: ${(linkLocal.join(', ') || 'none')} ` +
        (mismatch ? '<span class="ep-badge-lock">MISMATCH WITH CONFIGURED IPv6</span>' : '');
    } catch (e) {
      banner.textContent = e.message;
    }
  };
  await loadLive();

  let v6Timer = null;
  const startV6Countdown = () => {
    clearInterval(v6Timer);
    let left = 60;
    const btn = card.querySelector('#ep-v6-confirm');
    btn.style.display = 'inline-block';
    btn.textContent = `Confirm Connectivity (${left}s)`;
    v6Timer = setInterval(() => {
      left -= 1;
      if (!document.body.contains(btn) || left <= 0) {
        clearInterval(v6Timer);
        if (left <= 0) { btn.style.display = 'none'; }
        return;
      }
      btn.textContent = `Confirm Connectivity (${left}s)`;
    }, 1000);
  };

  card.querySelector('#ep-v6-apply').onclick = async () => {
    try {
      const r = await apiJSON('/api/ext/ipv6/apply', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mode: card.querySelector('#ep-v6-mode').value,
          address: card.querySelector('#ep-v6-addr').value.trim(),
          gateway: card.querySelector('#ep-v6-gw').value.trim(),
          dns: card.querySelector('#ep-v6-dns').value.trim(),
        }),
      });
      out.textContent = JSON.stringify(r.data, null, 2);
      startV6Countdown();
      await loadLive();
    } catch (e) {
      out.textContent = e.message;
    }
  };

  card.querySelector('#ep-v6-confirm').onclick = async () => {
    clearInterval(v6Timer);
    await apiJSON('/api/ext/ipv6/confirm', { method: 'POST', body: '{}' });
    out.textContent = 'Confirmed! IPv6 change kept.';
    card.querySelector('#ep-v6-confirm').style.display = 'none';
  };

  card.querySelector('#ep-v6-san').onclick = async () => {
    try {
      const addr = card.querySelector('#ep-v6-addr').value.trim();
      const r = await apiJSON('/api/ext/ipv6/tls-san', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ addresses: addr ? [addr] : [] }),
      });
      out.textContent = String(r.data || 'HTTPS TLS SAN updated');
    } catch (e) {
      out.textContent = e.message;
    }
  };
}
