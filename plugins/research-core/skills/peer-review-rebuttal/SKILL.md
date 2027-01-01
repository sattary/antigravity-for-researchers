---
name: peer-review-rebuttal
description: Write referee reports and point-by-point responses with verified evidence.
---

# peer-review-rebuttal: referee reports and response letters

Use this skill for two related jobs: reviewing someone else's manuscript
as a referee, and writing a response to reviewers for your own submission.
Both jobs require evidence, precise scope, and a calm tone.

## When to invoke

- Asked to review a manuscript and write a structured referee report.
- Received a decision letter with major or minor revisions.
- Preparing a resubmission response letter and revised manuscript.
- Checking whether a rebuttal overclaims, ignores a point, or cites
  unverified work.

## Mode A: writing a referee report

### 1. Read and verify before judging

Read the whole manuscript once for the claim, then again for evidence. Check
the central claims against the proofs, tables, figures, and cited work. Use
`claim-audit`, `statistical-audit`, and `verify-citation` as needed on the
manuscript's own claims. Do not assume a result is wrong because the
presentation is unclear. Do not assume it is right because it is polished.

### 2. Report structure

```markdown
## Summary
One short paragraph in your own words: problem, method, main claim.

## Recommendation
Accept / Minor revision / Major revision / Reject, with one-line reason.

## Strengths
Numbered list of concrete strengths, each tied to a section or figure.

## Major concerns
1. Concern. Quote the section, equation, or figure. Explain why it matters.
   State what evidence or revision would resolve it.

## Minor concerns
Numbered list of local fixes: typos, notation, missing references, clarity.

## Questions for the authors
Short list of factual questions that block evaluation.

## Confidential comments to the editor
Optional, brief, no new technical claims.
```

### 3. Rules for fair review

- Separate blocking scientific concerns from presentation preferences.
- Quote the exact sentence, equation, or figure for every major concern.
- State the standard a revision must meet. Do not demand extra work
  without explaining what it would establish.
- Distinguish a wrong claim from an unsupported claim from unclear prose.
- Point to the missing control, assumption, sample size, or comparison
  that would resolve the concern.
- Check statistics and uncertainty before criticizing. Do not ask for
  significance tests when an effect size and interval answer the question.
- Keep tone impersonal and specific. Never question the authors' motives
  or competence.
- Do not request citations to your own work unless they are necessary and
  technically justified.

## Mode B: writing a response to reviewers

### 1. Build a comment tracker before writing

Create one row per reviewer comment. Do not merge distinct comments.

| Id | Reviewer | Comment summary | Type | Response plan | Action | Status |
|---|---|---|---|---|---|---|
| R1.1 | 1 | | science / statistics / clarity | | | open |

Types: science, statistics, experiment, citation, clarity, formatting.
Mark each row `accepted`, `partly accepted`, `disputed`, or `deferred`.

### 2. Verify new evidence first

Any new experiment, analysis, figure, or citation suggested by reviewers
must pass the same gates as original work:

- Run new computations with `run-experiment` and record seeds and hashes.
- Audit new claims with `claim-audit` and `statistical-audit`.
- Verify new references with `verify-citation`.
- Update figures through `publication-figures` or
  `publication-schematics` and check includes with `check-figures`.
- Never invent a result, citation, or completed analysis to satisfy a
  reviewer.

If a requested experiment is out of scope, say so plainly and state what
the paper does and does not claim without it.

### 3. Answer every point in order

Use the reviewer's numbering. For each comment:

1. Quote the comment verbatim or in a short accurate paraphrase.
2. Thank the reviewer briefly and state your position.
3. Give the response with evidence, numbers, or a concrete reason.
4. State the exact manuscript change and location: section, figure,
   table, or line in the revised file.

Template:

```markdown
**Reviewer 1, Comment 2.** <verbatim comment>

**Response.** <direct answer with evidence.>

**Changes.** <what changed and where. If nothing changed, say why.>
```

### 4. Disagree without escalation

When you disagree, do not dodge. Restate the reviewer's concern fairly,
give the evidence or derivation that answers it, and acknowledge any
valid part. If the reviewer found a real error, say so, thank them, and
describe the correction exactly. Do not silently change a number or scope
without tracing the update in the manuscript.

### 5. Update the manuscript and letter together

- Apply every promised manuscript edit before writing the response.
- Run `latex-compile`, `check-figures`, and `audit-citations` on the
  revised draft.
- Mark each tracker row with its final status and manuscript location.
- Make the cover letter summarize the main changes in a short list, then
  point to the point-by-point response.

## Forbidden

- Claiming an experiment was done when it was not.
- Citing a paper without verification through `verify-citation`.
- Promising a revision without making it in the manuscript.
- Ignoring a comment, merging comments, or answering only the easy part.
- Attacking a reviewer, editor, or author personally.
- Presenting a finite check or post hoc analysis as a planned test.

## Final checklist

- [ ] Every reviewer comment has a response and a tracker row.
- [ ] Every promised change exists in the revised manuscript.
- [ ] Every new claim passed `claim-audit`.
- [ ] Every new statistic passed `statistical-audit`.
- [ ] Every new citation passed `verify-citation`.
- [ ] Revised figures passed style and include checks.
- [ ] Compile log has no errors and no undefined references.
- [ ] Response letter is calm, specific, and free of overclaiming.
