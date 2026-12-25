# Azam/Customization — 5 Eye-Friendly Studio Skins (Unified Login + 3D-Styled Canvas + GUI) Plan

> **Design Rule & Strict Separation:** Zero harsh bright/white eye-straining colors (removed Pearl Frost Daylight). Every custom skin in `Azam/Customization/` is an **eye-friendly dark studio palette** completely distinct from PNetLab's 8 built-in stock themes, keeps **100% of stock themes and CSS untouched** behind `html[data-azam-skin="..."]`, and locks each **Login Screen (`L2` Aurora Mesh + circular `[data-brand-logo]` halo)** cleanly to its **inside Dashboard, 3D-styled Topology Canvas, and Console**.

---

## 1. The 5 Final Unified Theme Pairs (`S1`–`S5`)

| # | Theme Name & ID | Origin | Eye-Friendly Palette | Signature Topology & UI Look |
| :---: | :--- | :--- | :--- | :--- |
| **S1** | **Crimson Telemetry** (`crimson-ops`) | **Approved + Refined** | Deep volcanic obsidian (`#0d080b`) + muted coral-rose & warm scarlet (`#f43f5e` / `#fb7185`), softened border glare. | Rounded isometric crimson-lit Router pucks & Switch tiles, glowing curved Bezier links with emerald corner status LEDs, coral-amber telemetry bars. |
| **S2** | **Sunset Amber Forge** (`amber-forge`) | **Approved + Refined** | Warm espresso-graphite (`#120e0b`) + brushed molten gold & muted copper (`#f59e0b` / `#fbbf24`), zero harsh glare. | Brushed copper-halo hardware pucks, dual amber + steel-blue Bezier fiber links over subtle dot-grid, warm gold CPU/RAM bars. |
| **S3** | **Violet Cyber Horizon** (`violet-cyber`) | **Approved + Refined** | Cosmic midnight indigo (`#090717`) + soft iris-violet & calm aqua-cyan (`#a855f7` → `#06b6d4`). | Indigo hardware node tiles, dual violet-to-cyan Bezier links, spatial dot-grid depth, prism portrait halo & gradient telemetry pills. |
| **S4** | **Oceanic Abyss Jade** (`oceanic-jade`) | **New Addition** | Deep abyssal ocean-slate (`#061114`) + restful cyan-teal & seafoam mint (`#14b8a6` / `#38bdf8`) — ultra-low eye strain. | Bioluminescent teal hardware pucks & center switches, cyan/emerald glowing curved Bezier trunks, frosted deep-ocean sidebar & terminal bar. |
| **S5** | **Midnight Mocha Dune** (`mocha-dune`) | **New Addition** | Velvety low-blue-light dark cocoa (`#131011`) + warm champagne-sand & dusty rosewood (`#e2a376` / `#c08468`). | Low-glare late-night studio finish: matte cocoa cards, warm sand Bezier cables with soft mint LEDs, zero blue-light spike for long lab sessions. |

---

## 2. Refinements Applied to Topology & UI Across All 5 Skins

1. **Upgraded Hardware-Style Topology Canvas Visuals (`pnetlab-azam-skins.css`):**
   - Subtle fine dot-grid spatial depth backdrop tailored per skin without blinding contrast.
   - **3D-Lit Node Tile Framing & Status LED Halos:** Clean rounded hardware containers around Router/Switch icons (`box-shadow` depth + subtle top edge highlight + crisp corner status LED ring) + auto-healing fallback (`Switch L2.png` → `Switch.png` / crisp vector switch emblem).
   - **Smooth Bezier Fiber Glow:** Subtle skin-matched drop-shadow glow on `.svelte-flow__edge-path` hover/active links and clean translucent interface/protocol pills.
2. **Eye-Comfort Tuning on Approved Skins (`S1`–`S3`):**
   - Softened border opacities (`rgba(..., 0.20)` instead of harsh neon outlines), lowered peak text brightness from `#ffffff` glare to restful `#f3f4f6` / warm cream tint, and calibrated bar fill contrast for zero eye fatigue.
3. **100% Native Selection Inside `Platform → System → Themes`:**
   - All 5 theme cards (`S1`–`S5`) mount cleanly inside `.theme-card .theme-options` next to the 8 stock themes.
   - Clicking `S1`–`S5` activates that matched **Login Screen + Dashboard + Canvas + Console** skin across all pages via browser `localStorage` (`pnq.azam.skin`).
   - Clicking any of the **8 built-in stock themes** clears `data-azam-skin` instantly, leaving stock PNetLab 100% untouched.

---

## 3. Folder Structure (`Azam/Customization/`)

```
Azam/Customization/
├── 01-implementation-plan.md          # This finalized blueprint (S1-S5)
├── README.md                          # Admin guide & CLI usage
├── overlays/
│   ├── pnetlab-azam-skins.css         # Scoped purely under html[data-azam-skin="..."]
│   └── pnetlab-azam-skins.js          # System->Themes S1-S5 cards, L2 circular portrait halo/mesh login,
│                                      # topbar pill dock, broken icon healer, hardware node glow, console bar
└── scripts/
    ├── install-azam-skins.py          # Universal installer (--apply, --check, --rollback, --dry-run) + APT hook
    └── test-azam-skins.py             # Chrome CDP + Firefox Marionette E2E across stock Classic + S1-S5
```

---

## 4. Option B Performance Architecture: Animated Login Halo + Static High-Speed Workspace

1. **Universal L2 Circular Portrait Halo + Uncropped Opaque-Bounds Centering (`/login/` only):**
   - Frames the dynamic `[data-brand-logo]` (`/branding/api.php?action=logo`) inside a `90px × 90px` circular studio vignette (`radial-gradient` matching each skin's backdrop) with **`object-fit: contain` — zero zooming or cropping of head, shoulders, arms, or branding logos**.
   - **Smart Opaque-Bounds Optical Centering (`pnetlab-azam-skins.js`):** Runs **once** when `#brand-logo` finishes loading (`< 2ms` on a `64×64` offscreen `<canvas>`), stripping/compensating uneven transparent padding so any portrait or wide logo sits optically centered with ~10% natural headroom. Zero polling or timers.
   - **Option B Motion Profile (`/login/` only):**
     - Smooth `9s linear infinite` **CSS `transform: rotate(...)` conic-gradient halo ring sweep** around the stationary portrait + subtle `4.8s` opacity halo breath + static crisp SVG topology mesh (disabled cleanly under `@media (prefers-reduced-motion: reduce)`).
     - As soon as you sign in, `/login/` unloads completely (`0` bytes in browser RAM/CPU afterward).
2. **100% Static High-Speed Inside Workspace (`/main/`, `/lab/topology`, `/console/`):**
   - **Zero `backdrop-filter: blur`** and **zero infinite `@keyframes` animations** inside the signed-in app — keeping browser CPU/RAM **100% at stock PNetLab baseline** even on 50-node topologies or multi-tab console sessions.
   - Still delivers crisp 3D-lit static hardware node pucks, static glowing Bezier trunks, radial studio backdrop gradients, and skin-synchronized console chrome purely via static CSS custom properties (`--pnq-*`, `--xy-*`).

