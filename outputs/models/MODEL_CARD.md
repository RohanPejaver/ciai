# CIAI Model Card

*Written 2026-10-15 from the real, full-scale run of notebooks 03 and 04.
Every number below was produced by those notebooks or by
`scripts/phase3_disclosures.py` / `scripts/phase4_recheck.py` against the data
in `data/processed/` (acquisition 2019-01-01 → 2026-08-30, 4,541 scenes).*

## Summary — read this first

- **Phase 3 (forecasting): both horizons PASS the pre-registered ADR-12 gate.**
  Directional accuracy is 71.0% (t+7) and 71.3% (t+14). Both clear the 0.58 bar
  and p < 0.01, and both beat the random baseline and the persistence baseline.
- **That PASS should be read narrowly.** A one-line rule, "predict that CIAI
  moves back toward its seasonal baseline", i.e. `sign(-ciai_score(t))`,
  scores **72.9% (t+7) and 77.5% (t+14)** on the same rows. That is at or above
  the model, and the model agrees with that rule on 80% / 81% of days. The
  forecastable content at these horizons is that **CIAI's deviations from
  baseline are transient**. XGBoost does not add skill beyond mean reversion.
  This comparison is a post-hoc disclosure, not a gate.
- **Phase 4 (PMI validation): honest null.** No lag from −3 to +3 months clears
  p < 0.05 on NBS, the pre-registered series. The best is lag 0 (coincident,
  not leading) with r = 0.208 and p = 0.065. ADR-13's one re-check pass found
  the wind correction and baseline window implemented exactly as specified, so
  the null ships.
- Together, CIAI is a characterised daily nowcasting construct. It detects the
  2020 COVID shutdown and most Lunar New Years, but on this record it does
  **not** demonstrably track or lead manufacturing PMI, and its short-horizon
  predictability is mean reversion.

## Model
XGBoost regressor (`xgboost_params` in `config/model_params.yaml`, forwarded
verbatim: 300 trees, depth 4, learning rate 0.05, subsample 0.8,
colsample 0.8, min_child_weight 5, seed 42). Two versions:
`outputs/models/xgb_t7.pkl` (7-day ahead) and `xgb_t14.pkl` (14-day ahead).

## Training data
CIAI daily scores before 2023-01-01. Excludes low_coverage=True dates, and
dates whose lag/rolling features are undefined. Realised training rows:

| Horizon | Span | Rows |
|---|---|---|
| t+7  | 2020-02-11 → 2022-12-31 | 191 |
| t+14 | 2020-01-29 → 2022-12-24 | 201 |

2019 contributes no rows. It is the first acquisition year, so it has no prior
year to baseline against (qualification rate 0.0055). Only 791 of 2,799
calendar dates survive low-coverage exclusion and the feature warm-up.

## Features
- `ciai_score`: the composite level at t. Added by ADR-42, ADR-35's single
  re-check pass. It is the dominant feature: mean |SHAP| is 0.214 (t+7) and
  0.261 (t+14), about 4× the next feature.
- `ciai_lag_7`, `ciai_lag_14`, `ciai_lag_28`: the composite 7/14/28 days ago
- `ciai_roll_7`, `ciai_roll_28`: rolling means over 7/28 days, shifted one day
  so no window includes its own row's date
- `wind_speed`: NaN-skipping mean of `wind_speed_ms` across ROIs on that date
  (persisted per ADR-29)
- `holiday_flag`: LNY / Golden Week / May Day window (ADR-05, ADR-25). It is
  the least important feature (mean |SHAP| ≈ 0.002).
- `month_sin`, `month_cos`: cyclical month encoding, so December and January
  are adjacent rather than 11 units apart

## Target
`y_h(t) = ciai_score(t + h days) − ciai_score(t)`: the realized change in the
composite h **calendar** days ahead, for h in `forecast_horizon_days` (ADR-32,
ADR-41). Rows whose t + h is not a kept (non-low-coverage) date have no target
and are dropped. Regressed as a float and judged by its sign. The primary
metric is directional accuracy. Rows where the true change is exactly 0.0 have
no direction and are excluded from the accuracy denominator.

## Test set
2023-01-01 to present. Temporal split, no shuffle. 229 (t+7) and 226 (t+14) test
rows have a realized target. The scored rows, which also need a persistence
prediction (t − h kept) and a non-zero change, span 2023-01-09 → 2026-04-18
(t+7) and 2023-01-02 → 2026-02-24 (t+14). That covers three full annual cycles,
including LNY and Golden Week. The test set ends months before the acquisition
does (2026-08-30) because summer qualification is low.

## Results
| Horizon | Model accuracy | Random baseline (0.5) | Persistence baseline | Binomial p-value (vs. random, actual N) |
|---|---|---|---|---|
| t+7  | 71.0% | 50% | 29.0% | p = 9.2e-8 (n = 155) |
| t+14 | 71.3% | 50% | 37.2% | p = 7.0e-7 (n = 129) |

N is the actual scored row count, the joint row set `compare_baselines`
scores model, persistence and truth on. It is not the test-set length and is
not assumed (ADR-12, ADR-38). Both are below `minimum_testable_n` = 231. That
figure is the n at which a model scoring *exactly* the 0.58 bar could clear
p < 0.01. A model this far above the bar clears it on fewer rows (ADR-42
correction).

**Persistence well below 50% is itself a finding.** The realized h-day change
tends to *reverse*. On training data alone, corr(level at t, y_h) is −0.644
(h = 7) and −0.704 (h = 14).

### Post-hoc disclosure (not a gate), same scored rows

From `scripts/phase3_disclosures.py`:

