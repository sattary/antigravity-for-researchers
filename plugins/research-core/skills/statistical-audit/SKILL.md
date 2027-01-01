---
name: statistical-audit
description: Audit design, uncertainty, multiplicity, and robustness before empirical claims.
---

# statistical-audit: empirical rigor before prose

Use this skill whenever a claim depends on data, a model, a benchmark, or a
significance test. Audit the design and analysis first, then write prose.
This skill is required before any empirical headline enters a manuscript,
brief, or response letter.

## When to invoke

- Before collecting or simulating data for a confirmatory claim.
- After an experiment runs and before `claim-audit` turns output into a
  headline.
- When a reviewer questions a p-value, confidence interval, benchmark
  comparison, or ablation.
- When a result looks too clean, too strong, or sensitive to seeds.
- When planning a preregistration. Start from
  [templates/preregistration.md](./templates/preregistration.md).

## Audit workflow

### 1. State the estimand and claim

Write one sentence per claim that names the population or dataset, the
treatment or variable, the comparison, the outcome, and the direction. A
claim that cannot be stated this way is not ready for a test.

Record whether the analysis is confirmatory (planned) or exploratory
(post hoc). Do not present exploratory results as confirmatory.

### 2. Audit design and data integrity

- Record sample size, sampling rule, exclusion rule, and stopping rule.
- For predictive models, verify train, validation, and test splits are
  disjoint. Check for target leakage, duplicate rows, and preprocessing
  fit on test data.
- Record every random seed and rerun with several seeds when results are
  stochastic. Report mean and spread across seeds.
- Use negative controls and shuffled-label or null baselines to prove the
  evaluation can fail.
- Check missing data handling and whether missingness is informative.

### 3. Report estimates with uncertainty

Report an effect size with an interval, not a bare p-value. State the
estimator, sample size, interval method (analytic, bootstrap, or
posterior), and confidence level. For every test, record the null, the
alternative, the test statistic, degrees of freedom or resampling scheme,
and the exact p-value or Bayes factor. Check test assumptions or use a
robust alternative.

### 4. Account for multiplicity

List every comparison, metric, dataset, and subgroup examined. Separate
pre-specified tests from exploratory scans. When multiple confirmatory
tests exist, pre-specify the correction (Bonferroni, Holm, or false
discovery rate) or explain why one primary endpoint stands alone. Never
report only the best of many unrecorded comparisons.

### 5. Audit machine learning and Bayesian claims

- Compare against strong, tuned baselines on identical splits and compute
  budget. Report uncertainty across seeds or folds, not one lucky run.
- Use nested cross-validation when hyperparameters are tuned. Never tune on
  the final test set.
- Report proper scoring metrics, calibration, and confusion behavior when
  decisions depend on probabilities.
- For Bayesian results, state priors, check prior sensitivity, and report
  posterior intervals with diagnostics such as convergence and effective
  sample size.
- Run ablations that isolate the claimed mechanism. An ablation that only
  removes a component without retuning may overstate its importance.

### 6. Stress-test robustness

Plan and run at least one of these when feasible: alternative reasonable
model, alternative preprocessing, seed sweep, outlier sensitivity,
subgroup check, or negative control. Report what failed or weakened the
claim. Record any deviation from the preregistration or analysis plan and
label it as exploratory.

### 6b. Power, units, and reporting checklists

- Record statistical power or target interval precision alongside the
  minimum detectable effect before confirmatory runs.
- Assert physical units, normalization constants, and dimensional
  consistency in code before interpreting effect sizes or slopes.
- Match the study type to its EQUATOR reporting checklist when applicable
  (`PRISMA 2020` for systematic reviews, `CONSORT` for randomized trials,
  `STROBE` for observational studies) and report missing items explicitly.

### 7. Fill the reporting contract

For each claim, record this row in the project brief or audit report:

| Field | Required content |
|---|---|
| Claim id | Matches `claim-audit` table |
| Design | Data, split, n, seeds, stopping rule |
| Estimator | Statistic or model and its assumptions |
| Uncertainty | Interval and level, spread across seeds |
| Multiplicity | Planned family and correction or exploratory label |
| Robustness | Checks run and what they showed |
| Verdict | Supported, weakened, or unsupported at stated scope |

## Preregistration before confirmatory data

Use [templates/preregistration.md](./templates/preregistration.md) to fix
the hypothesis, primary outcome, design, analysis, exclusions, and
stopping rule before running the confirmatory experiment. After the run,
append a deviations section with each change and its reason. Never edit the
original plan to match the result.

## Forbidden

- Reporting a p-value without the test, null, sample size, and test family.
- Turning an exploratory comparison into a confirmatory claim.
- Tuning on the test set or leaking future information into features.
- Reporting a single seed as if it were the expected result.
- Dropping failed seeds, outliers, or negative controls without disclosure.
- Claiming a model works from accuracy alone on imbalanced data.
- Saying an effect is "significant" when only statistical significance is
  meant, or when the interval spans meaningful harm.

## Report shape

```text
Claim: <id and sentence>
Plan status: confirmatory / exploratory / preregistered
Design: <data, n, splits, seeds>
Estimate: <effect size> <interval>
Tests: <family, correction, exact p or posterior>
Robustness: <checks and result>
Verdict: supported / weakened / unsupported at <scope>
Deviations: <list or none>
```

## Related

- `experiment-gate` for physical, mathematical, or convergence invariants.
- `claim-audit` before empirical claims enter prose.
- `manuscript-writing` for reporting results in a paper.
- `peer-review-rebuttal` when reviewers challenge statistical choices.
