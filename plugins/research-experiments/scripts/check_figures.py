#!/usr/bin/env python3
"""Check LaTeX \\includegraphics targets for missing files, staleness, and ledger drift."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Optional

IMAGE_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg")
INTERPRETER_RE = re.compile(
    r"^(?:python(?:\d+(?:\.\d+)*)?|pypy\d*|sh|bash|zsh|dash|julia|rscript)$"
)
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
GRAPHICS_PATH_RE = re.compile(r"\\graphicspath\s*\{((?:\s*\{[^{}]*\})+)\s*\}")
INCLUDE_MACRO_RE = re.compile(r"\\(?:input|include)\s*\{([^}]+)\}|\\input\s+([^\s%{}]+)")
INCLUDE_GRAPHICS_CMD_RE = re.compile(r"\\includegraphics(?:\s*\*)?(?![A-Za-z])")
PY_ARG_FLAGS = frozenset({"-W", "-X", "-Q", "--check-hash-based-pycs"})
SH_ARG_FLAGS = frozenset({"-o", "+o"})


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
    return "\n".join(re.sub(r"(?<!\\)((?:\\\\)*)%.*$", r"\1", line) for line in text.splitlines())


def _consume_balanced(
    text: str,
    pos: int,
    open_ch: str,
    close_ch: str,
) -> Optional[tuple[str, int]]:
    """Read a balanced ``[...]`` or ``{...}`` group starting at ``pos``."""
    n = len(text)
    if pos >= n or text[pos] != open_ch:
        return None
    depth = 1
    brace_depth = 0
    i = pos + 1
    while i < n and depth > 0:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if open_ch == "[":
            if ch == "{":
                brace_depth += 1
            elif ch == "}" and brace_depth > 0:
                brace_depth -= 1
            elif brace_depth == 0:
                if ch == "[":
                    depth += 1
                elif ch == "]":
                    depth -= 1
        else:
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
        i += 1
    if depth != 0:
        return None
    return text[pos + 1 : i - 1], i


def extract_graphics_targets(tex_path: Path) -> tuple[list[str], list[str]]:
    """Return ``(graphicspaths, includegraphics_targets)`` from a ``.tex`` file."""
    cleaned = strip_tex_comments(tex_path.read_text(encoding="utf-8", errors="replace"))
    paths: list[str] = []
    for block in GRAPHICS_PATH_RE.findall(cleaned):
        for item in re.findall(r"\{([^{}]+)\}", block):
            paths.append(item.strip())

    targets: list[str] = []
    n = len(cleaned)
    for match in INCLUDE_GRAPHICS_CMD_RE.finditer(cleaned):
        pos = match.end()
        while pos < n:
            while pos < n and cleaned[pos].isspace():
                pos += 1
            if pos < n and cleaned[pos] == "<":
                ov = _consume_balanced(cleaned, pos, "<", ">")
                if ov is None:
                    break
                pos = ov[1]
            elif pos < n and cleaned[pos] == "[":
                opt = _consume_balanced(cleaned, pos, "[", "]")
                if opt is None:
                    break
                pos = opt[1]
            else:
                break
        arg = _consume_balanced(cleaned, pos, "{", "}")
        if arg is None:
            continue
        target = arg[0].strip()
        if not target or (target.startswith("<") and target.endswith(">")):
            continue
        targets.append(target)
    return paths, targets


def expand_tex_closure(initial_tex: list[Path], root: Path) -> list[Path]:
    """Traverse ``\\input`` and ``\\include`` closure starting from ``initial_tex``."""
    queue: list[Path] = []
    seen: set[Path] = set()
    ordered: list[Path] = []

    for p in initial_tex:
        abs_p = (p if p.is_absolute() else (root / p)).resolve()
        if abs_p.is_file() and abs_p not in seen:
            seen.add(abs_p)
            queue.append(abs_p)

    idx = 0
    while idx < len(queue):
        cur = queue[idx]
        idx += 1
        ordered.append(cur)
        cleaned = strip_tex_comments(cur.read_text(encoding="utf-8", errors="replace"))
        for g1, g2 in INCLUDE_MACRO_RE.findall(cleaned):
            raw_ref = (g1 or g2).strip()
            if not raw_ref:
                continue
            for base_dir in (cur.parent, root):
                cand = Path(raw_ref)
                base_cand = cand if cand.is_absolute() else (base_dir / cand)
                resolved: Optional[Path] = None
                for trial in (base_cand, Path(f"{base_cand}.tex")):
                    if trial.is_file():
                        resolved = trial.resolve()
                        break
                if resolved is not None and resolved not in seen:
                    seen.add(resolved)
                    queue.append(resolved)
                    break
    return ordered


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


def load_successful_runs(
    ledger_path: Path, project_dir: Path
) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    """Return latest successful ledger ``(run, output)`` keyed by lexical and resolved paths."""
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
        run_cwd_raw = run.get("cwd")
        run_cwd = (
            Path(run_cwd_raw)
            if isinstance(run_cwd_raw, str) and run_cwd_raw.strip()
            else project_dir
        )
        for out in run.get("outputs") or []:
            if not isinstance(out, dict) or not isinstance(out.get("path"), str):
                continue
            raw_out = out["path"]
            latest[raw_out] = (run, out)
            cand = Path(raw_out) if Path(raw_out).is_absolute() else (run_cwd / raw_out)
            if cand.exists():
                latest[normalize_rel(cand, project_dir)] = (run, out)
            try:
                lex_rel = Path(os.path.abspath(cand)).relative_to(Path(os.path.abspath(project_dir))).as_posix()
                latest[lex_rel] = (run, out)
            except ValueError:
                pass
    return latest


def _script_from_command(cmd: list[Any], project_dir: Path) -> Optional[Path]:
    tokens = [tok for tok in cmd if isinstance(tok, str) and tok]
    base_dir = project_dir
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if ENV_ASSIGN_RE.match(tok):
            idx += 1
            continue
        if Path(tok).name.lower() == "env":
            idx += 1
            while idx < len(tokens) and tokens[idx].startswith("-"):
                flag = tokens[idx]
                idx += 1
                if flag in {"-C", "--chdir"} and idx < len(tokens):
                    d = Path(tokens[idx])
                    base_dir = d if d.is_absolute() else (base_dir / d)
                    idx += 1
                elif flag.startswith("--chdir="):
                    d = Path(flag.split("=", 1)[1])
                    base_dir = d if d.is_absolute() else (base_dir / d)
                elif flag.startswith("-C") and len(flag) > 2:
                    d = Path(flag[2:])
                    base_dir = d if d.is_absolute() else (base_dir / d)
                elif flag in {"-u", "--unset"} and idx < len(tokens):
                    idx += 1
            continue
        break

    if idx >= len(tokens):
        return None
    head = tokens[idx]
    exe_name = Path(head).name.lower()
    if INTERPRETER_RE.match(exe_name):
        is_shell = exe_name in {"sh", "bash", "zsh", "dash"}
        idx += 1
        while idx < len(tokens):
            tok = tokens[idx]
            if tok == "-c" or (tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]):
                return None
            if not is_shell and tok == "-m" and idx + 1 < len(tokens):
                mod_rel = tokens[idx + 1].replace(".", "/")
                for suffix in (f"{mod_rel}.py", f"{mod_rel}/__main__.py"):
                    mod_path = base_dir / suffix
                    if mod_path.is_file():
                        return mod_path.resolve()
                return None
            if (not is_shell and tok in PY_ARG_FLAGS) or (is_shell and tok in SH_ARG_FLAGS):
                idx += 2
                continue
            if tok.startswith("-") or (is_shell and tok.startswith("+")):
                idx += 1
                continue
            cand = Path(tok) if Path(tok).is_absolute() else (base_dir / tok)
            return cand.resolve() if cand.is_file() else None
        return None

    cand = Path(head) if Path(head).is_absolute() else (base_dir / head)
    return cand.resolve() if cand.is_file() else None


def check_figures(
    project_dir: Path,
    tex_files: list[Path] | None = None,
    map_path: Path | None = None,
    ledger_path: Path | None = None,
) -> dict[str, Any]:
    """Audit all referenced figures for existence, staleness, and ledger SHA match."""
    root = project_dir.resolve()
    if not root.is_dir():
        return {
            "project_dir": str(root),
            "ok": False,
            "counts": {"PASS": 0, "WARN": 0, "FAIL": 1},
            "figures": [
                {
                    "figure": str(root),
                    "tex": "",
                    "status": "FAIL",
                    "reason": "MISSING_PROJECT_DIR",
                    "detail": f"project directory does not exist: {root}",
                }
            ],
        }
    results: list[dict[str, Any]] = []
    for raw_t in tex_files or []:
        t_cand = raw_t if raw_t.is_absolute() else (root / raw_t)
        if not t_cand.is_file():
            results.append(
                {
                    "figure": str(raw_t),
                    "tex": str(raw_t),
                    "status": "FAIL",
                    "reason": "MISSING_TEX_FILE",
                    "detail": f"explicitly requested TeX file not found: {raw_t}",
                }
            )

    seed_tex = sorted(tex_files) if tex_files else sorted(root.glob("*.tex"))
    scans = expand_tex_closure(seed_tex, root)
    fig_map = load_figure_map(map_path or (root / ".agents" / "figure-map.tsv"), root)
    ledger_runs = load_successful_runs(ledger_path or (root / "runs" / "ledger.jsonl"), root)

    parsed_docs: list[tuple[Path, str, list[str]]] = []
    global_gpaths: list[str] = []
    for tex_abs in scans:
        gpaths, targets = extract_graphics_targets(tex_abs)
        for gp in gpaths:
            if gp not in global_gpaths:
                global_gpaths.append(gp)
        parsed_docs.append((tex_abs, normalize_rel(tex_abs, root), targets))

    seen: set[str] = set()

    for tex_abs, tex_rel, targets in parsed_docs:
        for raw_target in targets:
            resolved = resolve_figure_file(raw_target, tex_abs.parent, root, global_gpaths)
            key = normalize_rel(resolved, root) if resolved else raw_target
            if key in seen:
                continue
            seen.add(key)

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

            # Never mask ledger SHA mismatches behind .agents/figure-map.tsv.
            if fig_rel in ledger_runs:
                _, out_meta = ledger_runs[fig_rel]
                recorded_sha = out_meta.get("sha256")
                if recorded_sha and sha256_file(resolved) != recorded_sha:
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

            detail_parts: list[str] = []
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
                    continue
                if gen_path.stat().st_mtime > fig_mtime:
                    results.append(
                        {
                            "figure": fig_rel,
                            "tex": tex_rel,
                            "status": "FAIL",
                            "reason": "STALE",
                            "detail": f"{fig_rel} is older than generator {gen_raw}",
                        }
                    )
                    continue
                detail_parts.append(f"newer than mapped generator {gen_raw}")

            if fig_rel in ledger_runs:
                run, _ = ledger_runs[fig_rel]
                run_cwd_raw = run.get("cwd")
                run_base = (
                    Path(run_cwd_raw)
                    if isinstance(run_cwd_raw, str) and run_cwd_raw.strip() and Path(run_cwd_raw).is_dir()
                    else root
                )
                script = _script_from_command(run.get("command") or [], run_base)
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
                detail_parts.append(f"matches ledger commit {run.get('git_commit') or 'no-git'}")

            if detail_parts:
                results.append(
                    {
                        "figure": fig_rel,
                        "tex": tex_rel,
                        "status": "PASS",
                        "reason": "OK",
                        "detail": "; ".join(detail_parts),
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
