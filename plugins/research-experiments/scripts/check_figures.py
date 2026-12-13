#!/usr/bin/env python3
"""Check LaTeX \\includegraphics targets for missing files, staleness, and ledger drift."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Optional

IMAGE_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg")
INTERPRETERS = frozenset({"python", "python3", "sh", "bash", "julia", "rscript"})
GRAPHICS_PATH_RE = re.compile(r"\\graphicspath\s*\{((?:\s*\{[^{}]*\})+)\s*\}")
INCLUDE_GRAPHICS_RE = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def strip_tex_comments(text: str) -> str:
    return "\n".join(re.sub(r"(?<!\\)%.*$", "", line) for line in text.splitlines())


def extract_graphics_targets(tex_path: Path) -> tuple[list[str], list[str]]:
    """Return ``(graphicspaths, includegraphics_targets)`` from a ``.tex`` file."""
    cleaned = strip_tex_comments(tex_path.read_text(encoding="utf-8", errors="replace"))
    paths: list[str] = []
    for block in GRAPHICS_PATH_RE.findall(cleaned):
        for item in re.findall(r"\{([^{}]+)\}", block):
            paths.append(item.strip())

    targets: list[str] = []
    for raw in INCLUDE_GRAPHICS_RE.findall(cleaned):
        target = raw.strip()
        if not target or (target.startswith("<") and target.endswith(">")):
            continue
        targets.append(target)
    return paths, targets


def resolve_figure_file(
    raw_target: str,
    tex_dir: Path,
    project_dir: Path,
    graphicspaths: list[str],
) -> Optional[Path]:
    """Resolve an ``\\includegraphics`` target on disk, trying extensions when omitted."""
    candidates: list[Path] = []
    target_path = Path(raw_target)
    if target_path.is_absolute():
        candidates.append(target_path)
    else:
        candidates.append(project_dir / target_path)
        if tex_dir != project_dir:
            candidates.append(tex_dir / target_path)
        for gp in graphicspaths:
            gp_path = Path(gp)
            base_dir = gp_path if gp_path.is_absolute() else (project_dir / gp_path)
            candidates.append(base_dir / target_path)

    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
        for ext in IMAGE_EXTS:
            with_ext = Path(f"{cand}{ext}")
            if with_ext.is_file():
                return with_ext.resolve()
    return None


def normalize_rel(path: Path, project_dir: Path) -> str:
    try:
        return path.resolve().relative_to(project_dir.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def load_figure_map(map_path: Path, project_dir: Path) -> dict[str, str]:
    """Read ``figure_path<TAB>generator_script`` from ``map_path``."""
    mapping: dict[str, str] = {}
    if not map_path.is_file():
        return mapping
    for raw in map_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) < 2:
            continue
        fig_raw, gen_raw = parts[0].strip(), parts[1].strip()
        if not fig_raw or not gen_raw:
            continue
        fig_key = normalize_rel(project_dir / fig_raw, project_dir)
        mapping[fig_key] = gen_raw
    return mapping


def load_successful_runs(ledger_path: Path) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    """Return latest successful ledger ``(run, output)`` keyed by output path."""
    latest: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    if not ledger_path.is_file():
        return latest
    for raw in ledger_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw.strip():
            continue
        try:
            run = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(run, dict) or run.get("exit_code") != 0:
            continue
        for out in run.get("outputs") or []:
            if isinstance(out, dict) and isinstance(out.get("path"), str):
                latest[out["path"]] = (run, out)
    return latest


def _script_from_command(cmd: list[Any], project_dir: Path) -> Optional[Path]:
    for tok in cmd:
        if not isinstance(tok, str) or not tok or tok.startswith("-"):
            continue
        if Path(tok).name.lower() in INTERPRETERS:
            continue
        cand = Path(tok)
        if not cand.is_absolute():
            cand = project_dir / cand
        if cand.is_file():
            return cand.resolve()
    return None


def check_figures(
    project_dir: Path,
    tex_files: list[Path] | None = None,
    map_path: Path | None = None,
    ledger_path: Path | None = None,
) -> dict[str, Any]:
    """Audit all referenced figures for existence, staleness, and ledger SHA match."""
    root = project_dir.resolve()
    scans = sorted(tex_files) if tex_files else sorted(root.glob("*.tex"))
    fig_map = load_figure_map(map_path or (root / ".agents" / "figure-map.tsv"), root)
    ledger_runs = load_successful_runs(ledger_path or (root / "runs" / "ledger.jsonl"))

    seen: dict[str, tuple[str, Path, list[str]]] = {}
    results: list[dict[str, Any]] = []

    for tex in scans:
        tex_abs = tex if tex.is_absolute() else (root / tex)
        if not tex_abs.is_file():
            continue
        gpaths, targets = extract_graphics_targets(tex_abs)
        tex_rel = normalize_rel(tex_abs, root)
        for raw_target in targets:
            resolved = resolve_figure_file(raw_target, tex_abs.parent, root, gpaths)
            key = normalize_rel(resolved, root) if resolved else raw_target
            if key in seen:
                continue
            seen[key] = (tex_rel, tex_abs, gpaths)

            if resolved is None:
                results.append(
                    {
                        "figure": raw_target,
                        "tex": tex_rel,
                        "status": "FAIL",
                        "reason": "MISSING_FILE",
                        "detail": f"referenced in {tex_rel} but not found on disk",
                    }
                )
                continue

            fig_rel = normalize_rel(resolved, root)
            fig_mtime = resolved.stat().st_mtime

            if fig_rel in fig_map:
                gen_raw = fig_map[fig_rel]
                gen_path = Path(gen_raw)
                if not gen_path.is_absolute():
                    gen_path = root / gen_path
                if not gen_path.is_file():
                    results.append(
                        {
                            "figure": fig_rel,
                            "tex": tex_rel,
                            "status": "FAIL",
                            "reason": "MISSING_GENERATOR",
                            "detail": f"mapped generator '{gen_raw}' does not exist",
                        }
                    )
                elif gen_path.stat().st_mtime > fig_mtime:
                    results.append(
                        {
                            "figure": fig_rel,
                            "tex": tex_rel,
                            "status": "FAIL",
                            "reason": "STALE",
                            "detail": f"{fig_rel} is older than generator {gen_raw}",
                        }
                    )
                else:
                    results.append(
                        {
                            "figure": fig_rel,
                            "tex": tex_rel,
                            "status": "PASS",
                            "reason": "OK",
                            "detail": f"newer than mapped generator {gen_raw}",
                        }
                    )
                continue

            if fig_rel in ledger_runs:
                run, out_meta = ledger_runs[fig_rel]
                recorded_sha = out_meta.get("sha256")
                current_sha = sha256_file(resolved)
                if recorded_sha and current_sha != recorded_sha:
                    results.append(
                        {
                            "figure": fig_rel,
                            "tex": tex_rel,
                            "status": "FAIL",
                            "reason": "HASH_MISMATCH",
                            "detail": "file modified since last successful run_logged entry",
                        }
                    )
                    continue
                script = _script_from_command(run.get("command") or [], root)
                if script is not None and script.stat().st_mtime > fig_mtime:
                    results.append(
                        {
                            "figure": fig_rel,
                            "tex": tex_rel,
                            "status": "FAIL",
                            "reason": "STALE",
                            "detail": f"{fig_rel} is older than script {normalize_rel(script, root)}",
                        }
                    )
                    continue
                results.append(
                    {
                        "figure": fig_rel,
                        "tex": tex_rel,
                        "status": "PASS",
                        "reason": "OK",
                        "detail": f"matches ledger commit {run.get('git_commit') or 'no-git'}",
                    }
                )
                continue

            results.append(
                {
                    "figure": fig_rel,
                    "tex": tex_rel,
                    "status": "WARN",
                    "reason": "UNMAPPED",
                    "detail": "not listed in .agents/figure-map.tsv or runs/ledger.jsonl",
                }
            )

    counts = {
        s: sum(1 for item in results if item["status"] == s)
        for s in ("PASS", "WARN", "FAIL")
    }
    return {
        "project_dir": str(root),
        "ok": counts["FAIL"] == 0,
        "counts": counts,
        "figures": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify LaTeX figure provenance and freshness.")
    parser.add_argument("project_dir", nargs="?", default=".", help="Workspace directory")
    parser.add_argument("--tex", action="append", default=[], help="Specific .tex file(s) to scan")
    parser.add_argument("--map", help="Figure map TSV path (default: .agents/figure-map.tsv)")
    parser.add_argument("--ledger", help="Run ledger JSONL path (default: runs/ledger.jsonl)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    ns = parser.parse_args(argv)

    root = Path(ns.project_dir).resolve()
    tex_files = [Path(t) for t in ns.tex] if ns.tex else None
    map_path = Path(ns.map) if ns.map else None
    ledger_path = Path(ns.ledger) if ns.ledger else None
    report = check_figures(root, tex_files=tex_files, map_path=map_path, ledger_path=ledger_path)

    if ns.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"=== check_figures: {report['project_dir']} ===")
        if not report["figures"]:
            print("  no \\includegraphics references found")
        for item in report["figures"]:
            print(
                f"  {item['status']:4s}  {item['reason']:<18s}  {item['figure']}  ({item['detail']})"
            )
        c = report["counts"]
        print(f"RESULT: {c['PASS']} PASS, {c['WARN']} WARN, {c['FAIL']} FAIL")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
