# VEGAKosha — Production Deployment, Iteration Architecture & Hard Rules

> **Purpose:** Operational playbook and governance contract for engineers, operators, LLMs, and coding agents modifying, deploying, or maintaining **VEGAKosha** in production at `https://pdm.teamvega.space`.
>
> **Critical notice:** Read **Section 3 (Hard Rules)** and **Section 4 (`kosha` vs `VEGAKosha` Naming Conflicts Registry)** before making any change to paths, migrations, services, environment variables, or Windows client code.

---

## 1. Production Architecture Topology

### 1.1 Cloud Server & Reverse Proxy

```text
  Windows Engineering Clients (Browser / WebView2 Desktop / SolidWorks)
        │  HTTPS (443)                         ▲  HTTP/WS (127.0.0.1:47321)
        ▼                                      │  Local Sync Bridge + 1:1 C:\Kosha\
  GoDaddy DNS: pdm.teamvega.space (A record)
        │
        ▼
  Azure for Students VM — Ubuntu 24.04 LTS (India South Central)
  SKU: Standard_B2ats_v2 (2 vCPU, 1 GiB RAM + 2 GB swap, 32–64 GiB SSD)
  ┌──────────────────────────────────────────────────────────────────┐
  │  Caddy (ports 80/443, automatic TLS, streaming uploads)          │
  │      │  reverse_proxy 127.0.0.1:8080                             │
  │      ▼                                                           │
  │  systemd: kosha.service (user: kosha, MemoryMax=850M)            │
  │  uvicorn kosha.app:app --workers 1 --proxy-headers               │
  │                        --forwarded-allow-ips=127.0.0.1           │
  │      │                                                           │
  │      ├── Repo:   /opt/kosha/app/         (git checkout of main)  │
  │      ├── Venv:   /opt/kosha/venv/        (Python 3.12)           │
  │      ├── Env:    /etc/kosha/kosha.env    (secrets, never in git) │
  │      └── Hot SSD: /var/lib/kosha/                                │
  │            ├── kosha.db (+ -wal, -shm)                           │
  │            └── vault/                    (active SHA-256 blobs)  │
  └──────────────────────────────────────────────────────────────────┘
        │  rclone (scoped via root_folder_id to VEGAKosha-PDM/)
        ▼
  5 TB Google Drive (Cold Tier & Off-Box Backups)
    ├── gdrive:Encrypted-Backups     (2-hour WAL-safe sqlite3 .backup + restic)
    ├── gdrive:Cold-Blobs            (archived / superseded >30d blobs, hydrated on demand)
    └── gdrive:Team-Shared-Releases  (weekly readable Season Archive export)
```

### 1.2 Key Production Filesystem Paths (Actual Azure VM)
| Resource | Path on Azure VM | Notes |
| --- | --- | --- |
| **Git Repository** | **`/opt/kosha/app/`** | **NOT** `/opt/kosha` and **NOT** `/opt/vegakosha`. See Section 4. |
| **Python Virtualenv** | `/opt/kosha/venv/` | Python 3.12, installs `/opt/kosha/app/server/requirements.txt` |
| **Secrets / Environment** | `/etc/kosha/kosha.env` | Mode `0640 root:kosha`, never committed to GitHub |
| **Live SQLite Database** | `/var/lib/kosha/kosha.db` | WAL mode, backed up before every upgrade |
| **Hot Content Vault** | `/var/lib/kosha/vault/` | Active projects & recent previews |
| **Pre-upgrade Snapshots** | `/var/lib/kosha/pre-upgrade-*.db` | Last 5 snapshots retained by `update.sh` |
| **systemd Units** | `/etc/systemd/system/kosha.service`, `kosha-backup.service`, `kosha-backup.timer` | Templates live in `deploy/student-cloud/` |
| **Caddy Config** | `/etc/caddy/Caddyfile` | Template in `deploy/student-cloud/Caddyfile.example` |

