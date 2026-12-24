#import "_template.typ": *

#show: engineering-doc.with(
  doc-id: "VK-CARD-001",
  title: "VEGAKosha Workstation & Workshop Reference Cards",
  rev: "Rev 1.0",
  compact: true,
)

// =========================================================================
// PAGE 1: WORKSTATION DESK CARD (ENGINEERS)
// =========================================================================
#block(
  width: 100%,
  stroke: (top: 3pt + accent-steel, bottom: 0.75pt + line-strong),
  inset: (top: 7pt, bottom: 6pt),
  below: 8pt,
  grid(
    columns: (1fr, auto),
    align: (left + horizon, right + horizon),
    [
      #text(font: "IBM Plex Mono", size: 7.5pt, weight: "semibold", fill: accent-steel, "VK-CARD-001  |  PAGE 1 OF 2  |  WORKSTATION DESK CARD") \
      #text(size: 14pt, weight: "bold", fill: ink-primary, "VEGAKosha Daily Engineering Reference")
    ],
    [
      #text(font: "IBM Plex Mono", size: 8pt, fill: ink-muted, "https://pdm.teamvega.space") \
      #text(font: "IBM Plex Mono", size: 8pt, fill: ink-secondary, "Local Mirror: C:\\Kosha\\")
    ]
  )
)

#grid(
  columns: (1fr, 1fr),
  gutter: 10pt,
  [
    #heading(level: 1, "1. Five-Step Daily CAD / KiCad Loop")
    #enum(
      [*Verify Sync*: Confirm `C:\Kosha Connected` in the top-right pill on *Home*.],
      [*Create or Check Out*: Click *`+ New Design`* (auto-PN + opens native app) or select an existing file and press `Ctrl+O` (*Check Out* clears `ReadOnly`).],
      [*Edit Natively*: Work in SolidWorks, KiCad, Word, or Excel. Press `Ctrl+S` to save straight into `C:\Kosha\`.],
      [*Check In / Push*: Press `Ctrl+I` (*Check In*) or click *Upload / Push* for `Local Only` files. Enter a 1-line engineering change note. File returns to `ReadOnly`.],
      [*Review & Release*: Use the *Dotted Lifecycle Rail* in Explorer. Fast-Track self-releases; Controlled folders submit for Lead sign-off and Preflight freeze.],
    )

    #heading(level: 1, "2. Lifecycle State Reference")
    #spec-table(
      ("State", "Disk Lock", "Meaning & Next Step"),
      (
        ([`In work`], "Writable if checked out", "Active design. Edit, check in, or advance on rail."),
        ([`Prototyping`], "ReadOnly (synced)", "Fast-Track pre-freeze build iteration."),
        ([`In review`], "ReadOnly (locked)", "Awaiting Subsystem Lead / Approver sign-off."),
        ([`Released`], "ReadOnly (frozen)", [Locked for manufacturing. Use *Revise* (`Ctrl+R`) for next rev.]),
        ([`Obsolete`], "ReadOnly (archived)", "Do not manufacture. Retained for traceability."),
      ),
      columns: (68pt, 64pt, 1fr),
    )

    #heading(level: 1, "3. Golden Mirror Invariants")
    - Never use Windows Explorer to rename, move, or delete files inside `C:\Kosha\`; perform all operations in VEGAKosha Explorer (mirrors in under 1 s).
    - Never append `_v1`, `_v2`, `_final`, or `_copy` to filenames; VEGAKosha versions automatically.
    - Never drop scratch FEA/CFD solver outputs into `C:\Kosha\`.
  ],
  [
    #heading(level: 1, "4. Keyboard Shortcuts")
    #spec-table(
      ("Shortcut", "Scope", "Action"),
      (
        ([`Ctrl+K`], "Global", "Command Palette (jump to part, file, ECO, screen)"),
        ([`/`], "Global", "Focus top search bar"),
        ([`F1`], "Global", "Open 4-Tab Engineering Reference Drawer"),
        ([`Ctrl+O`], "Explorer", "Check Out selected file(s) & clear ReadOnly"),
        ([`Ctrl+I`], "Explorer", "Check In selected file(s) as new version"),
        ([`Ctrl+R`], "Explorer", "Revise Released file (keeps old rev frozen)"),
        ([`Ctrl+U`], "Explorer", "Show Where Used (parent assemblies & BOMs)"),
        ([`Space`], "Explorer", "Open interactive 2D / 3D / ECAD Viewer"),
        ([`F2`], "Explorer", "Inline Rename (checked-out file or folder)"),
        ([`Del`], "Explorer", "Move to Recycle Bin (restorable)"),
        ([`Backspace`], "Explorer", "Navigate up one folder"),
        ([`F5`], "Explorer", "Refresh folder and local sync state"),
      ),
      columns: (56pt, 46pt, 1fr),
    )

    #heading(level: 1, "5. Automatically Ignored Temp Patterns")
    #block(
      width: 100%,
      fill: surface-subtle,
      stroke: 0.5pt + line-hair,
      inset: 6pt,
      text(font: "IBM Plex Mono", size: 7.5pt, fill: ink-secondary,
        "SolidWorks: ~$*.sld*, *.tmp, swxJRNL.*, ~*.lck\n" +
        "KiCad:      *.kicad_*-bak, *-backups/**, fp-info-cache\n" +
        "FEA / CFD:  *.rst, *.rth, *.cas, *.dat, *.odb, *_files/dp*\n" +
        "OS Noise:   Thumbs.db, .DS_Store"
      )
    )

    #heading(level: 1, "6. Decision Guide: Pin vs ECO vs Deviation")
    #spec-table(
      ("Situation", "Record to Use"),
      (
        ("Pre-release geometry / layout comment", [*Review Pin* (spatial marker in Viewer)]),
        ("Permanent change to Released part", [*ECO* (`#/changes`) -> Revise -> Implement]),
        ("Temporary 1-batch shop substitution", [*Deviation* (`#/deviations`, 4-eyes)]),
      ),
      columns: (118pt, 1fr),
    )
  ]
)

