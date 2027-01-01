#!/usr/bin/env python3
"""Offline LaTeX/BibTeX consistency and metadata hygiene checker."""

from __future__ import annotations

import argparse
from bisect import bisect_right
import json
import os
from pathlib import Path
import re
from typing import Any, Optional

INCLUDE_MACRO_RE = re.compile(
    r"\\(input|include|subfile)\s*\{([^}]+)\}|\\input\s+([^\s%{}]+)"
)
INCLUDEONLY_RE = re.compile(r"\\includeonly\s*\{([^}]*)\}")
CITE_CMD_RE = re.compile(
    r"\\(nocite|[Cc]ite(?:t|p|alt|alp|author|year|yearpar|num|s|title|field|url|"
    r"name|list)?|"
    r"[Pp]arencites?|[Tt]extcites?|[Aa]utocites?|[Ff]ootcites?|[Ff]ootcitetexts?|"
    r"[Ff]ullcites?|[Ss]martcites?|[Ss]upercites?)(?:\s*\*)?(?![A-Za-z])"
)
BIB_MACRO_RE = re.compile(r"\\(bibliography|addbibresource)(?:\[[^\]]*\])?\s*\{([^}]+)\}")
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
BIB_ENTRY_START_RE = re.compile(r"@([A-Za-z]+)\s*([{(])")
IGNORED_BIB_TYPES = frozenset({"comment", "preamble"})
EXCLUDED_TEX_DIRS = frozenset(
    {".git", "Overleaf", "build", "tmp", ".venv", "node_modules"}
)
STRICT_WARN_REASONS = frozenset(
    {"MALFORMED_DOI", "INCOMPLETE_ENTRY", "UNUSED_KEY"}
)
ARXIV_ID_RE = re.compile(
    r"^(?:arXiv:)?((?:\d{4}\.\d{4,5})|(?:[A-Za-z][A-Za-z0-9.-]*/\d{7}))(?:v\d+)?$",
    re.IGNORECASE,
)
ARXIV_URL_RE = re.compile(
    r"arxiv\.org/(?:abs|pdf)/([A-Za-z0-9./-]+?)(?:\.pdf)?(?:[?#].*)?$",
    re.IGNORECASE,
)
TEX_NOISE_RE = re.compile(
    r"(?P<env>\\begin\{(?P<ename>verbatim\*?|Verbatim|lstlisting)\}.*?\\end\{(?P=ename)\})"
    r"|(?P<verb_star>\\verb\*(?P<ds>[^A-Za-z\s\n])(?:(?!(?P=ds))[^\n])*(?P=ds))"
    r"|(?P<verb>\\verb(?P<d>[^A-Za-z\s\n*])(?:(?!(?P=d))[^\n])*(?P=d))"
    r"|(?P<comment>(?<!\\)(?P<bs>(?:\\\\)*)%[^\n]*)",
    re.DOTALL,
)


