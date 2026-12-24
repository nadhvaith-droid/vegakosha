#import "_template.typ": *

#show: engineering-doc.with(
  doc-id: "VK-QS-001",
  title: "VEGAKosha Quick-Start & Legacy Migration Guide",
  rev: "Rev 1.0",
)

#cover-banner(
  "VK-QS-001",
  "Quick-Start & Legacy Migration Guide",
  "Day-1 onboarding for fresh engineering projects and structured recovery of legacy shared-drive or WhatsApp design archives.",
  rev: "Rev 1.0",
  date-str: "2026-12-24",
  scope: "Engineers, Subsystem Leads, Administrators",
)

= 1. System Prerequisites & First Sign-In

VEGAKosha operates as a unified web workspace (`https://pdm.teamvega.space`) paired with *VEGAKosha Desktop*, a local Windows mirror service that keeps `C:\Kosha\` synchronized 1:1 with the vault. All design editing remains in native SolidWorks, KiCad, Word, or Excel; all file management occurs inside VEGAKosha.

+ *Install VEGAKosha Desktop*: Run the team client package on Windows 10/11 (x64). The setup registers the Start Menu shortcut, pins `C:\Kosha` to Windows Quick Access, and starts the local sync bridge on `127.0.0.1:47321`.
+ *Single Sign-In*: Launch VEGAKosha from the Start Menu and sign in with the credentials issued by an Administrator. Signing in once authenticates the desktop window, the `C:\Kosha\` mirror, and the optional SolidWorks Task Pane simultaneously.
+ *Verify Mirror Health*: Open *Home* and inspect the top-right status pill and the *Workstation & System Telemetry* table. Confirm `Desktop Sync (C:\Kosha)` reports `Connected`.

#spec-note("INVARIANT", [Never store `.kosha` metadata or scratch solver files inside `C:\Kosha\`. Files not checked out to you are automatically marked `ReadOnly` on disk so SolidWorks and KiCad can mate assemblies against them without accidental overwrites.])

#annotated-figure(
  "img/doc_home.png",
  "Figure 1.1 — VEGAKosha Home Engineering Cockpit (Drafting Light).",
  (
    (1, 0.14, 0.095),
    (2, 0.25, 0.18),
    (3, 0.78, 0.19),
    (4, 0.25, 0.44),
    (5, 0.78, 0.56),
  ),
  (
    (1, "Quick-Launch Strip", "Primary CTA (+ New Design), Open Explorer, BOMs, Season Archive ZIP, and live Desktop Sync status pill."),
    (2, "Active Projects Grid", "Displays project code, active stage gate, due delta, and labeled subsystem health blocks (ARF, AVN, EJC, PRP, RCV)."),
    (3, "Jump Back In", "2x2 visual CAD/ECAD wireframe cards for the 4 most recently touched or starred files; click to inspect directly."),
    (4, "Recent Releases", "Read-only activity feed of released revisions across assigned subsystems with tabular Part Number and ISO Date."),
    (5, "Alerts & Telemetry", "Combines active Deviations, long-lead BOM warnings, Desktop Sync state, Publish Queue, and GDrive Backup status."),
  ),
)

#pagebreak()

= 2. Track A — Starting a Fresh Project

Follow this sequence when initializing a new engineering project from scratch.

== 2.1 Project Configuration (Lead / Administrator)
+ Navigate to *Home -> All projects -> + New Project* (or click *Edit Structure* inside an existing project).
+ Enter the project code (e.g., `PRJ-01`), title, category (`Competition`, `Research`, `Internal R&D`, `Subsystem Build`), team label, and custom key-value properties.
+ Define the exact *Subsystems* required for the project and link each subsystem to its Explorer working folder under `/Projects/<Code>/<Subsystem>/`. VEGAKosha automatically registers a unique 3–4 letter numbering prefix for each custom subsystem.
+ Configure the *Custom Stage Pipeline* (blank or starter preset) with optional target dates and gate checklist items.

== 2.2 Creating Native Designs Without "Save As" Hunting
+ Open the target subsystem folder in *Explorer* (`#/files`).
+ Click *`+ New Design`* in the toolbar (or from *Home*) and select the template (`.sldprt`, `.sldasm`, `.slddrw`, `.kicad_pro`, `.docx`, `.xlsx`).
+ VEGAKosha previews and allocates the next sequential Part Number automatically (e.g., `PRP-100-021`). When creating a drawing (`.slddrw`) for an existing part, select *Use Linked Part's PN* so part and drawing share the same base number.
+ Type the noun-first part name using the IntelliSense suggestions. Omit version suffixes (`_v2`, `_final`, `_copy`); VEGAKosha tracks versions automatically.
+ Click *Create & Open*. VEGAKosha Desktop writes the template into `C:\Kosha\<Folder>\<Name>` and launches SolidWorks or KiCad directly. Pressing `Ctrl+S` saves straight into `C:\Kosha\`.

== 2.3 Daily Engineering Loop (Check-Out -> Edit -> Push -> Release)
+ *Local Only -> Vault*: Newly created files appear in Explorer within 1 second as `Local Only`. Click *Upload / Push* to push files in automatic dependency order (parts and schematics before parent assemblies and PCBs).
+ *Check Out (`Ctrl+O`)*: Select a synced file and click *Check Out & Open*. The server locks the file to you and clears the Windows `ReadOnly` attribute on disk.
+ *Edit & Check In (`Ctrl+I`)*: Save changes in SolidWorks/KiCad (`Ctrl+S`), then click *Check In* in Explorer or the SolidWorks Task Pane. Add a concise engineering note; the file uploads as `v(N+1)` and returns to `ReadOnly` on disk.
+ *Transition & Release*: Use the *Dotted Lifecycle Rail* in the Inspector Identity Banner to advance states:
  - *Fast-Track folders*: Self-release prototypes directly with a brief note.
  - *Controlled folders*: Submit for `In review`. The Subsystem Lead or Approver reviews geometry/pins and executes the *Preflight Impact & Sign-Off* modal to freeze `REV A` permanently.

#annotated-figure(
  "img/doc_explorer.png",
  "Figure 2.1 — Explorer Workspace with Selected Released File, Dotted Lifecycle Rail, and Locked Data Card.",
  (
    (1, 0.14, 0.13),
    (2, 0.42, 0.21),
    (3, 0.89, 0.26),
    (4, 0.89, 0.365),
    (5, 0.89, 0.62),
  ),
  (
    (1, "Governance Bar", "Displays folder release mode (Controlled vs Fast-Track) and assigned Subsystem Lead avatar chip."),
    (2, "File Grid", "Uniform-row AG Grid with inline New Folder / Rename (F2), file-type icons, PN, Rev stamp, and lock owner."),
    (3, "Dotted Lifecycle Rail", "Shows completed stages, active state, and dashed next-step buttons (e.g., Revise to REV C)."),
    (4, "Manufacturing Lock Strip", "Appears on Released / Obsolete files with releaser identity, date, and clickable Audit chain receipt."),
    (5, "Read-Only Data Card", "Locks metadata and custom schema fields to static text on Released files; inline-editable while In Work."),
  ),
)

#pagebreak()

= 3. Track B — Rescuing & Transitioning a Legacy Project

Use this 5-stage playbook when migrating an existing project scattered across Google Drive, USB drives, or WhatsApp chats into VEGAKosha without breaking SolidWorks assembly references.

#spec-note("RULE", [Do not rename legacy CAD files in Windows Explorer before uploading. Preserve original filenames during quarantine so SolidWorks `file_references` resolve cleanly on import.])

#spec-table(
  ("Stage", "Action", "Tool / Screen", "Exit Criterion"),
  (
    ("1. Freeze & Quarantine", [Declare legacy drives read-only. Create `/Projects/<Code>/Triage` and drag-and-drop raw folders into VEGAKosha.], [Explorer (`#/files`)], "All legacy CAD/ECAD blobs ingested; zero edits on old drives."),
    ("2. Pinpoint Master Assembly", [Run the Candidate Master Assembly Finder (`GET /api/files/root-assemblies`) to rank `.sldasm` / `.kicad_pro` roots with maximum children and zero parents.], "Vault Hygiene / Explorer", "Original creator confirms the single authoritative flight/build assembly."),
    ("3. Freeze REV A Baseline", [Generate the initial eBOM from the confirmed master assembly and release the baseline set as `REV A`.], [Explorer + BOMs (`#/boms`)], [Immutable `REV A` baseline frozen for traceability.]),
    ("4. Safe Librarian Rename", [Run *Vault Hygiene (Librarian)* scan. Review proposed PN allocations, duplicate consolidations, and `_v2`/`_final` cleanups, then click *Approve & Apply*.], "Admin > Vault Hygiene", "Filenames standardized and SolidWorks references remapped safely."),
    ("5. Hardware Audit & REV B", [Toggle *Hardware Audit* in the BOM editor to tag physical parts (`On hand`, `Missing`, `Remake needed`, `To order`), then *Revise* modified parts to `REV B`.], "BOM Editor + Explorer", [Clean `REV B` active development with accounted hardware.]),
  ),
  columns: (88pt, 1fr, 85pt, 125pt),
)

