---
name: manuscript-writing
description: Draft and revise a submission-ready manuscript from claims, figures, and citations.
---

# manuscript-writing: from verified claims to submission

Use this skill to turn established results into a coherent manuscript and
to revise a draft before submission. It coordinates the other research-core
skills instead of duplicating their checks.

## When to invoke

- Starting a paper draft from `brief.tex`, `brief.md`, or a project brief.
- Restructuring a draft whose sections repeat results or bury the claim.
- Preparing a resubmission with new experiments, figures, or analyses.
- Polishing a draft before coauthors or a journal receive it.

## Inputs

- The current brief or result summary with explicit claim statuses.
- Verified figures, tables, and numerical outputs with ledger provenance.
- A bibliography whose entries passed `verify-citation` and
  `audit-citations`.
- The target venue, word or page limit, and article type.

## Workflow

### 1. Build the claim-evidence map first

List every headline claim before drafting prose. One row per claim:

| Claim id | Exact statement | Status | Evidence | Figure or table |
|---|---|---|---|---|
| C1 | | `proved theorem` | | |

Use the project status vocabulary: `definition`, `exact identity`,
`proved theorem`, `conditional theorem`, `finite verification`,
`numerical evidence`, `conjecture`, `obstruction`.

Rules:
- A claim row must point to a verified artifact, proof, or script.
- A conditional claim lists every unproved input at the point of use.
- A finite or numerical claim states its range and never becomes universal.
- Drop claims that have no evidence and cannot enter the abstract.

### 2. Set section contracts before writing sentences

Write one sentence per section stating what the reader must believe after
reading it and which claim rows it carries. Typical contracts:

- **Abstract**: the problem, the gap, the main claim with status, the
  method in one phrase, and the concrete consequence. No citations.
- **Introduction**: the setting, why the question matters, what is known,
  what is missing, and a short map of contributions tied to claim ids.
- **Related work**: comparison by assumption, method, and guarantee. Do
  not list papers without saying what changes relative to them.
- **Methods or model**: definitions, conventions, assumptions, and exact
  procedure. Enough detail to reproduce without reading the code.
- **Results**: claim order, each supported by a figure, table, theorem, or
  proof sketch with exact scope. Separate observation from interpretation.
- **Discussion**: what the result licenses, what it does not, limitations,
  and falsifiable next steps.
- **Conclusion**: no new claims and no stronger wording than the abstract.

### 3. Draft in evidence order

Write methods and results before introduction and discussion so wording
follows the evidence table. Use placeholders for missing numbers instead of
guessing. Never invent a citation, a baseline, a number, or an experiment.

For each paragraph, check that its first sentence states the point and the
rest supports it. Keep one claim per paragraph where possible.

### 4. Ground every citation and figure callout

- Run `verify-citation` before adding any new citation and
  `audit-citations` before submission.
- Map each figure to the claim it supports and use
  `publication-figures` or `publication-schematics` for new artwork.
- Run `check-figures` so every `\includegraphics` target exists, matches
  the run ledger, and is newer than its inputs.
- Captions state what is plotted, the conditions, and the takeaway. They
  must be readable without the body text.

### 5. Audit statistics and uncertainty

For empirical claims, run `statistical-audit` before writing the results
paragraph. Report sample size, estimator, uncertainty interval, and the
comparison or test family. Never report a p-value or effect size that is
absent from the audited analysis plan or output table.

### 6. Polish prose without changing claims

Run `academic-prose` on the full draft. Edit for clarity, cadence, and
plain wording while preserving all numbers, scope qualifiers, and
citations. Diff-check the revision so no numerical value changed silently.

### 7. Run the pre-submission audit

Before submission, in this order:

1. `claim-audit` on every headline claim and the abstract.
2. `statistical-audit` on every empirical claim and table.
3. `doc-audit` on the manuscript and supplementary notes.
4. `latex-compile` until the log has no errors and no unresolved
   references or citations.
5. `check-figures` with all figures current in the ledger.
6. `audit-citations` with zero unverified or retracted entries.
7. Check author list, affiliations, funding, data availability, code
   availability, competing interests, and CRediT contributions.

### 8. Assemble the submission package

Include the manuscript source and compiled PDF, figures at requested
formats and widths, supplementary material, cover letter, and any data or
code statement. In the cover letter state the claim, why it fits the
venue, and any conflicts. Do not paste unverified claims into the letter.

## Forbidden

- Adding a citation that did not pass `verify-citation`.
- Promoting a finite check or numerical evidence to a theorem in any
  section, figure caption, or cover letter.
- Reporting a statistic without the audited sample, estimator, and
  uncertainty.
- Changing a number in prose without a traceable ledger or manifest update.
- Submitting with known broken references, stale figures, or waived errors
  that lack a recorded reason.

## Report shape

```text
Manuscript: <path> (<venue>)
Claim map: <N> claims, <M> conditional or limited-scope
Audits: claim-audit <pass/fail>, statistical-audit <pass/fail>,
  doc-audit <pass/fail>, citations <N verified>
Figures: <N checked>, <M stale or waived>
Remaining risks: <list>
```

## Related

- `academic-prose` for line-level editing.
- `statistical-audit` for empirical rigor.
- `peer-review-rebuttal` for reviewer responses and resubmission.
- `latex-compile`, `check-figures`, `verify-citation`, `audit-citations`.
