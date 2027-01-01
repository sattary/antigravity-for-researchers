#!/usr/bin/env python3
"""Static style linter for publication schematics in TeX or SVG.

The linter checks the schematic header, palette, typography, raster and
effect bans, and SVG viewBox width against the shared publication style
JSON. Optional PDF checks use poppler tools when available.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Callable

STYLE_PATH = (
    Path(__file__).resolve().parents[3]
    / "assets"
    / "publication-style"
    / "afr-style.json"
)
HEADER_KEYS = ("id", "width", "preset", "caption")
WIDTH_TOKENS = {"single", "double"}
TEX_HEADER_RE = re.compile(r"%\s*afr-schematic:\s*(.*)$")
SVG_HEADER_RE = re.compile(r"<!--\s*afr-schematic:\s*(.*?)\s*-->")
TEX_WAIVER_RE = re.compile(
    r"%\s*afr-style-waiver:\s*([A-Z][A-Z0-9_]*)\s*-\s*(.+?)\s*$"
)
SVG_WAIVER_RE = re.compile(
    r"<!--\s*afr-style-waiver:\s*([A-Z][A-Z0-9_]*)\s*-\s*(.+?)\s*-->"
)
NON_WAIVABLE = {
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
TEX_LOCAL_COLOR_RE = re.compile(r"\\(?:definecolor|colorlet)\b")
TEX_RAW_COLOR_RE = re.compile(
    r"\[(?:HTML|RGB|rgb|cmyk|gray)\]\s*\{|#[0-9A-Fa-f]{6}\b"
)
TEX_FONT_OVERRIDE_RE = re.compile(
    r"\\(?:setmainfont|setsansfont|setmonofont|newfontfamily|newfontface"
    r"|fontspec)\b|\\renewcommand\s*\{?\\familydefault"
)
TEX_MONOSPACE_RE = re.compile(r"\\texttt\b|\\ttfamily\b")
TEX_RASTER_RE = re.compile(r"\\include(?:graphics|svg)\b")
TEX_SHADOW_RE = re.compile(
    r"(?i)drop\s+shadow|shadows?\.blur|\\usetikzlibrary\{[^}]*shadows?\b"
)
TEX_GRADIENT_RE = re.compile(
    r"\\shade(?:draw)?\b|\b(?:top|bottom|left|right|middle|ball)\s+color\s*="
)
TEX_THREE_D_RE = re.compile(
    r"(?i)canvas\s+is\b|\\usetikzlibrary\{[^}]*\b3d\b"
    r"|[\[,]\s*3d\s*[,\]]"
)
SVG_FORBIDDEN_TAG_RE = re.compile(
    r"<\s*(image|filter|linearGradient|radialGradient|foreignObject)\b",
    re.IGNORECASE,
)
SVG_SHADOW_ATTR_RE = re.compile(r"\bfilter\s*=", re.IGNORECASE)
SVG_COLOR_ATTR_RE = re.compile(
    r"(?:fill|stroke|stop-color|color|flood-color|lighting-color)"
    r"\s*=\s*[\"']([^\"']*)[\"']",
    re.IGNORECASE,
)
SVG_FONT_ATTR_RE = re.compile(
    r"font-family\s*=\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)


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
    style: dict[str, Any],
) -> float:
    """Return the page width in millimetres for a preset and width token."""
    presets = style.get("journal_presets", {})
    if preset not in presets:
        raise ValueError(f"unknown journal preset: {preset}")
    if width not in WIDTH_TOKENS:
        raise ValueError(f"unknown width token: {width}")
    key = f"{width}_mm"
    return float(presets[preset][key])


def _line_at(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def parse_header(raw: str) -> tuple[dict[str, str], str | None]:
    """Parse comma-separated key=value schematic header fields."""
    fields: dict[str, str] = {}
    for part in raw.split(","):
        chunk = part.strip()
        if not chunk:
            continue
        if "=" not in chunk:
            return fields, f"missing '=' in header field: {chunk}"
        key, value = chunk.split("=", 1)
        key = key.strip().lower()
        value = value.strip()
        if not key or not value:
            return fields, f"empty key or value in header field: {chunk}"
        if key in fields:
            return fields, f"duplicate header key: {key}"
        fields[key] = value
    if not fields:
        return fields, "empty schematic header"
    return fields, None


def validate_header(
    fields: dict[str, str],
    style: dict[str, Any],
) -> list[str]:
    """Return human-readable header validation problems."""
    problems: list[str] = []
    for key in HEADER_KEYS:
        if not fields.get(key):
            problems.append(f"missing header field: {key}")
    if problems:
        return problems
    width = fields["width"]
    if width not in WIDTH_TOKENS:
        problems.append(f"header width must be single or double (got '{width}')")
    preset = fields["preset"]
    presets = style.get("journal_presets", {})
    if preset not in presets:
        options = ", ".join(sorted(presets))
        problems.append(f"header preset '{preset}' is unknown (choose: {options})")
    return problems


def strip_tex_comments(source: str) -> list[str]:
    """Strip unescaped TeX comments while preserving line numbers."""
    stripped: list[str] = []
    for line in source.splitlines():
        out_chars: list[str] = []
        escaped = False
        for ch in line:
            if ch == "%" and not escaped:
                break
            out_chars.append(ch)
            if ch == "\\":
                escaped = not escaped
            else:
                escaped = False
        stripped.append("".join(out_chars))
    return stripped


def strip_svg_comments(source: str) -> str:
    """Blank XML comments while preserving line numbers and offsets."""

    def _blank(match: re.Match[str]) -> str:
        text = match.group(0)
        return "".join("\n" if ch == "\n" else " " for ch in text)

    return re.sub(r"<!--.*?-->", _blank, source, flags=re.DOTALL)


def scan_tex_waivers(
    lines: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Collect TeX waiver directives and malformed waiver errors."""
    waivers: list[dict[str, Any]] = []
    malformed: list[dict[str, Any]] = []
    for lineno, line in enumerate(lines, start=1):
        if "afr-style-waiver" not in line:
            continue
        match = TEX_WAIVER_RE.search(line)
        if not match or not match.group(2).strip():
            malformed.append(
                {
                    "line": lineno,
                    "rule": "MALFORMED_WAIVER",
                    "message": "malformed waiver. Use: % afr-style-waiver: RULE - reason",
                }
            )
            continue
        waivers.append(
            {
                "line": lineno,
                "rule": match.group(1),
                "reason": match.group(2).strip(),
            }
        )
    return waivers, malformed


