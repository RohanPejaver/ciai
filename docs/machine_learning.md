# Machine Learning

> **Purpose:** Phase 3 narrative — feature engineering, train/test split, XGBoost training, SHAP, the baseline-comparison methodology — plus the MODEL_CARD.md template.
> **Audience:** ML implementer, AI agent doing Phase 3 work.
> **Read when:** Working on `model.py`; writing `MODEL_CARD.md`.
> **Depends on:** [data_pipeline.md](data_pipeline.md), [module_specifications.md](module_specifications.md), [architecture_decisions.md](architecture_decisions.md) (ADR-12), [configuration.md](configuration.md)
> **Depended on by:** [implementation_roadmap.md](implementation_roadmap.md)

## Table of Contents
- [Phase 3 Overview](#phase-3-overview)
- [MODEL_CARD.md Template](#model_cardmd-template)

---

## Phase 3 Overview

`model.py` consumes `ciai_daily.parquet` (see [data_pipeline.md](data_pipeline.md)). `build_features` constructs lags (`t-7, t-14, t-28`) and rolling means (`7d, 28d`) plus `wind_speed`, `holiday_flag`, `month_sin`, `month_cos` — all lag/window values from `config/model_params.yaml` (see [configuration.md](configuration.md)), never hardcoded (see [coding_standards.md](coding_standards.md) for the magic-number policy these values must follow).

`train_test_split_temporal` performs a no-shuffle temporal split at `test_start_date` (config). Two XGBoost regressors are trained — t+7 and t+14 horizons ([architecture_decisions.md](architecture_decisions.md) ADR-06 for why XGBoost is primary and TFT is secondary/non-blocking).

Evaluation is a three-way comparison, not a single number — see ADR-12 for the full rationale:
1. `evaluate_directional_accuracy` — the model's own score.
2. `RANDOM_BASELINE_ACCURACY` (0.5, named constant, not config — see [module_specifications.md](module_specifications.md)).
3. `compute_persistence_baseline` + `evaluate_directional_accuracy` on it — the naive "predict yesterday's direction" baseline.

`compare_baselines` returns all three; `compute_binomial_significance` tests the model's accuracy against H₀=0.5 using the actual held-out N (never a hardcoded sample size). `compute_shap` produces the SHAP explanation for `make_shap_summary` in `viz.py`.

Phase 3 completion criteria (accuracy threshold, binomial p-value threshold, required artifacts): [implementation_roadmap.md](implementation_roadmap.md).

## MODEL_CARD.md Template

Write this when Phase 3 is complete. Fill every field — no placeholders.

```markdown
# CIAI Model Card

## Model
XGBoost regressor. Two versions: t+7 (7-day ahead) and t+14 (14-day ahead).

## Training data
CIAI daily scores 2019-01-01 to 2022-12-31. Excludes low_coverage=True dates.

## Features
[List all features with brief description of each — lags t-7/t-14/t-28,
rolling means 7d/28d, wind_speed, holiday_flag, month_sin, month_cos]

## Target
Direction of CIAI change at horizon t+N. Primary metric: directional accuracy.

## Test set
2023-01-01 to present. Temporal split — no shuffle. Training set covers the
full pre-2023 record; test set covers 2023 onward to the acquisition date
(will exceed 2 years the longer implementation is delayed — this only
strengthens the result, and still covers ≥2 full annual cycles including
LNY and Golden Week).

## Results
| Horizon | Model accuracy | Random baseline (0.5) | Persistence baseline | Binomial p-value (vs. random, actual N) |
|---|---|---|---|---|
| t+7  | X% | 50% | Y% | p = Z |
| t+14 | X% | 50% | Y% | p = Z |

## Known limitations
- Wind correction does not account for boundary layer height variation
- ERA5 reanalysis wind data has 0.25° spatial resolution — may not resolve
  within-ROI wind patterns for smaller clusters
- Equal-weighting of ROIs does not reflect differential economic importance
- The COVID-2020 baseline period is built on a 1-year lookback rather than
  the standard 3-year lookback (ADR-10), since only one prior year of data
  existed at that point in the series
- The reported PMI lead-lag correlation is the best of n_lags_tested lags
  tested; the significance threshold is not corrected for this multiple
  comparison beyond the preferred p<0.01 bar (ADR-13)

## Intended use
Portfolio demonstration of alternative data signal construction.
Not intended for live trading.
```

ADR references above (ADR-10, ADR-13) resolve in [architecture_decisions.md](architecture_decisions.md).
