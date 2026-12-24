<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/kosha-logo-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/brand/kosha-logo-primary.svg">
    <img src="docs/brand/kosha-logo-primary.svg" alt="VEGAKosha PLM" width="380">
  </picture>

  <h1>VEGAKosha</h1>
  <p><strong>High-density self-hosted PLM / PDM workbench for engineering teams.</strong><br>
  Native 1:1 <code>C:\Kosha\</code> desktop mirroring, SolidWorks &amp; KiCad workflows, IBM Carbon + AG Grid UI, and zero-AI deterministic hygiene.</p>

  <p>
    <a href="https://pdm.teamvega.space"><img src="https://img.shields.io/badge/live-pdm.teamvega.space-9B1D77" alt="Production URL"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0--or--later-161616" alt="License: AGPL-3.0-or-later"></a>
    <img src="https://img.shields.io/badge/python-3.10%2B-161616" alt="Python 3.10+">
    <img src="https://img.shields.io/badge/.NET-8.0%20Desktop%20%2B%20WebView2-6D137B" alt=".NET 8 Desktop + WebView2">
  </p>
</div>

---

## Attribution & License Disclaimer

> **VEGAKosha** is built on and forked from **[Kosha](https://github.com/kishor-desarda/Kosha)**, an open-source PLM/PDM system created by **Kishor Desarda ([`kishor-desarda`](https://github.com/kishor-desarda))**.
>
> All upstream core design, revision-control architecture, content-addressed storage, migration framework, and add-in foundations originate from Kosha. Thank you to Kishor Desarda for making it freely available.
>
> - **Server & Web Client:** GNU AGPL-3.0-or-later — see [`LICENSE`](LICENSE)
> - **SDKs & Official Add-ins:** Apache-2.0 — see [`LICENSES/`](LICENSES/)
> - **Industry Packs & Documentation:** CC BY 4.0

---

## Architecture at a Glance

```text
  Browser / VEGAKosha Desktop (WebView2, Kosha.Desktop.exe) / SolidWorks COM Add-in
        │  HTTPS (443)                             ▲  Local Bridge (127.0.0.1:47321)
        ▼                                          │  1:1 C:\Kosha\ Mirror + FileSystemWatcher
  Caddy (TLS, streaming uploads) ──► Uvicorn / Starlette (1 worker, SQLite WAL / PostgreSQL)
        │
        ├── Hot SSD (/var/lib/kosha/): kosha.db + active SHA-256 content-addressed vault
        └── Cold 5 TB Google Drive (rclone): 2h encrypted restic backups + cold blob tiering
```

- **Production deployment:** `https://pdm.teamvega.space` (Azure Ubuntu 24.04 LTS, `Standard_B2ats_v2`, repo at `/opt/kosha/app/`).
- **Full architecture & hard engineering rules:** [`docs/DEPLOYMENT_ARCHITECTURE_AND_RULES.md`](docs/DEPLOYMENT_ARCHITECTURE_AND_RULES.md).
- **Complete technical specification (all 40 API modules, 47 migrations, 47 UI modules):** [`docs/FEATURES_AND_TECHNICAL_SPEC.md`](docs/FEATURES_AND_TECHNICAL_SPEC.md).

---

## Core Capabilities

| Capability | What VEGAKosha Provides |
| --- | --- |
| **Engineering Workbench** | Zero-bundler ES module UI built on vendored **IBM Carbon Web Components** (`g10` Soft Light / `g90` Slate Dark) and **AG Grid Community** (`Balham` theme, uniform `36px` rows, `Inter` + `JetBrains Mono`). Full-height master-detail split panes for Explorer, Inputs, BOMs, Change Orders, Deviations, Library, and Admin. |
| **1:1 Desktop Mirror (`C:\Kosha\`)** | **VEGAKosha Desktop** (.NET 8 + WebView2) pairs a taskbar/tray app with a local bridge (`127.0.0.1:47321`). Zero hidden `.kosha` folders inside `C:\Kosha\` (state stays in `%LOCALAPPDATA%\VEGAKosha\`). Real-time SSE Server→Disk reconciliation, `FileSystemWatcher` Disk→UI sync (`<1s`), `ReadOnly` lock toggling, `+ New Design` templates, `Open in App`, and dependency-ordered Push. |
| **Coupled Single Sign-In** | One sign-in links the WebView2/Browser UI, Desktop Bridge, and SolidWorks COM Add-in (`%APPDATA%\Kosha\settings.json`, DPAPI-encrypted). Supports local auth, TOTP 2FA, and OAuth2 / OIDC SSO (`addins/oidc`, Google, GitHub). |
| **SolidWorks COM Add-in** | High-DPI `CreateTaskpaneView3` Task Pane, `VEGAKosha` CommandManager ribbon tab, deep links opening inside the Desktop app, `ReplaceReferencedDocument` support, and clean COM shutdown (`Marshal.FinalReleaseComObject`). |
| **Zero-AI Workflow Upgrades** | **Auto Part Numbering** (`numbering.py`) with subsystem prefixes & shared base PN for `.slddrw`/`.kicad_pcb`; **IntelliSense Naming & Clash Guard** (`naming.py`) blocking `_v2`/`_final`/`_copy` junk; **Idle Read-Only Librarian** (`librarian.py`) surfacing 6 deterministic vault-hygiene rules in `Admin > Vault Hygiene`. |
| **Full PLM Lifecycle** | Check-out/check-in locking, immutable UUID file references, **Fast-Track** vs **Controlled** folder governance, ASME Y14.35 revisions (`A, B, C...`), Engineering BOMs with McMaster/DigiKey/JLCPCB exports, ECR/ECO approvals, Deviations, Review Pins, Sandboxes, Season Archive ZIPs, and fabrication Publish Jobs. |
| **Hot SSD + Cold Google Drive** | SHA-256 content-addressed vault with atomic `fsync` writes, tamper-evident hash-chained audit log, 2-hour WAL-safe `sqlite3 .backup` + `restic` backups, and optional cold blob offloading/hydration via `rclone` (`KOSHA_COLD_REMOTE=gdrive:Cold-Blobs`). |

---

## Quick Start (Local Demo)

Requires **Python 3.10+**.

```powershell
# Clone and create venv
git clone https://github.com/nadhvaith-droid/vegakosha.git vegakosha
cd vegakosha
python -m venv .venv
.venv\Scripts\activate
pip install -r server/requirements.txt

# Start demo workspace on http://127.0.0.1:8080
cd server
$env:KOSHA_DATA_DIR = "../demo-data"
python -m kosha --demo
```

### Demo Credentials
The demo workspace models a student FSAE engineering team across `/Chassis`, `/Suspension`, `/Powertrain`, `/Avionics-PCB`, and `/Aero`:

- **Quick demo login:** `demo` / `demo`
- **Team roster accounts:** `maya` (engineer), `rohan` (Subsystem Lead, `/Avionics-PCB`), `elena` (approver/Lead, `/Chassis` & `/Powertrain`), `alex` (Chief Engineer), `sam` (viewer), `machinist` (shop read-only)
- **Admin account:** Generated and printed on first DB creation (override with `KOSHA_ADMIN_PASSWORD`).

---

## Desktop App & SolidWorks Add-in

Build and register the Start Menu shortcut pointing at production:

```powershell
dotnet build addins/desktop/Kosha.Desktop/Kosha.Desktop.csproj -c Release
.\addins\desktop\Kosha.Desktop\bin\Release\net8.0-windows\Kosha.Desktop.exe --shortcut --surface=both --url=https://pdm.teamvega.space
```

Flags: `--surface=taskbar|tray|both`, `--url=<origin>`, `--shortcut`. See [`docs/desktop.md`](docs/desktop.md) for details.

---

## Production Deployment & CI/CD

Production runs on Azure Ubuntu 24.04 LTS (`Standard_B2ats_v2`) using templates in [`deploy/student-cloud/`](deploy/student-cloud/):

- `Caddyfile.example` — automatic HTTPS for `pdm.teamvega.space`
- `kosha.service` — hardened systemd unit (`WorkingDirectory=/opt/kosha/app/server`, `MemoryMax=850M`)
- `backup-gdrive.sh` + `kosha-backup.{service,timer}` — 2-hour WAL-safe `sqlite3 .backup` + `restic`
- `restore-from-gdrive.sh` — full disaster recovery
- `update.sh` — pre-upgrade SQLite snapshot + `--ff-only` pull + 15s `/api/health` check + **automatic rollback**

Pushes to `main` trigger [`.github/workflows/deploy-azure.yml`](.github/workflows/deploy-azure.yml) (JS syntax check + `pytest` + `test_api.py` → SSH `sudo /opt/kosha/app/deploy/student-cloud/update.sh`).

> **Important naming note:** The production VM clones the repository at **`/opt/kosha/app/`** and retains `kosha` runtime identifiers (`kosha.service`, `kosha.db`, `KOSHA_*`, `C:\Kosha\`, `%APPDATA%\Kosha\`, `Kosha.Desktop.exe`, `Kosha.SolidWorks.dll`). Do **not** rename these blindly — see the full 22-item registry in [`docs/DEPLOYMENT_ARCHITECTURE_AND_RULES.md`](docs/DEPLOYMENT_ARCHITECTURE_AND_RULES.md#4-kosha-vs-vegakosha-naming-conflicts-registry).

---

## Verification Commands

```powershell
# JS syntax check (web client + Office pane)
node scripts/check_js.mjs

# Core pytest suites & API end-to-end tests
cd server
py -3.13 -m pytest -q tests/test_production_readiness.py tests/test_workflow_upgrades.py tests/test_mirror_continuity.py
py -3.13 tests/test_api.py

# .NET unit tests
dotnet test ../sdk/dotnet/Kosha.CadCore.Tests
dotnet test ../addins/desktop/Kosha.Desktop.Core.Tests
```

---

## Documentation Index

- **[`VEGAKosha_User_Manual.pdf`](VEGAKosha_User_Manual.pdf)** — Printable 14-page **User Manual PDF** (day-zero setup, SolidWorks + KiCad workflows, releases, BOMs, ECOs, troubleshooting, and cheat sheet)
- **[`docs/FEATURES_AND_TECHNICAL_SPEC.md`](docs/FEATURES_AND_TECHNICAL_SPEC.md)** — Complete technical specification of all features, APIs, migrations, UI modules, and add-ins
- **[`docs/DEPLOYMENT_ARCHITECTURE_AND_RULES.md`](docs/DEPLOYMENT_ARCHITECTURE_AND_RULES.md)** — Production topology, CI/CD rollback, hard rules for engineers/LLMs, and naming-conflicts registry
- **[`docs/README.md`](docs/README.md)** — Full documentation directory (user guide, admin guide, security, BOMs, desktop, OIDC, AI, themes)
- **[`CLAUDE.md`](CLAUDE.md)** — Contributor and coding-agent quick reference
- **[`SECURITY.md`](SECURITY.md)** · **[`CONTRIBUTING.md`](CONTRIBUTING.md)** · **[`CHANGELOG.md`](CHANGELOG.md)**

---

## Upstream & License

Based on **[Kosha](https://github.com/kishor-desarda/Kosha)** by **Kishor Desarda (`kishor-desarda`)**.  
Licensed under [GNU AGPL-3.0-or-later](LICENSE) (core/web), Apache-2.0 (SDKs/add-ins), and CC BY 4.0 (packs/docs).
