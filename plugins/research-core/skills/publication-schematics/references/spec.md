# Publication schematic style specification

Schematics are conceptual diagrams drawn as vector TikZ or SVG. They share
the publication palette, fonts, and widths with quantitative figures
through `plugins/research-core/assets/publication-style/afr-style.json`.

## Files

| File | Role |
|---|---|
| `assets/publication-style/afr-style.json` | Canonical style data |
| `assets/publication-style/afr-schematic.tex` | Shared TikZ and font style |
| `skills/publication-schematics/templates/schematic.tex` | Valid TeX starter |
| `skills/publication-schematics/scripts/check_schematic_style.py` | Linter |
| `skills/publication-schematics/references/spec.md` | This contract |

## Required header

Every TeX schematic begins with one comment line, and every SVG schematic
includes one XML comment, using this exact form:

```tex
% afr-schematic: id=demo-flow, width=single, preset=default, caption=Demo schematic
```

```xml
<!-- afr-schematic: id=demo-flow, width=single, preset=default, caption=Demo schematic -->
```

- `id` is a short slug unique inside the manuscript.
- `width` is `single` or `double`.
- `preset` is one of `default`, `nature`, `aps`, `ieee`, `science`.
- `caption` is a one-sentence description. Values cannot contain commas.

The header drives page-width checks. The resolved width in millimetres comes
from `journal_presets[preset][width + "_mm"]` in the shared style JSON.

## TeX style contract

Input `afr-schematic.tex` from the template. It loads TikZ, fontspec, the
shared palette, width macros, line weights, font sizes, and semantic node
styles. Font resolution requires `STIX Two Text` or `STIX` and raises a
package error rather than silently falling back.

- Grid: 1 mm. Page margin: 2 mm. Use `\afrmargin` and `\afrgridstep`.
- Canvas width: single width minus two margins (85 mm for 89 mm single).
- Fonts: base 8 pt, ticks and legend 7 pt, floor 6 pt.
- Palette: `afrInk`, `afrBlue`, `afrOrange`, `afrGreen`, `afrPurple`,
  `afrSky`, `afrYellow`, `afrGray`, `afrGrid`. `afrSky` and `afrYellow`
  are fill only.
- Node styles: `afrProcess`, `afrStore`, `afrInput`, `afrBoundary`,
  `afrArrow`, `afrGridLine`.
- Route arrows orthogonally with `|-` or `-|` and use `afrArrow`.
- Leave node categories semantic. Do not define local colors, override
  fonts, use monospace text, include raster images, add drop shadows, use
  gradients or shading, or draw in 3D.

## SVG style contract

- Root `<svg>` must have a `viewBox`. Its width must match the header width
  in millimetres times `canvas.svg_px_per_mm` (3.779528) within 0.1 px.
- Use only palette hex colors, `none`, `white`, `currentColor`, or
  `transparent`. Do not use RGB functions or unlisted named colors.
- Use only allowed publication fonts: `STIX Two Text`, `STIX`, `Helvetica`,
  `Arial`, `Liberation Sans`, or generic `serif` and `sans-serif`.
- Forbidden tags: `image`, `filter`, `linearGradient`, `radialGradient`,
  `foreignObject`. Do not use filter attributes for shadows.
- `text` elements should use explicit `font-family` from the allowed list.
- Set `width` and `height` in millimetres or px consistent with the viewBox.

## Linter rules

Run the linter on every schematic:

```bash
python3 check_schematic_style.py path/to/diagram.tex --json
python3 check_schematic_style.py path/to/diagram.svg --json
python3 check_schematic_style.py path/to/diagram.svg --pdf diagram.pdf --json
```

| Rule | Applies to | Meaning |
|---|---|---|
| `MISSING_HEADER` | TeX, SVG | Missing `afr-schematic:` header |
| `MALFORMED_HEADER` | TeX, SVG | Missing field, bad width, or unknown preset |
| `LOCAL_COLOR_DEF` | TeX | `\definecolor` or `\colorlet` in target |
| `RAW_COLOR` | TeX, SVG | Raw hex, color model, or non-palette color |
| `FONT_OVERRIDE` | TeX, SVG | Font family override or unlisted font |
| `MONOSPACE_FONT` | TeX, SVG | `\texttt`, `\ttfamily`, or mono font |
| `RASTER_INCLUDE` | TeX | `\includegraphics` or `\includesvg` |
| `SHADOW` | TeX, SVG | Drop shadow or SVG filter attribute |
| `GRADIENT` | TeX | `\shade`, shading, or gradient keys |
| `THREE_D` | TeX | 3D library, 3D option, or `canvas is` |
| `SVG_FORBIDDEN_TAG` | SVG | Forbidden raster, filter, gradient, or foreign tag |
| `MISSING_VIEWBOX` | SVG | Root lacks a valid four-number viewBox |
| `SVG_VIEWBOX_WIDTH` | SVG | viewBox width drifts from header width |
| `MALFORMED_WAIVER` | TeX, SVG | Waiver comment does not match the form |
| `READ_ERROR` | TeX, SVG | Target cannot be read |
| `UNSUPPORTED_TARGET` | any | Target is not `.tex` or `.svg` |

## Waivers

Waivers are file-level and remain visible in text and JSON reports.

```tex
\includegraphics{photo.png} % afr-style-waiver: RASTER_INCLUDE - journal requires photo
```

```xml
<!-- afr-style-waiver: RAW_COLOR - approved brand accent -->
```

Header, waiver, tool, and PDF errors cannot be waived.

## Optional PDF checks

With `--pdf`, the linter runs `pdfinfo`, `pdffonts`, and `pdfimages` from
poppler when they are on `PATH`. Missing tools report `PDF_TOOL_MISSING`.
Non-zero exits report `PDF_TOOL_FAILED`. A missing file reports
`PDF_MISSING`. Page width must match the header width within 0.5 pt.
Embedded fonts must normalize to an allowed publication family. Any row
after the `pdfimages -list` separator reports `PDF_RASTER_IMAGE`.

## Five-lens visual review checklist

Adapted from the MIT-licensed idea in `0xE1337/thesis-figure-skill` and
rewritten here for this repository. Review every exported schematic
through all five lenses before citing it:

1. **Message lens**: the diagram states one claim that matches its caption
   and the sentence that cites it. Remove decorative nodes that carry no
   claim.
2. **Flow lens**: entry, transformation, storage, and output read in one
   direction. Arrow directions and labels agree with the prose.
3. **Typography lens**: node text is at least 6 pt at final size, labels
   fit inside boxes, no clipped text, and all fonts are allowed families.
4. **Geometry lens**: grid and margins are consistent, arrows are
   orthogonal, alignment is deliberate, and the page width matches the
   journal preset.
5. **Accessibility lens**: color is never the only channel. Pair color with
   shape, line style, or a direct label. Fill-only sky and yellow carry no
   essential meaning alone.

Record any waived rule and its reason in the figure notes or caption.

## Credits

The shared-style approach adapts MIT-licensed ideas from
`0xE1337/thesis-figure-skill` for the five-lens checklist. No scripts,
corpus, or detectors are vendored from that project.
