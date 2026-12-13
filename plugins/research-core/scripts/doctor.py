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
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
AGENTS_WARN_BYTES = 20000
AGENTS_CAP_BYTES = 24000
BUGS_WARN_BYTES = 16000
STUB_MARKERS = ("[Project Name]", "[Author Name]", "[One paragraph:")


def _finding(name: str, status: str, detail: str, fix: str = "") -> dict[str, str]:
    return {"name": name, "status": status, "detail": detail, "fix": fix}


def _resolve_entry_path(raw: str, project_dir: Path) -> Path:
    p = Path(os.path.expanduser(raw))
    return p if p.is_absolute() else (project_dir / p)


def check_plugins_json(project_dir: Path) -> dict[str, str]:
    cfg_path = project_dir / ".agents" / "plugins.json"
    if not cfg_path.is_file():
        return _finding(
            "plugins.json",
            "FAIL",
            "missing .agents/plugins.json",
            "Re-run scripts/bootstrap.sh or create .agents/plugins.json pointing to plugins/.",
        )
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return _finding(
            "plugins.json",
            "FAIL",
            f"invalid JSON in .agents/plugins.json ({exc})",
            "Fix JSON syntax in .agents/plugins.json.",
        )

    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        return _finding(
            "plugins.json",
            "FAIL",
            ".agents/plugins.json has no entries list",
            "Add an entries array pointing to your antigravity-for-researchers plugins/ directory.",
        )

    missing_paths: list[str] = []
    has_research_core = False
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            missing_paths.append("<invalid entry>")
            continue
        base = _resolve_entry_path(entry["path"], project_dir)
        if not base.exists():
            missing_paths.append(entry["path"])
            continue
        enabled = entry.get("enabled", True) is True
        include_only = entry.get("include_only")
        allowed = include_only is None or (
            isinstance(include_only, list) and "research-core" in include_only
        )
        if not (enabled and allowed):
            continue
        for rc_dir in (base / "research-core", base):
            if (rc_dir / "plugin.json").is_file() and (rc_dir / "hooks.json").is_file():
                has_research_core = True

    if missing_paths:
        return _finding(
            "plugins.json",
            "FAIL",
            f"missing entry path(s): {', '.join(missing_paths)}",
            "Point .agents/plugins.json entries[].path to an existing plugins/ directory.",
        )
    if not has_research_core:
        return _finding(
            "plugins.json",
            "FAIL",
            "no enabled entry resolves research-core/plugin.json and hooks.json",
            "Include 'research-core' in include_only and verify the plugin directory path.",
        )
    return _finding("plugins.json", "PASS", ".agents/plugins.json resolves research-core")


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
    checks = [
        check_plugins_json(root),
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
        "counts": counts,
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diagnose an Antigravity research workspace.")
    parser.add_argument("project_dir", nargs="?", default=".", help="Workspace directory (default: .)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    ns = parser.parse_args(argv)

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
