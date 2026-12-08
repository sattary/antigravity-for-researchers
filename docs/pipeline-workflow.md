# The pipeline workflow: keep Antigravity fluent in large codes

When a research project grows a large notebook (`.ipynb`), solver, or multi-pass engine
that no longer fits cleanly in context top to bottom, give that code a short living map
under `Pipeline/`. Antigravity reads the map before the source, keeps it aligned with
edits, and audits code against the map using an isolated read-only subagent.

## When to adopt it

The workflow is trigger-driven. For a 40-line script it is unnecessary overhead.
Once a code becomes too big to read top to bottom comfortably, run the `write-pipeline`
skill on it and add its mapping to `.agents/pipeline-map.tsv` (`code<TAB>doc`).
Until a non-README `Pipeline/*.md` exists, `pipeline-guard` stays silent.

## Three invariants

1. **Every main code has a pipeline doc.** List main codes in `.agents/pipeline-map.tsv`
   and verify coverage with `plugins/research-core/hooks/pipeline-coverage.sh`.
2. **An isolated read-only subagent audits each pipeline.** Spawn a read-only `pipeline-auditor`
   pass (`check-pipeline` skill) to inspect the doc, cited `workbook.tex` labels, and source
   code for convention slips, off-by-one bounds, and recomputation bottlenecks.
3. **Code and pipeline move together.** Edit code -> run `check-pipeline` and update the doc
   (the code is ground truth). Edit the doc -> run `apply-pipeline` to reconcile the code
   with diff preview and control re-runs.

## Pipeline doc format

Keep each `Pipeline/<name>.md` concise and skimmable:
- **Purpose**: 2 to 4 sentences explaining what it computes and why.
- **Pipeline**: one ASCII data-flow diagram (`input -> intermediate -> output`).
- **Key symbols**: table of `Symbol | Cell / Line | Role`.
- **Gotchas / guardrails**: point to `workbook.tex` labels or `BUGS.md` entries instead of re-deriving.
- **Inputs / outputs**: data files loaded/written and upstream/downstream scripts.

## How the Antigravity plugin implements it

| Component | Type | Job |
|---|---|---|
| `write-pipeline` | skill | Creates or refreshes a `Pipeline/*.md` map (uses `dump_code.py` for `.ipynb` notebooks). |
| `check-pipeline` | skill | Checks symbols, cell/line offsets, and data files against current code (`BROKEN` vs `STALE`). |
| `pipeline-auditor` | subagent rubric | Read-only review in `check-pipeline/references/pipeline-auditor.md`; reports bugs and optimizations without editing. |
| `apply-pipeline` | skill | Reconciles code from a pipeline doc or audit with protected-path checks and control re-runs. |
| `pipeline-guard` | hook (`PostToolUse` + `PreInvocation`) | Records `write_file`/`edit_file` edits to `Pipeline/*.md` or watched code dirs (`numerics/` or `.agents/pipeline-dirs.txt`) and injects a reminder on the next `PreInvocation`. |

## Caveats

- `pipeline-guard` fires on file-edit tool calls (`write_file`, `edit_file`), not shell
  scripts modifying files via `run_command`.
- Always fix the doc when code and doc diverge, unless the code edit accidentally broke a
  documented mathematical guardrail.
- Cell-number shifts (`STALE`) are cheap to fix; missing symbols or broken I/O (`BROKEN`)
  are the primary signals.
