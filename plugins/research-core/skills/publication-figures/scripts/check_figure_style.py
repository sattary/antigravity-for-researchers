#!/usr/bin/env python3
"""Static AST linter for publication figure scripts.

The linter parses target files with ``ast`` and never imports or executes
them. It checks layout, palette, typography, export, and series styling
against the shared publication style JSON.
"""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re
import sys
from typing import Any

STYLE_PATH = (
    Path(__file__).resolve().parents[3]
    / "assets"
    / "publication-style"
    / "afr-style.json"
)
WAIVER_RE = re.compile(
    r"#\s*afr-style-waiver:\s*([A-Z][A-Z0-9_]*)\s*-\s*(.+?)\s*$"
)
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{3,8}$")
LAYOUT_RE = re.compile(r"^\d+(?:x\d+|\+\d+)$")
SERIES_CALLS = {
    "plot",
    "scatter",
    "bar",
    "barh",
    "errorbar",
    "step",
    "fill_between",
    "hist",
}
STYLE_KEYWORDS = {"linestyle", "ls", "marker", "hatch"}
COLOR_KEYWORDS = {
    "color",
    "facecolor",
    "edgecolor",
    "c",
    "markerfacecolor",
    "markeredgecolor",
}
DUAL_AXIS_CALLS = {
    "twinx",
    "twiny",
    "secondary_xaxis",
    "secondary_yaxis",
}
REQUIRED_HELPERS = ("style_context", "new_figure", "save_figure")
NON_WAIVABLE = {"SYNTAX", "READ_ERROR", "MALFORMED_WAIVER"}


def load_style(path: Path | None = None) -> dict[str, Any]:
    """Load the shared publication style JSON."""
    target = Path(path) if path is not None else STYLE_PATH
    with target.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"style file is not a JSON object: {target}")
    return data


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted_name(node.value)
        if prefix:
            return f"{prefix}.{node.attr}"
        return node.attr
    return ""


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _constant_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _is_int(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int)
        and not isinstance(node.value, bool)
    )


def _is_number(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    )


