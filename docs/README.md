# VEGAKosha Documentation

> Self-hosted PLM/PDM workbench for small engineering teams — AGPL-3.0-or-later (core/web), Apache-2.0 (SDKs/add-ins), CC BY 4.0 (packs/docs). See [`../README.md`](../README.md) for attribution.

## Core Reference (Start Here)

- [`../README.md`](../README.md): VEGAKosha overview, quick start (`demo`/`demo`), desktop build, deployment summary, and upstream attribution.
- [`../VEGAKosha_User_Manual.pdf`](../VEGAKosha_User_Manual.pdf): **printable 14-page User Manual PDF** covering transition from legacy drives, first-time setup, SolidWorks + KiCad workflows, releases, BOMs/ECOs, troubleshooting, and 1-page cheat sheet.
- [`FEATURES_AND_TECHNICAL_SPEC.md`](FEATURES_AND_TECHNICAL_SPEC.md): **complete technical specification** of every implemented feature, API route module (40), database migration (47), UI module (47), Desktop/SolidWorks bridge, and zero-AI workflow upgrade.
- [`DEPLOYMENT_ARCHITECTURE_AND_RULES.md`](DEPLOYMENT_ARCHITECTURE_AND_RULES.md): **production architecture** (`https://pdm.teamvega.space`, Azure `/opt/kosha/app/`, Caddy, Hot SSD + Cold 5 TB Google Drive), CI/CD rollback, hard rules for engineers/LLMs, and the 22-item `kosha` vs `VEGAKosha` naming-conflicts registry.

## Guides & Topic Docs

- [`user-guide.md`](user-guide.md): everyday workflows from adding files to release.
- [`admin-guide.md`](admin-guide.md): installation, first day, integrations, backups, upgrades, and releases.
- [`desktop.md`](desktop.md): VEGAKosha Desktop (`Kosha.Desktop.exe`), WebView2 container, `127.0.0.1:47321` local bridge, and 1:1 `C:\Kosha\` mirror.
- [`office-addin.md`](office-addin.md): task pane in Word, Excel, and PowerPoint.
- [`brand/`](brand/README.md): logo, icons, and brand palette.
- [`themes.md`](themes.md): Carbon `g10` Soft Light, `g90` Slate Dark, and high-contrast themes.
- [`directory-sign-in.md`](directory-sign-in.md): OAuth2 / OpenID Connect sign-in (Google, GitHub, Keycloak).
- [`changes.md`](changes.md): change requests, change orders, approval routes, and stand-ins.
- [`api-rules.md`](api-rules.md): API rules (errors, idempotency, versions, paging, limits).
- [`security.md`](security.md): two-step sign-in, alerts, audit chain, privacy, watermarks, share links, encrypted secrets.
- [`file-safety.md`](file-safety.md): resumable uploads, blocked executables, recycle bin, and clean-up.
- [`health-checks.md`](health-checks.md): integrity checks, cold-tiering health, nightly consistency checks, alerts.
- [`release-outputs.md`](release-outputs.md): stamped PDFs and release sheets generated at release.
- [`bom-views-and-cost.md`](bom-views-and-cost.md): released, in-work, as-of, and as-built BOMs, machines, cost roll-up.
- [`transmittals.md`](transmittals.md): vendor packages, transmittals, Pack and Go, engineering projects.
- [`language-and-locale.md`](language-and-locale.md): Hinglish search, INR formatting, screen languages, F1 help.
- [`shop-floor-and-learning.md`](shop-floor-and-learning.md): shop view, QR labels, first-login tour, Training Sandbox.
- [`workbench.md`](workbench.md): `Ctrl+K`, favourites, saved views, pinned pages, Undo, theme preferences.
- [`programs-and-events.md`](programs-and-events.md): API keys, webhooks, and live Server-Sent Events.
- [`ai.md`](ai.md): optional AI assistance (classification, change-log drafts, Ask VEGAKosha).
- [`file-previews.md`](file-previews.md): previews for DXF, STL, STEP, KiCad, Office, archives, tables, and video.
- [`roadmap.md`](roadmap.md): steps beyond 1.0 and their state.
- [`adr/`](adr/): architecture decision records.

## Project Meta

- [`../CLAUDE.md`](../CLAUDE.md): concise contributor and coding-agent guide.
- [`../llms.txt`](../llms.txt): machine-readable project guide for AI assistants.
- [`../CHANGELOG.md`](../CHANGELOG.md): release history.
- [`../CONTRIBUTING.md`](../CONTRIBUTING.md): contribution guidelines.
- [`../sdk/python/README.md`](../sdk/python/README.md): Python server add-in SDK.
- [`../addins/`](../addins/): official add-ins and READMEs.
