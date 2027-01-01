---
name: publication-schematics
description: Draw and lint vector TikZ or SVG schematics with the shared style and PDF checks.
---

# publication-schematics: vector conceptual diagrams

This skill authors and checks conceptual schematics in TikZ or SVG. It
does not replace `publication-figures` for quantitative data plots and does
not debug general LaTeX builds (use `latex-compile`).

## When to invoke

- When a manuscript or brief needs a flow diagram, architecture sketch,
  geometry sketch, or pipeline schematic.
- When converting a raster diagram into a vector figure.
- When a schematic must match the journal page width and figure palette.
- When a reviewer requests sharper arrows, readable labels, or accessible
  color use.

## Files

- [references/spec.md](./references/spec.md) has the style contract, rule
  table, waiver syntax, PDF checks, and five-lens checklist.
- [templates/schematic.tex](./templates/schematic.tex) is a valid TeX
  starter with the required header.
- [scripts/check_schematic_style.py](./scripts/check_schematic_style.py)
  lints TeX and SVG schematics and optionally checks an exported PDF.
- [afr-schematic.tex](../../assets/publication-style/afr-schematic.tex)
  defines the shared colors, widths, fonts, line weights, and node styles.
- [afr-style.json](../../assets/publication-style/afr-style.json) is the
  shared source of truth for widths, palette, and typography.

## Workflow

### 1. Decide whether the figure is conceptual or quantitative

If the figure displays measured or computed data on axes, use
`publication-figures` instead. Use this skill for boxes, arrows, regions,
and geometry that carry no data series.

### 2. Choose TeX or SVG

Use TikZ when the schematic shares notation with a LaTeX manuscript or
needs math labels. Use SVG when the diagram must be edited in a vector
editor or embedded in HTML. Both formats must satisfy the same header,
palette, typography, width, and vector-only rules.

### 3. Add the required header

Every schematic starts with a single header comment. The caption is one
sentence, has no commas, and matches the sentence that cites the figure.

```tex
% afr-schematic: id=flow, width=single, preset=default, caption=Demo flow
```

```xml
<!-- afr-schematic: id=flow, width=single, preset=default, caption=Demo flow -->
```

### 4. Draw with semantic styles only

For TeX, copy [templates/schematic.tex](./templates/schematic.tex) and
input `afr-schematic.tex`. Use `afrInput`, `afrProcess`, `afrStore`, and
`afrBoundary` nodes with `afrArrow` orthogonal paths. Use the shared width
macro for the page canvas and leave a 2 mm margin around the 1 mm grid.

For SVG, set a root `viewBox` whose width equals the header width in
millimetres times `3.779528` px per mm. Use only palette hex colors and
allowed publication fonts. Keep text as `<text>` elements, not paths, until
final export.

Never define local colors, override fonts, use monospace text, include
raster images, add drop shadows, use gradients, or draw in 3D. Never rely
on color alone to encode meaning. Pair color with shape, line style, or a
direct label.

### 5. Lint the source and export

Run the linter:

```bash
python3 <plugin-root>/skills/publication-schematics/scripts/check_schematic_style.py \
  figures/schematic.tex --json
```

Fix every error. Keep waivers rare and record the reason:

```tex
\includegraphics{photo.png} % afr-style-waiver: RASTER_INCLUDE - required photo
```

Compile TeX schematics with the project `latex-compile` workflow. For PDF
export checks, pass the PDF to the linter when poppler is available:

```bash
python3 <plugin-root>/skills/publication-schematics/scripts/check_schematic_style.py \
  figures/schematic.tex --pdf figures/schematic.pdf --json
```

The PDF check verifies page width, embedded font families, and absence of
raster images. Missing poppler tools are reported as errors and never
silently skipped.

### 6. Review through all five lenses

Open the final PDF or SVG and review it against the five-lens checklist in
[references/spec.md](./references/spec.md): message, flow, typography,
geometry, and accessibility. Record waived rules and confirm the caption
matches the diagram.

### 7. Hand off provenance

For TeX schematics included in a draft, run `check-figures` from
`research-experiments` to confirm the include target exists and is current.
Cite the figure only after `claim-audit` accepts its caption claim.

## Related

- `publication-figures` for quantitative matplotlib figures.
- `latex-compile` for LaTeX build errors and overfull boxes.
- `check-figures` for LaTeX include and ledger checks.
- `manuscript-writing` for caption and callout placement.
