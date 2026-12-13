"""Antigravity run_workflow script for parallel BibTeX and claim-grounding citation audits."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any

CITATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "key": {"type": "string"},
        "metadata_status": {
            "type": "string",
            "enum": ["VERIFIED", "LIKELY", "UNVERIFIED", "MISMATCH"],
        },
        "claim_support": {
            "type": "string",
            "enum": [
                "SUPPORTED",
                "UNSUPPORTED",
                "CONTRADICTED",
                "UNVERIFIABLE",
                "NOT_CHECKED",
            ],
        },
        "verified_source": {"type": "string"},
        "discrepancies": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string"},
    },
    "required": [
        "key",
        "metadata_status",
        "claim_support",
        "verified_source",
        "discrepancies",
        "notes",
    ],
}


def _md_cell(value: Any) -> str:
    return (
        str(value if value is not None else "")
        .replace("\r\n", " ")
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("`", "\\`")
        .replace("|", "\\|")
    )


def _md_code(value: Any, *, in_table: bool = True) -> str:
    text = (
        str(value if value is not None else "")
        .replace("\r\n", " ")
        .replace("\r", " ")
        .replace("\n", " ")
    )
    if in_table:
        text = text.replace("|", "\\|")
    if not text:
        return ""
    runs = [len(m.group(0)) for m in re.finditer(r"`+", text)]
    fence = "`" * (max(runs, default=0) + 1)
    if text.startswith("`") or text.endswith("`"):
        return f"{fence} {text} {fence}"
    return f"{fence}{text}{fence}"


def _resolve_workspace() -> Path:
    ws_tuple = globals().get("WORKSPACES")
    if isinstance(ws_tuple, (tuple, list)) and ws_tuple:
        return Path(str(ws_tuple[0]))
    return Path.cwd()


def _resolve_plugin_root(ws: Path, proj_dir: Path, params: dict[str, Any]) -> Path | None:
    explicit = params.get("plugin_root")
    if isinstance(explicit, str) and explicit.strip():
        p = Path(os.path.expanduser(explicit))
        return p if p.is_absolute() else (ws / p)
    file_var = globals().get("__file__")
    if isinstance(file_var, str) and file_var.strip():
        candidate = Path(file_var).resolve().parent.parent
        if (candidate / "plugin.json").is_file():
            return candidate
    roots_to_check: list[Path] = [proj_dir]
    if ws.resolve() != proj_dir.resolve():
        roots_to_check.append(ws)
    for base_root in roots_to_check:
        plugins_cfg = base_root / ".agents" / "plugins.json"
        if not plugins_cfg.is_file():
            continue
        try:
            data = json.loads(plugins_cfg.read_text(encoding="utf-8"))
            for entry in data.get("entries", []):
                if not isinstance(entry, dict) or entry.get("enabled", True) is not True:
                    continue
                include_only = entry.get("include_only")
                if include_only is not None and (
                    not isinstance(include_only, list) or "research-lit" not in include_only
                ):
                    continue
                raw_path = entry.get("path", "")
                if not isinstance(raw_path, str) or not raw_path.strip():
                    continue
                base = Path(os.path.expanduser(raw_path))
                if not base.is_absolute():
                    base = base_root / base
                for cand in (base / "research-lit", base):
                    if (cand / "plugin.json").is_file():
                        return cand
        except Exception:
            pass
    return None


params: dict[str, Any] = dict(args) if "args" in globals() and isinstance(args, dict) else {}
ws = _resolve_workspace()

raw_proj = str(params.get("project_dir") or ".").strip()
proj_expanded = os.path.expanduser(raw_proj)
proj_dir = Path(proj_expanded)
if not proj_dir.is_absolute():
    proj_dir = ws / proj_dir
if not proj_dir.is_dir():
    raise ValueError(f"project_dir does not exist: {proj_dir}")

raw_max_keys = params.get("max_keys")
max_keys = int(raw_max_keys) if raw_max_keys is not None else 15
if max_keys <= 0:
    raise ValueError("audit_citations requires max_keys >= 1")

conventions = str(params.get("conventions") or "AGENTS.md").strip()
conv_expanded = os.path.expanduser(conventions)
conv_path = Path(conv_expanded) if Path(conv_expanded).is_absolute() else (proj_dir / conv_expanded)
model = str(params.get("model") or "pro").strip()
agent_type = str(params.get("agent_type") or "self").strip()
report_path_raw = str(params.get("report_path") or "").strip()

out_path: Path | None = None
if report_path_raw:
    out_path = Path(os.path.expanduser(report_path_raw))
    if not out_path.is_absolute():
        out_path = proj_dir / out_path
    if out_path.exists() and out_path.is_dir():
        raise ValueError(f"report_path must be a file, not a directory: {out_path}")

raw_tex_files = params.get("tex_files")
if raw_tex_files is not None:
    if not isinstance(raw_tex_files, list) or any(
        not isinstance(t, str) or not t.strip() for t in raw_tex_files
    ):
        raise ValueError("audit_citations requires 'tex_files' to be a list of non-empty strings")
raw_bib_files = params.get("bib_files")
if raw_bib_files is not None:
    if not isinstance(raw_bib_files, list) or any(
        not isinstance(b, str) or not b.strip() for b in raw_bib_files
    ):
        raise ValueError("audit_citations requires 'bib_files' to be a list of non-empty strings")

plugin_root = _resolve_plugin_root(ws, proj_dir, params)
check_bib_script = (plugin_root / "scripts" / "check_bib.py") if plugin_root else None
if not check_bib_script or not check_bib_script.is_file():
    raise ValueError("Cannot locate plugins/research-lit/scripts/check_bib.py")

phase("BibTeX pre-filter")
cmd: list[str] = ["python3", str(check_bib_script), str(proj_dir), "--json"]
for raw_t in raw_tex_files or []:
    cmd.extend(["--tex", raw_t.strip()])
for raw_b in raw_bib_files or []:
    cmd.extend(["--bib", raw_b.strip()])

proc = subprocess.run(cmd, cwd=str(proj_dir), capture_output=True, text=True, timeout=30, check=False)
if not proc.stdout.strip():
    raise ValueError(f"check_bib.py produced no output (exit={proc.returncode}): {proc.stderr}")
bib_report: dict[str, Any] = json.loads(proc.stdout)
findings = list(bib_report.get("findings") or [])
if any(f.get("reason") == "MISSING_PROJECT_DIR" for f in findings):
    raise ValueError(f"project_dir does not exist: {proj_dir}")

if out_path is not None:
    protected = set()
    for rel in list(bib_report.get("tex_files") or []) + list(bib_report.get("bib_files") or []):
        p = Path(rel)
        protected.add((p if p.is_absolute() else (proj_dir / p)).resolve())
    if conv_path.is_file():
        protected.add(conv_path.resolve())
    if out_path.resolve() in protected:
        raise ValueError(f"report_path must not overwrite source or conventions: {out_path}")

grouped: dict[str, dict[str, Any]] = {}
for ctx in bib_report.get("cited_contexts") or []:
    if not isinstance(ctx, dict):
        continue
    k = str(ctx.get("key") or "").strip()
    if not k:
        continue
    if k not in grouped:
        grouped[k] = {
            "key": k,
            "bib_entry": ctx.get("bib_entry"),
            "contexts": [],
        }
    grouped[k]["contexts"].append(
        {"tex": ctx.get("tex"), "line": ctx.get("line"), "context": ctx.get("context")}
    )

selected_items = list(grouped.values())[:max_keys]
truncated_count = max(0, len(grouped) - len(selected_items))
log(
    f"check_bib found {len(grouped)} unique cited key(s), "
    f"auditing {len(selected_items)} (findings={len(findings)})"
)

phase("Parallel citation verification")


def _build_citation_prompt(item: dict[str, Any]) -> str:
    bib_json = json.dumps(item.get("bib_entry"), indent=2) if item.get("bib_entry") else "MISSING"
    ctx_lines = "\n".join(
        f"- {c.get('tex')}:{c.get('line')}: {c.get('context')}"
        for c in (item.get("contexts") or [])[:5]
    )
    conv_hint = f"\nConventions file: {conv_path}\n" if conv_path.is_file() else ""
    return (
        "You are a strict citation auditor. Read-only: do NOT edit any workspace files.\n"
        "Verify both bibliography existence/metadata AND attributed-claim grounding.\n"
        "Use Antigravity's scientific-literature skills (citation-checker, "
        "literature-search-openalex, literature-search-arxiv) when available, else search_web "
        "across at least two scholarly databases.\n\n"
        f"Citation key: {item['key']}\n"
        f"Local BibTeX entry:\n{bib_json}\n\n"
        f"Manuscript contexts citing this key:\n{ctx_lines}\n"
        f"{conv_hint}\n"
        "Never guess or extrapolate unverified DOIs, authors, or theorems. Set 'key' to "
        f"'{item['key']}'."
    )


verifications: list[dict[str, Any]] = []
if selected_items:
    verifications = await parallel(
        selected_items,
        lambda item: agent(
            prompt=_build_citation_prompt(item),
            schema=CITATION_SCHEMA,
            role=f"Verify {item['key']}",
            type_name=agent_type,
            model=model,
        ),
    )

phase("Report")
lines = [
    f"# Citation Audit: `{proj_dir}`",
    "",
    f"- **TeX files scanned:** {len(bib_report.get('tex_files') or [])}",
    f"- **BibTeX files scanned:** {len(bib_report.get('bib_files') or [])}",
    f"- **Unique keys audited:** {len(verifications)} / {len(grouped)} (cap={max_keys})",
    "",
    "## Offline BibTeX Findings",
    "",
]
if findings:
    lines.extend(["| Status | Reason | Key | Location | Detail |", "|---|---|---|---|---|"])
    for f in findings:
        lines.append(
            f"| {_md_code(f.get('status', ''))} | {_md_code(f.get('reason', ''))} | "
            f"{_md_code(f.get('key', ''))} | {_md_cell(f.get('location', ''))} | "
            f"{_md_cell(f.get('detail', ''))} |"
        )
else:
    lines.append("- none")

lines.extend(["", "## Verification Results", ""])
if verifications:
    lines.extend(
        [
            "| Key | Metadata | Claim Support | Verified Source | Notes |",
            "|---|---|---|---|---|",
        ]
    )
    normalized_verifications: list[dict[str, Any]] = []
    for item in verifications:
        meta_s = str(item.get("metadata_status") or "").strip() or "UNVERIFIED"
        claim_s = str(item.get("claim_support") or "").strip() or "NOT_CHECKED"
        row = dict(item, metadata_status=meta_s, claim_support=claim_s)
        normalized_verifications.append(row)
        lines.append(
            f"| {_md_code(row.get('key', ''))} | {_md_code(meta_s)} | "
            f"{_md_code(claim_s)} | {_md_cell(row.get('verified_source', ''))} | "
            f"{_md_cell(row.get('notes', ''))} |"
        )
    verifications = normalized_verifications

    for row in verifications:
        discrepancies = row.get("discrepancies") or []
        if discrepancies:
            lines.extend(["", f"### {_md_code(row.get('key', ''), in_table=False)} discrepancies"])
            lines.extend(f"- {_md_cell(d)}" for d in discrepancies)
else:
    lines.append("- no cited keys extracted")

if truncated_count > 0:
    lines.extend(["", f"## Not Checked", f"- {truncated_count} cited key(s) omitted due to max_keys={max_keys}."])

report_md = "\n".join(lines) + "\n"
written_report: str | None = None
if out_path is not None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report_md, encoding="utf-8")
    written_report = str(out_path)
    log(f"Wrote citation audit report to {written_report}")

result: dict[str, Any] = {
    "project_dir": str(proj_dir),
    "bib_ok": bool(bib_report.get("ok")),
    "findings_count": len(findings),
    "keys_total": len(grouped),
    "keys_audited": len(verifications),
    "findings": findings,
    "verifications": verifications,
    "report_path": written_report,
}
log(f"Audited {len(verifications)}/{len(grouped)} key(s); bib_ok={result['bib_ok']}")
print(json.dumps(result, indent=2))
