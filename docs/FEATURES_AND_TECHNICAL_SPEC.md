# VEGAKosha — Complete Features & Technical Specification

> **Attribution:** VEGAKosha is forked from and built upon **[Kosha](https://github.com/kishor-desarda/Kosha)** by **Kishor Desarda (`kishor-desarda`)**, licensed under **GNU AGPL-3.0-or-later** (core server and web client), **Apache-2.0** (SDKs and add-ins), and **CC BY 4.0** (packs and documentation).
>
> **Snapshot date:** 2026-12-22 · **Production URL:** `https://pdm.teamvega.space` · **Repo layout:** `d:\Kosha` (Windows dev) / `/opt/kosha/app/` (Azure VM)
>
> *For deployment topology, iteration workflow, hard engineering rules, and the `kosha` vs `VEGAKosha` naming-conflicts registry, see [`DEPLOYMENT_ARCHITECTURE_AND_RULES.md`](DEPLOYMENT_ARCHITECTURE_AND_RULES.md).*

---

## 1. System Overview & Technology Stack

VEGAKosha is a self-hosted Product Lifecycle Management (PLM) and Product Data Management (PDM) platform tailored for student/small engineering teams (demo workspace models an FSAE team across `/Chassis`, `/Suspension`, `/Powertrain`, `/Avionics-PCB`, and `/Aero`).

| Layer | Technology | Notes |
| --- | --- | --- |
| **HTTP / ASGI Server** | Python 3.10+ (3.12 prod, 3.13 dev), Starlette, Uvicorn | Single worker (`--workers 1`) for 1 GiB RAM VMs; `--proxy-headers --forwarded-allow-ips=127.0.0.1` |
| **Database** | SQLite 3 (WAL mode) default; optional PostgreSQL | SQL written in SQLite syntax via `db.py`; `pgsql.py` translates for `KOSHA_DATABASE_URL` |
| **Blob Storage** | Content-addressed SHA-256 vault (`store.py`) | Atomic temp-write + `fsync` + rename; optional cold Google Drive tiering via `replicas.py` + `rclone` |
| **Web Client** | Zero-bundler ES Modules (`web/js/*.js`, 47 modules) | No Node build step required; `h()` helper from `core.js`; strict CSP (`font-src 'self' data:`, no `eval`) |
| **UI Component System** | Vendored IBM Carbon Web Components v2 (`web/vendor/carbon/`) | Offline-capable; Soft Light (`g10`) default & Slate Dark (`g90`) theme zones |
| **Data Grids** | Vendored AG Grid Community (`web/vendor/ag-grid/`) | Compact `Balham` theme customized with uniform `36px` rows (`48px` for 2-line Inputs), no zebra striping |
| **Typography** | Vendored `Inter` (UI) & `JetBrains Mono` (stamps/IDs) + `IBM Plex` fallback | Tabular numerals (`font-variant-numeric: tabular-nums`) on numbers, dates, and revisions |
| **Brand Palette** | VEGAKosha Deep Purple-Pink (`#6D137B` → `#9B1D77` → `#E12D89`) | Applied across brand SVGs/PNGs, SolidWorks ribbon/taskpane, and Carbon accents |
| **Windows Desktop Shell** | .NET 8 WinForms + WebView2 (`Kosha.Desktop.exe`) | Native taskbar/tray host, `127.0.0.1:47321` HTTP/WebSocket local sync bridge, 1:1 `C:\Kosha\` mirror |
| **SolidWorks Add-in** | .NET Framework COM Add-in (`Kosha.SolidWorks.dll`) | High-DPI `CreateTaskpaneView3` panel, `VEGAKosha` CommandManager ribbon, `ReplaceReferencedDocument` |
| **API Docs** | Auto-generated OpenAPI (`apidoc.py`) | Served live at `/api/docs` and `/api/openapi.json` |

---

## 2. Authentication, Sessions, Coupled Sign-In & Administration

### 2.1 Authentication Mechanisms
- **Local accounts (`signin.py`, `security.py`):** Password hashing, failed sign-in tracking and account lockout/throttling (`m20261013_1610_security_sign_in_failures.py`).
- **Session management (`sessions.py`):** Server-side sessions stored in SQLite/PG (`m20261013_1600_security_sessions.py`). Cookies set `Secure` when `KOSHA_HTTPS=1`; configurable TTL via `KOSHA_TOKEN_HOURS`.
- **Two-Step Verification / TOTP (`twostep.py`):** Optional MFA enrollment, verification, and recovery codes (`m20261014_0000_security_two_step_audit_chain.py`).
- **OAuth2 / OpenID Connect (`directory.py`, `addins/oidc`, `addins/oauth_google`, `addins/oauth_github`):** External SSO providers using `KOSHA_PUBLIC_URL` for callback URLs; directory groups map to VEGAKosha roles. Local `admin` always remains usable as break-glass access.
- **Invite Tokens (`invites.py`):** One-time onboarding invites (`m20261206_0700_invite_tokens.py`).
- **Program API Keys (`apikeys.py`):** Scoped bearer keys for scripts and CI/automation integrations.

### 2.2 Coupled Web ↔ Desktop ↔ SolidWorks Single Sign-In
- Signing into the VEGAKosha web UI (inside WebView2 or a browser) shares session state with the local desktop bridge (`http://127.0.0.1:47321/auth/session`).
- `Kosha.Desktop` persists server URL, workspace root (`C:\Kosha`), and the DPAPI-protected bearer token (entropy `"Kosha.Client.Token.v1"`) in **`%APPDATA%\Kosha\settings.json`**.
- `Kosha.SolidWorks` reads that exact same `%APPDATA%\Kosha\settings.json` file, so **one sign-in powers Web, Desktop Tray/Bridge, and the SolidWorks Task Pane simultaneously**.
- Bridge CORS allows `https://pdm.teamvega.space` (plus `localhost`/`127.0.0.1`) and responds with `Access-Control-Allow-Private-Network: true` for Chrome/Edge Private Network Access compliance.

### 2.3 Demo Roster & Admin Bootstrap
- When initialized with `--demo`, demo accounts use simple credentials for evaluation (`demo` / `demo`, plus the FSAE student engineering roster: `maya` [engineer, Freshman], `rohan` [engineer, Subsystem Lead `/Avionics-PCB`], `elena` [approver, Subsystem Lead `/Chassis` & `/Powertrain`], `alex` [approver, Chief Engineer], `sam` [viewer], and `machinist` [viewer + `machinist` flag restricted to released & spares]).
- The `admin` account password is generated and printed on first database creation, or explicitly set via `KOSHA_ADMIN_PASSWORD`.

### 2.4 Role-Based Access Control (RBAC) & Scoped Leads
- **Core roles:** `viewer`, `engineer`, `approver`, `admin`.
- **Fine-grained access rules (`access.py`):** Folder/object permissions, `machinist` read-only released/spares scope, and **`subsystem_members`** (`m20261206_0900_subsystem_members.py`) scoping Subsystem Leads' approvals, Home dashboards, and Librarian hygiene queues to their own subsystems.

---

## 3. Complete Backend Architecture

### 3.1 API Route Modules (`server/kosha/api/`, 40 route modules + `__init__.py`)
Every module in `server/kosha/api/` is auto-imported by `api/__init__.py`.

| Domain | Modules | Capabilities |
| --- | --- | --- |
| **Core & Files** | `core.py`, `files.py`, `filesafety.py`, `copydesign.py`, `datacards.py` | Auth/users/folders/settings, file upload/check-out/check-in/lock/unlock/rename/move/delete/download, resumable uploads & recycle bin purge, Copy-Tree / Copy Design (atomic reference remapping), customizable Data Cards |
| **CAD / ECAD / BOM** | `eng.py`, `bomviews.py`, `itemmaster.py`, `library.py`, `numbering.py` | Engineering BOMs, revision comparison, Excel/CSV/JLCPCB/McMaster/DigiKey exports, machines/as-built/as-of views & cost roll-ups, Item Master, Standard Parts Library (ISO fasteners/bearings), Auto-Numbering preview/allocate/voided numbers |
| **Lifecycle & Governance** | `change_requests.py`, `deviations.py`, `pins.py`, `access.py`, `sandboxes.py` | ECRs & ECOs with approval routes and stand-ins, temporary Deviations with batch/date limits and approvals, spatial Review Pins on files/drawings, RBAC & subsystem memberships, isolated user Sandboxes (optional sync under `C:\Kosha\_Sandboxes\`) |
| **Inputs & Projects** | `inputs.py`, `projects.py`, `transmittals.py`, `archive.py`, `publish.py`, `outputs.py` | Reference Inputs (requirements, benchmarks, links, notes, tags, restricted items), Engineering Projects, vendor Transmittals & Pack-and-Go, Season Archive ZIP export, background fabrication Publish Jobs (Gerber/BOM/PDF/STEP), stamped release PDFs & watermarks |
| **Hygiene, AI & Search** | `librarian.py`, `ai.py`, `diffs.py`, `discussions.py`, `workbench.py` | Idle read-only Librarian suggestions (`GET /api/librarian/suggestions`, `POST /api/librarian/scan`, `/apply`, `/dismiss`), optional OpenAI-compatible AI engine (diff summaries, Ask VEGAKosha), visual/semantic diffs, threaded file/ECO discussions, `Ctrl+K` global search/favourites/saved views/undo |
| **Shop, Sharing & Locale** | `shop.py`, `shares.py`, `practice.py`, `locales.py` | Shop-floor read-only view & QR labels, expiring share links with watermarks, Training Sandbox practice workspace, Hinglish/locale/INR formatting |
| **Notifications & Events** | `notifications.py`, `notify.py`, `programs.py` | In-app notifications & bell popover, external outbox (Email/Teams/Slack/Telegram/Discord), webhooks, API keys, Server-Sent Events (`/api/events/stream`) |
| **Platform & Ops** | `admin` (via `core.py`), `addins.py`, `apidocs.py`, `diagnostics.py`, `directory.py`, `health.py`, `packs.py`, `security.py` | Add-in registry/permissions/circuit-breaker, OpenAPI docs, `Admin > Health` diagnostics (incl. cold GDrive backup/tiering status), OIDC/OAuth2 SSO, `/api/health`, industry packs, TOTP/sessions/audit-chain/privacy exports |

### 3.2 Core Server Modules (`server/kosha/`, 78 Python files)
Representative domain engines powering the API:
- **Storage & durability:** `store.py`, `vault.py`, `replicas.py`, `backup.py`, `restore.py`, `db.py`, `dbcopy.py`, `pgsql.py`, `resumable.py`, `uploads.py`, `scan.py` (optional ClamAV).
- **Engineering & PDM:** `lifecycle.py`, `release_rules.py`, `references.py`, `boms.py`, `bomviews.py`, `machines.py`, `procurement.py`, `itemmaster.py`, `library.py`, `numbering.py`, `naming.py`, `librarian.py`, `copydesign.py`, `datacards.py`, `previews.py`, `outputs.py`, `publish.py`, `season_archive.py`, `sandboxes.py`, `transmittals.py`, `qr.py`, `watermark.py`.
- **Workflow & collaboration:** `changes.py`, `change_requests.py`, `approval.py`, `deviations.py`, `discussions.py`, `inputs.py`, `pins.py`, `projects.py`, `practice.py`, `shop.py`, `workbench.py`, `searchwords.py`.
- **Security & identity:** `security.py`, `sessions.py`, `signin.py`, `invites.py`, `directory.py`, `twostep.py`, `access.py`, `apikeys.py`, `apisafety.py`, `auditchain.py`, `headers.py`, `privacy.py`, `shares.py`.
- **Notifications, events & extensibility:** `events.py`, `notifications.py`, `notify_events.py`, `notify_outbox.py`, `mailer.py`, `addins.py`, `packs.py`, `ai.py`, `ai_jobs.py`.
- **Bootstrap & runtime:** `config.py`, `app.py`, `__main__.py`, `seed.py`, `web.py`, `health.py`, `export.py`, `filesafety.py`, `locales.py`, `apidoc.py`.

### 3.3 Database Migrations (`server/kosha/migrations/`, 47 versioned migrations)
Migrations are **strictly append-only** (`m<YYYYMMDD>_<HHMM>_<area>_<what>.py`).

1. **Core & Packs (2026-10-13):** `core_baseline`, `packs_tables`
2. **Quality, Diffs & Copy Design:** `quality_notifications`, `quality_discussions`, `quality_deviations`, `quality_notification_keys`, `diff_changelogs`, `diff_copy_design`
3. **Inputs, Projects & Library:** `inputs_projects`, `inputs_library`, `inputs_index`
4. **Notifications & Security Foundation:** `erp_notify_outbox`, `security_sessions`, `security_sign_in_failures`, `ai_suggestions`, `signin_directory`, `users_theme`
5. **PLM Governance & Safety:** `numbering_voided`, `items_master`, `access_rules`, `lifecycle_rules`, `change_requests`, `api_safety`, `programs_events`, `file_safety`
6. **Audit, Health, Outputs & Views (2026-10-14):** `security_two_step_audit_chain`, `share_links`, `health_checks`, `release_outputs`, `bom_views_machine_builds`, `projects_transmittals`, `workbench`, `ai_engine`, `storage_copies`
7. **FSAE / Engineering PDM Upgrades (2026-12-05 to 2026-12-06):** `workflow_modes`, `locks_and_cache`, `immutable_uuids`, `file_references`, `ecad_and_bom_refdes`, `publish_jobs`, `procurement`, `review_pins`, `sandboxes`, `invite_tokens`, `data_cards`, `subsystem_members`
8. **Zero-AI Workflow Upgrades (2026-12-21):** `m20261221_1000_numbering_naming_librarian.py` (subsystem numbering prefix mappings, canonical naming nouns, `librarian_suggestions` table)

---

## 4. Frontend Architecture (`web/`)

### 4.1 Zero-Bundler ES Modules (`web/js/`, 47 modules)
All UI code runs natively in modern browsers with zero build step and zero `eval`:
- **Core shell & infrastructure:** `core.js` (`h()` DOM helper, API client, router), `main.js`, `grid.js` (AG Grid Balham wrapper with uniform `36px`/`48px` rows), `theme.js`, `theme-boot.js`, `locale.js`, `sha256.js` (resumable upload hashing), `bridge.js` (HTTP + WebSocket client for `127.0.0.1:47321`), `help.js`, `tour.js`, `workbench.js` (`Ctrl+K` omnibox).
- **Primary workspace views:** `home.js`, `explorer.js`, `inputs.js`, `bom.js`, `bomviews.js`, `changes.js`, `ecr.js`, `deviations.js`, `library.js`, `itemmaster.js`, `admin.js`, `admin_ops.js` (incl. `Vault Hygiene` / Librarian queue).
- **Feature panels & viewers:** `viewer.js` (DXF measure/overlay, 3D STL, STEP summary, PDF, images), `ecad_viewer.js` (KiCad PCB/schematic preview), `diffview.js`, `discussions.js`, `docpage.js`, `pins.js`, `copydesign.js`, `sandboxes.js`, `recyclebin.js`, `transmittals.js`, `shop.js`, `share.js`.
- **Workflow & administration modules:** `naming.js` (IntelliSense autocomplete & clash guard), `numbering.js`, `access.js`, `addins.js`, `ai.js`, `directory.js`, `notifications.js`, `notify.js`, `packs.js`, `programs.js`, `signin.js`, `twostep.js`.

### 4.2 Vendored Offline Assets (`web/vendor/`)
- **IBM Carbon Web Components v2:** `button`, `notification`, `overflow-menu`, `tabs`, `tag`, `tile`, `ui-shell`, `themes.css` (`.cds-theme-zone-g10` Soft Light default & `.cds-theme-zone-g90` Slate Dark).
- **AG Grid Community:** `ag-grid-community.min.js`, `ag-grid.css`, `ag-theme-balham.css`.
- **Fonts:** `Inter` (400/500/600), `JetBrains Mono` (400/500), `IBM Plex Sans` (400/500/600), `IBM Plex Mono` (400/500) — all local `.woff2` files so offline lab servers work without CDN access.

### 4.3 Security Headers (`server/kosha/headers.py`)
- `APP_CSP`: `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self' http://127.0.0.1:47321 ws://127.0.0.1:47321; frame-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`
- `API_CSP`: `default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'` plus `Cache-Control: no-store`.
- `OFFICE_CSP`: Permits `https://appsforoffice.microsoft.com` and Office Online `frame-ancestors` for `/static/office-addin/` only.
- `Strict-Transport-Security` enabled automatically when `KOSHA_HTTPS=1`.

### 4.4 Key UI Design Conventions
- Flat `0px`-radius structural panes separated by `1px` Carbon border tokens (zero drop shadows on static panes, zero rounded card-soup).
- Uniform row background (zebra striping disabled) with subtle horizontal dividers and hover/selected row tracking.
- Monochrome-first restraint: muted status glyphs/dots and crisp boxed revision stamps (`REV B` in `JetBrains Mono`), highlighted file extensions, icon-based Home counters without text clutter, no em-dash (`—`) placeholders, WCAG AA contrast across both `g10` Light and `g90` Dark themes.
- Explorer Folder Governance Bar prominently surfaces **Controlled** vs **Fast-Track** workflow mode and Subsystem Lead avatar chips.

---

## 5. File Lifecycle, 1:1 Mirror Continuity & Zero-AI Workflow Upgrades

### 5.1 File Lifecycle & Revision Control
- **States:** `In work` → `Prototyping` → `In review` → `Released` → `Obsolete`.
- **Revisions:** ASME Y14.35 sequence (`A, B, C...` skipping `I, O, Q, S, X, Z`). Versions increment on every check-in inside a revision.
- **Immutable UUIDs:** Files link to part master `items` and `file_references` by immutable UUID (`m20261205_1200_immutable_uuids.py`), allowing draft CAD names in `In work` without losing identity.
- **Folder Workflow Modes:**
  - **Fast-Track:** Rapid prototyping (engineers can self-release prototypes).
  - **Controlled:** Freeze governance requiring Subsystem Lead / Approver sign-off before release.
- **Locking & Check-Out:** Captures `locked_by`, `locked_at`, `lock_reason`, and `machine_name`. Force-unlock notifies the previous lock owner.

### 5.2 Strict 1:1 Mirror Continuity (`C:\Kosha\` == Kosha Explorer)
- **One canonical shared tree:** `C:\Kosha\<Subsystem>\...` mirrors Kosha Explorer 1:1. Zero hidden `.kosha` directory inside `C:\Kosha\`.
- **Local state isolation:** `WorkspaceStateStore` (`state.json` / WebView2 profile) resides in `%LOCALAPPDATA%\VEGAKosha\`, while shared auth/workspace settings reside in `%APPDATA%\Kosha\settings.json`.
- **Server → Disk reconciliation (`MirrorReconciler`):** Subscribes continuously to `/api/events/stream` (`folder.created/renamed/moved/deleted`, `file.checked_in/renamed/moved/deleted`, `copy_tree.completed`).
  - Protects unsaved local work (never silently deletes locally modified files — creates conflict/backup copies).
  - Manages Windows `ReadOnly` attribute: synced unlocked files = `ReadOnly`; checked-out files = writable; check-in re-applies `ReadOnly`.
- **Disk → UI live detection (`WorkspaceWatcher` + `TempFileFilter`):** Debounced `FileSystemWatcher` pushes events over `ws://127.0.0.1:47321/workspace/events` (`<1s` latency), ignoring CAD/ECAD lock/temp noise (`~$*.sld*`, `*.tmp`, `swxJRNL.*`, `~*.lck`, `*.kicad_*-bak`, `*-backups/**`, `fp-info-cache`, `Thumbs.db`, `.DS_Store`).
- **In-app creation & launching:**
  - `+ New Design`: Calls `POST http://127.0.0.1:47321/workspace/create-from-template` to copy team templates (`.sldprt`, `.sldasm`, `.slddrw`, `.kicad_pro`, `.docx`, `.xlsx`) directly into `C:\Kosha\<CurrentFolder>\` and launch the design app immediately.
  - `Open in App`: Pulls latest if stale and opens directly in SolidWorks/KiCad/Office (browser viewer remains on Spacebar).
  - Dependency-ordered Push: Uploads `Local Only` / `Modified Locally` children (parts/schematics) before parents (assemblies/PCBs) and warns on un-uploaded child references.
  - Optional Sandbox sync under `C:\Kosha\_Sandboxes\<SandboxName>\`.

### 5.3 Zero-Typing Auto Part Numbering (`numbering.py`)
- Subsystem-to-prefix mapping (configurable in `Admin > Numbering`, e.g., `Chassis → CHS`, `Suspension → SUS`, `Avionics-PCB → AVN`, `Powertrain → PWR`, `Aero → AER`).
- `+ New Design` and `Submit for Review / Promote` modals auto-preview next sequential PN via `POST /api/numbering/preview` and allocate atomically on save/submit via `POST /api/numbering/allocate`.
- Supports part-class series blocks (`Assembly`/`Part`/`PCB`/`Schematic`).
- **Shared Base PN Rule:** 1-click **"Use Linked Part's PN"** lets `.slddrw` share its parent `.sldprt`/`.sldasm` PN and `.kicad_pcb` share its `.kicad_sch` PN.

### 5.4 IntelliSense Part-Naming Autocomplete & Clash Guard (`naming.py`, `web/js/naming.js`)
- Endpoint: `GET /api/naming/suggest?folder_id=...&q=...`
- Returns canonical subsystem **Nouns** (configurable + mined from valid existing parts), standard **Modifiers / Symmetry Tokens** (`Front`, `Rear`, `LH`, `RH`, `Upper`, `Lower`, `Inner`, `Outer`, `Master`, `Assembly`), and live normalized **near-duplicate matches** across `documents` and `items`.
- Warns/blocks banned version-junk suffixes (`_v1`, `_v2`, `_final`, `_new`, `_copy`, `Copy of`) because VEGAKosha tracks versions and revisions automatically.

### 5.5 Deterministic Idle Read-Only Librarian Advisor (`librarian.py`, `api/librarian.py`)
- Zero LLM/ML calls; 100% deterministic, read-only scanning.
- **Safe idle scheduling:** Tracks `last_user_activity_at` and runs automatically only after `>= 15 minutes` idle with no active upload/publish jobs (or manually via **Run Vault Scan Now**). Immediately yields if any user request arrives mid-scan.
- **Six detection rules (`librarian_suggestions` table):**
  1. Exact binary duplicates (`sha256` match across files/folders)
  2. Normalized name clashes (e.g., `bellcrank_bracket` vs `Bellcrank Bracket`)
  3. Filename hygiene / missing PN or banned suffixes (`_v2`, `_final`, `_copy`)
  4. Subsystem prefix mismatch (e.g., `CHS-` part placed in `/Suspension`)
  5. Standard-library match (custom fastener/bearing matching `#/library`)
  6. Orphaned/unlinked files (`.slddrw`/`.kicad_pcb` missing parent `file_references`, `In work` orphaned >30d, stale check-outs >72h)
- **Review & atomic apply (`Admin / Subsystem Lead → Vault Hygiene`):** Scoped to Admins and Subsystem Leads with exact `Before → After` preview. **Approve & Apply** executes via `file_uuid` + Desktop + SolidWorks `ReplaceReferencedDocument` pipeline, records the hash-chained audit entry, and notifies the owner.

---

## 6. Desktop, CAD, Office & Add-In Ecosystem

| Component | Path | Status & Details |
| --- | --- | --- |
| **VEGAKosha Desktop** | `addins/desktop/` | .NET 8 WinForms + WebView2 container (`Kosha.Desktop.exe`). Flags: `--surface=taskbar\|tray\|both`, `--url=<origin>`, `--shortcut`. DPI-aware 16:10 min window (`1120×700`). Hosts local bridge on `127.0.0.1:47321`. 23 passing unit tests (`Kosha.Desktop.Core.Tests`). |
| **SolidWorks COM Add-in** | `addins/solidworks/` | `Kosha.SolidWorks.dll` (`ProgId: Kosha.SolidWorks`, `GUID: 6B1E2C34-7D0A-4C55-9F3E-2B8A51C7D901`). High-DPI `CreateTaskpaneView3` icons, `VEGAKosha` CommandManager ribbon tab, DPI-exact Task Pane opening deep links inside the Desktop app, `Marshal.FinalReleaseComObject` clean shutdown (zero lingering `SLDWORKS.exe`). |
| **Shared .NET CAD Core** | `sdk/dotnet/` | `Kosha.Client` + `Kosha.CadCore` (`netstandard2.0`). 19 passing unit tests (`Kosha.CadCore.Tests`). |
| **Python Add-in SDK** | `sdk/python/kosha_sdk` | Apache-2.0 manifest loader, base classes, safe HTTP wrapper, conformance test suite. |
| **Active Add-ins** | `addins/` | `build-agent` (2 files), `cad-bridges` (4), `discord` (5), `oauth_github` (4), `oauth_google` (4), `oidc` (7), `openai-compatible` (6), `slack` (6), `teams` (6), `telegram` (6). |
| **Office Task Pane** | `web/office-addin/` | Word/Excel/PowerPoint add-in served at `/static/office-addin/`. |
| **Stale Empty Legacy Dirs** | `addins/{dolibarr,erpnext,file-exchange,ldap,odoo}` | 0 source files (only leftover `__pycache__`/`.pyc`). ERP/LDAP integrations were removed; directories can be pruned cleanly later. |

---

## 7. Storage Durability, Cold Google Drive Tiering & Auditability

- **Content-addressed hot vault (`store.py`):** Objects stored by SHA-256 hash using write-temp → `fsync` → atomic rename. Integrity scrubbers detect bit-rot (`health.py`).
- **Cold Google Drive Blob Tiering (`replicas.py`):** Optional `KOSHA_COLD_REMOTE=gdrive:Cold-Blobs` offloads blobs from archived projects or superseded revisions older than `KOSHA_COLD_AGE_DAYS` (default `30`). Verifies off-box copy exists before local eviction and verifies SHA-256 on transparent on-demand hydration. Status surfaces in `Admin > Health`.
- **Backups (`backup.py`, `restore.py`, `deploy/student-cloud/backup-gdrive.sh`):** WAL-safe `sqlite3 .backup` + integrity check + `restic` encrypted backups to `gdrive:Encrypted-Backups` every 2 hours + weekly readable Season Archive sync to `gdrive:Team-Shared-Releases`.
- **Tamper-evident audit chain (`auditchain.py`):** Append-only SHA-256 hash-chained audit log capturing actor, IP (via `--proxy-headers`), action, target, and timestamp.

---

## 8. Verification & Test Suite Commands

```powershell
# Web client JS syntax check (47 ES modules + Office pane)
cd d:\Kosha; node scripts/check_js.mjs

# Resumable upload SHA-256 helper check
cd d:\Kosha; node scripts/test_sha256.mjs

# Focused server pytest suites (Windows dev uses py -3.13)
cd d:\Kosha\server; py -3.13 -m pytest -q tests/test_production_readiness.py tests/test_workflow_upgrades.py tests/test_mirror_continuity.py

# End-to-end API workflow tests
cd d:\Kosha\server; py -3.13 tests/test_api.py

# .NET Core unit tests
dotnet test d:\Kosha\sdk\dotnet\Kosha.CadCore.Tests
dotnet test d:\Kosha\addins\desktop\Kosha.Desktop.Core.Tests
```
