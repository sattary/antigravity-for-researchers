#!/usr/bin/env python3
"""Debounced PreInvocation context-checkpoint reminder for Antigravity.

Replaces Claude Code's missing PreCompact event by nudging the agent once per
step-threshold bucket (default 80 trajectory steps) to run ``session-checkpoint``
before compacting or rolling over sessions.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Any

DEFAULT_STEP_THRESHOLD = 80


def scratch_file(payload: dict[str, Any], filename: str) -> Path:
    """Return a conversation-scoped scratch file path."""
    art_dir = payload.get("artifactDirectoryPath")
    if isinstance(art_dir, str) and art_dir.strip():
        return Path(art_dir) / "scratch" / filename
    conv_id = str(payload.get("conversationId") or "default")
    digest = hashlib.sha256(conv_id.encode("utf-8")).hexdigest()[:12]
    return Path("/tmp") / f"agy_research_core_{digest}" / filename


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
    state_path = scratch_file(payload, "checkpoint_state.json")

    state: dict[str, int] = {}
    if state_path.is_file():
        try:
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state = {str(k): int(v) for k, v in loaded.items() if isinstance(v, int)}
        except Exception:
            state = {}

    if state.get(conv_id, 0) >= bucket:
        return {}

    state[conv_id] = bucket
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state), encoding="utf-8")

    msg = (
        f"context-checkpoint: trajectory has reached {raw_steps} steps. "
        "Before running /compact or ending this session, run the session-checkpoint skill "
        "to refresh AGENTS.md Current status, update next-session-prompts.md, and snapshot state."
    )
    return {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}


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

    print(json.dumps(evaluate_hook(payload)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
