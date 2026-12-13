---
name: check-figures
description: Scan LaTeX documents for \includegraphics targets, verify provenance against .agents/figure-map.tsv or runs/ledger.jsonl, and catch missing files, hash mismatches, or figures older than their generator scripts. Run before compiling a paper/brief or promoting a research branch.
---

# check-figures: verify every plot comes from current code

Catch stale, manually edited, or missing figures before they enter `brief.tex`, `workbook.tex`, or a paper draft.

## Setup (one line per mapped figure)

For figures generated outside `run_logged.py`, map them in `.agents/figure-map.tsv` (`figure_path<TAB>generator_script`):

```tsv
# figure_path	generator_script
figures/generated/fig1.pdf	numerics/plot_fig1.py
```

Figures produced with `run_logged.py --out ...` are checked automatically against `runs/ledger.jsonl` without duplicating entries in `.agents/figure-map.tsv`.

## Usage

Locate `<experiments-root>` (the `research-experiments/` folder under the plugins path in `.agents/plugins.json`) and run from the project root:

```bash
python3 <experiments-root>/scripts/check_figures.py .
python3 <experiments-root>/scripts/check_figures.py . --tex brief.tex --json
```

## Status semantics

- `OK` (`PASS`): figure exists, matches its ledger SHA-256 (if logged), and is newer than its generating script.
- `UNMAPPED` (`WARN`): figure exists on disk but appears in neither `.agents/figure-map.tsv` nor `runs/ledger.jsonl`.
- `MISSING_FILE`, `MISSING_GENERATOR`, `STALE`, `HASH_MISMATCH` (`FAIL`): exit code `1`. Re-run the generator through `run-experiment` or delete the dead `\includegraphics` target before compiling or promoting.
