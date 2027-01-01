#!/usr/bin/env python3
"""Workspace diagnostic check for Antigravity research repositories."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
KNOWN_PACKS: tuple[str, ...] = ("research-core", "research-experiments", "research-lit")
AGENTS_WARN_BYTES = 20000
AGENTS_CAP_BYTES = 24000
BUGS_WARN_BYTES = 16000
STUB_MARKERS = ("[Project Name]", "[Author Name]", "[One paragraph:")


def _finding(name: str, status: str, detail: str, fix: str = "") -> dict[str, str]:
    return {"name": name, "status": status, "detail": detail, "fix": fix}


def _resolve_entry_path(raw: str, project_dir: Path) -> Path:
    p = Path(os.path.expanduser(raw))
    return p if p.is_absolute() else (project_dir / p)


def _order_packs(packs: set[str] | list[str]) -> list[str]:
    unique = set(packs)
    ordered = ["research-core"] if "research-core" in unique else []
    ordered.extend(sorted(unique - {"research-core"}))
    return ordered


def _detect_entry_packs(base: Path) -> set[str]:
    manifest = base / "plugin.json"
    if manifest.is_file():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except Exception:
            return set()
        if isinstance(data, dict) and isinstance(data.get("name"), str) and data["name"].strip():
            return {data["name"].strip()}
        return set()
    if not base.is_dir():
        return set()
    found: set[str] = set()
    for child in sorted(base.iterdir()):
        if not child.is_dir():
            continue
        child_manifest = child / "plugin.json"
        if not child_manifest.is_file():
            continue
        try:
            data = json.loads(child_manifest.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        if isinstance(data.get("name"), str) and data["name"].strip():
            found.add(data["name"].strip())
        else:
            found.add(child.name)
    return found


def _global_config_path() -> Path:
    return Path(os.path.expanduser("~/.gemini/config/plugins.json"))


def _within_root(base: Path, root: Path) -> bool:
    try:
        base.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def _load_plugins_json(path: Path, label: str) -> tuple[dict[str, Any] | None, str | None]:
    if path.is_symlink() and not path.exists():
        return None, f"{label} is a broken symlink"
    if not path.is_file():
        return None, f"{label} is not a regular file"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"invalid JSON in {label} ({exc})"
    if not isinstance(data, dict):
        return None, f"{label} must be a JSON object"
    return data, None


def _evaluate_plugins_data(
    data: dict[str, Any],
    resolve_root: Path,
    workspace_root: Path,
    check_escape: bool,
    source: str,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "error": None,
        "escapes": [],
        "missing": [],
        "invalid_include_only": False,
        "unresolved": [],
        "packs": set(),
        "has_core": False,
    }
    entries = data.get("entries")
    if not isinstance(entries, list) or not entries:
        result["error"] = f"{source} has no entries list"
        return result
    for entry in entries:
        if not isinstance(entry, dict):
            result["missing"].append("<invalid entry>")
            continue
        if entry.get("enabled", True) is not True:
            continue
        raw_path = entry.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            result["missing"].append("<invalid entry>")
            continue
        base = _resolve_entry_path(raw_path, resolve_root)
        if check_escape and not _within_root(base, workspace_root):
            result["escapes"].append(raw_path)
            continue
        if not base.exists():
            result["missing"].append(raw_path)
            continue
        avail = _detect_entry_packs(base)
        include_only = entry.get("include_only")
        entry_has_core = False
        if include_only is not None:
            if not isinstance(include_only, list) or any(
                not isinstance(p, str) or not p.strip() for p in include_only
            ):
                result["invalid_include_only"] = True
                continue
            for raw_pack in include_only:
                pack = raw_pack.strip()
                if pack in avail:
                    result["packs"].add(pack)
                    if pack == "research-core":
                        entry_has_core = True
                elif pack not in result["unresolved"]:
                    result["unresolved"].append(pack)
        else:
            result["packs"].update(avail)
            entry_has_core = "research-core" in avail
        if entry_has_core:
            for rc_dir in (base / "research-core", base):
                if (rc_dir / "plugin.json").is_file() and (rc_dir / "hooks.json").is_file():
                    result["has_core"] = True
    return result


def _validate_prospective(
    data: dict[str, Any],
    workspace_root: Path,
    is_global: bool,
) -> str | None:
    resolve_root = Path(os.path.expanduser("~")).resolve() if is_global else workspace_root
    result = _evaluate_plugins_data(
        data,
        resolve_root,
        workspace_root,
        not is_global,
        str(_global_config_path()) if is_global else ".agents/plugins.json",
    )
    if result["error"]:
        return str(result["error"])
    if result["escapes"]:
        return f"path escapes workspace root: {', '.join(result['escapes'])}"
    if result["missing"]:
        return f"missing entry path(s): {', '.join(result['missing'])}"
    if result["invalid_include_only"]:
        return "malformed include_only in plugins.json"
    if not result["has_core"]:
        return "no enabled entry resolves research-core/plugin.json and hooks.json"
    return None


def _inspect_plugins_json(project_dir: Path) -> tuple[dict[str, str], list[str]]:
    root = project_dir.resolve()
    ws_cfg = project_dir / ".agents" / "plugins.json"
    global_cfg = _global_config_path()
    global_root = Path(os.path.expanduser("~")).resolve()
    ws_present = ws_cfg.exists() or ws_cfg.is_symlink()
    global_present = global_cfg.exists() or global_cfg.is_symlink()

    ws_data: dict[str, Any] | None = None
    ws_error: str | None = None
    if ws_present:
        ws_data, ws_error = _load_plugins_json(ws_cfg, ".agents/plugins.json")
    global_data: dict[str, Any] | None = None
    global_error: str | None = None
    if global_present:
        global_data, global_error = _load_plugins_json(global_cfg, str(global_cfg))

    ws_result = (
        _evaluate_plugins_data(ws_data, root, root, True, ".agents/plugins.json")
        if ws_data is not None
        else None
    )
    global_result = (
        _evaluate_plugins_data(global_data, global_root, global_root, False, str(global_cfg))
        if global_data is not None
        else None
    )
    active_set: set[str] = set()
    unresolved_packs: list[str] = []
    invalid_include_only = False
    has_research_core = False
    if ws_result is not None:
        active_set.update(ws_result["packs"])
        unresolved_packs.extend(ws_result["unresolved"])
        invalid_include_only = invalid_include_only or ws_result["invalid_include_only"]
        has_research_core = has_research_core or ws_result["has_core"]
    if global_result is not None:
        active_set.update(global_result["packs"])
        for pack in global_result["unresolved"]:
            if pack not in unresolved_packs:
                unresolved_packs.append(pack)
        invalid_include_only = invalid_include_only or global_result["invalid_include_only"]
        has_research_core = has_research_core or global_result["has_core"]
    active_packs = _order_packs(active_set)

    if ws_error:
        return (
            _finding(
                "plugins.json",
                "FAIL",
                ws_error,
                "Fix JSON syntax in .agents/plugins.json or re-run scripts/bootstrap.sh --vendor.",
            ),
            active_packs,
        )
    if ws_result is not None and ws_result["error"]:
        return (
            _finding(
                "plugins.json",
                "FAIL",
                str(ws_result["error"]),
                "Add an entries array pointing to plugins, or re-run scripts/bootstrap.sh.",
            ),
            active_packs,
        )
    if ws_result is not None and ws_result["escapes"]:
        return (
            _finding(
                "plugins.json",
                "FAIL",
                "entry path escapes workspace root: " + ", ".join(ws_result["escapes"]),
                "Re-register plugins globally with scripts/bootstrap.sh, or vendor them into the workspace with scripts/bootstrap.sh --vendor.",
            ),
            active_packs,
        )
    if ws_result is not None and ws_result["missing"]:
        return (
            _finding(
                "plugins.json",
                "FAIL",
                f"missing entry path(s): {', '.join(ws_result['missing'])}",
                "Point .agents/plugins.json entries[].path to an existing plugins/ directory, or re-run scripts/bootstrap.sh --vendor.",
            ),
            active_packs,
        )
    if global_error:
        return (
            _finding(
                "plugins.json",
                "FAIL",
                global_error,
                f"Fix JSON syntax in {global_cfg} or re-run scripts/bootstrap.sh.",
            ),
            active_packs,
        )
    if global_result is not None and global_result["error"]:
        return (
            _finding(
                "plugins.json",
                "FAIL",
                str(global_result["error"]),
                f"Add an entries array to {global_cfg} or re-run scripts/bootstrap.sh.",
            ),
            active_packs,
        )
    if not ws_present and not global_present:
        return (
            _finding(
                "plugins.json",
                "FAIL",
                "missing .agents/plugins.json",
                "Re-run scripts/bootstrap.sh to register plugins globally, or run scripts/bootstrap.sh --vendor for a workspace-local config.",
            ),
            active_packs,
        )
    if invalid_include_only:
        return (
            _finding(
                "plugins.json",
                "FAIL",
                "invalid include_only list in plugins.json",
                "Set include_only to a JSON list of non-empty pack name strings.",
            ),
            active_packs,
        )
    if not has_research_core:
        return (
            _finding(
                "plugins.json",
                "FAIL",
                "no enabled entry resolves research-core/plugin.json and hooks.json",
                "Include 'research-core' in include_only and verify the plugin directory path.",
            ),
            active_packs,
        )
    if unresolved_packs:
        known_unresolved = [p for p in unresolved_packs if p in KNOWN_PACKS]
        if known_unresolved:
            fix_hint = (
                f"Run doctor.py --disable-pack {known_unresolved[0]}, remove unresolved packs "
                "from include_only, or fix the entry path."
            )
        else:
            fix_hint = "Remove unknown pack name(s) from include_only in .agents/plugins.json or fix the entry path."
        return (
            _finding(
                "plugins.json",
                "WARN",
                f"unresolved pack(s) in include_only: {', '.join(unresolved_packs)}",
                fix_hint,
            ),
            active_packs,
        )
    sources: list[str] = []
    if ws_result is not None:
        sources.append(".agents/plugins.json")
    if global_result is not None:
        sources.append("~/.gemini/config/plugins.json")
    return (
        _finding(
            "plugins.json",
            "PASS",
            f"{' + '.join(sources)} active packs: {', '.join(active_packs)}",
        ),
        active_packs,
    )


def check_plugins_json(project_dir: Path) -> dict[str, str]:
    finding, _ = _inspect_plugins_json(project_dir)
    return finding


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    target = path.resolve() if path.exists() else path
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def update_packs(
    project_dir: Path,
    enable: list[str],
    disable: list[str],
) -> tuple[int, dict[str, Any]]:
    """Enable or disable known packs in the active workspace or global config."""
    req_enable = list(dict.fromkeys(enable))
    req_disable = list(dict.fromkeys(disable))

    unknown = [p for p in req_enable + req_disable if p not in KNOWN_PACKS]
    if unknown:
        return 2, {"ok": False, "error": f"unknown pack(s): {', '.join(unknown)}"}

    overlap = [p for p in req_enable if p in req_disable]
    if overlap:
        return 2, {"ok": False, "error": f"conflicting enable/disable for: {', '.join(overlap)}"}

    if "research-core" in req_disable:
        return 2, {"ok": False, "error": "research-core is required and cannot be disabled"}

    root = project_dir.resolve()
    if not root.is_dir():
        return 1, {"ok": False, "project_dir": str(root), "error": f"directory does not exist: {root}"}

    agents_dir = root / ".agents"
    if agents_dir.exists() and not agents_dir.is_dir():
        return 1, {
            "ok": False,
            "project_dir": str(root),
            "error": f"{agents_dir} exists and is not a directory",
        }
    ws_cfg = agents_dir / "plugins.json"
    global_root = Path(os.path.expanduser("~")).resolve()
    global_cfg = _global_config_path()

    if ws_cfg.exists() or ws_cfg.is_symlink():
        if not ws_cfg.is_file():
            return 1, {
                "ok": False,
                "project_dir": str(root),
                "error": f"{ws_cfg} exists and is not a regular file",
            }
        target = ws_cfg
        base_root = root
        is_global = False
        creating = False
    elif global_cfg.exists() or global_cfg.is_symlink():
        if not global_cfg.is_file():
            return 1, {
                "ok": False,
                "project_dir": str(root),
                "error": f"{global_cfg} exists and is not a regular file",
            }
        target = global_cfg
        base_root = global_root
        is_global = True
        creating = False
    else:
        if req_disable:
            return 1, {"ok": False, "project_dir": str(root), "error": "missing .agents/plugins.json"}
        target = global_cfg
        base_root = global_root
        is_global = True
        creating = True

    if creating:
        plugins_parent = PLUGIN_ROOT.parent
        desired = _order_packs({"research-core", *req_enable})
        missing = [p for p in desired if not (plugins_parent / p / "plugin.json").is_file()]
        if missing:
            return 1, {
                "ok": False,
                "project_dir": str(root),
                "error": f"pack(s) missing under {plugins_parent}: {', '.join(missing)}",
            }
        updated = {"entries": [{"path": str(plugins_parent), "include_only": desired}]}
        validation_error = _validate_prospective(updated, root, is_global)
        if validation_error:
            return 1, {"ok": False, "project_dir": str(root), "error": validation_error}
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_json(target, updated)
        except OSError as exc:
            return 1, {
                "ok": False,
                "project_dir": str(root),
                "error": f"failed writing {target} ({exc})",
            }
        finding, active_packs = _inspect_plugins_json(root)
        return 0, {
            "ok": True,
            "project_dir": str(root),
            "plugins_json": str(target),
            "changed": True,
            "active_packs": active_packs or desired,
        }

    label = str(global_cfg) if is_global else ".agents/plugins.json"
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except Exception as exc:
        return 1, {
            "ok": False,
            "project_dir": str(root),
            "error": f"invalid JSON in {label} ({exc})",
        }

    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        return 1, {"ok": False, "project_dir": str(root), "error": f"{label} has no entries list"}

    for entry in entries:
        if not isinstance(entry, dict) or entry.get("enabled", True) is not True:
            continue
        inc = entry.get("include_only")
        if inc is not None and (not isinstance(inc, list) or any(not isinstance(x, str) or not x.strip() for x in inc)):
            return 1, {
                "ok": False,
                "project_dir": str(root),
                "error": f"malformed include_only in {label}",
            }

    updated = json.loads(json.dumps(data))
    for pack in req_enable:
        matching: list[dict[str, Any]] = []
        disabled_single: list[dict[str, Any]] = []
        for entry in updated["entries"]:
            if not isinstance(entry, dict):
                continue
            raw_path = entry.get("path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                continue
            base = _resolve_entry_path(raw_path, base_root)
            avail = _detect_entry_packs(base)
            if pack not in avail:
                continue
            if entry.get("enabled", True) is True:
                matching.append(entry)
            elif entry.get("enabled") is False and (base / "plugin.json").is_file():
                disabled_single.append(entry)
        if not matching and not disabled_single:
            return 1, {
                "ok": False,
                "project_dir": str(root),
                "error": f"pack '{pack}' not found under any enabled or single-plugin entry path in {label}",
            }
        if matching:
            already = any(
                e.get("include_only") is None or pack in e["include_only"] for e in matching
            )
            if not already:
                for e in matching:
                    if isinstance(e.get("include_only"), list):
                        e["include_only"].append(pack)
                        break
        else:
            e = disabled_single[0]
            inc = e.get("include_only")
            if inc is not None and (not isinstance(inc, list) or any(not isinstance(x, str) or not x.strip() for x in inc)):
                return 1, {
                    "ok": False,
                    "project_dir": str(root),
                    "error": f"malformed include_only in {label}",
                }
            e["enabled"] = True
            if isinstance(inc, list) and pack not in inc:
                inc.append(pack)

    for pack in req_disable:
        for entry in updated["entries"]:
            if not isinstance(entry, dict) or entry.get("enabled", True) is not True:
                continue
            inc = entry.get("include_only")
            if isinstance(inc, list):
                if pack in inc:
                    entry["include_only"] = [x for x in inc if x != pack]
            elif inc is None:
                raw_path = entry.get("path")
                if not isinstance(raw_path, str) or not raw_path.strip():
                    continue
                base = _resolve_entry_path(raw_path, base_root)
                avail = _detect_entry_packs(base)
                if pack in avail:
                    if (base / "plugin.json").is_file():
                        entry["enabled"] = False
                    else:
                        entry["include_only"] = _order_packs(avail - {pack})

    validation_error = _validate_prospective(updated, root, is_global)
    if validation_error:
        return 1, {
            "ok": False,
            "project_dir": str(root),
            "plugins_json": str(target),
            "error": validation_error,
        }

    changed = updated != data
    if changed:
        try:
            _atomic_write_json(target, updated)
        except OSError as exc:
            return 1, {
                "ok": False,
                "project_dir": str(root),
                "error": f"failed writing {target} ({exc})",
            }
    plugins_finding, active_packs = _inspect_plugins_json(root)
    if plugins_finding["status"] == "FAIL":
        return 1, {
            "ok": False,
            "project_dir": str(root),
            "plugins_json": str(target),
            "changed": changed,
            "active_packs": active_packs,
            "error": plugins_finding["detail"],
        }
    return 0, {
        "ok": True,
        "project_dir": str(root),
        "plugins_json": str(target),
        "changed": changed,
        "active_packs": active_packs,
    }

def check_agents_md(project_dir: Path) -> dict[str, str]:
    agents = project_dir / "AGENTS.md"
    if not agents.is_file():
        return _finding(
            "AGENTS.md",
            "FAIL",
            "missing AGENTS.md",
            "Scaffold AGENTS.md via scripts/bootstrap.sh.",
        )
    text = agents.read_text(encoding="utf-8", errors="replace")
    size = agents.stat().st_size
    if size == 0 or not text.strip():
        return _finding(
            "AGENTS.md",
            "FAIL",
            "AGENTS.md is empty",
            "Re-run scripts/bootstrap.sh or populate AGENTS.md.",
        )
    if size >= AGENTS_CAP_BYTES:
        return _finding(
            "AGENTS.md",
            "FAIL",
            f"{size} bytes exceeds Antigravity 24,000-byte per-file rule cap",
            "Trim historical prose from AGENTS.md into workbook.tex or next-session-prompts.md.",
        )
    if size >= AGENTS_WARN_BYTES:
        return _finding(
            "AGENTS.md",
            "WARN",
            f"{size} bytes approaches the 24,000-byte per-file rule cap",
            "Move older details out of AGENTS.md soon.",
        )
    if any(marker in text for marker in STUB_MARKERS):
        return _finding(
            "AGENTS.md",
            "WARN",
            f"{size} bytes; template stubs still present",
            "Replace bracketed placeholders in AGENTS.md with real project details.",
        )
    return _finding("AGENTS.md", "PASS", f"{size} bytes (< 24,000 cap)")


def check_bugs_md(project_dir: Path) -> dict[str, str]:
    bugs = project_dir / "BUGS.md"
    if not bugs.is_file():
        return _finding(
            "BUGS.md",
            "WARN",
            "missing BUGS.md",
            "Copy starter/BUGS.md via scripts/bootstrap.sh if tracking recurring mistakes.",
        )
    size = bugs.stat().st_size
    if size > BUGS_WARN_BYTES:
        return _finding(
            "BUGS.md",
            "WARN",
            f"{size} bytes (> 16,000 bytes; should remain a concise guard checklist)",
            "Condense long stories out of BUGS.md into workbook.tex.",
        )
    return _finding("BUGS.md", "PASS", f"{size} bytes")


def check_protected_paths(project_dir: Path) -> dict[str, str]:
    cfg = project_dir / ".agents" / "protected-paths.txt"
    if not cfg.is_file():
        return _finding(
            "protected-paths.txt",
            "WARN",
            "missing .agents/protected-paths.txt",
            "Add .agents/protected-paths.txt to enable safety-guard write protection.",
        )
    bad_lines: list[str] = []
    for raw in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("/") or line.startswith("~"):
            bad_lines.append(line)
    if bad_lines:
        return _finding(
            "protected-paths.txt",
            "WARN",
            f"absolute/tilde globs found ({', '.join(bad_lines[:3])})",
            "Use repository-relative globs in .agents/protected-paths.txt.",
        )
    return _finding("protected-paths.txt", "PASS", ".agents/protected-paths.txt OK")


def check_latex_toolchain(project_dir: Path) -> dict[str, str]:
    tex_files = list(project_dir.glob("*.tex"))
    if not tex_files:
        return _finding("latex-toolchain", "PASS", "no root .tex files")
    has_latexrun = shutil.which("latexrun") is not None
    engine = shutil.which("lualatex") or shutil.which("pdflatex")
    if has_latexrun and engine:
        return _finding(
            "latex-toolchain",
            "PASS",
            f"latexrun + {Path(engine).name} available",
        )
    missing: list[str] = []
    if not has_latexrun:
        missing.append("latexrun")
    if not engine:
        missing.append("lualatex/pdflatex")
    return _finding(
        "latex-toolchain",
        "WARN",
        f"missing {', '.join(missing)} for {len(tex_files)} root .tex file(s)",
        "Install TeX Live (lualatex/pdflatex) and latexrun.",
    )


def check_doc_lint(project_dir: Path) -> dict[str, str]:
    agents = project_dir / "AGENTS.md"
    if not agents.is_file():
        return _finding("doc-lint", "WARN", "skipped (AGENTS.md absent)")
    doc_lint = PLUGIN_ROOT / "skills" / "doc-audit" / "doc_lint.sh"
    if not doc_lint.is_file():
        return _finding("doc-lint", "FAIL", f"missing {doc_lint}")
    proc = subprocess.run(
        ["bash", str(doc_lint), str(agents), "--root", str(project_dir)],
        cwd=str(project_dir),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        return _finding(
            "doc-lint",
            "FAIL",
            f"doc_lint.sh exited {proc.returncode}",
            f"Run: bash {doc_lint} AGENTS.md --root .",
        )
    missing_ptrs = [
        ln.strip()
        for ln in proc.stdout.splitlines()
        if "-> NOT FOUND anywhere under the root" in ln
    ]
    sec10_match = re.search(
        r"--- \[10\] TYPE-SPECIFIC STRUCTURE\s*(.*?)\s*=== SUMMARY",
        proc.stdout,
        re.DOTALL,
    )
    sec10_bad = sec10_match is not None and "nothing missing for type" not in sec10_match.group(1)
    if sec10_bad:
        detail = "missing required AGENTS.md section(s)"
        if missing_ptrs:
            detail += f"; {len(missing_ptrs)} unresolved pointer(s)"
        return _finding(
            "doc-lint",
            "FAIL",
            detail,
            f"Run: bash {doc_lint} AGENTS.md --root .",
        )
    if missing_ptrs:
        return _finding(
            "doc-lint",
            "WARN",
            f"{len(missing_ptrs)} unresolved pointer(s) in AGENTS.md",
            f"Run: bash {doc_lint} AGENTS.md --root .",
        )
    return _finding("doc-lint", "PASS", "AGENTS.md clean under doc_lint.sh")


def check_pipeline_coverage(project_dir: Path) -> dict[str, str]:
    map_file = project_dir / ".agents" / "pipeline-map.tsv"
    pipeline_dir = project_dir / "Pipeline"
    has_docs = pipeline_dir.is_dir() and any(
        p.relative_to(project_dir).as_posix() != "Pipeline/README.md"
        for p in pipeline_dir.rglob("*.md")
        if p.is_file()
    )
    if not map_file.is_file() and not has_docs:
        return _finding("pipeline-coverage", "PASS", "no active Pipeline docs or map")

    cov_script = PLUGIN_ROOT / "hooks" / "pipeline-coverage.sh"
    proc = subprocess.run(
        ["bash", str(cov_script)],
        cwd=str(project_dir),
        env=dict(os.environ, PIPELINE_ROOT=str(project_dir)),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0:
        return _finding(
            "pipeline-coverage",
            "FAIL",
            f"pipeline-coverage.sh exited {proc.returncode} (missing mapped doc)",
            f"Run: bash {cov_script}",
        )
    if "(unmapped)" in proc.stdout:
        return _finding(
            "pipeline-coverage",
            "WARN",
            "unmapped Pipeline/*.md doc(s) found",
            "Add code<TAB>doc entries to .agents/pipeline-map.tsv.",
        )
    return _finding("pipeline-coverage", "PASS", "pipeline map clean")


def check_handoff_lint(project_dir: Path) -> dict[str, str]:
    hx = project_dir / "handoff" / "hx.sh"
    if not hx.is_file():
        return _finding("handoff-lint", "PASS", "no handoff/hx.sh in project")
    proc = subprocess.run(
        ["bash", str(hx), "lint"],
        cwd=str(project_dir),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stdout + proc.stderr).strip().splitlines()[-1:] or ["lint failed"]
        return _finding(
            "handoff-lint",
            "FAIL",
            f"hx.sh lint failed: {detail[0]}",
            "Run: bash handoff/hx.sh lint",
        )
    return _finding("handoff-lint", "PASS", "handoff/hx.sh lint passed")


def check_git_repo(project_dir: Path) -> dict[str, str]:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return _finding(
                "git-repo",
                "WARN",
                "not a git repository",
                "Run: git init",
            )
        branch = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return _finding(
            "git-repo",
            "WARN",
            "git unavailable or unreadable directory",
            "Verify workspace directory permissions and git installation.",
        )
    if not branch and dirty:
        return _finding(
            "git-repo",
            "WARN",
            "uncommitted changes on detached HEAD",
            "Checkout or create a research/<topic> or feature/<topic> branch.",
        )
    if branch in {"main", "master"} and dirty:
        return _finding(
            "git-repo",
            "WARN",
            f"uncommitted changes on primary branch '{branch}'",
            "Develop on a research/<topic> or feature/<topic> branch.",
        )
    if not (project_dir / ".gitignore").is_file():
        return _finding(
            "git-repo",
            "WARN",
            "missing .gitignore",
            "Add .gitignore from starter/.gitignore.",
        )
    return _finding("git-repo", "PASS", f"git clean/active on '{branch or 'HEAD'}'")


def run_doctor(project_dir: Path) -> dict[str, Any]:
    """Run all workspace checks and return structured summary."""
    root = project_dir.resolve()
    if not root.is_dir():
        return {
            "project_dir": str(root),
            "ok": False,
            "active_packs": [],
            "counts": {"PASS": 0, "WARN": 0, "FAIL": 1},
            "checks": [
                _finding(
                    "project-dir",
                    "FAIL",
                    f"directory does not exist: {root}",
                    "Pass an existing workspace directory.",
                )
            ],
        }
    plugins_finding, active_packs = _inspect_plugins_json(root)
    checks = [
        plugins_finding,
        check_agents_md(root),
        check_bugs_md(root),
        check_protected_paths(root),
        check_latex_toolchain(root),
        check_doc_lint(root),
        check_pipeline_coverage(root),
        check_handoff_lint(root),
        check_git_repo(root),
    ]
    counts = {
        status: sum(1 for c in checks if c["status"] == status)
        for status in ("PASS", "WARN", "FAIL")
    }
    return {
        "project_dir": str(root),
        "ok": counts["FAIL"] == 0,
        "active_packs": active_packs,
        "counts": counts,
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diagnose an Antigravity research workspace.")
    parser.add_argument("project_dir", nargs="?", default=".", help="Workspace directory (default: .)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument(
        "--enable-pack",
        action="append",
        default=[],
        help=f"Enable a plugin pack ({', '.join(KNOWN_PACKS)}; repeatable)",
    )
    parser.add_argument(
        "--disable-pack",
        action="append",
        default=[],
        help=f"Disable an opt-in plugin pack ({', '.join(KNOWN_PACKS)}; repeatable)",
    )
    ns = parser.parse_args(argv)

    if ns.enable_pack or ns.disable_pack:
        rc, payload = update_packs(Path(ns.project_dir), ns.enable_pack, ns.disable_pack)
        if ns.json:
            print(json.dumps(payload, indent=2))
        elif rc != 0:
            print(f"ERROR: {payload.get('error', 'pack update failed')}", file=sys.stderr)
        else:
            state = "updated" if payload["changed"] else "unchanged"
            print(f".agents/plugins.json ({state}): active_packs={', '.join(payload['active_packs'])}")
        return rc

    report = run_doctor(Path(ns.project_dir))
    if ns.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"=== doctor: {report['project_dir']} ===")
        for item in report["checks"]:
            print(f"  {item['status']:4s}  {item['name']:<20s}  {item['detail']}")
            if item["status"] != "PASS" and item["fix"]:
                print(f"        fix: {item['fix']}")
        c = report["counts"]
        print(f"RESULT: {c['PASS']} PASS, {c['WARN']} WARN, {c['FAIL']} FAIL")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
