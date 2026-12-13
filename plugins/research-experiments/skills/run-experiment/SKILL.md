---
name: run-experiment
description: Run a numerical simulation, solver, or benchmark through run_logged.py so every run appends git SHA, dirty diff hash, seed, command, runtime, and SHA-256 of outputs to runs/ledger.jsonl. Use before generating figures or numbers meant for workbook.tex or brief.tex.
---

# run-experiment: provenance-tracked numerical runs

Every numerical output cited in `workbook.tex`, `brief.tex`, or `CHANGELOG.md` should trace to a recorded commit, seed, and command in `runs/ledger.jsonl`.

## Usage

Locate `<experiments-root>` (the `research-experiments/` folder under the plugins path in `.agents/plugins.json`).

### 1. Run and record

```bash
python3 <experiments-root>/scripts/run_logged.py \
  --tag baseline \
  --seed 42 \
  --out figures/generated/fig1.pdf \
  --out numerics/generated/metrics.json \
  -- python3 numerics/run_sim.py --seed 42
```

- Records UTC timestamp, git branch, git commit SHA, dirty status, `git_diff_sha256`, working command, duration, exit code, and streaming SHA-256 + byte size of every `--out` path.
- Always appends one JSON line to `runs/ledger.jsonl` (even when the child command exits non-zero) and propagates the exact child exit code.

### 2. Trace an existing output file

```bash
python3 <experiments-root>/scripts/run_logged.py --find figures/generated/fig1.pdf
```

Returns `MATCH`, `MODIFIED_SINCE_RUN`, `FILE_MISSING`, or `NOT_FOUND` with the matching run record. Do not cite a figure or dataset as current if `--find` reports `MODIFIED_SINCE_RUN`.

### 3. Inspect recent runs

```bash
python3 <experiments-root>/scripts/run_logged.py --tail 10
```
