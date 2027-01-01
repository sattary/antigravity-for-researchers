#!/usr/bin/env python3
"""Zero-dependency run ledger recording code provenance and output SHA-256."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import time
from typing import Any, Optional

CHUNK_SIZE = 65536
DEFAULT_MAX_HASH_BYTES = 104857600
SCHEDULER_ENV_VARS = (
    "SLURM_JOB_ID",
    "SLURM_ARRAY_JOB_ID",
    "SLURM_ARRAY_TASK_ID",
    "SLURM_CPUS_PER_TASK",
    "PBS_JOBID",
    "JOB_ID",
)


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


def normalize_path(raw: str | Path, cwd: Path, root: Optional[Path] = None) -> str:
    """Return lexical POSIX path relative to ``root`` (default ``cwd``) when inside."""
    base_root = root or cwd
    p = Path(raw)
    joined = Path(os.path.abspath(cwd / p)) if not p.is_absolute() else Path(os.path.abspath(p))
    try:
        rel_to_cwd = joined.relative_to(Path(os.path.abspath(cwd)))
        joined = Path(os.path.abspath(cwd.resolve() / rel_to_cwd))
    except ValueError:
        pass
    bases = (
        Path(os.path.abspath(base_root)),
        base_root.resolve(),
        Path(os.path.abspath(cwd)),
        cwd.resolve(),
    )
    for base in bases:
        try:
            return joined.relative_to(base).as_posix()
        except ValueError:
            continue
    return joined.as_posix()


def detect_project_root(cwd: Path) -> Path:
    """Return git toplevel if inside a repo, else nearest ancestor with project markers."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return Path(proc.stdout.strip()).resolve()
    except (OSError, subprocess.SubprocessError):
        pass
    home = Path.home().resolve()
    cur = cwd.resolve()
    for _ in range(8):
        if (cur / ".git").exists() or (cur / ".agents").is_dir() or (cur / "runs").is_dir():
            return cur
        if cur == cur.parent or cur == home:
            break
        cur = cur.parent
    return cwd.resolve()


def _is_excluded(path: Path, excluded: list[Path]) -> bool:
    resolved = path.resolve()
    for item in excluded:
        try:
            resolved.relative_to(item)
            return True
        except ValueError:
            continue
    return False


def hash_directory(
    dir_path: Path,
    root: Path,
    max_hash_bytes: int,
) -> dict[str, Any]:
    """Hash every file under ``dir_path`` into a deterministic manifest."""
    entries: list[tuple[str, Path, int]] = []
    for dirpath, dirnames, filenames in os.walk(dir_path, followlinks=False):
        dirnames.sort()
        for name in sorted(filenames):
            full = Path(dirpath) / name
            if not full.is_file():
                continue
            rel = full.relative_to(dir_path).as_posix()
            entries.append((rel, full, full.stat().st_size))
    entries.sort(key=lambda item: item[0])
    total_bytes = sum(item[2] for item in entries)
    if total_bytes > max_hash_bytes:
        return {
            "manifest_sha256": None,
            "manifest": None,
            "file_count": len(entries),
            "total_bytes": total_bytes,
            "hash_skipped_reason": (
                f"directory_bytes_exceed_max_hash_bytes:{total_bytes}>{max_hash_bytes}"
            ),
        }
    manifest: list[dict[str, Any]] = []
    digest = hashlib.sha256()
    for rel, full, size in entries:
        try:
            file_sha = sha256_file(full)
        except OSError as exc:
            return {
                "manifest_sha256": None,
                "manifest": None,
                "file_count": len(entries),
                "total_bytes": total_bytes,
                "hash_skipped_reason": f"unreadable_file:{rel}:{exc.__class__.__name__}",
            }
        manifest.append({"path": rel, "bytes": size, "sha256": file_sha})
        digest.update(f"{rel}\t{size}\t{file_sha}\n".encode("utf-8"))
    return {
        "manifest_sha256": digest.hexdigest(),
        "manifest": manifest,
        "file_count": len(entries),
        "total_bytes": total_bytes,
        "hash_skipped_reason": None,
    }


