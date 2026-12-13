---
name: doc-audit
description: Evaluate one project document in detail (workbook section, big picture, strategy map, handoff message, paper, brief, primer, or AGENTS.md) without editing it. Runs doc_lint.sh, builds a claim ledger, types headlines against AGENTS.md statuses, traces evidence, detects cross-record drift, spawns isolated read-only subagent readers, and writes a report under audits/.
---

# doc-audit: a hostile, evidence-bound read of one document

## Why this exists

Every record in a research project is written in the same pass, from the same context, as
the claims it records. `claim-audit` guards the moment a computation becomes prose. This
skill treats the **document as the object**: is what it says supported, typed, current,
complete enough to learn from, and pointing at evidence that still exists?

Everything editorial is removed. There is no recommendation to an editor and no author to
address. The output is an evaluation you read before deciding what to edit.

## Usage

```text
/doc-audit <path>                                   # standard depth
/doc-audit <path> --depth quick                     # lint + headline ledger + drift
/doc-audit <path> --depth full                      # every row verified + fresh readers + citations
/doc-audit <path> --section "<\label or heading>"   # one section of a large document
/doc-audit <path> --against <other-doc>             # add an explicit drift target
/doc-audit <path> --recompute                       # allow re-running cited scripts
```

Rubrics by document type: [rubrics.md](./rubrics.md).
Report skeleton: [report-template.md](./report-template.md).

## Hard rules

1. **Never edit the document under audit**, its siblings, or any research record during the audit.
2. **A verdict without evidence is not a verdict.** Every ledger row carries a location,
   what was read or run, and what the check does **not** cover.
3. **No manufactured dissent.** If a corrected statement cannot be written, label it `QUESTION`.
4. **Agreement is a result.** `SUPPORTED` requires the same evidence rigor as `OVERCLAIMED`.
5. **Do not launch long computations** unless `--recompute` was given.
6. **Cover the answer while you derive.** Write down your independent value before comparing.
7. **Never claim a report was written unless Step 6 actually wrote the file.**

## Steps

### 0. Type the document, load its rubric, fix its state

- Detect the document type (`doc_lint.sh` prints it in `[0]`) and read that block of [rubrics.md](./rubrics.md).
- Read the authoritative context named by the rubric.
- Record the document's git state: `git log -1 --format='%h %ad' --date=short -- <file>` and dirty status.

### 1. Mechanical pre-filter

Run [doc_lint.sh](./doc_lint.sh) from `<skill-dir>` (the directory containing this `SKILL.md`):

```bash
bash <skill-dir>/doc_lint.sh <file>                 # LINTMAX=80 to list more lines
```

Read `[0]` first: exit 3 is a vacuous run and not evidence. Read every flagged line before
promoting a regex hit to a finding. After any edit to `doc_lint.sh`, run:

```bash
bash <skill-dir>/selftest.sh                        # must print 0 failed
```

### 2. Sweep into a claim ledger (no verdicts yet)

For documents over ~400 lines or repeatable full-document sweeps, invoke [audit_doc.py](../../workflows/audit_doc.py) via `run_workflow` (which runs `doc_lint.sh`, sweeps load-bearing claims, and verifies them in parallel), or fan out read-only subagents manually (one per `\section` / `##` heading using `invoke_subagent` with `EnableWriteTools: false` and [references/doc-sweeper.md](./references/doc-sweeper.md)). Hand each sweeper the **label universe** printed by `doc_lint.sh [0]`.

Row schema:

| id | where | claim, phrased so it could be false | type as written | load | proposed check |
|---|---|---|---|---|---|

`load` is `LOAD-BEARING`, `SUPPORTING`, or `PRESENTATION`.
`type as written` is one of the eight statuses in `AGENTS.md § Research-claim discipline` or `UNTYPED`.

### 3. Verify (load-bearing rows at standard depth, every row at full)

Record an evidence class per row:
- `TRACE`: cited script/log/output exists and is git-tracked; check body matches prose; vacuous controls named **vacuous**.
- `DERIVE`: blind re-derivation of a short step.
- `DRIFT`: cross-check `strategy-map.md`, `CHANGELOG.md`, `bigPicture.tex`, `brief.tex`, `AGENTS.md § Current status`, newest handoff, `BUGS.md`.
- `TYPE`: type as written vs weakest supported statement.
- `CITE`: verify citations via `verify-citation` / `citation-checker`.
- `CONVENTION`: check against `AGENTS.md § Conventions`.

### 4. Fresh-context read (Antigravity isolated subagents)

Spawn isolated read-only subagents (`define_subagent` with `EnableWriteTools: false`, `invoke_subagent` with `Model: "pro"`) or invoke [audit_doc.py](../../workflows/audit_doc.py) via `run_workflow(ScriptPath="<plugin-root>/workflows/audit_doc.py", Args={"doc_path": "<file>", "report_path": "audits/YYYY-MM-DD-<slug>.md"})` using [references/doc-auditor.md](./references/doc-auditor.md) on top load-bearing rows (3 at standard depth, all at full). Give each reader **only**:
- The bare claim quoted verbatim from the document (never a sibling paraphrase).
- `file:lines`.
- Conventions path and evidence paths.

Do **not** pass your verdict, ledger, or session narrative. Record its verdict as a second
witness column; list disagreements rather than averaging them.

### 5. Rubric pass

Walk the document type's checklist in [rubrics.md](./rubrics.md) (`PASS` / `FAIL` / `N-A`).

### 6. Write the report

Write `audits/YYYY-MM-DD-<doc-slug>.md` using [report-template.md](./report-template.md).

### 7. Report in chat

Verdict and scope first, top findings, report path, and what was not checked.

## Forbidden

- A verdict before its ledger row exists, or counting a lint hit without reading the line.
- Offering "N/N checks passed" or "0 errors" as proof of a mathematical claim.
- Treating `strategy-map.md`, `CHANGELOG.md`, a handoff, or `AGENTS.md` as ground truth for the document.
- Editing the document or records so the audit passes.
