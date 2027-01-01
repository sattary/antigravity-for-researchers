"""Shared secure state helpers for research-core hooks."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import time
from typing import Any

RUNTIME_PREFIX = "afr-research-core-"


def runtime_dir() -> Path | None:
    """Return the per-user 0700 runtime directory, or None if unsafe/unavailable."""
    uid = os.getuid()
    candidates: list[Path] = []
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg and os.path.isabs(xdg):
        candidates.append(Path(xdg))
    candidates.append(Path(tempfile.gettempdir()))
    for parent in candidates:
        try:
            if parent.is_symlink() or not parent.is_dir():
                continue
            candidate = parent / f"{RUNTIME_PREFIX}{uid}"
            if candidate.is_symlink():
                continue
            if not candidate.exists():
                try:
                    os.mkdir(candidate, 0o700)
                except FileExistsError:
                    pass
            fd = os.open(candidate, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                st = os.fstat(fd)
            finally:
                os.close(fd)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != uid:
                continue
            if stat.S_IMODE(st.st_mode) != 0o700:
                os.chmod(candidate, 0o700)
                st = os.lstat(candidate)
                if stat.S_IMODE(st.st_mode) != 0o700:
                    continue
            return candidate
        except OSError:
            continue
    return None


def scratch_base(payload: dict[str, Any]) -> Path | None:
    """Return the artifact scratch directory or the secure runtime fallback."""
    art_dir = payload.get("artifactDirectoryPath")
    if isinstance(art_dir, str) and art_dir.strip():
        return Path(art_dir) / "scratch"
    return runtime_dir()


def state_digest(workspace: str, conv_id: str) -> str:
    """Return a stable short digest for a workspace and conversation pair."""
    raw = f"{workspace}\0{conv_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def prepare_dir(path: Path) -> None:
    """Create a state directory and refuse a symlink at the final component."""
    if path.is_symlink():
        raise OSError(f"refusing symlink state directory: {path}")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink() or not path.is_dir():
        raise OSError(f"unsafe state directory: {path}")


def read_json_state(path: Path) -> dict[str, Any]:
    """Read a JSON object from a regular file without following symlinks."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return {}
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return {}
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            fd = -1
            data = json.loads(fh.read())
    except (OSError, ValueError):
        return {}
    finally:
        if fd >= 0:
            os.close(fd)
    return data if isinstance(data, dict) else {}


def atomic_write_json(path: Path, data: Any) -> None:
    """Write JSON atomically via a same-directory temp file and os.replace."""
    directory = path.parent
    prepare_dir(directory)
    if path.is_symlink():
        raise OSError(f"refusing symlink state file: {path}")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(directory))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def consume_json_file(path: Path) -> Any | None:
    """Claim a queued JSON file by atomic rename, read it safely, then remove it."""
    if path.is_symlink():
        return None
    claim = path.with_name(f".{path.name}.consume.{os.getpid()}.{time.time_ns()}")
    try:
        os.rename(path, claim)
    except OSError:
        return None
    try:
        fd = os.open(claim, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        try:
            os.unlink(claim)
        except OSError:
            pass
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            fd = -1
            try:
                return json.loads(fh.read())
            except ValueError:
                return None
    except OSError:
        return None
    finally:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(claim)
        except OSError:
            pass
