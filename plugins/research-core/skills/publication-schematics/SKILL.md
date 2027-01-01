---
name: publication-schematics
description: Author and lint vector TikZ or SVG schematics against afr-style.json with check_schematic_style.py and PDF checks. Use for conceptual diagrams, flowcharts, or geometry sketches.
---

# publication-schematics: vector conceptual diagrams

Author, lint, and review conceptual TikZ or SVG diagrams (flowcharts, architectures, geometry sketches) against the shared publication style. Use `publication-figures` for data plots and `latex-compile` for general LaTeX build debugging.

## Assets and contract

- Style contract, error codes, and five-lens checklist: [references/spec.md](./references/spec.md)
- Canonical style tokens: [afr-style.json](../../assets/publication-style/afr-style.json)
- Shared TikZ preamble: [afr-schematic.tex](../../assets/publication-style/afr-schematic.tex)
- Starter template: [templates/schematic.tex](./templates/schematic.tex)
- Static + PDF linter: [scripts/check_schematic_style.py](./scripts/check_schematic_style.py)

## Workflow

### 1. Pick format and write the required header

Use TikZ when the diagram shares LaTeX notation or equations; use SVG when editing in a vector editor or embedding in HTML. Start every file with a single comma-free caption header matching the citing sentence:

```tex
% afr-schematic: id=flow, width=single, preset=default, caption=Demo flow
```

```xml
<!-- afr-schematic: id=flow, width=single, preset=default, caption=Demo flow -->
```

### 2. Draw with semantic styles only

- **TeX:** copy [templates/schematic.tex](./templates/schematic.tex), input `afr-schematic.tex`, use `afrInput`, `afrProcess`, `afrStore`, `afrBoundary`, and `afrArrow`, stay within the shared width macro, and keep a 2 mm margin on the 1 mm grid.
- **SVG:** set root `viewBox` width to `width_mm * 3.779528`, use only `afr-style.json` hex colors and allowed publication fonts, and keep text as `<text>` elements.
- Pair every color distinction with shape, line style, or direct label. Keep diagrams pure 2D vector (full rule table in [references/spec.md](./references/spec.md)).

### 3. Lint source and exported PDF

```bash
python3 <plugin-root>/skills/publication-schematics/scripts/check_schematic_style.py \
  figures/schematic.tex --json
```

Keep waivers rare and explicit (`% afr-style-waiver: <RULE> - <reason>`). Compile TeX schematics via `latex-compile`, then verify page width, embedded font families, and zero raster images with poppler (`pdfinfo`, `pdffonts`, `pdfimages`; missing tools fail loudly):

```bash
python3 <plugin-root>/skills/publication-schematics/scripts/check_schematic_style.py \
  figures/schematic.tex --pdf figures/schematic.pdf --json
```

### 4. Five-lens review and provenance handoff

Completion gate:
1. Open the exported PDF or SVG and verify all five lenses in [references/spec.md](./references/spec.md) (`message`, `flow`, `typography`, `geometry`, `accessibility`), confirming the caption matches the diagram and listing any waivers.
2. Run `check-figures` on included TeX schematics and pass `claim-audit` before citing the figure in prose.
