#import "_template.typ": *

#show: engineering-doc.with(
  doc-id: "VK-REF-001",
  title: "VEGAKosha Engineering Reference Manual",
  rev: "Rev 1.0",
)

#cover-banner(
  "VK-REF-001",
  "VEGAKosha Engineering Reference Manual",
  "Complete operational specification for VEGAKosha PLM/PDM, Desktop 1:1 Mirror, SolidWorks & KiCad workflows, governance gates, BOMs, and administration.",
  rev: "Rev 1.0",
  date-str: "2026-12-24",
  scope: "Engineers, Subsystem Leads, Approvers, Shop Floor, Administrators",
)

= 1. System Architecture & 1:1 Mirror Invariant

VEGAKosha combines a centralized web server (`https://pdm.teamvega.space`, SQLite WAL + content-addressed blob vault) with *VEGAKosha Desktop* (`.NET 8` WinForms + WebView2 container + localhost bridge `127.0.0.1:47321`).

== 1.1 Local Workspace Continuity (`C:\Kosha\`)
- *Single Canonical Tree*: Every folder and file inside `C:\Kosha\` mirrors the VEGAKosha Explorer tree 1:1. No `.kosha` metadata folders are ever written inside `C:\Kosha\`; sync state (`state.db`) and WebView2 cache live under `%LOCALAPPDATA%\VEGAKosha\`, and DPAPI-protected credentials live in `%APPDATA%\Kosha\settings.json`.
- *Server-to-Disk Reconciliation*: `MirrorReconciler` subscribes continuously to `/api/events/stream` (SSE). Folder creates, renames, moves, check-ins, and deletions propagate to `C:\Kosha\` in under 1 second. Unsaved local edits are never deleted; if a server deletion conflicts with local edits, the local copy is preserved.
- *Cross-Project Reference Closure*: When an assembly or drawing references a child file in another project or `/Common-Library`, `/api/workspace/manifest` automatically includes the referenced child as `ReadOnly` at its canonical `C:\Kosha\...` path so SolidWorks opens without broken links.
- *ReadOnly Lock Enforcement*: Unlocked synced files carry the Windows `ReadOnly` attribute. Check-out clears `ReadOnly`; check-in or undo-checkout re-applies `ReadOnly`.

== 1.2 SolidWorks Add-In & Native App Continuity

#block(
  width: 100%,
  breakable: false,
  stroke: 0.6pt + line-strong,
  fill: surface-subtle,
  inset: 10pt,
  above: 6pt,
  below: 8pt,
  [
    #text(font: "IBM Plex Mono", size: 8pt, weight: "semibold", fill: accent-steel, "ARCHITECTURE — WORKSTATION CONTINUITY LOOP")
    #v(6pt)
    #grid(
      columns: (1fr, 22pt, 1fr, 22pt, 1fr),
      align: center + horizon,
      box(width: 100%, fill: white, stroke: 0.6pt + line-strong, inset: 7pt, [
        #text(weight: "bold", size: 8.5pt, "SolidWorks / KiCad / Office") \
        #text(size: 7.8pt, fill: ink-muted, "Opens & saves directly in C:\\Kosha\\") \
        #text(size: 7.5pt, fill: accent-steel, "Optional SW Task Pane & Ribbon")
      ]),
      text(font: "IBM Plex Mono", size: 11pt, weight: "bold", fill: accent-steel, "<->"),
      box(width: 100%, fill: white, stroke: 0.6pt + accent-steel, inset: 7pt, [
        #text(weight: "bold", size: 8.5pt, "VEGAKosha Desktop") \
        #text(size: 7.8pt, fill: ink-muted, "127.0.0.1:47321 HTTP + WS") \
        #text(size: 7.5pt, fill: ink-secondary, "FileSystemWatcher + ReadOnly")
      ]),
      text(font: "IBM Plex Mono", size: 11pt, weight: "bold", fill: accent-steel, "<->"),
      box(width: 100%, fill: white, stroke: 0.6pt + line-strong, inset: 7pt, [
        #text(weight: "bold", size: 8.5pt, "VEGAKosha Server") \
        #text(size: 7.8pt, fill: ink-muted, "pdm.teamvega.space (HTTPS)") \
        #text(size: 7.5pt, fill: ink-secondary, "SSE Stream + Vault + Audit Chain")
      ]),
    )
  ]
)

`VEGAKosha Desktop` is mandatory for native CAD/ECAD editing; the `SolidWorks COM Add-in` (`.NET Framework 4.8 x64`) is an optional convenience providing a *VEGAKosha* Task Pane and CommandManager tab (`Check Out`, `Check In`, `Get Latest`, `Sync C:\Kosha`, `Open VEGAKosha`) that deep-links directly into the desktop app via `/app/navigate`.

#pagebreak()

= 2. File-Extension & Sync Behavior Specification

#spec-table(
  ("Extension", "Domain", "Mirror & Lock Behavior", "Auto-Preview / Derived Publish"),
  (
    ([`.sldprt`], "SolidWorks Part", "ReadOnly until checked out; references tracked on check-in.", "Mesh / thumbnail preview; STEP via Windows build agent."),
    ([`.sldasm`], "SolidWorks Assembly", "Dependency-ordered push (children first); cross-project refs pulled ReadOnly.", [Assembly reference tree (`Contains / Where Used`); eBOM generation.]),
    ([`.slddrw`], "SolidWorks Drawing", "Supports shared base PN with parent Part/Assembly.", [Stamped PDF output on Release (`Uncontrolled When Printed`).]),
    ([`.step` / `.stp`], "Neutral 3D CAD", "ReadOnly synced; native open or browser 3D viewer.", "Interactive 3D browser viewer + spatial review pins."),
    ([`.dxf`], "2D Fabrication", "ReadOnly synced; flat pattern / laser / waterjet source.", "Interactive 2D SVG browser viewer + visual diff overlay."),
    ([`.kicad_sch`], "KiCad Schematic", "ReadOnly synced; parsed for component BOM & sub-sheets.", "Interactive ECAD schematic viewer + PCB sync check."),
    ([`.kicad_pcb`], "KiCad PCB Layout", "Shares base PN with schematic; warns if schematic is newer.", [Interactive layer viewer + Linux `kicad-cli` Gerber/Drill/PDF publish.]),
    ([`.docx` / `.xlsx`], "Engineering Docs", [Template creation via `+ New Design`; Explorer right-click verbs.], "Versioned storage; full audit & revision history."),
    ("Temp / Solver", "Ignored Noise", [Ignored by `TempFileFilter`: `~$*.sld*`, `*.tmp`, `swxJRNL.*`, `~*.lck`, `*.kicad_*-bak`, `*-backups/**`, `*.rst`, `*.rth`, `*.cas`, `*.dat`, `*.odb`, `*_files/dp*`.], "Never uploaded or synced to vault."),
  ),
  columns: (68pt, 78pt, 1fr, 130pt),
)

= 3. Lifecycle State Transition Matrix & Proportional Friction

VEGAKosha enforces *3 Tiers of Actuation Weight* so routine drafting remains instantaneous while engineering freezes and destructive actions require deliberate sign-off:

- *Tier 1 (Zero Friction)*: Navigation, previews, search (`Ctrl+K`), filtering, and BOM inspection execute immediately.
- *Tier 2 (Inline Working Operations)*: `New Folder` and `Rename (F2)` execute inline inside the Explorer list with live character validation (`/ \ : * ? " < > |`) and banned-suffix guards (`_v2`, `_final`, `_copy`). Data Card fields (`Description`, `Material`, custom schema) edit inline while `In work`.
- *Tier 3 (Preflight Impact & Sign-Off)*:
  - *Medium Consequence* (`Controlled Release`, `Advance Project Stage`, `Approve / Implement ECO`, `Approve Deviation`): Requires reviewing the *Preflight Impact Summary*, ticking 1 explicit verification checkbox, and entering a non-empty rationale. Fast actions execute immediately and return a *Transaction Receipt* (`Audit #<id> · <8-char sha256>`).
  - *High Consequence / Irreversible* (`Force-Unlock teammate`, `Downgrade Controlled -> Fast-Track`, `Scrap Project`, `Permanent Purge`): Requires typing an exact confirmation keyword (`FORCE UNLOCK`, `FAST-TRACK`, `<PROJECT_CODE>`, `PURGE`) plus a mandatory reason recorded permanently in the hash-chained audit log.

#spec-table(
  ("From State", "To State", "Folder Mode", "Required Role", "Gate / Actuation Weight"),
  (
    ([`In work`], [`Prototyping`], "Fast-Track", "Engineer+", "Tier 2 — Dotted rail click, optional note."),
    ([`In work` / `Prototyping`], [`Released`], "Fast-Track", "Engineer+", "Tier 2 — Single-step confirmation, locks revision."),
    ([`In work` / `Prototyping`], [`In review`], "Controlled", "Engineer+", "Tier 2 — Requires valid PN, Material, and checked-in file."),
    ([`In review`], [`In work`], "Controlled", "Lead / Approver", "Tier 2 — Send back with required fix comment."),
    ([`In review`], [`Released`], "Controlled", "Lead / Approver", "Tier 3 Medium — Preflight Impact + sign-off checkbox + rationale."),
    ([`Released`], [`In work` (Next Rev)], "Any", "Engineer+", [Tier 2 — `Revise` (`Ctrl+R`) freezes prior rev and opens next letter.]),
    ([`Released`], [`Obsolete`], "Any", "Approver / Admin", "Tier 2/3 — Marks part do-not-use; preserves full history."),
  ),
  columns: (88pt, 78pt, 62pt, 78pt, 1fr),
)

= 4. Project Tracker, WBS Visualization & Stage Gates

Each project (`#/project/<id>`) is fully user-configurable with custom properties, project-scoped subsystems, an editable stage pipeline (no hardcoded gates), deliverables, bottlenecks, and a Test / Experiment / Flight Log tied directly to released BOM snapshots and active deviations.

#annotated-figure(
  "img/doc_project.png",
  "Figure 4.1 — One-Page Project Tracker showing Orthogonal WBS Architecture Tree and Stage Gate Sheet.",
  (
    (1, 0.20, 0.08),
    (2, 0.16, 0.25),
    (3, 0.42, 0.42),
    (4, 0.26, 0.78),
    (5, 0.72, 0.78),
  ),
  (
    (1, "Project Header & Actions", "Project code, category, team label, completion percentage, Working Folder, Master BOM, and Edit Structure."),
    (2, "Visualization Mode Toggle", "Switch between Orthogonal WBS Architecture Tree (with zoom) and Stage x Subsystem Matrix."),
    (3, "Subsystem WBS Nodes", "Click any subsystem node to open the inline side drawer with live files, deliverables, and pins."),
    (4, "Stage Gate 4-Zone Sheet", "Accountability strip with Audit receipt, gate checklist toggles, Close-Out status, and Advance Stage preflight."),
    (5, "Deliverables & Bottlenecks", "Tracks per-subsystem work packages, overdue items, >72h stale check-outs, and long-lead BOM alerts."),
  ),
)

== 4.1 Stage Advancement & Deadline Pragmatism
Leads and Approvers advance the active stage via *Advance Stage* (`POST /api/projects/<id>/stages/<sid>/advance`). If non-blocker checklist items remain open under tight deadlines, the modal enables *Advance with Logged Exception*, requiring an explicit override checkbox and rationale permanently tagged `[Override]` in the Audit Chain.

== 4.2 Three-Tier Safe Project Deletion
- *Tier 1 (Empty Project)*: Zero files, BOMs, deliverables, tests, or inputs -> deletes cleanly to Recycle Bin and frees the project code immediately.
- *Tier 2 (Unreleased Scrap)*: Unreleased files only -> requires typing the project code + reason; moves all files safely to Recycle Bin (restorable in 1 click) and notifies contributors.
- *Tier 3 (Protected / Blocked)*: Any Released file, Released BOM, or active teammate check-out hard-blocks deletion to preserve manufacturing traceability.

#pagebreak()

= 5. Engineering BOMs & Procurement Exports

The *Engineering BOMs* workspace (`#/boms`) pairs a `44%` master assembly list with a `56%` detail inspector and a full-screen indented BOM editor (`#/bom/<id>`).

#annotated-figure(
  "img/doc_boms.png",
  "Figure 5.1 — Engineering BOMs Master/Detail Split (44% / 56%) with Purchasing Export Menu.",
  (
    (1, 0.15, 0.14),
    (2, 0.46, 0.50),
    (3, 0.90, 0.12),
    (4, 0.72, 0.42),
  ),
  (
    (1, "Master BOM List", "Filter by All / Draft / Released or search PN/description; click row to inspect, double-click for full editor."),
    (2, "Draggable Split Handle", "Persists custom split ratio in localStorage while preserving 100% full-width grid alignment."),
    (3, "Export BOM & Full Editor", "Exports Excel (.xlsx), McMaster CSV, DigiKey/Mouser CSV, JLCPCB/PCBWay ZIP, or Pack & Go ZIP."),
    (4, "Indented BOM Lines", "Displays Part Number, Description (with tooltip ellipsis), Make/Buy, Vendor/Order Status, Qty, and Unit Cost."),
  ),
)

- *BOM Generation*: Build directly from a SolidWorks assembly (`file_references`) or KiCad schematic, import a spreadsheet, or use *Quick-Add COTS* from the Standard Parts Library (`#/library`).
- *Long-Lead Bottleneck Alerts*: Any `Buy` or `Fab` line still `Not Ordered` whose `lead_time_days` exceeds days remaining to the next project stage surfaces automatically in *Home -> Alerts, Deviations & Bottlenecks*.
- *Hardware Audit Tag*: An optional toggle in the full BOM editor exposes `hardware_status` (`On hand`, `Missing / unaccounted`, `Remake needed`, `To order`) for legacy overhaul audits without introducing warehouse inventory bloat.

#pagebreak()

= 6. Formal Engineering Record Sheets (ECOs & Deviations)

All formal engineering records (`#/changes`, `#/deviations`, `#/project/<id>` Stage Gates, and `Released`/`Obsolete` Explorer Data Cards) follow the standardized *4-Zone Engineering Sheet*:
+ *Document Control Header*: Type tag (`ECO`, `DEVIATION`, `STAGE GATE`), monospace ID, title, geometric state glyph, and pipeline stepper.
+ *4-Cell Accountability Strip*: Raised/Released By avatar chip, ISO timestamp (`YYYY-MM-DD HH:MM`), priority or batch/quantity scope, and clickable `Audit #<id> · <8-char hash>` link.
+ *Standardized Body Order*: `1. Engineering Rationale / Departure`, `2. Affected Files & Parent Impact`, `3. Approval & Sign-Off Chain`.
+ *Pinned Preflight Action Footer*: Tier 3 Approve / Reject / Implement controls.

#annotated-figure(
  "img/doc_changes.png",
  [Figure 6.1 — Engineering Change Orders (`#/changes`) with Standardized 4-Zone Engineering Sheet.],
  (
    (1, 0.80, 0.12),
    (2, 0.80, 0.28),
    (3, 0.80, 0.42),
    (4, 0.80, 0.56),
  ),
  (
    (1, "Document Control Header", "ECO type tag, monospace number, title, state glyph, and 4-step Draft -> In Review -> Approved -> Released stepper."),
    (2, "Accountability Strip", "4 equal cells: Requested By, ISO Timestamp, Priority / Scope, and clickable hash-chained Audit Record."),
    (3, "Rationale & Affected Files", "Read-only engineering rationale followed by affected PN, filename, revision transition (B -> C), and state."),
    (4, "Approval Chain & Footer", "Step-ordered approvers with role, decision glyph, timestamp, and pinned action bar."),
  ),
)

#annotated-figure(
  "img/doc_deviations.png",
  [Figure 6.2 — Deviations Register (`#/deviations`) Showing Active Temporary Departure Sheet.],
  (
    (1, 0.25, 0.13),
    (2, 0.80, 0.28),
    (3, 0.80, 0.40),
  ),
  (
    (1, "Deviations Register", "Filter by state, affected part, or date range; export full register to Excel (.xlsx)."),
    (2, "Batch / Qty Scope & Audit", "Displays exact serial/batch limits (e.g., PRJ-01 Ground Test Article #1) and Audit chain receipt."),
    (3, "Departure & Four-Eyes Chain", "Documents authorized substitution; requester can never approve their own deviation."),
  ),
)

#pagebreak()

= 7. Role Capability Matrix & Administration

#spec-table(
  ("Capability", "Viewer / Machinist", "Engineer", "Approver / Sub-Lead", "Administrator"),
  (
    ([Browse Vault, 2D/3D/ECAD Viewers, `#/shop`], "Yes", "Yes", "Yes", "Yes"),
    ("Download Files, Export BOMs & Season ZIP", "Yes", "Yes", "Yes", "Yes"),
    ([Check Out, Edit, Check In, Upload, `+ New Design`], "No", "Yes", "Yes", "Yes"),
    ([Fast-Track Self-Release & Revise (`Ctrl+R`)], "No", "Yes", "Yes", "Yes"),
    ("Raise ECOs, Deviations, Review Pins, Sandboxes", "No", "Yes", "Yes", "Yes"),
    ("Approve Controlled Releases, ECOs & Deviations", "No", "No", "Yes (4-eyes)", "Yes (4-eyes)"),
    ("Advance Project Stages (incl. Logged Override)", "No", "No", "Yes", "Yes"),
    ("Force-Unlock Teammate & Approve Vault Hygiene", "No", "No", "Own Subsystem", "All Subsystems"),
    ("Users, Roles, Numbering, Feature Toggles, Purge", "No", "No", "No", "Yes"),
    ("Backups, Cold GDrive Tiering & Audit Log", "No", "No", "Read-Only", "Full Control"),
  ),
  columns: (1fr, 74pt, 56pt, 84pt, 72pt),
)

== 7.1 Vault Hygiene (Deterministic Idle Librarian)
The read-only Librarian scanner runs automatically only after 15 minutes of server inactivity (aborting immediately on any user request) or on manual Admin trigger. It proposes safe, atomic fixes for: (1) exact SHA-256 duplicates, (2) normalized name clashes, (3) missing PNs or `_v2`/`_final` junk suffixes, (4) subsystem prefix mismatches, (5) Standard Parts Library matches, and (6) orphaned files or check-outs idle >72h. No file is ever modified until a Lead or Admin clicks *Approve & Apply*.

== 7.2 Encrypted Backups & Cold Google Drive Tiering
Production servers (`pdm.teamvega.space`) run on a low-RAM SSD VM paired with a dedicated Google Drive folder via `rclone`:
- *Encrypted Backups*: WAL-safe `sqlite3 .backup` + `restic` snapshots every 2 hours to `gdrive:Encrypted-Backups`. Health is surfaced in *Admin > Backups & Storage* and the Home Telemetry panel.
- *Cold Blob Tiering*: Superseded or archived blobs >30 days old offload to `gdrive:Cold-Blobs` after off-box verification and hydrate transparently on demand with SHA-256 verification.
- *Long-Running Operations*: Multi-file Uploads, Dependency Pushes, Copy-Tree, Pack & Go, and Season Archive ZIPs display a real determinate progress checklist with square SVG status indicators and byte counters.

= 8. Comprehensive Troubleshooting Table

#spec-table(
  ("Symptom", "Root Cause", "Exact Fix"),
  (
    ([File is `ReadOnly` in SolidWorks], "Not checked out in VEGAKosha.", [Click *Check Out* (`Ctrl+O`) in Explorer or SolidWorks Task Pane.]),
    ([`Desktop Offline` on Home], [Desktop tray bridge (`127.0.0.1:47321`) stopped.], [Start *VEGAKosha* from Start Menu; verify tray icon.]),
    ("SolidWorks opens wrong/missing sub-part", "Local workspace stale or cross-project ref not pulled.", [Click *Sync* in Explorer toolbar or SolidWorks `Sync C:\\Kosha`.]),
    ("Cannot delete a project", "Project contains Released files/BOMs or an active check-out.", "Resolve check-outs; projects with Released hardware must be Closed, not deleted."),
    ("Controlled Release button disabled", "Missing verification checkbox or empty rationale in Preflight modal.", "Tick verification sign-off and enter a concise engineering rationale."),
    ("Rename rejected inline", [Filename contains `/ \ : * ? " < > |` or banned suffix (`_v2`, `_final`).], "Remove illegal characters or version suffixes; VEGAKosha tracks versions."),
    ("KiCad PCB warning banner appears", [Schematic was checked in more recently than the linked `.kicad_pcb`.], [Update PCB from schematic in KiCad, save, and check in the updated `.kicad_pcb`.]),
    ("Cannot approve own Deviation", "Enforced four-eyes rule prevents self-approval.", "Assign another Subsystem Lead, Approver, or Admin."),
  ),
  columns: (120pt, 138pt, 1fr),
)
