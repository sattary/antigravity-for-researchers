#!/usr/bin/env python3
"""Two-panel publication figure template.

Copy this file next to your data generator, update FIGURE_SPEC, and lint it
with check_figure_style.py.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from figure_style import (
    new_figure,
    panel_tag,
    save_figure,
    series_style,
    style_context,
)

FIGURE_SPEC = {
    "id": "fig-panel-demo",
    "width": "single",
    "preset": "default",
    "profile": "serif",
    "layout": "1x2",
    "height_mm": 60.0,
    "data": "data/example.csv",
    "claims": ["Replace with the claim this panel supports"],
    "dual_axes": False,
}


def load_series(path: Path) -> list[dict[str, Any]]:
    """Load x, y, and label columns from a CSV file."""
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            rows.append(
                {
                    "x": float(row.get("x", "0")),
                    "y": float(row.get("y", "0")),
                    "label": row.get("label", "series"),
                }
            )
    return rows


def render(data_path: Path, out_stem: Path) -> None:
    """Render the figure described by FIGURE_SPEC."""
    rows = load_series(data_path)
    if not rows:
        raise ValueError(f"no data rows found in {data_path}")
    preset = FIGURE_SPEC["preset"]
    profile = FIGURE_SPEC["profile"]
    with style_context(preset=preset, profile=profile):
        fig, axes = new_figure(
            FIGURE_SPEC["width"],
            FIGURE_SPEC["height_mm"],
            preset=preset,
            profile=profile,
            layout=FIGURE_SPEC["layout"],
        )
        for index, ax in enumerate(axes):
            series = rows[index % len(rows)]
            ax.plot(
                series["x"],
                series["y"],
                **series_style(index),
                label=series["label"],
            )
            ax.set_xlabel("x label")
            ax.set_ylabel("y label")
            ax.legend(frameon=False)
            panel_tag(ax, "ab"[index % 2])
        save_figure(fig, out_stem)
