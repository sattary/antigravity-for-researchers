#!/usr/bin/env python3
"""SessionStart hook injecting a compact workspace status brief for Antigravity."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Optional

RESEARCH_MARKERS = (
    "AGENTS.md",
    "next-session-prompts.md",
    "handoff/INBOX.md",
    ".agents/pipeline-map.tsv",
    "BUGS.md",
)
AGENTS_WARN_BYTES = 20000
AGENTS_CAP_BYTES = 24000


def resolve_cwd(payload: dict[str, Any]) -> Path:
    """Resolve the agent's workspace directory from hook payload."""
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd)
    workspace_paths = payload.get("workspacePaths")
    if isinstance(workspace_paths, list) and workspace_paths:
        first = workspace_paths[0]
        if isinstance(first, str) and first.strip():
            return Path(first)
    return Path(os.getcwd())


def is_research_workspace(cwd: Path) -> bool:
    """Return True if ``cwd`` contains any AFR research workspace marker."""
    return any((cwd / marker).exists() for marker in RESEARCH_MARKERS)


def git_summary(cwd: Path) -> str:
    """Return compact ``<branch> (<clean|N dirty files>)`` or ``not a git repo``."""
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain=v1", "-b"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "not a git repo"
    if proc.returncode != 0:
        return "not a git repo"

    lines = proc.stdout.splitlines()
    if not lines:
        return "unknown (clean)"
    header = lines[0]
    branch = "detached"
    if header.startswith("## "):
        rest = header[3:].strip()
        if rest.startswith("HEAD (no branch)"):
            branch = "detached"
        elif rest.startswith("No commits yet on "):
            branch = rest[len("No commits yet on ") :].strip()
        elif "..." in rest:
            branch = rest.split("...", 1)[0].strip()
        else:
            branch = rest.split(" ", 1)[0].strip() or "detached"

    dirty = sum(1 for ln in lines[1:] if ln.strip())
    if dirty == 0:
        return f"{branch} (clean)"
    suffix = "file" if dirty == 1 else "files"
    return f"{branch} ({dirty} dirty {suffix})"


def next_task_summary(cwd: Path) -> Optional[str]:
    """Return the priority next-task heading from ``next-session-prompts.md``."""
    path = cwd / "next-session-prompts.md"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    done_match = re.search(r"(?m)^#\s+DONE\b", text)
    if done_match:
        text = text[: done_match.start()]
    headings = [
        h.strip()
        for h in re.findall(r"(?m)^##\s+(.+)$", text)
        if not h.strip().lower().startswith("tooling reminders")
    ]
    if not headings:
        return None
    for heading in headings:
        if "next" in heading.lower():
            return heading
    return headings[0]


def handoff_summary(cwd: Path) -> Optional[str]:
    """Return count and IDs of OPEN handoff rows addressed to ``antigravity``."""
    inbox = cwd / "handoff" / "INBOX.md"
    if not inbox.is_file():
        return None
    text = inbox.read_text(encoding="utf-8", errors="replace")
    closed_idx = text.find("### Closed threads")
    if closed_idx != -1:
        text = text[:closed_idx]

    total_open = 0
    for_me: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("|") or not line.endswith("|"):
            continue
        cols = [c.strip() for c in re.split(r"(?<!\\)\|", line[1:-1])]
        if len(cols) < 4:
            continue
        if cols[0].lower() == "id" or set(cols[0]) <= {"-", ":"}:
            continue
        if cols[2].strip().upper() != "OPEN":
            continue
        total_open += 1
        route = cols[1]
        if "->" in route:
            recip = route.split("->", 1)[1].strip()
        elif "\u2192" in route:
            recip = route.split("\u2192", 1)[1].strip()
        else:
            recip = route.strip()
        first_word = re.split(r"[\s(]+", recip)[0].lower() if recip else ""
        if first_word == "antigravity":
            for_me.append(cols[0])

    if for_me:
        shown = ", ".join(for_me[:3])
        extra = f", +{len(for_me) - 3} more" if len(for_me) > 3 else ""
        return f"{len(for_me)} OPEN for antigravity ({shown}{extra}; {total_open} total OPEN)"
    return f"0 OPEN for antigravity ({total_open} total OPEN)"