def capture_git_state(
    cwd: Path,
    root: Optional[Path] = None,
    max_hash_bytes: int = DEFAULT_MAX_HASH_BYTES,
    excluded: Optional[list[Path]] = None,
) -> dict[str, Any]:
    """Capture commit, branch, dirty flag, and tracked+untracked content digest."""
    empty = {
        "git_commit": None,
        "git_branch": None,
        "git_dirty": None,
        "git_diff_sha256": None,
        "hash_skipped_reason": None,
    }
    project_root = root or cwd
    skip_paths = excluded or []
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
        top_proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        repo_top = Path(top_proc.stdout.strip()) if top_proc.returncode == 0 else project_root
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
            ["git", "status", "--porcelain=v1", "-z", "-uall"],
            cwd=str(cwd),
            capture_output=True,
            timeout=5,
            check=False,
        )
        if head.returncode == 0:
            diff = subprocess.run(
                ["git", "diff", "HEAD", "--binary"],
                cwd=str(cwd),
                capture_output=True,
                timeout=5,
                check=False,
            )
            diff_bytes = diff.stdout
        else:
            staged = subprocess.run(
                ["git", "diff", "--cached", "--binary"],
                cwd=str(cwd),
                capture_output=True,
                timeout=5,
                check=False,
            )
            unstaged = subprocess.run(
                ["git", "diff", "--binary"],
                cwd=str(cwd),
                capture_output=True,
                timeout=5,
                check=False,
            )
            diff_bytes = staged.stdout + b"\n---\n" + unstaged.stdout
        untracked_proc = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "-z", "--full-name"],
            cwd=str(repo_top),
            capture_output=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return empty

    status_tokens = [tok for tok in status.stdout.split(b"\0") if tok]
    kept_status: list[bytes] = []
    for tok in status_tokens:
        rel = tok[3:] if len(tok) > 3 else tok
        if _is_excluded(repo_top / os.fsdecode(rel), skip_paths):
            continue
        kept_status.append(tok)
    status_bytes = b"\0".join(kept_status)

    untracked_paths: list[tuple[str, Path]] = []
    for raw_tok in untracked_proc.stdout.split(b"\0"):
        if not raw_tok:
            continue
        full = repo_top / os.fsdecode(raw_tok)
        if _is_excluded(full, skip_paths):
            continue
        if not full.is_file():
            continue
        untracked_paths.append((os.fsdecode(raw_tok), full))
    untracked_paths.sort(key=lambda item: item[0])

    skipped_reason: Optional[str] = None
    untracked_digest = hashlib.sha256()
    total_untracked = sum(item[1].stat().st_size for item in untracked_paths)
    if total_untracked > max_hash_bytes:
        skipped_reason = (
            f"untracked_bytes_exceed_max_hash_bytes:{total_untracked}>{max_hash_bytes}"
        )
        untracked_digest.update(b"untracked:skipped")
    else:
        for rel_name, full in untracked_paths:
            try:
                content_sha = sha256_file(full)
            except OSError as exc:
                skipped_reason = f"untracked_unreadable:{rel_name}:{exc.__class__.__name__}"
                untracked_digest = hashlib.sha256(b"untracked:unreadable")
                break
            untracked_digest.update(f"{rel_name}\0{full.stat().st_size}\0{content_sha}\n".encode())

    dirty = bool(kept_status)
    combined = hashlib.sha256()
    combined.update(status_bytes)
    combined.update(b"\n---\n")
    combined.update(diff_bytes)
    combined.update(b"\n---\n")
    combined.update(untracked_digest.digest())
    return {
        "git_commit": head.stdout.strip() if head.returncode == 0 else None,
        "git_branch": branch.stdout.strip() or None,
        "git_dirty": dirty,
        "git_diff_sha256": combined.hexdigest(),
        "hash_skipped_reason": skipped_reason,
    }


