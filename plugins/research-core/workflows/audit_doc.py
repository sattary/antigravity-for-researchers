"""Antigravity run_workflow script for sweeping and verifying a research document."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from typing import Any

SWEEP_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "where": {"type": "string"},
                    "claim": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["id", "where", "claim", "evidence"],
            },
        }
    },
    "required": ["claims"],
}

CLAIM_VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "verdict": {
            "type": "string",
            "enum": [
                "SUPPORTED",
                "OVERCLAIMED",
                "UNSUPPORTED",
                "CONTRADICTED",
                "STALE",
                "UNVERIFIABLE",
                "QUESTION",
            ],
        },
        "type_as_written": {"type": "string"},
        "weakest_supported_statement": {"type": "string"},
        "safe_to_rely_on": {"type": "string"},
        "breaks": {"type": "array", "items": {"type": "string"}},
        "drift": {"type": "string"},
        "unstated_assumptions": {"type": "array", "items": {"type": "string"}},
        "not_checked": {"type": "string"},
    },
    "required": [
        "id",
        "verdict",
        "type_as_written",
        "weakest_supported_statement",
        "safe_to_rely_on",
        "breaks",
        "drift",
        "unstated_assumptions",
        "not_checked",
    ],
}


def _resolve_workspace() -> Path:
    ws_tuple = globals().get("WORKSPACES")
    if isinstance(ws_tuple, (tuple, list)) and ws_tuple:
        return Path(str(ws_tuple[0]))
    return Path.cwd()


def _md_cell(value: Any) -> str:
    return (
        str(value if value is not None else "")
        .replace("\r\n", " ")
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("|", "\\|")
    )


def _resolve_plugin_root(ws: Path, params: dict[str, Any]) -> Path | None:
    explicit = params.get("plugin_root")
    if isinstance(explicit, str) and explicit.strip():
        p = Path(os.path.expanduser(explicit))
        return p if p.is_absolute() else (ws / p)
    file_var = globals().get("__file__")
    if isinstance(file_var, str) and file_var.strip():
        candidate = Path(file_var).resolve().parent.parent
        if (candidate / "plugin.json").is_file():
            return candidate
    plugins_cfg = ws / ".agents" / "plugins.json"
    if plugins_cfg.is_file():
        try:
            data = json.loads(plugins_cfg.read_text(encoding="utf-8"))
            for entry in data.get("entries", []):
                if not isinstance(entry, dict) or entry.get("enabled", True) is not True:
                    continue
                include_only = entry.get("include_only")
                if include_only is not None and (
                    not isinstance(include_only, list) or "research-core" not in include_only
                ):
                    continue
                raw_path = entry.get("path", "")
                if not isinstance(raw_path, str) or not raw_path.strip():
                    continue
                base = Path(os.path.expanduser(raw_path))
                if not base.is_absolute():
                    base = ws / base
                for cand in (base / "research-core", base):
                    if (cand / "plugin.json").is_file():
                        return cand
        except Exception:
            pass
    return None


def _resolve_report_path(ws: Path, raw: str, protected: set[Path]) -> Path:
    """Validate a report path under ``<ws>/audits`` without overwriting anything."""
    ws_root = ws.resolve()
    audits_root = ws_root / "audits"
    if audits_root.is_symlink():
        raise ValueError(f"audits directory must not be a symlink: {audits_root}")
    resolved_audits = audits_root.resolve()
    if resolved_audits != audits_root:
        raise ValueError(f"audits directory resolves outside workspace root: {resolved_audits}")

    candidate = Path(os.path.expanduser(raw))
    if not candidate.is_absolute():
        candidate = ws_root / candidate
    resolved = candidate.resolve()
    if resolved == resolved_audits or resolved_audits not in resolved.parents:
        raise ValueError(f"report_path must be inside {resolved_audits} (got {resolved})")
    if candidate.is_symlink() or resolved.is_symlink():
        raise ValueError(f"report_path must not be a symlink: {resolved}")
    if resolved in protected:
        raise ValueError(f"report_path must not overwrite source or conventions: {resolved}")
    if resolved.exists():
        raise ValueError(f"report_path already exists; refusing to overwrite: {resolved}")
    return resolved


def _write_report_exclusive(out_path: Path, content: str) -> None:
    """Create a new report file exclusively, refusing existing paths and symlinks."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(out_path, flags, 0o644)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
    except Exception:
        try:
            out_path.unlink()
        except OSError:
            pass
        raise