### 1.3 Production Environment Variables (in `/etc/kosha/kosha.env`)
- `KOSHA_HTTPS=1` (enables `Secure` session cookies and HSTS)
- `KOSHA_PUBLIC_URL=https://pdm.teamvega.space` (used for OAuth2 callbacks, share links, and notification deep links)
- `KOSHA_DATA_DIR=/var/lib/kosha/vault`
- `KOSHA_DB_PATH=/var/lib/kosha/kosha.db`
- `KOSHA_SECRET=<random-long-secret>`
- `KOSHA_FORWARDED_ALLOW_IPS=127.0.0.1`
- `KOSHA_CLAMD_ENABLED=0` (required on 1 GiB RAM VMs — ClamAV alone needs >1 GiB)
- `KOSHA_COLD_REMOTE=gdrive:Cold-Blobs` & `KOSHA_COLD_AGE_DAYS=30` (optional cold tiering)
- `KOSHA_RCLONE_BIN=/usr/bin/rclone`

### 1.4 Client Topology
- Engineers access `https://pdm.teamvega.space` via the native **VEGAKosha Desktop** WebView2 app (`Kosha.Desktop.exe --surface=both --url=https://pdm.teamvega.space`) or any browser.
- `Kosha.Desktop.exe` runs the local HTTP/WebSocket sync bridge on `127.0.0.1:47321`, mirrors files 1:1 into `C:\Kosha\`, and shares DPAPI-encrypted auth settings with `Kosha.SolidWorks.dll` via `%APPDATA%\Kosha\settings.json`.

---

## 2. Iteration, Versioning & Automated Deployment Workflow

### 2.1 Why Commit → CI Gate → Automated Pull with Rollback (Not Manual SSH)
Server updates follow **continuous delivery from `main`** backed by automated rollback; Windows client binaries follow **tagged GitHub Releases (`vX.Y.Z`)**.

```text
  feature/fix branch  ──►  Pull Request  ──►  CI green  ──►  Merge to main
                                                                 │
                                                                 ▼
                                                .github/workflows/deploy-azure.yml
                                                 1. verify job (JS syntax + pytest + test_api.py)
                                                 2. deploy job (SSH -> sudo /opt/kosha/app/deploy/student-cloud/update.sh)
                                                 3. public smoke check (https://pdm.teamvega.space/api/health)
                                                                 │
                                           ┌─────────────────────┴─────────────────────┐
                                           ▼                                           ▼
                                  Health 200 within 15s                      Any step fails / timeout
                                  Upgrade complete!                          Automatic rollback():
                                                                              - stop kosha
                                                                              - git reset --hard PREV_SHA
                                                                              - restore pre-upgrade SQLite snap
                                                                              - start kosha & exit 1
```

### 2.2 Server Rollout (`update.sh` Contract)
[`deploy/student-cloud/update.sh`](../deploy/student-cloud/update.sh) guarantees:
1. Records `PREV_SHA` from `git -C /opt/kosha/app rev-parse HEAD`.
2. Creates a WAL-safe online snapshot via `sqlite3 "$DB_PATH" ".timeout 15000" ".backup '$SNAP'"` (keeps last 5).
3. Pulls `origin/main` with `--ff-only` (never creates merge commits on prod).
4. Updates Python dependencies inside `/opt/kosha/venv`.
5. Sets ownership `kosha:kosha` on `/opt/kosha/app` and restarts `kosha.service`.
6. Polls `http://127.0.0.1:8080/api/health` for up to **15 seconds**.
7. If any command or health check fails, `trap rollback ERR` resets Git to `PREV_SHA`, removes stale `-wal`/`-shm`, restores the pre-upgrade SQLite snapshot, restarts `kosha`, prints the last 30 lines of `journalctl -u kosha`, and exits `1`.

### 2.3 Database Migration Safety (Expand-and-Contract)
- Migrations run automatically at startup and are **irreversible without restoring a snapshot**.
- Always add new columns as nullable or with defaults; never drop or rename columns in the same release that removes their code references.
- Never edit a migration file that has already reached `main` / production.

### 2.4 Windows Client Releases (`Kosha.Desktop` + `Kosha.SolidWorks`)
Because web updates deploy independently from Windows executables:
- Keep server API endpoints and the `127.0.0.1:47321` local bridge contract **backward-compatible** across minor releases.
- Tag client releases as `vX.Y.Z` on GitHub Releases containing rebuilt `Release` artifacts (`Kosha.Desktop`, `Kosha.SolidWorks`, `install.ps1`).
- Engineers always launch with `--url=https://pdm.teamvega.space` (already configured by `--shortcut --surface=both --url=https://pdm.teamvega.space`).

### 2.5 One-Time Setup for Automated GitHub Actions Deploys
To activate the `deploy` job in [`.github/workflows/deploy-azure.yml`](../.github/workflows/deploy-azure.yml):
1. **Generate a dedicated deploy key** (no passphrase) and add the public key to the deploy user's `~/.ssh/authorized_keys` on Azure.
2. **Grant scoped passwordless sudo** on the Azure VM (`/etc/sudoers.d/kosha-deploy`, mode `0440`):
   ```sudoers
   <AZURE_USER> ALL=(root) NOPASSWD: /opt/kosha/app/deploy/student-cloud/update.sh
   ```
3. **Add 3 GitHub Repository Secrets** (*Settings → Secrets and variables → Actions*):
   - `AZURE_HOST` — Azure VM public IP or `pdm.teamvega.space`
   - `AZURE_USER` — Linux deploy username (e.g., `azureuser`)
   - `AZURE_SSH_KEY` — Private key matching `~/.ssh/authorized_keys`
   *(Until those 3 secrets exist, the `deploy` job skips cleanly after `verify` passes.)*

---

## 3. Hard Rules for LLMs, Agents & Engineers

Every human contributor, LLM assistant, and autonomous agent working on VEGAKosha **must** follow these rules:

1. **NEVER edit or delete an already-released migration** in `server/kosha/migrations/`. Always create a new timestamped file `m<YYYYMMDD>_<HHMM>_<area>_<what>.py`.
2. **NEVER drop, truncate, or destructively mutate user data.** Business records are soft-deleted; blob writes go through `store.put_*` (`fsync` + atomic move); DB writes use `db.tx()`.
3. **NEVER commit secrets, databases, vaults, or local env files.** Keep `*.db`, `*.db-wal`, `*.db-shm`, `*.env`, `rclone.conf`, `restic.pass`, `vault/`, `data/`, `*.pem`, and `*.key` out of git.
4. **NEVER modify `/var/lib/kosha` or `/etc/kosha/kosha.env` from git or deployment scripts** except taking backups/snapshots and restoring on explicit rollback.
5. **NEVER rename `kosha` runtime identifiers blindly** (see Section 4). Doing so will break production systemd units, Azure `/opt/kosha/app` paths, DPAPI token decryption, SolidWorks COM registration, and local `C:\Kosha\` CAD references.
6. **NEVER deploy directly to Azure without going through CI verification + `update.sh`.** Do not manually edit Python/JS files on `/opt/kosha/app/` on the VM (it causes git drift and breaks `--ff-only`).
7. **NEVER break CSP or the local sync bridge.** Keep `font-src 'self' data:` (for Carbon Web Components) and `connect-src 'self' http://127.0.0.1:47321 ws://127.0.0.1:47321` in `server/kosha/headers.py`, and never introduce `eval` / `new Function` in `web/js/`.
8. **NEVER add query strings (like `?v=...`) to `./core.js` imports** in `web/js/*.js` — browsers load separate module instances and break shared router/auth state.
9. **NEVER hardcode colour literals in `web/js/*.js`** or outside CSS custom property definitions (`--...`) in `web/app.css`. Use Carbon / CSS theme tokens so `g10` Light and `g90` Dark themes stay WCAG AA compliant.
10. **NEVER store metadata or `.kosha` folders inside `C:\Kosha\`.** The 1:1 mirror invariant (`C:\Kosha\` == Kosha Explorer) is non-negotiable; client state belongs in `%LOCALAPPDATA%\VEGAKosha\` and shared DPAPI settings in `%APPDATA%\Kosha\`.
11. **NEVER raise memory footprint above the 1 GiB Azure VM budget.** Keep `--workers 1`, `KOSHA_CLAMD_ENABLED=0`, and `MemoryMax=850M` in `kosha.service`. All external calls (AI, email, `rclone`, webhooks) must be queued/async with timeouts.
12. **Preserve SPDX license headers and upstream attribution.** Credit **[Kosha](https://github.com/kishor-desarda/Kosha)** by **Kishor Desarda (`kishor-desarda`)** and keep `LICENSE` / `LICENSES/` intact.
13. **Always verify before finishing:** Run `node scripts/check_js.mjs`, relevant `pytest` suites (and `test_api.py` for backend changes), and `dotnet test` when modifying `.NET` projects. Note: `server/kosha/pgsql.py` translates SQLite-style SQL for PostgreSQL compatibility — keep SQL portable through `db.*`.

---

## 4. `kosha` vs `VEGAKosha` Naming Conflicts Registry

> [!CAUTION]
> **DO NOT resolve or rename these conflicts automatically.** The production Azure VM, existing backups, SolidWorks assembly references, DPAPI-encrypted user tokens, and Windows Explorer integrations depend on the exact `kosha` identifiers listed below. A rename requires a dedicated, staged migration plan with explicit downtime and user-machine re-registration.

| # | Category | Current Value(s) | Where It Lives / Conflict | What Breaks If Renamed Blindly |
| --- | --- | --- | --- | --- |
| 1 | **Azure Git Repo Path** | **`/opt/kosha/app/`** | Azure VM uses `/opt/kosha/app/`; older templates/docs referenced `/opt/kosha` (and brand says `VEGAKosha`). `update.sh`, `kosha.service`, `kosha-backup.service`, and `deploy-azure.yml` are now aligned to `/opt/kosha/app/`. | `git pull`, systemd `WorkingDirectory`, backup timer, and GitHub Actions SSH deploy fail immediately. |
| 2 | **Azure Data & Config Paths** | `/var/lib/kosha`, `/etc/kosha/kosha.env`, `/opt/kosha/venv` | Linux filesystem uses lowercase `kosha` | Service loses access to database, vault blobs, secrets, and Python environment. |
| 3 | **Linux Service User** | `kosha:kosha` | `kosha.service`, `kosha-backup.service`, `update.sh` `chown` | Permission denied errors on DB/vault/repo; service fails to start. |
| 4 | **systemd Units** | `kosha.service`, `kosha-backup.service`, `kosha-backup.timer` | `/etc/systemd/system/` & `deploy/student-cloud/` | `systemctl restart kosha` in `update.sh` and backup timers stop matching live units. |
| 5 | **Database Filename** | `kosha.db` | `/var/lib/kosha/kosha.db`, `config.py`, `backup-gdrive.sh`, `update.sh` | App starts against an empty new database, appearing as total data loss. |
| 6 | **Environment Variables** | 28 `KOSHA_*` vars (e.g. `KOSHA_HTTPS`, `KOSHA_PUBLIC_URL`, `KOSHA_DATA_DIR`, `KOSHA_DB_PATH`, `KOSHA_SECRET`, `KOSHA_COLD_REMOTE`) | `server/kosha/config.py`, `/etc/kosha/kosha.env`, scripts, tests | Server ignores production config, drops HTTPS cookies/public URL, or uses wrong storage path. |
| 7 | **Python Packages** | `server/kosha`, `sdk/python/kosha_sdk` | `uvicorn kosha.app:app`, imports across server/tests/add-ins | Total import breakage across server, CLI tools, SDK, and all add-ins. |
| 8 | **DB Root Folder Name** | `"Kosha"` | Root virtual folder inside database & path builders | Existing folder trees and Desktop path mapping lose root anchor. |
| 9 | **Windows CAD Workspace** | `C:\Kosha` | Default mirror root on Windows PCs & Quick Access pin | SolidWorks/KiCad external assembly references break across all engineers' workstations. |
| 10 | **Windows User-Data Split** | `%APPDATA%\Kosha\settings.json` **vs** `%LOCALAPPDATA%\VEGAKosha\` | Roaming uses `Kosha`; Local WebView2/state cache uses `VEGAKosha` (old docs also mention `%LOCALAPPDATA%\Kosha`) | Desktop and SolidWorks stop sharing sign-in/settings; existing installs lose workspace state. |
| 11 | **DPAPI Entropy String** | `"Kosha.Client.Token.v1"` | `sdk/dotnet/` & `addins/desktop/` token encryption | Previously saved user sign-in tokens fail to decrypt on every Windows PC. |
| 12 | **.NET Assemblies** | `Kosha.Desktop.exe`, `Kosha.SolidWorks.dll`, `Kosha.Client`, `Kosha.CadCore` | `addins/desktop/`, `addins/solidworks/`, `sdk/dotnet/` | Shortcuts, `install.ps1`, Start Menu entries, and COM loader fail to locate binaries. |
| 13 | **SolidWorks COM Registration** | ProgId `Kosha.SolidWorks`, GUID `6B1E2C34-7D0A-4C55-9F3E-2B8A51C7D901` | `addins/solidworks/` & Windows Registry | SolidWorks unloads/orphans the add-in; duplicate ghost entries appear in Add-ins dialog. |
| 14 | **Windows Registry Keys** | `KoshaCheckIn`, `"Kosha Desktop"`, `HKCU\Software\Classes\*\shell\Kosha...` | `addins/desktop/` installer & Explorer shell verbs | Uninstall leaves orphan entries; Explorer right-click verbs break. |
| 15 | **Windows Mutexes** | `Local\Kosha.Desktop.Tray`, `Local\Kosha.Desktop.ShowStatus` | Single-instance guards in `Kosha.Desktop` | Multiple tray/bridge processes spawn and collide on port `127.0.0.1:47321`. |
| 16 | **HTTP Headers & Wire Tokens** | `X-Kosha-*`, `kosha.remap.v1` | Server/API/add-in wire contracts | Add-ins, API clients, and idempotency/remap calls silently drop metadata. |
| 17 | **Add-in Manifests & IDs** | `kosha-addin.yaml`, `org.kosha.*` | `addins/*/` & `server/kosha/addins.py` | Installed add-ins fail discovery/validation and stop loading. |
| 18 | **Web `localStorage` Keys** | `kosha.*` | `web/js/*.js` | Users lose saved theme, column layouts, filters, and local UI preferences. |
| 19 | **Web `CustomEvent` Names** | `kosha:*` | `web/js/*.js` cross-module event bus | Panels stop reacting to refreshes, bridge updates, and selection changes. |
| 20 | **Office Add-in Identifiers** | `Kosha.Word.Group`, manifest IDs | `web/office-addin/` | Sideloaded Word/Excel/PowerPoint task panes stop matching installed manifests. |
| 21 | **Docker & Artifact Names** | `kosha-data`, PG DB/user `kosha`, `Kosha_Season_*.zip`, `web/brand/kosha-*.png` | `docker-compose.yml`, `season_archive.py`, `web/brand/` | Existing Docker volumes detach; hardcoded image paths 404. |
| 22 | **GitHub Repo & Upstream Links** | Brand is `VEGAKosha`; local folder is `d:\Kosha`; upstream is `kishor-desarda/Kosha` | `README.md`, `docs/`, `CITATION.cff`, GitHub links | Links to upstream attribution, issues, or docs break if rewritten blindly. |
