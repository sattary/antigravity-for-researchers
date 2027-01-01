#!/usr/bin/env python3
"""Dump a Jupyter (.ipynb) notebook to readable text so its pipeline can be
documented. Also handles plain source files (.py, .jl, .c, ...).

Usage:
    python3 dump_code.py <outdir> <file> [<file> ...]

For each notebook it writes <base>.outline.txt (one line per cell) and
<base>.full.txt (every cell in full). For a plain source file it writes
<base>.full.txt.
"""

from __future__ import annotations

import json
import os
import sys

BAR = "=" * 90


def sanitize_base(path: str) -> str:
    base = os.path.splitext(os.path.basename(path))[0]
    base = base.replace(" ", "_").replace("(", "").replace(")", "")
    return base or "output"


def unique_base(raw_base: str, suffixes: tuple[str, ...], used: set[str]) -> str:
    candidate = raw_base
    suffix = 2
    while any(candidate + ext in used for ext in suffixes):
        candidate = f"{raw_base}_{suffix}"
        suffix += 1
    for ext in suffixes:
        used.add(candidate + ext)
    return candidate


def dump_nb(path: str, outdir: str, used: set[str]) -> None:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("notebook JSON root must be an object")
    cells = data.get("cells")
    if not isinstance(cells, list):
        raise ValueError("notebook has no 'cells' list")
    base = unique_base(sanitize_base(path), (".full.txt", ".outline.txt"), used)
    full_path = os.path.join(outdir, base + ".full.txt")
    outline_path = os.path.join(outdir, base + ".outline.txt")
    with open(full_path, "w", encoding="utf-8") as full, open(
        outline_path, "w", encoding="utf-8"
    ) as outl:
        for i, cell in enumerate(cells):
            if not isinstance(cell, dict):
                cell = {}
            kind = "MD" if cell.get("cell_type") == "markdown" or cell.get("kind") == 1 else "CODE"
            raw = cell.get("value")
            if raw is None:
                raw = cell.get("source", "")
            if isinstance(raw, list):
                v = "".join(str(part) for part in raw)
            elif raw is None:
                v = ""
            else:
                v = str(raw)
            stripped = v.strip()
            first = stripped.split("\n")[0][:110] if stripped else "(empty)"
            outl.write("[%03d] %-4s | %s\n" % (i, kind, first))
            full.write("\n%s\n[CELL %03d] %s\n%s\n%s\n" % (BAR, i, kind, BAR, v))
    print("%s: %d cells -> %s.outline.txt / .full.txt" % (path, len(cells), base))


def dump_plain(path: str, outdir: str, used: set[str]) -> None:
    base = unique_base(sanitize_base(path), (".full.txt",), used)
    with open(path, errors="replace", encoding="utf-8") as fh:
        txt = fh.read()
    with open(os.path.join(outdir, base + ".full.txt"), "w", encoding="utf-8") as f:
        f.write(txt)
    print("%s: %d bytes -> %s.full.txt" % (path, len(txt), base))


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 2:
        print("Usage: python3 dump_code.py <outdir> <file> [<file> ...]", file=sys.stderr)
        return 2
    outdir = args[0]
    if os.path.exists(outdir) and not os.path.isdir(outdir):
        print("FAILED outdir is not a directory: %s" % outdir, file=sys.stderr)
        return 1
    try:
        os.makedirs(outdir, exist_ok=True)
    except OSError as exc:
        print("FAILED cannot create outdir %s: %s" % (outdir, exc), file=sys.stderr)
        return 1

    used: set[str] = set()
    failures = 0
    for path in args[1:]:
        try:
            if not os.path.isfile(path):
                raise FileNotFoundError("not a regular file")
            if path.endswith(".wb") or path.endswith(".ipynb"):
                dump_nb(path, outdir, used)
            else:
                dump_plain(path, outdir, used)
        except Exception as exc:
            failures += 1
            print("FAILED %s: %s" % (path, exc), file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
