# Domain statistical checklists and preregistration

Read this reference when auditing machine-learning or Bayesian models, drafting a preregistration, or checking EQUATOR study-reporting standards.

## Machine learning and Bayesian audits

- **Baselines and budgets:** compare against strong, tuned baselines on identical splits and compute budgets; report uncertainty across seeds or folds.
- **Validation hygiene:** use nested cross-validation whenever hyperparameters are tuned; keep the final test split untouched until final evaluation.
- **Class imbalance and calibration:** pair headline metrics with imbalance-aware metrics, proper scoring rules, calibration checks, and confusion behavior when decisions depend on probabilities (never rely on raw accuracy alone on imbalanced data).
- **Ablations:** isolate each claimed component and retune baselines when removing a component so the ablation does not inflate its effect.
- **Bayesian models:** state priors explicitly, run prior-sensitivity checks, and report posterior intervals with convergence (`R-hat`) and effective sample size (`ESS`) diagnostics.

## Preregistration

Before collecting or simulating confirmatory data, copy [templates/preregistration.md](../templates/preregistration.md) to lock hypothesis, primary outcome, design, exclusions, analysis plan, and stopping rule. After the run, append a dated **Deviations** section explaining every change rather than editing the original plan retroactively.

## EQUATOR reporting checklists

Match the study type when applicable and explicitly list any missing items:
- **PRISMA 2020:** systematic reviews and meta-analyses.
- **CONSORT:** randomized controlled trials.
- **STROBE:** observational studies.
