#!/usr/bin/env python3
"""Check LaTeX \\includegraphics targets for missing files, staleness, and ledger drift."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
from typing import Any, Optional

IMAGE_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg")
EXCLUDED_TEX_DIRS = frozenset({".git", "Overleaf", "build", "tmp", ".venv", "node_modules"})
INTERPRETER_RE = re.compile(
    r"^(?:python(?:\d+(?:\.\d+)*)?|pypy\d*|sh|bash|zsh|dash|julia|rscript)$"
)
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
GRAPHICS_PATH_RE = re.compile(r"\\graphicspath\s*\{((?:\s*\{[^{}]*\})+)\s*\}")
INCLUDE_MACRO_RE = re.compile(r"\\(input|include|subfile)\s*\{([^}]+)\}|\\input\s+([^\s%{}]+)")
IMPORT_MACRO_RE = re.compile(r"\\(import|subimport)\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
INCLUDEONLY_RE = re.compile(r"\\includeonly\s*\{([^}]*)\}")
INCLUDE_GRAPHICS_CMD_RE = re.compile(r"\\(?:includegraphics|includesvg)(?:\s*\*)?(?![A-Za-z])")
MACRO_RE = re.compile(r"\\[A-Za-z@]+|#[0-9]")
PY_ARG_FLAGS = frozenset({"-W", "-X", "-Q", "--check-hash-based-pycs"})
SH_ARG_FLAGS = frozenset({"-o", "+o"})
DEFAULT_MAX_HASH_BYTES = 104857600

SRUN_VALUE_FLAGS = frozenset(
    {
        "-n", "--ntasks", "-c", "--cpus-per-task", "-p", "--partition", "-t", "--time",
        "-J", "--job-name", "-o", "--output", "-e", "--error", "--mem", "--gres",
        "--account", "--qos", "-N", "--nodes", "--chdir", "-D", "-A", "-w", "--nodelist",
        "--exclude", "--gpus", "--gpus-per-task", "--constraint", "-q",
    }
)
SBATCH_VALUE_FLAGS = frozenset(
    {
        "-J", "--job-name", "-o", "--output", "-e", "--error", "-p", "--partition",
        "-t", "--time", "-c", "--cpus-per-task", "-n", "--ntasks", "--mem", "--gres",
        "--account", "--qos", "-A", "-D", "--chdir", "--wrap", "--array", "-a",
        "--dependency", "-d", "--mail-type", "--mail-user", "--export", "--constraint",
        "--gpus", "--gpus-per-task", "-N", "--nodes", "--exclusive",
    }
)
SSH_VALUE_FLAGS = frozenset(
    {
        "-p", "-i", "-l", "-o", "-J", "-F", "-L", "-R", "-D", "-b", "-c", "-E", "-e",
        "-I", "-m", "-O", "-Q", "-S", "-w", "-W",
    }
)
UV_RUN_VALUE_FLAGS = frozenset(
    {
        "--python", "--with", "--directory", "--project", "--index", "--cache-dir",
        "--extra", "--group", "--env-file", "--index-url", "--default-index",
    }
)
TIMEOUT_VALUE_FLAGS = frozenset({"-s", "--signal", "-k", "--kill-after"})


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def dir_manifest_sha256(dir_path: Path) -> str:
    entries: list[tuple[str, Path, int]] = []
    for dirpath, dirnames, filenames in os.walk(dir_path, followlinks=False):
        dirnames.sort()
        for name in sorted(filenames):
            full = Path(dirpath) / name
            if full.is_file():
                entries.append((full.relative_to(dir_path).as_posix(), full, full.stat().st_size))
    entries.sort(key=lambda item: item[0])
    digest = hashlib.sha256()
    for rel, full, size in entries:
        digest.update(f"{rel}\t{size}\t{sha256_file(full)}\n".encode("utf-8"))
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
    """Return ``(graphicspaths, graphic_targets)`` from a ``.tex`` file."""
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


def _normalize_include_key(raw: str) -> str:
    key = raw.strip().replace("\\", "/")
    if key.endswith(".tex"):
        key = key[:-4]
    return key


def _parse_includeonly(cleaned: str) -> set[str]:
    allowed: set[str] = set()
    for block in INCLUDEONLY_RE.findall(cleaned):
        for item in block.split(","):
            key = _normalize_include_key(item)
            if key:
                allowed.add(key)
    return allowed


def expand_tex_closure(initial_tex: list[Path], root: Path) -> list[Path]:
    """Traverse input/include/subfile/import closure starting from ``initial_tex``."""
    queue: list[Path] = []
    seen: set[Path] = set()
    ordered: list[Path] = []

    for p in initial_tex:
        abs_p = (p if p.is_absolute() else (root / p)).resolve()
        if abs_p.is_file() and abs_p not in seen:
            seen.add(abs_p)
            queue.append(abs_p)

    allowed_includes: set[str] = set()
    idx = 0
    while idx < len(queue):
        cur = queue[idx]
        idx += 1
        ordered.append(cur)
        cleaned = strip_tex_comments(cur.read_text(encoding="utf-8", errors="replace"))
        allowed_includes.update(_parse_includeonly(cleaned))

        def enqueue(candidates: list[Path]) -> None:
            for base_cand in candidates:
                for trial in (base_cand, Path(f"{base_cand}.tex")):
                    if trial.is_file():
                        resolved = trial.resolve()
                        if resolved not in seen:
                            seen.add(resolved)
                            queue.append(resolved)
                        return

        for cmd, arg1, arg2 in INCLUDE_MACRO_RE.findall(cleaned):
            raw_ref = (arg1 or arg2).strip()
            if not raw_ref:
                continue
            if cmd == "include" and allowed_includes:
                if _normalize_include_key(raw_ref) not in allowed_includes:
                    continue
            ref_path = Path(raw_ref)
            if ref_path.is_absolute():
                enqueue([ref_path])
            else:
                bases = [cur.parent]
                if root.resolve() != cur.parent.resolve():
                    bases.append(root)
                enqueue([base / ref_path for base in bases])
        for cmd, dir_arg, file_arg in IMPORT_MACRO_RE.findall(cleaned):
            dir_raw, file_raw = dir_arg.strip(), file_arg.strip()
            if not file_raw:
                continue
            rel = Path(dir_raw) / file_raw if dir_raw else Path(file_raw)
            if rel.is_absolute():
                enqueue([rel])
                continue
            if cmd == "subimport":
                enqueue([cur.parent / rel, root / rel])
            else:
                enqueue([root / rel, cur.parent / rel])
    return ordered


def resolve_figure_file(
    raw_target: str,
    tex_dir: Path,
    project_dir: Path,
    graphicspaths: list[str],
) -> Optional[Path]:
    """Resolve a graphic target on disk, trying extensions when omitted."""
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


def _lexical_rel(path: Path, project_dir: Path) -> Optional[str]:
    try:
        return Path(os.path.abspath(path)).relative_to(Path(os.path.abspath(project_dir))).as_posix()
    except ValueError:
        return None


def load_figure_map(map_path: Path, project_dir: Path) -> dict[str, dict[str, Any]]:
    """Read ``figure<TAB>generator[TAB]inputs...`` rows from ``map_path``."""
    mapping: dict[str, dict[str, Any]] = {}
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
        inputs: list[str] = []
        for col in parts[2:]:
            for item in col.split(","):
                item = item.strip()
                if item:
                    inputs.append(item)
        fig_key = normalize_rel(project_dir / fig_raw, project_dir)
        mapping[fig_key] = {"generator": gen_raw, "inputs": inputs}
    return mapping


def _resolve_run_output(
    raw_out: str,
    run_cwd_raw: Optional[str],
    project_dir: Path,
) -> Path:
    out_path = Path(raw_out)
    if out_path.is_absolute():
        return out_path
    if isinstance(run_cwd_raw, str) and run_cwd_raw and not Path(run_cwd_raw).is_absolute():
        project_cand = project_dir / out_path
        alt = project_dir / run_cwd_raw / out_path
        if not project_cand.exists() and alt.exists():
            return alt
        return project_cand
    run_cwd = Path(run_cwd_raw) if isinstance(run_cwd_raw, str) and run_cwd_raw else project_dir
    legacy_cand = run_cwd / out_path
    alt = project_dir / out_path
    if not legacy_cand.exists() and alt.exists():
        return alt
    return legacy_cand


def load_successful_runs(
    ledger_path: Path, project_dir: Path
) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    """Return latest successful ledger ``(run, output)`` keyed by resolved project path."""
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
        run_cwd_raw = run.get("cwd") if isinstance(run.get("cwd"), str) else None
        for out in run.get("outputs") or []:
            if not isinstance(out, dict) or not isinstance(out.get("path"), str):
                continue
            if out.get("exists") is False:
                continue
            recorded_sha = out.get("sha256")
            if not isinstance(recorded_sha, str) or not recorded_sha:
                continue
            cand = _resolve_run_output(out["path"], run_cwd_raw, project_dir)
            latest[normalize_rel(cand, project_dir)] = (run, out)
            lex_rel = _lexical_rel(cand, project_dir)
            if lex_rel is not None:
                latest[lex_rel] = (run, out)
    return latest


def _update_base_dir(base_dir: Path, value: str) -> Path:
    d = Path(value)
    return d if d.is_absolute() else (base_dir / d)


def _unwrap_ssh_tokens(tokens: list[str], idx: int) -> tuple[list[str], int]:
    n = len(tokens)
    i = idx
    while i < n:
        tok = tokens[i]
        if tok == "--":
            i += 1
            break
        if tok in SSH_VALUE_FLAGS and i + 1 < n:
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        break
    if i < n:
        i += 1
    if i < n:
        rest = tokens[i:]
        if len(rest) == 1:
            try:
                rest = shlex.split(rest[0])
            except ValueError:
                return [], n
        return tokens[:i] + rest, i
    return tokens, n


def _script_from_command(cmd: list[Any], project_dir: Path) -> Optional[Path]:
    tokens = [tok for tok in cmd if isinstance(tok, str) and tok]
    base_dir = project_dir
    idx = 0
    guard = 0
    while idx < len(tokens) and guard < 64:
        guard += 1
        tok = tokens[idx]
        if ENV_ASSIGN_RE.match(tok):
            idx += 1
            continue
        name = Path(tok).name.lower()
        if name == "env":
            idx += 1
            while idx < len(tokens):
                t = tokens[idx]
                if t == "--":
                    idx += 1
                    break
                if ENV_ASSIGN_RE.match(t):
                    idx += 1
                    continue
                if t in {"-C", "--chdir"} and idx + 1 < len(tokens):
                    base_dir = _update_base_dir(base_dir, tokens[idx + 1])
                    idx += 2
                    continue
                if t.startswith("--chdir="):
                    base_dir = _update_base_dir(base_dir, t.split("=", 1)[1])
                    idx += 1
                    continue
                if t.startswith("-C") and len(t) > 2:
                    base_dir = _update_base_dir(base_dir, t[2:])
                    idx += 1
                    continue
                if t in {"-u", "--unset"} and idx + 1 < len(tokens):
                    idx += 2
                    continue
                if t.startswith("-"):
                    idx += 1
                    continue
                break
            continue
        if name == "uv" and idx + 1 < len(tokens) and tokens[idx + 1] == "run":
            idx += 2
            while idx < len(tokens):
                t = tokens[idx]
                if t == "--":
                    idx += 1
                    break
                if t in UV_RUN_VALUE_FLAGS and idx + 1 < len(tokens):
                    if t in {"--directory", "--project"}:
                        base_dir = _update_base_dir(base_dir, tokens[idx + 1])
                    idx += 2
                    continue
                if t.startswith("--directory="):
                    base_dir = _update_base_dir(base_dir, t.split("=", 1)[1])
                    idx += 1
                    continue
                if t.startswith("--project="):
                    base_dir = _update_base_dir(base_dir, t.split("=", 1)[1])
                    idx += 1
                    continue
                if t.startswith("-"):
                    idx += 1
                    continue
                break
            continue
        if name == "nice":
            idx += 1
            while idx < len(tokens):
                t = tokens[idx]
                if t in {"-n", "--adjustment"} and idx + 1 < len(tokens):
                    idx += 2
                    continue
                if t.startswith("--adjustment=") or re.match(r"^-\d+$", t):
                    idx += 1
                    continue
                if t.startswith("-"):
                    idx += 1
                    continue
                break
            continue
        if name == "nohup":
            idx += 1
            while idx < len(tokens) and tokens[idx].startswith("-"):
                idx += 1
            continue
        if name == "timeout":
            idx += 1
            while idx < len(tokens):
                t = tokens[idx]
                if t in TIMEOUT_VALUE_FLAGS and idx + 1 < len(tokens):
                    idx += 2
                    continue
                if t.startswith("--signal=") or t.startswith("--kill-after="):
                    idx += 1
                    continue
                if t.startswith("-"):
                    idx += 1
                    continue
                break
            if idx < len(tokens):
                idx += 1
            continue
        if name == "srun":
            idx += 1
            while idx < len(tokens):
                t = tokens[idx]
                if t == "--":
                    idx += 1
                    break
                if t in SRUN_VALUE_FLAGS and idx + 1 < len(tokens):
                    if t in {"--chdir", "-D"}:
                        base_dir = _update_base_dir(base_dir, tokens[idx + 1])
                    idx += 2
                    continue
                if t.startswith("--chdir="):
                    base_dir = _update_base_dir(base_dir, t.split("=", 1)[1])
                    idx += 1
                    continue
                if t.startswith("-"):
                    idx += 1
                    continue
                break
            continue
        if name == "sbatch":
            idx += 1
            wrap_value: Optional[str] = None
            while idx < len(tokens):
                t = tokens[idx]
                if t == "--":
                    idx += 1
                    break
                if t == "--wrap" and idx + 1 < len(tokens):
                    wrap_value = tokens[idx + 1]
                    idx += 2
                    break
                if t.startswith("--wrap="):
                    wrap_value = t.split("=", 1)[1]
                    idx += 1
                    break
                if t in SBATCH_VALUE_FLAGS and idx + 1 < len(tokens):
                    if t in {"--chdir", "-D"}:
                        base_dir = _update_base_dir(base_dir, tokens[idx + 1])
                    idx += 2
                    continue
                if t.startswith("--chdir="):
                    base_dir = _update_base_dir(base_dir, t.split("=", 1)[1])
                    idx += 1
                    continue
                if t.startswith("-"):
                    idx += 1
                    continue
                break
            if wrap_value is not None:
                try:
                    tokens = tokens[:idx] + shlex.split(wrap_value)
                except ValueError:
                    return None
            continue
        if name == "ssh":
            tokens, idx = _unwrap_ssh_tokens(tokens, idx + 1)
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


def discover_tex_files(root: Path) -> list[Path]:
    """Recursively find ``*.tex`` files, pruning build/vendor directories."""
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_TEX_DIRS)
        for name in sorted(filenames):
            if name.lower().endswith(".tex"):
                found.append(Path(dirpath) / name)
    found.sort(key=lambda p: normalize_rel(p, root))
    return found


def _resolve_input_path(raw: str, project_dir: Path, run_cwd: Path) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    cand = project_dir / p
    if cand.exists():
        return cand
    alt = run_cwd / p
    if alt.exists():
        return alt
    return cand


def check_figures(
    project_dir: Path,
    tex_files: list[Path] | None = None,
    map_path: Path | None = None,
    ledger_path: Path | None = None,
    allow_empty: bool = False,
) -> dict[str, Any]:
    """Audit all referenced figures for existence, staleness, and ledger SHA match."""
    root = project_dir.resolve()
    if not root.is_dir():
        return {
            "project_dir": str(project_dir),
            "ok": False,
            "no_tex_found": False,
            "counts": {"PASS": 0, "WARN": 0, "FAIL": 1},
            "figures": [
                {
                    "figure": str(project_dir),
                    "tex": "",
                    "status": "FAIL",
                    "reason": "MISSING_PROJECT_DIR",
                    "detail": f"project directory does not exist: {project_dir}",
                }
            ],
        }
    results: list[dict[str, Any]] = []
    for raw_t in tex_files or []:
        t_cand = raw_t if raw_t.is_absolute() else (root / raw_t)
        if not t_cand.is_file():
            label = normalize_rel(raw_t, root) if raw_t.is_absolute() else str(raw_t)
            results.append(
                {
                    "figure": label,
                    "tex": label,
                    "status": "FAIL",
                    "reason": "MISSING_TEX_FILE",
                    "detail": f"explicitly requested TeX file not found: {label}",
                }
            )

    no_tex_found = False
    if tex_files:
        seed_tex = sorted(tex_files)
    else:
        seed_tex = sorted(p for p in root.glob("*.tex") if p.is_file())
        if not seed_tex:
            seed_tex = discover_tex_files(root)
            if not seed_tex:
                no_tex_found = True
    scans = expand_tex_closure(seed_tex, root)
    fig_map = load_figure_map(map_path or (root / ".agents" / "figure-map.tsv"), root)
    ledger_runs = load_successful_runs(ledger_path or (root / "runs" / "ledger.jsonl"), root)

    parsed_docs: list[tuple[Path, str, list[str], list[str]]] = []
    for tex_abs in scans:
        gpaths, targets = extract_graphics_targets(tex_abs)
        parsed_docs.append((tex_abs, normalize_rel(tex_abs, root), gpaths, targets))

    seen: set[str] = set()

    def add_result(
        figure: str,
        tex_rel: str,
        status: str,
        reason: str,
        detail: str,
        extra: dict[str, Any],
    ) -> None:
        item: dict[str, Any] = {
            "figure": figure,
            "tex": tex_rel,
            "status": status,
            "reason": reason,
            "detail": detail,
        }
        item.update(extra)
        results.append(item)

    def resolve_repo_path(raw: str) -> Path:
        p = Path(raw)
        return p if p.is_absolute() else (root / p)

    for tex_abs, tex_rel, gpaths, targets in parsed_docs:
        for raw_target in targets:
            resolved = resolve_figure_file(raw_target, tex_abs.parent, root, gpaths)
            if resolved is not None:
                key = normalize_rel(resolved, root)
            else:
                key = f"{tex_rel}::{raw_target}"
            if key in seen:
                continue
            seen.add(key)

            extra: dict[str, Any] = {}
            inputs_meta: list[dict[str, Any]] = []

            if resolved is None:
                if MACRO_RE.search(raw_target):
                    add_result(
                        raw_target,
                        tex_rel,
                        "WARN",
                        "UNRESOLVED_MACRO",
                        f"graphic path in {tex_rel} contains an unresolved macro; resolve manually",
                        extra,
                    )
                else:
                    add_result(
                        raw_target,
                        tex_rel,
                        "FAIL",
                        "MISSING_FILE",
                        f"referenced in {tex_rel} but not found on disk",
                        extra,
                    )
                continue

            fig_rel = normalize_rel(resolved, root)
            fig_mtime = resolved.stat().st_mtime
            fig_sha = sha256_file(resolved)

            map_entry = fig_map.get(fig_rel)
            gen_path: Optional[Path] = None
            declared_inputs: list[str] = []
            if map_entry:
                gen_raw = str(map_entry.get("generator") or "")
                gen_path = resolve_repo_path(gen_raw)
                declared_inputs = list(map_entry.get("inputs") or [])
                if gen_path.is_file():
                    extra["generator"] = normalize_rel(gen_path, root)
                    extra["generator_sha256"] = sha256_file(gen_path)

            ledger_entry = ledger_runs.get(fig_rel)
            run: Optional[dict[str, Any]] = None
            out_meta: Optional[dict[str, Any]] = None
            script: Optional[Path] = None
            if ledger_entry is not None:
                run, out_meta = ledger_entry
                run_cwd_raw = run.get("cwd")
                if isinstance(run_cwd_raw, str) and run_cwd_raw:
                    if Path(run_cwd_raw).is_absolute():
                        run_base = Path(run_cwd_raw)
                    else:
                        run_base = root / run_cwd_raw
                    if not run_base.is_dir():
                        run_base = root
                else:
                    run_base = root
                script = _script_from_command(run.get("command") or [], run_base)
                if script is not None and script.is_file():
                    extra["generator"] = normalize_rel(script, root)
                    extra["generator_sha256"] = sha256_file(script)

            # Never mask ledger SHA mismatches behind .agents/figure-map.tsv.
            if ledger_entry is not None and out_meta is not None:
                recorded_sha = out_meta.get("sha256")
                if recorded_sha and fig_sha != recorded_sha:
                    add_result(
                        fig_rel,
                        tex_rel,
                        "FAIL",
                        "HASH_MISMATCH",
                        "file modified since last successful run_logged entry",
                        extra,
                    )
                    continue

            if map_entry:
                gen_raw = str(map_entry.get("generator") or "")
                if gen_path is None or not gen_path.is_file():
                    add_result(
                        fig_rel,
                        tex_rel,
                        "FAIL",
                        "MISSING_GENERATOR",
                        f"mapped generator '{gen_raw}' does not exist",
                        extra,
                    )
                    continue
                gen_rel = normalize_rel(gen_path, root)
                if gen_path.stat().st_mtime > fig_mtime:
                    add_result(
                        fig_rel,
                        tex_rel,
                        "FAIL",
                        "STALE",
                        f"{fig_rel} is older than generator {gen_rel}",
                        extra,
                    )
                    continue
                input_failure = False
                for raw_in in declared_inputs:
                    in_path = resolve_repo_path(raw_in)
                    in_rel = normalize_rel(in_path, root)
                    if not in_path.exists():
                        add_result(
                            fig_rel,
                            tex_rel,
                            "FAIL",
                            "MISSING_INPUT",
                            f"declared input '{in_rel}' does not exist",
                            extra,
                        )
                        input_failure = True
                        break
                    if in_path.is_dir():
                        inputs_meta.append(
                            {
                                "path": in_rel,
                                "is_dir": True,
                                "manifest_sha256": dir_manifest_sha256(in_path),
                            }
                        )
                        continue
                    if not in_path.is_file():
                        add_result(
                            fig_rel,
                            tex_rel,
                            "FAIL",
                            "MISSING_INPUT",
                            f"declared input '{in_rel}' is not a file",
                            extra,
                        )
                        input_failure = True
                        break
                    if in_path.stat().st_mtime > fig_mtime:
                        add_result(
                            fig_rel,
                            tex_rel,
                            "FAIL",
                            "STALE",
                            f"{fig_rel} is older than declared input {in_rel}",
                            extra,
                        )
                        input_failure = True
                        break
                    inputs_meta.append({"path": in_rel, "sha256": sha256_file(in_path)})
                if input_failure:
                    continue
                if "generator" not in extra:
                    extra["generator"] = gen_rel
                if inputs_meta:
                    extra["inputs"] = inputs_meta
            detail_parts: list[str] = []
            if map_entry:
                detail_parts.append(f"newer than mapped generator {extra.get('generator')}")
            if ledger_entry is not None and run is not None:
                if script is not None and script.exists() and script.stat().st_mtime > fig_mtime:
                    add_result(
                        fig_rel,
                        tex_rel,
                        "FAIL",
                        "STALE",
                        f"{fig_rel} is older than script {normalize_rel(script, root)}",
                        extra,
                    )
                    continue
                run_inputs = run.get("inputs")
                if isinstance(run_inputs, list):
                    run_cwd_raw = run.get("cwd")
                    if isinstance(run_cwd_raw, str) and run_cwd_raw:
                        run_base = Path(run_cwd_raw) if Path(run_cwd_raw).is_absolute() else (root / run_cwd_raw)
                    else:
                        run_base = root
                    ledger_failure = False
                    for item in run_inputs:
                        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                            continue
                        in_path = _resolve_input_path(item["path"], root, run_base)
                        in_rel = normalize_rel(in_path, root)
                        if item.get("exists") is False or not in_path.exists():
                            add_result(
                                fig_rel,
                                tex_rel,
                                "FAIL",
                                "MISSING_INPUT",
                                f"ledger input '{in_rel}' is missing",
                                extra,
                            )
                            ledger_failure = True
                            break
                        expected = item.get("sha256")
                        if isinstance(expected, str) and expected:
                            if not in_path.is_file():
                                add_result(
                                    fig_rel,
                                    tex_rel,
                                    "FAIL",
                                    "INPUT_CHANGED",
                                    f"ledger input '{in_rel}' is no longer a file",
                                    extra,
                                )
                                ledger_failure = True
                                break
                            current_input_sha = sha256_file(in_path)
                            if current_input_sha != expected:
                                add_result(
                                    fig_rel,
                                    tex_rel,
                                    "FAIL",
                                    "INPUT_CHANGED",
                                    f"ledger input '{in_rel}' changed since the recorded run",
                                    extra,
                                )
                                ledger_failure = True
                                break
                            inputs_meta.append({"path": in_rel, "sha256": current_input_sha})
                        elif item.get("is_dir") or item.get("kind") == "dir":
                            if "hash_skipped_reason" in item and item.get("hash_skipped_reason"):
                                continue
                            if not in_path.is_dir():
                                add_result(
                                    fig_rel,
                                    tex_rel,
                                    "FAIL",
                                    "INPUT_CHANGED",
                                    f"ledger input '{in_rel}' is no longer a directory",
                                    extra,
                                )
                                ledger_failure = True
                                break
                            expected_manifest = item.get("manifest_sha256")
                            current_manifest = dir_manifest_sha256(in_path)
                            if expected_manifest and current_manifest != expected_manifest:
                                add_result(
                                    fig_rel,
                                    tex_rel,
                                    "FAIL",
                                    "INPUT_CHANGED",
                                    f"ledger input directory '{in_rel}' changed since the recorded run",
                                    extra,
                                )
                                ledger_failure = True
                                break
                            inputs_meta.append(
                                {
                                    "path": in_rel,
                                    "is_dir": True,
                                    "manifest_sha256": current_manifest,
                                }
                            )
                    if ledger_failure:
                        continue
                    if inputs_meta:
                        extra["inputs"] = inputs_meta
                detail_parts.append(f"matches ledger commit {run.get('git_commit') or 'no-git'}")

            if detail_parts:
                add_result(fig_rel, tex_rel, "PASS", "OK", "; ".join(detail_parts), extra)
                continue

            add_result(
                fig_rel,
                tex_rel,
                "WARN",
                "UNMAPPED",
                "not listed in .agents/figure-map.tsv or runs/ledger.jsonl",
                extra,
            )

    if no_tex_found and not allow_empty:
        results.append(
            {
                "figure": ".",
                "tex": "",
                "status": "FAIL",
                "reason": "NO_TEX_FOUND",
                "detail": "no .tex files found under project root (pass --allow-empty to allow)",
            }
        )

    counts = {
        s: sum(1 for item in results if item["status"] == s)
        for s in ("PASS", "WARN", "FAIL")
    }
    return {
        "project_dir": ".",
        "ok": counts["FAIL"] == 0,
        "no_tex_found": no_tex_found,
        "tex_files": [normalize_rel(p, root) if p.is_absolute() else str(p) for p in seed_tex],
        "counts": counts,
        "figures": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify LaTeX figure provenance and freshness.")
    parser.add_argument("project_dir", nargs="?", default=".", help="Workspace directory")
    parser.add_argument("--tex", action="append", default=[], help="Specific .tex file(s) to scan")
    parser.add_argument("--map", help="Figure map TSV path (default: .agents/figure-map.tsv)")
    parser.add_argument("--ledger", help="Run ledger JSONL path (default: runs/ledger.jsonl)")
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="Treat zero discovered .tex files as ok instead of failing",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    ns = parser.parse_args(argv)

    root = Path(ns.project_dir).resolve()
    tex_files = [Path(t) for t in ns.tex] if ns.tex else None
    map_path = Path(ns.map) if ns.map else None
    ledger_path = Path(ns.ledger) if ns.ledger else None
    report = check_figures(
        root,
        tex_files=tex_files,
        map_path=map_path,
        ledger_path=ledger_path,
        allow_empty=ns.allow_empty,
    )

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
