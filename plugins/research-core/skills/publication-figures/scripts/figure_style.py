#!/usr/bin/env python3
"""Shared publication style helpers for Matplotlib figures.

The module is stdlib-only at import time. Matplotlib is imported lazily so
style metadata, validation, and tests work without a GUI or installed
Matplotlib.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Iterator, Sequence

STYLE_PATH = (
    Path(__file__).resolve().parents[3]
    / "assets"
    / "publication-style"
    / "afr-style.json"
)
HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}")
KNOWN_EXTENSIONS = (".pdf", ".png", ".svg")


def load_style(path: Path | None = None) -> dict[str, Any]:
    """Load the shared publication style JSON."""
    target = Path(path) if path is not None else STYLE_PATH
    with target.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"style file is not a JSON object: {target}")
    return data


def preset_width_mm(
    preset: str,
    width: str,
    style: dict[str, Any] | None = None,
) -> float:
    """Return the page width in millimetres for a preset and width token."""
    data = style if style is not None else load_style()
    presets = data.get("journal_presets", {})
    if preset not in presets:
        allowed = ", ".join(sorted(presets))
        raise ValueError(f"unknown journal preset '{preset}' (choose: {allowed})")
    tokens = data.get("width_tokens", ["single", "double"])
    if width not in tokens:
        allowed = ", ".join(str(token) for token in tokens)
        raise ValueError(f"unknown width token '{width}' (choose: {allowed})")
    key = f"{width}_mm"
    entry = presets[preset]
    if key not in entry:
        raise ValueError(f"preset '{preset}' has no '{key}' width")
    return float(entry[key])


def _validate_profile(
    preset: str,
    profile: str,
    style: dict[str, Any],
) -> None:
    presets = style.get("journal_presets", {})
    if preset not in presets:
        allowed = ", ".join(sorted(presets))
        raise ValueError(f"unknown journal preset '{preset}' (choose: {allowed})")
    typography = style.get("typography", {})
    profiles = typography.get("profiles", {})
    if profile not in profiles:
        allowed = ", ".join(sorted(profiles))
        raise ValueError(
            f"unknown typography profile '{profile}' (choose: {allowed})"
        )
    if profile == "sans":
        allowed_presets = typography.get("sans_allowed_presets", [])
        if preset not in allowed_presets:
            allowed = ", ".join(allowed_presets)
            raise ValueError(
                f"sans typography is allowed only for presets: {allowed} "
                f"(got '{preset}')"
            )


def select_font_family(
    candidates: Sequence[str],
    installed: Sequence[str] | set[str],
    profile: str = "serif",
) -> str:
    """Pick the first installed font candidate or fail loudly."""
    installed_set = set(installed)
    for candidate in candidates:
        if candidate in installed_set:
            return candidate
    wanted = ", ".join(candidates)
    raise RuntimeError(
        f"required {profile} font not found (tried: {wanted}). "
        "Install one of these fonts. Silent font fallback is disabled."
    )


def _load_matplotlib() -> tuple[Any, Any]:
    """Import matplotlib lazily with an actionable error."""
    try:
        import matplotlib as mpl
        from matplotlib import font_manager
    except ImportError as exc:
        raise RuntimeError(
            "matplotlib is required to render or style figures. "
            "Install matplotlib and retry."
        ) from exc
    return mpl, font_manager


def _installed_font_families(font_manager: Any) -> set[str]:
    """Return font family names known to Matplotlib."""
    return {entry.name for entry in font_manager.fontManager.ttflist}


@contextmanager
def style_context(
    preset: str = "default",
    profile: str = "serif",
) -> Iterator[dict[str, Any]]:
    """Apply the shared rcParams for the duration of a with-block.

    Validation runs before Matplotlib is imported. The active font family is
    verified against installed fonts and never silently substituted.
    """
    style = load_style()
    _validate_profile(preset, profile, style)
    mpl, font_manager = _load_matplotlib()
    installed = _installed_font_families(font_manager)
    candidates = list(style["typography"]["profiles"][profile])
    family = select_font_family(candidates, installed, profile=profile)
    rc: dict[str, Any] = {}
    for key, value in style.get("mplstyle", {}).items():
        if key == "axes.prop_cycle" and isinstance(value, str):
            colors = HEX_COLOR_RE.findall(value)
            rc[key] = mpl.cycler(color=colors)
        else:
            rc[key] = value
    rc["font.family"] = profile
    if profile == "serif":
        rc["font.serif"] = candidates
    else:
        rc["font.sans-serif"] = candidates
    info = {
        "preset": preset,
        "profile": profile,
        "font": family,
        "style": style,
    }
    with mpl.rc_context(rc=rc):
        yield info


def series_style(
    index: int,
    style: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return deterministic cyclic line styling for a data series."""
    if isinstance(index, bool) or not isinstance(index, int):
        raise ValueError(f"series index must be an integer (got {index!r})")
    if index < 0:
        raise ValueError(f"series index must be non-negative (got {index})")
    data = style if style is not None else load_style()
    palette = data.get("palette", {})
    line_names = list(data.get("line_series", []))
    if not line_names:
        raise ValueError("style has no line_series entries")
    lines = data.get("lines", {})
    markers = list(lines.get("markers", ["o"]))
    linestyles = list(lines.get("styles", ["-"]))
    if not markers or not linestyles:
        raise ValueError("style must define non-empty markers and line styles")
    color_name = line_names[index % len(line_names)]
    if color_name not in palette:
        raise ValueError(f"line_series color '{color_name}' missing from palette")
    return {
        "color": palette[color_name],
        "marker": markers[index % len(markers)],
        "linestyle": linestyles[index % len(linestyles)],
        "linewidth": float(lines.get("line_width", 1.2)),
        "markersize": float(lines.get("marker_size", 4.0)),
    }