def normalize_rel(path: Path, project_dir: Path) -> str:
    try:
        return path.resolve().relative_to(project_dir.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def strip_tex_comments_keep_lines(text: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        if m.group("comment") is not None:
            return m.group("bs")
        return re.sub(r"[^\n]", " ", m.group(0))

    return TEX_NOISE_RE.sub(_repl, text)


def _line_offsets(text: str) -> list[int]:
    offsets = [0]
    for idx, ch in enumerate(text):
        if ch == "\n":
            offsets.append(idx + 1)
    return offsets


def _consume_balanced(
    text: str,
    pos: int,
    open_ch: str,
    close_ch: str,
) -> Optional[tuple[str, int]]:
    """Read a balanced ``[...]``, ``<...>``, or ``{...}`` group starting at ``pos``."""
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
        if open_ch in {"[", "<", "("}:
            if ch == "{":
                brace_depth += 1
            elif ch == "}" and brace_depth > 0:
                brace_depth -= 1
            elif brace_depth == 0:
                if ch == open_ch:
                    depth += 1
                elif ch == close_ch:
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


def expand_tex_closure(initial_tex: list[Path], root: Path) -> list[Path]:
    """Traverse ``\\input`` and ``\\include`` closure honoring ``\\includeonly``."""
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
        cleaned = strip_tex_comments_keep_lines(
            cur.read_text(encoding="utf-8", errors="replace")
        )
        allowed_includes.update(_parse_includeonly(cleaned))
        for cmd, g1, g2 in INCLUDE_MACRO_RE.findall(cleaned):
            raw_ref = (g1 or g2).strip()
            if not raw_ref:
                continue
            if cmd == "include" and allowed_includes:
                if _normalize_include_key(raw_ref) not in allowed_includes:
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


def canonical_doi(raw: str) -> str:
    """Canonicalize a DOI for duplicate checks, tolerant of resolver prefixes."""
    text = raw.strip()
    text = re.sub(r"(?i)^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text)
    return text.strip().rstrip(".,").lower()


def canonical_arxiv(raw: str) -> str:
    """Canonicalize an arXiv ID for duplicate checks, dropping URL/version noise."""
    text = raw.strip()
    match = ARXIV_URL_RE.search(text)
    if match:
        text = match.group(1)
    text = re.sub(r"(?i)^arxiv:\s*", "", text)
    text = re.sub(r"(?i)\.pdf$", "", text)
    match = ARXIV_ID_RE.match(text)
    if match:
        return match.group(1).lower()
    return ""


def _arxiv_from_fields(fields: dict[str, str]) -> str:
    archive = (
        fields.get("archiveprefix")
        or fields.get("eprinttype")
        or fields.get("archive")
        or ""
    ).strip().lower()
    for key in ("eprint", "arxiv", "arxivid"):
        raw = fields.get(key, "").strip()
        if not raw:
            continue
        if key == "eprint" and archive and "arxiv" not in archive:
            continue
        candidate = canonical_arxiv(raw)
        if candidate:
            return candidate
    url = fields.get("url", "")
    match = ARXIV_URL_RE.search(url)
    if match:
        return canonical_arxiv(match.group(1))
    return ""


def _sentence_context(text: str, start: int, end: int) -> str:
    """Extract the full sentence(s) around a citation command occurrence."""
    n = len(text)
    left = start
    while left > 0:
        if text[left - 1] in ".!?" and (
            left >= n or text[left].isspace()
        ):
            break
        if left >= 2 and text[left - 2 : left] == "\n\n":
            break
        left -= 1
    right = end
    while right < n:
        if text[right] in ".!?" and (
            right + 1 >= n or text[right + 1].isspace()
        ):
            right += 1
            break
        if right + 1 < n and text[right : right + 2] == "\n\n":
            break
        right += 1
    snippet = text[left:right]
    return re.sub(r"\s+", " ", snippet).strip()


def _extract_from_tex(
    tex_abs: Path,
    root: Path,
) -> tuple[list[dict[str, Any]], set[str], bool, list[str]]:
    """Extract citation contexts, nocite keys, ``\\nocite{*}``, and bib refs."""
    cleaned = strip_tex_comments_keep_lines(tex_abs.read_text(encoding="utf-8", errors="replace"))
    offsets = _line_offsets(cleaned)
    tex_rel = normalize_rel(tex_abs, root)
    n = len(cleaned)

    contexts: list[dict[str, Any]] = []
    nocite_keys: set[str] = set()
    saw_nocite_star = False

    for match in CITE_CMD_RE.finditer(cleaned):
        cmd = match.group(1)
        pos = match.end()
        line_no = bisect_right(offsets, match.start())

        def _consume_opt_and_key(start_pos: int) -> Optional[tuple[str, int]]:
            cur = start_pos
            while cur < n:
                while cur < n and cleaned[cur].isspace():
                    cur += 1
                if cur < n and cleaned[cur] == "<":
                    ov = _consume_balanced(cleaned, cur, "<", ">")
                    if ov is None:
                        break
                    cur = ov[1]
                elif cur < n and cleaned[cur] == "[":
                    opt = _consume_balanced(cleaned, cur, "[", "]")
                    if opt is None:
                        break
                    cur = opt[1]
                else:
                    break
            arg = _consume_balanced(cleaned, cur, "{", "}")
            if arg is None:
                return None
            return arg

        groups: list[tuple[str, int]] = []
        cmd_lower = cmd.lower()
        if cmd_lower in {"citefield", "citename", "citelist"}:
            selector = _consume_opt_and_key(pos)
            if selector is None:
                continue
            key_arg = _consume_opt_and_key(selector[1])
            if key_arg is None:
                continue
            groups.append(key_arg)
            end_pos = key_arg[1]
        else:
            if cmd_lower.endswith("cites"):
                # Consume up to two biblatex global (pre)(post) note groups.
                for _ in range(2):
                    while pos < n and cleaned[pos].isspace():
                        pos += 1
                    if pos < n and cleaned[pos] == "(":
                        gp = _consume_balanced(cleaned, pos, "(", ")")
                        if gp is None:
                            break
                        pos = gp[1]
                    else:
                        break
            first = _consume_opt_and_key(pos)
            if first is None:
                continue
            groups.append(first)
            end_pos = first[1]
            if cmd_lower.endswith("cites"):
                while end_pos < n:
                    nxt = _consume_opt_and_key(end_pos)
                    if nxt is None:
                        break
                    groups.append(nxt)
                    end_pos = nxt[1]

        ctx_clean = _sentence_context(cleaned, match.start(), end_pos)

        for key_blob, _ in groups:
            for raw_k in key_blob.split(","):
                k = raw_k.strip()
                if not k or (k.startswith("<") and k.endswith(">")):
                    continue
                if cmd == "nocite":
                    if k == "*":
                        saw_nocite_star = True
                    else:
                        nocite_keys.add(k)
                else:
                    contexts.append(
                        {
                            "key": k,
                            "tex": tex_rel,
                            "line": line_no,
                            "context": ctx_clean,
                        }
                    )

    bib_refs: list[str] = []
    for macro, arg_blob in BIB_MACRO_RE.findall(cleaned):
        for raw_b in arg_blob.split(","):
            b = raw_b.strip()
            if not b:
                continue
            if macro == "bibliography" and not b.endswith(".bib"):
                b = f"{b}.bib"
            bib_refs.append(b)

    return contexts, nocite_keys, saw_nocite_star, bib_refs


def _consume_bib_body(text: str, pos: int, open_ch: str) -> Optional[tuple[str, int]]:
    n = len(text)
    if open_ch == "(":
        paren_depth = 1
        brace_depth = 0
        in_quotes = False
        i = pos + 1
        while i < n and paren_depth > 0:
            ch = text[i]
            if ch == "\\":
                i += 2
                continue
            if brace_depth > 0:
                if ch == "{":
                    brace_depth += 1
                elif ch == "}":
                    brace_depth -= 1
            elif in_quotes:
                if ch == "{":
                    brace_depth = 1
                elif ch == '"':
                    in_quotes = False
            else:
                if ch == "%":
                    while i < n and text[i] != "\n":
                        i += 1
                    continue
                if ch == "{":
                    brace_depth = 1
                elif ch == '"':
                    in_quotes = True
                elif ch == "(":
                    paren_depth += 1
                elif ch == ")":
                    paren_depth -= 1
            i += 1
        if paren_depth != 0:
            return None
        return text[pos + 1 : i - 1], i

    depth = 1
    in_quotes = False
    quote_brace_depth = 0
    i = pos + 1
    while i < n and depth > 0:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if in_quotes:
            if ch == "{":
                quote_brace_depth += 1
            elif ch == "}" and quote_brace_depth > 0:
                quote_brace_depth -= 1
            elif ch == '"' and quote_brace_depth == 0:
                in_quotes = False
        else:
            if ch == "%" and depth == 1:
                while i < n and text[i] != "\n":
                    i += 1
                continue
            if ch == '"' and depth == 1:
                in_quotes = True
                quote_brace_depth = 0
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
        i += 1
    if depth != 0:
        return None
    return text[pos + 1 : i - 1], i


def _skip_bib_ws(text: str, i: int) -> int:
    n = len(text)
    while i < n:
        if text[i].isspace():
            i += 1
        elif text[i] == "%":
            while i < n and text[i] != "\n":
                i += 1
        else:
            break
    return i


def _parse_value_expr(
    rest: str,
    i: int,
    macros: dict[str, str],
) -> tuple[str, int]:
    n = len(rest)
    parts: list[str] = []
    while i < n:
        i = _skip_bib_ws(rest, i)
        if i >= n or rest[i] == ",":
            break
        ch = rest[i]
        if ch == "{":
            grp = _consume_balanced(rest, i, "{", "}")
            if grp is None:
                parts.append(rest[i + 1 :])
                i = n
                break
            parts.append(grp[0])
            i = grp[1]
        elif ch == '"':
            j = i + 1
            brace_d = 0
            while j < n:
                c = rest[j]
                if c == "\\":
                    j += 2
                    continue
                if c == "{":
                    brace_d += 1
                elif c == "}" and brace_d > 0:
                    brace_d -= 1
                elif c == '"' and brace_d == 0:
                    break
                j += 1
            parts.append(rest[i + 1 : j])
            i = j + 1 if j < n else n
        else:
            j = i
            while j < n and rest[j] not in ",#% \t\r\n":
                j += 1
            if j == i:
                break
            token = rest[i:j]
            parts.append(macros.get(token.lower(), token))
            i = j
        i = _skip_bib_ws(rest, i)
        if i < n and rest[i] == "#":
            i += 1
            continue
        break
    val = re.sub(r"\s+", " ", "".join(parts)).strip()
    return val, i


def _parse_bib_fields(
    body: str,
    macros: Optional[dict[str, str]] = None,
) -> tuple[str, dict[str, str], list[str]]:
    macro_table = macros if macros is not None else {}
    n_body = len(body)
    k_start = _skip_bib_ws(body, 0)
    k_end = k_start
    while k_end < n_body and body[k_end] not in ",% \t\r\n":
        k_end += 1
    key = body[k_start:k_end]
    comma_pos = _skip_bib_ws(body, k_end)
    errors: list[str] = []
    if comma_pos >= n_body:
        return key, {}, [f"malformed entry: missing comma after key '{key}'"]
    if body[comma_pos] != ",":
        near = body[k_start : min(k_end + 20, n_body)].strip()
        return "", {}, [f"malformed entry header near '{near}'"]
    rest = body[comma_pos + 1 :]
    n = len(rest)
    i = 0
    fields: dict[str, str] = {}

    while i < n:
        while i < n:
            i = _skip_bib_ws(rest, i)
            if i < n and rest[i] == ",":
                i += 1
                continue
            break
        if i >= n:
            break
        m_name = re.match(r"[A-Za-z0-9_:-]+", rest[i:])
        if not m_name:
            errors.append(f"malformed field syntax near '{rest[i:i + 20].strip()}'")
            break
        fname = m_name.group(0).lower()
        i = _skip_bib_ws(rest, i + len(m_name.group(0)))
        if i >= n or rest[i] != "=":
            errors.append(f"field '{fname}' missing '='")
            while i < n and rest[i] != ",":
                if rest[i] == "%":
                    i = _skip_bib_ws(rest, i)
                else:
                    i += 1
            continue
        i += 1
        val, i = _parse_value_expr(rest, i, macro_table)
        fields[fname] = val
        after = _skip_bib_ws(rest, i)
        if after < n and rest[after] == ",":
            i = after + 1
        elif after < n:
            errors.append(
                f"malformed field near '{rest[after:after + 20].strip()}'"
            )
            comma = rest.find(",", after)
            if comma == -1:
                break
            i = comma + 1
        else:
            i = after
    return key, fields, errors


def parse_bib_file(
    bib_path: Path,
    root: Path,
    errors: Optional[list[dict[str, Any]]] = None,
) -> list[dict[str, Any]]:
    """Parse ``@type{key, ...}`` entries from ``bib_path``."""
    raw = bib_path.read_text(encoding="utf-8", errors="replace")
    offsets = _line_offsets(raw)
    bib_rel = normalize_rel(bib_path, root)
    entries: list[dict[str, Any]] = []
    parse_errors = errors if errors is not None else []
    macros: dict[str, str] = {}
    pos = 0
    n = len(raw)

    def add_error(line: int, key: str, detail: str) -> None:
        parse_errors.append(
            {
                "bib": bib_rel,
                "line": line,
                "key": key,
                "detail": detail,
            }
        )

    while pos < n:
        match = BIB_ENTRY_START_RE.search(raw, pos)
        if not match:
            break
        line_start = raw.rfind("\n", 0, match.start()) + 1
        if re.search(r"(?<!\\)(?:\\\\)*%", raw[line_start : match.start()]):
            eol = raw.find("\n", match.start())
            pos = n if eol == -1 else eol + 1
            continue
        etype = match.group(1).lower()
        open_ch = match.group(2)
        delim_pos = match.end() - 1
        line_no = bisect_right(offsets, match.start())
        grp = _consume_bib_body(raw, delim_pos, open_ch)
        if grp is None:
            if etype in IGNORED_BIB_TYPES:
                eol = raw.find("\n", delim_pos + 1)
                pos = n if eol == -1 else eol + 1
            else:
                key_guess_m = re.match(
                    r"\s*([A-Za-z0-9_:-]+)",
                    raw[delim_pos + 1 : delim_pos + 80],
                )
                key_guess = key_guess_m.group(1) if key_guess_m else ""
                add_error(
                    line_no,
                    key_guess,
                    f"unbalanced braces or malformed @{etype} entry",
                )
                pos = match.end()
            continue
        body, end_pos = grp
        pos = end_pos
        if etype == "comment" or etype == "preamble":
            continue
        if etype == "string":
            name_m = re.match(r"\s*([A-Za-z][A-Za-z0-9_:-]*)\s*=", body)
            if not name_m:
                add_error(line_no, "", "malformed @string definition")
                continue
            value, _ = _parse_value_expr(body, name_m.end(), macros)
            macros[name_m.group(1).lower()] = value
            continue
        key, fields, field_errors = _parse_bib_fields(body, macros)
        if field_errors:
            add_error(line_no, key, ", ".join(field_errors))
        if not key:
            continue
        entries.append(
            {
                "key": key,
                "type": etype,
                "bib": bib_rel,
                "line": line_no,
                "fields": fields,
            }
        )
    return entries


def check_bib(
    project_dir: Path,
    tex_files: list[Path] | None = None,
    bib_files: list[Path] | None = None,
    *,
    allow_empty: bool = False,
    bib_only: bool = False,
    strict_warnings: bool = False,
) -> dict[str, Any]:
    """Audit LaTeX citations and BibTeX entries under ``project_dir``."""
    root = project_dir.resolve()
    if not root.is_dir():
        return {
            "project_dir": ".",
            "ok": False,
            "no_tex_found": False,
            "strict_warnings": bool(strict_warnings),
            "strict_failed": False,
            "counts": {"PASS": 0, "WARN": 0, "FAIL": 1},
            "tex_files": [],
            "bib_files": [],
            "findings": [
                {
                    "status": "FAIL",
                    "reason": "MISSING_PROJECT_DIR",
                    "key": "",
                    "location": ".",
                    "detail": f"project directory does not exist: {project_dir}",
                }
            ],
            "cited_contexts": [],
            "nocite_keys": [],
            "nocite_star": False,
            "bib_keys": [],
        }

    findings: list[dict[str, Any]] = []
    for raw_t in tex_files or []:
        t_path = Path(raw_t)
        t_cand = t_path if t_path.is_absolute() else (root / t_path)
        label = normalize_rel(t_cand, root) if t_path.is_absolute() else str(raw_t)
        if not t_cand.is_file():
            findings.append(
                {
                    "status": "FAIL",
                    "reason": "MISSING_TEX_FILE",
                    "key": "",
                    "location": label,
                    "detail": f"explicitly requested TeX file not found: {label}",
                }
            )

    no_tex_found = False
    if tex_files:
        seed_tex = sorted(tex_files)
    else:
        seed_tex = sorted(p for p in root.glob("*.tex") if p.is_file())
        if not seed_tex:
            discovered = discover_tex_files(root)
            doc_roots: list[Path] = []
            for cand in discovered:
                text = strip_tex_comments_keep_lines(
                    cand.read_text(encoding="utf-8", errors="replace")
                )
                if (
                    "\\documentclass" in text
                    or "\\begin{document}" in text
                    or "\\includeonly" in text
                ):
                    doc_roots.append(cand)
            seed_tex = doc_roots if doc_roots else discovered
            if not seed_tex:
                no_tex_found = True
    scans = expand_tex_closure(seed_tex, root)

    if no_tex_found and not allow_empty:
        findings.append(
            {
                "status": "FAIL",
                "reason": "NO_TEX_FOUND",
                "key": "",
                "location": ".",
                "detail": "no .tex files found under project root (pass --allow-empty to allow)",
            }
        )

    all_contexts: list[dict[str, Any]] = []
    nocite_keys: set[str] = set()
    saw_nocite_star = False
    discovered_bibs: list[tuple[Path, str]] = []
    seen_bib_specs: set[str] = set()

    for tex_abs in scans:
        ctxs, nkeys, star, bibs = _extract_from_tex(tex_abs, root)
        all_contexts.extend(ctxs)
        nocite_keys.update(nkeys)
        saw_nocite_star = saw_nocite_star or star
        for b_raw in bibs:
            cand = Path(b_raw)
            resolved = cand if cand.is_absolute() else (tex_abs.parent / cand)
            if not resolved.is_file() and not cand.is_absolute():
                alt = root / cand
                if alt.is_file():
                    resolved = alt
            spec_key = str(resolved.resolve())
            if spec_key not in seen_bib_specs:
                seen_bib_specs.add(spec_key)
                discovered_bibs.append((resolved, b_raw))

    target_bibs: list[tuple[Path, str]] = []
    seen_targets: set[Path] = set()

    def add_target(cand: Path, label: str) -> None:
        resolved_target = cand.resolve()
        if resolved_target in seen_targets:
            return
        seen_targets.add(resolved_target)
        target_bibs.append((cand, label))

    if not bib_only:
        for cand, label in discovered_bibs:
            add_target(cand, label)
        if not target_bibs and not (tex_files and not scans):
            for p in sorted(root.glob("*.bib")):
                add_target(p, normalize_rel(p, root))
    for raw_b in bib_files or []:
        p = Path(raw_b)
        cand = p if p.is_absolute() else (root / p)
        label = normalize_rel(cand, root) if p.is_absolute() else str(raw_b)
        add_target(cand, label)

    existing_bibs: list[Path] = []
    seen_existing: set[Path] = set()
    for cand, label in target_bibs:
        if not cand.is_file():
            findings.append(
                {
                    "status": "FAIL",
                    "reason": "MISSING_BIB_FILE",
                    "key": "",
                    "location": label,
                    "detail": f"referenced BibTeX file not found: {label}",
                }
            )
            continue
        res = cand.resolve()
        if res not in seen_existing:
            seen_existing.add(res)
            existing_bibs.append(res)

    entries: list[dict[str, Any]] = []
    by_key: dict[str, list[dict[str, Any]]] = {}
    for bib_abs in existing_bibs:
        parse_errors: list[dict[str, Any]] = []
        parsed = parse_bib_file(bib_abs, root, parse_errors)
        for err in parse_errors:
            findings.append(
                {
                    "status": "FAIL",
                    "reason": "PARSE_ERROR",
                    "key": err.get("key", ""),
                    "location": f"{err.get('bib', '')}:{err.get('line', 0)}",
                    "detail": err.get("detail", "malformed BibTeX entry"),
                }
            )
        entries.extend(parsed)
        for entry in parsed:
            by_key.setdefault(entry["key"], []).append(entry)

    for key, defs in by_key.items():
        if len(defs) > 1:
            locs = ", ".join(f"{d['bib']}:{d['line']}" for d in defs)
            findings.append(
                {
                    "status": "FAIL",
                    "reason": "DUPLICATE_KEY",
                    "key": key,
                    "location": locs,
                    "detail": f"BibTeX key '{key}' defined {len(defs)} times ({locs})",
                }
            )

    doi_groups: dict[str, list[dict[str, Any]]] = {}
    arxiv_groups: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        raw_doi = str(entry["fields"].get("doi", "")).strip()
        if raw_doi:
            canon_doi = canonical_doi(raw_doi)
            if canon_doi:
                doi_groups.setdefault(canon_doi, []).append(entry)
        arxiv_id = _arxiv_from_fields(entry["fields"])
        if arxiv_id:
            arxiv_groups.setdefault(arxiv_id, []).append(entry)

    for ident, defs in sorted(doi_groups.items()):
        if len(defs) > 1:
            locs = ", ".join(f"{d['bib']}:{d['line']}" for d in defs)
            keys = ", ".join(d["key"] for d in defs)
            findings.append(
                {
                    "status": "FAIL",
                    "reason": "DUPLICATE_DOI",
                    "key": defs[0]["key"],
                    "location": locs,
                    "detail": f"DOI '{ident}' appears in entries: {keys} ({locs})",
                }
            )
    for ident, defs in sorted(arxiv_groups.items()):
        if len(defs) > 1:
            locs = ", ".join(f"{d['bib']}:{d['line']}" for d in defs)
            keys = ", ".join(d["key"] for d in defs)
            findings.append(
                {
                    "status": "FAIL",
                    "reason": "DUPLICATE_ARXIV",
                    "key": defs[0]["key"],
                    "location": locs,
                    "detail": f"arXiv ID '{ident}' appears in entries: {keys} ({locs})",
                }
            )

    cited_keys_ordered: list[str] = []
    seen_cited: set[str] = set()
    for ctx in all_contexts:
        k = ctx["key"]
        if k not in seen_cited:
            seen_cited.add(k)
            cited_keys_ordered.append(k)

    all_used_keys = seen_cited | nocite_keys
    first_ctx: dict[str, dict[str, Any]] = {}
    for ctx in all_contexts:
        first_ctx.setdefault(ctx["key"], ctx)

    for k in cited_keys_ordered:
        if k not in by_key:
            c = first_ctx[k]
            findings.append(
                {
                    "status": "FAIL",
                    "reason": "MISSING_KEY",
                    "key": k,
                    "location": f"{c['tex']}:{c['line']}",
                    "detail": f"cited key '{k}' missing from BibTeX",
                }
            )
    for k in sorted(nocite_keys - seen_cited):
        if k not in by_key:
            findings.append(
                {
                    "status": "FAIL",
                    "reason": "MISSING_KEY",
                    "key": k,
                    "location": "nocite",
                    "detail": f"nocite key '{k}' missing from BibTeX",
                }
            )

    clean_used = 0
    for k in sorted(by_key):
        entry = by_key[k][0]
        fields = entry["fields"]
        loc = f"{entry['bib']}:{entry['line']}"
        had_warn = False

        doi = fields.get("doi", "").strip()
        if doi and not DOI_RE.match(doi):
            had_warn = True
            findings.append(
                {
                    "status": "WARN",
                    "reason": "MALFORMED_DOI",
                    "key": k,
                    "location": loc,
                    "detail": f"DOI '{doi}' should match bare 10.xxxx/... format",
                }
            )

        missing_fields: list[str] = []
        if not fields.get("title"):
            missing_fields.append("title")
        if not fields.get("year") and not fields.get("date"):
            missing_fields.append("year/date")
        if not fields.get("author") and not fields.get("editor"):
            missing_fields.append("author/editor")
        if missing_fields:
            had_warn = True
            findings.append(
                {
                    "status": "WARN",
                    "reason": "INCOMPLETE_ENTRY",
                    "key": k,
                    "location": loc,
                    "detail": f"entry '{k}' missing: {', '.join(missing_fields)}",
                }
            )

        if not had_warn and len(by_key[k]) == 1 and k in all_used_keys:
            clean_used += 1

    if not saw_nocite_star and not no_tex_found and not (tex_files and not scans):
        for k, defs in sorted(by_key.items()):
            if k not in all_used_keys:
                d = defs[0]
                findings.append(
                    {
                        "status": "WARN",
                        "reason": "UNUSED_KEY",
                        "key": k,
                        "location": f"{d['bib']}:{d['line']}",
                        "detail": f"BibTeX entry '{k}' is never cited",
                    }
                )

    for ctx in all_contexts:
        k = ctx["key"]
        if k in by_key:
            ctx["bib_entry"] = {
                "type": by_key[k][0]["type"],
                "bib": by_key[k][0]["bib"],
                "line": by_key[k][0]["line"],
                "fields": by_key[k][0]["fields"],
            }
        else:
            ctx["bib_entry"] = None

    n_warn = sum(1 for f in findings if f["status"] == "WARN")
    n_fail = sum(1 for f in findings if f["status"] == "FAIL")
    strict_failed = bool(
        strict_warnings
        and any(
            f["status"] == "WARN" and f["reason"] in STRICT_WARN_REASONS
            for f in findings
        )
    )
    return {
        "project_dir": ".",
        "ok": n_fail == 0 and not strict_failed,
        "no_tex_found": no_tex_found,
        "strict_warnings": bool(strict_warnings),
        "strict_failed": strict_failed,
        "counts": {"PASS": clean_used, "WARN": n_warn, "FAIL": n_fail},
        "tex_files": [normalize_rel(p, root) for p in scans],
        "bib_files": sorted(normalize_rel(p, root) for p in existing_bibs),
        "findings": findings,
        "cited_contexts": all_contexts,
        "nocite_keys": sorted(nocite_keys),
        "nocite_star": saw_nocite_star,
        "bib_keys": sorted(by_key.keys()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check LaTeX citations and BibTeX hygiene.")
    parser.add_argument("project_dir", nargs="?", default=".", help="Workspace directory")
    parser.add_argument("--tex", action="append", default=[], help="Root .tex file(s) to scan")
    parser.add_argument("--bib", action="append", default=[], help="Explicit .bib file(s) to check")
    parser.add_argument(
        "--bib-only",
        action="store_true",
        help="Use only --bib files instead of augmenting discovered bibliographies",
    )
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="Treat zero discovered .tex files as ok instead of failing",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="Exit 1 on malformed DOI, incomplete fields, or unused keys",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    ns = parser.parse_args(argv)

    root = Path(ns.project_dir).resolve()
    tex_files = [Path(t) for t in ns.tex] if ns.tex else None
    bib_files = [Path(b) for b in ns.bib] if ns.bib else None
    report = check_bib(
        root,
        tex_files=tex_files,
        bib_files=bib_files,
        allow_empty=ns.allow_empty,
        bib_only=ns.bib_only,
        strict_warnings=ns.strict_warnings,
    )

    if ns.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"=== check_bib: {report['project_dir']} ===")
        for f in report["findings"]:
            print(f"  {f['status']:4s}  {f['reason']:<18s}  {f['location']}  {f['detail']}")
        c = report["counts"]
        print(f"RESULT: {c['PASS']} PASS, {c['WARN']} WARN, {c['FAIL']} FAIL")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
