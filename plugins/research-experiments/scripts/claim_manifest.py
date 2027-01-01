#!/usr/bin/env python3
"""Record and verify claim-to-artifact SHA-256 bindings in audits/claim-manifest.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Optional

CHUNK_SIZE = 65536


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def dir_manifest_sha256(dir_path: Path) -> str:
    entries: list[tuple[str, Path]] = []
    for dirpath, dirnames, filenames in os.walk(dir_path, followlinks=False):
        dirnames.sort()
        for name in sorted(filenames):
            full = Path(dirpath) / name
            if full.is_file():
                entries.append((full.relative_to(dir_path).as_posix(), full))
    entries.sort(key=lambda item: item[0])
    digest = hashlib.sha256()
    for rel, full in entries:
        digest.update(f"{rel}\t{full.stat().st_size}\t{sha256_file(full)}\n".encode("utf-8"))
    return digest.hexdigest()


def normalize_rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def resolve_root(raw: Optional[str]) -> Path:
    if raw:
        return Path(raw).resolve()
    cwd = Path.cwd().resolve()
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
    return cwd


def git_commit(root: Path) -> Optional[str]:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _is_git_repo(root: Path) -> bool:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.returncode == 0 and proc.stdout.strip() == "true"
    except (OSError, subprocess.SubprocessError):
        return False


def _is_tracked(root: Path, path: Path) -> bool:
    rel = normalize_rel(path, root)
    try:
        proc = subprocess.run(
            ["git", "ls-files", "--error-unmatch", "--", rel],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def hash_path_entry(raw: str, root: Path) -> dict[str, Any]:
    p = Path(raw)
    target = p if p.is_absolute() else (root / p)
    if not target.exists():
        raise FileNotFoundError(f"bound path does not exist: {raw}")
    rel = normalize_rel(target, root)
    if target.is_dir():
        return {"path": rel, "is_dir": True, "manifest_sha256": dir_manifest_sha256(target)}
    return {"path": rel, "sha256": sha256_file(target)}


def load_manifest(manifest_path: Path) -> dict[str, Any]:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"version": 1, "claims": data}
    if not isinstance(data, dict):
        raise ValueError("manifest must be a JSON object or list")
    claims = data.get("claims")
    if not isinstance(claims, list):
        raise ValueError("manifest must contain a 'claims' list")
    return data


def write_manifest(manifest_path: Path, manifest: dict[str, Any]) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def build_claim(args: argparse.Namespace, root: Path) -> dict[str, Any]:
    doc_path = Path(args.doc)
    doc_target = doc_path if doc_path.is_absolute() else (root / doc_path)
    if not doc_target.is_file():
        raise FileNotFoundError(f"doc file does not exist: {args.doc}")
    if args.line < 1:
        raise ValueError("--line must be a positive integer")
    record: dict[str, Any] = {
        "claim_id": args.claim_id,
        "doc": normalize_rel(doc_target, root),
        "line": args.line,
        "doc_sha256": sha256_file(doc_target),
        "git_commit": git_commit(root),
        "run_id": args.run_id,
        "inputs": [hash_path_entry(p, root) for p in args.inputs],
        "outputs": [hash_path_entry(p, root) for p in args.outputs],
        "log": hash_path_entry(args.log, root) if args.log else None,
        "prereg": hash_path_entry(args.prereg, root) if args.prereg else None,
    }
    return record


def _artifact_items(claim: dict[str, Any]) -> list[tuple[str, str, Optional[str], Optional[bool]]]:
    items: list[tuple[str, str, Optional[str], Optional[bool]]] = []
    doc = claim.get("doc")
    if isinstance(doc, str) and doc:
        items.append(("doc", doc, claim.get("doc_sha256"), None))

    def add_group(label: str, value: Any, fallback_sha: Optional[str] = None) -> None:
        if isinstance(value, dict) and "path" not in value and "file" not in value:
            for key, val in value.items():
                if isinstance(val, dict):
                    sha = val.get("sha256") or val.get("manifest_sha256")
                    is_dir = bool(val.get("is_dir"))
                else:
                    sha = str(val) if isinstance(val, str) else None
                    is_dir = None
                items.append((label, str(key), sha, is_dir))
            return
        if isinstance(value, dict):
            value = [value]
        if not isinstance(value, list):
            return
        for entry in value:
            if isinstance(entry, str):
                items.append((label, entry, fallback_sha, None))
            elif isinstance(entry, dict):
                path = entry.get("path") or entry.get("file")
                if not isinstance(path, str):
                    continue
                sha = entry.get("sha256") or entry.get("manifest_sha256")
                is_dir = entry.get("is_dir")
                if sha is None and fallback_sha is not None:
                    sha = fallback_sha
                items.append((label, path, sha if isinstance(sha, str) else None, is_dir))
    add_group("inputs", claim.get("inputs"))
    add_group("outputs", claim.get("outputs"))
    for field in ("log", "prereg"):
        val = claim.get(field)
        if val is None:
            continue
        add_group(field, val, claim.get(f"{field}_sha256"))
    return items


def verify_claim(
    claim: dict[str, Any], root: Path, allow_untracked: bool, in_git: bool
) -> dict[str, Any]:
    failures: list[str] = []
    claim_id = claim.get("claim_id")
    if not isinstance(claim_id, str) or not claim_id:
        failures.append("missing claim_id")
    doc = claim.get("doc")
    if not isinstance(doc, str) or not doc:
        failures.append("missing doc")
    line = claim.get("line")
    if not isinstance(line, int) or line < 1:
        failures.append("missing or invalid line")
    checked = 0
    for label, raw_path, expected_sha, is_dir in _artifact_items(claim):
        checked += 1
        p = Path(raw_path)
        target = p if p.is_absolute() else (root / p)
        rel = normalize_rel(target, root)
        if not target.exists():
            failures.append(f"{label} missing: {rel}")
            continue
        if in_git and not allow_untracked and not _is_tracked(root, target):
            failures.append(f"{label} untracked: {rel}")
        if expected_sha:
            if target.is_dir():
                actual = dir_manifest_sha256(target)
            else:
                actual = sha256_file(target)
            if actual != expected_sha:
                failures.append(f"{label} sha256 mismatch: {rel}")
    return {
        "claim_id": claim_id,
        "ok": not failures,
        "checked": checked,
        "failures": failures,
    }


def verify_manifest(
    manifest_path: Path,
    root: Path,
    allow_untracked: bool,
    only_claim: Optional[str],
) -> tuple[int, dict[str, Any]]:
    if not manifest_path.is_file():
        return 1, {
            "ok": False,
            "manifest": str(manifest_path),
            "failures": [f"manifest missing: {normalize_rel(manifest_path, root)}"],
            "claims": [],
        }
    try:
        manifest = load_manifest(manifest_path)
    except (json.JSONDecodeError, ValueError, OSError) as exc:
        return 1, {
            "ok": False,
            "manifest": normalize_rel(manifest_path, root),
            "failures": [f"manifest unreadable: {exc}"],
            "claims": [],
        }
    claims = [c for c in manifest.get("claims") or [] if isinstance(c, dict)]
    if only_claim is not None:
        claims = [c for c in claims if c.get("claim_id") == only_claim]
        if not claims:
            return 1, {
                "ok": False,
                "manifest": normalize_rel(manifest_path, root),
                "failures": [f"claim not found: {only_claim}"],
                "claims": [],
            }
    in_git = _is_git_repo(root)
    results = [verify_claim(c, root, allow_untracked, in_git) for c in claims]
    failures = [
        f"{res['claim_id']}: {msg}" for res in results for msg in res["failures"]
    ]
    ok = bool(results) and not failures
    if not results:
        failures.append("manifest has no claims")
    return (0 if ok else 1), {
        "ok": ok,
        "manifest": normalize_rel(manifest_path, root),
        "failures": failures,
        "claims": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Record and verify claim-to-artifact hash bindings."
    )
    parser.add_argument("--manifest", help="Manifest path (default: <root>/audits/claim-manifest.json)")
    parser.add_argument("--root", help="Project root (default: git toplevel or cwd)")
    parser.add_argument("--add", action="store_true", help="Add or replace a claim record")
    parser.add_argument("--verify", action="store_true", help="Verify every claim in the manifest")
    parser.add_argument(
        "--check",
        nargs="?",
        const="*",
        default=None,
        help="Verify the manifest, optionally for one claim id",
    )
    parser.add_argument("--claim-id", help="Claim identifier for --add")
    parser.add_argument("--doc", help="Document path for --add")
    parser.add_argument("--line", type=int, help="Line number in doc for --add")
    parser.add_argument("--input", dest="inputs", action="append", default=[], help="Input artifact path")
    parser.add_argument("--output", dest="outputs", action="append", default=[], help="Output artifact path")
    parser.add_argument("--log", help="Run log path")
    parser.add_argument("--prereg", help="Preregistration or protocol path")
    parser.add_argument("--run-id", help="Optional run identifier")
    parser.add_argument("--allow-untracked", action="store_true", help="Allow untracked bound files")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    root = resolve_root(args.root)
    manifest_path = Path(args.manifest) if args.manifest else (root / "audits" / "claim-manifest.json")
    if not manifest_path.is_absolute():
        manifest_path = root / manifest_path

    if args.add:
        if not args.claim_id or not args.doc or args.line is None:
            parser.error("--add requires --claim-id, --doc, and --line")
        try:
            manifest = (
                load_manifest(manifest_path)
                if manifest_path.is_file()
                else {"version": 1, "claims": []}
            )
            record = build_claim(args, root)
        except (FileNotFoundError, ValueError, json.JSONDecodeError, OSError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        claims = [c for c in manifest.get("claims") or [] if isinstance(c, dict)]
        replaced = False
        for idx, existing in enumerate(claims):
            if existing.get("claim_id") == record["claim_id"]:
                claims[idx] = record
                replaced = True
                break
        if not replaced:
            claims.append(record)
        manifest["version"] = manifest.get("version", 1)
        manifest["claims"] = claims
        write_manifest(manifest_path, manifest)
        if args.json:
            print(json.dumps(record, indent=2))
        else:
            print(f"added claim {record['claim_id']} -> {normalize_rel(manifest_path, root)}")
        return 0

    if args.verify or args.check is not None:
        only = None
        if args.check is not None and args.check != "*":
            only = args.check
        rc, report = verify_manifest(manifest_path, root, args.allow_untracked, only)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"manifest: {report.get('manifest')}")
            if report["ok"]:
                print(f"OK: {len(report['claims'])} claim(s) verified")
            else:
                for msg in report["failures"]:
                    print(f"FAIL: {msg}")
        return rc

    parser.error("Choose --add, --verify, or --check.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