def new_figure(
    width: str | float,
    height_mm: float,
    preset: str = "default",
    profile: str = "serif",
    layout: str = "1x1",
) -> tuple[Any, list[Any]]:
    """Create a fixed-page-size figure and a flat list of axes.

    Validation runs before Matplotlib is imported. ``width`` accepts the
    shared width token (``single`` or ``double``) or a numeric width in mm.
    """
    style = load_style()
    _validate_profile(preset, profile, style)
    if isinstance(width, str):
        width_mm = preset_width_mm(preset, width, style)
    elif isinstance(width, bool) or not isinstance(width, (int, float)):
        raise ValueError(f"invalid width value: {width!r}")
    else:
        if width <= 0:
            raise ValueError(f"width must be positive (got {width})")
        width_mm = float(width)
    if isinstance(height_mm, bool) or not isinstance(height_mm, (int, float)):
        raise ValueError(f"height_mm must be a number (got {height_mm!r})")
    if height_mm <= 0:
        raise ValueError(f"height_mm must be positive (got {height_mm})")
    allowed = list(style.get("layout", {}).get("allowed", []))
    if layout not in allowed:
        raise ValueError(
            f"layout '{layout}' is not allowed (choose: {', '.join(allowed)})"
        )
    try:
        import matplotlib.pyplot as plt
    except ImportError as exc:
        raise RuntimeError(
            "matplotlib is required to create figures. "
            "Install matplotlib and retry."
        ) from exc
    canvas = style.get("canvas", {})
    mm_per_inch = float(canvas.get("mm_per_inch", 25.4))
    dpi = int(style.get("export", {}).get("png_dpi", 300))
    figsize = (width_mm / mm_per_inch, float(height_mm) / mm_per_inch)
    fig = plt.figure(figsize=figsize, dpi=dpi, layout="constrained")
    axes: list[Any] = []
    if layout == "1+2":
        grid = fig.add_gridspec(2, 2)
        axes = [
            fig.add_subplot(grid[0, :]),
            fig.add_subplot(grid[1, 0]),
            fig.add_subplot(grid[1, 1]),
        ]
    elif layout == "2+1":
        grid = fig.add_gridspec(2, 2)
        axes = [
            fig.add_subplot(grid[0, 0]),
            fig.add_subplot(grid[0, 1]),
            fig.add_subplot(grid[1, :]),
        ]
    else:
        grid_spec = style.get("layout", {}).get("grids", {}).get(layout)
        if not grid_spec or len(grid_spec) != 2:
            raise ValueError(f"layout '{layout}' has no grid definition")
        rows, cols = int(grid_spec[0]), int(grid_spec[1])
        grid = fig.add_gridspec(rows, cols)
        axes = [
            fig.add_subplot(grid[row, col])
            for row in range(rows)
            for col in range(cols)
        ]
    return fig, axes