def _git_doc_state(ws: Path, doc_path: Path) -> str:
    try:
        rel = doc_path.relative_to(ws).as_posix()
    except ValueError:
        rel = str(doc_path)
    try:
        last_log = subprocess.run(
            ["git", "log", "-1", "--format=%h %ad", "--date=short", "--", rel],
            cwd=str(ws),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", rel],
            cwd=str(ws),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        commit_info = last_log.stdout.strip() or "untracked"
        dirty_info = "dirty" if dirty.stdout.strip() else "clean"
        return f"{commit_info} ({dirty_info})"
    except (OSError, subprocess.SubprocessError):
        return "git state unavailable"


params: dict[str, Any] = dict(args) if "args" in globals() and isinstance(args, dict) else {}
raw_doc = str(params.get("doc_path") or "").strip()
if not raw_doc:
    raise ValueError("audit_doc requires 'doc_path' in Args")

ws = _resolve_workspace().resolve()
doc_expanded = os.path.expanduser(raw_doc)
doc_file = Path(doc_expanded)
if not doc_file.is_absolute():
    doc_file = ws / doc_file
if not doc_file.is_file():
    raise ValueError(f"doc_path does not exist: {doc_file}")

try:
    doc_rel = doc_file.relative_to(ws).as_posix()
except ValueError:
    doc_rel = str(doc_file)

conventions = str(params.get("conventions") or "AGENTS.md").strip()
conv_expanded = os.path.expanduser(conventions)
conv_path = Path(conv_expanded) if Path(conv_expanded).is_absolute() else (ws / conv_expanded)
raw_max_claims = params.get("max_claims")
max_claims = int(raw_max_claims) if raw_max_claims is not None else 5
if max_claims <= 0:
    raise ValueError("audit_doc requires max_claims >= 1")
model = str(params.get("model") or "pro").strip()
agent_type = str(params.get("agent_type") or "research").strip()
report_path_raw = str(params.get("report_path") or "").strip()
out_path: Path | None = None
if report_path_raw:
    protected = {doc_file.resolve()}
    if conv_path.is_file():
        protected.add(conv_path.resolve())
    out_path = _resolve_report_path(ws, report_path_raw, protected)
plugin_root = _resolve_plugin_root(ws, params)

phase("Lint pre-filter")
git_state = _git_doc_state(ws, doc_file)
lint_rc: int | None = None
lint_output = "doc_lint.sh not run (plugin root unavailable)."
doc_lint = (plugin_root / "skills" / "doc-audit" / "doc_lint.sh") if plugin_root else None
if doc_lint and doc_lint.is_file():
    proc = subprocess.run(
        ["bash", str(doc_lint), str(doc_file), "--root", str(ws)],
        cwd=str(ws),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    lint_rc = proc.returncode
    lint_output = (proc.stdout + proc.stderr).strip() or f"exit {lint_rc} (no output)"
    log(f"doc_lint.sh exit={lint_rc} on {doc_rel}")
    if lint_rc in (2, 3):
        raise ValueError(f"doc_lint.sh rejected {doc_rel} with exit {lint_rc}")
elif not doc_file.read_text(encoding="utf-8", errors="replace").strip():
    raise ValueError(f"doc_path is empty: {doc_rel}")

phase("Sweep claims")
provided_claims = params.get("claims")
if isinstance(provided_claims, list) and provided_claims:
    claims = [dict(c) for c in provided_claims[:max_claims] if isinstance(c, dict)]
else:
    sweep_prompt = (
        "You are a read-only document sweeper. Do not edit any files.\n"
        f"Read {doc_rel} and extract up to {max_claims} load-bearing claims verbatim "
        "(phrased as falsifiable sentences with exact line numbers or section labels).\n"
        "Use the doc_lint.sh pre-filter only as a locator:\n"
        f"{lint_output[:3000]}\n"
    )
    swept = await agent(
        prompt=sweep_prompt,
        schema=SWEEP_SCHEMA,
        role=f"Sweep {doc_rel}",
        type_name=agent_type,
        model=model,
    )
    raw_list = swept.get("claims") if isinstance(swept, dict) else []
    claims = [dict(c) for c in (raw_list or [])[:max_claims] if isinstance(c, dict)]

if not claims:
    raise ValueError(f"No claims extracted for {doc_rel}")

conv_note = f"Conventions path: {conventions}\n" if conv_path.is_file() else ""

phase("Parallel fresh-context verification")


def _build_claim_prompt(row: dict[str, Any]) -> str:
    ev = row.get("evidence") or []
    ev_lines = "\n".join(f"- {p}" for p in ev) if ev else "- (none cited; search repo read-only)"
    return (
        "You audit ONE claim of ONE document in isolation. Read-only: do not edit files.\n"
        "You were not given the caller's verdict or session narrative.\n\n"
        f"CLAIM (id={row.get('id', '')}): {row.get('claim', '')}\n"
        f"LOCATION: {doc_rel}:{row.get('where', '')}\n"
        f"{conv_note}"
        f"EVIDENCE PATHS:\n{ev_lines}\n\n"
        "Check quote fidelity, cited scripts/logs/outputs, sibling drift, and conventions. "
        "Do not manufacture findings; SUPPORTED is a valid result if evidence holds."
    )


audited_rows = await parallel(
    claims,
    lambda row: agent(
        prompt=_build_claim_prompt(row),
        schema=CLAIM_VERDICT_SCHEMA,
        role=f"Audit {row.get('id', 'claim')}",
        type_name=agent_type,
        model=model,
    ),
)

phase("Report")
claims_by_id = {str(c.get("id", "")): c for c in claims}
lines = [
    f"# Document Audit: `{doc_rel}`",
    "",
    f"- **Git state:** {git_state}",
    f"- **doc_lint.sh exit:** `{lint_rc}`",
    f"- **Claims audited:** {len(audited_rows)} (cap={max_claims})",
    "",
    "| id | where | verdict | type_as_written | safe_to_rely_on | weakest_supported_statement |",
    "|---|---|---|---|---|---|",
]
for row in audited_rows:
    cid = str(row.get("id", ""))
    where = str(claims_by_id.get(cid, {}).get("where", ""))
    norm_v = str(row.get("verdict") or "").strip() or "UNVERIFIABLE"
    lines.append(
        f"| {_md_cell(cid)} | {_md_cell(where)} | `{_md_cell(norm_v)}` | "
        f"{_md_cell(row.get('type_as_written', ''))} | {_md_cell(row.get('safe_to_rely_on', ''))} | "
        f"{_md_cell(row.get('weakest_supported_statement', ''))} |"
    )

for row in audited_rows:
    cid = str(row.get("id", ""))
    norm_v = str(row.get("verdict") or "").strip() or "UNVERIFIABLE"
    lines.extend(["", f"## {cid} (`{norm_v}`)"])
    lines.append(f"- **Drift:** {row.get('drift', 'none')}")
    lines.append(f"- **Not checked:** {row.get('not_checked', 'unspecified')}")
    breaks = row.get("breaks") or []
    lines.append("- **Breaks:** " + ("; ".join(str(b) for b in breaks) if breaks else "none"))
    assumptions = row.get("unstated_assumptions") or []
    lines.append(
        "- **Unstated assumptions:** "
        + ("; ".join(str(a) for a in assumptions) if assumptions else "none")
    )

report_md = "\n".join(lines) + "\n"
written_report: str | None = None
if out_path is not None:
    _write_report_exclusive(out_path, report_md)
    written_report = str(out_path)
    log(f"Wrote document audit report to {written_report}")

result: dict[str, Any] = {
    "doc_path": doc_rel,
    "git_state": git_state,
    "doc_lint_exit": lint_rc,
    "audited": audited_rows,
    "report_path": written_report,
}
log(f"Audited {len(audited_rows)} claim(s) in {doc_rel}")
print(json.dumps(result, indent=2))
