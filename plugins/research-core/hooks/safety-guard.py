#!/usr/bin/env python3
"""PreToolUse safety hook for Antigravity research workspaces.

Enforces two invariants:
1. Destructive or bulk-staging shell commands prompt via ``force_ask`` (including
   ``$(...)``, backticks, and ``sh -c`` / ``bash -c`` wrappers).
2. Edits or shell redirections targeting protected artifacts are blocked via ``deny``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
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

DANGEROUS_EXECUTABLES = frozenset({"rm", "rmdir", "mv", "dd", "truncate", "sudo", "fdisk", "shred"})
SHELL_EXECUTABLES = frozenset({"sh", "bash", "zsh", "dash"})
WRAPPER_EXECUTABLES = frozenset({"command", "env", "nohup", "nice", "time", "timeout"})
WRAPPER_ARG_FLAGS = {
    "env": frozenset({"-u", "--unset", "-C", "--chdir"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "timeout": frozenset({"-k", "--kill-after", "-s", "--signal"}),
}
XARGS_ARG_FLAGS = frozenset(
    {
        "-I",
        "-L",
        "-n",
        "-P",
        "-d",
        "-E",
        "-a",
        "-s",
        "--max-args",
        "--replace",
        "--max-procs",
        "--delimiter",
        "--eof",
        "--arg-file",
        "--max-chars",
        "--max-lines",
    }
)
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
DOT_SLASH_RE = re.compile(r"^\./*$")

# Fallback regexes used only when shlex cannot parse unbalanced shell quotes.
FALLBACK_CMD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("rm", re.compile(r"(?:^|[;&|(\s])(?:/\S*/)?rm\s+")),
    ("git reset --hard", re.compile(r"\bgit\s+reset\s+--hard\b")),
    ("git push --force/-f", re.compile(r"\bgit\s+push\b[^\n]*(?:\s-f\b|\s--force(?:-with-lease)?\b)")),
    ("git add . / ./ / -A / --all", re.compile(r"\bgit\s+add\b[^\n]*(?:\s\./*(?=\s|$|[;&|])|\s-A(?=\s|$|[;&|])|\s--all(?=\s|$|[;&|]))")),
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
    raw = target[2:] if target.startswith("./") else target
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


def extract_unquoted_redirects(command_line: str) -> list[str]:
    """Extract target filenames from unquoted ``>`` / ``>>`` shell redirections."""
    targets: list[str] = []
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
            i += 1
            if i < n and command_line[i] in {">", "|"}:
                i += 1
            if i < n and command_line[i] == "&":
                # File-descriptor duplication (e.g. 2>&1), not a path write.
                i += 1
                continue
            while i < n and command_line[i].isspace():
                i += 1
            if i >= n:
                break
            if command_line[i] in {"'", '"'}:
                q = command_line[i]
                i += 1
                start = i
                while i < n and command_line[i] != q:
                    if command_line[i] == "\\" and q == '"':
                        i += 2
                    else:
                        i += 1
                tok = command_line[start:i]
                if tok:
                    targets.append(tok)
                i += 1
            else:
                start = i
                while i < n and not command_line[i].isspace() and command_line[i] not in {";", "&", "|", "<", ">"}:
                    i += 1
                tok = command_line[start:i]
                if tok:
                    targets.append(tok)
            continue
        i += 1
    return targets


def extract_command_substitutions(command_line: str) -> list[str]:
    """Extract inner commands from ``$(...)`` and backticks outside single quotes."""
    subs: list[str] = []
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
        if not in_single:
            if command_line[i : i + 2] == "$(":
                depth = 1
                j = i + 2
                sub_s, sub_d = False, False
                while j < n and depth > 0:
                    c = command_line[j]
                    if c == "\\" and not sub_s:
                        j += 2
                        continue
                    if c == "'" and not sub_d:
                        sub_s = not sub_s
                    elif c == '"' and not sub_s:
                        sub_d = not sub_d
                    elif not sub_s and not sub_d:
                        if c == "(":
                            depth += 1
                        elif c == ")":
                            depth -= 1
                    j += 1
                if depth == 0:
                    inner = command_line[i + 2 : j - 1].strip()
                    if inner:
                        subs.append(inner)
                    i = j
                    continue
            elif ch == "`":
                j = i + 1
                while j < n and command_line[j] != "`":
                    if command_line[j] == "\\":
                        j += 2
                    else:
                        j += 1
                if j < n:
                    inner = command_line[i + 1 : j].strip()
                    if inner:
                        subs.append(inner)
                    i = j + 1
                    continue
        i += 1
    return subs


def split_shell_segments(command_line: str) -> list[list[str]]:
    """Split a shell command string on unquoted control operators into argv lists."""
    lexer = shlex.shlex(command_line, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    tokens = list(lexer)
    segments: list[list[str]] = []
    current: list[str] = []
    for tok in tokens:
        if tok in {";", "&&", "||", "|", "&", "\n"}:
            if current:
                segments.append(current)
                current = []
        else:
            current.append(tok)
    if current:
        segments.append(current)
    return segments


def strip_env_and_wrappers(argv: list[str]) -> list[str]:
    """Advance past leading ``KEY=VAL`` assignments and simple command wrappers."""
    idx = 0
    expansions = 0
    while idx < len(argv):
        tok = argv[idx]
        if ENV_ASSIGN_RE.match(tok):
            idx += 1
            continue
        base = Path(tok).name
        if base in WRAPPER_EXECUTABLES:
            idx += 1
            arg_flags = WRAPPER_ARG_FLAGS.get(base, frozenset())
            expanded_payload: Optional[str] = None
            while idx < len(argv) and argv[idx].startswith("-"):
                flag = argv[idx]
                idx += 1
                if base == "env":
                    if flag in {"-S", "--split-string"} and idx < len(argv):
                        expanded_payload = argv[idx]
                        idx += 1
                        break
                    if flag.startswith("--split-string="):
                        expanded_payload = flag.split("=", 1)[1]
                        break
                    if flag.startswith("-S") and len(flag) > 2:
                        expanded_payload = flag[2:]
                        break
                if flag in arg_flags and idx < len(argv):
                    idx += 1
            if expanded_payload is not None and expansions < 4:
                try:
                    expanded = shlex.split(expanded_payload)
                except ValueError:
                    expanded = ["sh", "-c", expanded_payload]
                argv = expanded + argv[idx:]
                idx = 0
                expansions += 1
                continue
            if base == "timeout" and idx < len(argv):
                idx += 1  # skip <duration>
            continue
        break
    return argv[idx:]


def _xargs_inner(args: list[str]) -> list[str]:
    """Advance past ``xargs`` flags to its target command argv."""
    idx = 0
    while idx < len(args) and args[idx].startswith("-"):
        flag = args[idx]
        idx += 1
        if flag in XARGS_ARG_FLAGS and idx < len(args):
            idx += 1
    return args[idx:]


def _find_exec_cmds(args: list[str]) -> list[list[str]]:
    """Return command argvs passed to ``find -exec/-execdir/-ok/-okdir`` actions."""
    cmds: list[list[str]] = []
    i = 0
    while i < len(args):
        if args[i] in {"-exec", "-execdir", "-ok", "-okdir"}:
            j = i + 1
            while j < len(args) and args[j] not in {";", "+"}:
                j += 1
            if j > i + 1:
                cmds.append(args[i + 1 : j])
            i = j + 1
        else:
            i += 1
    return cmds


def extract_shell_c_payloads(argv: list[str]) -> list[str]:
    """Return nested shell ``-c`` scripts in direct, ``xargs``, or ``find -exec`` calls."""
    cmd = strip_env_and_wrappers(argv)
    if not cmd:
        return []
    exe = Path(cmd[0]).name
    if exe in SHELL_EXECUTABLES:
        for idx, tok in enumerate(cmd[1:], start=1):
            if tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]:
                k = idx + 1
                if k < len(cmd) and cmd[k] == "--":
                    k += 1
                if k < len(cmd):
                    return [cmd[k]]
        return []
    if exe == "xargs":
        return extract_shell_c_payloads(_xargs_inner(cmd[1:]))
    if exe == "find":
        payloads: list[str] = []
        for inner in _find_exec_cmds(cmd[1:]):
            payloads.extend(extract_shell_c_payloads(inner))
        return payloads
    return []


def inspect_segment(argv: list[str]) -> Optional[str]:
    """Return a short hazard label if ``argv`` is destructive or bulk-staging."""
    cmd = strip_env_and_wrappers(argv)
    if not cmd:
        return None
    exe = Path(cmd[0]).name
    args = cmd[1:]

    if exe in DANGEROUS_EXECUTABLES or exe.startswith("mkfs"):
        return exe
    if exe == "xargs":
        return inspect_segment(_xargs_inner(args))
    if exe == "chmod" and any(
        a == "--recursive" or (a.startswith("-") and not a.startswith("--") and "R" in a[1:])
        for a in args
    ):
        return "chmod -R"
    if exe == "find":
        if "-delete" in args:
            return "find -delete"
        for inner in _find_exec_cmds(args):
            hazard = inspect_segment(inner)
            if hazard is not None:
                return f"find -exec {hazard}"
    if exe == "git" and args:
        i = 0
        while i < len(args) and args[i].startswith("-"):
            if args[i] in {"-C", "-c", "--git-dir", "--work-tree"}:
                i += 2
            else:
                i += 1
        if i >= len(args):
            return None
        sub = args[i]
        sub_args = args[i + 1 :]
        if sub == "reset" and "--hard" in sub_args:
            return "git reset --hard"
        if sub == "clean":
            return "git clean"
        if sub == "checkout" and "--" in sub_args:
            return "git checkout --"
        if sub == "push" and any(
            a in {"--force", "--force-with-lease", "--force-if-includes"}
            or a.startswith("--force-with-lease=")
            or a.startswith("--force-if-includes=")
            or (a.startswith("-") and not a.startswith("--") and "f" in a[1:])
            or a.startswith("+")
            for a in sub_args
        ):
            return "git push --force/-f"
        if sub == "add" and any(
            a in {"-A", "--all", "*", "-u", "--update"}
            or (a.startswith("-") and not a.startswith("--") and ("A" in a[1:] or "u" in a[1:]))
            or DOT_SLASH_RE.match(a)
            for a in sub_args
        ):
            return "git add . / ./ / * / -A / -u"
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


def check_command(command_line: str, cwd: Optional[Path] = None, _depth: int = 0) -> Optional[dict[str, Any]]:
    """Evaluate a shell command (including redirects and nested subshells)."""
    # shortcut: arbitrary scripts or cp/tee/sed -i rely on OS sandbox; upgrade to sandbox policy when strict isolation is required.
    if cwd is not None:
        for target in extract_unquoted_redirects(command_line):
            decision = check_protected_write(target, cwd)
            if decision is not None:
                return decision

    if _depth < 3:
        for sub_cmd in extract_command_substitutions(command_line):
            decision = check_command(sub_cmd, cwd=cwd, _depth=_depth + 1)
            if decision is not None:
                return decision

    try:
        segments = split_shell_segments(command_line)
    except ValueError:
        for label, regex in FALLBACK_CMD_PATTERNS:
            if regex.search(command_line):
                return {
                    "decision": "force_ask",
                    "reason": f"Potentially destructive or bulk command ({label}); confirm before executing.",
                }
        return None

    for seg in segments:
        hazard = inspect_segment(seg)
        if hazard is not None:
            return {
                "decision": "force_ask",
                "reason": f"Potentially destructive or bulk command ({hazard}); confirm before executing.",
            }
        if _depth < 3:
            for nested in extract_shell_c_payloads(seg):
                decision = check_command(nested, cwd=cwd, _depth=_depth + 1)
                if decision is not None:
                    return decision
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

    cwd = resolve_cwd(payload)
    if name == "run_command":
        cmd = args.get("CommandLine")
        if isinstance(cmd, str) and cmd:
            decision = check_command(cmd, cwd=cwd)
            if decision is not None:
                return decision
        return {}

    if name in WRITE_TOOLS:
        target = extract_target_path(args)
        if target:
            decision = check_protected_write(target, cwd)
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
