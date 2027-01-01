"""Antigravity run_workflow script for parallel multi-angle claim auditing."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from typing import Any

VERDICT_RANK = {"WRONG": 3, "UNVERIFIABLE": 2, "OVERCLAIMED": 1, "SUPPORTED": 0}

ANGLE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "angle": {"type": "string"},
        "verdict": {
            "type": "string",
            "enum": ["SUPPORTED", "OVERCLAIMED", "WRONG", "UNVERIFIABLE"],
        },
        "weakest_supported_claim": {"type": "string"},
        "findings": {"type": "array", "items": {"type": "string"}},
        "vacuous_checks": {"type": "array", "items": {"type": "string"}},
        "missing_evidence": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "angle",
        "verdict",
        "weakest_supported_claim",
        "findings",
        "vacuous_checks",
        "missing_evidence",
    ],
}

ANGLES: tuple[tuple[str, str], ...] = (
    (
        "Computed-Object Ledger",
        "Build a left-to-right ledger mapping literal symbols constructed in code, "
        "actual mathematical restrictions proved/sampled, and nouns in the drafted claim. "
        "Flag any noun not literally constructed in code or any hand-assigned assumption.",
    ),
    (
        "Check-Body Falsifier",
        "Inspect every check body against its label and state the weakest statement that "
        "makes the body pass. Flag vacuous checks (true for every input of its type, "
        "evaluated where it cannot bite, or testing typing rather than mathematics).",
    ),
    (
        "Status and Circularity Auditor",
        "Audit the drafted claim's strength/status tag against project conventions, "
        "hunt circularity where the conclusion is assumed upstream, and list concrete "
        "missing evidence required to license the claim as drafted.",
    ),
)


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


def _pick_script(ws: Path, params: dict[str, Any], artifacts: list[str]) -> Path | None:
    explicit = params.get("script")
    candidates = [explicit] if isinstance(explicit, str) and explicit.strip() else []
    candidates.extend(a for a in artifacts if Path(a).suffix.lower() in {".py", ".sh", ".jl"})
    for raw in candidates:
        p = Path(raw)
        if not p.is_absolute():
            p = ws / p
        if p.is_file():
            return p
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
        raise ValueError(f"report_path must not overwrite input artifact: {resolved}")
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


params: dict[str, Any] = dict(args) if "args" in globals() and isinstance(args, dict) else {}
claim = str(params.get("claim") or "").strip()
raw_artifacts = params.get("artifacts")
if not claim:
    raise ValueError("audit_claim requires a non-empty 'claim' in Args")
if not isinstance(raw_artifacts, list) or not [a for a in raw_artifacts if isinstance(a, str) and a.strip()]:
    raise ValueError("audit_claim requires a non-empty 'artifacts' list in Args")
artifacts = [a.strip() for a in raw_artifacts if isinstance(a, str) and a.strip()]

conventions = str(params.get("conventions") or "AGENTS.md").strip()
model = str(params.get("model") or "pro").strip()
agent_type = str(params.get("agent_type") or "research").strip()
report_path_raw = str(params.get("report_path") or "").strip()

ws = _resolve_workspace().resolve()
plugin_root = _resolve_plugin_root(ws, params)

conv_expanded = os.path.expanduser(conventions)
conv_path = Path(conv_expanded) if Path(conv_expanded).is_absolute() else (ws / conv_expanded)
out_path: Path | None = None
if report_path_raw:
    protected_targets = {
        (
            Path(os.path.expanduser(a))
            if Path(os.path.expanduser(a)).is_absolute()
            else (ws / os.path.expanduser(a))
        ).resolve()
        for a in artifacts
    }
    if conv_path.is_file():
        protected_targets.add(conv_path.resolve())
    out_path = _resolve_report_path(ws, report_path_raw, protected_targets)

phase("Pre-filter")
gate_rc: int | None = None
gate_output = "gate_audit.sh not run (no script or plugin root)."
script_path = _pick_script(ws, params, artifacts)
gate_audit = (plugin_root / "skills" / "claim-audit" / "gate_audit.sh") if plugin_root else None
if script_path and gate_audit and gate_audit.is_file():
    proc = subprocess.run(
        ["bash", str(gate_audit), str(script_path)],
        cwd=str(ws),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    gate_rc = proc.returncode
    gate_output = (proc.stdout + proc.stderr).strip() or f"exit {gate_rc} (no output)"
    log(f"gate_audit.sh exit={gate_rc} on {script_path}")
else:
    log("Skipping gate_audit.sh pre-filter (script or plugin root unavailable)")

conv_line = f"- Conventions: {conventions}\n" if conv_path.is_file() else ""
artifacts_block = "\n".join(f"- {a}" for a in artifacts)

phase("Parallel adversarial audit")


def _build_angle_prompt(spec: tuple[str, str]) -> str:
    angle_name, instruction = spec
    return (
        f"You are an isolated, read-only claim auditor.\n"
        f"Assigned angle: {angle_name}\n"
        f"Task: {instruction}\n\n"
        f"Drafted claim verbatim:\n{claim}\n\n"
        f"Artifacts to inspect (read directly from disk):\n{artifacts_block}\n"
        f"{conv_line}\n"
        f"gate_audit.sh pre-filter (exit={gate_rc}):\n{gate_output[:4000]}\n\n"
        "Set field 'angle' to the assigned angle name. Do not invent facts or skip reading artifacts."
    )


angle_results = await parallel(
    ANGLES,
    lambda spec: agent(
        prompt=_build_angle_prompt(spec),
        schema=ANGLE_SCHEMA,
        role=spec[0],
        type_name=agent_type,
        model=model,
    ),
)

phase("Aggregate")
verdicts = []
for r in angle_results:
    raw_v = str(r.get("verdict") or "").strip()
    verdicts.append(raw_v if raw_v in VERDICT_RANK else "UNVERIFIABLE")
overall_verdict = max(verdicts, key=lambda v: VERDICT_RANK[v])
disagreement = len(set(verdicts)) > 1

lines = [
    "# Claim Audit Report",
    "",
    f"- **Drafted claim:** {_md_cell(claim)}",
    f"- **Overall verdict:** `{overall_verdict}`"
    + (" (DISAGREEMENT across angles; preserved below)" if disagreement else ""),
    f"- **gate_audit.sh exit:** `{gate_rc}`",
    "- **Artifacts:** " + ", ".join(f"`{a}`" for a in artifacts),
    "",
    "| Angle | Verdict | Weakest supported statement |",
    "|---|---|---|",
]
for item, norm_v in zip(angle_results, verdicts):
    lines.append(
        f"| {_md_cell(item.get('angle', ''))} | `{norm_v}` | "
        f"{_md_cell(item.get('weakest_supported_claim', ''))} |"
    )

for item, norm_v in zip(angle_results, verdicts):
    lines.extend(["", f"## {item.get('angle', 'Angle')} (`{norm_v}`)"])
    for label, key in (
        ("Findings", "findings"),
        ("Vacuous checks", "vacuous_checks"),
        ("Missing evidence", "missing_evidence"),
    ):
        entries = item.get(key) or []
        lines.append(f"### {label}")
        if entries:
            lines.extend(f"- {e}" for e in entries)
        else:
            lines.append("- none")

report_md = "\n".join(lines) + "\n"
written_report: str | None = None
if out_path is not None:
    _write_report_exclusive(out_path, report_md)
    written_report = str(out_path)
    log(f"Wrote claim audit report to {written_report}")

result: dict[str, Any] = {
    "claim": claim,
    "overall_verdict": overall_verdict,
    "disagreement": disagreement,
    "gate_audit_exit": gate_rc,
    "angles": angle_results,
    "report_path": written_report,
}
log(f"Overall verdict: {overall_verdict} (disagreement={disagreement})")
print(json.dumps(result, indent=2))
