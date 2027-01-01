---
name: peer-review-rebuttal
description: Write structured referee reports or evidence-backed point-by-point responses to reviewers.
disable-model-invocation: true
---

# peer-review-rebuttal: referee reports and response letters

Choose the branch that matches the request and load only its reference:
- **Reviewing a manuscript (Mode A):** read [references/referee.md](./references/referee.md).
- **Responding to reviewer comments (Mode B):** read [references/rebuttal.md](./references/rebuttal.md).

## Shared evidence contract (both branches)

- Verify every technical claim, statistic, and citation before judging or replying: run `claim-audit`, `statistical-audit`, and `verify-citation` as needed.
- Run any new experiment through `run-experiment`, style revised artwork through `publication-figures` or `publication-schematics`, and verify includes with `check-figures`.
- Separate blocking scientific defects from presentation preferences; keep tone impersonal, specific, and grounded in quoted sections, equations, or figures.
- Report uncompleted analyses or out-of-scope requests plainly and state the resulting scope bound rather than fabricating results or citations.
- Keep every promised manuscript edit applied in the revised draft and verified (`latex-compile`, `check-figures`, `audit-citations`) before finalizing a response letter.

## Completion gate

Confirm every item for the active branch:
- **Mode A:** full manuscript read twice (claim pass, evidence pass); every major concern quotes exact section/equation/figure and specifies the resolution standard; report follows the skeleton in [references/referee.md](./references/referee.md).
- **Mode B:** every reviewer comment has its own tracker row and numbered response; every promised revision exists in the manuscript with exact location cited; every new claim, statistic, citation, and figure passed its gate.
