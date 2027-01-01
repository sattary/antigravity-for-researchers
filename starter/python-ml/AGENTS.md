# AGENTS.md - [Project Name]

<!--
INSTRUCTIONS FOR FILLING THIS IN:
- Fill in every section. Do not leave placeholders.
- Keep it to one screenful per section and well under 24 KB (Antigravity's per-file rule cap).
- Update "Current status" and "Open" via session-checkpoint before /compact or ending a session.
- Move finished items out of "Open" into next-session-prompts.md (DONE log).
- Do NOT use this file as a logbook. It is a current-state snapshot.
-->

## Goal

[One paragraph: what is this project, what is the scientific or engineering object,
and what open question are you working toward?]

## Files

- **brief.md** -- short (15-30 pages) self-contained reference. READ FIRST in every new session.
  Contains current results, key formulas, and open questions. No derivations.
- **workbook.md** -- full working record: every derivation, failed attempt, and discussion
  in complete detail. Not a paper draft. A research journal in Markdown.
  Too large to read in full: use grep or targeted line-range reads by section heading.
- **next-session-prompts.md** -- task log. Top section = next task. Bottom = DONE log.
- **BUGS.md** -- recurring-mistake registry. **READ IT BEFORE WRITING OR EDITING ANY CODE.**
  One `symptom -> cause -> guard` entry per class of mistake. Full stories live in
  `workbook.md` / `CHANGELOG.md`.
- **pyproject.toml**, **src/**, **tests/** -- installable Python package and test suite.
- **numerics/** -- experiment and analysis scripts. `README.md` inside explains each file.
- **audits/** -- document evaluation reports from `doc-audit`. Evaluations, never canonical
  truth: nothing downstream may cite an audit as evidence. Delete this line if unused.
- **.agents/protected-paths.txt** -- glob patterns blocked from accidental edits by the
  `safety-guard` PreToolUse hook (cached ground-truth data, validated states).
- **strategy-map.md** -- optional big-project route plan. Delete this line if unused.
- **CHANGELOG.md** -- optional dated result log. Delete this line if unused.
- **handoff/** -- mailbox shared with a second agent (`INBOX.md` is the ONLY file read at
  session start). Delete this line and the Handover section below if only one agent works here.

## Handover to the other agent (ONLY if a second agent also works here)

**Before anything else, read `handoff/INBOX.md`** (~15 lines, one row per thread).
Open a message only if its row is `OPEN` and addressed to you.

- **Write the body to a file, then use the helper (never hand-edit the index):**
  `bash handoff/hx.sh new <to> "<subject>" -b <bodyfile>`, `reply <id> -b <bodyfile>`,
  `close <id|slug>`. A body is mandatory and unknown arguments fail.
- **Run `bash handoff/hx.sh lint` before finishing.** It checks placeholders, minimum
  length, and the line cap (`MAXLINES` in `hx.sh`).
- **Identities carry the model** (`antigravity (Gemini)`, `claude (Claude)`, `codex (Codex)`).
  `hx.sh` fills it in from the variables at its top.
- **Never edit the other agent's message.** Reply instead.
- **State what your checks do NOT cover.** Every gate needs an explicit scope clause.
- One writer at a time: commit before handing over. Full protocol: `handoff/README.md`.

## Conventions

- [e.g., target metric, data split, and evaluation protocol for this project.]
- [e.g., units, normalization, and random seed conventions.]
- [Add your project conventions here.]

## Current status

**Last result (DATE):** [what was computed, measured, or proved]

**Established:**
- [bullet list of what is rigorous and complete]

**Open:**
- [bullet list of what is pending, ranked by priority]

**Next step:** [the single most important thing to do next]

## Development and reproducibility

- Create an isolated environment: `python3 -m venv .venv`
- Install editable with dev tools: `.venv/bin/python -m pip install -e ".[dev]"`
- Run tests: `.venv/bin/python -m pytest` (or `python3 -B -m unittest discover -s tests`)
- Record dataset version, split rule, seed list, and package versions for every run.
- Keep notebooks exploratory. Move validated logic into `src/project/` with a test.
- Never tune on the test split. Keep train, validation, and test data disjoint.

## Chat math and KaTeX rules (IMPORTANT)

Antigravity renders LaTeX math in chat via KaTeX, but `\tag{...}` and `\tag*{...}` crash
the chat renderer (`KaTeX parse error: \tag works only in display equations`).
- Never emit `\tag{...}` or `\tag*{...}` in chat replies or markdown artifacts.
- Label display equations with `\qquad (N)` inside math or `(N)` in plain text
  outside the math block.
- In terminal or plain-text contexts, Unicode symbols such as `xi`, `mu`, and `sigma` are fine.

## Recurring mistakes: BUGS.md (NON-NEGOTIABLE)

**Before writing or editing any code, read `BUGS.md`** and confirm your change does not
repeat a mistake in it. When a new class of bug bites, add it there (`symptom -> cause -> guard`)
in the same turn you fix it, and never duplicate a rule that already lives here or in a skill.

Two standing diagnostic rules from `BUGS.md`:
- **If two diagnostics in one run disagree, the bug is in a diagnostic, not in the science.**
  State which one you distrusted and why.
- **A control that cannot fail is worse than no control.** Before calling a control passed,
  state what it could have detected. If the answer is "nothing", call it **vacuous**.

## Simple-case gate (NON-NEGOTIABLE)

For every proposed mechanism, bound, algorithm, or claimed-universal identity: identify
the **simplest admissible nondegenerate case** and make the exact proposal pass there
**before** increasing model size, data scale, order, depth, or free parameters.

If it genuinely fails, preserve the first exact residual and **stop escalating**. Diagnose
the cause and repair or narrow on that same case. Passing the base case licenses the next
test. It is not a proof of the general claim. Use the `simple-case-gate` skill.

## Research-claim discipline (NON-NEGOTIABLE)

**Every headline claim carries one of these eight statuses**, written next to it:

`definition` - `exact identity` - `proved theorem` - `conditional theorem` -
`finite verification` - `numerical evidence` - `conjecture` - `obstruction`

Never substitute "structural", "canonical", "expected", "natural", or "essentially" for a
proof status. The coarser three-way tags in `brief.md` (`ESTABLISHED` / `CONJECTURED` /
`OPEN`) summarize these. The finer status stays with the claim in `workbook.md`.

- A **conditional theorem** lists **all** unproved inputs at the point of use.
- **Finite verification and numerical evidence are evidence at their stated range only.**
  All-cases claims require a proof, a symbolic identity, or a formal check.
- Check **necessary**, **sufficient**, and **equivalent** in symbols in both directions.
- Before writing **unique** or **canonical**, exhibit the ambiguity group and show it is trivial.
- **No circularity:** no node in a derivation may use the desired conclusion downstream as an input.
- Re-running saved data or string checks is a **regression test**, not a re-proof.
- **"The script passed" is not a verdict.** Record the exact statement, assumptions,
  definitions, script path, non-vacuous controls, and uncovered scope.

Order of operations: **script passes -> `claim-audit` -> prose.** Never prose first.
Run `doc-audit <path>` on any finished document before relying on it in later sessions or
sharing it. Reports land in `audits/`.

## Citations (NON-NEGOTIABLE)

Never write a citation into any file without verifying the paper exists via `verify-citation`
(which uses Antigravity's `scientific-literature` skills when installed, or `search_web` on
arXiv, OpenAlex, and Semantic Scholar). If unconfirmed, say so explicitly. Never invent a
plausible alternative.

## Anti-sycophancy rule (IMPORTANT)

If you change your answer because the user pushed back or expressed doubt, say so explicitly:
"I am revising my earlier answer because you pushed back." Never silently flip a formula or
sign. Run `reality-check` whenever a result is disputed.

## AI-generated outputs

All plots, tables, and numerical outputs produced by the agent go in `numerics/generated/`
or `figures/generated/` until reviewed and traced to a committed script. Never include
`generated/` content in `workbook.md` without explicit instruction. Use `publication-figures`
or `publication-schematics` before putting artwork into a manuscript.

## Skills and Antigravity workflows

Core research skills are provided by the `research-core` Antigravity plugin:
- `verify-citation` -- verify papers before writing citations.
- `reality-check` -- re-derive or re-test a contested claim in an isolated `research` subagent.
- `cross-validate` -- format claims for independent verification by a second model.
- `simple-case-gate` -- gate proposed mechanisms on the simplest admissible case.
- `statistical-audit` -- audit design, uncertainty, multiplicity, and robustness.
- `claim-audit` -- audit passing scripts before writing prose.
- `doc-audit` -- hostile, evidence-bound evaluation of one document into `audits/`.
- `round-planner` -- detect loops and specify one next task via an isolated read-only subagent.
- `session-checkpoint` -- snapshot `AGENTS.md` and `next-session-prompts.md` before `/compact`.
- `safe-commit` -- stage explicit files on a research branch, never `git add .` or direct
  `main` commits.
- `publication-figures` -- build matplotlib figures with the shared publication style.
- `publication-schematics` -- draw and lint vector TikZ or SVG schematics.
- `manuscript-writing` -- draft and revise a submission-ready manuscript from verified claims.
- `academic-prose` -- edit prose for clarity without changing claims or numbers.
- `peer-review-rebuttal` -- write referee reports and point-by-point response letters.
- `write-pipeline`, `check-pipeline`, `apply-pipeline` -- living Pipeline maps for large codes.

Built-in Antigravity commands: use `/plan` before non-trivial multi-file edits, `/compact`
(after `session-checkpoint`) when context grows long, and `/schedule` for recurring checks.

## Writing style in workbook.md (IMPORTANT)

`workbook.md` is the authoritative, comprehensive record. Show every step of every
derivation: every substitution, algebraic step, and sign. Never collapse multi-step
arguments into "one finds" or "a short computation gives."

## Structure and cross-references in workbook.md (IMPORTANT)

- Keep stable section headings so links and targeted line-range reads stay reliable.
- Cross-reference explicitly with Markdown links or section names.
- Maintain a clear section hierarchy so targeted reads and grep stay cheap.

## Corrections in workbook.md (NON-NEGOTIABLE)

If something in `workbook.md` is wrong, **REPLACE IT IN PLACE**. Never append a later
correction ("earlier I claimed X, but actually Y"). Future sessions read sections via
targeted line ranges and can miss downstream corrections.

## Numerics

- Primary engine: [e.g., Python with numpy, scipy, and torch]
- Environment and run command: [e.g., `.venv/bin/python -m pytest`]
- Record dataset, split, and seed for every run in `workbook.md`.
- Route long-running stdout to `numerics/` logs (gitignored) and commit validated scripts.

## Pipeline workflow

When any code grows too big to hold in context, create one short living doc under
`Pipeline/` (`write-pipeline`) that you read *before* opening the source:
1. Map main codes in `.agents/pipeline-map.tsv` (`code<TAB>doc`) and check coverage with
   the research-core pipeline-coverage helper.
2. Audit doc and code periodically with a read-only `pipeline-auditor` subagent (`check-pipeline`).
3. Keep code and doc aligned (`check-pipeline` when code changes, `apply-pipeline` when doc
   changes). The `pipeline-guard` plugin hook nudges automatically on edits once a
   non-README `Pipeline/*.md` exists.

## Git

- Work on dedicated `research/<topic>` or `feature/<topic>` branches, keep `main` clean.
- Stage explicit paths only (never `git add .`). No `Co-Authored-By` trailers unless requested.
- Commit author: [Author Name] <your-email@example.com>
