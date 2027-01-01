# Publication figure style specification

This skill shares one style source of truth with schematics and Matplotlib
scripts. The files below, relative to `plugins/research-core/`, mirror the same
palette, widths, typography, line weights, layouts, and export rules.

| File | Role |
|---|---|
| `assets/publication-style/afr-style.json` | Canonical style data |
| `skills/publication-figures/assets/afr-publication.mplstyle` | Matplotlib rc mirror |
| `skills/publication-figures/scripts/figure_style.py` | Runtime helper API |
| `skills/publication-figures/scripts/check_figure_style.py` | Static AST linter |
| `skills/publication-figures/templates/panel.py` | Valid starter figure script |

## Journal presets and width tokens

Widths are millimetres. Use the `single` or `double` token in `FIGURE_SPEC`
and let `new_figure()` resolve it. Never hard-code `figsize`.

| Preset | Single (mm) | Double (mm) |
|---|---|---|
| `default` | 89.0 | 183.0 |
| `nature` | 89.0 | 183.0 |
| `aps` | 85.0 | 172.0 |
| `ieee` | 88.9 | 182.0 |
| `science` | 57.0 | 184.0 |

## Palette

The palette is Okabe-Ito derived. `ink` is the text and axis color. Series
colors cycle in the fixed order `blue`, `orange`, `green`, `purple`.

| Token | Hex | Role |
|---|---|---|
| `ink` | `#1A1A1A` | Text, axes, ticks |
| `blue` | `#0072B2` | Series 1 |
| `orange` | `#D55E00` | Series 2 |
| `green` | `#009E73` | Series 3 |
| `purple` | `#CC79A7` | Series 4 |
| `sky` | `#56B4E9` | Fill only |
| `yellow` | `#F0E442` | Fill only |
| `gray` | `#6B7280` | Secondary text and reference lines |
| `grid` | `#E5E7EB` | Grid lines |

`sky` and `yellow` are fill-only because their contrast against white is
below the 3:1 threshold used for line and marker colors. `blue`, `orange`,
`green`, and `purple` all meet or exceed 3:1 contrast on white.

## Typography and lines

- Default profile: `serif` with `STIX Two Text` then `STIX`.
- Sans profile: `Helvetica`, `Arial`, then `Liberation Sans`.
- Sans is allowed only for presets `nature` and `science`.
- Missing fonts raise an error. Silent font fallback is disabled.
- Sizes: base 8 pt, ticks 7 pt, legend 7 pt, hard floor 6 pt.
- Math fontset: `stix`. PDF and PS fonttype: 42. SVG fonttype: `path`.
- Line width 1.2 pt, thin line 0.8 pt, axes 0.6 pt, grid 0.4 pt.
- Marker size 4.0 pt, error bar capsize 2.5 pt, tick width 0.6 pt,
  tick length 3.0 pt.
- Line styles cycle through `-`, `--`, `-.`, `:`.
- Markers cycle through `o`, `s`, `^`, `D`, `v`, `P`, `X`, `*`.

## Colormaps and layout

- Sequential colormap: `viridis`.
- Diverging colormap: `RdBu_r`.
- Banned colormaps: `jet`, `rainbow`, `hsv`, `gist_rainbow`.
- Allowed layouts: `1x1`, `2x1`, `1x2`, `2x2`, `1+2`, `2+1`.
- Layout engine: constrained. `tight_layout` and `bbox_inches="tight"`
  are forbidden so the exported page box stays fixed.
- `1+2` is a top spanning panel over two bottom panels.
- `2+1` is two top panels over a bottom spanning panel.

## FIGURE_SPEC contract

Every figure script declares a module-level `FIGURE_SPEC` dict literal.
Required practice is shown in `templates/panel.py`.

```python
FIGURE_SPEC = {
    "id": "fig-panel-demo",
    "width": "single",
    "preset": "default",
    "profile": "serif",
    "layout": "1x2",
    "height_mm": 60.0,
    "data": "data/example.csv",
    "claims": ["Claim supported by this figure"],
    "dual_axes": False,
}
```

Set `dual_axes` to `True` only when the caption and text explain both axes.
Dual axes are otherwise reported by the linter.

## Helper API

`figure_style.py` is stdlib-only at import time and imports Matplotlib
lazily.

- `load_style()` reads `afr-style.json`.
- `preset_width_mm(preset, width)` resolves a width token in mm.
- `style_context(preset, profile)` validates arguments before importing
  Matplotlib, verifies fonts, and applies rcParams for the with-block.
- `new_figure(width, height_mm, preset, profile, layout)` validates first,
  then returns `(fig, axes)` with the fixed page size and constrained layout.
- `series_style(index)` returns color, marker, linestyle, linewidth, and
  markersize for a non-negative integer index.
- `panel_tag(ax, label)` adds a bold `(a)`, `(b)` tag above the axes.
- `save_figure(fig, stem, formats)` writes PDF, PNG at 300 DPI, and SVG.
  SVG export requires `pdftocairo` and fails before saving when it is
  missing. Output directories are created as needed. `bbox_inches` is never
  passed.

## Static linter rules

Run the linter on every new or edited figure script:

```bash
python3 check_figure_style.py path/to/plot.py path/to/dir --json
```

The linter parses with `ast` and never imports or executes the target.

| Rule | Meaning |
|---|---|
| `MISSING_FIGURE_SPEC` | No top-level `FIGURE_SPEC` dict literal |
| `MISSING_STYLE_HELPER` | Missing `figure_style` import or required helper calls |
| `RC_PARAMS_MUTATION` | Direct rcParams, `rc()`, or `rcParams.update` mutation |
| `STYLE_LITERAL` | Direct `.mplstyle` reference or `style.use()` call |
| `COLOR_LITERAL` | Hard-coded hex, named, or numeric RGB plot color |
| `FIG_SIZE_LITERAL` | `figsize` keyword or `set_size_inches` call |
| `TIGHT_LAYOUT` | Tight layout call or layout engine |
| `BBOX_INCHES` | `bbox_inches` keyword on any call |
| `RAW_SAVEFIG` | Raw `savefig` call instead of `save_figure` |
| `PLT_SHOW` | `show()` call in a reproducible script |
| `BANNED_COLORMAP` | Colormap from the banned list |
| `UNDECLARED_DUAL_AXIS` | Dual axis without `dual_axes: True` in spec |
| `UNDECLARED_LAYOUT_1X3` | Layout token or grid not in allowed layouts |
| `MULTI_SERIES_STYLE` | Multi-series call lacks style keyword or `series_style` |
| `MALFORMED_WAIVER` | Waiver comment does not match the required form |
| `SYNTAX` | Target Python file cannot be parsed |
| `READ_ERROR` | Target cannot be read |

Waivers are file-level and stay visible in text and JSON output:

```python
ax.twinx()  # afr-style-waiver: UNDECLARED_DUAL_AXIS - second scale in caption
```

Do not waive syntax, read, or malformed-waiver errors.

## Export and provenance boundaries

`check_figure_style.py` checks code style only. Use `check-figures` from
`research-experiments` for LaTeX include targets, figure maps, input hashes,
and run-ledger provenance. Use `run-experiment` to produce the data and
figures with a recorded seed and environment. Visually inspect the exported
PDF, PNG, and SVG before citing the figure.

## Credits

The design adapts MIT-licensed ideas from `garrettj403/SciencePlots` and
`zlatko-minev/paperplot`. No code, style files, or palettes are vendored
from those projects.
