// GAP-02: Admin Forced Console Policy panel inside Users/Roles SPA view
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet128';

let mountedBtn = false;

export function mountUsersConsolePolicy() {
  if (mountedBtn) return;
  mountedBtn = true;
  const bar = document.getElementById('eve-pnet-main-pill') || createMainBar();
  const btn = document.createElement('button');
  btn.className = 'ep-btn ep-btn-primary';
  btn.dataset.epRoute = 'users';
  btn.textContent = 'Console Policy (GAP-02)';
  btn.onclick = openPolicyModal;
  bar.appendChild(btn);
}

function createMainBar() {
  const bar = document.createElement('div');
  bar.id = 'eve-pnet-main-pill';
  bar.className = 'ep-pillbar';
  document.body.appendChild(bar);
  return bar;
}

async function openPolicyModal() {
  const { body } = createModal('Forced Console Mode Policy (User / Role / Protocol)');
  const card = document.createElement('div');
  card.className = 'ep-card';
  card.innerHTML = `
    <div class="ep-grid ep-grid-2">
      <div><label>Scope</label><select id="ep-pol-scope" class="ep-select"><option value="user">User</option><option value="role">Role</option></select></div>
      <div><label>Target Username / Role</label><input id="ep-pol-target" class="ep-input" placeholder="e.g. alice or editor"></div>
      <div><label>Default Console Mode</label><select id="ep-pol-def" class="ep-select"><option value="any">any (Unlocked)</option><option value="native">native (Forced Native)</option><option value="html5">html5 (Forced HTML5)</option></select></div>
      <div><label>Telnet Override</label><select id="ep-pol-telnet" class="ep-select"><option value="any">inherit</option><option value="native">native</option><option value="html5">html5</option></select></div>
      <div><label>VNC Override</label><select id="ep-pol-vnc" class="ep-select"><option value="any">inherit</option><option value="native">native</option><option value="html5">html5</option></select></div>
      <div><label>RDP Override</label><select id="ep-pol-rdp" class="ep-select"><option value="any">inherit</option><option value="native">native</option><option value="html5">html5</option></select></div>
    </div>
    <div class="ep-row" style="margin-top:10px">
      <button id="ep-pol-save" class="ep-btn ep-btn-primary">Save Console Policy</button>
      <span id="ep-pol-msg" class="ep-status-note"></span>
    </div>
  `;
  const listCard = document.createElement('pre');
  listCard.className = 'ep-card';
  listCard.style.fontSize = '11px';
  body.append(card, listCard);

  const refresh = async () => {
    try {
      const resp = await apiJSON('/api/ext/users/console-policy?all=1');
      listCard.textContent = JSON.stringify(resp.data, null, 2);
    } catch (e) {
      listCard.textContent = String(e.message || e);
    }
  };
  await refresh();

  card.querySelector('#ep-pol-save').onclick = async () => {
    const msg = card.querySelector('#ep-pol-msg');
    try {
      await apiJSON('/api/ext/users/console-policy', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          scope: card.querySelector('#ep-pol-scope').value,
          target: card.querySelector('#ep-pol-target').value.trim(),
          default: card.querySelector('#ep-pol-def').value,
          protocols: {
            telnet: card.querySelector('#ep-pol-telnet').value,
            vnc: card.querySelector('#ep-pol-vnc').value,
            rdp: card.querySelector('#ep-pol-rdp').value,
          },
        }),
      });
      msg.textContent = 'Saved cleanly.';
      await refresh();
    } catch (e) {
      msg.textContent = e.message;
    }
  };
}
