# VEGAKosha: notes for contributors and coding agents

VEGAKosha is a self-hosted PLM/PDM platform for a small engineering team (`https://github.com/nadhvaith-droid/vegakosha`) — AGPL-3.0-or-later core/web, Apache-2.0 SDK and add-ins, CC BY 4.0 packs/docs. See `README.md` for attribution.

Read `README.md`, `docs/FEATURES_AND_TECHNICAL_SPEC.md`, and **`docs/DEPLOYMENT_ARCHITECTURE_AND_RULES.md`** (especially **Hard Rules** and the **`kosha` vs `VEGAKosha` Naming Conflicts Registry**) before making changes.

## Layout

- `server/kosha/` Python server (Starlette + Uvicorn + SQLite WAL, optional PostgreSQL via `pgsql.py`).
  - `api/` 40 route modules auto-imported by `api/__init__.py`.
  - `migrations/` 47 versioned append-only database migrations (`m<YYYYMMDD>_<HHMM>_<area>_<what>.py`). **Never edit an already-released migration; never drop data.**
  - `store.py` SHA-256 content-addressed vault; `replicas.py` cold GDrive blob tiering; `numbering.py` / `naming.py` / `librarian.py` zero-AI workflow upgrades; `headers.py` CSP (`font-src 'self' data:` and `127.0.0.1:47321` local bridge).
- `web/` zero-bundler ES modules (47 `web/js/*.js` files) + vendored Carbon Web Components v2, AG Grid Community (`Balham`), `Inter`, `JetBrains Mono`, `IBM Plex` in `web/vendor/`.
- `sdk/python/kosha_sdk` (Apache-2.0) add-in SDK; `sdk/dotnet` shared C# CAD core (`Kosha.Client`, `Kosha.CadCore`) with NUnit tests.
- `addins/desktop/` .NET 8 WinForms + WebView2 container (`Kosha.Desktop.exe`) + `127.0.0.1:47321` local sync bridge + 1:1 `C:\Kosha\` mirror.
- `addins/solidworks/` SolidWorks COM add-in (`Kosha.SolidWorks.dll`, high-DPI Task Pane + ribbon).
- `deploy/student-cloud/` Azure Ubuntu 24.04 deployment scripts (`update.sh` with automatic rollback targeting **`/opt/kosha/app/`**, `kosha.service`, `backup-gdrive.sh`, `restore-from-gdrive.sh`).
- `.github/workflows/deploy-azure.yml` CI-gated SSH deploy to `https://pdm.teamvega.space`.

## Commands

```powershell
# JS syntax & SHA-256 checks
node scripts/check_js.mjs
node scripts/test_sha256.mjs

# Focused server pytest suites (Windows dev uses py -3.13; CI uses python/pytest)
cd server
py -3.13 -m pytest -q tests/test_production_readiness.py tests/test_workflow_upgrades.py tests/test_mirror_continuity.py
py -3.13 tests/test_api.py

# .NET Core unit tests
dotnet test sdk/dotnet/Kosha.CadCore.Tests
dotnet test addins/desktop/Kosha.Desktop.Core.Tests
```

Additional repo checks: `ruff check server sdk addins scripts`, `python scripts/spdx_headers.py`, `python scripts/smoke_ui.py` (CSP forbids `eval` — poll `page.evaluate(...)` instead of `wait_for_function`), `python scripts/test_office_taskpane.py`.

## Hard Rules (Summary)

- **Do NOT rename `kosha` runtime identifiers blindly:** Azure repo is `/opt/kosha/app/`, service is `kosha.service`, DB is `kosha.db`, env vars are `KOSHA_*`, local mirror is `C:\Kosha\`, shared auth file is `%APPDATA%\Kosha\settings.json`, DPAPI entropy is `"Kosha.Client.Token.v1"`, COM ProgId/GUID is `Kosha.SolidWorks` / `6B1E2C34-7D0A-4C55-9F3E-2B8A51C7D901`. See `docs/DEPLOYMENT_ARCHITECTURE_AND_RULES.md`.
- **No data loss:** Writes go through `store.put_*` (`fsync` + atomic move) and `db.tx()`. Business records are soft-deleted. External calls are queued/async with timeouts.
- **No hidden `.kosha` inside `C:\Kosha\`:** Keep local Desktop state in `%LOCALAPPDATA%\VEGAKosha\`.
- **Web client rules:** Never add `?v=` query strings to `./core.js` imports. Zero colour literals in `web/js/*.js` or outside CSS custom properties in `web/app.css`. Keep `font-src 'self' data:` and `127.0.0.1:47321` in `server/kosha/headers.py`.
- **1 GiB RAM production guardrail:** Keep `--workers 1`, `KOSHA_CLAMD_ENABLED=0`, and `MemoryMax=850M`.
- **Product-agnostic demo data:** Fictional FSAE student engineering team (`/Chassis`, `/Suspension`, `/Powertrain`, `/Avionics-PCB`, `/Aero`; `demo`/`demo`, `maya`, `rohan`, `elena`, `alex`, `sam`, `machinist`).
- **Licences & attribution:** SPDX header on every file; keep the attribution notice in `README.md` and keep `LICENSE` / `LICENSES/` intact.
- **Commits:** Conventional Commits style, signed off (`git commit -s`).
