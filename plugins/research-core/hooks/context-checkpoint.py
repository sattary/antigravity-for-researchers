#!/usr/bin/env python3
"""Debounced PreInvocation context-checkpoint reminder for Antigravity.

Replaces Claude Code's missing PreCompact event by nudging the agent once per
step-threshold bucket (default 80 trajectory steps) to run ``session-checkpoint``
before compacting or rolling over sessions.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import Any

import hook_state

DEFAULT_STEP_THRESHOLD = 80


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
    """Return a conversation- and workspace-scoped state file path."""
    base = hook_state.scratch_base(payload)
    if base is None:
        return None
    digest = hook_state.state_digest(workspace, conv_id)
    return base / f"checkpoint_state_{digest}.json"


def get_threshold() -> int:
    """Return positive step threshold from ``AGY_CHECKPOINT_STEPS``."""
    raw = os.environ.get("AGY_CHECKPOINT_STEPS", str(DEFAULT_STEP_THRESHOLD))
    try:
        val = int(raw)
        return val if val > 0 else DEFAULT_STEP_THRESHOLD
    except ValueError:
        return DEFAULT_STEP_THRESHOLD


def evaluate_hook(payload: dict[str, Any]) -> dict[str, Any]:
    """Emit a debounced checkpoint reminder when trajectory steps cross a bucket."""
    raw_steps = payload.get("initialNumSteps", 0)
    if not isinstance(raw_steps, int) or isinstance(raw_steps, bool):
        return {}
    threshold = get_threshold()
    if raw_steps < threshold:
        return {}

    bucket = raw_steps // threshold
    conv_id = str(payload.get("conversationId") or "default")
    workspace = str(resolve_cwd(payload).resolve())
    state_path = scratch_file(payload, workspace, conv_id)
    if state_path is None:
        return {}
    state_key = f"{workspace}::{conv_id}"

    try:
        state = hook_state.read_json_state(state_path)
    except OSError:
        state = {}

    try:
        last_bucket = int(state.get(state_key, 0))
    except (TypeError, ValueError):
        last_bucket = 0
    if last_bucket >= bucket:
        return {}

    state[state_key] = bucket
    try:
        hook_state.atomic_write_json(state_path, state)
    except OSError:
        return {}

    msg = (
        f"context-checkpoint: trajectory has reached {raw_steps} steps. "
        "Before running /compact or ending this session, run the session-checkpoint skill "
        "to refresh AGENTS.md Current status, update next-session-prompts.md, and snapshot state."
    )
    user_markdown = (
        f"**Context checkpoint:** trajectory has reached {raw_steps} steps. "
        "Run `session-checkpoint` before `/compact` or ending the session."
    )
    message = {
        "systemMessage": msg,
        "metadata": {"user_markdown": user_markdown},
    }
    return {"injectSteps": [{"systemMessage": message}]}


def main() -> int:
    """Read PreInvocation stdin JSON and emit strict camelCase response."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        print("{}")
        return 0

    try:
        result = evaluate_hook(payload)
    except Exception:
        result = {}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