= 4. Key Day-1 Operational Rules

#spec-table(
  ("Scenario", "Correct Procedure", "What to Avoid"),
  (
    ("Need to edit a Released part", [Click *Revise -> REV B* (`Ctrl+R`). Keeps `REV A` frozen and opens editable `REV B`.], "Never unlock or overwrite a Released revision."),
    ("Temporary shop-floor substitution", [Raise a *Deviation* (`DEV-YY-NNNN`) with batch/date limits and 4-eyes approval.], "Never change a Released drawing for a one-batch stockout."),
    ("Post-release permanent change", [Create an *ECO* (`#/changes`), start new revisions, check in edits, and implement after sign-off.], "Never bypass Controlled folder review."),
    ("Accidental new project created", [Open Project Settings -> *Delete / Scrap Project*. Empty projects delete cleanly; unreleased projects move safely to Recycle Bin with typed confirmation.], "Never abandon junk projects with duplicate codes."),
    ("Risky geometry experiment", [Create a *Sandbox* (`C:\Kosha\_Sandboxes\<Name>\`) and merge or discard when finished.], [Never save `_test` or `_copy` files in main subsystem folders.]),
  ),
  columns: (115pt, 1fr, 145pt),
)

= 5. Quick Troubleshooting Reference

#spec-table(
  ("Symptom", "Root Cause", "Exact Fix"),
  (
    ("SolidWorks opens file as Read-Only", [File is synced in `C:\Kosha\` but not checked out to your account.], [Select the file in Explorer or SolidWorks Task Pane and click *Check Out* (`Ctrl+O`).]),
    ([Home shows `Desktop Offline`], [VEGAKosha Desktop tray service is not running on `127.0.0.1:47321`.], [Launch *VEGAKosha* from the Windows Start Menu; refresh browser tab.]),
    ("Upload / Push warns of unpushed child", [Assembly or PCB references a `Local Only` child file not yet in the vault.], [Select the parent folder or include referenced children and click *Upload / Push*.]),
    ("Release button asks for PN or Material", "Controlled release requires a valid Part Number and Material on the Data Card.", [Use the inline Pre-Flight popover on the Release button to allocate PN and click *Apply & Submit*.]),
    ("Teammate left a file locked overnight", "Stale check-out (>72h) blocks others from editing.", [Subsystem Lead or Admin executes *Force Unlock* (typed confirmation `FORCE UNLOCK` + reason); displaced user is notified and local backup is preserved.]),
  ),
  columns: (125pt, 140pt, 1fr),
)
