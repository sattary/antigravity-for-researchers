---
name: manuscript-writing
description: Draft or revise a submission-ready manuscript from verified claims, figures, and citations.
disable-model-invocation: true
---

# manuscript-writing: from verified claims to submission

Coordinate drafting and revision from established results through submission without duplicating downstream checks.

## Inputs

- Current project brief with explicit claim statuses.
- Ledger-verified figures, tables, and numerical outputs.
- Bibliography passing `verify-citation` and `audit-citations`.
- Target venue, article type, and page/word limit.

## Workflow

### 1. Build the claim-evidence map first

Map every headline claim before writing prose (one row per claim, using the 8-status vocabulary from `AGENTS.md`):

| Claim id | Exact statement | Status | Evidence | Figure or table |
|---|---|---|---|---|
| C1 | | `proved theorem` | | |

Completion check: every row links a verified proof, script, or artifact; conditional claims list all unproved inputs at point of use; finite/numerical claims carry explicit range bounds; unbacked claims are dropped from the map and abstract.

### 2. Set section contracts

Write one sentence per section naming what the reader must believe and which claim IDs it carries. For full IMRaD drafting or structural rewrites, read [references/section-contracts.md](./references/section-contracts.md).

### 3. Draft in evidence order

Draft Methods and Results before Introduction and Discussion so prose follows the claim map. Insert explicit placeholders for missing numbers instead of guessing; keep every citation, baseline, and number strictly grounded in verified artifacts. Lead each paragraph with its single main point followed by support.

### 4. Ground citations, figures, and statistics

- Run `verify-citation` before inserting any new citation.
- Author new figures with `publication-figures` or `publication-schematics`; make every caption self-contained (plotted quantity, conditions, takeaway) and matched to its claim row.
- Run `check-figures` so every include target exists, matches the ledger, and post-dates its inputs.
- Run `statistical-audit` before drafting empirical results; report exact sample size, estimator, uncertainty interval, and test family from the audited output table.

### 5. Polish prose cleanly

Run `academic-prose` across the full draft and diff-check the result to verify every number, scope qualifier, equation, and citation remained unchanged.

### 6. Pre-submission gate (run in order)

1. `claim-audit` on every headline claim and the abstract.
2. `statistical-audit` on every empirical claim and table.
3. `doc-audit` on the manuscript and supplement.
4. `latex-compile` until zero errors and zero unresolved references or citations remain.
5. `check-figures` with zero stale or unwaived failures.
6. `audit-citations` with zero unverified, mismatched, or retracted entries.
7. Verify authors, affiliations, funding, data/code availability, competing interests, and CRediT roles.

### 7. Assemble submission package

Bundle source, compiled PDF, venue-sized figures, supplementary files, data/code statements, and a cover letter whose claims match the audited claim map verbatim.

## Report shape

```text
Manuscript: <path> (<venue>)
Claim map: <N> claims (<M> conditional or bounded-scope)
Gates: claim-audit <pass/fail>, statistical-audit <pass/fail>, doc-audit <pass/fail>,
  latex-compile <pass/fail>, check-figures <N ok / M stale>, audit-citations <N verified>
Remaining risks: <list or none>
```
