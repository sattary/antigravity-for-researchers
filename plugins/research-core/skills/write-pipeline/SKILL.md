---
name: write-pipeline
description: Write or refresh a Pipeline/ markdown map documenting the calculation and code flow of any large code (notebook, engine, or multi-pass script), cross-referenced to workbook.tex.
---

# write-pipeline: document the pipeline of any large code

The `Pipeline/` folder holds one `.md` per main code describing **what it computes and how
the code flows**, so future sessions read the map before the source. Read `Pipeline/README.md`
first and match its style.

Document a code when it grows too big to hold in context top-to-bottom (e.g., a large
notebook or multi-pass engine).

## Method

**1. Make the code readable.** Dump notebooks using [dump_code.py](./dump_code.py) from `<skill-dir>`:

```bash
python3 <skill-dir>/dump_code.py "$SCRATCH" "path/to/<target>.wb"
```

`$SCRATCH` is a scratch directory (e.g., `/tmp/pipeline_dump`). For `.wb` / `.ipynb`, this
writes `<base>.outline.txt` (one line per cell) and `<base>.full.txt`. Read the outline first,
then read the full dump for load-bearing cells. Plain source files (`.py`, `.m`, `.wls`)
can be read directly with `read_file`.

**2. Learn the intent from authoritative notes.** Grep `workbook.tex` for the sections
documenting this code, and skim `brief.tex` and `AGENTS.md § Conventions`.

**3. Trace the data flow.** Identify inputs, ordered transformations, and outputs.

**4. Write `Pipeline/<name>.md`** (or `Pipeline/<name>/README.md` + stage files):

```markdown
# `<code>` -- one-line role

- Code: path/to/<file> (+ any mirror). Dev/driver scripts: ...
- Notes: §... (labels ...) in workbook.tex / paper. Produces / consumes: ...

## Purpose
2-4 sentences: what it computes and why it exists.

## Pipeline
​```text
input --step--> intermediate --step--> output
​```

## Key symbols
| Symbol | Cell / Line | Role |
|---|---|---|

## Gotchas / guardrails
Bullet non-obvious traps, pointing to `workbook.tex` labels or `BUGS.md` entries.

## Inputs / outputs
- In: ...   Out: ...
```

## House rules

- Use plain-Unicode math (`α`, `ε₀`, `ω`, `τ`, `→`, `½`) inside `Pipeline/` markdown; keep LaTeX in `.tex`.
- Use markdown links relative to the repo root.
- Cite `workbook.tex` labels and `AGENTS.md` conventions rather than re-deriving.
- Do not paste large code blocks or generated numeric tables; name and point.
- If a code copies another code's layer, name the source explicitly.

## After writing

- Add a row to `Pipeline/README.md`.
- Suggest running `check-pipeline` to confirm symbol/cell alignment and an isolated
  `pipeline-auditor` pass to hunt bugs and optimizations.
