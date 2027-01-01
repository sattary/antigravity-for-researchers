---
name: statistical-audit
description: Audit estimand, design, leakage, uncertainty, multiplicity, and robustness before empirical claims. Use before confirmatory runs, after experiments, or before manuscript/rebuttal statistics.
---

# statistical-audit: empirical rigor before prose

Run before any data, model, benchmark, or significance-test claim enters a brief, manuscript, or rebuttal. For ML/Bayesian checks, preregistration workflow, or EQUATOR reporting checklists (`PRISMA 2020`, `CONSORT`, `STROBE`), also read [references/checklists.md](./references/checklists.md).

## Audit workflow

### 1. State the estimand and plan status

Write one sentence per claim naming population/dataset, variable/treatment, comparison, outcome, and direction. Label each analysis **confirmatory** (planned before inspecting outcomes) or **exploratory** (post hoc) and keep exploratory results labeled as exploratory.

### 2. Audit design, leakage, and controls

- Record sample size, sampling rule, exclusion rule, stopping rule, and missing-data mechanism.
- Verify train, validation, and test splits are strictly disjoint; check for target leakage, duplicate records, and preprocessing fit on test data.
- Record all random seeds, run multi-seed sweeps for stochastic methods, and report center plus spread across seeds (never a single cherry-picked seed).
- Include negative controls (shuffled-label or null baselines) proving the pipeline can fail; disclose every failed seed, outlier, or control.

### 3. Quantify effects, uncertainty, power, and units

- Report effect size with an uncertainty interval (analytic, bootstrap, or posterior) alongside estimator, sample size, interval method, and confidence level rather than a bare p-value.
- For every hypothesis test, record null, alternative, test statistic, degrees of freedom or resampling scheme, exact p-value or Bayes factor, and assumption checks.
- Record statistical power or target interval precision with minimum detectable effect (MDE) before confirmatory runs.
- Assert physical units, normalization constants, and dimensional consistency in code before interpreting slopes or effect sizes.
- Reserve "significant" for statistical significance with stated decision rule, noting when an interval still spans practically negligible or harmful values.

### 4. Account for multiplicity

Enumerate every comparison, metric, dataset, and subgroup examined. Separate pre-specified tests from exploratory scans; apply a pre-specified correction (Bonferroni, Holm, or FDR) for multiple confirmatory tests or justify a single primary endpoint.

### 5. Stress-test robustness

Run at least one sensitivity check when feasible (alternative reasonable model or preprocessing, seed sweep, outlier sensitivity, subgroup check, or negative control). Record every deviation from the original plan and label deviated analyses exploratory.

### 6. Complete the reporting contract

Every audited empirical claim requires a completed row (verified before prose):

| Field | Required content |
|---|---|
| Claim id | Matches `claim-audit` row |
| Design | Data, split, `n`, seeds, stopping rule |
| Estimator | Statistic or model and assumptions |
| Uncertainty | Effect size, interval + level, seed spread |
| Multiplicity | Planned family + correction, or exploratory tag |
| Robustness | Checks run and observed sensitivity |
| Verdict | Supported, weakened, or unsupported at stated scope |

## Report shape

```text
Claim: <id and one-sentence estimand>
Plan status: confirmatory / exploratory / preregistered
Design: <data, n, splits, seeds, leakage check>
Estimate: <effect size> <interval> (power/MDE: <value or n/a>, units verified: yes/no)
Tests: <family, correction, exact p or posterior>
Robustness: <checks and outcome>
Verdict: supported / weakened / unsupported at <scope>
Deviations: <list or none>
```
