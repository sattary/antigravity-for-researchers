# Mode A: writing a referee report

## Workflow

1. **Read twice before judging:** first pass for problem, method, and headline claim; second pass checking every central claim against proofs, tables, figures, and cited papers (`claim-audit`, `statistical-audit`, `verify-citation`). Judge clarity separately from correctness.
2. **Apply fair-review standards:**
   - Separate blocking scientific concerns from presentation preferences.
   - Quote the exact section, equation, or figure for every major concern and specify what evidence or revision would resolve it.
   - Distinguish a false claim, an unsupported claim, and unclear prose.
   - Name the missing control, assumption, sample size, or comparison explicitly.
   - Evaluate effect sizes and uncertainty intervals before requesting significance tests.
   - Request citations only when technically required (never gratuitous self-citations).
3. **Draft the report using this structure:**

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