#pagebreak()

// =========================================================================
// PAGE 2: WORKSHOP / MACHINIST CARD (#/shop)
// =========================================================================
#block(
  width: 100%,
  stroke: (top: 3pt + accent-steel, bottom: 0.75pt + line-strong),
  inset: (top: 7pt, bottom: 6pt),
  below: 8pt,
  grid(
    columns: (1fr, auto),
    align: (left + horizon, right + horizon),
    [
      #text(font: "IBM Plex Mono", size: 7.5pt, weight: "semibold", fill: accent-steel, "VK-CARD-001  |  PAGE 2 OF 2  |  WORKSHOP & MACHINIST CARD") \
      #text(size: 14pt, weight: "bold", fill: ink-primary, "Shop Floor Fabrication & Drawing Verification")
    ],
    [
      #text(font: "IBM Plex Mono", size: 8pt, fill: ink-muted, "https://pdm.teamvega.space/#/shop") \
      #text(font: "IBM Plex Mono", size: 8pt, fill: ink-secondary, "Read-Only Manufacturing View")
    ]
  )
)

#spec-note("MANUFACTURING INVARIANT", [Manufacture ONLY from *Released* revisions verified against `#/shop`. Printed drawings are *Uncontrolled When Printed* — always scan the QR code or verify the revision letter on the shop tablet before cutting stock.], warn: true)

#grid(
  columns: (1fr, 1fr),
  gutter: 10pt,
  [
    #heading(level: 1, "1. Pre-Machining Verification Checklist")
    #enum(
      [*Open Shop View*: Navigate to `https://pdm.teamvega.space/#/shop` on the workshop tablet or PC.],
      [*Scan QR or Enter Part Number*: Scan the drawing title-block QR code or type the Part Number (e.g., `PRP-100-010`).],
      [*Match Revision Letter*: Confirm the physical job card / printed PDF matches the *latest Released `REV` stamp* shown in `#/shop`.],
      [*Check Deviation Banners*: Read any amber *Active Deviation* banner at the top of the screen before starting setup.],
      [*Open Stamped PDF*: Click *Open the stamped PDF to print* if a fresh hardcopy is required.],
    )

    #heading(level: 1, "2. Stamped PDF Watermark Rules")
    #spec-table(
      ("Banner / Stamp", "Interpretation"),
      (
        ([`RELEASED · REV B`], "Authoritative revision approved for fabrication."),
        ([`UNCONTROLLED WHEN PRINTED`], [Valid only on print date; verify revision in `#/shop` before reuse.]),
        ([`SUPERSEDED` / `OBSOLETE`], [*STOP WORK.* Do not fabricate; destroy paper copy and pull latest release.]),
        ([`DRAFT / IN WORK`], "Not approved for production; prototype bench reference only."),
      ),
      columns: (92pt, 1fr),
    )
  ],
  [
    #heading(level: 1, "3. Reading Active Deviation Banners")
    When a temporary material, tolerance, or process substitution is approved for a specific batch or test article, `#/shop` displays a highlighted *Deviation Banner* (`DEV-YY-NNNN`):
    - *Scope Check*: Verify your batch / serial number falls inside the approved limits (e.g., `PRJ-01 Ground Test Article #1`, `Qty <= 2`, `Valid until 2026-12-31`).
    - *Expired or Over-Limit*: Once the end date passes or allowed quantity is reached, the deviation closes automatically and the standard Released drawing governs again.
    - *Questions*: Click *Open deviation* to inspect the exact approved departure and approver sign-off.

    #heading(level: 1, "4. Shop-Floor Escalation Protocol")
    #spec-table(
      ("Condition Found on Floor", "Required Action"),
      (
        ([Drawing mismatch vs. `#/shop`], "Stop machining. Discard outdated printout; notify Subsystem Lead."),
        ("Material out of stock", [Do not substitute informally. Request a *Deviation* (`DEV-YY-NNNN`) from the responsible Engineer.]),
        ("Feature unmachinable / tolerance conflict", [Log a *Blocker Review Pin* on the file or notify the Engineer to open an *ECO*.]),
        ("No Released revision exists", [Part is still `In work` / `In review`. Do not start production batch.]),
      ),
      columns: (96pt, 1fr),
    )
  ]
)

#v(8pt)
#block(
  width: 100%,
  fill: surface-header,
  stroke: 0.6pt + line-strong,
  inset: 7pt,
  grid(
    columns: (1fr, 1fr, 1fr),
    gutter: 8pt,
    [#text(font: "IBM Plex Mono", size: 7.5pt, weight: "semibold", fill: accent-steel, "SHOP VIEW URL") \ #mono("pdm.teamvega.space/#/shop")],
    [#text(font: "IBM Plex Mono", size: 7.5pt, weight: "semibold", fill: accent-steel, "ACCOUNT ROLE") \ #text(size: 8pt, "Machinist / Shop Read-Only")],
    [#text(font: "IBM Plex Mono", size: 7.5pt, weight: "semibold", fill: accent-steel, "TRACEABILITY") \ #text(size: 8pt, "Audit-chained SHA-256 releases")],
  )
)
