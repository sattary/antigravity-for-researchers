# AGENTS.md - [Project Name]

<!--
Current-state snapshot, not a logbook. Fill every bracketed field, keep under 24 KB,
update "Current status" via session-checkpoint before /compact, and move finished
items into next-session-prompts.md (DONE log).
-->

## Goal

[One paragraph: the scientific or engineering object and the open question.]

## Files

- **brief.md** - short (15-30 pp) self-contained result reference; read first in every session.
- **workbook.md** - full derivation and experiment journal; read via grep or heading ranges.
- **next-session-prompts.md** - top section = next task; bottom = dated DONE log.
- **BUGS.md** - recurring-mistake registry (`symptom -> cause -> guard`); read before editing code. Full stories live in `workbook.md` / `CHANGELOG.md`.
- **pyproject.toml**, **src/**, **tests/** - installable Python package and test suite.
- **numerics/** - experiment and analysis scripts; see `numerics/README.md` for each file.
- **audits/** - `doc-audit` reports (evaluations only, never cited downstream as evidence).
- **.agents/protected-paths.txt** - globs blocked from edits by `safety-guard`.
- **strategy-map.md** - ordered route plan with stop rules.
- **CHANGELOG.md** - dated result log.
- **handoff/** - multi-agent mailbox (`handoff/INBOX.md` is the only file read at session start).

## Handover to the other agent

Read `handoff/INBOX.md` first; open a message only if its row is `OPEN` and addressed to you.
Full protocol: `handoff/README.md`. Write message bodies to a file, dispatch via
`bash handoff/hx.sh new|reply|close` (`-b <bodyfile>`), run `bash handoff/hx.sh lint` before
finishing, reply instead of editing the other agent's message, state uncovered check scope in
every gate, and commit before handing over.

## Conventions

- [e.g., target metric, data split, and evaluation protocol.]
- [e.g., units, normalization, and random seed conventions.]

## Current status

**Last result (DATE):** [what was computed, measured, or proved]

**Established:**
- [rigorous and complete results]

**Open:**
- [pending work, ranked by priority]

**Next step:** [single highest-priority next action]

## Development and reproducibility

- Environment: `python3 -m venv .venv && .venv/bin/python -m pip install -e ".[dev]"`
- Tests: `.venv/bin/python -m pytest` (or `python3 -B -m unittest discover -s tests`)
- Record dataset version, split rule, seed list, and package versions for every run.
- Move validated notebook logic into `src/project/` with a test; keep train, validation, and test splits strictly disjoint.

## Recurring mistakes: BUGS.md

Read `BUGS.md` before writing or editing code; confirm the change does not repeat any recorded
failure. Add new bug classes (`symptom -> cause -> guard`) in the same turn you fix them.
- **Discordant diagnostics:** if two diagnostics in one run disagree, debug the diagnostics before trusting the science; state which one you distrusted and why.
- **Non-vacuous controls:** state what a passing control could have detected; if nothing, mark it **vacuous**.

## Simple-case gate

Before increasing model size, data scale, order, depth, or free parameters on any proposed
mechanism, bound, or algorithm, make the exact proposal pass on the **simplest admissible
nondegenerate case** (`simple-case-gate`). On failure, preserve the first exact residual, stop
escalating, and diagnose or narrow on that case. Passing the base case licenses only the next
test, not the general claim.

## Research-claim discipline

Tag every headline claim with one of these eight statuses (coarser `brief.md` summary tags:
`ESTABLISHED` / `CONJECTURED` / `OPEN`):

`definition` | `exact identity` | `proved theorem` | `conditional theorem` |
`finite verification` | `numerical evidence` | `conjecture` | `obstruction`

- List every unproved input beside each **conditional theorem**.
- State the exact range for **finite verification** and **numerical evidence**; universal claims require proof, symbolic identity, or a formal check.
- Verify **necessary**, **sufficient**, and **equivalent** in both directions; exhibit the trivial ambiguity group before writing **unique** or **canonical**.
- Avoid circularity: keep the desired conclusion out of upstream inputs.
- Treat saved-data or string re-runs as **regression tests**, not re-proofs.
- Record statement, assumptions, script path, non-vacuous controls, and uncovered scope rather than "the script passed".
- Order of operations: **script passes -> `statistical-audit` (empirical) -> `claim-audit` -> prose**. Run `doc-audit <path>` into `audits/` before relying on or sharing a finished document.

## Citations and anti-sycophancy

- Verify every paper via `verify-citation` before writing a citation into any file; report unconfirmed references explicitly.
- If a result shifts after user pushback or doubt, state "I am revising my earlier answer because you pushed back" and run `reality-check`.

## Chat math and KaTeX

Label display equations with `\qquad (N)` inside math or `(N)` in plain text (avoid `\tag` and
`\tag*`, which break KaTeX). Clean Unicode symbols are fine in plain text.

## Workbook rules

- Show every derivation step in `workbook.md` (substitutions, algebra, signs) rather than collapsing into "one finds".
- Keep stable section headings and explicit Markdown cross-references for targeted reads.
- Replace wrong content in place; keep corrections out of appended addenda so ranged reads stay accurate.

## AI-generated outputs

Write agent-generated plots, tables, and numerical outputs to `numerics/generated/` or
`figures/generated/` until reviewed and traced to a committed script; wait for explicit
instruction before including `generated/` files in `workbook.md`. Use `publication-figures` or
`publication-schematics` before placing artwork in a manuscript.

## User-invoked skills and commands

Model-invoked research gates (`claim-audit`, `doc-audit`, `simple-case-gate`, `statistical-audit`,
`verify-citation`, `reality-check`, `publication-figures`, `publication-schematics`,
`academic-prose`, `session-checkpoint`, `check-pipeline`) load on demand. Invoke manual workflows
by name when needed: `/manuscript-writing`, `/peer-review-rebuttal`, `/round-planner`,
`/cross-validate`, `/write-pipeline`, `/apply-pipeline`, `/safe-commit`, and built-ins `/plan`,
`/compact`, `/schedule`.

## Numerics

- Primary engine: [e.g., Python with numpy, scipy, and torch]
- Run command: [e.g., `.venv/bin/python -m pytest`]
- Record dataset, split, and seed for every run in `workbook.md`; route long stdout to gitignored `numerics/` logs.

## Pipeline workflow

When a code outgrows one context window, map it in `Pipeline/` via `/write-pipeline` and register
it in `.agents/pipeline-map.tsv` (`code<TAB>doc`). Reconcile with `check-pipeline` after code
edits and `/apply-pipeline` when a pipeline doc changes.

## Git

- Work on `research/<topic>` or `feature/<topic>` branches; keep `main` clean.
- Stage explicit file paths (no `git add .` and no `Co-Authored-By` trailers unless requested).
- Commit author: [Author Name] <your-email@example.com>
