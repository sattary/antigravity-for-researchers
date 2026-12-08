# Guide: writing `brief.tex` (the condensed reference)

`brief.tex` solves a specific problem: `workbook.tex` grows too large for an agent to
hold in context, yet the agent needs accurate project state to help you. `brief.tex`
is what the agent reads at the start of each session instead of the full working record.

## What it is

A short (15 to 30 pages, 1000 to 3000 lines), self-contained reference document.
It records the current state of the project (theorems, key formulas, results, and
open questions) without proofs, derivations, or history.

Because it states results cleanly without the working-out, `brief.tex` is also the
document closest to an eventual published paper.

## What to include

Include:
- Every established theorem and proposition, stated precisely without proof.
- Every key formula, with exact normalizations and signs.
- Current status: what is proved, conjectured, or open.
- Open problems, ranked by importance.
- Notational conventions (every symbol defined).
- Cross-references to `workbook.tex` section labels and equation names.
- Recent corrections: replace any wrong statement in place and note what changed.

Exclude:
- Proofs and derivations (those stay in `workbook.tex`).
- Pedagogical examples and historical motivation.
- Forward references ("we will see in section X...").
- Unestablished or in-progress work (those belong in `next-session-prompts.md`).

## Structure

```text
Section 1: Abstract and main results
  2-3 key theorems stated precisely.

Section 2: Conventions and definitions
  Every symbol defined and normalized so the agent never guesses.

Sections 3..N: Results by topic
  One section per topic with theorem, formula, key data, workbook.tex label,
  and status ([ESTABLISHED], [CONJECTURED], or [OPEN]).

Section N+1: Numerical results
  Exact computed values, method, precision, and validation check.

Section N+2: Open problems
  Ranked list starting with the next step.
```

## Sync discipline

Two events require syncing `brief.tex` from `workbook.tex`:
1. **New result established**: add the statement (not the proof) to `brief.tex`.
2. **Correction**: fix errors in `brief.tex` immediately so future sessions never read stale state.

Use the `sync-brief` skill to identify load-bearing changes in `workbook.tex` and
propagate them cleanly.

## What not to do

- Do not let it grow past ~30 pages; collapse routine details into tables and leave
  derivations in `workbook.tex`.
- Do not put in-progress calculations here; keep those in `next-session-prompts.md`.
- Do not skip updates after major results land.

## Example entry

Good (self-contained, exact, no derivation):

> **Theorem (pendulum period).**
> $T(\theta_0) = 4\sqrt{\ell/g}\,K(k)$ with $k = \sin(\theta_0/2)$ for $0 < \theta_0 < \pi$,
> where $K$ is the complete elliptic integral of the first kind (eq. `defK`).
> As $\theta_0 \to 0$, $T \to 2\pi\sqrt{\ell/g}$.
> Proved via energy conservation in `workbook.tex` (`sec:period`).
> Status: `ESTABLISHED`.
