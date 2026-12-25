/* ============================================================================
   Azam/Customization — Unified Studio Skin Engine (pnetlab-azam-skins.js)
   Option B: Animated Login Halo + Static High-Speed Workspace
   CSP-safe: plain vanilla JS, zero eval/inline handlers, zero polling timers.
   ============================================================================ */
(function (root) {
  'use strict';

  var STORAGE_KEY = 'pnq.azam.skin';
  var DEFAULT_EVENT = 'azam:skin-change';

  var SKINS = [
    {
      id: 'crimson-ops',
      label: 'Crimson Telemetry',
      bgDeep: '#0d080b',
      description: 'Volcanic obsidian studio with muted coral-rose accents and glowing crimson hardware tiles.'
    },
    {
      id: 'amber-forge',
      label: 'Sunset Amber Forge',
      bgDeep: '#120e0b',
      description: 'Warm espresso graphite with brushed molten gold accents and copper-lit canvas nodes.'
    },
    {
      id: 'violet-cyber',
      label: 'Violet Cyber Horizon',
      bgDeep: '#090717',
      description: 'Cosmic midnight indigo with soft iris-violet and calm aqua-cyan highlights.'
    },
    {
      id: 'oceanic-jade',
      label: 'Oceanic Abyss Jade',
      bgDeep: '#061114',
      description: 'Deep abyssal ocean-slate with low-strain jade-teal and sky-cyan node halos.'
    },
    {
      id: 'mocha-dune',
      label: 'Midnight Mocha Dune',
      bgDeep: '#131011',
      description: 'Velvety low-blue-light dark cocoa with warm champagne-sand accents for late-night labs.'
    }
  ];

  var SKIN_MAP = {};
  for (var i = 0; i < SKINS.length; i++) {
    SKIN_MAP[SKINS[i].id] = SKINS[i];
  }

  function isValidSkin(id) {
    return typeof id === 'string' && Object.prototype.hasOwnProperty.call(SKIN_MAP, id);
  }

  function readMetaDefault() {
    try {
      var m = document.querySelector('meta[name="azam-default-skin"]');
      var v = m ? (m.getAttribute('content') || '').trim() : '';
      return isValidSkin(v) ? v : '';
    } catch (e) {
      return '';
    }
  }

  function getActiveSkin() {
    var stored = null;
    try {
      stored = root.localStorage.getItem(STORAGE_KEY);
    } catch (e) {
      stored = null;
    }
    if (stored === 'none' || stored === '') return '';
    if (isValidSkin(stored)) return stored;
    return readMetaDefault();
  }

  function applySkinToRoot(skinId) {
    var docEl = document.documentElement;
    if (!docEl) return '';
    if (isValidSkin(skinId)) {
      docEl.setAttribute('data-azam-skin', skinId);
      docEl.style.background = SKIN_MAP[skinId].bgDeep;
      docEl.style.setProperty('--pnq-boot-bg', SKIN_MAP[skinId].bgDeep);
      var flow = document.querySelector('.pnq-canvas-flow');
      if (flow) flow.setAttribute('data-azam-skin', skinId);
      return skinId;
    }
    docEl.removeAttribute('data-azam-skin');
    docEl.style.removeProperty('background');
    docEl.style.removeProperty('--pnq-boot-bg');
    var flowEl = document.querySelector('.pnq-canvas-flow');
    if (flowEl) flowEl.removeAttribute('data-azam-skin');
    // Let PNetLab restore its own theme background cleanly
    if (root.PnqBootBg && root.PnqBootBg.profile && root.PnqBootBg.page) {
      try {
        var prof = root.PnqBootBg.profile();
        var isCanvas = !!document.querySelector('.pnq-canvas-flow, #loading-lab');
        var bg = isCanvas && root.PnqBootBg.canvas
          ? root.PnqBootBg.canvas(prof, root.PnqBootBg.mode ? root.PnqBootBg.mode() : 'dark')
          : root.PnqBootBg.page(prof);
        docEl.style.background = bg;
        docEl.style.setProperty('--pnq-boot-bg', bg);
      } catch (e) {}
    }
    return '';
  }

  function setSkin(skinId) {
    var next = isValidSkin(skinId) ? skinId : '';
    try {
      root.localStorage.setItem(STORAGE_KEY, next || 'none');
    } catch (e) {}
    applySkinToRoot(next);
    try {
      root.dispatchEvent(new CustomEvent(DEFAULT_EVENT, { detail: { skin: next } }));
    } catch (e2) {}
    return next;
  }

  // Run immediately in <head> before first paint to prevent FOUC
  var initialSkin = getActiveSkin();
  applySkinToRoot(initialSkin);

  // Re-assert Studio boot color if stock pnq-theme finishes async config load
  root.addEventListener('pnq:theme-change', function () {
    var active = getActiveSkin();
    if (active) applySkinToRoot(active);
    setTimeout(syncThemeCards, 0);
  });
  document.addEventListener('pnq:theme-applied', function () {
    setTimeout(syncThemeCards, 0);
  });

  // Sync across tabs without polling
  root.addEventListener('storage', function (e) {
    if (e.key === STORAGE_KEY || e.key === null) {
      applySkinToRoot(getActiveSkin());
      syncThemeCards();
    }
  });

  // --------------------------------------------------------------------------
  // Login Page Enhancement (/login/) — L2 Aurora Mesh + Circular Portrait Halo
  // Runs ONLY when an Azam Studio skin is selected. Stock login stays 100% untouched.
  // --------------------------------------------------------------------------
  function centerLogoBounds(img) {
    if (!img || !img.complete || !img.naturalWidth || !img.naturalHeight) return;
    try {
      var canvas = document.createElement('canvas');
      var sample = 64;
      canvas.width = sample;
      canvas.height = sample;
      var ctx = canvas.getContext('2d', { willReadFrequently: true });
      if (!ctx) return;
      ctx.clearRect(0, 0, sample, sample);
      ctx.drawImage(img, 0, 0, sample, sample);
      var data = ctx.getImageData(0, 0, sample, sample).data;
      var minX = sample, minY = sample, maxX = -1, maxY = -1;
      for (var y = 0; y < sample; y++) {
        for (var x = 0; x < sample; x++) {
          var alpha = data[(y * sample + x) * 4 + 3];
          if (alpha > 16) {
            if (x < minX) minX = x;
            if (x > maxX) maxX = x;
            if (y < minY) minY = y;
            if (y > maxY) maxY = y;
          }
        }
      }
      if (maxX < minX || maxY < minY) return;

      var aspect = img.naturalWidth / img.naturalHeight;
      var rW = aspect >= 1 ? 1 : aspect;
      var rH = aspect >= 1 ? (1 / aspect) : 1;
      var offX = (1 - rW) / 2;
      var offY = (1 - rH) / 2;

      var cxNorm = ((minX + maxX + 1) / 2) / sample;
      var topNorm = minY / sample;
      var botNorm = (maxY + 1) / sample;

      var boxCx = offX + rW * cxNorm;
      var boxTop = offY + rH * topNorm;
      var boxBot = offY + rH * botNorm;

      var txPct = Math.max(-14, Math.min(14, (0.5 - boxCx) * 100));
      var tyPct = 0;
      if (boxTop < 0.08 && boxBot < 0.96) {
        tyPct = Math.min(8, (0.09 - boxTop) * 100);
      } else if (boxTop > 0.16 && boxBot > 0.90) {
        tyPct = Math.max(-6, (0.14 - boxTop) * 100);
      }

      // Apply only optical translation; never zoom-crop the subject
      img.style.transform = 'translate(' + txPct.toFixed(2) + '%, ' + tyPct.toFixed(2) + '%)';
    } catch (e) {
      // Cross-origin or tainted fallback keeps default contain center
    }
  }

  function enhanceLogin() {
    if (!getActiveSkin()) return;
    var form = document.getElementById('login-form');
    if (!form) return;
    var body = document.body;
    if (!body || body.classList.contains('azam-login-active')) return;
    body.classList.add('azam-login-active');

    // Static L2 dot-matrix mesh + subtle SVG network arcs behind login card
    var mesh = document.createElement('div');
    mesh.className = 'azam-login-mesh';
    mesh.setAttribute('aria-hidden', 'true');
    body.insertBefore(mesh, body.firstChild);

    var svgNS = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('class', 'azam-login-svg');
    svg.setAttribute('viewBox', '0 0 1200 800');
    svg.setAttribute('preserveAspectRatio', 'xMidYMid slice');
    svg.setAttribute('aria-hidden', 'true');
    svg.innerHTML =
      '<defs>' +
        '<linearGradient id="azam-lg-1" x1="0%" y1="0%" x2="100%" y2="100%">' +
          '<stop offset="0%" stop-color="var(--azam-accent)" stop-opacity="0.28"/>' +
          '<stop offset="100%" stop-color="var(--azam-accent-2)" stop-opacity="0.06"/>' +
        '</linearGradient>' +
      '</defs>' +
      '<path d="M-40 620 C 260 470, 420 690, 660 460 S 1020 260, 1260 190" fill="none" stroke="url(#azam-lg-1)" stroke-width="1.5"/>' +
      '<path d="M-20 220 C 240 310, 420 120, 740 280 S 1040 580, 1240 640" fill="none" stroke="url(#azam-lg-1)" stroke-width="1.2" stroke-dasharray="5 6"/>' +
      '<circle cx="215" cy="542" r="4" fill="var(--azam-accent)" fill-opacity="0.45"/>' +
      '<circle cx="660" cy="460" r="4.5" fill="var(--azam-accent-2)" fill-opacity="0.42"/>' +
      '<circle cx="965" cy="305" r="3.5" fill="var(--azam-accent)" fill-opacity="0.38"/>' +
      '<circle cx="310" cy="242" r="3.5" fill="var(--azam-accent-2)" fill-opacity="0.35"/>';
    body.insertBefore(svg, mesh.nextSibling);

    // Wrap #brand-logo cleanly in circular studio halo without zooming/cropping
    var logo = document.getElementById('brand-logo');
    if (logo && logo.parentElement && !logo.closest('.azam-brand-halo')) {
      var halo = document.createElement('div');
      halo.className = 'azam-brand-halo';
      var aura = document.createElement('span');
      aura.className = 'azam-brand-halo-aura';
      aura.setAttribute('aria-hidden', 'true');
      var ring = document.createElement('span');
      ring.className = 'azam-brand-halo-ring';
      ring.setAttribute('aria-hidden', 'true');
      var inner = document.createElement('span');
      inner.className = 'azam-brand-halo-inner';

      logo.parentElement.insertBefore(halo, logo);
      halo.appendChild(aura);
      halo.appendChild(ring);
      halo.appendChild(inner);
      inner.appendChild(logo);

      if (logo.complete && logo.naturalWidth > 0) {
        centerLogoBounds(logo);
      }
      logo.addEventListener('load', function () {
        centerLogoBounds(logo);
      });
    }

    // Password eye toggle button
    var pass = document.getElementById('password');
    if (pass && pass.parentElement && !pass.parentElement.classList.contains('azam-pw-wrap')) {
      var pwWrap = document.createElement('div');
      pwWrap.className = 'azam-pw-wrap';
      pass.parentElement.insertBefore(pwWrap, pass);
      pwWrap.appendChild(pass);

      var eyeBtn = document.createElement('button');
      eyeBtn.type = 'button';
      eyeBtn.className = 'azam-pw-toggle';
      eyeBtn.setAttribute('aria-label', 'Show password');
      eyeBtn.setAttribute('aria-pressed', 'false');
      eyeBtn.innerHTML =
        '<svg viewBox="0 0 24 24" aria-hidden="true">' +
          '<path d="M2 12s3.8-6.5 10-6.5S22 12 22 12s-3.8 6.5-10 6.5S2 12 2 12z"/>' +
          '<circle cx="12" cy="12" r="3"/>' +
        '</svg>';
      eyeBtn.addEventListener('click', function () {
        var show = pass.type === 'password';
        pass.type = show ? 'text' : 'password';
        eyeBtn.setAttribute('aria-pressed', show ? 'true' : 'false');
        eyeBtn.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
      });
      pwWrap.appendChild(eyeBtn);
    }

    // Segmented pill (Default | HTML5) synced to #console-pref
    var sel = document.getElementById('console-pref');
    if (sel && sel.parentElement && !sel.parentElement.querySelector('.azam-seg')) {
      sel.hidden = true;
      var seg = document.createElement('div');
      seg.className = 'azam-seg';
      seg.setAttribute('role', 'group');
      seg.setAttribute('aria-label', 'Console preference');

      var opts = [
        { val: 'native', label: 'Default Console' },
        { val: 'html5', label: 'HTML5 Console' }
      ];
      var btns = [];
      function syncSeg() {
        for (var j = 0; j < btns.length; j++) {
          var active = btns[j].dataset.val === (sel.value || 'native');
          btns[j].classList.toggle('is-active', active);
          btns[j].setAttribute('aria-pressed', active ? 'true' : 'false');
        }
      }
      for (var k = 0; k < opts.length; k++) {
        (function (opt) {
          var b = document.createElement('button');
          b.type = 'button';
          b.className = 'azam-seg-btn';
          b.dataset.val = opt.val;
          b.textContent = opt.label;
          b.addEventListener('click', function () {
            sel.value = opt.val;
            sel.dispatchEvent(new Event('change', { bubbles: true }));
            syncSeg();
          });
          btns.push(b);
          seg.appendChild(b);
        })(opts[k]);
      }
      sel.addEventListener('change', syncSeg);
      syncSeg();
      sel.parentElement.appendChild(seg);
    }
  }

  // --------------------------------------------------------------------------
  // System -> Themes Integration (/main/#/system)
  // Appends S1–S5 cards into .theme-options; selecting stock clears Studio skin.
  // --------------------------------------------------------------------------
  function syncThemeCards() {
    var container = document.querySelector('.theme-card .theme-options');
    if (!container) return;
    var activeSkin = getActiveSkin();
    var stockBtns = container.querySelectorAll('[data-theme-profile]');
    for (var a = 0; a < stockBtns.length; a++) {
      if (activeSkin) {
        stockBtns[a].classList.remove('is-selected');
        stockBtns[a].setAttribute('aria-checked', 'false');
      } else {
        var currentStock = (root.PnqTheme && root.PnqTheme.read) ? root.PnqTheme.read() : document.documentElement.dataset.themeProfile;
        var match = stockBtns[a].getAttribute('data-theme-profile') === currentStock;
        stockBtns[a].classList.toggle('is-selected', match);
        stockBtns[a].setAttribute('aria-checked', match ? 'true' : 'false');
      }
    }
    var studioBtns = container.querySelectorAll('[data-azam-skin-option]');
    for (var b = 0; b < studioBtns.length; b++) {
      var isSel = studioBtns[b].getAttribute('data-azam-skin-option') === activeSkin;
      studioBtns[b].classList.toggle('is-selected', isSel);
      studioBtns[b].setAttribute('aria-checked', isSel ? 'true' : 'false');
    }
  }

  function mountSystemThemes() {
    var card = document.querySelector('.theme-card');
    if (!card) return;
    var options = card.querySelector('.theme-options');
    if (!options || options.querySelector('[data-azam-skin-option]')) {
      syncThemeCards();
      return;
    }

    var isAdmin = !(root.PnqApp && root.PnqApp.isAdmin === false);
    var statusEl = card.querySelector('.theme-status');

    // Clear Studio skin whenever any built-in stock theme card button is clicked
    if (!options.dataset.azamStockHooked) {
      options.dataset.azamStockHooked = '1';
      options.addEventListener('click', function (ev) {
        var btn = ev.target && ev.target.closest ? ev.target.closest('.theme-option[data-theme-profile]') : null;
        if (!btn || !options.contains(btn) || btn.hasAttribute('data-azam-skin-option') || !isAdmin) return;
        setSkin('');
        syncThemeCards();
      });
    }

    var head = document.createElement('div');
    head.className = 'azam-studio-section-head';
    var titleSpan = document.createElement('span');
    titleSpan.textContent = 'Azam Studio Skins';
    var badgeSpan = document.createElement('span');
    badgeSpan.className = 'azam-studio-badge';
    badgeSpan.textContent = 'Unified Login + Static 3D Canvas';
    head.appendChild(titleSpan);
    head.appendChild(badgeSpan);
    options.appendChild(head);

    SKINS.forEach(function (skin) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'theme-option';
      button.setAttribute('role', 'radio');
      button.setAttribute('data-azam-skin-option', skin.id);
      button.setAttribute('aria-label', skin.label + ' studio theme');
      button.disabled = !isAdmin;

      var swatch = document.createElement('span');
      swatch.className = 'theme-swatch';
      swatch.setAttribute('aria-hidden', 'true');
      var name = document.createElement('span');
      name.className = 'theme-option-name';
      name.textContent = skin.label;
      var desc = document.createElement('span');
      desc.className = 'theme-option-desc';
      desc.textContent = skin.description;

      button.appendChild(swatch);
      button.appendChild(name);
      button.appendChild(desc);

      button.addEventListener('click', function () {
        if (!isAdmin) return;
        setSkin(skin.id);
        // Ensure dark palette preference on stock underlying tokens for coherence
        if (root.PnqTheme && root.PnqTheme.apply && document.documentElement.dataset.theme === 'light') {
          try {
            root.PnqTheme.apply('macos-26-dark', false);
          } catch (e) {}
        }
        syncThemeCards();
        if (statusEl) {
          statusEl.className = 'theme-status';
          statusEl.textContent = skin.label + ' Studio is active across Login, Workspace, Canvas & Console.';
        }
        if (root.PnqApp && root.PnqApp.toast) {
          root.PnqApp.toast(skin.label + ' Studio activated.', 'ok');
        }
      });

      options.appendChild(button);
    });

    syncThemeCards();
  }

  function watchMainView() {
    var viewEl = document.getElementById('view');
    if (!viewEl) return;
    mountSystemThemes();
    if (typeof MutationObserver === 'function' && !viewEl.dataset.azamObserved) {
      viewEl.dataset.azamObserved = '1';
      var obs = new MutationObserver(function () {
        if (document.querySelector('.theme-card')) {
          mountSystemThemes();
        }
      });
      obs.observe(viewEl, { childList: true });
    }
  }

  // --------------------------------------------------------------------------
  // Lab Topology Helpers (Canvas mount mirror + passive Switch icon fallback)
  // --------------------------------------------------------------------------
  function initLabHelpers() {
    var isLabPage = !!document.querySelector('#loading-lab, .pnq-canvas-flow') ||
      location.pathname.indexOf('/themes/') === 0 ||
      location.pathname.indexOf('/lab') === 0;
    if (!isLabPage) return;

    // Passive broken-icon healer (single capture listener, 0 polling)
    document.addEventListener('error', function (ev) {
      var img = ev.target;
      if (!img || img.tagName !== 'IMG') return;
      if (img.dataset && img.dataset.azamIconHealed) return;
      var src = img.getAttribute('src') || '';
      if (src.indexOf('Switch%20L2.png') !== -1 || src.indexOf('Switch L2.png') !== -1) {
        img.dataset.azamIconHealed = '1';
        img.src = '/images/icons/Switch.png';
      }
    }, true);

    var skin = getActiveSkin();
    if (skin) applySkinToRoot(skin);
    var body = document.body;
    if (body && typeof MutationObserver === 'function' && !body.dataset.azamFlowWatched) {
      body.dataset.azamFlowWatched = '1';
      var labObs = new MutationObserver(function () {
        var flow = document.querySelector('.pnq-canvas-flow');
        if (flow) {
          var s = getActiveSkin();
          if (s) flow.setAttribute('data-azam-skin', s);
          labObs.disconnect();
        }
      });
      labObs.observe(body, { childList: true, subtree: true });
    }
  }

  function onReady() {
    enhanceLogin();
    watchMainView();
    initLabHelpers();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', onReady);
  } else {
    onReady();
  }

  root.addEventListener('hashchange', function () {
    setTimeout(mountSystemThemes, 20);
  });

  root.AzamSkins = {
    skins: SKINS,
    get: getActiveSkin,
    set: setSkin,
    apply: applySkinToRoot
  };
})(window);
