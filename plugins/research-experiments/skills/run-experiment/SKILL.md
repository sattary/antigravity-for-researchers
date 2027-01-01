---
name: run-experiment
description: Execute simulations or benchmarks via run_logged.py with git state, seeds, input/output hashes, logs, and strict --find checks. Use for any cited numerical run or HPC job.
---

# run-experiment: provenance-tracked numerical runs

Every numerical output cited in `workbook.tex`, `brief.tex`, or `CHANGELOG.md` should trace to a recorded commit, environment, seed, and command in `runs/ledger.jsonl`.

## Usage

Locate `<experiments-root>` (the `research-experiments/` folder under the plugins path in `.agents/plugins.json`).

### 1. Run and record

```bash
python3 <experiments-root>/scripts/run_logged.py \
  --tag baseline \
  --seed 42 \
  --in data/input.csv \
  --in data/samples \
  --max-hash-bytes 104857600 \
  --log-dir runs/logs \
  --out figures/generated/fig1.pdf \
  --out numerics/generated/metrics.json \
  -- python3 numerics/run_sim.py --seed 42
```

- Captures git state before and after the child command as `git_pre` and `git_post` (`git_commit`, `git_branch`, `git_dirty`, `git_diff_sha256`); top-level `git_commit`, `git_branch`, `git_dirty`, and `git_diff_sha256` mirror the pre-run state, and `code_changed_during_run` is true when any of those fields changed.
- `git_diff_sha256` hashes porcelain status, tracked diff bytes, and sorted content hashes of untracked files (excluding the ledger and log directory), so editing an untracked helper changes the digest. Untracked content whose combined size exceeds `--max-hash-bytes` (default `104857600`) is skipped and the reason is recorded in `hash_skipped_reason`.
- Records environment metadata: `python_version`, `platform`, `hostname`, `packages_sha256`, a `scheduler` object populated from `SLURM_JOB_ID`, `SLURM_ARRAY_JOB_ID`, `SLURM_ARRAY_TASK_ID`, `SLURM_CPUS_PER_TASK`, `PBS_JOBID`, and `JOB_ID`, plus optional `gpu` only when `nvidia-smi` is available.
- `--seed <int>` injects `PYTHONHASHSEED`, `AFR_SEED`, and `SEED` into the child environment and sets `seed_injected: true`; the raw value is stored in `seed`.
- Repeatable `--in <path>` entries record file SHA-256 and byte size, or a recursive directory manifest, before the command runs.
- Child stdout and stderr are streamed to the terminal and teed into a log file under `--log-dir` (default `runs/logs`); the entry stores `log` with relative `path`, `sha256`, and `bytes`.
- File `--out` paths record `bytes` and `sha256`. Directory `--out` paths record `exists: true`, `is_dir: true`, `bytes: null`, `sha256: null`, `file_count`, `total_bytes`, and a deterministic recursive `manifest` (sorted relative paths with per-file `bytes` and `sha256`) plus aggregate `manifest_sha256`; directories over the hash budget record `manifest_sha256: null` and a `hash_skipped_reason`.
- Paths inside the project root are stored project-relative. Always appends one JSON line to `runs/ledger.jsonl` (even when the child command exits non-zero) and propagates the exact child exit code.

For Slurm, PBS, or other remote schedulers, follow the section
[Remote and HPC runs](#remote-and-hpc-runs) below.

### 2. Trace an existing output path

```bash
python3 <experiments-root>/scripts/run_logged.py --find figures/generated/fig1.pdf
```

Returns `MATCH`, `MODIFIED_SINCE_RUN`, `FILE_MISSING`, `DIR_EXISTS`, or `NOT_FOUND` with the matching run record and exits `0` only for `MATCH`. For file outputs `MATCH` compares the current SHA-256; for directory outputs it compares the current `manifest_sha256` against the recorded manifest. A recorded directory that still exists but has no comparable manifest (for example when hashing was skipped) reports `DIR_EXISTS` and exits `1`; a removed directory reports `FILE_MISSING`. `MODIFIED_SINCE_RUN`, `FILE_MISSING`, `NOT_FOUND`, and `DIR_EXISTS` all exit `1`. Do not cite a figure or dataset as current unless `--find` exits `0` with `MATCH`.

### 3. Inspect recent runs

```bash
python3 <experiments-root>/scripts/run_logged.py --tail 10
```

## Remote and HPC runs

Run every cluster job through the scheduler so `run_logged.py` inherits and
records scheduler variables. The ledger keeps any present values from
`SLURM_JOB_ID`, `SLURM_ARRAY_JOB_ID`, `SLURM_ARRAY_TASK_ID`,
`SLURM_CPUS_PER_TASK`, `PBS_JOBID`, and `JOB_ID` inside the `scheduler`
object.

1. Keep the project checkout and ledger under the project root, and run from
   that root with the project-relative `--cwd` when the scheduler starts
   elsewhere.
2. Submit with `sbatch` or `qsub` and launch the recorded command inside the
   allocation (`srun` or the batch script). Do not launch through a login
   shell wrapper that strips scheduler variables.
3. Pass `--in` for inputs, `--out` for every output, and `--log-dir runs/logs`.
   The ledger stores script and input hashes, so syncing a changed script
   changes `git_diff_sha256` or `packages_sha256`.
4. Sync `runs/ledger.jsonl`, logs, and outputs back to the local project
   before citing them. Run `--find <path>` locally and require `MATCH`
   before prose.
5. Never hard-code cluster hostnames, account names, or absolute user paths
   in the project or in submitted scripts. Use environment variables or
   scheduler flags and keep cluster-specific launchers out of the repository.
