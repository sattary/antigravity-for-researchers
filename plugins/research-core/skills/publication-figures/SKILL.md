---
name: publication-figures
description: Build and lint matplotlib figures against the shared publication style.
---

# publication-figures: journal-ready quantitative figures

This skill covers quantitative Matplotlib figures from planning through
export and visual inspection. It does not check LaTeX include provenance
(`check-figures`) and does not author conceptual schematics
(`publication-schematics`).

## When to invoke

- Before writing a new plotting script for a manuscript, brief, or talk.
- When restyling an existing figure for a journal page width.
- Before exporting PDF, PNG, or SVG files into a paper draft.
- When a reviewer asks for larger fonts, accessible colors, or consistent
  multi-panel labels.

## Files

- [references/spec.md](./references/spec.md) is the full style contract and
  rule table.
- [scripts/figure_style.py](./scripts/figure_style.py) provides
  `style_context`, `new_figure`, `series_style`, `panel_tag`, and
  `save_figure`.
- [scripts/check_figure_style.py](./scripts/check_figure_style.py) is the
  static AST linter.
- [templates/panel.py](./templates/panel.py) is a valid two-panel starter.
- [assets/afr-publication.mplstyle](./assets/afr-publication.mplstyle)
  mirrors the shared style for editors and inspection.
- [afr-style.json](../../assets/publication-style/afr-style.json) is the
  canonical source of truth for all publication assets.

## Workflow

### 1. Plan the figure before coding

Write a `FIGURE_SPEC` dict at module top level. Record the figure id, width
token (`single` or `double`), journal preset, font profile, layout, height
in millimetres, input data path, exact claims the figure supports, and
whether dual axes are declared. Use `dual_axes: False` unless the caption
and text explain both axes.

Pick one claim per panel. Do not add panels that support no sentence in the
draft. Choose the layout from the allowed set: `1x1`, `2x1`, `1x2`, `2x2`,
`1+2`, `2+1`.

### 2. Write the script with shared helpers

Copy [templates/panel.py](./templates/panel.py) next to the generator or
keep it in the figures scripts folder. Wrap creation and drawing in
`style_context(...)` so rcParams and verified fonts stay active. Use
`new_figure(...)` for fixed page width and constrained layout. Use
`series_style(index)` for every data series instead of literal colors or
line styles. Use `panel_tag(ax, "a")` for panel labels. Use `save_figure`
for export.

Do not call `plt.tight_layout`, set `bbox_inches`, mutate `rcParams`, call
`plt.show()`, or call `fig.savefig` directly. Do not use banned colormaps
(`jet`, `rainbow`, `hsv`, `gist_rainbow`). Use `viridis` for sequential
data and `RdBu_r` for diverging data.

### 3. Lint before rendering

Run the linter from the project root:

```bash
python3 <plugin-root>/skills/publication-figures/scripts/check_figure_style.py \
  figures/plot_fig1.py --json
```

Fix every reported error. Keep waivers rare and local to a real exception,
for example a declared dual axis already explained in the caption. A
waiver comment stays visible in the report:

```python
# afr-style-waiver: UNDECLARED_DUAL_AXIS - right axis is rate in caption
```

### 4. Render through the run ledger

Run the plotting script through `run_logged.py` so outputs keep a seed,
environment, and hash record:

```bash
python3 <experiments-root>/scripts/run_logged.py \
  --tag figures \
  --seed 0 \
  --in numerics/generated/results.json \
  --out figures/generated/fig1.pdf \
  --out figures/generated/fig1.png \
  --out figures/generated/fig1.svg \
  -- python3 figures/plot_fig1.py
```

`save_figure` writes a fixed page box with no tight bounding box. PNG files
use 300 DPI. SVG export requires `pdftocairo` from poppler and fails loudly
when it is missing.

### 5. Visually inspect every exported file

Open the exported PDF, PNG, and SVG. Check for clipped labels, overlapping
ticks, unreadable legend entries, missing panel tags, and inconsistent
panel heights. Confirm that fonts match the requested profile and that
colors match the shared palette. If the figure uses sky or yellow, confirm
they appear only as fills and never as lines or text.

### 6. Hand off provenance checks

After export, use `check-figures` from `research-experiments` to verify
that the LaTeX include target exists, matches the ledger hash, and is newer
than its inputs. Do not cite a figure in prose until `check-figures` passes
and `claim-audit` accepts the claim the figure supports.

## Waivers and rules

The linter is static and never imports or executes the target script. See
the rule table in [references/spec.md](./references/spec.md) for every
error code. `SYNTAX`, `READ_ERROR`, and `MALFORMED_WAIVER` cannot be waived.

## Related

- `publication-schematics` for conceptual diagrams.
- `check-figures` for LaTeX figure provenance and staleness.
- `run-experiment` for logged generation runs.
- `claim-audit` before a figure claim enters prose.