def panel_tag(
    ax: Any,
    label: str,
    style: dict[str, Any] | None = None,
) -> Any:
    """Add a bold lowercase panel tag such as (a) above the axes."""
    if not isinstance(label, str) or not label.strip():
        raise ValueError("panel label must be a non-empty string")
    data = style if style is not None else load_style()
    base_pt = float(data.get("typography", {}).get("base_pt", 8.0))
    return ax.text(
        -0.02,
        1.02,
        f"({label.strip()})",
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        fontsize=base_pt,
        fontweight="bold",
    )


def _run_pdftocairo(
    converter: str,
    pdf_path: Path,
    svg_path: Path,
) -> None:
    """Convert one PDF to SVG with pdftocairo and reject empty output."""
    proc = subprocess.run(
        [converter, "-svg", str(pdf_path), str(svg_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(
            f"pdftocairo failed with exit code {proc.returncode}: {detail}"
        )
    if not svg_path.is_file() or svg_path.stat().st_size == 0:
        raise RuntimeError(f"pdftocairo produced an empty SVG: {svg_path}")


def save_figure(
    fig: Any,
    stem: str | Path,
    formats: Sequence[str] = ("pdf", "png", "svg"),
) -> dict[str, Path]:
    """Export a figure with fixed page box and shared formats."""
    style = load_style()
    allowed = list(style.get("export", {}).get("formats", []))
    if isinstance(formats, str):
        requested = [formats]
    else:
        requested = list(formats)
    if not requested:
        raise ValueError("at least one export format is required")
    ordered: list[str] = []
    for fmt in requested:
        if not isinstance(fmt, str) or fmt not in allowed:
            options = ", ".join(allowed)
            raise ValueError(f"unsupported export format '{fmt}' (choose: {options})")
        if fmt not in ordered:
            ordered.append(fmt)
    out_stem = Path(stem)
    if out_stem.suffix.lower() in KNOWN_EXTENSIONS:
        out_stem = out_stem.with_suffix("")
    if not out_stem.parent.exists():
        out_stem.parent.mkdir(parents=True, exist_ok=True)
    converter = shutil.which("pdftocairo") if "svg" in ordered else None
    if "svg" in ordered and converter is None:
        raise RuntimeError(
            "pdftocairo is required for SVG export. "
            "Install poppler-utils or poppler and retry."
        )
    outputs: dict[str, Path] = {}
    png_dpi = int(style.get("export", {}).get("png_dpi", 300))
    if "pdf" in ordered:
        pdf_path = out_stem.with_suffix(".pdf")
        fig.savefig(pdf_path, format="pdf")
        outputs["pdf"] = pdf_path
    if "png" in ordered:
        png_path = out_stem.with_suffix(".png")
        fig.savefig(png_path, dpi=png_dpi, format="png")
        outputs["png"] = png_path
    if "svg" in ordered:
        svg_path = out_stem.with_suffix(".svg")
        if "pdf" in outputs:
            _run_pdftocairo(str(converter), outputs["pdf"], svg_path)
        else:
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_pdf = Path(tmpdir) / f"{out_stem.name}.pdf"
                fig.savefig(tmp_pdf, format="pdf")
                _run_pdftocairo(str(converter), tmp_pdf, svg_path)
        outputs["svg"] = svg_path
    return {fmt: outputs[fmt] for fmt in ordered}
