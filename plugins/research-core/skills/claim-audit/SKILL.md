---
name: claim-audit
description: Audit what a passing script actually established before writing any prose about it. Builds the computed-object ledger, rewrites every check's label as the weakest statement that makes its body pass, and runs an isolated read-only subagent check. Run after the script passes and BEFORE writing a summary, commit message, CHANGELOG row, or workbook section.
---

# claim-audit: be the first hostile reader of your own result

## Why this exists

The calculation is usually right. The **naming** is what goes wrong.

An overclaim is not invented in the summary. It is minted earlier in the **label on a check**,
and the summary, commit message, `CHANGELOG.md` row, and workbook section all inherit that
label because they are written in the same pass, from the same context. Auditing the summary
audits a copy. This skill inserts a hostile read *before* the claim leaves the session.

## When to invoke

**Mandatory** before writing any of these for a piece of work: a summary to the user, a
commit message, a `CHANGELOG.md` row, a workbook section, or a message to another agent. Also
invoke when adjudicating someone else's result, and whenever you are about to write *proved*,
*derived*, *constructed*, *canonical*, *unique*, *complete*, *exactly*, *every*, *all orders*,
or *resolves*.

Order of operations: **script passes -> claim-audit -> prose.** Never prose first.

## Step 0: mechanical pre-filter

Run [gate_audit.sh](./gate_audit.sh) from `<skill-dir>` (the directory containing this `SKILL.md`):

```bash
bash <skill-dir>/gate_audit.sh <script>
```

It reports four things: hand-assigned values, label-budget violations, advocacy language in
labels, and bodies whose shape may be true for every input. It is a **pre-filter, not a
verdict**; it cannot read mathematics. A clean run means no cheap tell fired, never that the
labels are honest. Steps 1-3 are the actual audit and are not optional when Step 0 is quiet.

It needs your checks to carry labels: `gate("short neutral description", <expression>)`.
In Python, a 3-line helper is enough:

```python
def gate(label: str, ok: bool) -> None:
    print(f"{'PASS' if ok else 'FAIL'}: {label}")
    assert ok, label
```

Read section **[0] PARSE SANITY** first. If it reports **PARSE MISMATCH**, it silently dropped
call sites. If it reports **PARSED ZERO LABELLED CHECKS**, it did not run; do not report it as clean.

## Step 1: the computed-object ledger (load-bearing)

One row per headline you intend to write. Fill columns **left to right**; never write column 3
first and reverse-engineer column 1.

| # | symbol literally constructed in the code | quantifier actually established | headline as drafted |
|---|---|---|---|
| 1 | `L = A @ D` (leading term only) | leading order; no higher term exists in the file | ~~"the full operator is constructed"~~ |

Rules:
- **A noun in column 3 that does not appear in column 1 is banned.**
- **Column 2 must name the restriction explicitly**: leading vs full, this order vs all orders,
  generic vs special case, one component vs both, sub vs quotient, sampled vs proved.
- **Anything assigned by hand is ASSUMED.** Downstream checks report "consistent with the
  assumption", never "derived".
- **A check downstream of an assumption inherits the assumption.** Mark the whole chain.

## Step 2: the weakest-statement rewrite

For **every** check, answer in one sentence: *what is the weakest statement that makes this
body pass?* Then make that sentence the label. Apply the three killers first:

1. **Is it true for every input of its type?** (`M @ M.T` is symmetric for every `M`;
   `f(a) - f(a) == 0`; a determinant is nonzero on a matrix assembled to be invertible.)
2. **Was it evaluated where it cannot bite?** (A degenerate case, a vanishing leading term,
   a single sampled point, a regime fixed by construction.)
3. **Does it test your typing, or the mathematics?** (See the hand-assignment rule above.)

If you are writing a sentence explaining why a check is *not* trivial, the check is trivial.
Keep labels neutral and short (default budget: 120 characters), with no adjectives or
emphasis markers.

## Step 3: the honest-report shape

The report carries, in this order:
1. **What was computed**: the objects from ledger column 1, with column 2's restrictions.
2. **What that licenses**: the headline narrowed by Steps 1-2, carrying one of the eight
   statuses from `AGENTS.md` ("Research-claim discipline").
3. **What it explicitly does NOT establish**: mandatory, concrete, never softened into
   "further work will show".
4. **Which checks were vacuous**: if a control could not have failed, say **vacuous**. (`BUGS.md`.)

## Step 4: separate the verdict from the new claim

When replying to someone else (a collaborator or another agent through `handoff/`), the
verdict line adjudicates **only the previous exchange**. Your new result gets its **own**
line, with its own status and its own Step 3 item 3. Quote accepted corrections at their
exact strength before building on them.

## Step 5: isolated fresh-context read (Antigravity subagent)

For any headline that moves a frontier, spawn an isolated read-only subagent using Antigravity's
`define_subagent` (`EnableWriteTools: false`) + `invoke_subagent` with `Model: "pro"` (or the
built-in `research` subagent), using the rubric in [references/claim-auditor.md](./references/claim-auditor.md).
For multi-axis claims, invoke [audit_claim.py](../../workflows/audit_claim.py) via `run_workflow` to fan out the three orthogonal read-only angles (`Computed-Object Ledger`, `Check-Body Falsifier`, `Status and Circularity Auditor`) in parallel:

```python
run_workflow(
    ScriptPath="<plugin-root>/workflows/audit_claim.py",
    Args={"claim": "<drafted claim verbatim>", "artifacts": ["<script>", "<log>"]},
    Description="Parallel multi-angle claim audit",
)
```

Pass the subagent **only**:
- Artifact paths (script, log, data file, conventions section in `AGENTS.md`).
- The drafted headline verbatim.

Do **not** include your reasoning, intended conclusion, or session narrative. Report both
readings; do not silently adopt either.

## Forbidden

- Writing the headline, summary, or reply before the ledger exists.
- Offering "Passed N/N checks" as evidence for a claim.
- Reporting a control as passing without stating what it could have detected.
- Reporting `gate_audit.sh` as clean when it parsed zero labelled checks or had a parse mismatch.
- Editing [gate_audit.sh](./gate_audit.sh) without re-running `bash <skill-dir>/selftest.sh` and confirming 0 failures.

## Related

- `BUGS.md`, `AGENTS.md` ("Research-claim discipline")
- Skills: `simple-case-gate`, `reality-check`, `cross-validate`
