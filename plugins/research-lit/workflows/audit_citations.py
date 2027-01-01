"""Antigravity run_workflow script for deterministic and claim-grounding citation audits."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

CLAIM_SUPPORT_ENUM = (
    "SUPPORTED",
    "PARTIALLY_SUPPORTED",
    "UNSUPPORTED",
    "UNCERTAIN",
    "UNVERIFIED",
)
STRICT_CLAIM_FAILURES = frozenset({"UNSUPPORTED", "UNVERIFIED"})
MAX_CONTEXT_CHARS = 12000

CITATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "key": {"type": "string"},
        "claim_support": {
            "type": "string",
            "enum": list(CLAIM_SUPPORT_ENUM),
        },
        "evidence_source": {"type": "string"},
        "discrepancies": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string"},
    },
    "required": [
        "key",
        "claim_support",
        "evidence_source",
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


def _rel_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.name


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
        raise ValueError(f"report_path already exists, refusing to overwrite: {resolved}")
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


OK_DETERMINISTIC_STATUSES = frozenset({"VERIFIED", "YEAR_OFF_BY_ONE"})
LEGACY_VERDICT_FIELDS = ("metadata_status", "verified_source")
REQUIRED_VERDICT_FIELDS = (
    "key",
    "claim_support",
    "evidence_source",
    "discrepancies",
    "notes",
)
DET_REPORT_META_KEYS = frozenset(
    {"mode", "ok", "strict_ok", "bib_file", "bib_files", "root", "counts", "results", "entries"}
)


def _parse_json_output(text: str) -> Any:
    stripped = text.strip()
    if not stripped:
        raise ValueError("empty JSON output")
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("{")
        while start >= 0:
            try:
                value, _ = json.JSONDecoder().raw_decode(stripped[start:])
                return value
            except json.JSONDecodeError:
                start = stripped.find("{", start + 1)
        raise ValueError("could not parse JSON output")


def _extract_result_items(raw: Any) -> list[Any]:
    if raw is None:
        return []
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            raw = _parse_json_output(text)
        except ValueError:
            return []
    if isinstance(raw, list):
        return list(raw)
    if isinstance(raw, dict):
        for key in ("results", "entries"):
            value = raw.get(key)
            if isinstance(value, list):
                return list(value)
        if "key" in raw and ("status" in raw or "claim_support" in raw):
            return [raw]
        if not any(k in raw for k in DET_REPORT_META_KEYS):
            items: list[Any] = []
            for k, v in raw.items():
                if not isinstance(k, str):
                    continue
                if isinstance(v, str):
                    items.append({"key": k, "status": v})
                elif isinstance(v, dict):
                    item = dict(v)
                    item.setdefault("key", k)
                    items.append(item)
            return items
    return []


def _normalize_deterministic_item(item: Any) -> dict[str, Any] | None:
    if isinstance(item, str):
        item = {"key": "", "status": item}
    if not isinstance(item, dict):
        return None
    key_raw = item.get("key", item.get("id", ""))
    key = str(key_raw).strip() if key_raw is not None else ""
    status_raw = item.get("status", "")
    status = str(status_raw).strip().upper() if status_raw is not None else ""
    if not status:
        status = "NOT_CHECKED"
    normalized = dict(item)
    normalized["key"] = key
    normalized["status"] = status
    normalized["ok"] = status in OK_DETERMINISTIC_STATUSES
    normalized["strict_ok"] = status in OK_DETERMINISTIC_STATUSES
    normalized["detail"] = str(item.get("detail") or "")
    matched = item.get("matched_sources")
    if not isinstance(matched, list):
        matched = []
        sources = item.get("sources")
        if isinstance(sources, dict):
            matched = [
                str(name)
                for name, record in sources.items()
                if isinstance(record, dict) and record.get("found")
            ]
    normalized["matched_sources"] = [str(x) for x in matched]
    mismatches = item.get("mismatches")
    normalized["mismatches"] = mismatches if isinstance(mismatches, list) else []
    warnings = item.get("warnings")
    normalized["warnings"] = [str(w) for w in warnings] if isinstance(warnings, list) else []
    normalized["retracted"] = bool(
        item.get("retracted") or status == "RETRACTED"
    )
    bib_entry = item.get("bib_entry")
    normalized["bib_entry"] = bib_entry if isinstance(bib_entry, dict) else None
    return normalized


def _normalize_deterministic(raw: Any) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in _extract_result_items(raw):
        entry = _normalize_deterministic_item(item)
        if entry is not None:
            normalized.append(entry)
    return normalized


def _run_verify_refs_bib(
    script: Path,
    bib_rel: str,
    proj_dir: Path,
    *,
    offline: bool,
    no_cache: bool,
    cache_dir: str | None,
) -> Any:
    cmd = [sys.executable, "-B", str(script), "--bib", bib_rel, "--json"]
    if offline:
        cmd.append("--offline")
    if no_cache:
        cmd.append("--no-cache")
    if cache_dir:
        cmd.extend(["--cache-dir", cache_dir])
    proc = subprocess.run(
        cmd,
        cwd=str(proj_dir),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if not proc.stdout.strip():
        raise ValueError(
            f"verify_refs.py produced no output (exit={proc.returncode}): {proc.stderr}"
        )
    try:
        return _parse_json_output(proc.stdout)
    except ValueError as exc:
        raise ValueError(
            f"verify_refs.py produced invalid JSON (exit={proc.returncode}): "
            f"{proc.stderr}"
        ) from exc


def _normalized_claim_support(raw: Any) -> tuple[str, bool]:
    if not isinstance(raw, str):
        return "UNVERIFIED", False
    value = raw.strip()
    if value in CLAIM_SUPPORT_ENUM:
        return value, True
    return "UNVERIFIED", False


def _validate_verdict(
    raw: Any,
    expected_key: str,
    deterministic_status: str,
) -> tuple[dict[str, Any], list[str], bool]:
    errors: list[str] = []
    row: dict[str, Any] = {
        "key": expected_key,
        "claim_support": "UNVERIFIED",
        "evidence_source": "",
        "discrepancies": [],
        "notes": "",
        "deterministic_status": deterministic_status,
        "validation_errors": errors,
    }
    if raw is None:
        errors.append("missing auditor response")
        row["valid"] = False
        return row, errors, False
    if not isinstance(raw, dict):
        errors.append("auditor response is not an object")
        row["valid"] = False
        return row, errors, False

    legacy_present = [field for field in LEGACY_VERDICT_FIELDS if field in raw]
    if legacy_present:
        errors.append(
            "legacy fields are not accepted: " + ", ".join(legacy_present)
        )
    missing = [field for field in REQUIRED_VERDICT_FIELDS if field not in raw]
    if missing:
        errors.append("missing required fields: " + ", ".join(missing))

    raw_key = raw.get("key")
    if not isinstance(raw_key, str) or raw_key.strip() != expected_key:
        errors.append("key mismatch: auditor key does not match requested key")

    claim_value, claim_ok = _normalized_claim_support(raw.get("claim_support"))
    if not claim_ok:
        errors.append(
            "claim_support must be one of: " + ", ".join(CLAIM_SUPPORT_ENUM)
        )
    row["claim_support"] = claim_value

    evidence_source = raw.get("evidence_source")
    if not isinstance(evidence_source, str) or not evidence_source.strip():
        errors.append("evidence_source must be a non-empty string")
        row["evidence_source"] = ""
    else:
        row["evidence_source"] = evidence_source.strip()

    discrepancies = raw.get("discrepancies")
    if not isinstance(discrepancies, list) or any(
        not isinstance(item, str) for item in discrepancies
    ):
        errors.append("discrepancies must be a list of strings")
        if isinstance(discrepancies, list):
            row["discrepancies"] = [
                str(item) for item in discrepancies if item is not None
            ]
    else:
        row["discrepancies"] = list(discrepancies)

    notes = raw.get("notes")
    if not isinstance(notes, str):
        errors.append("notes must be a string")
        row["notes"] = "" if notes is None else str(notes)
    else:
        row["notes"] = notes

    valid = not errors
    row["valid"] = valid
    return row, errors, valid


params: dict[str, Any] = dict(args) if "args" in globals() and isinstance(args, dict) else {}
ws = _resolve_workspace().resolve()

raw_proj = str(params.get("project_dir") or ".").strip()
proj_expanded = os.path.expanduser(raw_proj)
proj_dir = Path(proj_expanded)
if not proj_dir.is_absolute():
    proj_dir = ws / proj_dir
proj_dir = proj_dir.resolve()
if not proj_dir.is_dir():
    raise ValueError(f"project_dir does not exist: {proj_dir}")

raw_max_keys = params.get("max_keys")
if isinstance(raw_max_keys, bool):
    raise ValueError("audit_citations requires max_keys >= 1")
try:
    max_keys = int(raw_max_keys) if raw_max_keys is not None else 15
except (TypeError, ValueError) as exc:
    raise ValueError("audit_citations requires max_keys >= 1") from exc
if max_keys <= 0:
    raise ValueError("audit_citations requires max_keys >= 1")

conventions = str(params.get("conventions") or "AGENTS.md").strip()
conv_expanded = os.path.expanduser(conventions)
conv_path = Path(conv_expanded) if Path(conv_expanded).is_absolute() else (proj_dir / conv_expanded)
model = str(params.get("model") or "pro").strip()
agent_type = str(params.get("agent_type") or "self").strip()
report_path_raw = str(params.get("report_path") or "").strip()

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

offline = bool(params.get("offline", False))
no_cache = bool(params.get("no_cache", params.get("no-cache", False)))
raw_cache_dir = params.get("cache_dir", params.get("cache-dir"))
cache_dir: str | None = None
if raw_cache_dir is not None:
    if not isinstance(raw_cache_dir, str) or not raw_cache_dir.strip():
        raise ValueError("audit_citations requires 'cache_dir' to be a non-empty string")
    cache_path = Path(os.path.expanduser(raw_cache_dir.strip()))
    if not cache_path.is_absolute():
        cache_path = ws / cache_path
    cache_dir = str(cache_path)

plugin_root = _resolve_plugin_root(ws, proj_dir, params)
check_bib_script = (plugin_root / "scripts" / "check_bib.py") if plugin_root else None
if not check_bib_script or not check_bib_script.is_file():
    raise ValueError("Cannot locate plugins/research-lit/scripts/check_bib.py")

raw_verify_script = params.get("verify_refs_script")
if raw_verify_script is not None:
    if not isinstance(raw_verify_script, str) or not raw_verify_script.strip():
        raise ValueError("audit_citations requires 'verify_refs_script' to be a non-empty string")
    verify_refs_script = Path(os.path.expanduser(raw_verify_script.strip()))
    if not verify_refs_script.is_absolute():
        verify_refs_script = ws / verify_refs_script
else:
    reference_plugin_root = plugin_root
    if not reference_plugin_root:
        raise ValueError("Cannot locate plugins/research-lit/scripts/verify_refs.py")
    verify_refs_script = reference_plugin_root / "scripts" / "verify_refs.py"
if not verify_refs_script.is_file():
    raise ValueError(f"Cannot locate verify_refs.py at {verify_refs_script}")

phase("BibTeX pre-filter")
cmd: list[str] = [sys.executable, "-B", str(check_bib_script), str(proj_dir), "--json"]
for raw_t in raw_tex_files or []:
    cmd.extend(["--tex", raw_t.strip()])
for raw_b in raw_bib_files or []:
    cmd.extend(["--bib", raw_b.strip()])

proc = subprocess.run(
    cmd,
    cwd=str(proj_dir),
    capture_output=True,
    text=True,
    timeout=60,
    check=False,
)
if not proc.stdout.strip():
    raise ValueError(f"check_bib.py produced no output (exit={proc.returncode}): {proc.stderr}")
try:
    bib_report: Any = json.loads(proc.stdout)
except json.JSONDecodeError as exc:
    raise ValueError(f"check_bib.py produced invalid JSON: {proc.stderr}") from exc
if not isinstance(bib_report, dict):
    raise ValueError("check_bib.py JSON output must be an object")
findings = list(bib_report.get("findings") or [])
if any(
    isinstance(f, dict) and f.get("reason") == "MISSING_PROJECT_DIR" for f in findings
):
    raise ValueError(f"project_dir does not exist: {proj_dir}")

out_path: Path | None = None
if report_path_raw:
    protected: set[Path] = set()
    for rel in list(bib_report.get("tex_files") or []) + list(bib_report.get("bib_files") or []):
        if not isinstance(rel, str) or not rel.strip():
            continue
        p = Path(rel)
        protected.add((p if p.is_absolute() else (proj_dir / p)).resolve())
    if conv_path.is_file():
        protected.add(conv_path.resolve())
    out_path = _resolve_report_path(ws, report_path_raw, protected)

phase("Deterministic reference verification")
injected = False
raw_deterministic: Any = None
if "verify_results" in params:
    raw_deterministic = params.get("verify_results")
    injected = True
elif "deterministic_evidence" in params:
    raw_deterministic = params.get("deterministic_evidence")
    injected = True

deterministic_results: list[dict[str, Any]] = []
if injected:
    deterministic_results = _normalize_deterministic(raw_deterministic)
    log(f"Using injected deterministic evidence ({len(deterministic_results)} entries)")
else:
    raw_items: list[Any] = []
    for bib_rel in bib_report.get("bib_files") or []:
        if not isinstance(bib_rel, str) or not bib_rel.strip():
            continue
        raw_output = _run_verify_refs_bib(
            verify_refs_script,
            bib_rel.strip(),
            proj_dir,
            offline=offline,
            no_cache=no_cache,
            cache_dir=cache_dir,
        )
        raw_items.extend(_extract_result_items(raw_output))
    deterministic_results = _normalize_deterministic(raw_items)
    log(f"Deterministic verifier checked {len(deterministic_results)} entries")

deterministic_by_key: dict[str, dict[str, Any]] = {}
for det_item in deterministic_results:
    key = det_item.get("key", "")
    if key and key not in deterministic_by_key:
        deterministic_by_key[key] = det_item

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
            "nocite": False,
        }
    elif grouped[k].get("bib_entry") is None and ctx.get("bib_entry") is not None:
        grouped[k]["bib_entry"] = ctx.get("bib_entry")
    grouped[k]["contexts"].append(
        {"tex": ctx.get("tex"), "line": ctx.get("line"), "context": ctx.get("context")}
    )

bib_keys = sorted(str(k).strip() for k in (bib_report.get("bib_keys") or []) if str(k).strip())
nocite_keys = sorted(
    str(k).strip() for k in (bib_report.get("nocite_keys") or []) if str(k).strip()
)
nocite_star = bool(bib_report.get("nocite_star"))
for k in nocite_keys:
    if k not in grouped:
        det_item = deterministic_by_key.get(k)
        grouped[k] = {
            "key": k,
            "bib_entry": det_item.get("bib_entry") if det_item else None,
            "contexts": [],
            "nocite": True,
        }
if nocite_star:
    for k in bib_keys:
        if k not in grouped:
            det_item = deterministic_by_key.get(k)
            grouped[k] = {
                "key": k,
                "bib_entry": det_item.get("bib_entry") if det_item else None,
                "contexts": [],
                "nocite": True,
            }

all_items = list(grouped.values())
selected_items = all_items[:max_keys]
omitted_items = all_items[max_keys:]
truncated_count = len(omitted_items)
log(
    f"check_bib found {len(grouped)} unique key(s), "
    f"auditing {len(selected_items)} (findings={len(findings)})"
)

phase("Parallel citation verification")


def _build_citation_prompt(item: dict[str, Any]) -> str:
    key = item["key"]
    det_item = deterministic_by_key.get(key)
    if det_item is not None:
        det_json = json.dumps(det_item, indent=2, ensure_ascii=False, default=str)
    else:
        det_json = "null (no deterministic evidence found for this key)"
    bib_json = (
        json.dumps(item.get("bib_entry"), indent=2, ensure_ascii=False)
        if item.get("bib_entry")
        else "MISSING"
    )
    ctx_lines: list[str] = []
    for ctx in item.get("contexts") or []:
        text = str(ctx.get("context") or "")
        if len(text) > MAX_CONTEXT_CHARS:
            text = text[:MAX_CONTEXT_CHARS] + " [truncated]"
        ctx_lines.append(f"- {ctx.get('tex')}:{ctx.get('line')}: {text}")
    if ctx_lines:
        ctx_block = "\n".join(ctx_lines)
    else:
        ctx_block = "(no manuscript context, bibliography-only via \\nocite)"
    conv_hint = f"\nConventions file: {conv_path}\n" if conv_path.is_file() else ""
    return (
        "You are a strict citation claim-grounding auditor. Read-only: do NOT edit any "
        "workspace files.\n"
        "Deterministic reference verification evidence (AUTHORITATIVE for existence, "
        "metadata agreement, consensus, and retraction status):\n"
        f"{det_json}\n\n"
        "Treat the deterministic evidence as authoritative. Do NOT re-verify or override "
        "existence, metadata, or retraction findings. Your only task is claim entailment: "
        "judge whether the manuscript context(s) attributed to this key are supported by "
        "the cited work, using the local BibTeX entry, the contexts, the deterministic "
        "evidence, and content of the cited work when available.\n"
        "Return only the schema fields: key, claim_support, evidence_source, discrepancies, "
        "notes. Do not return any fields beyond this schema. "
        "claim_support must be one of SUPPORTED, PARTIALLY_SUPPORTED, UNSUPPORTED, "
        "UNCERTAIN, UNVERIFIED. evidence_source must be a non-empty string describing the "
        "grounding source for the claim verdict, not a re-verification of metadata.\n\n"
        f"Citation key: {key}\n"
        f"Local BibTeX entry:\n{bib_json}\n\n"
        f"Manuscript contexts citing this key:\n{ctx_block}\n"
        f"{conv_hint}\n"
        "Never guess or extrapolate unverified claims, DOIs, authors, or theorems. Set "
        f"'key' exactly to '{key}'."
    )


raw_verifications: list[Any] = []
if selected_items:
    parallel_output = await parallel(
        selected_items,
        lambda item: agent(
            prompt=_build_citation_prompt(item),
            schema=CITATION_SCHEMA,
            role=f"Verify {item['key']}",
            type_name=agent_type,
            model=model,
        ),
    )
    if parallel_output is None:
        raw_verifications = []
    elif isinstance(parallel_output, (list, tuple)):
        raw_verifications = list(parallel_output)
    elif isinstance(parallel_output, str):
        raw_verifications = [parallel_output]
    else:
        try:
            raw_verifications = list(parallel_output)
        except TypeError:
            raw_verifications = [parallel_output]

verifications: list[dict[str, Any]] = []
validation_errors: list[str] = []
for idx, item in enumerate(selected_items):
    key = item["key"]
    det_item = deterministic_by_key.get(key)
    det_status = str(det_item.get("status", "NOT_CHECKED")) if det_item else "NOT_CHECKED"
    raw_verdict = raw_verifications[idx] if idx < len(raw_verifications) else None
    row, errs, _valid = _validate_verdict(raw_verdict, key, det_status)
    verifications.append(row)
    for err in errs:
        validation_errors.append(f"{key}: {err}")

keys_audited = sum(
    1
    for idx in range(len(selected_items))
    if idx < len(raw_verifications) and raw_verifications[idx] is not None
)

strict_failures: list[str] = []
warnings: list[str] = []
bib_ok = bool(bib_report.get("ok"))
if not bib_ok:
    strict_failures.append("BibTeX pre-filter reported FAIL findings")
deterministic_statuses: dict[str, str] = {}
for det_item in deterministic_results:
    key = det_item["key"]
    status = det_item["status"]
    if key:
        deterministic_statuses[key] = status
    if status not in OK_DETERMINISTIC_STATUSES:
        strict_failures.append(f"{key or '<unknown>'}: deterministic status {status}")
    if status == "YEAR_OFF_BY_ONE":
        warnings.append(f"{key}: publication year off by one")
for item in selected_items:
    key = item["key"]
    if key not in deterministic_by_key:
        strict_failures.append(f"{key}: missing deterministic evidence")
for err in validation_errors:
    strict_failures.append(f"validation: {err}")
for row in verifications:
    key = row["key"]
    if row["claim_support"] in STRICT_CLAIM_FAILURES:
        strict_failures.append(f"{key}: claim_support is {row['claim_support']}")
if truncated_count > 0:
    strict_failures.append(
        f"{truncated_count} key(s) omitted due to max_keys={max_keys}"
    )
deterministic_ok = all(
    item["status"] in OK_DETERMINISTIC_STATUSES for item in deterministic_results
)

phase("Report")
rel_proj = _rel_path(proj_dir, ws)
lines = [
    f"# Citation Audit: {_md_code(rel_proj, in_table=False)}",
    "",
    f"- **TeX files scanned:** {len(bib_report.get('tex_files') or [])}",
    f"- **BibTeX files scanned:** {len(bib_report.get('bib_files') or [])}",
    f"- **Unique keys audited:** {keys_audited} / {len(grouped)} (cap={max_keys})",
    f"- **Deterministic entries checked:** {len(deterministic_results)}",
    "",
    "## Offline BibTeX Findings",
    "",
]
if findings:
    lines.extend(["| Status | Reason | Key | Location | Detail |", "|---|---|---|---|---|"])
    for f in findings:
        if not isinstance(f, dict):
            continue
        lines.append(
            f"| {_md_code(f.get('status', ''))} | {_md_code(f.get('reason', ''))} | "
            f"{_md_code(f.get('key', ''))} | {_md_cell(f.get('location', ''))} | "
            f"{_md_cell(f.get('detail', ''))} |"
        )
else:
    lines.append("- none")

lines.extend(["", "## Deterministic Verification", ""])
if deterministic_results:
    lines.extend(
        [
            "| Key | Status | Matched Sources | Detail |",
            "|---|---|---|---|",
        ]
    )
    for det_item in deterministic_results:
        sources_text = ", ".join(det_item.get("matched_sources") or [])
        detail_text = det_item.get("detail", "")
        if det_item.get("retracted"):
            detail_text = f"{detail_text} (retracted)"
        lines.append(
            f"| {_md_code(det_item.get('key', ''))} | "
            f"{_md_code(det_item.get('status', ''))} | "
            f"{_md_cell(sources_text)} | {_md_cell(detail_text)} |"
        )
else:
    lines.append("- no deterministic verification results")

lines.extend(["", "## Nocite Entries", ""])
if nocite_star:
    lines.append(
        f"- `\\nocite{{*}}` includes all {len(bib_keys)} bibliography key(s)."
    )
for k in nocite_keys:
    lines.append(f"- {_md_code(k, in_table=False)}")
if not nocite_star and not nocite_keys:
    lines.append("- none")

lines.extend(["", "## Verification Results", ""])
if verifications:
    lines.extend(
        [
            "| Key | Claim Support | Evidence Source | Notes |",
            "|---|---|---|---|",
        ]
    )
    for row in verifications:
        lines.append(
            f"| {_md_code(row.get('key', ''))} | "
            f"{_md_code(row.get('claim_support', ''))} | "
            f"{_md_cell(row.get('evidence_source', ''))} | "
            f"{_md_cell(row.get('notes', ''))} |"
        )
    for row in verifications:
        display_discrepancies = list(row.get("discrepancies") or [])
        display_discrepancies.extend(
            f"validation: {err}" for err in row.get("validation_errors") or []
        )
        if display_discrepancies:
            lines.extend(
                ["", f"### {_md_code(row.get('key', ''), in_table=False)} discrepancies"]
            )
            lines.extend(f"- {_md_cell(d)}" for d in display_discrepancies)
else:
    lines.append("- no cited keys extracted")

if truncated_count > 0:
    lines.extend(
        ["", "## Not Checked", f"- {truncated_count} key(s) omitted due to max_keys={max_keys}."]
    )
    for item in omitted_items:
        lines.append(f"- {_md_code(item.get('key', ''), in_table=False)}")

report_md = "\n".join(lines) + "\n"
written_report: str | None = None
if out_path is not None:
    _write_report_exclusive(out_path, report_md)
    written_report = _rel_path(out_path, ws)
    log(f"Wrote citation audit report to {written_report}")

strict_ok = not strict_failures
result: dict[str, Any] = {
    "ok": strict_ok,
    "strict_ok": strict_ok,
    "project_dir": rel_proj,
    "bib_ok": bib_ok,
    "no_tex_found": bool(bib_report.get("no_tex_found")),
    "findings_count": len(findings),
    "keys_total": len(grouped),
    "keys_audited": keys_audited,
    "keys_omitted": truncated_count,
    "deterministic_ok": deterministic_ok,
    "deterministic_checked": len(deterministic_results),
    "deterministic_results": deterministic_results,
    "deterministic": deterministic_results,
    "deterministic_statuses": deterministic_statuses,
    "findings": findings,
    "verifications": verifications,
    "validation_errors": validation_errors,
    "errors": strict_failures,
    "warnings": warnings,
    "nocite_keys": nocite_keys,
    "nocite_star": nocite_star,
    "bib_keys": bib_keys,
    "tex_files": list(bib_report.get("tex_files") or []),
    "bib_files": list(bib_report.get("bib_files") or []),
    "report_path": written_report,
}
log(
    f"Audited {keys_audited}/{len(grouped)} key(s), bib_ok={result['bib_ok']}, "
    f"ok={result['ok']}"
)
print(json.dumps(result, indent=2))
