// VEGAKosha Engineering Documentation Template
// Visual standard: Rocket Lab Payload User Guide / Ansys & SolidWorks Technical Manual
// Neutral slate-black (#1B2028), muted metadata (#525B68), restrained steel-blue (#2E5782), hairline rules (#C8CCD1).

#let ink-primary = rgb("#1B2028")
#let ink-secondary = rgb("#4B515A")
#let ink-muted = rgb("#525B68")
#let accent-steel = rgb("#2E5782")
#let accent-tint = rgb("#EAEFF5")
#let surface-subtle = rgb("#F2F3F4")
#let surface-header = rgb("#EAEBED")
#let line-hair = rgb("#C8CCD1")
#let line-strong = rgb("#AEB4BC")
#let warn-bg = rgb("#F4EFE6")
#let warn-ink = rgb("#734816")
#let warn-line = rgb("#B58C57")

#let mono(body) = text(font: "IBM Plex Mono", size: 8.5pt, fill: ink-primary, body)

#let badge(label) = box(
  fill: accent-tint,
  stroke: 0.5pt + accent-steel,
  inset: (x: 4pt, y: 1.5pt),
  radius: 1.5pt,
  text(font: "IBM Plex Mono", size: 7.5pt, weight: "semibold", fill: accent-steel, label),
)

#let spec-note(tag, body, warn: false) = block(
  width: 100%,
  breakable: false,
  fill: if warn { warn-bg } else { accent-tint },
  stroke: (left: 2.5pt + if warn { warn-line } else { accent-steel }, rest: 0.5pt + line-hair),
  inset: (x: 9pt, y: 7pt),
  below: 9pt,
  [
    #text(font: "IBM Plex Mono", size: 7.5pt, weight: "semibold", fill: if warn { warn-ink } else { accent-steel }, upper(tag))
    #h(6pt)
    #text(size: 8.8pt, fill: ink-primary, body)
  ]
)

#let spec-table(headers, rows, columns: auto) = {
  let cols = if columns == auto { headers.len() } else { columns }
  table(
    columns: cols,
    inset: (x: 6pt, y: 4.5pt),
    stroke: 0.5pt + line-hair,
    fill: (_, y) => if y == 0 { surface-header } else { white },
    align: left + horizon,
    table.header(
      ..headers.map(h => text(size: 8pt, weight: "semibold", fill: ink-primary, h))
    ),
    ..rows.flatten().map(c => text(size: 8.3pt, fill: ink-primary, c))
  )
}

// Annotated screenshot with relative-percentage numbered markers (1, 2, 3...) + Reference Table directly below.
#let annotated-figure(img-path, caption, markers, ref-rows) = block(
  width: 100%,
  breakable: false,
  above: 8pt,
  below: 10pt,
  [
    #layout(avail => {
      let w = avail.width
      let h-est = w * (1080.0 / 1920.0)
      box(
        width: w,
        height: h-est,
        stroke: 0.6pt + line-strong,
        clip: true,
        [
          #image(img-path, width: w, height: h-est, fit: "cover")
          #for m in markers {
            let (num, px, py) = m
            place(
              top + left,
              dx: w * px - 7pt,
              dy: h-est * py - 7pt,
              box(
                width: 14pt,
                height: 14pt,
                radius: 7pt,
                fill: accent-steel,
                stroke: 1pt + white,
                align(center + horizon, text(font: "IBM Plex Mono", size: 7.5pt, weight: "bold", fill: white, str(num)))
              )
            )
          }
        ]
      )
    })
    #v(3pt)
    #text(size: 8pt, weight: "semibold", fill: ink-muted, caption)
    #v(4pt)
    #spec-table(
      ("Ref", "Control / Region", "Function"),
      ref-rows.map(r => (
        box(
          width: 13pt, height: 13pt, radius: 6.5pt, fill: accent-steel,
          align(center + horizon, text(font: "IBM Plex Mono", size: 7pt, weight: "bold", fill: white, str(r.at(0))))
        ),
        text(weight: "semibold", r.at(1)),
        r.at(2),
      )),
      columns: (24pt, 125pt, 1fr),
    )
  ]
)