| Horizon | Model | Anti-persistence | `sign(-level)` (revert to baseline) | Revert to 28-day mean | Model agrees with `sign(-level)` |
|---|---|---|---|---|---|
| t+7  | 71.0% | 71.0% | 72.9% | 70.3% | 80.0% |
| t+14 | 71.3% | 62.8% | 77.5% | 69.8% | 81.4% |

Robustness: the wind-correction slope is fitted once over 2019–2026, which
includes the test period, so it is a mild look-ahead. Re-fitting it on
pre-2023 rows only barely changes the slopes (BTH −0.1345 → −0.1242, PRD
−0.0894 → −0.0963, SX −0.0895 → −0.0862, YRD −0.0776 → −0.0784) or the result
(t+7 72.9%, t+14 71.3%).

### How these numbers were reached (the full record)

The pre-registered process (ADR-35) allowed one re-check pass. Three runs
happened, and all are kept here:

1. **First run: FAIL, but measured on defective code.** t+7 50.6% vs
   persistence 60.8% (p = 0.42, n = 423). t+14 57.2% vs 63.5% (p = 0.0019,
   n = 416). Two defects were found (ADR-41). (a) The horizon was counted in
   *rows* on a frame with low-coverage holes, so "t+7" spanned a median of 17
   calendar days. (b) The persistence baseline was `y_true.shift(1)`, which
   for h > 1 reads h − 1 days of the future. Fixing defects is not the
   re-check pass.
2. **After ADR-41's fix: FAIL.** t+7 51.6% (p = 0.37, n = 155). t+14 54.3%
   (p = 0.19, n = 129). Persistence was 29.0% / 37.2%.
3. **ADR-35's re-check pass (ADR-42), one change, decided before the run:**
   the level at t became a feature, justified on training-data evidence.
   Hyperparameters, windows, the target, the split date and the bar were not
   touched. Result: the PASS above. The pass is now spent. Nothing further
   was tried.

## Phase 4 — PMI validation
81 months with at least one usable CIAI day, against 91 PMI months
(2019-01 → 2026-07). **7 lags tested per series × 2 series = 14 correlations
computed in total. The gate is judged on NBS alone; Caixin is a robustness
check and never a second attempt at the bar (ADR-33).** The reported lag is
the best of the 7 tested on NBS, uncorrected for that multiple comparison
(ADR-13).

| Series | Role | Best lag | r | p |
|---|---|---|---|---|
| `pmi_nbs` | Pre-registered | 0 (coincident) | 0.208 | 0.065 |
| `pmi_caixin` | Robustness check | +2 (CIAI leads) | 0.151 | 0.188 |

**Verdict: FAIL, shipped as an honest null.** ADR-13's single re-check pass
(`scripts/phase4_recheck.py`) recomputed the baseline window and the wind
correction independently from `no2_daily.parquet`. Both matched
`anomaly_daily.parquet` exactly: 0 difference on 400 sampled ROI-days, and at
most 4.4e-16 on the wind correction for all four ROIs. Neither is
mis-implemented, so iteration stopped there.

A note for any future, *pre-registered* follow-up, not a reason to re-run
this one. PMI is a month-on-month diffusion index (50 = no change). CIAI is a
deviation from a multi-year same-week baseline, closer to a year-on-year
level. Comparing the two directly is a conceptual mismatch that may depress
r. Changing the transformation now, after seeing the null, would be exactly
the iteration ADR-13 forbids.

## Known limitations
- Wind correction does not account for boundary layer height variation
- ERA5 reanalysis wind data has 0.25° spatial resolution — may not resolve
  within-ROI wind patterns for smaller clusters
- The wind slope is fitted per ROI over the full 2019–2026 span, test period
  included. The measured effect on Phase 3 is negligible (see above).
- Equal-weighting of ROIs does not reflect differential economic importance
- The COVID-2020 baseline period is built on a 1-year lookback rather than
  the standard 3-year lookback (ADR-10), since only one prior year of data
  existed at that point in the series
- **COVID is visible via a failure to recover, not via a deeper LNY dip.**
  Several other years dip harder *during* the LNY window itself. The
  distinguishing signature is that 2020 alone stays suppressed afterward:
  post-LNY (day 9–45) mean is −0.090 for 2020, against +0.012 to +0.511 for
  every other assessable year (2021–2026).
- **The LNY drop is not visible in every year.** It is clear in 2020, 2022,
  2023, 2024 and 2026, with no dip in 2021 (≈ −0.001) or 2025 (+0.076). 2019
  cannot be assessed because it has no prior-year baseline. This is a measured
  property of the data, and no threshold was changed to reach or remove it.
- Coverage is the binding constraint. 50.05% of dates are `low_coverage`,
  almost entirely from QA pass rate (cloud), not missing acquisitions
  (`gap_fraction` 0.268%). The model sees 791 of 2,799 dates and scores 155 /
  129 test rows.
- The reported PMI lead-lag correlation is the best of n_lags_tested = 7 lags
  tested; the significance threshold is not corrected for this multiple
  comparison beyond the preferred p<0.01 bar (ADR-13)
- Two PMI series were examined — 7 lags each, 14 correlations in total. The
  gate is judged on NBS alone, the pre-registered series; Caixin is a
  robustness check and never a second attempt at the bar (ADR-33)
- The `pmi_caixin` column likely splices the original Caixin series with its
  2025 RatingDog successor at the handover point.
- With h-day changes on daily data, consecutive targets overlap heavily, so
  scored rows are not independent. The binomial test treats them as
  independent and therefore overstates significance. The p-values above are
  small enough that this does not change the verdict, but they should not be
  read literally.
- The model's skill is mean reversion of a noisy anomaly. Part of what
  reverts is TROPOMI retrieval noise rather than economic activity, and this
  card makes no claim to have separated the two.

## Intended use
Portfolio demonstration of alternative data signal construction.
Not intended for live trading.
