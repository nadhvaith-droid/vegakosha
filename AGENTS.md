---
description: Mandatory deployment, push, and production safety guardrails for VEGAKosha
---

# VEGAKosha Agent Rules

## 1. Never Push or Deploy Without Explicit User Approval (NON-NEGOTIABLE)
- **NEVER** run `git push` (to `main`, any branch, or any tag) unless the user explicitly instructs you to push or deploy in the current request.
- `main` is wired to automatic production deployment (`.github/workflows/deploy-azure.yml` -> `https://pdm.teamvega.space`). Pushing unprompted risks breaking a live system in active use.
- Default workflow after making changes:
  1. Edit files locally.
  2. Run all relevant verification checks (`node scripts/check_js.mjs`, `pytest`, `dotnet test`).
  3. Report local results (and optionally commit locally only if requested) and **wait for explicit user approval before running `git push`**.

## 2. Production & Runtime Safety Invariants
- **General-purpose app:** Keep the live app general-purpose engineering PLM/PDM (no hardcoded rocket/FSAE defaults or mandatory subsystems in production code; aerospace/rocketry examples belong only in `--demo` and documentation).
- **Do not blindly rename `kosha` runtime identifiers:** `/opt/kosha/app/`, `kosha.service`, `kosha.db`, `KOSHA_*`, `C:\Kosha\`, `%APPDATA%\Kosha\settings.json`, DPAPI entropy `"Kosha.Client.Token.v1"`, and SolidWorks COM ProgId/GUID must remain intact unless a staged migration is explicitly requested.
- **No data loss & append-only migrations:** Never edit an already-released migration in `server/kosha/migrations/`. Always add a new timestamped migration.

## 3. Brand & Logo Immutability (NON-NEGOTIABLE)
- **NEVER** modify, recolor, restyle, or replace the VEGAKosha logo, emblem SVG (`logo()` in `web/js/core.js`), `--brand` / `--brand-start` / `--brand-end` brand gradient tokens, favicons, or `web/brand/*` assets during UI/UX refactors or theme overhauls unless the user explicitly asks for a rebrand in the current request.
- UI/UX theme palettes (surfaces, chrome, buttons, accents) may change freely, but the VEGAKosha logo and brand identity must remain untouched.

---
trigger: glob
globs: web/**
---
# VEGAKosha Enterprise PDM Workstation UX Rules

You are designing a desktop-caliber engineering PDM (like CAD ROOMS, Onshape, SolidWorks PDM), NOT a consumer website or SaaS landing page.

1. **App-Frame Physics (Never Scroll Like a Blog/Website)**:
   - Lock outer shell to `100vh` (`overflow: hidden`). Only individual data panes (Tree, AG Grid, Inspector body) scroll independently. Zero double scrollbars.
   - All split panes (`Explorer`, `BOMs`, `Changes`, `Deviations`, `Inputs`, `Library`) must have draggable resize handles persisted in `localStorage`.

2. **Zero Prose & Zero Onboarding Clutter**:
   - Never use paragraphs, explanatory sentences, or em dashes (`—`) to explain how a screen works.
   - Communicate purely through spatial grouping, crisp icons, clear column headers, and disabled-button tooltips.

3. **Immediate In-Context Action (CAD ROOMS / Onshape Standard)**:
   - Every item visible in a list/inspector must have direct, obvious actions without hunting across 3 pages (e.g., clicking a file in Explorer immediately shows its interactive `Preview`, `Data Card` inline-editable fields, `Versions` diff/restore, `Contains / Where Used` clickable jump links, `BOM`, and `Review Pins`).
   - Replace dead/placeholder empty states with actionable primary actions (`No BOM lines yet -> [+ Generate from CAD] [+ Quick-Add COTS]`).

4. **Zero Clipped Text & Zero Dead Controls**:
   - Every AG Grid column must size cleanly so Part Numbers, ISO dates, status labels, and headers NEVER truncate with `...` at 1920x1080 or 1366x768.
   - Every button/icon must either work visibly or clearly explain why it is disabled on hover.

5. **Visual Calm & Semantic Discipline**:
   - Keep IBM Carbon (`g10` light / `g90` dark) + AG Grid Balham + `Inter` / `JetBrains Mono` (`tabular-nums`).
   - Keep `test_themes.py` green: ZERO raw color literals in `web/js/*.js` or outside CSS custom properties in `web/app.css`.
   - Never use `?v=` query strings on `./core.js` imports.

6. **Mandatory Visual Verification Gate**:
   - Never declare a UI change complete by reading code alone. Start the local `--demo` server, inspect every modified route visually at `1920x1080` and `1366x768` in BOTH Light (`g10`) and Dark (`g90`) modes via browser screenshots + `ghost-qa`, and fix all visual/DOM issues before finishing.