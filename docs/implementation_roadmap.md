# Implementation Roadmap

> **Purpose:** Phase 0–5 Definition of Done checklists — what "done" means for each phase.
> **Audience:** Project tracker, AI agent checking whether a phase can be closed.
> **Read when:** Checking phase-completion status; deciding what to work on next.
> **Depends on:** [data_pipeline.md](data_pipeline.md), [machine_learning.md](machine_learning.md), [validation.md](validation.md), [architecture_decisions.md](architecture_decisions.md) (gate rationale pointers)
> **Depended on by:** — (top of the dependency chain for tracking)

## Table of Contents
- [Phase 0 — Setup](#phase-0--setup)
- [Phase 1 — Data Acquisition](#phase-1--data-acquisition)
- [Phase 2 — Signal Engineering](#phase-2--signal-engineering--gate)
- [Phase 3 — ML Forecasting](#phase-3--ml-forecasting)
- [Phase 4 — Validation](#phase-4--validation)
- [Phase 5 — Dashboard](#phase-5--dashboard)

A phase is done when **all** items are checked. Rationale for each gate's specific threshold lives in [architecture_decisions.md](architecture_decisions.md) — the ADR number is given inline; it is not re-explained here.

---

## Phase 0 — Setup
- [ ] All libraries install without error in a fresh Colab session
- [x] CDSE bearer token returned successfully
- [x] ~~GEE initialized with project ID~~ — dropped as a gate; GEE is optional (ADR-17)
- [x] CDS API key validated
- [x] `00_setup_and_auth.ipynb` runs top-to-bottom after credential entry only

## Phase 1 — Data Acquisition
- [ ] `data/processed/no2_daily.parquet` exists with schema: `date, roi_id, no2_mean, no2_pixel_count, qa_pass_rate, gap` (see [data_pipeline.md](data_pipeline.md))
- [ ] `(date, roi_id)` uniqueness enforced — same-day multi-scene overlaps resolved via pixel-count-weighted mean, not overwrite or duplication
- [ ] Data covers 2019-01-01 to present for all 4 ROIs
- [ ] QA filter (`qa_value >= TROPOMI_OFFL_QA_THRESHOLD`, 0.75 — ADR-08) applied and pass rate logged per scene
- [ ] No silent NaN rows — gaps flagged explicitly
- [ ] `data/processed/acquired_scenes.parquet` exists and records every acquired scene — resume keys on it, **not** on file presence, since processed scenes are deleted (ADR-36 amending ADR-15)
- [ ] Batched partials collapse to the same table as an unbatched run, to within float64 rounding — asserted in `tests/test_raster.py`
- [ ] Re-running notebook skips already-acquired scenes
- [ ] Parquet write is atomic (ADR-11)
- [ ] `01_data_acquisition.ipynb` runs top-to-bottom reproducibly

## Phase 2 — Signal Engineering ← GATE
Do not proceed to Phase 3 until all items pass.

- [ ] `data/processed/anomaly_daily.parquet` exists with schema: `date, roi_id, anomaly_score, wind_corrected_anomaly, wind_speed_ms, holiday_flag, qa_pass_rate, low_confidence_baseline` (`wind_speed_ms` added by ADR-29)
- [ ] `data/processed/ciai_daily.parquet` exists with schema: `date, ciai_score, roi_count, low_coverage`
- [ ] `(date, roi_id)` uniqueness enforced on `anomaly_daily.parquet`
- [ ] COVID drop (Feb–Mar 2020) visible in CIAI time series — visually dramatic, not subtle. Note: this period's baseline is built on a 1-year lookback, not the full 3 (ADR-10) — a known, documented limitation, not a gate failure, but must be stated in MODEL_CARD.md
- [ ] LNY drop visible in every year of the series
- [ ] Wind correction reduces residual variance in at least `min_wind_correction_pass_fraction` (0.75, i.e. 3 of 4) ROIs
- [ ] Actual `low_coverage=True` fraction across the series reported (ADR-09), **alongside the `gap=True` fraction and the attribution split** — `signal.summarize_coverage` returns all of them, and ADR-20/ADR-26 require they never be merged into one number
- [ ] Both parquet writes verified atomic (ADR-11)
- [ ] `02_signal_engineering.ipynb` runs top-to-bottom reproducibly

## Phase 3 — ML Forecasting
- [ ] XGBoost trained and serialized: `outputs/models/xgb_t7.pkl`, `xgb_t14.pkl`
- [ ] SHAP summary plot saved per horizon: `outputs/figures/shap_summary_t7.html`, `shap_summary_t14.html` — HTML, not PNG: static image export needs `kaleido` and `shap`'s own plotter needs `matplotlib`, neither of which is a declared dependency
- [ ] Directional accuracy ≥ `min_directional_accuracy` (0.58) on 2023–2024+ held-out test set for both horizons, AND strictly exceeds both `RANDOM_BASELINE_ACCURACY` (0.5) and the persistence baseline (ADR-12)
- [ ] One-sided binomial test of model accuracy against H₀=0.5 achieves p < `binomial_significance_threshold` (0.01), computed against the actual **scored** N from `count_scored_rows` — after NaN and zero-change rows drop out, so smaller than the test set, and never an assumed/hardcoded sample size (ADR-12, ADR-32)
- [ ] `outputs/models/MODEL_CARD.md` written (see template in [machine_learning.md](machine_learning.md)), with the three-way baseline comparison table filled in
- [ ] `03_ml_forecasting.ipynb` runs top-to-bottom reproducibly

## Phase 4 — Validation
- [ ] `data/external/china_pmi.csv` exists with NBS and Caixin series
- [ ] Pearson r computed at lags -3 to +3 months (7 lags) with p-values
- [ ] Lead-lag plot saved: `outputs/figures/lead_lag.html` — HTML for the same reason as Phase 3's SHAP figure. `viz.py` defines no dedicated correlogram factory, so this file holds the dual-axis CIAI-vs-PMI comparison; the per-lag numbers are the printed tables
- [ ] At least one lag achieves p < `pmi_significance_threshold` (0.05) **on NBS**, the pre-registered series — Caixin is a robustness check and never a second attempt at the bar (ADR-33); `pmi_preferred_significance` (0.01) preferred and also serves as the multiple-comparison-aware bar (ADR-13)
- [ ] MODEL_CARD.md discloses `n_lags_tested` and that the reported lag is the best of that many tested, **and** that 2 series were examined for 14 correlations in total with the gate judged on NBS (ADR-33)
- [ ] If p ≥ 0.05 after one re-check pass of wind correction and baseline window, the honest null result is documented — do not continue iterating past that one pass (ADR-13 stopping rule)
- [ ] `04_validation.ipynb` runs top-to-bottom reproducibly

## Phase 5 — Dashboard
- [ ] Interactive Plotly map showing each ROI's latest `wind_corrected_anomaly` at its bounding-box centroid — the per-ROI table, since the composite has no `roi_id` (ADR-34)
- [ ] Time series: CIAI vs PMI dual-axis, COVID and LNY annotated
- [ ] SHAP summary chart embedded
- [ ] `outputs/figures/dashboard.html` is a single self-contained file: the plotly bundle is inlined exactly once and the markup references nothing external — no `<script src>`, no external `<link>`/`<img>`/`<iframe>`. Asserted against the markup, not by searching for `cdn.plot.ly`, which plotly's own minified source always contains (ADR-34). Basemap tiles are still fetched at view time; inherent to any tile map
- [ ] `05_dashboard.ipynb` runs top-to-bottom reproducibly
