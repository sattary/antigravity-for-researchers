#!/usr/bin/env python3
"""Two-stage Pipeline drift guard for Antigravity.

Rationale: Antigravity ``PostToolUse`` cannot emit ``additionalContext`` without
replacing the tool result. ``--record`` queues a short reminder under the
conversation scratch directory on ``PostToolUse``, and ``--consume`` pops it
on the next ``PreInvocation`` as an injected ``systemMessage``.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any, Optional

import hook_state

DEFAULT_CODE_DIRS = ("numerics/",)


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


def scratch_file(payload: dict[str, Any], workspace: str, conv_id: str) -> Path | None:
    """Return a conversation- and workspace-scoped nudge file path."""
    base = hook_state.scratch_base(payload)
    if base is None:
        return None
    digest = hook_state.state_digest(workspace, conv_id)
    return base / f"pipeline_nudge_{digest}.json"


def extract_target_path(args: dict[str, Any]) -> str:
    """Extract target file path across Antigravity CLI, IDE, and App schemas."""
    for key in ("Path", "TargetFile", "file_path", "path"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def normalize_rel_path(target: str, cwd: Path) -> str:
    """Return POSIX path relative to ``cwd`` when inside the workspace."""
    raw = target[2:] if target.startswith("./") else target
    try:
        cwd_resolved = cwd.resolve()
        candidate = Path(target)
        if not candidate.is_absolute():
            candidate = cwd_resolved / candidate
        return candidate.resolve().relative_to(cwd_resolved).as_posix()
    except (OSError, ValueError):
        return raw.replace("\\", "/")


def has_pipeline_docs(cwd: Path) -> bool:
    """Return True if at least one non-README markdown doc exists under ``<cwd>/Pipeline``."""
    pipeline_dir = cwd / "Pipeline"
    if not pipeline_dir.is_dir():
        return False
    return any(p.relative_to(pipeline_dir).as_posix() != "README.md" for p in pipeline_dir.rglob("*.md"))


def load_code_dirs(cwd: Path) -> tuple[str, ...]:
    """Load watched code directory prefixes from ``.agents/pipeline-dirs.txt``."""
    cfg = cwd / ".agents" / "pipeline-dirs.txt"
    if not cfg.is_file():
        return DEFAULT_CODE_DIRS
    dirs: list[str] = []
    for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        while stripped.startswith("./"):
            stripped = stripped[2:]
        if not stripped or stripped.startswith("#"):
            continue
        if not stripped.endswith("/"):
            stripped += "/"
        dirs.append(stripped)
    return tuple(dirs) if dirs else DEFAULT_CODE_DIRS


def build_nudge(rel_path: str, cwd: Path) -> Optional[str]:
    """Build a Pipeline workflow reminder for ``rel_path``, or None to stay quiet."""
    base = Path(rel_path).name
    if rel_path.startswith("Pipeline/") and rel_path.endswith(".md") and rel_path != "Pipeline/README.md":
        return (
            f"pipeline-guard: you edited pipeline doc '{base}'. "
            "When a pipeline doc updates, code follows it: run /apply-pipeline to reconcile "
            "the code, or /check-pipeline if the code was ground truth."
        )

    if not has_pipeline_docs(cwd):
        return None

    for prefix in load_code_dirs(cwd):
        if rel_path.startswith(prefix) or f"/{prefix}" in rel_path:
            return (
                f"pipeline-guard: you edited main code '{base}'. "
                "Run /check-pipeline on its Pipeline/ doc to detect drift, and consider a "
                "read-only pipeline-auditor pass."
            )
    return None


def handle_record(payload: dict[str, Any]) -> dict[str, Any]:
    """Record a pending nudge on PostToolUse and always return ``{}``."""
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return {}
    args = tool_call.get("args")
    if not isinstance(args, dict):
        return {}
    target = extract_target_path(args)
    if not target:
        return {}

    cwd = resolve_cwd(payload)
    rel_path = normalize_rel_path(target, cwd)
    nudge = build_nudge(rel_path, cwd)
    if nudge is None:
        return {}

    workspace = str(cwd.resolve())
    conv_id = str(payload.get("conversationId") or "default")
    flag = scratch_file(payload, workspace, conv_id)
    if flag is None:
        return {}
    try:
        hook_state.atomic_write_json(flag, {"nudge": nudge})
    except OSError:
        return {}
    return {}


def handle_consume(payload: dict[str, Any]) -> dict[str, Any]:
    """Consume any queued nudge on PreInvocation and inject a systemMessage."""
    cwd = resolve_cwd(payload)
    workspace = str(cwd.resolve())
    conv_id = str(payload.get("conversationId") or "default")
    flag = scratch_file(payload, workspace, conv_id)
    if flag is None:
        return {}
    data = hook_state.consume_json_file(flag)
    if isinstance(data, dict):
        nudge = data.get("nudge")
        if isinstance(nudge, str) and nudge.strip():
            message = {
                "systemMessage": nudge,
                "metadata": {"user_markdown": f"**Pipeline guard**\n\n{nudge}"},
            }
            return {"injectSteps": [{"systemMessage": message}]}
    return {}


def main(argv: Optional[list[str]] = None) -> int:
    """Entry point supporting ``--record`` (PostToolUse) and ``--consume`` (PreInvocation)."""
    parser = argparse.ArgumentParser(description="Antigravity Pipeline guard hook")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", action="store_true", help="PostToolUse recorder")
    mode.add_argument("--consume", action="store_true", help="PreInvocation injector")
    ns = parser.parse_args(argv)

    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        print("{}")
        return 0

    try:
        result = handle_record(payload) if ns.record else handle_consume(payload)
    except Exception:
        result = {}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
