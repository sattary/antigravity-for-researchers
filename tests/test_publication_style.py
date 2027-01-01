"""Offline tests for Wave 4 publication style, helpers, and profile wiring."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import types
import unittest
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
RESEARCH_CORE = REPO_ROOT / "plugins" / "research-core"
RESEARCH_EXPERIMENTS = REPO_ROOT / "plugins" / "research-experiments"
STYLE_JSON = (
    RESEARCH_CORE
    / "assets"
    / "publication-style"
    / "afr-style.json"
)
SCHEMATIC_TEX = (
    RESEARCH_CORE
    / "assets"
    / "publication-style"
    / "afr-schematic.tex"
)
MPLSTYLE_PATH = (
    RESEARCH_CORE
    / "skills"
    / "publication-figures"
    / "assets"
    / "afr-publication.mplstyle"
)
FIG_STYLE_SCRIPT = (
    RESEARCH_CORE
    / "skills"
    / "publication-figures"
    / "scripts"
    / "figure_style.py"
)
CHECK_FIGURE_SCRIPT = (
    RESEARCH_CORE
    / "skills"
    / "publication-figures"
    / "scripts"
    / "check_figure_style.py"
)
CHECK_SCHEMATIC_SCRIPT = (
    RESEARCH_CORE
    / "skills"
    / "publication-schematics"
    / "scripts"
    / "check_schematic_style.py"
)
FIGURE_TEMPLATE = (
    RESEARCH_CORE
    / "skills"
    / "publication-figures"
    / "templates"
    / "panel.py"
)
SCHEMATIC_TEMPLATE = (
    RESEARCH_CORE
    / "skills"
    / "publication-schematics"
    / "templates"
    / "schematic.tex"
)
BOOTSTRAP = REPO_ROOT / "scripts" / "bootstrap.sh"
DOC_LINT = (
    RESEARCH_CORE
    / "skills"
    / "doc-audit"
    / "doc_lint.sh"
)
PYTHON = sys.executable


def load_module(path: Path, name: str) -> Any:
    """Load a Python file as an isolated module without package setup."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load module from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_style() -> dict[str, Any]:
    """Load the canonical style JSON from disk."""
    return json.loads(STYLE_JSON.read_text(encoding="utf-8"))