def pipeline_summary(cwd: Path) -> Optional[str]:
    """Return counts of mapped, missing, and orphan pipeline docs if active."""
    map_file = cwd / ".agents" / "pipeline-map.tsv"
    pipeline_dir = cwd / "Pipeline"
    real_docs: list[str] = []
    if pipeline_dir.is_dir():
        real_docs = sorted(
            p.relative_to(cwd).as_posix()
            for p in pipeline_dir.rglob("*.md")
            if p.is_file() and p.relative_to(cwd).as_posix() != "Pipeline/README.md"
        )

    entries: list[tuple[str, str]] = []
    if map_file.is_file():
        for raw in map_file.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                continue
            parts = raw.split("\t")
            if len(parts) >= 2 and parts[0].strip() and parts[1].strip():
                entries.append((parts[0].strip(), parts[1].strip()))

    if not entries and not real_docs:
        return None

    missing_doc = sum(1 for _, doc in entries if not (cwd / doc).exists())
    missing_code = sum(1 for code, _ in entries if not (cwd / code).exists())
    mapped_docs = {doc for _, doc in entries}
    orphans = sum(1 for doc in real_docs if doc not in mapped_docs)

    if missing_doc == 0 and missing_code == 0 and orphans == 0:
        return f"{len(entries)} mapped, all present"
    return (
        f"mapped={len(entries)}, missing_doc={missing_doc}, "
        f"missing_code={missing_code}, orphan={orphans}"
    )


def agents_size_warning(cwd: Path) -> Optional[str]:
    """Warn if ``AGENTS.md`` approaches or exceeds Antigravity's 24 KB cap."""
    agents_path = cwd / "AGENTS.md"
    if not agents_path.is_file():
        return None
    size = agents_path.stat().st_size
    if size >= AGENTS_CAP_BYTES:
        return f"AGENTS.md is {size} bytes (OVER 24 KB Antigravity rule cap)"
    if size >= AGENTS_WARN_BYTES:
        return f"AGENTS.md is {size} bytes (approaching 24 KB rule cap)"
    return None


def build_brief(cwd: Path) -> Optional[str]:
    """Assemble the compact SessionStart briefing text, or None if not an AFR repo."""
    if not is_research_workspace(cwd):
        return None

    lines = [
        "[research-core session brief]",
        f"Git: {git_summary(cwd)}",
    ]
    next_task = next_task_summary(cwd)
    if next_task:
        lines.append(f"Next task: {next_task}")
    handoff = handoff_summary(cwd)
    if handoff:
        lines.append(f"Handoff: {handoff}")
    pipeline = pipeline_summary(cwd)
    if pipeline:
        lines.append(f"Pipeline: {pipeline}")
    warning = agents_size_warning(cwd)
    if warning:
        lines.append(f"Warning: {warning}")
    return "\n".join(lines)


def build_user_markdown(brief: str) -> str:
    """Render the session brief as concise markdown for the user pane."""
    lines = brief.splitlines()
    heading = lines[0] if lines else "[research-core session brief]"
    body = [f"- {line}" for line in lines[1:]]
    parts = [f"### {heading}"]
    if body:
        parts.extend(["", *body])
    return "\n".join(parts)


def evaluate_hook(payload: dict[str, Any]) -> dict[str, Any]:
    """Evaluate SessionStart payload and return strict protojson response."""
    cwd = resolve_cwd(payload)
    brief = build_brief(cwd)
    if not brief:
        return {}
    message = {
        "systemMessage": brief,
        "metadata": {"user_markdown": build_user_markdown(brief)},
    }
    return {"injectSteps": [{"systemMessage": message}]}


def main() -> int:
    """Read SessionStart stdin JSON and print injectSteps JSON."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        print("{}")
        return 0

    print(json.dumps(evaluate_hook(payload)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
