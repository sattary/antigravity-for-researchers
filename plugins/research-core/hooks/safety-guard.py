#!/usr/bin/env python3
"""PreToolUse safety hook for Antigravity research workspaces.

Enforces two invariants:
1. Destructive or bulk-staging shell commands prompt via ``force_ask``.
2. Edits to project-declared protected artifacts are blocked via ``deny``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Optional

WRITE_TOOLS = frozenset(
    {
        "write_file",
        "edit_file",
        "write_to_file",
        "replace_file_content",
        "multi_replace_file_content",
    }
)

# Command patterns that must prompt the user even in permissive execution modes.
DANGEROUS_CMD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("rm", re.compile(r"(?:^|[;&|(\s])rm\s+")),
    ("rmdir", re.compile(r"(?:^|[;&|(\s])rmdir\s+")),
    ("git reset --hard", re.compile(r"\bgit\s+reset\s+--hard\b")),
    ("git clean", re.compile(r"\bgit\s+clean\b")),
    ("git checkout --", re.compile(r"\bgit\s+checkout\s+--(?:\s|$)")),
    ("git push --force/-f", re.compile(r"\bgit\s+push\b[^\n]*(?:\s-f\b|\s--force(?:-with-lease)?\b)")),
    ("git add . / -A / --all", re.compile(r"\bgit\s+add\s+(?:\.(?=\s|$|[;&|])|-A(?=\s|$|[;&|])|--all(?=\s|$|[;&|]))")),
    ("chmod -R", re.compile(r"\bchmod\s+-R\b")),
    ("dd", re.compile(r"(?:^|[;&|(\s])dd\s+")),
    ("truncate", re.compile(r"(?:^|[;&|(\s])truncate\s+")),
    ("find -delete", re.compile(r"\bfind\b[^\n]*\s-delete\b")),
    ("find -exec rm", re.compile(r"\bfind\b[^\n]*\s-exec\s+rm\b")),
    ("sudo", re.compile(r"(?:^|[;&|(\s])sudo\s+")),
    ("mkfs", re.compile(r"(?:^|[;&|(\s])mkfs(?:\.\w+)?\s+")),
    ("fdisk", re.compile(r"(?:^|[;&|(\s])fdisk\s+")),
    ("shred", re.compile(r"(?:^|[;&|(\s])shred\s+")),
)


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


def extract_target_path(args: dict[str, Any]) -> str:
    """Extract target file path across Antigravity CLI, IDE, and App schemas."""
    for key in ("Path", "TargetFile", "file_path", "path"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def normalize_rel_path(target: str, cwd: Path) -> str:
    """Return POSIX path relative to ``cwd`` when inside the workspace."""
    raw = target.lstrip("./") if target.startswith("./") else target
    try:
        cwd_resolved = cwd.resolve()
        candidate = Path(target)
        if not candidate.is_absolute():
            candidate = cwd_resolved / candidate
        rel = candidate.resolve().relative_to(cwd_resolved)
        return rel.as_posix()
    except (OSError, ValueError):
        return raw.replace("\\", "/")


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Compile a gitignore-like glob supporting ``**`` to a fullmatch regex."""
    cleaned = pattern.strip().replace("\\", "/")
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if cleaned.startswith("/"):
        cleaned = cleaned[1:]

    out: list[str] = ["^"]
    i = 0
    n = len(cleaned)
    while i < n:
        if cleaned[i : i + 2] == "**":
            if i + 2 < n and cleaned[i + 2] == "/":
                out.append("(?:.*/)?")
                i += 3
            else:
                out.append(".*")
                i += 2
        elif cleaned[i] == "*":
            out.append("[^/]*")
            i += 1
        elif cleaned[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(cleaned[i]))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def load_protected_patterns(cwd: Path) -> list[str]:
    """Load non-comment patterns from ``<cwd>/.agents/protected-paths.txt``."""
    cfg = cwd / ".agents" / "protected-paths.txt"
    if not cfg.is_file():
        return []
    patterns: list[str] = []
    for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        patterns.append(stripped)
    return patterns


def check_command(command_line: str) -> Optional[dict[str, Any]]:
    """Return ``force_ask`` decision if a shell command matches a dangerous pattern."""
    for label, regex in DANGEROUS_CMD_PATTERNS:
        if regex.search(command_line):
            return {
                "decision": "force_ask",
                "reason": f"Potentially destructive or bulk command ({label}); confirm before executing.",
            }
    return None


def check_protected_write(target: str, cwd: Path) -> Optional[dict[str, Any]]:
    """Return ``deny`` decision if ``target`` matches a protected artifact glob."""
    rel = normalize_rel_path(target, cwd)
    for pattern in load_protected_patterns(cwd):
        if glob_to_regex(pattern).match(rel):
            return {
                "decision": "deny",
                "reason": (
                    f"Blocked write to protected artifact '{rel}' "
                    f"(matched '{pattern}' in .agents/protected-paths.txt)."
                ),
            }
    return None


def evaluate_hook(payload: dict[str, Any]) -> dict[str, Any]:
    """Evaluate PreToolUse payload and return strict protojson response."""
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return {}
    name = tool_call.get("name")
    args = tool_call.get("args")
    if not isinstance(name, str) or not isinstance(args, dict):
        return {}

    if name == "run_command":
        cmd = args.get("CommandLine")
        if isinstance(cmd, str) and cmd:
            decision = check_command(cmd)
            if decision is not None:
                return decision
        return {}

    if name in WRITE_TOOLS:
        target = extract_target_path(args)
        if target:
            decision = check_protected_write(target, resolve_cwd(payload))
            if decision is not None:
                return decision

    return {}


def main() -> int:
    """Read PreToolUse stdin JSON and write strict camelCase decision JSON."""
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
