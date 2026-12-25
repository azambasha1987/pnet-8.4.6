# PNetLab Go — BGP Best-Path Finder / Waterfall (`/pnq-bgppath.php`, `pnet_bgpparse.py`, `.bw-modal`) Deep Audit & Universal Enhancement Plan

> **Audit Scope & Design Principles:** 100% universal across any PNetLab Go VM, any user/lab layout, Dark & Light/Solarized themes, standalone or clustered hosts, and future `.deb` upgrades (`R9-Master` and `R7-SAT` are strictly test VMs — zero VM-specific hacks or hardcoded chunk hashes). Zero background daemons; zero runtime overhead when `.bw-modal` is closed.

---

## 1. Code & UI Audit Findings (`pnet_bgpparse.py`, `chunk.pbm6AHY2.js`, `pnetlab-bgp-waterfall.css`)

### 1.1 Confirmed Critical Bugs (`BW-BUG-01` .. `BW-BUG-05`)

1. **`BW-BUG-01` — Dual-Stack IPv6 Prefixes & IPv6 Next-Hops Fail in Both Stage-1 & Stage-2 (`pnet_bgpparse.py`):**
   - Stage 1 (`parse()`): The NX-OS/prefix regex only matches dotted-quad IPv4 (`\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?`), so IPv6 unicast (`*> 2001:db8::/32` or `* i2001:db8:1::/48`) prefixes with glued status/type letters or long wrapped lines fail regex extraction or slice awkwardly against `cols["nh"]`.
   - Stage 2 (`parse_detail()`): `_NH_RE` (`^\s+(\d{1,3}(?:\.\d{1,3}){3})... from (\S+) \((\d{1,3}(?:\.\d{1,3}){3})\)`) matches **only IPv4 next-hops**. On any IPv6 BGP peer (`2001:db8:1::2 (metric 10) from 2001:db8:1::2 (3.3.3.3)`), `_NH_RE.match(ln)` returns `None` on every path, causing `parse_detail()` to return `paths: []` (`"No paths returned for this prefix"`).

2. **`BW-BUG-02` — Multi-Vendor Blind Spots: Arista EOS, FRR (`vtysh`), IOS-XE `best (...)`, and BGP Confederations (`pnet_bgpparse.py`):**
   - **Arista EOS `LocPref` Header Mismatch:** `_columns()` searches literally for `"LocPrf"`. Arista EOS emits `"LocPref"` in `show ip bgp` (`header.find("LocPrf") == -1`), causing `cols["locprf"]` to collapse onto `cols["weight"]` and **drop Local Preference on all EOS paths**.
   - **FRR / Newer IOS-XE `best (...)` Suffix Dropped:** In `parse_detail()`, Origin-line parsing sets `cur["best"] = cur["best"] or ("best" in clauses)`. When FRR or IOS-XE outputs annotations such as `valid, external, best (Older Path)` or `valid, internal, multipath, best (Router ID)`, `"best" in clauses` evaluates to **`False`**, failing to identify the router's selected best path.
   - **AS Confederations `(65010 65020)` Broken & Mis-Measured:** In `_is_aspath_line()`, `_AS_TOKEN` checks tokens *after* `head.split()`, so confederation segments containing spaces like `(65010 65020)` fail matching (`"(65010"` does not match `\([\d ]+\)`) and discard the whole AS-path line. Furthermore, RFC 5065 confederation segments (`(...)`) must count as length `0` in `AS-path length`, not `1+`.
   - **FRR `0.0.0.0` / Self-Originated Variants & Non-IPv4 Router-IDs:** Handles `(inaccessible)` next-hops poorly during comparison and ignores `always-compare-med` semantics when comparing MED across distinct neighbor ASes (`65010` vs `65040`), which can cause `decide()` to attribute elimination to `MED` even when the router skipped MED and decided at `eBGP over iBGP` or `IGP metric`.