def scan_waivers(source: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Collect valid waiver directives and malformed waiver errors."""
    waivers: list[dict[str, Any]] = []
    malformed: list[dict[str, Any]] = []
    for lineno, line in enumerate(source.splitlines(), start=1):
        if "afr-style-waiver" not in line:
            continue
        match = WAIVER_RE.search(line)
        if not match or not match.group(2).strip():
            malformed.append(
                {
                    "line": lineno,
                    "rule": "MALFORMED_WAIVER",
                    "message": (
                        "malformed waiver. Use: "
                        "# afr-style-waiver: RULE - reason"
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


def _extract_figure_spec(
    tree: ast.Module,
) -> tuple[bool, bool, dict[str, Any], int]:
    found = False
    is_dict = False
    values: dict[str, Any] = {}
    assign_line = 1
    for node in tree.body:
        value: ast.AST | None = None
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "FIGURE_SPEC":
                    value = node.value
                    break
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "FIGURE_SPEC":
                value = node.value
        if value is None:
            continue
        found = True
        assign_line = getattr(node, "lineno", 1)
        if not isinstance(value, ast.Dict):
            is_dict = False
            continue
        is_dict = True
        values = {}
        for key_node, val_node in zip(value.keys, value.values):
            if key_node is None:
                continue
            key = _constant_str(key_node)
            if key is None:
                continue
            try:
                values[key] = ast.literal_eval(val_node)
            except (ValueError, TypeError, SyntaxError):
                values[key] = None
    return found, is_dict, values, assign_line


def _assignment_targets(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, ast.Assign):
        return list(node.targets)
    if isinstance(node, (ast.AnnAssign, ast.AugAssign)):
        return [node.target]
    return []


def _contains_series_style(node: ast.AST, series_vars: set[str]) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Call) and _call_name(child.func) == "series_style":
            return True
        if isinstance(child, ast.Name) and child.id in series_vars:
            return True
    return False


def _call_is_styled(call: ast.Call, series_vars: set[str]) -> bool:
    for keyword in call.keywords:
        if keyword.arg in STYLE_KEYWORDS:
            return True
        if keyword.arg is None and _contains_series_style(
            keyword.value,
            series_vars,
        ):
            return True
    return False


def _format_layout_choice(allowed: list[str]) -> str:
    return ", ".join(str(item) for item in allowed)


def lint_source(source: str, style: dict[str, Any]) -> dict[str, Any]:
    """Lint one source string and return errors and waivers."""
    waivers, malformed = scan_waivers(source)
    errors: list[dict[str, Any]] = list(malformed)
    seen: set[tuple[int, str, str]] = set()

    def add(line: int, rule: str, message: str) -> None:
        key = (line, rule, message)
        if key in seen:
            return
        seen.add(key)
        errors.append({"line": line, "rule": rule, "message": message})

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        add(exc.lineno or 1, "SYNTAX", f"syntax error: {exc.msg}")
        return _finish(errors, waivers)

    banned = {
        str(item).lower()
        for item in style.get("colormaps", {}).get("banned", [])
    }
    allowed_layouts = [
        str(item) for item in style.get("layout", {}).get("allowed", [])
    ]
    found_spec, spec_is_dict, spec_values, spec_line = _extract_figure_spec(tree)
    if not found_spec or not spec_is_dict:
        message = (
            "define FIGURE_SPEC as a dict literal at module top level"
            if not found_spec
            else "FIGURE_SPEC must be a dict literal"
        )
        add(spec_line if found_spec else 1, "MISSING_FIGURE_SPEC", message)
    dual_declared = bool(spec_values.get("dual_axes"))

    calls: list[ast.Call] = []
    constants: list[ast.Constant] = []
    assignments: list[ast.AST] = []
    imported_helper = False
    called_helpers: set[str] = set()
    series_style_vars: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if "figure_style" in alias.name:
                    imported_helper = True
        elif isinstance(node, ast.ImportFrom):
            if node.module and "figure_style" in node.module:
                imported_helper = True
        elif isinstance(node, ast.Call):
            calls.append(node)
            name = _call_name(node.func)
            if name in REQUIRED_HELPERS:
                called_helpers.add(name)
        elif isinstance(node, ast.Constant):
            constants.append(node)
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            assignments.append(node)
            if isinstance(node, ast.Assign):
                if (
                    isinstance(node.value, ast.Call)
                    and _call_name(node.value.func) == "series_style"
                ):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            series_style_vars.add(target.id)
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and isinstance(node.value, ast.Call)
                and _call_name(node.value.func) == "series_style"
            ):
                series_style_vars.add(node.target.id)

    missing_helpers = [
        helper for helper in REQUIRED_HELPERS if helper not in called_helpers
    ]
    if not imported_helper or missing_helpers:
        parts = []
        if not imported_helper:
            parts.append("missing import of figure_style")
        if missing_helpers:
            parts.append("missing calls to " + ", ".join(missing_helpers))
        add(1, "MISSING_STYLE_HELPER", ". ".join(parts))

    for node in sorted(assignments, key=lambda item: getattr(item, "lineno", 0)):
        for target in _assignment_targets(node):
            if isinstance(target, ast.Subscript):
                container = _dotted_name(target.value)
                if container.endswith("rcParams"):
                    add(
                        getattr(node, "lineno", 1),
                        "RC_PARAMS_MUTATION",
                        "mutating rcParams directly bypasses style_context",
                    )

    for node in sorted(constants, key=lambda item: getattr(item, "lineno", 0)):
        value = node.value
        if not isinstance(value, str):
            continue
        line = getattr(node, "lineno", 1)
        if ".mplstyle" in value.lower():
            add(
                line,
                "STYLE_LITERAL",
                "do not reference .mplstyle paths directly. Use figure_style",
            )
        if HEX_RE.match(value):
            add(
                line,
                "COLOR_LITERAL",
                f"hard-coded color literal '{value}'. Use series_style or palette",
            )
        if LAYOUT_RE.match(value) and value not in allowed_layouts:
            options = _format_layout_choice(allowed_layouts)
            add(
                line,
                "UNDECLARED_LAYOUT_1X3",
                f"layout '{value}' is not allowed (choose: {options})",
            )

    for call in sorted(calls, key=lambda item: getattr(item, "lineno", 0)):
        line = getattr(call, "lineno", 1)
        dotted = _dotted_name(call.func)
        name = _call_name(call.func)
        if dotted.endswith("rcParams.update"):
            add(
                line,
                "RC_PARAMS_MUTATION",
                "rcParams.update bypasses style_context",
            )
        if name == "rc" and dotted.startswith(("plt.", "mpl.", "matplotlib.")):
            add(
                line,
                "RC_PARAMS_MUTATION",
                "rc() mutates global rcParams. Use style_context",
            )
        if dotted.endswith(".style.use"):
            add(
                line,
                "STYLE_LITERAL",
                "style.use() bypasses figure_style.style_context",
            )
        if name == "tight_layout":
            add(
                line,
                "TIGHT_LAYOUT",
                "tight_layout is forbidden. Use layout='constrained'",
            )
        if name == "set_layout_engine":
            engine = None
            if call.args:
                engine = _constant_str(call.args[0])
            for keyword in call.keywords:
                if keyword.arg == "layout":
                    engine = _constant_str(keyword.value)
            if engine in {"tight", "compressed"}:
                add(
                    line,
                    "TIGHT_LAYOUT",
                    "tight layout engines are forbidden. Use constrained layout",
                )
        if name == "set_size_inches":
            add(
                line,
                "FIG_SIZE_LITERAL",
                "set_size_inches bypasses the fixed page box",
            )
        if dotted.endswith(".savefig") or name == "savefig":
            add(
                line,
                "RAW_SAVEFIG",
                "use figure_style.save_figure instead of raw savefig",
            )
        if name == "show":
            add(
                line,
                "PLT_SHOW",
                "do not call show() in reproducible figure scripts",
            )
        if name in DUAL_AXIS_CALLS and not dual_declared:
            add(
                line,
                "UNDECLARED_DUAL_AXIS",
                "dual axes require FIGURE_SPEC['dual_axes'] = True",
            )
        if name == "set_cmap" and call.args:
            cmap = _constant_str(call.args[0])
            if cmap and cmap.lower() in banned:
                add(
                    line,
                    "BANNED_COLORMAP",
                    f"colormap '{cmap}' is banned. Use sequential or diverging",
                )
        if name in {"subplots", "add_gridspec"}:
            rows = None
            cols = None
            if (
                len(call.args) >= 2
                and _is_int(call.args[0])
                and _is_int(call.args[1])
            ):
                rows = int(call.args[0].value)
                cols = int(call.args[1].value)
            for keyword in call.keywords:
                if keyword.arg == "nrows" and _is_int(keyword.value):
                    rows = int(keyword.value.value)
                if keyword.arg == "ncols" and _is_int(keyword.value):
                    cols = int(keyword.value.value)
            if rows is not None and cols is not None:
                token = f"{rows}x{cols}"
                if token not in allowed_layouts:
                    options = _format_layout_choice(allowed_layouts)
                    add(
                        line,
                        "UNDECLARED_LAYOUT_1X3",
                        f"grid {token} is not allowed (choose: {options})",
                    )
        for keyword in call.keywords:
            kw_name = keyword.arg
            if kw_name == "figsize":
                add(
                    line,
                    "FIG_SIZE_LITERAL",
                    "pass width and height to new_figure, not figsize",
                )
            elif kw_name == "bbox_inches":
                add(
                    line,
                    "BBOX_INCHES",
                    "bbox_inches is forbidden. Keep the fixed page box",
                )
            elif kw_name == "layout":
                value = _constant_str(keyword.value)
                if value in {"tight", "compressed"}:
                    add(
                        line,
                        "TIGHT_LAYOUT",
                        "tight layout is forbidden. Use constrained layout",
                    )
            elif kw_name == "cmap":
                value = _constant_str(keyword.value)
                if value and value.lower() in banned:
                    add(
                        line,
                        "BANNED_COLORMAP",
                        f"colormap '{value}' is banned. Use sequential or diverging",
                    )
            elif kw_name in COLOR_KEYWORDS:
                value_node = keyword.value
                if isinstance(value_node, ast.Constant) and isinstance(
                    value_node.value,
                    str,
                ):
                    add(
                        line,
                        "COLOR_LITERAL",
                        "hard-coded plot color. Use series_style or palette",
                    )
                elif isinstance(value_node, (ast.Tuple, ast.List)):
                    elements = value_node.elts
                    if elements and all(_is_number(item) for item in elements):
                        add(
                            line,
                            "COLOR_LITERAL",
                            "hard-coded numeric RGB color. Use series_style",
                        )

    series_calls = [
        call
        for call in sorted(calls, key=lambda item: getattr(item, "lineno", 0))
        if _call_name(call.func) in SERIES_CALLS
    ]
    require_style = len(series_calls) >= 2
    if len(series_calls) == 1:
        call = series_calls[0]
        non_string = 0
        for arg in call.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                continue
            non_string += 1
        if non_string >= 4:
            require_style = True
    if require_style:
        for call in series_calls:
            if not _call_is_styled(call, series_style_vars):
                add(
                    getattr(call, "lineno", 1),
                    "MULTI_SERIES_STYLE",
                    "multi-series plot call needs linestyle/ls/marker/hatch "
                    "or **series_style(...)",
                )

    return _finish(errors, waivers)


def _finish(
    errors: list[dict[str, Any]],
    waivers: list[dict[str, Any]],
) -> dict[str, Any]:
    waived = {str(waiver["rule"]) for waiver in waivers}
    kept = [
        error
        for error in errors
        if error["rule"] in NON_WAIVABLE or error["rule"] not in waived
    ]
    kept.sort(key=lambda item: (item["line"], item["rule"], item["message"]))
    ordered_waivers = sorted(
        waivers,
        key=lambda item: (item["line"], item["rule"], item["reason"]),
    )
    return {"errors": kept, "waivers": ordered_waivers}


def lint_file(path: Path, style: dict[str, Any]) -> dict[str, Any]:
    """Lint one file, returning a structured report with path fields."""
    label = str(path)
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {
            "path": label,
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
    result = lint_source(source, style)
    errors = [{"path": label, **item} for item in result["errors"]]
    waivers = [{"path": label, **item} for item in result["waivers"]]
    return {"path": label, "errors": errors, "waivers": waivers}


def collect_targets(raw_paths: list[str]) -> list[Path]:
    targets: list[Path] = []
    for raw in raw_paths:
        path = Path(raw)
        if path.is_dir():
            candidates = sorted(path.rglob("*.py"))
            for candidate in candidates:
                if "__pycache__" not in candidate.parts:
                    targets.append(candidate)
        else:
            targets.append(path)
    return targets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Lint Matplotlib figure scripts against the shared style."
    )
    parser.add_argument(
        "paths",
        nargs="+",
        help="Python files or directories to lint",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    ns = parser.parse_args(argv)
    style = load_style()
    results = [lint_file(path, style) for path in collect_targets(ns.paths)]
    errors: list[dict[str, Any]] = []
    waivers: list[dict[str, Any]] = []
    for result in results:
        errors.extend(result["errors"])
        waivers.extend(result["waivers"])
    errors.sort(key=lambda item: (item["path"], item["line"], item["rule"]))
    waivers.sort(key=lambda item: (item["path"], item["line"], item["rule"]))
    report = {
        "ok": not errors,
        "files": [result["path"] for result in results],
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
                f"OK: {len(results)} file(s) clean, "
                f"{len(waivers)} waiver(s)"
            )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