def parse_mplstyle(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Split the mplstyle mirror into comment metadata and rc values."""
    headers: dict[str, str] = {}
    values: dict[str, str] = {}
    header_re = re.compile(r"^#\s+(afr-[a-z0-9-]+):\s*(.*)$")
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            match = header_re.match(line)
            if match:
                headers[match.group(1)] = match.group(2).strip()
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise AssertionError(f"bad mplstyle line: {line}")
        values[key.strip()] = value.strip()
    return headers, values


def parse_tex_style(
    path: Path,
) -> tuple[dict[str, str], dict[str, str], dict[str, str], str]:
    """Extract comment metadata, colors, and macros from the TeX mirror."""
    text = path.read_text(encoding="utf-8")
    headers: dict[str, str] = {}
    header_re = re.compile(r"^%\s*(afr-[a-z0-9-]+):\s*(.*)$")
    for raw in text.splitlines():
        match = header_re.match(raw.strip())
        if match:
            headers[match.group(1)] = match.group(2).strip()
    colors = dict(
        re.findall(
            r"\\definecolor\{(afr[A-Za-z]+)\}\{HTML\}\{([0-9A-Fa-f]{6})\}",
            text,
        )
    )
    macros = dict(
        re.findall(r"\\newcommand\{\\([A-Za-z]+)\}\{([^}]*)\}", text)
    )
    return headers, colors, macros, text


def macro_number(value: str) -> float:
    """Read the leading numeric value from a TeX length or size macro."""
    match = re.match(r"^([0-9]+(?:\.[0-9]+)?)", value)
    if match is None:
        raise AssertionError(f"no number in macro value: {value}")
    return float(match.group(1))


def srgb_channel(value: int) -> float:
    """Linearize one 8-bit sRGB channel for WCAG luminance."""
    channel = value / 255.0
    if channel <= 0.04045:
        return channel / 12.92
    return ((channel + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    """Compute WCAG relative luminance for a six-digit hex color."""
    raw = hex_color.lstrip("#")
    red = srgb_channel(int(raw[0:2], 16))
    green = srgb_channel(int(raw[2:4], 16))
    blue = srgb_channel(int(raw[4:6], 16))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(first: str, second: str) -> float:
    """Compute the WCAG contrast ratio between two hex colors."""
    lum_a = relative_luminance(first)
    lum_b = relative_luminance(second)
    high = max(lum_a, lum_b)
    low = min(lum_a, lum_b)
    return (high + 0.05) / (low + 0.05)


def _mpl_expected(value: Any) -> str:
    if isinstance(value, bool):
        return "True" if value else "False"
    return str(value)


class StyleParityTests(unittest.TestCase):
    """Check JSON, mplstyle, and TeX publication style mirrors."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.style = read_style()
        cls.mpl_headers, cls.mpl_values = parse_mplstyle(MPLSTYLE_PATH)
        (
            cls.tex_headers,
            cls.tex_colors,
            cls.tex_macros,
            cls.tex_text,
        ) = parse_tex_style(SCHEMATIC_TEX)

    def test_style_templates_and_docs_exist(self) -> None:
        required = [
            STYLE_JSON,
            MPLSTYLE_PATH,
            SCHEMATIC_TEX,
            FIG_STYLE_SCRIPT,
            CHECK_FIGURE_SCRIPT,
            CHECK_SCHEMATIC_SCRIPT,
            FIGURE_TEMPLATE,
            SCHEMATIC_TEMPLATE,
            RESEARCH_CORE
            / "skills"
            / "publication-figures"
            / "references"
            / "spec.md",
            RESEARCH_CORE
            / "skills"
            / "publication-schematics"
            / "references"
            / "spec.md",
            RESEARCH_CORE
            / "skills"
            / "statistical-audit"
            / "templates"
            / "preregistration.md",
        ]
        for skill in (
            "academic-prose",
            "manuscript-writing",
            "peer-review-rebuttal",
            "publication-figures",
            "publication-schematics",
            "statistical-audit",
        ):
            required.append(RESEARCH_CORE / "skills" / skill / "SKILL.md")
        for path in required:
            self.assertTrue(path.is_file(), f"missing Wave 4 file: {path}")
            self.assertGreater(path.stat().st_size, 0, f"empty Wave 4 file: {path}")

    def test_json_internal_consistency(self) -> None:
        style = self.style
        palette = style["palette"]
        self.assertTrue(palette)
        for name, value in palette.items():
            self.assertRegex(value, r"^#[0-9A-F]{6}$", name)
        self.assertEqual(
            style["width_tokens"],
            ["single", "double"],
        )
        self.assertEqual(
            style["fill_only"],
            ["sky", "yellow"],
        )
        self.assertEqual(
            style["line_series"],
            ["blue", "orange", "green", "purple"],
        )
        self.assertTrue(set(style["fill_only"]) <= set(palette))
        self.assertTrue(set(style["line_series"]) <= set(palette))
        self.assertTrue(
            set(style["fill_only"]).isdisjoint(style["line_series"])
        )
        self.assertNotIn("grid", style["line_series"])
        self.assertNotIn("grid", style["fill_only"])

        presets = style["journal_presets"]
        self.assertTrue(presets)
        for preset, widths in presets.items():
            self.assertIn(f"{preset}", preset)
            for token in style["width_tokens"]:
                key = f"{token}_mm"
                self.assertIn(key, widths)
                self.assertGreater(float(widths[key]), 0.0)

        typography = style["typography"]
        self.assertEqual(
            typography["default_profile"],
            "serif",
        )
        self.assertIn(
            typography["default_profile"],
            typography["profiles"],
        )
        for profile in ("serif", "sans"):
            self.assertIn(profile, typography["profiles"])
            self.assertTrue(typography["profiles"][profile])
        self.assertTrue(typography["sans_allowed_presets"])
        self.assertTrue(
            set(typography["sans_allowed_presets"]) <= set(presets)
        )
        self.assertLessEqual(
            typography["floor_pt"],
            typography["ticks_pt"],
        )
        self.assertLessEqual(
            typography["ticks_pt"],
            typography["base_pt"],
        )
        self.assertLessEqual(
            typography["legend_pt"],
            typography["base_pt"],
        )

        colormaps = style["colormaps"]
        self.assertEqual(colormaps["sequential"], "viridis")
        self.assertEqual(colormaps["diverging"], "RdBu_r")
        self.assertIn("jet", colormaps["banned"])
        self.assertNotIn(
            colormaps["sequential"],
            colormaps["banned"],
        )
        self.assertNotIn(
            colormaps["diverging"],
            colormaps["banned"],
        )

        lines = style["lines"]
        self.assertGreater(lines["line_width"], lines["thin_line_width"])
        self.assertGreater(lines["thin_line_width"], lines["axes_line_width"])
        self.assertGreater(
            lines["axes_line_width"],
            lines["grid_line_width"],
        )
        self.assertTrue(lines["styles"])
        self.assertTrue(lines["markers"])

        layout = style["layout"]
        self.assertEqual(layout["engine"], "constrained")
        allowed = layout["allowed"]
        for layout_name in (
            "1x1",
            "2x1",
            "1x2",
            "2x2",
            "1+2",
            "2+1",
        ):
            self.assertIn(layout_name, allowed)
        for token in ("1x1", "2x1", "1x2", "2x2"):
            self.assertIn(token, layout["grids"])
            self.assertEqual(len(layout["grids"][token]), 2)
        self.assertNotIn("1x3", allowed)
        self.assertNotIn("3x1", allowed)

        export = style["export"]
        self.assertEqual(export["formats"], ["pdf", "png", "svg"])
        self.assertGreaterEqual(export["png_dpi"], 300)
        self.assertTrue(export["fixed_page_box"])
        self.assertFalse(export["bbox_inches_tight"])

    def test_mplstyle_values_match_json(self) -> None:
        expected = {
            key: _mpl_expected(value)
            for key, value in self.style["mplstyle"].items()
        }
        self.assertEqual(set(self.mpl_values), set(expected))
        for key, value in expected.items():
            self.assertEqual(self.mpl_values[key], value, key)

    def test_mplstyle_metadata_matches_json(self) -> None:
        style = self.style
        typography = style["typography"]
        expected: dict[str, str] = {
            "afr-style-version": str(style["version"]),
            "afr-fill-only": ", ".join(style["fill_only"]),
            "afr-fonts-serif": ", ".join(typography["profiles"]["serif"]),
            "afr-fonts-sans": ", ".join(typography["profiles"]["sans"]),
            "afr-colormap-sequential": style["colormaps"]["sequential"],
            "afr-colormap-diverging": style["colormaps"]["diverging"],
            "afr-colormap-banned": ", ".join(
                style["colormaps"]["banned"]
            ),
            "afr-layouts": ", ".join(style["layout"]["allowed"]),
        }
        for name, value in style["palette"].items():
            expected[f"afr-palette-{name}"] = value
        for preset, widths in style["journal_presets"].items():
            for token in style["width_tokens"]:
                key = f"afr-preset-{preset}-{token}-mm"
                expected[key] = str(float(widths[f"{token}_mm"]))
        for key, value in expected.items():
            self.assertIn(key, self.mpl_headers, key)
            self.assertEqual(self.mpl_headers[key], value, key)
        self.assertIn("afr-widths-note", self.mpl_headers)

    def test_tex_metadata_colors_and_macros_match_json(self) -> None:
        style = self.style
        typography = style["typography"]
        expected_headers: dict[str, str] = {
            "afr-style-version": str(style["version"]),
            "afr-fonts-serif": ", ".join(typography["profiles"]["serif"]),
            "afr-fonts-sans": ", ".join(typography["profiles"]["sans"]),
            "afr-colormap-sequential": style["colormaps"]["sequential"],
            "afr-colormap-diverging": style["colormaps"]["diverging"],
            "afr-colormap-banned": ", ".join(
                style["colormaps"]["banned"]
            ),
            "afr-layouts": ", ".join(style["layout"]["allowed"]),
        }
        for name, value in style["palette"].items():
            expected_headers[f"afr-palette-{name}"] = value
        for preset, widths in style["journal_presets"].items():
            for token in style["width_tokens"]:
                key = f"afr-preset-{preset}-{token}-mm"
                expected_headers[key] = str(float(widths[f"{token}_mm"]))
        for key, value in expected_headers.items():
            self.assertIn(key, self.tex_headers, key)
            self.assertEqual(self.tex_headers[key], value, key)

        expected_colors = {
            f"afr{name.capitalize()}": value.lstrip("#").upper()
            for name, value in style["palette"].items()
        }
        self.assertEqual(self.tex_colors, expected_colors)

        macros = self.tex_macros
        self.assertEqual(
            macros["afrseriffont"],
            typography["profiles"]["serif"][0],
        )
        self.assertEqual(
            macros["afrseriffallback"],
            typography["profiles"]["serif"][1],
        )
        self.assertEqual(
            macros["afrfontsansname"],
            ", ".join(typography["profiles"]["sans"]),
        )

        numeric_macros = {
            "afrfontbase": typography["base_pt"],
            "afrfontticks": typography["ticks_pt"],
            "afrfontlegend": typography["legend_pt"],
            "afrfontfloor": typography["floor_pt"],
            "afrlinewidth": style["lines"]["line_width"],
            "afrthinwidth": style["lines"]["thin_line_width"],
            "afraxeswidth": style["lines"]["axes_line_width"],
            "afrgridwidth": style["lines"]["grid_line_width"],
            "afrmarkersize": style["lines"]["marker_size"],
            "afrcapsize": style["lines"]["errorbar_capsize"],
            "afrtickwidth": style["lines"]["tick_width"],
            "afrticklength": style["lines"]["tick_length"],
            "afrgridstep": style["canvas"]["schematic_grid_mm"],
            "afrmargin": style["canvas"]["schematic_margin_mm"],
        }
        for macro, expected in numeric_macros.items():
            self.assertIn(macro, macros, macro)
            self.assertAlmostEqual(
                macro_number(macros[macro]),
                float(expected),
                msg=macro,
            )
        for preset, widths in style["journal_presets"].items():
            for token in style["width_tokens"]:
                macro = (
                    f"afrwidth{preset}{token.capitalize()}"
                ).lower()
                self.assertIn(macro, macros, macro)
                self.assertAlmostEqual(
                    macro_number(macros[macro]),
                    float(widths[f"{token}_mm"]),
                    msg=macro,
                )

        self.assertIn("\\IfFontExistsTF{STIX Two Text}", self.tex_text)
        self.assertIn("\\setmainfont{STIX Two Text}", self.tex_text)
        self.assertIn(
            "Required font STIX Two Text or STIX not found",
            self.tex_text,
        )
        self.assertNotIn("\\setmainfont{Arial}", self.tex_text)
        for style_name in (
            "afrProcess",
            "afrStore",
            "afrInput",
            "afrBoundary",
            "afrArrow",
            "afrGridLine",
        ):
            self.assertIn(style_name, self.tex_text)

    def test_mplstyle_rc_invariants_match_json(self) -> None:
        style = self.style
        mpl = style["mplstyle"]
        typography = style["typography"]
        lines = style["lines"]
        palette = style["palette"]
        self.assertEqual(mpl["font.size"], typography["base_pt"])
        self.assertEqual(mpl["axes.labelsize"], typography["base_pt"])
        self.assertEqual(mpl["axes.titlesize"], typography["base_pt"])
        self.assertEqual(mpl["figure.titlesize"], typography["base_pt"])
        self.assertEqual(mpl["xtick.labelsize"], typography["ticks_pt"])
        self.assertEqual(mpl["ytick.labelsize"], typography["ticks_pt"])
        self.assertEqual(mpl["legend.fontsize"], typography["legend_pt"])
        self.assertEqual(mpl["axes.linewidth"], lines["axes_line_width"])
        self.assertEqual(mpl["lines.linewidth"], lines["line_width"])
        self.assertEqual(mpl["lines.markersize"], lines["marker_size"])
        self.assertEqual(mpl["grid.linewidth"], lines["grid_line_width"])
        self.assertEqual(mpl["grid.color"], palette["grid"])
        self.assertEqual(mpl["xtick.major.width"], lines["tick_width"])
        self.assertEqual(mpl["ytick.major.width"], lines["tick_width"])
        self.assertEqual(mpl["xtick.major.size"], lines["tick_length"])
        self.assertEqual(mpl["ytick.major.size"], lines["tick_length"])
        self.assertEqual(
            mpl["errorbar.capsize"],
            lines["errorbar_capsize"],
        )
        for key in (
            "axes.edgecolor",
            "axes.labelcolor",
            "text.color",
            "xtick.color",
            "ytick.color",
        ):
            self.assertEqual(mpl[key], palette["ink"], key)
        self.assertEqual(
            mpl["font.serif"],
            ", ".join(typography["profiles"]["serif"]),
        )
        self.assertEqual(
            mpl["font.sans-serif"],
            ", ".join(typography["profiles"]["sans"]),
        )
        self.assertEqual(mpl["mathtext.fontset"], typography["math_fontset"])
        self.assertEqual(mpl["pdf.fonttype"], typography["pdf_fonttype"])
        self.assertEqual(mpl["ps.fonttype"], typography["ps_fonttype"])
        self.assertEqual(mpl["svg.fonttype"], typography["svg_fonttype"])
        self.assertEqual(
            mpl["image.cmap"],
            style["colormaps"]["sequential"],
        )
        self.assertEqual(mpl["savefig.dpi"], style["export"]["png_dpi"])
        self.assertEqual(mpl["figure.dpi"], style["export"]["png_dpi"])
        self.assertEqual(mpl["savefig.bbox"], "standard")
        self.assertFalse(mpl["axes.grid"])
        self.assertFalse(mpl["axes.spines.top"])
        self.assertFalse(mpl["axes.spines.right"])


class PaletteContrastTests(unittest.TestCase):
    """Verify palette contrast and mplstyle cycle selection."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.style = read_style()

    def test_palette_contrast_ratios(self) -> None:
        expected = {
            "ink": 17.404,
            "blue": 5.185,
            "orange": 3.867,
            "green": 3.421,
            "purple": 3.061,
            "sky": 2.307,
            "yellow": 1.322,
            "gray": 4.834,
            "grid": 1.238,
        }
        palette = self.style["palette"]
        self.assertEqual(set(palette), set(expected))
        for name, ratio in expected.items():
            actual = contrast_ratio(palette[name], "#FFFFFF")
            self.assertAlmostEqual(
                actual,
                ratio,
                delta=0.001,
                msg=name,
            )

    def test_line_and_text_colors_meet_wcag(self) -> None:
        palette = self.style["palette"]
        for name in ("ink", "blue", "orange", "green", "purple", "gray"):
            ratio = contrast_ratio(palette[name], "#FFFFFF")
            self.assertGreaterEqual(ratio, 3.0, name)
        ink_ratio = contrast_ratio(palette["ink"], "#FFFFFF")
        self.assertGreaterEqual(ink_ratio, 7.0)
        for name in self.style["line_series"]:
            ratio = contrast_ratio(palette[name], "#FFFFFF")
            self.assertGreaterEqual(ratio, 3.0, name)

    def test_fill_only_colors_stay_out_of_line_series(self) -> None:
        palette = self.style["palette"]
        self.assertEqual(set(self.style["fill_only"]), {"sky", "yellow"})
        for name in self.style["fill_only"]:
            ratio = contrast_ratio(palette[name], "#FFFFFF")
            self.assertLess(ratio, 3.0, name)
            self.assertNotIn(name, self.style["line_series"])
        self.assertNotIn("grid", self.style["line_series"])
        self.assertNotIn("grid", self.style["fill_only"])
        grid_ratio = contrast_ratio(palette["grid"], "#FFFFFF")
        self.assertLess(grid_ratio, 3.0)

    def test_mplstyle_prop_cycle_matches_line_series(self) -> None:
        headers, values = parse_mplstyle(MPLSTYLE_PATH)
        self.assertIn("afr-palette-blue", headers)
        cycle = values["axes.prop_cycle"]
        colors = [
            found.upper()
            for found in re.findall(r"#[0-9A-Fa-f]{6}", cycle)
        ]
        expected = [
            self.style["palette"][name].upper()
            for name in self.style["line_series"]
        ]
        self.assertEqual(colors, expected)
        for name in self.style["fill_only"]:
            self.assertNotIn(
                self.style["palette"][name].upper(),
                colors,
            )
        self.assertNotIn(
            self.style["palette"]["grid"].upper(),
            colors,
        )


class FigureStyleHelpersTests(unittest.TestCase):
    """Exercise figure_style helpers with fake or blocked matplotlib."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = load_module(FIG_STYLE_SCRIPT, "afr_figure_style_test")
        cls.style = read_style()

    def test_load_style_errors_and_default(self) -> None:
        self.assertEqual(self.mod.load_style(), self.style)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            invalid = root / "list.json"
            invalid.write_text("[]\n", encoding="utf-8")
            with self.assertRaisesRegex(
                ValueError,
                "not a JSON object",
            ):
                self.mod.load_style(invalid)
            broken = root / "broken.json"
            broken.write_text("{broken\n", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                self.mod.load_style(broken)
            with self.assertRaises(FileNotFoundError):
                self.mod.load_style(root / "missing.json")

    def test_preset_width_mm_lookup_and_errors(self) -> None:
        for preset, widths in self.style["journal_presets"].items():
            for token in self.style["width_tokens"]:
                actual = self.mod.preset_width_mm(preset, token)
                expected = float(widths[f"{token}_mm"])
                self.assertEqual(actual, expected)
        with self.assertRaisesRegex(
            ValueError,
            "unknown journal preset",
        ):
            self.mod.preset_width_mm("missing", "single", self.style)
        with self.assertRaisesRegex(
            ValueError,
            "unknown width token",
        ):
            self.mod.preset_width_mm("default", "triple", self.style)
        custom = {
            "journal_presets": {"tiny": {"single_mm": 10.0}},
            "width_tokens": ["single", "double"],
        }
        with self.assertRaisesRegex(ValueError, "has no 'double_mm' width"):
            self.mod.preset_width_mm("tiny", "double", custom)

    def test_select_font_family_prefers_candidate_order(self) -> None:
        picked = self.mod.select_font_family(
            ["STIX Two Text", "STIX"],
            ["STIX"],
            profile="serif",
        )
        self.assertEqual(picked, "STIX")
        picked = self.mod.select_font_family(
            ["STIX Two Text", "STIX"],
            {"STIX", "STIX Two Text"},
            profile="serif",
        )
        self.assertEqual(picked, "STIX Two Text")
        with self.assertRaises(RuntimeError) as caught:
            self.mod.select_font_family(
                ["Helvetica", "Arial"],
                ["Comic Sans"],
                profile="sans",
            )
        message = str(caught.exception)
        self.assertIn("required sans font not found", message)
        self.assertIn("tried: Helvetica, Arial", message)
        self.assertIn("Silent font fallback is disabled.", message)

    def test_series_style_cycles_and_validates(self) -> None:
        lines = self.style["lines"]
        names = self.style["line_series"]
        palette = self.style["palette"]
        markers = lines["markers"]
        linestyles = lines["styles"]
        for index in range(10):
            result = self.mod.series_style(index, self.style)
            expected = {
                "color": palette[names[index % len(names)]],
                "marker": markers[index % len(markers)],
                "linestyle": linestyles[index % len(linestyles)],
                "linewidth": float(lines["line_width"]),
                "markersize": float(lines["marker_size"]),
            }
            self.assertEqual(result, expected, index)
        for bad in (-1, True, 1.5, "0"):
            with self.subTest(index=bad):
                with self.assertRaises(ValueError):
                    self.mod.series_style(bad, self.style)
        with self.assertRaisesRegex(ValueError, "integer"):
            self.mod.series_style(True, self.style)
        with self.assertRaisesRegex(ValueError, "non-negative"):
            self.mod.series_style(-2, self.style)
        with self.assertRaisesRegex(ValueError, "no line_series"):
            self.mod.series_style(
                0,
                {"palette": {}, "line_series": [], "lines": {}},
            )
        with self.assertRaisesRegex(ValueError, "missing from palette"):
            self.mod.series_style(
                0,
                {
                    "palette": {},
                    "line_series": ["blue"],
                    "lines": {"markers": ["o"], "styles": ["-"]},
                },
            )
        with self.assertRaisesRegex(ValueError, "non-empty markers"):
            self.mod.series_style(
                0,
                {
                    "palette": {"blue": "#000000"},
                    "line_series": ["blue"],
                    "lines": {"markers": [], "styles": ["-"]},
                },
            )
        with self.assertRaisesRegex(ValueError, "non-empty markers"):
            self.mod.series_style(
                0,
                {
                    "palette": {"blue": "#000000"},
                    "line_series": ["blue"],
                    "lines": {"markers": ["o"], "styles": []},
                },
            )

    def test_validation_runs_before_matplotlib_import(self) -> None:
        blocked = {
            "matplotlib": None,
            "matplotlib.pyplot": None,
            "matplotlib.font_manager": None,
        }
        with mock.patch.dict(sys.modules, blocked):
            with self.assertRaisesRegex(
                ValueError,
                "unknown journal preset",
            ):
                with self.mod.style_context(preset="missing"):
                    pass
            with self.assertRaisesRegex(
                ValueError,
                "unknown typography profile",
            ):
                with self.mod.style_context(profile="missing"):
                    pass
            with self.assertRaisesRegex(
                ValueError,
                "sans typography is allowed only",
            ):
                with self.mod.style_context(preset="default", profile="sans"):
                    pass
            with self.assertRaisesRegex(
                RuntimeError,
                "matplotlib is required to render or style figures",
            ):
                with self.mod.style_context(preset="nature", profile="sans"):
                    pass

            width_cases = [
                ("missing", "single", "serif", "1x1"),
                ("default", "wide", "serif", "1x1"),
                ("default", 0, "serif", "1x1"),
                ("default", -1, "serif", "1x1"),
                ("default", True, "serif", "1x1"),
            ]
            for preset, width, profile, layout in width_cases:
                with self.subTest(width=width):
                    with self.assertRaises(ValueError):
                        self.mod.new_figure(
                            width,
                            60.0,
                            preset=preset,
                            profile=profile,
                            layout=layout,
                        )
            for height in (0, -5, True, "60"):
                with self.subTest(height=height):
                    with self.assertRaises(ValueError):
                        self.mod.new_figure("single", height)
            with self.assertRaisesRegex(
                ValueError,
                "layout '1x3' is not allowed",
            ):
                self.mod.new_figure("single", 60.0, layout="1x3")
            with self.assertRaisesRegex(
                RuntimeError,
                "matplotlib is required to create figures",
            ):
                self.mod.new_figure("single", 60.0)

    def test_style_context_with_fake_matplotlib(self) -> None:
        entered: list[dict[str, Any]] = []
        exited: list[bool] = []
        cycler_calls: list[dict[str, Any]] = []

        class FakeCycler:
            def __init__(self, kwargs: dict[str, Any]) -> None:
                self.kwargs = kwargs

        def cycler(**kwargs: Any) -> FakeCycler:
            cycler_calls.append(kwargs)
            return FakeCycler(kwargs)

        @contextlib.contextmanager
        def rc_context(rc: dict[str, Any]) -> Any:
            entered.append(dict(rc))
            try:
                yield
            finally:
                exited.append(True)

        fake_mpl = types.ModuleType("matplotlib")
        fake_mpl.cycler = cycler
        fake_mpl.rc_context = rc_context
        font_manager = types.ModuleType("matplotlib.font_manager")
        font_manager.fontManager = types.SimpleNamespace(
            ttflist=[
                types.SimpleNamespace(name="STIX"),
                types.SimpleNamespace(name="STIX Two Text"),
                types.SimpleNamespace(name="Helvetica"),
                types.SimpleNamespace(name="Arial"),
            ]
        )
        fake_mpl.font_manager = font_manager
        modules = {
            "matplotlib": fake_mpl,
            "matplotlib.font_manager": font_manager,
        }
        with mock.patch.dict(sys.modules, modules):
            with self.mod.style_context(
                preset="default",
                profile="serif",
            ) as info:
                self.assertEqual(info["preset"], "default")
                self.assertEqual(info["profile"], "serif")
                self.assertEqual(info["font"], "STIX Two Text")
                self.assertEqual(info["style"], self.style)
            self.assertEqual(len(entered), 1)
            self.assertEqual(exited, [True])
            rc = entered[0]
            overridden = {
                "axes.prop_cycle",
                "font.family",
                "font.serif",
                "font.sans-serif",
            }
            for key, value in self.style["mplstyle"].items():
                if key in overridden:
                    continue
                self.assertEqual(rc[key], value, key)
            self.assertEqual(rc["font.family"], "serif")
            self.assertEqual(
                rc["font.serif"],
                self.style["typography"]["profiles"]["serif"],
            )
            self.assertEqual(
                rc["font.sans-serif"],
                self.style["mplstyle"]["font.sans-serif"],
            )
            self.assertEqual(len(cycler_calls), 1)
            expected_cycle = [
                self.style["palette"][name]
                for name in self.style["line_series"]
            ]
            self.assertEqual(
                cycler_calls[0]["color"],
                expected_cycle,
            )
            prop_cycle = rc["axes.prop_cycle"]
            self.assertIsInstance(prop_cycle, FakeCycler)
            self.assertEqual(
                prop_cycle.kwargs["color"],
                expected_cycle,
            )

            with self.mod.style_context(
                preset="nature",
                profile="sans",
            ) as info:
                self.assertEqual(info["font"], "Helvetica")
            self.assertEqual(len(entered), 2)
            rc_sans = entered[1]
            self.assertEqual(rc_sans["font.family"], "sans")
            self.assertEqual(
                rc_sans["font.sans-serif"],
                self.style["typography"]["profiles"]["sans"],
            )
            self.assertEqual(
                rc_sans["font.serif"],
                self.style["mplstyle"]["font.serif"],
            )

        missing_fonts = types.ModuleType("matplotlib")
        missing_fonts.cycler = cycler
        missing_fonts.rc_context = rc_context
        missing_manager = types.ModuleType("matplotlib.font_manager")
        missing_manager.fontManager = types.SimpleNamespace(
            ttflist=[types.SimpleNamespace(name="Comic Sans")]
        )
        missing_fonts.font_manager = missing_manager
        modules = {
            "matplotlib": missing_fonts,
            "matplotlib.font_manager": missing_manager,
        }
        with mock.patch.dict(sys.modules, modules):
            with self.assertRaisesRegex(
                RuntimeError,
                "required serif font not found",
            ):
                with self.mod.style_context():
                    pass
        self.assertEqual(len(entered), 2)

    def test_new_figure_layouts_and_dimensions(self) -> None:
        class FakeGrid:
            def __init__(self, rows: int, cols: int) -> None:
                self.rows = rows
                self.cols = cols

            def __getitem__(self, key: Any) -> tuple[Any, ...]:
                if not isinstance(key, tuple):
                    return (self.rows, self.cols, key)
                row, col = key
                return (self.rows, self.cols, row, col)

        class FakeAxes:
            pass

        class FakeFigure:
            def __init__(
                self,
                figsize: tuple[float, float],
                dpi: int,
                layout: str,
            ) -> None:
                self.figsize = figsize
                self.dpi = dpi
                self.layout = layout
                self.grids: list[tuple[int, int]] = []
                self.axes_specs: list[tuple[Any, ...]] = []

            def add_gridspec(self, rows: int, cols: int) -> FakeGrid:
                self.grids.append((rows, cols))
                return FakeGrid(rows, cols)

            def add_subplot(self, spec: Any) -> FakeAxes:
                self.axes_specs.append(spec)
                return FakeAxes()

        created: list[FakeFigure] = []
        calls: list[dict[str, Any]] = []

        def figure(
            figsize: tuple[float, float],
            dpi: int,
            layout: str,
        ) -> FakeFigure:
            calls.append(
                {"figsize": figsize, "dpi": dpi, "layout": layout}
            )
            fig = FakeFigure(figsize, dpi, layout)
            created.append(fig)
            return fig

        fake_plt = types.ModuleType("matplotlib.pyplot")
        fake_plt.figure = figure
        fake_mpl = types.ModuleType("matplotlib")
        fake_mpl.pyplot = fake_plt
        modules = {
            "matplotlib": fake_mpl,
            "matplotlib.pyplot": fake_plt,
        }
        layouts = {
            "1x1": (
                (1, 1),
                [(1, 1, 0, 0)],
            ),
            "2x1": (
                (2, 1),
                [(2, 1, 0, 0), (2, 1, 1, 0)],
            ),
            "1x2": (
                (1, 2),
                [(1, 2, 0, 0), (1, 2, 0, 1)],
            ),
            "2x2": (
                (2, 2),
                [
                    (2, 2, 0, 0),
                    (2, 2, 0, 1),
                    (2, 2, 1, 0),
                    (2, 2, 1, 1),
                ],
            ),
            "1+2": (
                (2, 2),
                [
                    (2, 2, 0, slice(None)),
                    (2, 2, 1, 0),
                    (2, 2, 1, 1),
                ],
            ),
            "2+1": (
                (2, 2),
                [
                    (2, 2, 0, 0),
                    (2, 2, 0, 1),
                    (2, 2, 1, slice(None)),
                ],
            ),
        }
        with mock.patch.dict(sys.modules, modules):
            for layout, (grid_dims, expected_specs) in layouts.items():
                with self.subTest(layout=layout):
                    fig, axes = self.mod.new_figure(
                        "single",
                        60.0,
                        layout=layout,
                    )
                    self.assertIs(fig, created[-1])
                    self.assertEqual(fig.grids, [grid_dims])
                    self.assertEqual(fig.axes_specs, expected_specs)
                    self.assertEqual(len(axes), len(expected_specs))
                    for item in axes:
                        self.assertIsInstance(item, FakeAxes)
                    call = calls[-1]
                    self.assertEqual(call["dpi"], 300)
                    self.assertEqual(call["layout"], "constrained")
                    self.assertAlmostEqual(
                        call["figsize"][0],
                        89.0 / 25.4,
                    )
                    self.assertAlmostEqual(
                        call["figsize"][1],
                        60.0 / 25.4,
                    )

            fig, axes = self.mod.new_figure(
                "double",
                50.0,
                preset="aps",
                layout="1x2",
            )
            self.assertEqual(len(axes), 2)
            self.assertEqual(
                fig.grids,
                [(1, 2)],
            )
            self.assertAlmostEqual(
                calls[-1]["figsize"][0],
                172.0 / 25.4,
            )
            self.assertAlmostEqual(
                calls[-1]["figsize"][1],
                50.0 / 25.4,
            )

            fig, axes = self.mod.new_figure(100, 40.0)
            self.assertEqual(len(axes), 1)
            self.assertAlmostEqual(
                calls[-1]["figsize"][0],
                100.0 / 25.4,
            )
            self.assertAlmostEqual(
                calls[-1]["figsize"][1],
                40.0 / 25.4,
            )

            bad_style = read_style()
            bad_style["layout"]["allowed"].append("3x1")
            with mock.patch.object(
                self.mod,
                "load_style",
                return_value=bad_style,
            ):
                with self.assertRaisesRegex(
                    ValueError,
                    "has no grid definition",
                ):
                    self.mod.new_figure("single", 60.0, layout="3x1")

    def test_panel_tag_arguments_and_validation(self) -> None:
        class FakeAxes:
            def __init__(self) -> None:
                self.transAxes = object()
                self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

            def text(self, *args: Any, **kwargs: Any) -> str:
                self.calls.append((args, kwargs))
                return "text-artist"

        custom = read_style()
        custom["typography"]["base_pt"] = 9.5
        axes = FakeAxes()
        result = self.mod.panel_tag(axes, " a ", custom)
        self.assertEqual(result, "text-artist")
        self.assertEqual(len(axes.calls), 1)
        args, kwargs = axes.calls[0]
        self.assertEqual(args, (-0.02, 1.02, "(a)"))
        self.assertEqual(
            kwargs,
            {
                "transform": axes.transAxes,
                "ha": "right",
                "va": "bottom",
                "fontsize": 9.5,
                "fontweight": "bold",
            },
        )
        for bad in ("", "   ", None, 3):
            with self.subTest(label=bad):
                with self.assertRaisesRegex(
                    ValueError,
                    "non-empty string",
                ):
                    self.mod.panel_tag(FakeAxes(), bad)

    def test_save_figure_pdf_png_dedup_and_validation(self) -> None:
        class FakeFigure:
            def __init__(self, touch: bool = False) -> None:
                self.calls: list[tuple[Path, dict[str, Any]]] = []
                self.touch = touch

            def savefig(self, path: Path, **kwargs: Any) -> None:
                target = Path(path)
                self.calls.append((target, kwargs))
                if self.touch:
                    target.write_text("fake", encoding="utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_stem = root / "nested" / "figure.png"
            fig = FakeFigure()
            with mock.patch.object(
                self.mod.shutil,
                "which",
                side_effect=AssertionError("unexpected converter lookup"),
            ):
                outputs = self.mod.save_figure(
                    fig,
                    out_stem,
                    formats=["png", "pdf", "png"],
                )
            self.assertEqual(list(outputs), ["png", "pdf"])
            self.assertEqual(outputs["png"], root / "nested" / "figure.png")
            self.assertEqual(outputs["pdf"], root / "nested" / "figure.pdf")
            self.assertTrue((root / "nested").is_dir())
            self.assertEqual(len(fig.calls), 2)
            first_path, first_kwargs = fig.calls[0]
            second_path, second_kwargs = fig.calls[1]
            self.assertEqual(first_path, outputs["pdf"])
            self.assertEqual(first_kwargs, {"format": "pdf"})
            self.assertEqual(second_path, outputs["png"])
            self.assertEqual(
                second_kwargs,
                {"dpi": 300, "format": "png"},
            )
            self.assertNotIn("bbox_inches", first_kwargs)
            self.assertNotIn("bbox_inches", second_kwargs)

            single = root / "single.PDF"
            fig = FakeFigure()
            with mock.patch.object(
                self.mod.shutil,
                "which",
                side_effect=AssertionError("unexpected converter lookup"),
            ):
                outputs = self.mod.save_figure(
                    fig,
                    single,
                    formats="pdf",
                )
            self.assertEqual(outputs, {"pdf": root / "single.pdf"})
            self.assertEqual(
                fig.calls,
                [(root / "single.pdf", {"format": "pdf"})],
            )

            fig = FakeFigure()
            for bad in ([], ["jpg"], [123], ["pdf", "jpg"], ""):
                with self.subTest(formats=bad):
                    with self.assertRaises(ValueError):
                        self.mod.save_figure(
                            fig,
                            root / "bad",
                            formats=bad,
                        )
            self.assertEqual(fig.calls, [])

            with mock.patch.object(
                self.mod.shutil,
                "which",
                return_value=None,
            ):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "pdftocairo is required for SVG export",
                ):
                    self.mod.save_figure(
                        fig,
                        root / "nosvg",
                        formats=["pdf", "svg"],
                    )
            self.assertEqual(fig.calls, [])

    def test_save_figure_svg_uses_pdf_and_temp_files(self) -> None:
        class FakeFigure:
            def __init__(self) -> None:
                self.calls: list[tuple[Path, dict[str, Any]]] = []

            def savefig(self, path: Path, **kwargs: Any) -> None:
                target = Path(path)
                self.calls.append((target, kwargs))
                target.write_text("fake", encoding="utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fig = FakeFigure()
            stem = root / "out" / "figure.png"
            with mock.patch.object(
                self.mod.shutil,
                "which",
                return_value="/fake/pdftocairo",
            ) as which_mock:
                with mock.patch.object(
                    self.mod,
                    "_run_pdftocairo",
                ) as run_mock:
                    outputs = self.mod.save_figure(
                        fig,
                        stem,
                        formats=["pdf", "svg", "pdf"],
                    )
            which_mock.assert_called_once_with("pdftocairo")
            self.assertEqual(list(outputs), ["pdf", "svg"])
            pdf_path = root / "out" / "figure.pdf"
            svg_path = root / "out" / "figure.svg"
            self.assertEqual(outputs["pdf"], pdf_path)
            self.assertEqual(outputs["svg"], svg_path)
            self.assertEqual(
                fig.calls,
                [(pdf_path, {"format": "pdf"})],
            )
            run_mock.assert_called_once_with(
                "/fake/pdftocairo",
                pdf_path,
                svg_path,
            )

            captured: dict[str, Any] = {}

            def fake_convert(
                converter: str,
                pdf_path_arg: Path,
                svg_path_arg: Path,
            ) -> None:
                captured["converter"] = converter
                captured["pdf_path"] = Path(pdf_path_arg)
                captured["had_pdf"] = Path(pdf_path_arg).is_file()
                captured["had_parent"] = Path(pdf_path_arg).parent.is_dir()
                Path(svg_path_arg).write_text("<svg/>", encoding="utf-8")

            fig = FakeFigure()
            svg_only_stem = root / "only" / "figure"
            with mock.patch.object(
                self.mod.shutil,
                "which",
                return_value="/fake/pdftocairo",
            ):
                with mock.patch.object(
                    self.mod,
                    "_run_pdftocairo",
                    side_effect=fake_convert,
                ):
                    outputs = self.mod.save_figure(
                        fig,
                        svg_only_stem,
                        formats=["svg"],
                    )
            self.assertEqual(list(outputs), ["svg"])
            self.assertEqual(
                outputs["svg"],
                root / "only" / "figure.svg",
            )
            self.assertTrue(outputs["svg"].is_file())
            self.assertEqual(captured["converter"], "/fake/pdftocairo")
            self.assertTrue(captured["had_pdf"])
            self.assertTrue(captured["had_parent"])
            temp_pdf = captured["pdf_path"]
            self.assertEqual(temp_pdf.name, "figure.pdf")
            self.assertFalse(temp_pdf.exists())
            self.assertFalse(temp_pdf.parent.exists())
            self.assertEqual(len(fig.calls), 1)
            saved_path, saved_kwargs = fig.calls[0]
            self.assertEqual(saved_path, temp_pdf)
            self.assertEqual(saved_kwargs, {"format": "pdf"})
            self.assertFalse(
                (root / "only" / "figure.pdf").exists()
            )

    def test_run_pdftocairo_success_and_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "figure.pdf"
            pdf.write_bytes(b"%PDF-1.4\n")
            svg = root / "figure.svg"

            def fake_run(
                argv: list[str],
                **kwargs: Any,
            ) -> Any:
                Path(argv[-1]).write_text("<svg/>", encoding="utf-8")
                return types.SimpleNamespace(
                    returncode=0,
                    stdout="",
                    stderr="",
                )

            with mock.patch.object(
                self.mod.subprocess,
                "run",
                side_effect=fake_run,
            ) as run_mock:
                self.mod._run_pdftocairo(
                    "/bin/pdftocairo",
                    pdf,
                    svg,
                )
            run_mock.assert_called_once_with(
                [
                    "/bin/pdftocairo",
                    "-svg",
                    str(pdf),
                    str(svg),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertTrue(svg.is_file())

            cases = [
                (
                    types.SimpleNamespace(
                        returncode=2,
                        stdout="",
                        stderr="broken output",
                    ),
                    r"exit code 2: broken output",
                ),
                (
                    types.SimpleNamespace(
                        returncode=1,
                        stdout="stdout detail",
                        stderr="",
                    ),
                    r"exit code 1: stdout detail",
                ),
            ]
            for result, pattern in cases:
                with self.subTest(pattern=pattern):
                    with mock.patch.object(
                        self.mod.subprocess,
                        "run",
                        return_value=result,
                    ):
                        with self.assertRaisesRegex(RuntimeError, pattern):
                            self.mod._run_pdftocairo(
                                "pdftocairo",
                                pdf,
                                root / "failed.svg",
                            )

            missing_svg = root / "missing.svg"
            with mock.patch.object(
                self.mod.subprocess,
                "run",
                return_value=types.SimpleNamespace(
                    returncode=0,
                    stdout="",
                    stderr="",
                ),
            ):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "produced an empty SVG",
                ):
                    self.mod._run_pdftocairo(
                        "pdftocairo",
                        pdf,
                        missing_svg,
                    )

            empty_svg = root / "empty.svg"
            empty_svg.write_text("", encoding="utf-8")
            with mock.patch.object(
                self.mod.subprocess,
                "run",
                return_value=types.SimpleNamespace(
                    returncode=0,
                    stdout="",
                    stderr="",
                ),
            ):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "produced an empty SVG",
                ):
                    self.mod._run_pdftocairo(
                        "pdftocairo",
                        pdf,
                        empty_svg,
                    )


class FigureLinterTests(unittest.TestCase):
    """Verify the AST figure linter rules, waivers, and CLI."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = load_module(CHECK_FIGURE_SCRIPT, "afr_check_figure_test")
        cls.style = read_style()
        cls.template_source = FIGURE_TEMPLATE.read_text(encoding="utf-8")

    def _base(self, extra: str = "", spec: str | None = None) -> str:
        spec_line = (
            spec
            if spec is not None
            else 'FIGURE_SPEC = {"dual_axes": False}'
        )
        parts = [
            "from figure_style import new_figure, save_figure, style_context",
            spec_line,
            "with style_context():",
            '    fig, axes = new_figure("single", 60.0)',
            '    save_figure(fig, "out")',
        ]
        if extra:
            parts.append(extra)
        return "\n".join(parts) + "\n"

    def _lint(self, source: str) -> dict[str, Any]:
        return self.mod.lint_source(source, self.style)

    def _rules(self, source: str) -> list[str]:
        return [item["rule"] for item in self._lint(source)["errors"]]

    def test_template_is_clean(self) -> None:
        report = self.mod.lint_file(FIGURE_TEMPLATE, self.style)
        self.assertEqual(report["path"], str(FIGURE_TEMPLATE))
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["waivers"], [])
        self.assertEqual(self._lint(self.template_source)["errors"], [])

    def test_cli_json_text_directory_and_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clean = root / "clean.py"
            clean.write_text(self.template_source, encoding="utf-8")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = self.mod.main([str(clean), "--json"])
            self.assertEqual(rc, 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(
                set(report),
                {
                    "ok",
                    "files",
                    "errors",
                    "waivers",
                    "error_count",
                    "waiver_count",
                },
            )
            self.assertTrue(report["ok"])
            self.assertEqual(report["files"], [str(clean)])
            self.assertEqual(report["errors"], [])
            self.assertEqual(report["waivers"], [])
            self.assertEqual(report["error_count"], 0)
            self.assertEqual(report["waiver_count"], 0)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = self.mod.main([str(clean)])
            self.assertEqual(rc, 0)
            self.assertIn(
                "OK: 1 file(s) clean, 0 waiver(s)",
                buf.getvalue(),
            )

            bad_dir = root / "project"
            pycache = bad_dir / "__pycache__"
            pycache.mkdir(parents=True)
            nested = bad_dir / "sub"
            nested.mkdir()
            bad_a = bad_dir / "a.py"
            bad_a.write_text("def broken(:\n", encoding="utf-8")
            clean_nested = nested / "clean.py"
            shutil.copy(clean, clean_nested)
            bad_z = bad_dir / "z.py"
            bad_z.write_text("x = 1\n", encoding="utf-8")
            ignored = pycache / "ignored.py"
            ignored.write_text("def broken(:\n", encoding="utf-8")

            targets = self.mod.collect_targets([str(bad_dir)])
            self.assertEqual(
                targets,
                [bad_a, clean_nested, bad_z],
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = self.mod.main([str(bad_dir), "--json"])
            self.assertEqual(rc, 1)
            report = json.loads(buf.getvalue())
            self.assertFalse(report["ok"])
            self.assertEqual(
                report["files"],
                [str(bad_a), str(clean_nested), str(bad_z)],
            )
            self.assertEqual(
                report["error_count"],
                len(report["errors"]),
            )
            self.assertGreaterEqual(report["error_count"], 2)
            for error in report["errors"]:
                self.assertNotIn("ignored.py", error["path"])
                self.assertIn("path", error)
                self.assertIn("line", error)
                self.assertIn("message", error)
            rules_a = [
                item["rule"]
                for item in report["errors"]
                if item["path"] == str(bad_a)
            ]
            self.assertEqual(rules_a, ["SYNTAX"])

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = self.mod.main([str(bad_dir)])
            self.assertEqual(rc, 1)
            text = buf.getvalue()
            self.assertIn(f"{bad_a}:1: SYNTAX:", text)
            self.assertNotIn("ignored.py", text)
            self.assertNotIn("OK:", text)

    def test_parse_waivers_and_finish_sorting(self) -> None:
        source = "\n".join(
            [
                "# afr-style-waiver: COLOR_LITERAL - reason one",
                "# afr-style-waiver: COLOR_LITERAL - reason two",
                "# afr-style-waiver: broken line",
            ]
        ) + "\n"
        waivers, malformed = self.mod.scan_waivers(source)
        self.assertEqual(len(waivers), 2)
        self.assertEqual(waivers[0]["line"], 1)
        self.assertEqual(waivers[0]["rule"], "COLOR_LITERAL")
        self.assertEqual(waivers[0]["reason"], "reason one")
        self.assertEqual(waivers[1]["line"], 2)
        self.assertEqual(len(malformed), 1)
        self.assertEqual(malformed[0]["line"], 3)
        self.assertEqual(malformed[0]["rule"], "MALFORMED_WAIVER")

    def test_missing_figure_spec_and_annassign(self) -> None:
        no_spec = "\n".join(
            [
                "from figure_style import new_figure, save_figure, style_context",
                "with style_context():",
                '    fig, axes = new_figure("single", 60.0)',
                '    save_figure(fig, "out")',
            ]
        ) + "\n"
        result = self._lint(no_spec)
        self.assertEqual(
            [item["rule"] for item in result["errors"]],
            ["MISSING_FIGURE_SPEC"],
        )
        self.assertEqual(result["errors"][0]["line"], 1)
        self.assertIn("define FIGURE_SPEC", result["errors"][0]["message"])

        for bad_spec in ("FIGURE_SPEC = []", "FIGURE_SPEC = dict(id='x')"):
            with self.subTest(spec=bad_spec):
                result = self._lint(self._base(spec=bad_spec))
                self.assertEqual(
                    [item["rule"] for item in result["errors"]],
                    ["MISSING_FIGURE_SPEC"],
                )
                self.assertEqual(result["errors"][0]["line"], 2)
                self.assertIn(
                    "must be a dict literal",
                    result["errors"][0]["message"],
                )

        ann_source = "\n".join(
            [
                "from figure_style import new_figure, save_figure, style_context",
                'FIGURE_SPEC: dict[str, object] = {"dual_axes": True}',
                "with style_context():",
                '    fig, axes = new_figure("single", 60.0)',
                '    save_figure(fig, "out")',
                "ax.twinx()",
            ]
        ) + "\n"
        self.assertEqual(self._lint(ann_source)["errors"], [])

    def test_missing_style_helper(self) -> None:
        result = self._lint("x = 1\n")
        rules = [item["rule"] for item in result["errors"]]
        self.assertIn("MISSING_STYLE_HELPER", rules)
        helper = next(
            item
            for item in result["errors"]
            if item["rule"] == "MISSING_STYLE_HELPER"
        )
        self.assertIn("missing import of figure_style", helper["message"])
        self.assertIn("missing calls to", helper["message"])

        imported_only = (
            "from figure_style import new_figure, save_figure, style_context\n"
            "x = 1\n"
        )
        result = self._lint(imported_only)
        helper = next(
            item
            for item in result["errors"]
            if item["rule"] == "MISSING_STYLE_HELPER"
        )
        self.assertNotIn("missing import", helper["message"])
        self.assertIn(
            "missing calls to style_context, new_figure, save_figure",
            helper["message"],
        )

        called_only = "\n".join(
            [
                "with style_context():",
                '    fig, axes = new_figure("single", 60.0)',
                '    save_figure(fig, "out")',
                "FIGURE_SPEC = {}",
            ]
        ) + "\n"
        result = self._lint(called_only)
        self.assertEqual(
            [item["rule"] for item in result["errors"]],
            ["MISSING_STYLE_HELPER"],
        )
        self.assertEqual(
            result["errors"][0]["message"],
            "missing import of figure_style",
        )

    def test_rc_params_mutation_rules(self) -> None:
        snippets = [
            'plt.rcParams["font.size"] = 12',
            'mpl.rcParams.update({"font.size": 12})',
            'plt.rc({"font.size": 12})',
            'plt.rcParams["font.size"] += 1',
        ]
        for extra in snippets:
            with self.subTest(extra=extra):
                self.assertIn(
                    "RC_PARAMS_MUTATION",
                    self._rules(self._base(extra)),
                )
        clean = 'x = plt.rcParams["font.size"]'
        self.assertNotIn(
            "RC_PARAMS_MUTATION",
            self._rules(self._base(clean)),
        )

    def test_style_literal_rules(self) -> None:
        snippets = [
            'STYLE_PATH = "paper.mplstyle"',
            'STYLE_PATH = "PAPER.MPLSTYLE"',
            'plt.style.use("seaborn")',
            'mpl.style.use("default")',
        ]
        for extra in snippets:
            with self.subTest(extra=extra):
                self.assertIn(
                    "STYLE_LITERAL",
                    self._rules(self._base(extra)),
                )
        clean = 'STYLE_NAME = "afr-publication"'
        self.assertNotIn("STYLE_LITERAL", self._rules(self._base(clean)))

    def test_color_literal_rules(self) -> None:
        hex_source = self._base('BAD = "#ff0000"')
        self.assertIn("COLOR_LITERAL", self._rules(hex_source))
        keywords = (
            "color",
            "facecolor",
            "edgecolor",
            "c",
            "markerfacecolor",
            "markeredgecolor",
        )
        for keyword in keywords:
            extra = f'ax.plot(x, y, {keyword}="red")'
            with self.subTest(keyword=keyword):
                self.assertIn(
                    "COLOR_LITERAL",
                    self._rules(self._base(extra)),
                )
        numeric = "ax.scatter(x, y, c=(1.0, 0.0, 0.0))"
        self.assertIn("COLOR_LITERAL", self._rules(self._base(numeric)))
        clean = "ax.plot(x, y, color=series_color)"
        self.assertNotIn("COLOR_LITERAL", self._rules(self._base(clean)))

    def test_figure_size_and_tight_layout_rules(self) -> None:
        size_snippets = [
            "fig.set_size_inches(3.5, 2.5)",
            "ax.set_size_inches(3.5, 2.5)",
            "fig = plt.figure(figsize=(3.5, 2.5))",
        ]
        for extra in size_snippets:
            with self.subTest(extra=extra):
                self.assertIn(
                    "FIG_SIZE_LITERAL",
                    self._rules(self._base(extra)),
                )
        tight_snippets = [
            "fig.tight_layout()",
            'fig.set_layout_engine("tight")',
            'fig.set_layout_engine(layout="compressed")',
            'fig = plt.subplots(1, 2, layout="tight")',
        ]
        for extra in tight_snippets:
            with self.subTest(extra=extra):
                self.assertIn(
                    "TIGHT_LAYOUT",
                    self._rules(self._base(extra)),
                )
        allowed = 'fig = plt.subplots(1, 2, layout="constrained")'
        self.assertNotIn("TIGHT_LAYOUT", self._rules(self._base(allowed)))

    def test_bbox_savefig_and_show_rules(self) -> None:
        bbox = self._base('fig.export(bbox_inches="tight")')
        self.assertIn("BBOX_INCHES", self._rules(bbox))
        bbox_standard = self._base('fig.export(bbox_inches="standard")')
        self.assertIn("BBOX_INCHES", self._rules(bbox_standard))

        for extra in (
            'fig.savefig("out.pdf")',
            'savefig("out.pdf")',
        ):
            with self.subTest(extra=extra):
                self.assertIn(
                    "RAW_SAVEFIG",
                    self._rules(self._base(extra)),
                )
        save_bbox = self._base(
            'fig.savefig("out.pdf", bbox_inches="tight")'
        )
        save_rules = self._rules(save_bbox)
        self.assertIn("RAW_SAVEFIG", save_rules)
        self.assertIn("BBOX_INCHES", save_rules)

        for extra in ("plt.show()", "show()"):
            with self.subTest(extra=extra):
                self.assertIn(
                    "PLT_SHOW",
                    self._rules(self._base(extra)),
                )

    def test_undeclared_layout_rules(self) -> None:
        bad_snippets = [
            'BAD_LAYOUT = "1x3"',
            "fig = plt.subplots(1, 3)",
            "grid = fig.add_gridspec(1, 3)",
            "grid = fig.add_gridspec(nrows=1, ncols=3)",
            "fig = plt.subplots(nrows=3, ncols=1)",
        ]
        for extra in bad_snippets:
            with self.subTest(extra=extra):
                self.assertIn(
                    "UNDECLARED_LAYOUT_1X3",
                    self._rules(self._base(extra)),
                )
        clean_snippets = [
            'GOOD_LAYOUT = "2x2"',
            'GOOD_LAYOUT = "1+2"',
            'GOOD_LAYOUT = "2+1"',
            "fig = plt.subplots(2, 2)",
            "grid = fig.add_gridspec(1, 2)",
            "grid = fig.add_gridspec(nrows=1, ncols=2)",
        ]
        for extra in clean_snippets:
            with self.subTest(extra=extra):
                self.assertNotIn(
                    "UNDECLARED_LAYOUT_1X3",
                    self._rules(self._base(extra)),
                )

    def test_dual_axis_rules(self) -> None:
        snippets = [
            "ax.twinx()",
            "ax.twiny()",
            'ax.secondary_xaxis("top")',
            'ax.secondary_yaxis("right")',
        ]
        for extra in snippets:
            with self.subTest(extra=extra):
                self.assertIn(
                    "UNDECLARED_DUAL_AXIS",
                    self._rules(self._base(extra)),
                )
        declared = self._base(
            "ax.twinx()",
            spec='FIGURE_SPEC = {"dual_axes": True}',
        )
        self.assertNotIn(
            "UNDECLARED_DUAL_AXIS",
            self._rules(declared),
        )
        self.assertEqual(self._lint(declared)["errors"], [])

    def test_banned_colormaps(self) -> None:
        for banned in self.style["colormaps"]["banned"]:
            with self.subTest(cmap=banned):
                source = self._base(f'ax.set_cmap("{banned}")')
                self.assertIn("BANNED_COLORMAP", self._rules(source))
        for extra in (
            'ax.imshow(data, cmap="jet")',
            'ax.imshow(data, cmap="Rainbow")',
            'ax.imshow(data, cmap="HSV")',
        ):
            with self.subTest(extra=extra):
                self.assertIn(
                    "BANNED_COLORMAP",
                    self._rules(self._base(extra)),
                )
        for allowed in ("viridis", "RdBu_r", "magma"):
            with self.subTest(cmap=allowed):
                source = self._base(f'ax.imshow(data, cmap="{allowed}")')
                self.assertNotIn(
                    "BANNED_COLORMAP",
                    self._rules(source),
                )

    def test_multi_series_style_rules(self) -> None:
        call_names = (
            "plot",
            "scatter",
            "bar",
            "barh",
            "errorbar",
            "step",
            "fill_between",
            "hist",
        )
        for name in call_names:
            with self.subTest(call=name):
                extra = f"ax.{name}(x, y)\nax.{name}(y, x)"
                rules = self._rules(self._base(extra))
                self.assertEqual(
                    rules.count("MULTI_SERIES_STYLE"),
                    2,
                )
        keywords = (
            ("linestyle", '"--"'),
            ("ls", '"--"'),
            ("marker", '"o"'),
            ("hatch", '"//"'),
        )
        for keyword, value in keywords:
            with self.subTest(keyword=keyword):
                extra = (
                    f"ax.plot(x, y, {keyword}={value})\n"
                    f"ax.plot(y, x, {keyword}={value})"
                )
                rules = self._rules(self._base(extra))
                self.assertNotIn("MULTI_SERIES_STYLE", rules)

        mixed = self._base(
            'ax.plot(x, y, marker="o")\nax.plot(x, y)'
        )
        errors = self._lint(mixed)["errors"]
        self.assertEqual(
            [item["rule"] for item in errors],
            ["MULTI_SERIES_STYLE"],
        )

        direct = self._base(
            "ax.plot(x, y, **series_style(0))\n"
            "ax.scatter(x, y, **series_style(1))"
        )
        self.assertNotIn(
            "MULTI_SERIES_STYLE",
            self._rules(direct),
        )
        stored_style = self._base(
            "style0 = series_style(0)\n"
            "style1 = series_style(1)\n"
            "ax.plot(x, y, **style0)\n"
            "ax.plot(x, y, **style1)"
        )
        self.assertNotIn(
            "MULTI_SERIES_STYLE",
            self._rules(stored_style),
        )
        three_args = self._base("ax.plot(x, y, z)")
        self.assertNotIn(
            "MULTI_SERIES_STYLE",
            self._rules(three_args),
        )
        four_args = self._base("ax.plot(x, y, z, w)")
        self.assertIn(
            "MULTI_SERIES_STYLE",
            self._rules(four_args),
        )

    def test_waivers_are_file_level_and_reportable(self) -> None:
        extra = 'BAD_COLOR = "#ff0000"\nBAD_LAYOUT = "1x3"'
        source = self._base(extra)
        waiver_line = len(source.splitlines()) + 1
        source += (
            "# afr-style-waiver: COLOR_LITERAL - reviewed palette exception\n"
        )
        result = self._lint(source)
        rules = [item["rule"] for item in result["errors"]]
        self.assertNotIn("COLOR_LITERAL", rules)
        self.assertIn("UNDECLARED_LAYOUT_1X3", rules)
        self.assertEqual(
            result["waivers"],
            [
                {
                    "line": waiver_line,
                    "rule": "COLOR_LITERAL",
                    "reason": "reviewed palette exception",
                }
            ],
        )

        inline = self._base(
            'BAD_COLOR = "#ff0000"  '
            "# afr-style-waiver: COLOR_LITERAL - inline approval"
        )
        inline_result = self._lint(inline)
        self.assertEqual(inline_result["errors"], [])
        self.assertEqual(len(inline_result["waivers"]), 1)
        self.assertEqual(
            inline_result["waivers"][0]["rule"],
            "COLOR_LITERAL",
        )

        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "waived.py"
            path.write_text(source, encoding="utf-8")
            with contextlib.redirect_stdout(buf):
                rc = self.mod.main([str(path)])
        self.assertEqual(rc, 1)
        self.assertIn("WAIVER COLOR_LITERAL:", buf.getvalue())

    def test_malformed_and_non_waivable_errors(self) -> None:
        self.assertEqual(
            self.mod.NON_WAIVABLE,
            {"SYNTAX", "READ_ERROR", "MALFORMED_WAIVER"},
        )
        bad_waivers = [
            "# afr-style-waiver: color literal",
            "# afr-style-waiver: COLOR_LITERAL",
            "# afr-style-waiver: COLOR_LITERAL -",
            "# afr-style-waiver: COLOR_LITERAL -   ",
        ]
        for line in bad_waivers:
            with self.subTest(line=line):
                result = self._lint(self._base(line))
                self.assertIn(
                    "MALFORMED_WAIVER",
                    [item["rule"] for item in result["errors"]],
                )
                self.assertEqual(result["waivers"], [])

        syntax = "def broken(:\n# afr-style-waiver: SYNTAX - ignore\n"
        syntax_result = self._lint(syntax)
        self.assertIn(
            "SYNTAX",
            [item["rule"] for item in syntax_result["errors"]],
        )
        self.assertEqual(
            [item["rule"] for item in syntax_result["waivers"]],
            ["SYNTAX"],
        )

        malformed_source = "\n".join(
            [
                "# afr-style-waiver: MALFORMED_WAIVER - ignore",
                "# afr-style-waiver: malformed line",
                "x = 1",
            ]
        ) + "\n"
        malformed_result = self._lint(malformed_source)
        rules = [item["rule"] for item in malformed_result["errors"]]
        self.assertIn("MALFORMED_WAIVER", rules)
        self.assertEqual(
            [item["rule"] for item in malformed_result["waivers"]],
            ["MALFORMED_WAIVER"],
        )

    def test_syntax_and_read_errors(self) -> None:
        syntax = self._lint("def broken(:\n")
        self.assertEqual(
            [item["rule"] for item in syntax["errors"]],
            ["SYNTAX"],
        )
        self.assertEqual(syntax["errors"][0]["line"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing.py"
            result = self.mod.lint_file(missing, self.style)
            self.assertEqual(result["path"], str(missing))
            self.assertEqual(result["waivers"], [])
            self.assertEqual(len(result["errors"]), 1)
            error = result["errors"][0]
            self.assertEqual(error["path"], str(missing))
            self.assertEqual(error["line"], 0)
            self.assertEqual(error["rule"], "READ_ERROR")
            self.assertTrue(error["message"])

            bad_bytes = root / "bad_encoding.py"
            bad_bytes.write_bytes(b"\xff\xfe\x00")
            result = self.mod.lint_file(bad_bytes, self.style)
            self.assertEqual(len(result["errors"]), 1)
            self.assertEqual(result["errors"][0]["rule"], "READ_ERROR")
            self.assertEqual(result["errors"][0]["line"], 0)


class SchematicLinterTests(unittest.TestCase):
    """Verify the TeX/SVG schematic linter and injectable PDF checks."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = load_module(
            CHECK_SCHEMATIC_SCRIPT,
            "afr_check_schematic_test",
        )
        cls.style = read_style()
        cls.template_source = SCHEMATIC_TEMPLATE.read_text(encoding="utf-8")
        cls.tex_header = (
            "% afr-schematic: id=demo, width=single, "
            "preset=default, caption=Demo schematic"
        )
        cls.svg_header = (
            "<!-- afr-schematic: id=demo, width=single, "
            "preset=default, caption=Demo schematic -->"
        )

    def _expected_px(
        self,
        preset: str = "default",
        width: str = "single",
    ) -> float:
        width_mm = float(
            self.style["journal_presets"][preset][f"{width}_mm"]
        )
        return width_mm * float(self.style["canvas"]["svg_px_per_mm"])

    def _tex_doc(
        self,
        body: str = "",
        header: str | None = None,
        include_header: bool = True,
    ) -> str:
        lines: list[str] = []
        if include_header:
            lines.append(self.tex_header if header is None else header)
        lines.extend([r"\begin{document}", body, r"\end{document}"])
        return "\n".join(lines) + "\n"

    def _svg_doc(
        self,
        body: str = "",
        header: str | None = None,
        view_box: str | None = None,
        include_view_box: bool = True,
        include_header: bool = True,
        root: bool = True,
    ) -> str:
        lines: list[str] = []
        if include_header:
            lines.append(self.svg_header if header is None else header)
        if root:
            box = (
                view_box
                if view_box is not None
                else f"0 0 {self._expected_px():.6f} 50"
            )
            attr = f' viewBox="{box}"' if include_view_box else ""
            lines.append(
                f'<svg xmlns="http://www.w3.org/2000/svg"{attr}>'
            )
            if body:
                lines.append(body)
            lines.append("</svg>")
        elif body:
            lines.append(body)
        return "\n".join(lines) + "\n"

    def _lint_text(self, filename: str, text: str) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / filename
            path.write_text(text, encoding="utf-8")
            return self.mod.lint_target(path, self.style)

    def _lint_tex(self, body: str = "") -> dict[str, Any]:
        return self._lint_text("demo.tex", self._tex_doc(body=body))

    def _lint_svg(self, body: str = "") -> dict[str, Any]:
        return self._lint_text("demo.svg", self._svg_doc(body=body))

    def _tools(self) -> dict[str, str]:
        return {
            "pdfinfo": "/fake/pdfinfo",
            "pdffonts": "/fake/pdffonts",
            "pdfimages": "/fake/pdfimages",
        }

    def _which(self, tool: str) -> str | None:
        return self._tools().get(tool)

    def _proc(
        self,
        returncode: int = 0,
        stdout: str = "",
        stderr: str = "",
    ) -> Any:
        return types.SimpleNamespace(
            returncode=returncode,
            stdout=stdout,
            stderr=stderr,
        )

    def _outputs(
        self,
        width_mm: float | None = 89.0,
        fonts: str = "",
        images: str = "",
    ) -> dict[str, str]:
        if width_mm is None:
            info = "Producer: test\n"
        else:
            expected_pt = width_mm * 72.0 / 25.4
            info = f"Page size: {expected_pt:.3f} x 200.000 pts\n"
        return {
            "pdfinfo": info,
            "pdffonts": fonts,
            "pdfimages": images,
        }

    def _clean_outputs(self) -> dict[str, str]:
        fonts = "name type\n--- ---\nABCDEF+STIXTwoText Type1\n"
        images = "page num type\n--- ---\n"
        return self._outputs(fonts=fonts, images=images)

    def _runner_from(
        self,
        outputs: dict[str, str],
        calls: list[Any] | None = None,
    ) -> Any:
        def runner(argv: list[str], **kwargs: Any) -> Any:
            if calls is not None:
                calls.append((list(argv), dict(kwargs)))
            tool = Path(argv[0]).name
            return self._proc(stdout=outputs.get(tool, ""))

        return runner

    def test_template_and_valid_svg_are_clean(self) -> None:
        report = self.mod.lint_target(SCHEMATIC_TEMPLATE, self.style)
        self.assertEqual(report["target"], str(SCHEMATIC_TEMPLATE))
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["waivers"], [])
        tex_report = self._lint_text("template.tex", self.template_source)
        self.assertEqual(tex_report["errors"], [])
        self.assertEqual(tex_report["waivers"], [])

        body = (
            '<rect x="0" y="0" width="10" height="10" '
            'fill="#0072B2" stroke="none"/>'
            '<text x="1" y="10" font-family="STIX Two Text, serif" '
            'fill="#1A1A1A">Hi</text>'
        )
        svg_report = self._lint_svg(body)
        self.assertEqual(svg_report["errors"], [])
        self.assertEqual(svg_report["waivers"], [])
        self.assertEqual(len(self.style["journal_presets"]), 5)

    def test_header_parsing_and_validation(self) -> None:
        fields, error = self.mod.parse_header(
            " ID = Demo , width = single , preset = default , caption = A "
        )
        self.assertIsNone(error)
        self.assertEqual(
            fields,
            {
                "id": "Demo",
                "width": "single",
                "preset": "default",
                "caption": "A",
            },
        )
        self.assertEqual(
            self.mod.parse_header("id=demo,, caption=Demo")[1],
            None,
        )

        cases = [
            ("id=demo, broken", "missing '='"),
            ("id=, width=single", "empty key or value"),
            ("=demo", "empty key or value"),
            ("id=a, ID=b", "duplicate header key: id"),
            ("", "empty schematic header"),
            (" , ", "empty schematic header"),
        ]
        for raw, needle in cases:
            with self.subTest(raw=raw):
                parsed, parse_error = self.mod.parse_header(raw)
                self.assertIsInstance(parsed, dict)
                self.assertIsNotNone(parse_error)
                self.assertIn(needle, parse_error or "")

        problems = self.mod.validate_header({}, self.style)
        for key in ("id", "width", "preset", "caption"):
            self.assertIn(f"missing header field: {key}", problems)
        valid = {
            "id": "demo",
            "width": "single",
            "preset": "default",
            "caption": "Demo",
        }
        self.assertEqual(self.mod.validate_header(valid, self.style), [])
        bad_width = dict(valid, width="full")
        self.assertIn(
            "header width must be single or double",
            " ".join(self.mod.validate_header(bad_width, self.style)),
        )
        bad_preset = dict(valid, preset="cell")
        preset_msg = " ".join(
            self.mod.validate_header(bad_preset, self.style)
        )
        self.assertIn("unknown", preset_msg)
        self.assertIn("choose:", preset_msg)
        self.assertEqual(
            self.mod.preset_width_mm("aps", "double", self.style),
            172.0,
        )
        for bad_args, needle in (
            (("missing", "single"), "unknown journal preset"),
            (("default", "wide"), "unknown width token"),
        ):
            with self.subTest(args=bad_args):
                with self.assertRaisesRegex(ValueError, needle):
                    self.mod.preset_width_mm(*bad_args, self.style)

    def test_all_preset_width_viewbox_combinations(self) -> None:
        for preset in self.style["journal_presets"]:
            for width in self.style["width_tokens"]:
                with self.subTest(preset=preset, width=width):
                    header = (
                        "% afr-schematic: id=demo, "
                        f"width={width}, preset={preset}, caption=Demo"
                    )
                    parsed, error = self.mod.parse_header(
                        header[len("% afr-schematic: ") :]
                    )
                    self.assertIsNone(error)
                    self.assertEqual(
                        self.mod.validate_header(parsed, self.style),
                        [],
                    )
                    expected_px = self._expected_px(preset, width)
                    self.assertEqual(
                        self.mod.preset_width_mm(
                            preset,
                            width,
                            self.style,
                        )
                        * float(self.style["canvas"]["svg_px_per_mm"]),
                        expected_px,
                    )
                    svg_header = f"<!-- {header[2:]} -->"
                    doc = self._svg_doc(
                        body='<rect fill="#0072B2"/>',
                        header=svg_header,
                        view_box=f"0 0 {expected_px:.6f} 50",
                    )
                    report = self._lint_text("combo.svg", doc)
                    self.assertEqual(report["errors"], [])
                    self.assertEqual(report["waivers"], [])
                    tex = self._tex_doc(header=header)
                    self.assertEqual(
                        self._lint_text("combo.tex", tex)["errors"],
                        [],
                    )

    def test_viewbox_tolerance_and_errors(self) -> None:
        expected = self._expected_px()
        within = self._svg_doc(
            view_box=f"0 0 {expected + 0.09:.6f} 50",
        )
        self.assertEqual(self._lint_text("ok.svg", within)["errors"], [])
        for delta in (0.11, -0.11):
            with self.subTest(delta=delta):
                doc = self._svg_doc(
                    view_box=f"0 0 {expected + delta:.6f} 50",
                )
                report = self._lint_text("bad.svg", doc)
                self.assertEqual(
                    [item["rule"] for item in report["errors"]],
                    ["SVG_VIEWBOX_WIDTH"],
                )
                error = report["errors"][0]
                self.assertEqual(error["line"], 2)
                self.assertIn("does not match 89.0 mm", error["message"])

        no_root = self._svg_doc(body='<rect fill="#0072B2"/>', root=False)
        report = self._lint_text("noroot.svg", no_root)
        self.assertEqual(
            [item["rule"] for item in report["errors"]],
            ["MISSING_VIEWBOX"],
        )
        self.assertEqual(report["errors"][0]["line"], 1)
        self.assertIn("<svg> root", report["errors"][0]["message"])

        no_attr = self._svg_doc(include_view_box=False)
        report = self._lint_text("noattr.svg", no_attr)
        self.assertEqual(
            [item["rule"] for item in report["errors"]],
            ["MISSING_VIEWBOX"],
        )
        self.assertEqual(report["errors"][0]["line"], 2)
        self.assertIn("requires a viewBox", report["errors"][0]["message"])

        for box in ("0 0 100", "0 0 abc 50", "0 0 1 2 3"):
            with self.subTest(box=box):
                doc = self._svg_doc(view_box=box)
                report = self._lint_text("badbox.svg", doc)
                self.assertEqual(
                    [item["rule"] for item in report["errors"]],
                    ["MISSING_VIEWBOX"],
                )
                self.assertEqual(report["errors"][0]["line"], 2)
                self.assertIn(
                    "four numbers",
                    report["errors"][0]["message"],
                )

    def test_missing_and_malformed_headers_are_non_waivable(self) -> None:
        tex_report = self._lint_text(
            "missing.tex",
            self._tex_doc(include_header=False),
        )
        self.assertEqual(
            [item["rule"] for item in tex_report["errors"]],
            ["MISSING_HEADER"],
        )
        self.assertEqual(tex_report["errors"][0]["line"], 1)
        svg_report = self._lint_text(
            "missing.svg",
            self._svg_doc(include_header=False),
        )
        self.assertEqual(
            [item["rule"] for item in svg_report["errors"]],
            ["MISSING_HEADER"],
        )
        self.assertEqual(svg_report["errors"][0]["line"], 1)

        waived_source = (
            "% afr-style-waiver: MISSING_HEADER - legacy export\n"
            + self._tex_doc(include_header=False)
        )
        waived = self._lint_text("waived_missing.tex", waived_source)
        self.assertEqual(
            [item["rule"] for item in waived["errors"]],
            ["MISSING_HEADER"],
        )
        self.assertEqual(
            [item["rule"] for item in waived["waivers"]],
            ["MISSING_HEADER"],
        )
        self.assertIn("MISSING_HEADER", self.mod.NON_WAIVABLE)

        bad_headers = [
            (
                "% afr-schematic: id=demo, broken",
                "missing '='",
            ),
            (
                "% afr-schematic: id=demo, width=single, preset=default",
                "missing header field: caption",
            ),
            (
                "% afr-schematic: id=demo, width=full, "
                "preset=default, caption=Demo",
                "width must be single or double",
            ),
            (
                "% afr-schematic: id=demo, width=single, "
                "preset=cell, caption=Demo",
                "is unknown",
            ),
            ("% afr-schematic:", "empty schematic header"),
        ]
        for header, needle in bad_headers:
            with self.subTest(header=header):
                report = self._lint_text(
                    "malformed.tex",
                    self._tex_doc(header=header),
                )
                self.assertEqual(
                    [item["rule"] for item in report["errors"]],
                    ["MALFORMED_HEADER"],
                )
                error = report["errors"][0]
                self.assertEqual(error["line"], 1)
                self.assertIn(needle, error["message"])

        waived_malformed = self._lint_text(
            "waived_malformed.tex",
            self._tex_doc(
                body="% afr-style-waiver: MALFORMED_HEADER - old note",
                header="% afr-schematic: id=demo, broken",
            ),
        )
        self.assertEqual(
            [item["rule"] for item in waived_malformed["errors"]],
            ["MALFORMED_HEADER"],
        )
        self.assertEqual(
            [item["rule"] for item in waived_malformed["waivers"]],
            ["MALFORMED_HEADER"],
        )

        svg_bad = self._svg_doc(
            header="<!-- afr-schematic: id=demo, width=single -->",
        )
        svg_malformed = self._lint_text("malformed.svg", svg_bad)
        self.assertEqual(
            [item["rule"] for item in svg_malformed["errors"]],
            ["MALFORMED_HEADER"],
        )
        self.assertEqual(svg_malformed["errors"][0]["line"], 1)

    def test_tex_style_rules(self) -> None:
        cases = [
            (
                "definecolor",
                r"\definecolor{foo}{rgb}{0.1,0.2,0.3}",
                {"LOCAL_COLOR_DEF"},
            ),
            (
                "colorlet",
                r"\colorlet{foo}{afrBlue}",
                {"LOCAL_COLOR_DEF"},
            ),
            ("raw HTML", r"\fill[HTML]{0072B2}", {"RAW_COLOR"}),
            ("raw hex", r"\fill[#0072B2]", {"RAW_COLOR"}),
            ("raw RGB", r"\fill[RGB]{0,114,178}", {"RAW_COLOR"}),
            ("raw rgb", r"\fill[rgb]{0.0,0.5,1.0}", {"RAW_COLOR"}),
            (
                "setmainfont",
                r"\setmainfont{Comic Sans}",
                {"FONT_OVERRIDE"},
            ),
            (
                "setsansfont",
                r"\setsansfont{Arial}",
                {"FONT_OVERRIDE"},
            ),
            (
                "setmonofont",
                r"\setmonofont{Courier}",
                {"FONT_OVERRIDE"},
            ),
            (
                "newfontfamily",
                r"\newfontfamily\foo{Arial}",
                {"FONT_OVERRIDE"},
            ),
            (
                "newfontface",
                r"\newfontface\bar{Arial}",
                {"FONT_OVERRIDE"},
            ),
            (
                "fontspec",
                r"\fontspec{Arial}",
                {"FONT_OVERRIDE"},
            ),
            (
                "familydefault braced",
                r"\renewcommand{\familydefault}{\sfdefault}",
                {"FONT_OVERRIDE"},
            ),
            (
                "familydefault bare",
                r"\renewcommand\familydefault{\sfdefault}",
                {"FONT_OVERRIDE"},
            ),
            ("texttt", r"\texttt{value}", {"MONOSPACE_FONT"}),
            ("ttfamily", r"{\ttfamily value}", {"MONOSPACE_FONT"}),
            (
                "includegraphics",
                r"\includegraphics{plot.png}",
                {"RASTER_INCLUDE"},
            ),
            (
                "includesvg",
                r"\includesvg{plot}",
                {"RASTER_INCLUDE"},
            ),
            (
                "drop shadow",
                r"\tikzset{every node/.style={drop shadow}}",
                {"SHADOW"},
            ),
            (
                "shadows blur",
                r"\usetikzlibrary{shadows.blur}",
                {"SHADOW"},
            ),
            (
                "shadows library",
                r"\usetikzlibrary{shadows}",
                {"SHADOW"},
            ),
            (
                "shade",
                r"\shade[top color=afrBlue] (0,0) rectangle (1,1)",
                {"GRADIENT"},
            ),
            (
                "shadedraw",
                r"\shadedraw[bottom color=afrBlue] (0,0) circle (1mm)",
                {"GRADIENT"},
            ),
            (
                "gradient key",
                r"\fill[left color=afrBlue] (0,0) rectangle (1,1)",
                {"GRADIENT"},
            ),
            (
                "3d library",
                r"\usetikzlibrary{3d}",
                {"THREE_D"},
            ),
            (
                "3d option",
                r"\begin{tikzpicture}[x=1mm,y=1mm,3d]",
                {"THREE_D"},
            ),
            (
                "canvas is",
                r"\draw (0,0) -- (1,0) canvas is xy plane at z=0",
                {"THREE_D"},
            ),
        ]
        for label, line, expected in cases:
            with self.subTest(label=label):
                report = self._lint_tex(line)
                rules = {item["rule"] for item in report["errors"]}
                self.assertEqual(rules, expected)
                for error in report["errors"]:
                    self.assertEqual(error["line"], 3)
        clean = self._lint_tex(
            r"\draw[afrArrow] (0,0) |- (1,0) node {50\% ok}"
        )
        self.assertEqual(clean["errors"], [])

    def test_tex_comments_and_escaped_percent(self) -> None:
        comment_only = self._lint_tex(
            "% \\definecolor{x}{HTML}{000000} "
            "\\includegraphics{photo.png} \\texttt{x} "
            "\\shade \\usetikzlibrary{3d}"
        )
        self.assertEqual(comment_only["errors"], [])

        escaped = self._lint_tex(
            r"50\% \definecolor{x}{HTML}{000000} "
            r"\fill[HTML]{000000}"
        )
        self.assertEqual(
            {item["rule"] for item in escaped["errors"]},
            {"LOCAL_COLOR_DEF", "RAW_COLOR"},
        )

        double_backslash = self._lint_tex(
            r"\\% \definecolor{x}{HTML}{000000}"
        )
        self.assertEqual(double_backslash["errors"], [])

        stripped = self.mod.strip_tex_comments(
            "a\n% gone\nb\\% kept\nc\\\\% hidden"
        )
        self.assertEqual(
            stripped,
            ["a", "", "b\\% kept", "c\\\\"],
        )

    def test_svg_forbidden_tags_shadow_and_comments(self) -> None:
        tags = [
            ("image", '<image href="x"/>'),
            ("filter", '<filter id="f"></filter>'),
            (
                "linearGradient",
                '<linearGradient id="g"></linearGradient>',
            ),
            (
                "radialGradient",
                '<radialGradient id="g"></radialGradient>',
            ),
            (
                "foreignObject",
                "<foreignObject></foreignObject>",
            ),
            ("IMAGE", '<IMAGE href="x"/>'),
        ]
        for tag, body in tags:
            with self.subTest(tag=tag):
                report = self._lint_svg(body)
                self.assertEqual(
                    [item["rule"] for item in report["errors"]],
                    ["SVG_FORBIDDEN_TAG"],
                )
                error = report["errors"][0]
                self.assertEqual(error["line"], 3)
                self.assertIn(tag, error["message"])

        shadow = self._lint_svg(
            '<rect x="0" y="0" width="1" height="1" '
            'filter="url(#f)"/>'
        )
        self.assertEqual(
            [item["rule"] for item in shadow["errors"]],
            ["SHADOW"],
        )
        self.assertEqual(shadow["errors"][0]["line"], 3)
        self.assertIn("filter", shadow["errors"][0]["message"])

        commented = self._lint_svg(
            '<!-- <image href="x"/> <rect filter="url(#f)"/> -->'
            '<rect fill="#0072B2"/>'
        )
        self.assertEqual(commented["errors"], [])

        multiline_comment = "\n".join(
            [
                "<!--",
                '<image href="x"/> <rect fill="#123456"/>',
                "-->",
                '<rect fill="#0072B2"/>',
                '<rect fill="#654321"/>',
            ]
        )
        report = self._lint_svg(multiline_comment)
        self.assertEqual(len(report["errors"]), 1)
        error = report["errors"][0]
        self.assertEqual(error["rule"], "RAW_COLOR")
        self.assertEqual(error["line"], 7)
        self.assertIn("#654321", error["message"])

    def test_svg_colors_fonts_and_line_numbers(self) -> None:
        palette = self.style["palette"]
        allowed_colors = list(palette.values()) + [
            "#fff",
            "#ffffff",
            "none",
            "currentColor",
            "transparent",
            "white",
        ]
        for value in allowed_colors:
            with self.subTest(color=value):
                report = self._lint_svg(f'<rect fill="{value}"/>')
                self.assertEqual(report["errors"], [])

        bad_colors = [
            ("#123456", "not in the shared palette"),
            ("#abc", "not in the shared palette"),
            ("rgb(0, 114, 178)", "raw color function"),
            ("rgba(0, 0, 0, 0.5)", "raw color function"),
            ("red", "named color"),
            ("navy", "named color"),
        ]
        for value, needle in bad_colors:
            with self.subTest(color=value):
                report = self._lint_svg(f'<rect fill="{value}"/>')
                self.assertEqual(
                    [item["rule"] for item in report["errors"]],
                    ["RAW_COLOR"],
                )
                error = report["errors"][0]
                self.assertEqual(error["line"], 3)
                self.assertIn(needle, error["message"])

        for tag in ("stroke", "stop-color", "color", "flood-color"):
            with self.subTest(tag=tag):
                report = self._lint_svg(f'<rect {tag}="orange"/>')
                self.assertEqual(
                    [item["rule"] for item in report["errors"]],
                    ["RAW_COLOR"],
                )

        allowed_fonts: list[str] = ["serif", "sans-serif"]
        for candidates in self.style["typography"]["profiles"].values():
            allowed_fonts.extend(candidates)
        for font in allowed_fonts:
            with self.subTest(font=font):
                report = self._lint_svg(
                    f'<text font-family="{font}">x</text>'
                )
                self.assertEqual(report["errors"], [])
        combined = self._lint_svg(
            '<text font-family="STIX Two Text, serif">x</text>'
        )
        self.assertEqual(combined["errors"], [])

        mono_fonts = [
            "monospace",
            "Courier New",
            "Menlo",
            "Consolas",
            "Fira Mono",
            "COURIER",
        ]
        for font in mono_fonts:
            with self.subTest(mono=font):
                report = self._lint_svg(
                    f'<text font-family="{font}">x</text>'
                )
                self.assertEqual(
                    [item["rule"] for item in report["errors"]],
                    ["MONOSPACE_FONT"],
                )
                self.assertEqual(report["errors"][0]["line"], 3)
        mixed = self._lint_svg(
            '<text font-family="STIX Two Text, Courier New">x</text>'
        )
        self.assertEqual(
            [item["rule"] for item in mixed["errors"]],
            ["MONOSPACE_FONT"],
        )

        for font in ("Comic Sans MS", "Times New Roman", "Georgia"):
            with self.subTest(font=font):
                report = self._lint_svg(
                    f'<text font-family="{font}">x</text>'
                )
                self.assertEqual(
                    [item["rule"] for item in report["errors"]],
                    ["FONT_OVERRIDE"],
                )
                self.assertEqual(report["errors"][0]["line"], 3)
        mixed_bad = self._lint_svg(
            '<text font-family="Helvetica, Comic Sans">x</text>'
        )
        self.assertEqual(
            [item["rule"] for item in mixed_bad["errors"]],
            ["FONT_OVERRIDE"],
        )

    def test_tex_and_svg_waivers(self) -> None:
        body = (
            r"\includegraphics{a.png} "
            "% afr-style-waiver: RASTER_INCLUDE - approved"
            "\n"
            r"\includegraphics{b.png}"
        )
        report = self._lint_tex(body)
        self.assertEqual(report["errors"], [])
        self.assertEqual(len(report["waivers"]), 1)
        waiver = report["waivers"][0]
        self.assertEqual(waiver["path"], report["target"])
        self.assertEqual(waiver["line"], 3)
        self.assertEqual(waiver["rule"], "RASTER_INCLUDE")
        self.assertEqual(waiver["reason"], "approved")

        malformed_tex = self._lint_tex(
            "% afr-style-waiver: RASTER_INCLUDE"
        )
        self.assertEqual(
            [item["rule"] for item in malformed_tex["errors"]],
            ["MALFORMED_WAIVER"],
        )
        self.assertEqual(malformed_tex["errors"][0]["line"], 3)
        self.assertEqual(malformed_tex["waivers"], [])

        svg_body = "\n".join(
            [
                '<rect fill="#123456"/>',
                "<!-- afr-style-waiver: RAW_COLOR - brand accent -->",
                '<rect fill="#654321"/>',
            ]
        )
        svg_report = self._lint_svg(svg_body)
        self.assertEqual(svg_report["errors"], [])
        self.assertEqual(len(svg_report["waivers"]), 1)
        svg_waiver = svg_report["waivers"][0]
        self.assertEqual(svg_waiver["path"], svg_report["target"])
        self.assertEqual(svg_waiver["line"], 4)
        self.assertEqual(svg_waiver["rule"], "RAW_COLOR")
        self.assertEqual(svg_waiver["reason"], "brand accent")

        expected = self._expected_px()
        bad_viewbox = self._svg_doc(
            view_box=f"0 0 {expected + 5.0:.6f} 50",
        )
        viewbox_report = self._lint_text("viewbox.svg", bad_viewbox)
        self.assertEqual(
            [item["rule"] for item in viewbox_report["errors"]],
            ["SVG_VIEWBOX_WIDTH"],
        )
        waived_viewbox = self._svg_doc(
            body=(
                "<!-- afr-style-waiver: SVG_VIEWBOX_WIDTH "
                "- enlarged margin -->"
            ),
            view_box=f"0 0 {expected + 5.0:.6f} 50",
        )
        viewbox_waived = self._lint_text(
            "viewbox_waived.svg",
            waived_viewbox,
        )
        self.assertEqual(viewbox_waived["errors"], [])
        self.assertEqual(
            [item["rule"] for item in viewbox_waived["waivers"]],
            ["SVG_VIEWBOX_WIDTH"],
        )
        self.assertEqual(viewbox_waived["waivers"][0]["line"], 3)

        malformed_svg = self._svg_doc(
            body="\n".join(
                [
                    "<!-- afr-style-waiver: raw color -->",
                    "<!-- afr-style-waiver: MALFORMED_WAIVER - ignore -->",
                ]
            )
        )
        malformed_report = self._lint_text(
            "malformed_waiver.svg",
            malformed_svg,
        )
        self.assertEqual(
            [item["rule"] for item in malformed_report["errors"]],
            ["MALFORMED_WAIVER"],
        )
        self.assertEqual(malformed_report["errors"][0]["line"], 3)
        self.assertEqual(
            [item["rule"] for item in malformed_report["waivers"]],
            ["MALFORMED_WAIVER"],
        )
        self.assertIn("MALFORMED_WAIVER", self.mod.NON_WAIVABLE)

    def test_read_and_unsupported_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing.tex"
            report = self.mod.lint_target(missing, self.style)
            self.assertEqual(report["target"], str(missing))
            self.assertEqual(report["waivers"], [])
            self.assertEqual(len(report["errors"]), 1)
            error = report["errors"][0]
            self.assertEqual(error["path"], str(missing))
            self.assertEqual(error["line"], 0)
            self.assertEqual(error["rule"], "READ_ERROR")
            self.assertTrue(error["message"])

            bad_bytes = root / "bad.tex"
            bad_bytes.write_bytes(b"\xff\xfe\x00")
            bad = self.mod.lint_target(bad_bytes, self.style)
            self.assertEqual(
                [item["rule"] for item in bad["errors"]],
                ["READ_ERROR"],
            )

            wrong = root / "diagram.txt"
            wrong.write_text("plain text\n", encoding="utf-8")
            unsupported = self.mod.lint_target(wrong, self.style)
            self.assertEqual(unsupported["target"], str(wrong))
            self.assertEqual(unsupported["waivers"], [])
            self.assertEqual(len(unsupported["errors"]), 1)
            err = unsupported["errors"][0]
            self.assertEqual(err["path"], str(wrong))
            self.assertEqual(err["line"], 1)
            self.assertEqual(err["rule"], "UNSUPPORTED_TARGET")
            self.assertIn(".tex or .svg", err["message"])

    def test_pdf_missing_and_tool_missing(self) -> None:
        def boom(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("unexpected tool call")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing.pdf"
            result = self.mod.run_pdf_checks(
                missing,
                89.0,
                self.style,
                which=boom,
                runner=boom,
            )
            self.assertEqual(
                result,
                [
                    {
                        "line": 0,
                        "rule": "PDF_MISSING",
                        "message": f"PDF file not found: {missing}",
                    }
                ],
            )

            pdf = root / "figure.pdf"
            pdf.write_bytes(b"%PDF-1.4\n")
            looked_up: list[str] = []

            def none_which(tool: str) -> None:
                looked_up.append(tool)
                return None

            result = self.mod.run_pdf_checks(
                pdf,
                89.0,
                self.style,
                which=none_which,
                runner=boom,
            )
            self.assertEqual(
                [item["rule"] for item in result],
                ["PDF_TOOL_MISSING"] * 3,
            )
            self.assertEqual(
                looked_up,
                ["pdfinfo", "pdffonts", "pdfimages"],
            )
            for error, tool in zip(result, looked_up):
                self.assertEqual(error["line"], 0)
                self.assertIn(tool, error["message"])

            partial = self.mod.run_pdf_checks(
                pdf,
                89.0,
                self.style,
                which=lambda tool: (
                    None if tool == "pdffonts" else f"/fake/{tool}"
                ),
                runner=boom,
            )
            self.assertEqual(
                [item["rule"] for item in partial],
                ["PDF_TOOL_MISSING"],
            )
            self.assertIn("pdffonts", partial[0]["message"])

    def test_pdf_tool_failures_and_runner_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "figure.pdf"
            pdf.write_bytes(b"%PDF-1.4\n")
            calls: list[tuple[list[str], dict[str, Any]]] = []

            def runner(argv: list[str], **kwargs: Any) -> Any:
                calls.append((list(argv), dict(kwargs)))
                tool = Path(argv[0]).name
                if tool == "pdfinfo":
                    return self._proc(returncode=2, stderr="bad info")
                if tool == "pdffonts":
                    return self._proc(returncode=1, stdout="out detail")
                raise OSError("missing binary")

            result = self.mod.run_pdf_checks(
                pdf,
                89.0,
                self.style,
                which=self._which,
                runner=runner,
            )
            self.assertEqual(
                [item["rule"] for item in result],
                ["PDF_TOOL_FAILED"] * 3,
            )
            self.assertEqual(
                [item["message"] for item in result],
                [
                    "pdfinfo exited 2: bad info",
                    "pdffonts exited 1: out detail",
                    "pdfimages failed to run: missing binary",
                ],
            )
            self.assertEqual(
                [entry[0] for entry in calls],
                [
                    ["/fake/pdfinfo", str(pdf)],
                    ["/fake/pdffonts", str(pdf)],
                    ["/fake/pdfimages", "-list", str(pdf)],
                ],
            )
            for _, kwargs in calls:
                self.assertEqual(
                    kwargs,
                    {
                        "capture_output": True,
                        "text": True,
                        "check": False,
                    },
                )

            bad_outputs = self._outputs(
                fonts=(
                    "name type\n--- ---\n"
                    "ABCDEF+DejaVuSans Type1\n"
                ),
                images="page num\n--- ---\n 1 0 image\n",
            )

            def failing_runner(
                argv: list[str],
                **kwargs: Any,
            ) -> Any:
                tool = Path(argv[0]).name
                if tool == "pdfinfo":
                    return self._proc(returncode=4, stderr="")
                return self._proc(stdout=bad_outputs.get(tool, ""))

            early = self.mod.run_pdf_checks(
                pdf,
                89.0,
                self.style,
                which=self._which,
                runner=failing_runner,
            )
            self.assertEqual(len(early), 1)
            self.assertEqual(early[0]["rule"], "PDF_TOOL_FAILED")
            self.assertEqual(early[0]["message"], "pdfinfo exited 4: ")

    def test_pdf_page_width_parsing_and_tolerance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "figure.pdf"
            pdf.write_bytes(b"%PDF-1.4\n")
            expected_pt = 89.0 * 72.0 / 25.4

            def run_info(width_mm: float | None, info: str) -> list[Any]:
                outputs = {
                    "pdfinfo": info,
                    "pdffonts": "",
                    "pdfimages": "",
                }
                return self.mod.run_pdf_checks(
                    pdf,
                    width_mm,
                    self.style,
                    which=self._which,
                    runner=self._runner_from(outputs),
                )

            exact = f"Page size: {expected_pt:.3f} x 200.000 pts\n"
            self.assertEqual(run_info(89.0, exact), [])

            for delta in (0.49, -0.49):
                with self.subTest(delta=delta):
                    value = expected_pt + delta
                    info = f"Page size: {value:.3f} x 200.000 pts\n"
                    self.assertEqual(run_info(89.0, info), [])

            for delta in (0.51, -0.51):
                with self.subTest(delta=delta):
                    value = expected_pt + delta
                    info = f"Page size: {value:.3f} x 200.000 pts\n"
                    errors = run_info(89.0, info)
                    self.assertEqual(
                        [item["rule"] for item in errors],
                        ["PDF_PAGE_WIDTH"],
                    )
                    self.assertIn(
                        "does not match 89.0 mm",
                        errors[0]["message"],
                    )

            unparseable = run_info(89.0, "Producer: fake\n")
            self.assertEqual(
                [item["rule"] for item in unparseable],
                ["PDF_PAGE_WIDTH"],
            )
            self.assertIn(
                "could not parse Page size",
                unparseable[0]["message"],
            )
            self.assertEqual(
                run_info(None, "Producer: fake\n"),
                [],
            )

    def test_pdf_fonts_and_raster_images(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "figure.pdf"
            pdf.write_bytes(b"%PDF-1.4\n")

            def run_outputs(fonts: str, images: str) -> list[Any]:
                outputs = self._outputs(
                    width_mm=None,
                    fonts=fonts,
                    images=images,
                )
                return self.mod.run_pdf_checks(
                    pdf,
                    None,
                    self.style,
                    which=self._which,
                    runner=self._runner_from(outputs),
                )

            fonts_ok = (
                "name type\n--- ---\n"
                "ABCDEF+STIXTwoText CID\n"
                "Helvetica Type1\n"
                "XYZABC+LiberationSans Type1\n"
            )
            self.assertEqual(run_outputs(fonts_ok, ""), [])

            header_only = (
                "DejaVuSans name type\n--- ---\n"
                "STIXTwoText Type1\n"
            )
            self.assertEqual(run_outputs(header_only, ""), [])

            bad_fonts = (
                "name type\n--- ---\n"
                "ABCDEF+DejaVuSans Type1\n"
                "Courier Type1\n"
            )
            errors = run_outputs(bad_fonts, "")
            self.assertEqual(
                [item["rule"] for item in errors],
                ["PDF_FONT_NOT_ALLOWED", "PDF_FONT_NOT_ALLOWED"],
            )
            self.assertIn(
                "ABCDEF+DejaVuSans",
                errors[0]["message"],
            )
            self.assertIn("Courier", errors[1]["message"])

            images_ok = "page num type\n--- ---\n"
            self.assertEqual(run_outputs("", images_ok), [])
            images = (
                "page num type\n--- ---\n"
                " 1 0 image 10 10 1 0\n"
                " 2 1 image 20 20 1 0\n"
            )
            raster = run_outputs("", images)
            self.assertEqual(
                [item["rule"] for item in raster],
                ["PDF_RASTER_IMAGE"],
            )
            self.assertIn(
                "PDF embeds 2 raster image row(s)",
                raster[0]["message"],
            )
            self.assertIn("first: 1 0 image", raster[0]["message"])

            header_raster = (
                " 9 9 image before separator\n--- ---\n"
            )
            self.assertEqual(run_outputs("", header_raster), [])

            combined = run_outputs(
                "name type\n--- ---\nABCDEF+DejaVuSans Type1\n",
                images,
            )
            self.assertEqual(
                [item["rule"] for item in combined],
                ["PDF_FONT_NOT_ALLOWED", "PDF_RASTER_IMAGE"],
            )

    def test_lint_target_pdf_integration_and_non_waivable(self) -> None:
        expected_nonwaivable = {
            "MISSING_HEADER",
            "MALFORMED_HEADER",
            "MALFORMED_WAIVER",
            "READ_ERROR",
            "UNSUPPORTED_TARGET",
            "PDF_MISSING",
            "PDF_TOOL_MISSING",
            "PDF_TOOL_FAILED",
            "PDF_PAGE_WIDTH",
            "PDF_FONT_NOT_ALLOWED",
            "PDF_RASTER_IMAGE",
        }
        self.assertEqual(
            self.mod.NON_WAIVABLE,
            expected_nonwaivable,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tex = root / "diagram.tex"
            tex.write_text(self.template_source, encoding="utf-8")
            pdf = root / "diagram.pdf"
            pdf.write_bytes(b"%PDF-1.4\n")
            outputs = self._clean_outputs()
            calls: list[Any] = []
            clean = self.mod.lint_target(
                tex,
                self.style,
                pdf_path=pdf,
                which=self._which,
                runner=self._runner_from(outputs, calls),
            )
            self.assertEqual(clean["target"], str(tex))
            self.assertEqual(clean["errors"], [])
            self.assertEqual(clean["waivers"], [])
            self.assertEqual(len(calls), 3)

            waived = root / "waived.tex"
            waived.write_text(
                self.template_source
                + "% afr-style-waiver: PDF_FONT_NOT_ALLOWED - try\n",
                encoding="utf-8",
            )
            bad_font_outputs = self._outputs(
                fonts=(
                    "name type\n--- ---\n"
                    "ABCDEF+DejaVuSans Type1\n"
                ),
                images="page num\n--- ---\n",
            )
            bad = self.mod.lint_target(
                waived,
                self.style,
                pdf_path=pdf,
                which=self._which,
                runner=self._runner_from(bad_font_outputs),
            )
            self.assertEqual(
                [item["rule"] for item in bad["errors"]],
                ["PDF_FONT_NOT_ALLOWED"],
            )
            self.assertEqual(
                [item["rule"] for item in bad["waivers"]],
                ["PDF_FONT_NOT_ALLOWED"],
            )

            missing_pdf = self.mod.lint_target(
                waived,
                self.style,
                pdf_path=root / "absent.pdf",
                which=self._which,
                runner=self._runner_from(outputs),
            )
            self.assertEqual(
                [item["rule"] for item in missing_pdf["errors"]],
                ["PDF_MISSING"],
            )
            self.assertEqual(
                [item["rule"] for item in missing_pdf["waivers"]],
                ["PDF_FONT_NOT_ALLOWED"],
            )

    def test_cli_clean_and_missing_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tex = root / "diagram.tex"
            tex.write_text(self.template_source, encoding="utf-8")
            missing = root / "missing.pdf"

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = self.mod.main([str(tex), "--json"])
            self.assertEqual(rc, 0)
            report = json.loads(buf.getvalue())
            self.assertEqual(
                set(report),
                {
                    "ok",
                    "target",
                    "errors",
                    "waivers",
                    "error_count",
                    "waiver_count",
                },
            )
            self.assertTrue(report["ok"])
            self.assertEqual(report["target"], str(tex))
            self.assertEqual(report["errors"], [])
            self.assertEqual(report["waivers"], [])
            self.assertEqual(report["error_count"], 0)
            self.assertEqual(report["waiver_count"], 0)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = self.mod.main([str(tex)])
            self.assertEqual(rc, 0)
            self.assertIn(
                f"OK: {tex} clean, 0 waiver(s)",
                buf.getvalue(),
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = self.mod.main(
                    [str(tex), "--pdf", str(missing), "--json"]
                )
            self.assertEqual(rc, 1)
            report = json.loads(buf.getvalue())
            self.assertFalse(report["ok"])
            self.assertEqual(report["error_count"], 1)
            self.assertEqual(
                report["errors"],
                [
                    {
                        "path": str(tex),
                        "line": 0,
                        "rule": "PDF_MISSING",
                        "message": f"PDF file not found: {missing}",
                    }
                ],
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = self.mod.main([str(tex), "--pdf", str(missing)])
            self.assertEqual(rc, 1)
            text = buf.getvalue()
            self.assertIn(f"{tex}:0: PDF_MISSING:", text)
            self.assertIn(str(missing), text)
            self.assertNotIn("OK:", text)


class BootstrapProfileTests(unittest.TestCase):
    """Verify bootstrap profile scaffolds, parity, and CLI validation."""

    MINIMAL_PY_FILES = {
        "AGENTS.md",
        "workbook.md",
        "brief.md",
        "next-session-prompts.md",
        "BUGS.md",
        ".gitignore",
        ".agents/protected-paths.txt",
        "audits/README.md",
        "scripts/disk-sweep.sh",
        "pyproject.toml",
        "src/project/__init__.py",
        "tests/test_smoke.py",
    }
    BIG_PY_ADDITIONS = {
        "strategy-map.md",
        "CHANGELOG.md",
        "numerics/README.md",
        "Pipeline/README.md",
        "handoff/README.md",
        "handoff/INBOX.md",
        "handoff/hx.sh",
        "handoff/msgs/.gitkeep",
        "handoff/archive/.gitkeep",
    }
    LATEX_FULL_FILES = {
        "AGENTS.md",
        "workbook.tex",
        "brief.tex",
        "bigPicture.tex",
        "strategy-map.md",
        "CHANGELOG.md",
        "next-session-prompts.md",
        "BUGS.md",
        ".gitignore",
        ".agents/protected-paths.txt",
        "numerics/README.md",
        "Pipeline/README.md",
        "audits/README.md",
        "scripts/disk-sweep.sh",
        "scripts/git-push-both.sh",
        "handoff/README.md",
        "handoff/INBOX.md",
        "handoff/hx.sh",
        "handoff/msgs/.gitkeep",
        "handoff/archive/.gitkeep",
    }

    def _prepare(
        self,
        root: Path,
        name: str,
    ) -> tuple[Path, Path, Path]:
        cwd = root / f"{name}_cwd"
        home = root / f"{name}_home"
        tmpdir = root / f"{name}_tmp"
        for path in (cwd, home, tmpdir):
            path.mkdir()
        return cwd, home, tmpdir

    def _run_bootstrap(
        self,
        cwd: Path,
        home: Path,
        args: list[str] | None = None,
        answers: list[str] | None = None,
        tmpdir: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["BOOTSTRAP_STDIN"] = "1"
        env["HOME"] = str(home)
        if tmpdir is not None:
            env["TMPDIR"] = str(tmpdir)
        text_input = ""
        if answers is not None:
            text_input = "\n".join(answers) + "\n"
        return subprocess.run(
            ["sh", str(BOOTSTRAP), *(args or [])],
            input=text_input,
            text=True,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            timeout=30,
            check=False,
        )

    @staticmethod
    def _tree(root: Path) -> dict[str, bytes]:
        return {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted(root.rglob("*"))
            if path.is_file()
        }

    def _assert_doc_lint_clean(
        self,
        project: Path,
        relatives: list[str],
    ) -> None:
        for rel in relatives:
            with self.subTest(doc=rel):
                proc = subprocess.run(
                    [
                        "bash",
                        str(DOC_LINT),
                        str(project / rel),
                        "--root",
                        str(project),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"{rel}:\n{proc.stdout}\n{proc.stderr}",
                )
                self.assertIn("0 unresolved pointers", proc.stdout)
                self.assertNotIn("NOT FOUND", proc.stdout)

    def test_python_ml_minimal_tree_content_and_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cwd, home, tmpdir = self._prepare(root, "minimal")
            answers = ["Demo ML", "Ada", "n", "n", "n", "n", "n"]
            proc = self._run_bootstrap(
                cwd,
                home,
                ["--profile", "python-ml"],
                answers,
                tmpdir,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            tree = self._tree(cwd)
            self.assertEqual(set(tree), self.MINIMAL_PY_FILES)
            self.assertTrue(
                (cwd / "scripts" / "disk-sweep.sh").stat().st_mode & 0o111
            )

            agents = tree["AGENTS.md"].decode("utf-8")
            workbook = tree["workbook.md"].decode("utf-8")
            brief = tree["brief.md"].decode("utf-8")
            prompts = tree["next-session-prompts.md"].decode("utf-8")
            bugs = tree["BUGS.md"].decode("utf-8")
            self.assertIn("# AGENTS.md - Demo ML", agents)
            self.assertIn("# Demo ML - workbook", workbook)
            self.assertIn("# Demo ML - brief", brief)
            self.assertIn("Project: Demo ML", prompts)
            self.assertEqual(workbook.count("Author: Ada"), 1)
            self.assertEqual(brief.count("Author: Ada"), 1)
            self.assertIn("Commit author: Ada", agents)
            self.assertIn("Standing rule (Ada, ", bugs)
            for rel in (
                "AGENTS.md",
                "workbook.md",
                "brief.md",
                "next-session-prompts.md",
            ):
                text = tree[rel].decode("utf-8")
                for marker in (
                    "[Project Title]",
                    "[Project Name]",
                    "[Author Name]",
                ):
                    self.assertNotIn(marker, text, rel)
            self.assertNotIn("[Author Name]", bugs)
            self.assertNotIn("[DATE]", bugs)

            self.assertNotIn("## Handover to the other agent", agents)
            self.assertNotIn("## Numerics", agents)
            self.assertNotIn("## Pipeline workflow", agents)
            self.assertNotIn("**handoff/**", agents)
            self.assertNotIn("**strategy-map.md", agents)
            self.assertNotIn("**numerics/**", agents)
            self.assertNotIn("CHANGELOG.md", agents)
            self.assertNotIn("bigPicture.tex", agents)
            self.assertIn("workbook.md", agents)

            self.assertNotIn("strategy-map.md", tree)
            self.assertNotIn("CHANGELOG.md", tree)
            self.assertFalse(any(name.endswith(".tex") for name in tree))

            pyproject = tomllib.loads(tree["pyproject.toml"].decode("utf-8"))
            self.assertEqual(pyproject["project"]["name"], "project")
            self.assertEqual(pyproject["project"]["version"], "0.1.0")
            self.assertEqual(
                pyproject["project"]["requires-python"],
                ">=3.10",
            )
            self.assertIn(
                "pytest",
                " ".join(
                    pyproject["project"]["optional-dependencies"]["dev"]
                ),
            )
            self.assertEqual(
                pyproject["tool"]["pytest"]["ini_options"]["testpaths"],
                ["tests"],
            )

            smoke_env = os.environ.copy()
            smoke_env["PYTHONDONTWRITEBYTECODE"] = "1"
            smoke = subprocess.run(
                [
                    PYTHON,
                    "-B",
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    "tests",
                ],
                cwd=str(cwd),
                env=smoke_env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(
                smoke.returncode,
                0,
                smoke.stdout + smoke.stderr,
            )
            self.assertFalse(list(cwd.rglob("__pycache__")))

            self._assert_doc_lint_clean(
                cwd,
                ["AGENTS.md", "workbook.md", "brief.md"],
            )

            cfg = json.loads(
                (home / ".gemini" / "config" / "plugins.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(
                cfg,
                {
                    "entries": [
                        {
                            "path": str(REPO_ROOT / "plugins"),
                            "include_only": ["research-core"],
                        }
                    ]
                },
            )
            self.assertFalse((cwd / ".agents" / "plugins.json").exists())
            self.assertIn("Author name:", proc.stdout)
            self.assertNotIn(
                "Author name (for the LaTeX documents):",
                proc.stdout,
            )
            self.assertNotIn("adds bigPicture.tex", proc.stdout)
            self.assertIn(
                "Read AGENTS.md, workbook.md,\n"
                "brief.md, next-session-prompts.md, and BUGS.md.",
                proc.stdout,
            )
            self.assertIn(
                "(adds strategy-map.md, CHANGELOG.md)",
                proc.stdout,
            )

    def test_python_ml_big_numerics_handoff_and_lit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cwd, home, tmpdir = self._prepare(root, "big")
            answers = ["Big ML", "Bob", "y", "n", "y", "y", "n"]
            proc = self._run_bootstrap(
                cwd,
                home,
                ["--profile=python-ml", "--with-lit"],
                answers,
                tmpdir,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            tree = self._tree(cwd)
            self.assertEqual(
                set(tree),
                self.MINIMAL_PY_FILES | self.BIG_PY_ADDITIONS,
            )
            self.assertFalse(any(name.endswith(".tex") for name in tree))

            agents = tree["AGENTS.md"].decode("utf-8")
            self.assertIn("## Handover to the other agent", agents)
            self.assertIn("## Numerics", agents)
            self.assertIn("## Pipeline workflow", agents)
            self.assertIn("**handoff/**", agents)
            self.assertIn("**strategy-map.md", agents)
            self.assertIn("**numerics/**", agents)
            self.assertIn("CHANGELOG.md", agents)
            self.assertIn("workbook.md", agents)
            self.assertNotIn("workbook.tex", agents)
            self.assertIn("# Big ML - workbook", tree["workbook.md"].decode())
            self.assertIn("Author: Bob", tree["workbook.md"].decode())
            self.assertEqual(tree["handoff/msgs/.gitkeep"], b"")
            self.assertEqual(tree["handoff/archive/.gitkeep"], b"")
            self.assertTrue(
                (cwd / "handoff" / "hx.sh").stat().st_mode & 0o111
            )
            self.assertFalse(
                (cwd / "scripts" / "git-push-both.sh").exists()
            )

            self._assert_doc_lint_clean(cwd, ["AGENTS.md"])

            cfg = json.loads(
                (home / ".gemini" / "config" / "plugins.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(
                cfg["entries"][0]["include_only"],
                [
                    "research-core",
                    "research-experiments",
                    "research-lit",
                ],
            )
            self.assertEqual(
                cfg["entries"][0]["path"],
                str(REPO_ROOT / "plugins"),
            )
            self.assertNotIn("bigPicture.tex", proc.stdout)
            self.assertIn(
                "brief.md, strategy-map.md, CHANGELOG.md, "
                "next-session-prompts.md, and BUGS.md.",
                proc.stdout,
            )

    def test_default_and_latex_profile_are_byte_identical(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cwd_a, home_a, tmp_a = self._prepare(root, "default")
            cwd_b, home_b, tmp_b = self._prepare(root, "explicit")
            answers = [
                "Parity Project",
                "Casey",
                "y",
                "y",
                "y",
                "y",
                "n",
            ]
            proc_a = self._run_bootstrap(
                cwd_a,
                home_a,
                [],
                answers,
                tmp_a,
            )
            proc_b = self._run_bootstrap(
                cwd_b,
                home_b,
                ["--profile", "latex"],
                answers,
                tmp_b,
            )
            self.assertEqual(
                proc_a.returncode,
                0,
                proc_a.stderr + proc_a.stdout,
            )
            self.assertEqual(
                proc_b.returncode,
                0,
                proc_b.stderr + proc_b.stdout,
            )
            self.assertEqual(proc_a.stdout, proc_b.stdout)
            self.assertEqual(proc_a.stderr, proc_b.stderr)
            tree_a = self._tree(cwd_a)
            tree_b = self._tree(cwd_b)
            self.assertEqual(set(tree_a), self.LATEX_FULL_FILES)
            self.assertEqual(tree_a, tree_b)

            for name in (
                "workbook.md",
                "brief.md",
                "pyproject.toml",
                "src/project/__init__.py",
                "tests/test_smoke.py",
            ):
                self.assertNotIn(name, tree_a)
            self.assertIn("workbook.tex", tree_a)
            self.assertIn("brief.tex", tree_a)
            self.assertIn("bigPicture.tex", tree_a)

            out = proc_a.stdout
            self.assertIn("Author name (for the LaTeX documents):", out)
            self.assertIn("adds bigPicture.tex, strategy-map.md, CHANGELOG.md", out)
            self.assertIn(
                "Read AGENTS.md, workbook.tex,\n"
                "brief.tex, bigPicture.tex, strategy-map.md, "
                "next-session-prompts.md, and BUGS.md.",
                out,
            )
            for home in (home_a, home_b):
                cfg = json.loads(
                    (
                        home / ".gemini" / "config" / "plugins.json"
                    ).read_text(encoding="utf-8")
                )
                self.assertEqual(
                    cfg["entries"][0]["include_only"],
                    ["research-core", "research-experiments"],
                )

    def test_profile_help_and_invalid_values_write_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cwd, home, tmpdir = self._prepare(root, "flags")

            def assert_empty() -> None:
                self.assertEqual(list(cwd.iterdir()), [])
                self.assertEqual(list(home.iterdir()), [])
                self.assertEqual(list(tmpdir.iterdir()), [])

            proc = self._run_bootstrap(
                cwd,
                home,
                ["--help"],
                None,
                tmpdir,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for token in (
                "--profile",
                "latex|python-ml",
                "--with-lit",
                "--vendor",
                "--help",
            ):
                self.assertIn(token, proc.stdout)
            self.assertIn("--profile <name>", proc.stdout)
            assert_empty()

            invalid = [
                (["--profile"], "--profile requires a value"),
                (["--profile", "bogus"], "unknown profile: bogus"),
                (["--profile=html"], "unknown profile: html"),
                (["--profile="], "unknown profile:"),
            ]
            for args, needle in invalid:
                with self.subTest(args=args):
                    proc = self._run_bootstrap(
                        cwd,
                        home,
                        args,
                        None,
                        tmpdir,
                    )
                    self.assertEqual(proc.returncode, 1)
                    self.assertIn(needle, proc.stderr)
                    assert_empty()

    def test_python_ml_rerun_skips_existing_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cwd, home, tmpdir = self._prepare(root, "rerun")
            answers = ["First Title", "Alice", "n", "n", "n", "n", "n"]
            first = self._run_bootstrap(
                cwd,
                home,
                ["--profile", "python-ml"],
                answers,
                tmpdir,
            )
            self.assertEqual(first.returncode, 0, first.stderr + first.stdout)

            (cwd / "workbook.md").write_text(
                "CUSTOM WORKBOOK\n",
                encoding="utf-8",
            )
            (cwd / "pyproject.toml").write_text(
                "CUSTOM PYPROJECT\n",
                encoding="utf-8",
            )
            agents_before = (cwd / "AGENTS.md").read_bytes()
            brief_before = (cwd / "brief.md").read_bytes()
            bugs_before = (cwd / "BUGS.md").read_bytes()
            keys_before = set(self._tree(cwd))

            rerun_answers = [
                "Second Title",
                "Bob",
                "n",
                "n",
                "n",
                "n",
                "n",
            ]
            second = self._run_bootstrap(
                cwd,
                home,
                ["--profile", "python-ml"],
                rerun_answers,
                tmpdir,
            )
            self.assertEqual(
                second.returncode,
                0,
                second.stderr + second.stdout,
            )
            self.assertIn(
                "skip AGENTS.md (already exists -- not overwriting)",
                second.stdout,
            )
            self.assertIn(
                "skip workbook.md (already exists -- not overwriting)",
                second.stdout,
            )
            self.assertIn(
                "skip pyproject.toml (already exists -- not overwriting)",
                second.stdout,
            )
            self.assertEqual(
                (cwd / "workbook.md").read_text(encoding="utf-8"),
                "CUSTOM WORKBOOK\n",
            )
            self.assertEqual(
                (cwd / "pyproject.toml").read_text(encoding="utf-8"),
                "CUSTOM PYPROJECT\n",
            )
            self.assertEqual((cwd / "AGENTS.md").read_bytes(), agents_before)
            self.assertEqual((cwd / "brief.md").read_bytes(), brief_before)
            self.assertEqual((cwd / "BUGS.md").read_bytes(), bugs_before)
            self.assertEqual(set(self._tree(cwd)), keys_before)
            self.assertEqual(list(tmpdir.iterdir()), [])


class HooksMetadataTests(unittest.TestCase):
    """Verify optional Antigravity metadata.user_markdown payloads."""

    def _run_hook(
        self,
        args: list[str],
        payload: dict[str, Any],
        env_extra: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any], str]:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run(
            [PYTHON, "-B", *args],
            input=json.dumps(payload),
            text=True,
            cwd=str(RESEARCH_CORE),
            env=env,
            capture_output=True,
            timeout=15,
            check=False,
        )
        parsed = json.loads(proc.stdout) if proc.stdout.strip() else {}
        return proc.returncode, parsed, proc.stderr

    def _assert_nested_message(
        self,
        out: dict[str, Any],
        system_message: str,
        user_markdown: str,
    ) -> None:
        self.assertEqual(set(out), {"injectSteps"})
        self.assertEqual(len(out["injectSteps"]), 1)
        step = out["injectSteps"][0]
        self.assertEqual(set(step), {"systemMessage"})
        self.assertNotIn("metadata", step)
        message = step["systemMessage"]
        self.assertIsInstance(message, dict)
        self.assertEqual(
            set(message),
            {"systemMessage", "metadata"},
        )
        self.assertEqual(message["systemMessage"], system_message)
        self.assertEqual(
            message["metadata"],
            {"user_markdown": user_markdown},
        )

    def test_session_brief_nested_metadata_and_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            ws.mkdir()
            (ws / "AGENTS.md").write_text("# AGENTS.md\n", encoding="utf-8")
            (ws / "next-session-prompts.md").write_text(
                "## Next: nested metadata\n",
                encoding="utf-8",
            )
            rc, out, err = self._run_hook(
                ["./hooks/session-brief.py"],
                {"cwd": str(ws), "hookEventName": "SessionStart"},
            )
            self.assertEqual(rc, 0, err)
            self.assertEqual(err, "")
            brief = "\n".join(
                [
                    "[research-core session brief]",
                    "Git: not a git repo",
                    "Next task: Next: nested metadata",
                ]
            )
            markdown = "\n".join(
                [
                    "### [research-core session brief]",
                    "",
                    "- Git: not a git repo",
                    "- Next task: Next: nested metadata",
                ]
            )
            self._assert_nested_message(out, brief, markdown)

            empty_ws = root / "empty"
            empty_ws.mkdir()
            rc, out, err = self._run_hook(
                ["./hooks/session-brief.py"],
                {"cwd": str(empty_ws), "hookEventName": "SessionStart"},
            )
            self.assertEqual((rc, out, err), (0, {}, ""))

    def test_context_checkpoint_nested_metadata_and_debounce(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            art = root / "art"
            ws.mkdir()
            art.mkdir()
            env = {"AGY_CHECKPOINT_STEPS": "10"}
            payload = {
                "conversationId": "meta-c1",
                "cwd": str(ws),
                "artifactDirectoryPath": str(art),
            }

            def run_steps(steps: int) -> tuple[int, dict[str, Any], str]:
                step_payload = dict(payload, initialNumSteps=steps)
                return self._run_hook(
                    ["./hooks/context-checkpoint.py"],
                    step_payload,
                    env,
                )

            rc, out, err = run_steps(9)
            self.assertEqual((rc, out, err), (0, {}, ""))

            rc, out, err = run_steps(10)
            self.assertEqual(rc, 0, err)
            expected_message = (
                "context-checkpoint: trajectory has reached 10 steps. "
                "Before running /compact or ending this session, run the "
                "session-checkpoint skill to refresh AGENTS.md Current "
                "status, update next-session-prompts.md, and snapshot state."
            )
            expected_markdown = (
                "**Context checkpoint:** trajectory has reached 10 steps. "
                "Run `session-checkpoint` before `/compact` or ending the "
                "session."
            )
            self._assert_nested_message(
                out,
                expected_message,
                expected_markdown,
            )

            rc, out, err = run_steps(10)
            self.assertEqual((rc, out, err), (0, {}, ""))
            rc, out, err = run_steps(15)
            self.assertEqual((rc, out, err), (0, {}, ""))

            rc, out, err = run_steps(20)
            self.assertEqual(rc, 0, err)
            expected_message_20 = (
                "context-checkpoint: trajectory has reached 20 steps. "
                "Before running /compact or ending this session, run the "
                "session-checkpoint skill to refresh AGENTS.md Current "
                "status, update next-session-prompts.md, and snapshot state."
            )
            expected_markdown_20 = (
                "**Context checkpoint:** trajectory has reached 20 steps. "
                "Run `session-checkpoint` before `/compact` or ending the "
                "session."
            )
            self._assert_nested_message(
                out,
                expected_message_20,
                expected_markdown_20,
            )
            state_files = list((art / "scratch").glob("checkpoint_state_*.json"))
            self.assertEqual(len(state_files), 1)

    def test_pipeline_guard_nested_metadata_record_consume(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            art = root / "art"
            (ws / "Pipeline").mkdir(parents=True)
            (ws / "numerics").mkdir()
            art.mkdir()
            (ws / "Pipeline" / "engine.md").write_text(
                "# engine\n",
                encoding="utf-8",
            )
            record_payload = {
                "cwd": str(ws),
                "artifactDirectoryPath": str(art),
                "conversationId": "pmeta",
                "toolCall": {
                    "name": "edit_file",
                    "args": {"Path": "numerics/calc.py"},
                },
            }
            rc, out, err = self._run_hook(
                ["./hooks/pipeline-guard.py", "--record"],
                record_payload,
            )
            self.assertEqual((rc, out, err), (0, {}, ""))
            nudge_files = list((art / "scratch").glob("pipeline_nudge_*.json"))
            self.assertEqual(len(nudge_files), 1)

            consume_payload = {
                "cwd": str(ws),
                "artifactDirectoryPath": str(art),
                "conversationId": "pmeta",
            }
            rc, out, err = self._run_hook(
                ["./hooks/pipeline-guard.py", "--consume"],
                consume_payload,
            )
            self.assertEqual(rc, 0, err)
            self.assertEqual(err, "")
            nudge = (
                "pipeline-guard: you edited main code 'calc.py'. "
                "Run /check-pipeline on its Pipeline/ doc to detect drift, "
                "and consider a read-only pipeline-auditor pass."
            )
            markdown = f"**Pipeline guard**\n\n{nudge}"
            self._assert_nested_message(out, nudge, markdown)

            rc, out, err = self._run_hook(
                ["./hooks/pipeline-guard.py", "--consume"],
                consume_payload,
            )
            self.assertEqual((rc, out, err), (0, {}, ""))


class LeakScanTests(unittest.TestCase):
    """Verify Wave 4 files contain no private or environment-specific tokens."""

    def _banned_tokens(self) -> list[str]:
        tokens = [
            "IA" + "SBS",
            "ia" + "sbs-hpc",
            "2602" + "_",
            "/home/" + "sheldon",
            "pony" + "tail",
            "nature" + "-writing",
            "hpc.ia" + "sbs",
            "opencode" + "_3",
            "~/" + ".agents",
            "~/.gemini/" + "config/skills",
        ]
        for number in ("01", "03", "05", "06", "09", "11"):
            tokens.append("nod" + number)
        return tokens

    def _scan_paths(self) -> list[Path]:
        skill_root = RESEARCH_CORE / "skills"
        roots = [
            RESEARCH_CORE / "assets",
            skill_root / "academic-prose",
            skill_root / "manuscript-writing",
            skill_root / "peer-review-rebuttal",
            skill_root / "publication-figures",
            skill_root / "publication-schematics",
            skill_root / "statistical-audit",
            REPO_ROOT / "starter" / "python-ml",
        ]
        files = [
            RESEARCH_CORE / "hooks" / "session-brief.py",
            RESEARCH_CORE / "hooks" / "context-checkpoint.py",
            RESEARCH_CORE / "hooks" / "pipeline-guard.py",
            (
                RESEARCH_EXPERIMENTS
                / "skills"
                / "experiment-gate"
                / "SKILL.md"
            ),
            (
                RESEARCH_EXPERIMENTS
                / "skills"
                / "run-experiment"
                / "SKILL.md"
            ),
            BOOTSTRAP,
            REPO_ROOT / "README.md",
            REPO_ROOT / "tests" / "test_hooks.py",
            Path(__file__).resolve(),
        ]
        paths: set[Path] = set()
        for root in roots:
            self.assertTrue(root.is_dir(), f"missing scan root: {root}")
            for path in root.rglob("*"):
                if not path.is_file():
                    continue
                if "__pycache__" in path.parts or path.suffix == ".pyc":
                    continue
                paths.add(path.resolve())
        for path in files:
            self.assertTrue(path.is_file(), f"missing scan file: {path}")
            paths.add(path.resolve())
        return sorted(paths)

    def test_wave4_files_contain_no_banned_leaks(self) -> None:
        tokens = self._banned_tokens()
        self.assertEqual(len(tokens), 16)
        paths = self._scan_paths()
        self.assertGreater(len(paths), 20)
        hits: list[str] = []
        for path in paths:
            text = path.read_text(encoding="utf-8").casefold()
            relative = path.relative_to(REPO_ROOT).as_posix()
            for token in tokens:
                if token.casefold() in text:
                    hits.append(f"{relative}: {token}")
        self.assertEqual(hits, [])