3. **`BW-BUG-03` — Incomplete Tiebreaker Ladder & Misleading `"Only candidate"` Copy (`pnet_bgpparse.py` + `chunk.pbm6AHY2.js`):**
   - `_RUNGS` stops at 9 steps (`Weight` → `Local preference` → `Locally originated` → `AS-path length` → `Origin code` → `MED` → `eBGP over iBGP` → `IGP metric to next-hop` → `Router ID`).
   - When multiple valid paths tie through `Router ID` (e.g., two parallel sessions with an identical peer Router-ID, or RR `Originator-ID` / `Cluster-List` ties, or oldest eBGP path), `decide()` sets `decided_at = None` and silently overwrites `winner = best_flagged`.
   - The frontend (`chunk.pbm6AHY2.js`) checks `e(x).dec.decided_at ? ... : "Only candidate — best by default."`, **falsely displaying `"Only candidate — best by default."` on multi-path ties** resolved below Router ID!

4. **`BW-BUG-04` — Modal Z-Index / Viewport Overlap, Drag Bounds, and Light-Theme Contrast (`pnetlab-bgp-waterfall.css` + `chunk.pbm6AHY2.js`):**
   - `.bw-modal` sits at `z-index: 10040`, which is **below** `#pnq-nh-pill` and `.pnq-undo-bar` (`z-index: 100050` in `pnetlab-notif-history.css`), allowing top-right chrome pills to cover `.bw-bar` / `.bw-close` when dragged near the top-right corner.
   - Drag/resize lacks viewport max-bounds (`Math.max(0, ...)` only), allowing `.bw-modal` to be pushed off the right/bottom edge with no `Escape` close or double-click bar maximize/restore.
   - Light / Solarized themes (`pnetlab-enhance-v2.css`) do **not** define `--pnq-info`, `--pnq-warning`, or `--pnq-fg-strong` uniformly, so `.bw-src.ebgp` (`var(--pnq-info, #bcd9f5)`), `.bw-pill.in` (`#cfe6fb`), `.bw-pill.out` (`#b4b2a9`), and `.bw-chip.win` render pale-on-white in Light/Solarized themes.

5. **`BW-BUG-05` — Stage-1 / Stage-2 Usability & Diagnostic Gaps (`chunk.pbm6AHY2.js`):**
   - **No Prefix Search or Filter Chips:** Large BGP tables scroll endlessly with no prefix/next-hop search input and no `RIB-Failure`, `Multipath (ECMP)`, or `Multi-Path Only (>1 path)` filter toggles.
   - **Silent Invalid-Path Filtering:** Unreachable/inaccessible (`*` missing) paths vanish before rung 1 with no `"Valid Next-Hop Pre-check"` explanation rung showing why an unreachable path did not compete.
   - **No Copy / Export Report:** Engineers/students cannot copy a structured Markdown tiebreaker trace or export JSON for lab writeups/troubleshooting notes.

---

## 2. Universal Implementation Plan (`Azam/Patches/`)

### 2.1 Files to Add / Update (Strictly Inside `Azam/Patches/`)
1. **`Azam/Patches/scripts/patch-bgp-waterfall.py`** (supports `--dry-run`, `--check`, `--rollback`, `--root <dir>`):
   - **Backend (`pnet_bgpparse.py`):**
     - Support dual-stack **IPv6 unicast** prefixes & IPv6 next-hops in both `parse()` and `parse_detail()` (including IPv6 next-hop `%scope` stripping and mixed IPv4/IPv6 Router-ID extraction).
     - Recognize Arista EOS **`LocPref`** column header (`header.find("LocPref")` fallback) alongside `"LocPrf"`.
     - Fix FRR / IOS-XE annotated `best (...)` clauses (`any(c == "best" or c.startswith("best ") for c in clauses)`), inaccessible next-hops, and multi-token **AS Confederation `(65010 65020)`** parsing (`_confed_stripped_len()` counting confed segments as length `0` for `AS-path length` while keeping them visible in `as_path`).
     - Scope `MED` comparison properly by neighbor first-AS when different neighbor ASes have different MEDs (only comparing across same first-AS unless all agree or device `best` disagrees), and extend `_RUNGS` with **`Cluster-List length`** and **`Lowest neighbor IP` (`from_peer`)** + **`Oldest eBGP / device tiebreak`** fallback tag (`decided_at: "Oldest path / device tiebreak"` when `len(paths) > 1` and device chose a path after all modeled rungs tied).
     - Keep every existing self-test in `pnet_bgpparse.py` intact and add self-tests for IPv6 Stage-1/Stage-2, EOS `LocPref`, FRR `best (Older Path)`, confederations `(65010 65020)`, same-AS vs cross-AS MED, and neighbor-IP tiebreak.
   - **Frontend & CSS (`pnetlab-bgp-waterfall.css`, `themes/*/index.html`, JS overlay loader):**
     - Patch `pnetlab-bgp-waterfall.css` universally: Light/Solarized theme-safe tokens (`body:not(.pnq-dark)` / `--pnq-panel-bg` contrast fallbacks instead of `#bcd9f5`/`#cfe6fb`), clean `z-index` stacking above top-right chrome, and responsive mobile/narrow viewport width rules.
     - Deploy `Azam/Patches/overlays/pnetlab-bgp-waterfall-enhancements.js` (dynamic `?v=azam-<sha8>`) cleanly into `themes/*/js/` and `themes/*/index.html` while preserving existing `?v=...` tags.
