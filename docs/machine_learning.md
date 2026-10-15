# Machine Learning

> **Purpose:** Phase 3 narrative — feature engineering, train/test split, XGBoost training, SHAP, the baseline-comparison methodology — plus the MODEL_CARD.md template.
> **Audience:** ML implementer, AI agent doing Phase 3 work.
> **Read when:** Working on `model.py`; writing `MODEL_CARD.md`.
> **Depends on:** [data_pipeline.md](data_pipeline.md), [module_specifications.md](module_specifications.md), [architecture_decisions.md](architecture_decisions.md) (ADR-12, ADR-30, ADR-31, ADR-32), [configuration.md](configuration.md)
> **Depended on by:** [implementation_roadmap.md](implementation_roadmap.md)

## Table of Contents
- [Phase 3 Overview](#phase-3-overview)
- [MODEL_CARD.md Template](#model_cardmd-template)

---

## Phase 3 Overview

`model.py` consumes **both** `ciai_daily.parquet` and `anomaly_daily.parquet` (see [data_pipeline.md](data_pipeline.md)). `build_features` constructs lags (`t-7, t-14, t-28`) and rolling means (`7d, 28d`) plus `wind_speed`, `holiday_flag`, `month_sin`, `month_cos`, and the level `ciai_score` at `t` itself (ADR-42 — observed at `t`, and the change target mean-reverts in it) — all lag/window values from `config/model_params.yaml` (see [configuration.md](configuration.md)), never hardcoded (see [coding_standards.md](coding_standards.md) for the magic-number policy these values must follow). The per-ROI table is a **required second input**: the composite carries neither `wind_speed_ms` nor `holiday_flag`, so two of the six features have no other source ([architecture_decisions.md](architecture_decisions.md) ADR-29, ADR-30). Those windows are passed as explicit keyword arguments rather than read from YAML inside the function, because ADR-14 makes `config.py` the only YAML reader (ADR-30).

**The target (ADR-32).** For horizon `h`, `y_h(t) = ciai_score(t + h days) - ciai_score(t)` — the realized **change** in the composite `h` **calendar** days ahead, looked up by date because the feature frame has low-coverage holes; if `t + h` is not a kept date the row has no target (ADR-41). Float-valued and regressed by `XGBRegressor`, even though the metric that judges it is directional. Predicting the *level* at `t+h` and differencing the predictions was rejected: the level is autocorrelated and largely trivial to predict, so it would dominate the loss while the Definition of Done only ever looks at the change.

Because both the target and the model's output are change series, `evaluate_directional_accuracy` compares their signs **directly** and differences nothing itself, and `compute_persistence_baseline` returns the last fully realized change `ciai_score(t) - ciai_score(t - h)` — the same kind of object as a prediction, and never `y_true.shift(1)`, which for `h > 1` reads `h-1` days of the future (ADR-41). Rows where the true change is exactly `0.0` have no direction and leave the denominator; rows without a realized target or baseline are dropped, never filled. `count_scored_rows` reports the resulting `n`, which is smaller than the test set and is what `compute_binomial_significance` must be given.

The XGBoost hyperparameters live in `model_params.yaml` as the nested `xgboost_params` mapping and are forwarded verbatim — nothing is set, defaulted, or overridden in `src/` (ADR-31).

`train_test_split_temporal` performs a no-shuffle temporal split at `test_start_date` (config). Two XGBoost regressors are trained — t+7 and t+14 horizons ([architecture_decisions.md](architecture_decisions.md) ADR-06 for why XGBoost is primary and TFT is secondary/non-blocking).

Evaluation is a three-way comparison, not a single number — see ADR-12 for the full rationale:
1. `evaluate_directional_accuracy` — the model's own score.
2. `RANDOM_BASELINE_ACCURACY` (0.5, named constant, not config — see [module_specifications.md](module_specifications.md)).
3. `compute_persistence_baseline` + `evaluate_directional_accuracy` on it — the naive "the last fully realized `h`-day change repeats" baseline, `ciai_score(t) - ciai_score(t - h)` (ADR-41).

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
- `ciai_score` — the composite level at t (added by ADR-42, ADR-35's
  re-check pass)
- `ciai_lag_7`, `ciai_lag_14`, `ciai_lag_28` — the composite 7/14/28 days ago
- `ciai_roll_7`, `ciai_roll_28` — rolling means over 7/28 days, shifted one day
  so no window includes its own row's date
- `wind_speed` — NaN-skipping mean of `wind_speed_ms` across ROIs that date
  (persisted per ADR-29)
- `holiday_flag` — LNY / Golden Week / May Day window (ADR-05, ADR-25)
- `month_sin`, `month_cos` — cyclical month encoding, so December and January
  are adjacent rather than 11 units apart

## Target
`y_h(t) = ciai_score(t + h days) - ciai_score(t)` — the realized change in the
composite h days ahead, for h in `forecast_horizon_days` (ADR-32). Regressed
as a float; judged by the sign. Primary metric: directional accuracy.
Rows where the true change is exactly 0.0 have no direction and are excluded
from the accuracy denominator.

## Test set
2023-01-01 to present. Temporal split — no shuffle. Training set covers the
full pre-2023 record; test set covers 2023 onward to the acquisition date
(will exceed 2 years the longer implementation is delayed — this only
strengthens the result, and still covers ≥2 full annual cycles including
LNY and Golden Week).

## Results
| Horizon | Model accuracy | Random baseline (0.5) | Persistence baseline | Binomial p-value (vs. random, actual N) |
|---|---|---|---|---|
| t+7  | X% | 50% | Y% | p = Z (n = N) |
| t+14 | X% | 50% | Y% | p = Z (n = N) |

N is the actual scored row count from `count_scored_rows` — after NaN and
zero-change rows drop out — never the test-set length and never assumed
(ADR-12).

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
- Two PMI series were examined — 7 lags each, 14 correlations in total. The
  gate is judged on NBS alone, the pre-registered series; Caixin is a
  robustness check and never a second attempt at the bar (ADR-33)
- With h=7 on daily data, consecutive targets share six of their seven daily
  increments, so the target is strongly autocorrelated and persistence is a
  genuinely strong baseline (ADR-32)

## Intended use
Portfolio demonstration of alternative data signal construction.
Not intended for live trading.
```

ADR references above (ADR-10, ADR-13) resolve in [architecture_decisions.md](architecture_decisions.md).
