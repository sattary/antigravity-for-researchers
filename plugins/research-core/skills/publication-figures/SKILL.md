---
name: publication-figures
description: Author and lint Matplotlib figures against afr-style.json using figure_style.py and check_figure_style.py. Use when plotting quantitative manuscript or brief figures.
---

# publication-figures: journal-ready quantitative figures

Build, lint, render, and visually inspect quantitative Matplotlib figures using the shared publication style. Use `publication-schematics` for conceptual diagrams and `check-figures` for LaTeX include provenance.

## Assets and contract

- Style contract and error-code table: [references/spec.md](./references/spec.md)
- Canonical style tokens: [afr-style.json](../../assets/publication-style/afr-style.json) (mirrored in [assets/afr-publication.mplstyle](./assets/afr-publication.mplstyle))
- Runtime helpers: [scripts/figure_style.py](./scripts/figure_style.py) (`style_context`, `new_figure`, `series_style`, `panel_tag`, `save_figure`)
- Static AST linter: [scripts/check_figure_style.py](./scripts/check_figure_style.py)
- Two-panel starter: [templates/panel.py](./templates/panel.py)

## Workflow

### 1. Declare `FIGURE_SPEC`

Define a top-level `FIGURE_SPEC` dict with `id`, `width` (`single` or `double`), `preset`, `profile`, `layout` (`1x1`, `2x1`, `1x2`, `2x2`, `1+2`, or `2+1`), `height_mm`, `data`, `claims`, and `dual_axes` (`False` unless both axes are explained in caption and text). Assign one claim per panel.

### 2. Author with shared helpers

Start from [templates/panel.py](./templates/panel.py). Wrap figure creation and plotting in `style_context(...)`, allocate fixed-width canvases with `new_figure(...)`, style every data series via `series_style(index)`, label panels with `panel_tag(ax, "a")`, use `viridis` (sequential) or `RdBu_r` (diverging) for colormaps, and export exclusively via `save_figure(...)`. Full banned-call and style rules live in [references/spec.md](./references/spec.md).

### 3. Static AST lint before rendering

```bash
python3 <plugin-root>/skills/publication-figures/scripts/check_figure_style.py \
  figures/plot_fig1.py --json
```

Resolve every reported error (`SYNTAX`, `READ_ERROR`, and `MALFORMED_WAIVER` cannot be waived). Reserve inline waivers for justified exceptions:

```python
# afr-style-waiver: UNDECLARED_DUAL_AXIS - right axis is rate in caption
```

### 4. Render via run ledger

```bash
python3 <experiments-root>/scripts/run_logged.py \
  --tag figures --seed 0 \
  --in numerics/generated/results.json \
  --out figures/generated/fig1.pdf \
  --out figures/generated/fig1.png \
  --out figures/generated/fig1.svg \
  -- python3 figures/plot_fig1.py
```

`save_figure` writes fixed page boxes (300 DPI PNG; SVG via poppler `pdftocairo`, failing loudly if absent).

### 5. Inspect visually and hand off

Completion gate:
1. Open every exported PDF, PNG, and SVG and verify zero clipped labels, overlapping ticks, colliding legends, missing panel tags, wrong font profiles, or `sky`/`yellow` used on lines/text (fills only).
2. Run `check-figures` to verify LaTeX include targets and ledger hashes, and pass `claim-audit` before citing the figure in prose.