2. **`Azam/Patches/overlays/pnetlab-bgp-waterfall-enhancements.js`** (100% Pure Vanilla JS + scoped CSS, event-driven `MutationObserver` scoped lightly or delegated on `.bw-modal` launch):
   - **Stage-1 Live Search & Filter Bar:** Instant prefix / next-hop filter input + `All` / `Multi-path (>1)` / `RIB-Fail` / `ECMP` filter pills injected cleanly above `.bw-list`.
   - **Viewport Clamp + `Escape` Key + Header Maximize Toggle:** Clamps drag/open coordinates cleanly below the top chrome (`top >= 58px`, inside viewport bounds), supports `Esc` to close the focused `.bw-modal`, and adds `⤢` Maximize/Restore button in `.bw-bar`.
   - **Pre-Check Rung & Accurate Tiebreak Copy:** Prepends a `"0 · Valid Next-Hop Reachability"` summary pill when any path has `valid === false`, and replaces erroneous `"Only candidate — best by default."` whenever multiple valid paths remain with `"All modeled attributes tied — resolved by router tiebreaker (oldest path / lowest neighbor IP)."`.
   - **`Copy MD` & `Export JSON` Buttons:** Copies a clean Markdown decision-ladder table (`Prefix`, `Winner`, `Decided At`, all rungs & candidate path attributes) or downloads/copies JSON.
   - **`window.__pnqBwEnhancer` hook** for automated offline & live Chrome/Firefox verification.
3. **`Azam/Patches/apply-fixes.py` & `Azam/Patches/scripts/test-suite.py`:**
   - Register `patch-bgp-waterfall.py` in `HOST_PATCH_SCRIPTS` and add `Optimization 34` verification check.

---

## 3. Verification Plan (Zero Manual Testing Needed)
1. **Offline Dry Suite (`scratch/test_bw_dry.py`):**
   - Sandbox test against extracted `pnet_bgpparse.py`, `pnetlab-bgp-waterfall.css`, and `index.html`: pre `--check` != 0 -> apply -> `--check` == 0 -> preserve existing script tags -> `--rollback` restores exact SHA-256 hashes.
   - Run `pnet_bgpparse.py` self-tests (all original IOS/NX-OS checks + new IPv6, EOS `LocPref`, FRR `best (Older Path)`, confederation `(65010 65020)`, cross-AS MED, and neighbor-IP tiebreak tests).
   - Offline Playwright Chrome + Firefox DOM test verifying `.bw-modal` search/filter bar, Light & Dark contrast, `Copy MD` / `Export JSON`, viewport drag bounds, `Esc` close, and `paths > 1` tiebreak wording.
2. **Deploy & Live Verify (`R9-Master` `192.168.1.23` & `R7-SAT` `192.168.1.18`):**
   - Run `apply-fixes.py` / `patch-bgp-waterfall.py` and `pnet_bgpparse.py </dev/null` self-tests on both VMs.
   - Run live **Chrome + Firefox** Playwright verification on `https://192.168.1.23/lab/topology` confirming `pnetlab-bgp-waterfall-enhancements.js?v=azambw1` loads cleanly with zero CSP/console errors and passes mocked/live `.bw-modal` interaction checks.
