---
name: check-figures
description: Verify LaTeX includegraphics/includesvg targets against figure-map.tsv and runs/ledger.jsonl for missing, stale, hash-mismatched, or unresolved figures. Use before citing or compiling.
---

# check-figures: verify every plot comes from current code

Catch stale, manually edited, missing, or unresolvable figures before they enter `brief.tex`, `workbook.tex`, or a paper draft.

## Setup (one line per mapped figure)

For figures generated outside `run_logged.py`, map them in `.agents/figure-map.tsv` (`figure_path<TAB>generator_script[<TAB>input1,input2...]`):

```tsv
# figure_path	generator_script	inputs
figures/generated/fig1.pdf	numerics/plot_fig1.py	numerics/results.csv,numerics/helpers
```

- The generator path is checked for existence, hashed in the report, and compared by mtime against the figure.
- Optional comma-separated inputs can be files or directories. File inputs record `sha256` and must be newer than the figure; directory inputs record a deterministic `manifest_sha256`.
- Figures produced with `run_logged.py --out ...` are checked automatically against `runs/ledger.jsonl` without duplicating entries in `.agents/figure-map.tsv`. Ledger inputs are re-hashed and flagged if they changed or vanished, and ledger outputs with `exists: false` or a null `sha256` are ignored.

## Usage

Locate `<experiments-root>` (the `research-experiments/` folder under the plugins path in `.agents/plugins.json`) and run from the project root:

```bash
python3 <experiments-root>/scripts/check_figures.py .
python3 <experiments-root>/scripts/check_figures.py . --tex brief.tex --json
python3 <experiments-root>/scripts/check_figures.py . --allow-empty
```

### Discovery and include handling

- When the project root has top-level `*.tex` files, those files seed the scan; otherwise the checker discovers `*.tex` recursively while excluding `.git`, `Overleaf`, `build`, `tmp`, `.venv`, and `node_modules`.
- If no `.tex` file is found, the report sets `no_tex_found: true` and `ok: false` with a `NO_TEX_FOUND` failure and exits non-zero; pass `--allow-empty` to treat an empty LaTeX tree as acceptable.
- Follows `\input`, `\include`, `\subfile`, `\import`, and `\subimport`, honors `\includeonly`, and scans both `\includegraphics` and `\includesvg`.
- `\graphicspath` is scoped per document and never merged globally across included files.
- Graphic targets containing unresolved macros are reported as `UNRESOLVED_MACRO` warnings instead of missing files.
- Ledger commands are unwrapped through `uv run`, `srun`, `sbatch --wrap`, `ssh`, `nohup`, `nice`, `env`, and `timeout` to find the declared generator, including `--chdir` changes.

HPC notes: on Slurm or PBS clusters, record runs through `run_logged.py` inside the allocation so the ledger captures scheduler environment variables and project-relative `cwd`; `check_figures.py` resolves ledger outputs from that recorded `cwd` without cluster-specific path assumptions.

## Status semantics

- `OK` (`PASS`): figure exists, matches its ledger SHA-256 (if logged), is newer than its generating script and declared inputs, and reports `generator`, `generator_sha256`, and `inputs` hashes when available. Exit code `0`.
- `UNMAPPED` (`WARN`): figure exists on disk but appears in neither `.agents/figure-map.tsv` nor a usable successful `runs/ledger.jsonl` entry. `UNRESOLVED_MACRO` (`WARN`): graphic path depends on a LaTeX macro and needs manual resolution.
- `MISSING_FILE`, `MISSING_GENERATOR`, `STALE`, `HASH_MISMATCH`, `MISSING_INPUT`, `INPUT_CHANGED`, `NO_TEX_FOUND`, `MISSING_TEX_FILE` (`FAIL`): exit code `1`. Re-run the generator through `run-experiment` or fix the dead `\includegraphics` target before compiling or promoting.

JSON reports use project-relative paths (`project_dir: "."`), include `ok`, `no_tex_found`, `tex_files`, `counts`, and per-figure `status`, `reason`, `detail`, `figure`, and `tex` fields.