def scan_svg_waivers(
    lines: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Collect SVG waiver directives and malformed waiver errors."""
    waivers: list[dict[str, Any]] = []
    malformed: list[dict[str, Any]] = []
    for lineno, line in enumerate(lines, start=1):
        if "afr-style-waiver" not in line:
            continue
        match = SVG_WAIVER_RE.search(line)
        if not match or not match.group(2).strip():
            malformed.append(
                {
                    "line": lineno,
                    "rule": "MALFORMED_WAIVER",
                    "message": (
                        "malformed waiver. Use: "
                        "<!-- afr-style-waiver: RULE - reason -->"
                    ),
                }
            )
            continue
        waivers.append(
            {
                "line": lineno,
                "rule": match.group(1),
                "reason": match.group(2).strip(),
            }
        )
    return waivers, malformed


def _allowed_svg_colors(style: dict[str, Any]) -> set[str]:
    palette = style.get("palette", {})
    allowed = {str(value).lower() for value in palette.values()}
    allowed.update({"#fff", "#ffffff"})
    return allowed


def _normalize_name(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().strip("\"'")).lower()


def _allowed_svg_fonts(style: dict[str, Any]) -> set[str]:
    profiles = style.get("typography", {}).get("profiles", {})
    allowed = {"serif", "sans-serif"}
    for candidates in profiles.values():
        for candidate in candidates:
            allowed.add(_normalize_name(str(candidate)))
    return allowed


def _is_monospace_font(token: str) -> bool:
    lowered = token.lower()
    needles = ("monospace", "courier", "menlo", "consolas", "mono")
    return any(needle in lowered for needle in needles)


def _check_tex_style(source: str) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    seen: set[tuple[int, str, str]] = set()

    def add(line: int, rule: str, message: str) -> None:
        key = (line, rule, message)
        if key not in seen:
            seen.add(key)
            errors.append({"line": line, "rule": rule, "message": message})

    patterns = (
        (
            "LOCAL_COLOR_DEF",
            TEX_LOCAL_COLOR_RE,
            "define colors only in the shared afr-schematic.tex style",
        ),
        (
            "RAW_COLOR",
            TEX_RAW_COLOR_RE,
            "raw color specification. Use semantic palette styles",
        ),
        (
            "FONT_OVERRIDE",
            TEX_FONT_OVERRIDE_RE,
            "do not override fonts. Use the shared afr-schematic.tex style",
        ),
        (
            "MONOSPACE_FONT",
            TEX_MONOSPACE_RE,
            "monospace fonts are forbidden in schematics",
        ),
        (
            "RASTER_INCLUDE",
            TEX_RASTER_RE,
            "raster includes are forbidden in schematics",
        ),
        (
            "SHADOW",
            TEX_SHADOW_RE,
            "drop shadows are forbidden in schematics",
        ),
        (
            "GRADIENT",
            TEX_GRADIENT_RE,
            "gradients and shading are forbidden in schematics",
        ),
        (
            "THREE_D",
            TEX_THREE_D_RE,
            "3D projections are forbidden in schematics",
        ),
    )
    lines = strip_tex_comments(source)
    for lineno, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        for rule, regex, message in patterns:
            if regex.search(line):
                add(lineno, rule, message)
    return errors


def _check_svg_style(
    source: str,
    style: dict[str, Any],
    width_mm: float | None,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    seen: set[tuple[int, str, str]] = set()

    def add(line: int, rule: str, message: str) -> None:
        key = (line, rule, message)
        if key not in seen:
            seen.add(key)
            errors.append({"line": line, "rule": rule, "message": message})

    stripped = strip_svg_comments(source)
    root_match = re.search(
        r"<svg\b[^>]*>",
        stripped,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if root_match is None:
        add(1, "MISSING_VIEWBOX", "missing <svg> root with viewBox")
    else:
        root_tag = root_match.group(0)
        root_line = _line_at(stripped, root_match.start())
        vb_match = re.search(
            r"viewBox\s*=\s*[\"']([^\"']+)[\"']",
            root_tag,
            flags=re.IGNORECASE,
        )
        if vb_match is None:
            add(
                root_line,
                "MISSING_VIEWBOX",
                "root <svg> requires a viewBox attribute",
            )
        else:
            parts = [
                part
                for part in re.split(r"[,\s]+", vb_match.group(1).strip())
                if part
            ]
            nums: list[float] = []
            for part in parts:
                try:
                    nums.append(float(part))
                except ValueError:
                    nums = []
                    break
            if len(nums) != 4:
                add(
                    root_line,
                    "MISSING_VIEWBOX",
                    "viewBox must contain four numbers",
                )
            elif width_mm is not None:
                canvas = style.get("canvas", {})
                px_per_mm = float(canvas.get("svg_px_per_mm", 3.779528))
                expected = width_mm * px_per_mm
                actual = nums[2]
                if abs(actual - expected) > 0.1:
                    add(
                        root_line,
                        "SVG_VIEWBOX_WIDTH",
                        f"viewBox width {actual:.3f} px does not match "
                        f"{width_mm:.1f} mm ({expected:.3f} px)",
                    )

    for match in SVG_FORBIDDEN_TAG_RE.finditer(stripped):
        tag = match.group(1)
        add(
            _line_at(stripped, match.start()),
            "SVG_FORBIDDEN_TAG",
            f"forbidden SVG tag: {tag}",
        )

    for match in SVG_SHADOW_ATTR_RE.finditer(stripped):
        add(
            _line_at(stripped, match.start()),
            "SHADOW",
            "SVG filter attributes are forbidden (no shadows)",
        )

    allowed_colors = _allowed_svg_colors(style)
    for match in SVG_COLOR_ATTR_RE.finditer(stripped):
        value = match.group(1).strip()
        lowered = value.lower()
        line = _line_at(stripped, match.start())
        if lowered.startswith("#"):
            if lowered not in allowed_colors:
                add(
                    line,
                    "RAW_COLOR",
                    f"color {value} is not in the shared palette",
                )
        elif "rgb(" in lowered or "rgba(" in lowered:
            add(
                line,
                "RAW_COLOR",
                f"raw color function is not allowed: {value}",
            )
        elif re.fullmatch(r"[A-Za-z]+", value):
            if lowered not in {"none", "currentcolor", "transparent", "white"}:
                add(
                    line,
                    "RAW_COLOR",
                    f"named color {value} is not in the shared palette",
                )

    allowed_fonts = _allowed_svg_fonts(style)
    for match in SVG_FONT_ATTR_RE.finditer(stripped):
        value = match.group(1)
        line = _line_at(stripped, match.start())
        tokens = [
            token.strip().strip("\"'")
            for token in value.split(",")
            if token.strip()
        ]
        for token in tokens:
            if _is_monospace_font(token):
                add(
                    line,
                    "MONOSPACE_FONT",
                    f"monospace font is forbidden: {token}",
                )
                continue
            if _normalize_name(token) not in allowed_fonts:
                add(
                    line,
                    "FONT_OVERRIDE",
                    f"font '{token}' is not an allowed publication font",
                )
    return errors


def _normalize_pdf_font(name: str) -> str:
    stripped = re.sub(r"^[A-Z]{6}\+", "", name)
    return re.sub(r"[^a-z0-9]+", "", stripped.lower())


def _allowed_pdf_fonts(style: dict[str, Any]) -> set[str]:
    profiles = style.get("typography", {}).get("profiles", {})
    allowed: set[str] = set()
    for candidates in profiles.values():
        for candidate in candidates:
            allowed.add(_normalize_pdf_font(str(candidate)))
    return allowed


def _is_separator_line(line: str) -> bool:
    return "-" in line and re.fullmatch(r"[-\s]+", line) is not None


def run_pdf_checks(
    pdf_path: Path,
    width_mm: float | None,
    style: dict[str, Any],
    which: Callable[[str], str | None] | None = None,
    runner: Callable[..., Any] | None = None,
) -> list[dict[str, Any]]:
    """Run pdfinfo, pdffonts, and pdfimages checks on an exported PDF."""
    which_fn = which if which is not None else shutil.which
    run_fn = runner if runner is not None else subprocess.run
    errors: list[dict[str, Any]] = []
    if not pdf_path.is_file():
        return [
            {
                "line": 0,
                "rule": "PDF_MISSING",
                "message": f"PDF file not found: {pdf_path}",
            }
        ]
    tools: dict[str, str] = {}
    for tool in ("pdfinfo", "pdffonts", "pdfimages"):
        found = which_fn(tool)
        if not found:
            errors.append(
                {
                    "line": 0,
                    "rule": "PDF_TOOL_MISSING",
                    "message": f"required PDF tool not found on PATH: {tool}",
                }
            )
        else:
            tools[tool] = found
    if errors:
        return errors

    outputs: dict[str, str] = {}
    for tool in ("pdfinfo", "pdffonts", "pdfimages"):
        argv = [tools[tool]]
        if tool == "pdfimages":
            argv.append("-list")
        argv.append(str(pdf_path))
        try:
            proc = run_fn(
                argv,
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            errors.append(
                {
                    "line": 0,
                    "rule": "PDF_TOOL_FAILED",
                    "message": f"{tool} failed to run: {exc}",
                }
            )
            continue
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            errors.append(
                {
                    "line": 0,
                    "rule": "PDF_TOOL_FAILED",
                    "message": f"{tool} exited {proc.returncode}: {detail}",
                }
            )
            continue
        outputs[tool] = proc.stdout or ""
    if any(error["rule"] == "PDF_TOOL_FAILED" for error in errors):
        return errors

    if width_mm is not None:
        match = re.search(
            r"Page size:\s*([0-9.]+)\s*x\s*([0-9.]+)\s*pts",
            outputs.get("pdfinfo", ""),
        )
        if not match:
            errors.append(
                {
                    "line": 0,
                    "rule": "PDF_PAGE_WIDTH",
                    "message": "could not parse Page size from pdfinfo output",
                }
            )
        else:
            actual_pt = float(match.group(1))
            expected_pt = width_mm * 72.0 / 25.4
            if abs(actual_pt - expected_pt) > 0.5:
                errors.append(
                    {
                        "line": 0,
                        "rule": "PDF_PAGE_WIDTH",
                        "message": (
                            f"PDF page width {actual_pt:.3f} pt does not match "
                            f"{width_mm:.1f} mm ({expected_pt:.3f} pt)"
                        ),
                    }
                )

    allowed_fonts = _allowed_pdf_fonts(style)
    in_rows = False
    for line in outputs.get("pdffonts", "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if _is_separator_line(stripped):
            in_rows = True
            continue
        if not in_rows:
            continue
        name = stripped.split()[0]
        normalized = _normalize_pdf_font(name)
        allowed = any(
            normalized == candidate or normalized.startswith(candidate)
            for candidate in allowed_fonts
        )
        if not allowed:
            errors.append(
                {
                    "line": 0,
                    "rule": "PDF_FONT_NOT_ALLOWED",
                    "message": f"PDF embeds non-publication font: {name}",
                }
            )

    image_rows: list[str] = []
    in_rows = False
    for line in outputs.get("pdfimages", "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if _is_separator_line(stripped):
            in_rows = True
            continue
        if not in_rows:
            continue
        image_rows.append(stripped)
    if image_rows:
        errors.append(
            {
                "line": 0,
                "rule": "PDF_RASTER_IMAGE",
                "message": (
                    f"PDF embeds {len(image_rows)} raster image row(s), "
                    f"first: {image_rows[0]}"
                ),
            }
        )
    return errors


def _find_tex_header(lines: list[str]) -> tuple[str | None, int]:
    for lineno, line in enumerate(lines, start=1):
        match = TEX_HEADER_RE.search(line)
        if match:
            return match.group(1).strip(), lineno
    return None, 1


def _find_svg_header(source: str) -> tuple[str | None, int]:
    match = SVG_HEADER_RE.search(source)
    if not match:
        return None, 1
    line = _line_at(source, match.start())
    return match.group(1).strip(), line


def lint_target(
    target: Path,
    style: dict[str, Any],
    pdf_path: Path | None = None,
    which: Callable[[str], str | None] | None = None,
    runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Lint one TeX or SVG schematic and return a structured report."""
    label = str(target)
    try:
        source = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {
            "target": label,
            "errors": [
                {
                    "path": label,
                    "line": 0,
                    "rule": "READ_ERROR",
                    "message": str(exc),
                }
            ],
            "waivers": [],
        }
    suffix = target.suffix.lower()
    if suffix not in {".tex", ".svg"}:
        return {
            "target": label,
            "errors": [
                {
                    "path": label,
                    "line": 1,
                    "rule": "UNSUPPORTED_TARGET",
                    "message": "target must be a .tex or .svg file",
                }
            ],
            "waivers": [],
        }

    lines = source.splitlines()
    if suffix == ".tex":
        raw_header, header_line = _find_tex_header(lines)
        waivers, malformed = scan_tex_waivers(lines)
    else:
        raw_header, header_line = _find_svg_header(source)
        waivers, malformed = scan_svg_waivers(lines)

    errors: list[dict[str, Any]] = list(malformed)
    seen: set[tuple[int, str, str]] = set()

    def add(line: int, rule: str, message: str) -> None:
        key = (line, rule, message)
        if key not in seen:
            seen.add(key)
            errors.append({"line": line, "rule": rule, "message": message})

    fields: dict[str, str] = {}
    if raw_header is None:
        add(header_line, "MISSING_HEADER", "missing afr-schematic header comment")
    else:
        parsed, parse_error = parse_header(raw_header)
        fields = parsed
        if parse_error:
            add(header_line, "MALFORMED_HEADER", parse_error)
        else:
            problems = validate_header(fields, style)
            if problems:
                add(header_line, "MALFORMED_HEADER", ". ".join(problems))

    presets = style.get("journal_presets", {})
    width_token = fields.get("width")
    preset = fields.get("preset")
    width_mm: float | None = None
    if width_token in WIDTH_TOKENS and preset in presets:
        width_mm = preset_width_mm(preset, width_token, style)

    if suffix == ".tex":
        errors.extend(_check_tex_style(source))
    else:
        errors.extend(_check_svg_style(source, style, width_mm))

    if pdf_path is not None:
        errors.extend(run_pdf_checks(pdf_path, width_mm, style, which, runner))

    waived = {str(waiver["rule"]) for waiver in waivers}
    filtered = [
        error
        for error in errors
        if error["rule"] in NON_WAIVABLE or error["rule"] not in waived
    ]
    filtered.sort(key=lambda item: (item["line"], item["rule"], item["message"]))
    ordered_waivers = sorted(
        waivers,
        key=lambda item: (item["line"], item["rule"], item["reason"]),
    )
    error_items = [{"path": label, **item} for item in filtered]
    waiver_items = [{"path": label, **item} for item in ordered_waivers]
    return {
        "target": label,
        "errors": error_items,
        "waivers": waiver_items,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Lint a TeX or SVG schematic against the shared style."
    )
    parser.add_argument("target", help="Schematic .tex or .svg file")
    parser.add_argument(
        "--pdf",
        default=None,
        help="Optional exported PDF to inspect with poppler tools",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    ns = parser.parse_args(argv)
    style = load_style()
    pdf_path = Path(ns.pdf) if ns.pdf else None
    result = lint_target(Path(ns.target), style, pdf_path)
    errors = result["errors"]
    waivers = result["waivers"]
    report = {
        "ok": not errors,
        "target": result["target"],
        "errors": errors,
        "waivers": waivers,
        "error_count": len(errors),
        "waiver_count": len(waivers),
    }
    if ns.json:
        print(json.dumps(report, indent=2))
    else:
        for error in errors:
            print(
                f"{error['path']}:{error['line']}: "
                f"{error['rule']}: {error['message']}"
            )
        for waiver in waivers:
            print(
                f"{waiver['path']}:{waiver['line']}: "
                f"WAIVER {waiver['rule']}: {waiver['reason']}"
            )
        if report["ok"]:
            print(
                f"OK: {report['target']} clean, "
                f"{len(waivers)} waiver(s)"
            )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