#let cover-banner(doc-id, title, subtitle, rev: "Rev 1.0", date-str: "2026-12-24", scope: "All Engineering Roles") = {
  block(
    width: 100%,
    stroke: (top: 3pt + accent-steel, bottom: 0.75pt + line-strong),
    inset: (top: 12pt, bottom: 10pt),
    below: 12pt,
    [
      #grid(
        columns: (1fr, auto),
        align: (left, right),
        text(font: "IBM Plex Mono", size: 8.5pt, weight: "semibold", fill: accent-steel, doc-id),
        text(font: "IBM Plex Mono", size: 8pt, fill: ink-muted, rev + "  |  " + date-str),
      )
      #v(4pt)
      #text(size: 18pt, weight: "bold", fill: ink-primary, title)
      #v(3pt)
      #text(size: 10pt, fill: ink-secondary, subtitle)
      #v(8pt)
      #grid(
        columns: (1fr, 1fr, 1fr),
        gutter: 8pt,
        [#text(size: 7.2pt, weight: "semibold", fill: ink-muted, "SYSTEM") \ #mono("VEGAKosha PLM / PDM")],
        [#text(size: 7.2pt, weight: "semibold", fill: ink-muted, "PRODUCTION HOST") \ #mono("https://pdm.teamvega.space")],
        [#text(size: 7.2pt, weight: "semibold", fill: ink-muted, "APPLICABLE AUDIENCE") \ #text(size: 8.5pt, scope)],
      )
    ]
  )
}

#let engineering-doc(doc-id: "VK-DOC-001", title: "VEGAKosha Manual", rev: "Rev 1.0", compact: false, body) = {
  set document(title: title, author: "VEGAKosha Engineering")
  set page(
    paper: "a4",
    margin: if compact { (x: 13mm, y: 12mm) } else { (top: 20mm, bottom: 18mm, x: 16mm) },
    header: context {
      if not compact and counter(page).get().first() > 1 {
        block(
          width: 100%,
          stroke: (bottom: 0.5pt + line-hair),
          inset: (bottom: 4pt),
          grid(
            columns: (auto, 1fr, auto),
            align: (left, center, right),
            text(font: "IBM Plex Mono", size: 7.5pt, weight: "semibold", fill: accent-steel, doc-id),
            text(size: 7.5pt, fill: ink-muted, title),
            text(font: "IBM Plex Mono", size: 7.5pt, fill: ink-muted, rev),
          )
        )
      }
    },
    footer: context {
      if not compact {
        block(
          width: 100%,
          stroke: (top: 0.5pt + line-hair),
          inset: (top: 4pt),
          grid(
            columns: (1fr, auto),
            align: (left, right),
            text(font: "IBM Plex Mono", size: 7.5pt, fill: ink-muted, "pdm.teamvega.space  |  VEGAKosha Controlled Documentation"),
            text(font: "IBM Plex Mono", size: 7.5pt, fill: ink-muted, "Page " + str(counter(page).get().first()) + " of " + str(counter(page).final().first())),
          )
        )
      }
    }
  )

  set text(font: "IBM Plex Sans", size: if compact { 8.4pt } else { 9.5pt }, fill: ink-primary)
  set par(leading: if compact { 0.55em } else { 0.62em }, justify: false)
  set list(indent: 10pt, body-indent: 5pt, spacing: 4pt)
  set enum(indent: 10pt, body-indent: 5pt, spacing: 4pt)

  show heading.where(level: 1): it => {
    v(10pt, weak: true)
    block(
      width: 100%,
      stroke: (bottom: 1pt + accent-steel),
      inset: (bottom: 3pt),
      below: 6pt,
      text(size: 12pt, weight: "bold", fill: ink-primary, it)
    )
  }
  show heading.where(level: 2): it => {
    v(8pt, weak: true)
    block(below: 4pt, text(size: 10pt, weight: "semibold", fill: accent-steel, it))
  }
  show heading.where(level: 3): it => {
    v(5pt, weak: true)
    block(below: 3pt, text(size: 9.2pt, weight: "semibold", fill: ink-primary, it))
  }
  show raw.where(block: false): it => box(
    fill: surface-subtle,
    stroke: 0.4pt + line-hair,
    inset: (x: 3pt, y: 1pt),
    radius: 1.5pt,
    text(font: "IBM Plex Mono", size: 8.2pt, fill: ink-primary, it.text)
  )

  body
}
