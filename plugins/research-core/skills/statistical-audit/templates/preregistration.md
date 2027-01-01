# Preregistration: [Study title]

- **Authors:** [names]
- **Date:** [YYYY-MM-DD]
- **Status:** draft / locked before data collection / locked before analysis
- **Linked claim ids:** [C1, C2]

## 1. Research question and hypotheses

- **Primary question:** [one sentence]
- **H1 (confirmatory):** [directional or interval hypothesis]
- **H0 (null):** [exact null]
- **Secondary questions:** [list, marked exploratory]
- **Exploratory questions:** [list]

## 2. Estimand

- **Population or dataset:** [definition]
- **Unit of analysis:** [row, subject, simulation, document]
- **Treatment or variable:** [definition and levels]
- **Comparison:** [baseline or control]
- **Outcome:** [metric, units, aggregation]
- **Effect measure:** [difference, ratio, slope, or score]

## 3. Design and data collection

- **Data source:** [path, collection script, or source id]
- **Sampling rule:** [how units enter the dataset]
- **Sample size:** [target n and rationale]
- **Power or precision target:** [minimum detectable effect or interval width]
- **Seeds:** [seed list and number of repetitions for stochastic runs]
- **Splits:** [train, validation, test rules and leakage controls]
- **Randomization or blocking:** [if applicable]
- **Run ledger tag:** [expected run tag]

## 4. Variables and preprocessing

- **Primary outcome definition:** [formula or code path]
- **Covariates:** [list]
- **Exclusion rules:** [pre-specified, with counts to report]
- **Missing data plan:** [rule and sensitivity check]
- **Preprocessing fit scope:** [fit only on training data, or explicit note]

## 5. Analysis plan

- **Primary estimator:** [statistic or model and implementation]
- **Assumptions and checks:** [list]
- **Uncertainty:** [interval method, confidence level, seed spread]
- **Primary test:** [test name, two or one sided, alpha]
- **Secondary analyses:** [list, marked exploratory]
- **Model selection:** [fixed or nested cross-validation rule]
- **Baselines:** [strong and naive baselines with tuning budget]

## 6. Multiplicity

- **Confirmatory test family:** [all tests and outcomes included]
- **Correction:** [Holm, Bonferroni, false discovery rate, or none]
- **Reason for no correction:** [single primary endpoint, if true]
- **Exploratory analyses:** [listed and labeled as such]

## 7. Robustness and negative controls

- **Negative control:** [shuffled labels, null model, or known-broken run]
- **Sensitivity checks:** [alternative model, seed sweep, subgroup]
- **Diagnostics:** [calibration, residual, convergence, effective sample size]
- **Failure criterion:** [what result would refute the claim]

## 8. Stopping and reporting

- **Stopping rule:** [fixed n, sequential rule, or no early stop]
- **Reporting rule:** report every pre-specified outcome and every failed
  control, including null results.
- **Deviation rule:** every change after lock is logged in section 9 with
  its reason and gets an exploratory label.

## 9. Deviations log

| Date | Planned item | Actual change | Reason | Impact on claim |
|---|---|---|---|---|
| | | | | |

## 10. Lock checklist

- [ ] Primary outcome and estimator are specified in one sentence each.
- [ ] Sample size and stopping rule are fixed.
- [ ] Multiplicity family and correction are stated.
- [ ] Negative control and failure criterion are stated.
- [ ] Seeds and run ledger tag are recorded.
- [ ] Locked file hash recorded in the project manifest.
