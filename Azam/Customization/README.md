# Azam/Customization — 5 Eye-Friendly Dark Studio Skins

This folder is completely standalone and keeps PNetLab Go's 8 built-in themes **100% untouched**.
When any stock theme is selected, `html[data-azam-skin]` is unset and none of the Studio CSS or DOM enhancements run.

## Architecture (Option B — Animated Login Halo + Static High-Speed Workspace)

- **Same native web stack as stock PNetLab:**
  - Plain hand-written CSS custom properties ([`overlays/pnetlab-azam-skins.css`](overlays/pnetlab-azam-skins.css)) — zero Sass/Tailwind/build step.
  - Plain CSP-clean vanilla JavaScript ([`overlays/pnetlab-azam-skins.js`](overlays/pnetlab-azam-skins.js)) — zero frameworks, zero `eval`, zero timers or polling loops.
- **Zero Server Host CPU/RAM Overhead:** No extra daemons, services, containers, or background processes. Only two static cached assets (~42 KB total uncompressed) loaded alongside PNetLab's stock stylesheets.
- **Fast Workspace Guarantee (Option B):**
  - On **`/login/`**: L2 Aurora dot-matrix mesh, uncropped optically centered `[data-brand-logo]` inside a circular `90px` halo with GPU-composited `transform`/`opacity` animations (`prefers-reduced-motion` guarded), password eye toggle, and `Default | HTML5` segmented console selector. Unloads completely after sign-in.
  - Inside **`/main/`**, **`/lab/topology`**, and **`/console/`**: **zero `backdrop-filter: blur`** and **zero infinite `@keyframes` animations**, keeping browser CPU/RAM at stock PNetLab baseline while rendering 3D-lit static hardware node tiles and matching palette tokens.

## The 5 Studio Skins

| ID | Name | Palette Focus |
| :--- | :--- | :--- |
| `crimson-ops` | **Crimson Telemetry** | Volcanic obsidian (`#0d080b`) + muted coral-rose & scarlet (`#f43f5e` / `#fb7185`) |
| `amber-forge` | **Sunset Amber Forge** | Espresso graphite (`#120e0b`) + molten gold & brushed copper (`#f59e0b` / `#fbbf24`) |
| `violet-cyber` | **Violet Cyber Horizon** | Midnight indigo (`#090717`) + soft iris-violet & calm aqua-cyan (`#a855f7` / `#22d3ee`) |
| `oceanic-jade` | **Oceanic Abyss Jade** | Abyssal ocean-slate (`#061114`) + restful jade-teal & sky-cyan (`#14b8a6` / `#38bdf8`) |
| `mocha-dune` | **Midnight Mocha Dune** | Low-blue-light dark cocoa (`#131011`) + champagne sand & rosewood (`#e2a376` / `#c08468`) |

## Installation, Verification & Rollback (on any PNetLab VM)

```bash
# Install overlays, HTML head hooks, stage bundle (/usr/local/lib/pnet-azam-customization), and APT post-upgrade survival hook
python3 Azam/Customization/scripts/install-azam-skins.py --apply

# Optional: set and persist a default Studio skin for fresh/incognito browsers
python3 Azam/Customization/scripts/install-azam-skins.py --apply --default-skin oceanic-jade

# Verify installation without modifying files
python3 Azam/Customization/scripts/install-azam-skins.py --check

# Cleanly remove Azam/Customization hooks and files without touching stock PNetLab or Azam/Patches
python3 Azam/Customization/scripts/install-azam-skins.py --rollback
```

Users and admins can switch live between any of the 8 built-in themes and any of the 5 **Azam Studio Skins** in **Platform → System → Themes**.