def collect_environment() -> dict[str, Any]:
    """Collect portable environment provenance and optional GPU/scheduler details."""
    info: dict[str, Any] = {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "hostname": socket.gethostname(),
        "packages_sha256": None,
        "scheduler": {},
    }
    try:
        packages = set()
        for dist in importlib.metadata.distributions():
            name = dist.metadata.get("Name") if dist.metadata is not None else None
            version = dist.version
            if name and version:
                packages.add(f"{name}=={version}")
        digest = hashlib.sha256()
        for item in sorted(packages):
            digest.update((item + "\n").encode("utf-8"))
        info["packages_sha256"] = digest.hexdigest()
    except Exception:
        info["packages_sha256"] = None
    scheduler: dict[str, str] = {}
    for key in SCHEDULER_ENV_VARS:
        val = os.environ.get(key)
        if val:
            scheduler[key] = val
    info["scheduler"] = scheduler
    nvidia = shutil.which("nvidia-smi")
    if nvidia:
        try:
            proc = subprocess.run(
                [nvidia, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            text = proc.stdout.strip()
            info["gpu"] = text or None
        except (OSError, subprocess.SubprocessError):
            info["gpu"] = None
    return info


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


def _hash_input_target(
    raw: str,
    cwd: Path,
    root: Path,
    max_hash_bytes: int,
) -> dict[str, Any]:
    target = Path(raw)
    if not target.is_absolute():
        target = cwd / target
    norm = normalize_path(target, cwd, root)
    if target.is_dir():
        info = hash_directory(target, root, max_hash_bytes)
        return {
            "path": norm,
            "kind": "dir",
            "exists": True,
            "bytes": None,
            "sha256": None,
            "manifest_sha256": info["manifest_sha256"],
            "manifest": info["manifest"],
            "file_count": info["file_count"],
            "total_bytes": info["total_bytes"],
            "hash_skipped_reason": info["hash_skipped_reason"],
        }
    if target.is_file():
        size = target.stat().st_size
        if size > max_hash_bytes:
            return {
                "path": norm,
                "kind": "file",
                "exists": True,
                "bytes": size,
                "sha256": None,
                "hash_skipped_reason": (
                    f"input_file_bytes_exceed_max_hash_bytes:{size}>{max_hash_bytes}"
                ),
            }
        return {
            "path": norm,
            "kind": "file",
            "exists": True,
            "bytes": size,
            "sha256": sha256_file(target),
            "hash_skipped_reason": None,
        }
    return {
        "path": norm,
        "kind": "missing",
        "exists": False,
        "bytes": None,
        "sha256": None,
        "hash_skipped_reason": None,
    }


def _hash_output_target(
    raw: str,
    cwd: Path,
    root: Path,
    max_hash_bytes: int,
) -> dict[str, Any]:
    target = Path(raw)
    if not target.is_absolute():
        target = cwd / target
    norm = normalize_path(target, cwd, root)
    if target.is_dir():
        info = hash_directory(target, root, max_hash_bytes)
        entry: dict[str, Any] = {
            "path": norm,
            "exists": True,
            "is_dir": True,
            "bytes": None,
            "sha256": None,
            "manifest_sha256": info["manifest_sha256"],
            "manifest": info["manifest"],
            "file_count": info["file_count"],
            "total_bytes": info["total_bytes"],
        }
        if info["hash_skipped_reason"]:
            entry["hash_skipped_reason"] = info["hash_skipped_reason"]
        return entry
    if target.is_file():
        return {
            "path": norm,
            "exists": True,
            "bytes": target.stat().st_size,
            "sha256": sha256_file(target),
        }
    return {"path": norm, "exists": False, "bytes": None, "sha256": None}


def _unique_log_path(log_dir: Path, timestamp: str, tag: Optional[str]) -> Path:
    safe_tag = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in (tag or "run"))
    base = f"{timestamp.replace(':', '').replace('-', '')}_{os.getpid()}_{safe_tag[:40]}"
    candidate = log_dir / f"{base}.log"
    counter = 1
    while candidate.exists():
        candidate = log_dir / f"{base}_{counter}.log"
        counter += 1
    return candidate


def cmd_run(
    cwd: Path,
    ledger_path: Path,
    command: list[str],
    outs: list[str],
    ins: list[str],
    tag: Optional[str],
    seed: Optional[str],
    note: Optional[str],
    log_dir: Path,
    max_hash_bytes: int,
) -> int:
    """Execute ``command`` in ``cwd``, hash outputs, append JSONL record, return exit code."""
    if not cwd.is_dir():
        print(f"ERROR: working directory does not exist: {cwd}", file=sys.stderr)
        return 2
    root = detect_project_root(cwd)
    excluded = [log_dir.resolve(), ledger_path.resolve()]
    pre_git = capture_git_state(cwd, root, max_hash_bytes, excluded)

    inputs = [_hash_input_target(raw, cwd, root, max_hash_bytes) for raw in ins]
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    seed_value = int(seed) if seed is not None else None
    child_env = os.environ.copy()
    if seed_value is not None:
        child_env["PYTHONHASHSEED"] = str(seed_value)
        child_env["AFR_SEED"] = str(seed_value)
        child_env["SEED"] = str(seed_value)

    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = _unique_log_path(log_dir, started, tag)
    t0 = time.monotonic()
    exit_code = 0
    try:
        with log_path.open("wb") as log_fh:
            def tee(data: bytes) -> None:
                log_fh.write(data)
                log_fh.flush()
                try:
                    sys.stdout.buffer.write(data)
                    sys.stdout.buffer.flush()
                except (AttributeError, OSError):
                    pass

            try:
                proc = subprocess.Popen(
                    command,
                    cwd=str(cwd),
                    env=child_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                )
                assert proc.stdout is not None
                while True:
                    chunk = proc.stdout.read(4096)
                    if not chunk:
                        break
                    tee(chunk)
                proc.stdout.close()
                exit_code = proc.wait()
            except FileNotFoundError:
                msg = f"ERROR: command not found: {command[0]}\n".encode()
                tee(msg)
                exit_code = 127
            except PermissionError:
                msg = f"ERROR: permission denied: {command[0]}\n".encode()
                tee(msg)
                exit_code = 126
            except OSError as exc:
                msg = f"ERROR: failed to execute {command[0]}: {exc}\n".encode()
                tee(msg)
                exit_code = 126
    except OSError as exc:
        print(f"ERROR: failed to open log file {log_path}: {exc}", file=sys.stderr)
        return 2
    duration = round(time.monotonic() - t0, 4)

    log_info = {
        "path": normalize_path(log_path, cwd, root),
        "sha256": sha256_file(log_path),
        "bytes": log_path.stat().st_size,
    }
    outputs = [_hash_output_target(raw, cwd, root, max_hash_bytes) for raw in outs]
    post_git = capture_git_state(cwd, root, max_hash_bytes, excluded)
    code_changed = any(
        pre_git.get(key) != post_git.get(key)
        for key in ("git_commit", "git_branch", "git_dirty", "git_diff_sha256")
    )
    env_info = collect_environment()
    top_skip = pre_git.get("hash_skipped_reason") or post_git.get("hash_skipped_reason")
    if not top_skip:
        for item in inputs + outputs:
            if item.get("hash_skipped_reason"):
                top_skip = item["hash_skipped_reason"]
                break

    entry: dict[str, Any] = {
        "timestamp_utc": started,
        "tag": tag,
        "seed": seed,
        "seed_injected": seed_value is not None,
        "note": note,
        "cwd": normalize_path(cwd, cwd, root),
        "project_root": normalize_path(root, cwd, root),
        "command": command,
        "exit_code": exit_code,
        "duration_sec": duration,
        "git_commit": pre_git.get("git_commit"),
        "git_branch": pre_git.get("git_branch"),
        "git_dirty": pre_git.get("git_dirty"),
        "git_diff_sha256": pre_git.get("git_diff_sha256"),
        "git_pre": pre_git,
        "git_post": post_git,
        "code_changed_during_run": code_changed,
        "hash_skipped_reason": top_skip,
        "inputs": inputs,
        "outputs": outputs,
        "log": log_info,
    }
    entry.update(env_info)
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    return exit_code


def find_provenance(
    target: Path,
    cwd: Path,
    ledger_path: Path,
    max_hash_bytes: int = DEFAULT_MAX_HASH_BYTES,
) -> dict[str, Any]:
    """Find the most recent ledger record matching ``target`` by path or SHA-256."""
    root = detect_project_root(cwd)
    norm = normalize_path(target, cwd, root)
    resolved = (cwd / target).resolve() if not target.is_absolute() else target.resolve()
    exists = resolved.is_file()
    is_dir = resolved.is_dir()
    current_sha = sha256_file(resolved) if exists else None
    current_manifest: Optional[dict[str, Any]] = None
    if is_dir:
        current_manifest = hash_directory(resolved, root, max_hash_bytes)
    entries = load_ledger(ledger_path)

    matched_entry: Optional[dict[str, Any]] = None
    matched_output: Optional[dict[str, Any]] = None

    for entry in reversed(entries):
        if entry.get("exit_code") != 0:
            continue
        for out in entry.get("outputs") or []:
            if isinstance(out, dict) and out.get("path") == norm:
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
                if isinstance(out, dict) and out.get("sha256") == current_sha and not out.get("is_dir"):
                    matched_entry = entry
                    matched_output = out
                    break
            if matched_entry is not None:
                break

    if matched_entry is None or matched_output is None:
        return {
            "status": "NOT_FOUND",
            "path": norm,
            "exists": exists or is_dir,
            "current_sha256": current_sha,
            "run": None,
        }

    if matched_output.get("is_dir"):
        if not is_dir:
            return {
                "status": "FILE_MISSING",
                "path": norm,
                "exists": False,
                "current_sha256": None,
                "recorded_sha256": None,
                "recorded_manifest_sha256": matched_output.get("manifest_sha256"),
                "current_manifest_sha256": None,
                "run": matched_entry,
            }
        recorded_manifest = matched_output.get("manifest_sha256")
        current_manifest_sha = current_manifest["manifest_sha256"] if current_manifest else None
        if not recorded_manifest or current_manifest_sha is None:
            return {
                "status": "DIR_EXISTS",
                "path": norm,
                "exists": True,
                "current_sha256": None,
                "recorded_sha256": None,
                "recorded_manifest_sha256": recorded_manifest,
                "current_manifest_sha256": current_manifest_sha,
                "run": matched_entry,
            }
        status = "MATCH" if recorded_manifest == current_manifest_sha else "MODIFIED_SINCE_RUN"
        return {
            "status": status,
            "path": norm,
            "exists": True,
            "current_sha256": None,
            "recorded_sha256": None,
            "recorded_manifest_sha256": recorded_manifest,
            "current_manifest_sha256": current_manifest_sha,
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
    parser.add_argument("--seed", help="Integer random seed injected into the child env")
    parser.add_argument("--note", help="Short description of parameters or purpose")
    parser.add_argument("--out", action="append", default=[], help="Expected output path to hash")
    parser.add_argument("--in", dest="inputs", action="append", default=[], help="Input path to hash before running")
    parser.add_argument("--ledger", help="Path to ledger JSONL (default: <cwd>/runs/ledger.jsonl)")
    parser.add_argument("--log-dir", default="runs/logs", help="Directory for run logs (default: runs/logs)")
    parser.add_argument(
        "--max-hash-bytes",
        type=int,
        default=DEFAULT_MAX_HASH_BYTES,
        help="Byte budget for untracked files and directory manifests (default: 100 MB)",
    )
    parser.add_argument("--cwd", default=".", help="Working directory for the command")
    parser.add_argument("--find", help="Look up provenance of an output file or directory")
    parser.add_argument("--tail", type=int, help="Print the last N ledger runs")
    parser.add_argument("--json", action="store_true", help="Emit JSON output for --find/--tail")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Command to execute after '--'")
    ns = parser.parse_args(argv)

    cwd = Path(os.path.abspath(ns.cwd))
    ledger_path = Path(ns.ledger) if ns.ledger else (cwd / "runs" / "ledger.jsonl")
    if not ledger_path.is_absolute():
        ledger_path = cwd / ledger_path
    log_dir = Path(ns.log_dir)
    if not log_dir.is_absolute():
        log_dir = cwd / log_dir
    if ns.max_hash_bytes < 0:
        parser.error("--max-hash-bytes must be non-negative")

    if ns.find:
        res = find_provenance(Path(ns.find), cwd, ledger_path, ns.max_hash_bytes)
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
        return 0 if res["status"] == "MATCH" else 1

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
    if ns.seed is not None:
        try:
            int(ns.seed)
        except ValueError:
            parser.error("--seed must be an integer")

    return cmd_run(
        cwd=cwd,
        ledger_path=ledger_path,
        command=cmd,
        outs=list(ns.out),
        ins=list(ns.inputs),
        tag=ns.tag,
        seed=ns.seed,
        note=ns.note,
        log_dir=log_dir,
        max_hash_bytes=ns.max_hash_bytes,
    )


if __name__ == "__main__":
    raise SystemExit(main())
