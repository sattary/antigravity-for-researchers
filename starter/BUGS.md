# BUGS.md -- recurring-mistake registry (READ BEFORE WRITING ANY CODE)

<!--
Checklist, not a logbook. Keep each entry to 2-5 lines: symptom -> cause -> guard.
Full stories belong in workbook.tex / CHANGELOG.md. Replace [EXAMPLE] entries as your
project hits real classes of bugs.
-->

**Standing rule ([Author Name], [DATE]): before writing or editing any code, read this
file first** and confirm the change does not repeat a mistake below. When a new class of
bug bites, add `symptom -> cause -> guard` here in the same turn you fix it.

Two standing diagnostic invariants:
1. **When two diagnostics in one run disagree, the bug is in a diagnostic, not in the science.**
   State which one you distrusted and why.
2. **A control that cannot fail is worse than no control.** Before calling a control passed,
   state what it could have detected; if the answer is "nothing", say **vacuous**.

---

## A. Engine, types, and silent failures

- **[EXAMPLE] Silent no-op / empty match.** A pattern, regex, or filter that matches nothing
  returns the input unchanged or an empty list without raising. **Guard:** assert non-empty
  match count or input/output delta before continuing.
- **[EXAMPLE] Convention or units mismatch.** Importing an expression or bound with a shifted
  normalization or opposite sign propagates silently across downstream checks. **Guard:** pin
  normalization in `AGENTS.md § Conventions` and test a known reference value.

## B. Verification and controls

- **[EXAMPLE] Vacuous or circular check.** Testing an identity on a degenerate point or on an
  object constructed to satisfy it passes for any wrong coefficient. **Guard:** include at
  least one non-vacuous negative control and inspect check bodies during `claim-audit`.
- **[EXAMPLE] Stale or unprinted run output.** Reading an old log or trusting exit code `0`
  without checking completion markers hides silent aborts. **Guard:** record fresh stdout/logs
  with timestamps and verify explicit sentinel lines.
