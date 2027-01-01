#!/usr/bin/env python3
"""Stop hook detecting performative persistence promises and handoff lint failures.

Reads the Antigravity JSONL transcript at ``transcriptPath`` for the current turn
(entries after the last ``USER_INPUT``), avoids loops via ``continuationActive``,
and runs ``handoff/hx.sh lint`` when a project uses the two-agent mailbox.
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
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

PROMISE_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(re.escape(phrase), re.IGNORECASE)
    for phrase in (
        "I'll remember",
        "I've noted",
        "I've saved",
        "I've recorded",
        "I'll note",
        "I've logged",
        "I'll keep that in mind",
        "I've updated",
        "I've added that",
        "saved to memory",
        "I've made a note",
    )
) + (
    re.compile(r"\b(?:I|we)\s+(?:have\s+)?noted that\b", re.IGNORECASE),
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


READONLY_CMD_PREFIXES = (
    "ls",
    "cat",
    "head",
    "tail",
    "grep",
    "rg",
    "find",
    "wc",
    "pwd",
    "which",
    "echo",
    "git status",
    "git log",
    "git diff",
    "git branch",
    "git show",
)


PYTHON_WRITE_RE = re.compile(
    r"\b(?:open|write_text|write_bytes|to_csv|savetxt|savez?|dump)\s*\(|"
    r"\b(?:shutil\.(?:copy|move)|os\.(?:replace|rename))\b"
)
PYTHON_WRITE_CALLS = frozenset(
    {
        "write_text",
        "write_bytes",
        "to_csv",
        "savetxt",
        "save",
        "savez",
        "dump",
        "copy",
        "copy2",
        "copyfile",
        "move",
        "replace",
        "rename",
    }
)


def _is_open_write_call(node: ast.Call) -> bool:
    """Return True if an AST ``open(...)`` or ``.open(...)`` call uses a write mode."""
    if isinstance(node.func, ast.Name) and node.func.id == "open":
        is_builtin_or_io = True
    elif isinstance(node.func, ast.Attribute) and node.func.attr == "open":
        is_builtin_or_io = isinstance(node.func.value, ast.Name) and node.func.value.id == "io"
    else:
        return False

    mode_node: Optional[ast.expr] = None
    for kw in node.keywords:
        if kw.arg == "mode":
            mode_node = kw.value
            break
    if mode_node is None:
        pos = 1 if is_builtin_or_io else 0
        if len(node.args) > pos:
            mode_node = node.args[pos]
    if mode_node is None:
        return False
    if isinstance(mode_node, ast.Constant) and isinstance(mode_node.value, str):
        return any(ch in mode_node.value for ch in ("w", "a", "x", "+"))
    return True


def python_inline_writes(command_or_tokens: str | list[str]) -> bool:
    """Return True if ``python -c <code>`` contains an AST call to a write helper."""
    if isinstance(command_or_tokens, list):
        tokens = command_or_tokens
    else:
        try:
            tokens = shlex.split(command_or_tokens)
        except ValueError:
            return bool(PYTHON_WRITE_RE.search(command_or_tokens))
    code = ""
    for i, tok in enumerate(tokens[:-1]):
        if tok == "-c":
            code = tokens[i + 1]
            break
    if not code:
        return False
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return bool(PYTHON_WRITE_RE.search(code))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if _is_open_write_call(node):
                return True
            if isinstance(node.func, ast.Name) and node.func.id in PYTHON_WRITE_CALLS:
                return True
            if isinstance(node.func, ast.Attribute) and node.func.attr in PYTHON_WRITE_CALLS:
                return True
    return False


def has_output_redirect(command_line: str) -> bool:
    """Return True if ``command_line`` has an unquoted file redirection or ``tee``."""
    in_single = False
    in_double = False
    i = 0
    n = len(command_line)
    while i < n:
        ch = command_line[i]
        if ch == "\\" and not in_single:
            i += 2
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            i += 1
            continue
        if not in_single and not in_double and ch == ">":
            j = i + 1
            if j < n and command_line[j] in {">", "|"}:
                j += 1
            if j < n and command_line[j] == "&":
                i = j + 1
                continue
            rest = command_line[j:].lstrip()
            if not re.match(r"^/dev/null(?=$|[\s;&|<>])", rest):
                return True
        i += 1
    return bool(re.search(r"\|\s*tee\b", command_line))


def _split_shell_segments(command_line: str) -> list[list[str]]:
    """Split ``command_line`` on unquoted shell control operators into argv lists."""
    lexer = shlex.shlex(command_line, posix=True, punctuation_chars=";&|<>")
    lexer.whitespace_split = True
    segments: list[list[str]] = []
    current: list[str] = []
    for tok in lexer:
        if tok in {";", "&&", "||", "|", "&", "\n"}:
            if current:
                segments.append(current)
                current = []
        else:
            current.append(tok)
    if current:
        segments.append(current)
    return segments


def is_mutating_command(call: dict[str, Any]) -> bool:
    """Return True if a ``run_command`` call appears to persist state to disk or git."""
    args = call.get("args")
    if not isinstance(args, dict):
        return False
    cmd = args.get("CommandLine")
    if not isinstance(cmd, str) or not cmd.strip():
        return False
    stripped = cmd.strip()
    if has_output_redirect(stripped):
        return True
    try:
        segments = _split_shell_segments(stripped)
    except ValueError:
        return True
    if not segments:
        return False
    for seg in segments:
        if re.match(r"^(?:/\S*/)?python[0-9.]*$", seg[0]) and "-c" in seg[1:]:
            if python_inline_writes(seg):
                return True
            continue
        two = f"{seg[0]} {seg[1]}" if len(seg) >= 2 else ""
        if seg[0] in READONLY_CMD_PREFIXES or two in READONLY_CMD_PREFIXES:
            continue
        return True
    return False


def inspect_current_turn(transcript_path: str) -> tuple[Optional[str], bool]:
    """Return ``(first_promise_phrase, wrote_file_in_turn)`` for the latest turn."""
    path = Path(transcript_path)
    if not path.is_file():
        return (None, False)

    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                entries.append(obj)
        except json.JSONDecodeError:
            continue

    last_user_idx = -1
    for idx, entry in enumerate(entries):
        if entry.get("type") == "USER_INPUT":
            last_user_idx = idx
    turn_entries = entries[last_user_idx + 1 :] if last_user_idx >= 0 else entries

    responses: list[tuple[str, bool]] = []
    for entry in turn_entries:
        if entry.get("type") != "PLANNER_RESPONSE":
            continue
        content = entry.get("content")
        text = content if isinstance(content, str) else ""
        response_wrote = False
        tool_calls = entry.get("tool_calls")
        if isinstance(tool_calls, list):
            for call in tool_calls:
                if not isinstance(call, dict):
                    continue
                name = call.get("name")
                if name in WRITE_TOOLS or (name == "run_command" and is_mutating_command(call)):
                    response_wrote = True
        responses.append((text, response_wrote))

    has_write_at_or_after = [False] * len(responses)
    write_seen = False
    for idx in range(len(responses) - 1, -1, -1):
        if responses[idx][1]:
            write_seen = True
        has_write_at_or_after[idx] = write_seen

    first_promise: Optional[str] = None
    for idx, (text, _) in enumerate(responses):
        for regex in PROMISE_PATTERNS:
            match = regex.search(text)
            if not match:
                continue
            if first_promise is None:
                first_promise = match.group(0)
            if not has_write_at_or_after[idx]:
                return (match.group(0), False)
            break
    if first_promise is not None:
        return (first_promise, True)
    return (None, any(wrote for _, wrote in responses))


def check_handoff_lint(cwd: Path) -> str:
    """Run ``handoff/hx.sh lint`` if present and return failure summary or empty string."""
    hx = cwd / "handoff" / "hx.sh"
    if not hx.is_file():
        return ""
    try:
        proc = subprocess.run(
            ["bash", "handoff/hx.sh", "lint"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except Exception:
        return ""
    output = (proc.stdout or "") + (proc.stderr or "")
    if "FAIL" in output or proc.returncode != 0:
        return output.strip()
    return ""


def evaluate_hook(payload: dict[str, Any]) -> dict[str, Any]:
    """Evaluate Stop hook payload and return ``continue`` or ``{}``."""
    if payload.get("continuationActive") is True:
        return {}
    if payload.get("terminationReason") != "NO_TOOL_CALL":
        return {}

    notes: list[str] = []
    transcript_path = payload.get("transcriptPath")
    if isinstance(transcript_path, str) and transcript_path.strip():
        promise_hit, wrote_file = inspect_current_turn(transcript_path)
        if promise_hit and not wrote_file:
            notes.append(
                f"You wrote '{promise_hit}' without editing or writing a file in this turn. "
                "Write the note to BUGS.md, AGENTS.md, or next-session-prompts.md before finishing."
            )

    hx_fail = check_handoff_lint(resolve_cwd(payload))
    if hx_fail:
        notes.append(f"handoff/hx.sh lint reported issues:\n{hx_fail}")

    if notes:
        return {"decision": "continue", "reason": "\n\n".join(notes)}
    return {}


def main() -> int:
    """Read Stop hook stdin JSON and print strict camelCase decision JSON."""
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
