---
name: experiment-gate
description: Run analytic-limit, symmetry, convergence, and negative-control gates via run_logged.py --tag gate. Use before promoting a numerical branch or writing claim prose.
---

# experiment-gate: invariant verification before branch promotion

Run the project's numerical gate suite before promoting a `research/*` or `feature/*` branch into `main` or writing headline prose via `claim-audit`.

## Required checks

Every numerical gate run must declare explicit pass/fail checks (`assert` or `gate(label, cond)`) covering at least one applicable category:

1. **Known analytic or exact limit**: reproduce a closed-form limit (zero coupling, linearized limit, small-step limit) within stated tolerance.
2. **Conservation or symmetry**: verify conserved quantities (energy, mass, probability sum, norm, trace, gauge/transpose symmetry) hold to machine precision or time-step discretization order.
3. **Convergence order**: halve step size or grid spacing and verify residual drops at the expected asymptotic rate rather than testing a single grid point.
4. **Negative control**: confirm the check fails cleanly on a known-broken parameter or sign flip (never rely on a vacuous pass).

## Execution

1. Run the gate suite via `run_logged.py`:

```bash
python3 <experiments-root>/scripts/run_logged.py \
  --tag gate \
  --seed 0 \
  --out numerics/generated/gate_summary.json \
  -- python3 numerics/run_gates.py
```

2. Inspect figure provenance with `check-figures` (`check_figures.py .`).
3. For empirical or statistical claims, run `statistical-audit` on the design,
   uncertainty, and multiplicity before writing prose.
4. Audit the headline before writing prose or changelog notes using `claim-audit`.
5. Record the passing commit SHA and range of validity (`N`, tolerance, grid
   size) in `AGENTS.md` or `CHANGELOG.md`. Never claim unconditional validity
   from finite checks.
