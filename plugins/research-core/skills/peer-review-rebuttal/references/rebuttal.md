# Mode B: writing a response to reviewers

## 1. Build the comment tracker first

Give every distinct reviewer point its own row (keep separate points unmerged):

| Id | Reviewer | Comment summary | Type | Response plan | Action | Status |
|---|---|---|---|---|---|---|
| R1.1 | 1 | | science / statistics / experiment / citation / clarity / formatting | | | open |

Final status values: `accepted`, `partly accepted`, `disputed`, `deferred`.

## 2. Verify new evidence before writing prose

- Run new calculations with `run-experiment` (recording seeds and hashes).
- Audit new claims with `claim-audit` and empirical claims with `statistical-audit` (label post hoc additions exploratory).
- Verify every new reference with `verify-citation`.
- Rebuild modified figures via `publication-figures` or `publication-schematics` and verify includes with `check-figures`.
- When a requested experiment is out of scope, state why plainly and bound the manuscript's claim accordingly.

## 3. Answer every point in reviewer order

For each comment, quote or accurately paraphrase the comment, state your position concisely, present the verified evidence or derivation, and give the exact location of every manuscript change:

```markdown
**Reviewer 1, Comment 2.** <verbatim comment>

**Response.** <direct answer with evidence.>

**Changes.** <what changed and where, or why no change was made.>
```

When disagreeing, restate the reviewer's concern fairly, present the answering evidence, and acknowledge any valid sub-point. When the reviewer caught a real error, acknowledge it directly and trace the exact fix.

## 4. Synchronize manuscript, letter, and cover letter

1. Apply every promised edit in the manuscript before finalizing the response letter.
2. Run `latex-compile`, `check-figures`, and `audit-citations` on the revised draft.
3. Fill final statuses and manuscript locations into every tracker row.
4. Write a concise cover letter summarizing the main changes and pointing to the point-by-point response.

## Completion checklist

- [ ] Every reviewer comment has a tracker row and numbered response.
- [ ] Every promised manuscript change is present at the cited location.
- [ ] Every new claim passed `claim-audit` and `statistical-audit`.
- [ ] Every new citation passed `verify-citation` and `audit-citations`.
- [ ] Revised figures passed style lint, `check-figures`, and clean `latex-compile`.
