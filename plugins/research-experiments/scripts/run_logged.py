#!/usr/bin/env python3
"""Zero-dependency run ledger recording code provenance and output SHA-256."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Optional

CHUNK_SIZE = 65536


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of ``path`` in 64 KB chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def normalize_path(raw: str | Path, cwd: Path) -> str:
    """Return lexical POSIX path relative to ``cwd`` (trying both lexical and resolved cwd)."""
    p = Path(raw)
    joined = Path(os.path.abspath(cwd / p)) if not p.is_absolute() else Path(os.path.abspath(p))
    for base in (Path(os.path.abspath(cwd)), cwd.resolve()):
        try:
            return joined.relative_to(base).as_posix()
        except ValueError:
            continue
    return joined.as_posix()


def capture_git_state(cwd: Path) -> dict[str, Any]:
    """Capture git commit, branch, dirty flag, and diff digest; None outside git."""
    empty = {
        "git_commit": None,
        "git_branch": None,
        "git_dirty": None,
        "git_diff_sha256": None,
    }
    try:
        inside = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return empty
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        branch = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        status = subprocess.run(
            ["git", "status", "--porcelain=v1"],
            cwd=str(cwd),
            capture_output=True,
            timeout=5,
            check=False,
        )
        if head.returncode == 0:
            diff = subprocess.run(
                ["git", "diff", "HEAD"],
                cwd=str(cwd),
                capture_output=True,
                timeout=5,
                check=False,
            )
            diff_bytes = diff.stdout
        else:
            staged = subprocess.run(
                ["git", "diff", "--cached"],
                cwd=str(cwd),
                capture_output=True,
                timeout=5,
                check=False,
            )
            unstaged = subprocess.run(
                ["git", "diff"],
                cwd=str(cwd),
                capture_output=True,
                timeout=5,
                check=False,
            )
            diff_bytes = staged.stdout + b"\n---\n" + unstaged.stdout
    except (OSError, subprocess.SubprocessError):
        return empty

    # shortcut: git_diff_sha256 hashes tracked diffs and status filenames, not untracked file contents; stage files before running if content hashing is required.
    dirty = bool(status.stdout.strip())
    diff_hash = hashlib.sha256(status.stdout + b"\n---\n" + diff_bytes).hexdigest()
    return {
        "git_commit": head.stdout.strip() if head.returncode == 0 else None,
        "git_branch": branch.stdout.strip() or None,
        "git_dirty": dirty,
        "git_diff_sha256": diff_hash,
    }


def load_ledger(ledger_path: Path) -> list[dict[str, Any]]:
    """Read valid JSONL entries from ``ledger_path``."""
    if not ledger_path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    for raw in ledger_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                entries.append(obj)
        except json.JSONDecodeError:
            continue
    return entries


def cmd_run(
    cwd: Path,
    ledger_path: Path,
    command: list[str],
    outs: list[str],
    tag: Optional[str],
    seed: Optional[str],
    note: Optional[str],
) -> int:
    """Execute ``command`` in ``cwd``, hash outputs, append JSONL record, return exit code."""
    if not cwd.is_dir():
        print(f"ERROR: working directory does not exist: {cwd}", file=sys.stderr)
        return 2
    git_info = capture_git_state(cwd)
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.monotonic()
    try:
        proc = subprocess.run(command, cwd=str(cwd), check=False)
        exit_code = proc.returncode
    except FileNotFoundError:
        print(f"ERROR: command not found: {command[0]}", file=sys.stderr)
        exit_code = 127
    except PermissionError:
        print(f"ERROR: permission denied: {command[0]}", file=sys.stderr)
        exit_code = 126
    except OSError as exc:
        print(f"ERROR: failed to execute {command[0]}: {exc}", file=sys.stderr)
        exit_code = 126
    duration = round(time.monotonic() - t0, 4)

    outputs: list[dict[str, Any]] = []
    for raw_out in outs:
        target = Path(raw_out)
        if not target.is_absolute():
            target = cwd / target
        norm = normalize_path(target, cwd)
        if target.is_dir():
            outputs.append({"path": norm, "exists": True, "is_dir": True, "bytes": None, "sha256": None})
        elif target.is_file():
            outputs.append(
                {
                    "path": norm,
                    "exists": True,
                    "bytes": target.stat().st_size,
                    "sha256": sha256_file(target),
                }
            )
        else:
            outputs.append({"path": norm, "exists": False, "bytes": None, "sha256": None})

    entry: dict[str, Any] = {
        "timestamp_utc": started,
        "tag": tag,
        "seed": seed,
        "note": note,
        "cwd": str(cwd.resolve()),
        "command": command,
        "exit_code": exit_code,
        "duration_sec": duration,
        **git_info,
        "outputs": outputs,
    }
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    return exit_code


def find_provenance(target: Path, cwd: Path, ledger_path: Path) -> dict[str, Any]:
    """Find the most recent ledger record matching ``target`` by path or SHA-256."""
    norm = normalize_path(target, cwd)
    resolved = (cwd / target).resolve() if not target.is_absolute() else target.resolve()
    exists = resolved.is_file()
    current_sha = sha256_file(resolved) if exists else None
    entries = load_ledger(ledger_path)

    matched_entry: Optional[dict[str, Any]] = None
    matched_output: Optional[dict[str, Any]] = None

    for entry in reversed(entries):
        if entry.get("exit_code") != 0:
            continue
        for out in entry.get("outputs") or []:
            if not isinstance(out, dict):
                continue
            if out.get("path") == norm:
                matched_entry = entry
                matched_output = out
                break
        if matched_entry is not None:
            break

    if matched_entry is None and current_sha is not None:
        for entry in reversed(entries):
            if entry.get("exit_code") != 0:
                continue
            for out in entry.get("outputs") or []:
                if isinstance(out, dict) and out.get("sha256") == current_sha:
                    matched_entry = entry
                    matched_output = out
                    break
            if matched_entry is not None:
                break

    if matched_entry is None or matched_output is None:
        return {
            "status": "NOT_FOUND",
            "path": norm,
            "exists": exists,
            "current_sha256": current_sha,
            "run": None,
        }

    is_dir_entry = bool(matched_output.get("is_dir"))
    if is_dir_entry:
        dir_exists = resolved.is_dir()
        return {
            "status": "DIR_EXISTS" if dir_exists else "FILE_MISSING",
            "path": norm,
            "exists": dir_exists,
            "current_sha256": None,
            "recorded_sha256": None,
            "run": matched_entry,
        }

    recorded_sha = matched_output.get("sha256")
    if not exists:
        status = "FILE_MISSING"
    elif current_sha is not None and recorded_sha == current_sha:
        status = "MATCH"
    else:
        status = "MODIFIED_SINCE_RUN"

    return {
        "status": status,
        "path": norm,
        "exists": exists,
        "current_sha256": current_sha,
        "recorded_sha256": recorded_sha,
        "run": matched_entry,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run and log provenance-tracked experiments.")
    parser.add_argument("--tag", help="Short label for this run (e.g. baseline, gate)")
    parser.add_argument("--seed", help="Random seed used by the run")
    parser.add_argument("--note", help="Short description of parameters or purpose")
    parser.add_argument("--out", action="append", default=[], help="Expected output path to hash")
    parser.add_argument("--ledger", help="Path to ledger JSONL (default: <cwd>/runs/ledger.jsonl)")
    parser.add_argument("--cwd", default=".", help="Working directory for the command")
    parser.add_argument("--find", help="Look up provenance of an output file in the ledger")
    parser.add_argument("--tail", type=int, help="Print the last N ledger runs")
    parser.add_argument("--json", action="store_true", help="Emit JSON output for --find/--tail")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Command to execute after '--'")
    ns = parser.parse_args(argv)

    cwd = Path(os.path.abspath(ns.cwd))
    ledger_path = Path(ns.ledger) if ns.ledger else (cwd / "runs" / "ledger.jsonl")
    if not ledger_path.is_absolute():
        ledger_path = cwd / ledger_path

    if ns.find:
        res = find_provenance(Path(ns.find), cwd, ledger_path)
        if ns.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"{res['status']}: {res['path']}")
            if res["run"]:
                r = res["run"]
                print(
                    f"  timestamp={r.get('timestamp_utc')} commit={r.get('git_commit')} "
                    f"exit={r.get('exit_code')} tag={r.get('tag')}"
                )
        return 1 if res["status"] == "NOT_FOUND" else 0

    if ns.tail is not None:
        entries = load_ledger(ledger_path)
        recent = entries[-max(ns.tail, 0) :] if ns.tail > 0 else []
        if ns.json:
            print(json.dumps(recent, indent=2))
        else:
            for e in recent:
                cmd_str = " ".join(str(x) for x in e.get("command") or [])
                print(
                    f"{e.get('timestamp_utc')}  exit={e.get('exit_code')}  "
                    f"tag={e.get('tag') or '-'}  {cmd_str}"
                )
        return 0

    cmd = list(ns.command)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        parser.error("Provide a command after '--', or use --find / --tail.")
        return 2

    return cmd_run(
        cwd=cwd,
        ledger_path=ledger_path,
        command=cmd,
        outs=list(ns.out),
        tag=ns.tag,
        seed=ns.seed,
        note=ns.note,
    )


if __name__ == "__main__":
    raise SystemExit(main())
