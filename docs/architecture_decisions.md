# Architecture Decisions

> **Purpose:** Every settled design decision (ADR-01 through ADR-40; all ratified), with full rationale, alternatives considered, and why they were rejected. The single source of truth for "why is it built this way."
> **Audience:** Anyone questioning a design choice; AI agents needing rationale before proposing a change.
> **Read when:** Before re-opening any design decision; whenever another document says "see ADR-N."
> **Depends on:** [project_overview.md](project_overview.md)
> **Depended on by:** Nearly every other document — this is the most-referenced file in the system.

## Table of Contents
- [ADR-01: Sentinel-5P over Landsat or VIIRS](#adr-01-sentinel-5p-over-landsat-or-viirs)
- [ADR-02: NO₂ over SO₂ or AOD](#adr-02-no-over-so-or-aod)
- [ADR-03: 4 regional ROIs over pixel-level analysis](#adr-03-4-regional-rois-over-pixel-level-analysis)
- [ADR-04: ERA5 wind correction is non-negotiable, and it corrects the anomaly, not raw NO₂](#adr-04-era5-wind-correction-is-non-negotiable-and-it-corrects-the-anomaly-not-raw-no)
- [ADR-05: Lunar New Year, Golden Week, and May Day masking is explicit, not learned, with per-holiday windows](#adr-05-lunar-new-year-golden-week-and-may-day-masking-is-explicit-not-learned-with-per-holiday-windows)
- [ADR-06: XGBoost primary, TFT secondary and non-blocking](#adr-06-xgboost-primary-tft-secondary-and-non-blocking)
- [ADR-07: Google Colab as primary runtime](#adr-07-google-colab-as-primary-runtime)
- [ADR-08: QA thresholds are two independent, intentionally different values at two different granularities](#adr-08-qa-thresholds-are-two-independent-intentionally-different-values-at-two-different-granularities)
- [ADR-09: CIAI composite is equal-weighted mean across available ROIs](#adr-09-ciai-composite-is-equal-weighted-mean-across-available-rois)
- [ADR-10: Baseline is a same-ISO-week median across a 3-year trailing lookback, not a rolling window](#adr-10-baseline-is-a-same-iso-week-median-across-a-3-year-trailing-lookback-not-a-rolling-window)
- [ADR-11: All parquet writes are atomic](#adr-11-all-parquet-writes-are-atomic)
- [ADR-12: Directional accuracy must beat both a random and a persistence baseline, and clear a binomial significance test](#adr-12-directional-accuracy-must-beat-both-a-random-and-a-persistence-baseline-and-clear-a-binomial-significance-test)
- [ADR-13: PMI significance floor is p<0.05, not p<0.10, with an explicit stopping rule and a multiple-comparison disclosure](#adr-13-pmi-significance-floor-is-p005-not-p010-with-an-explicit-stopping-rule-and-a-multiple-comparison-disclosure)
- [ADR-14: Config is loaded once through a validating `src/config.py`, into frozen dataclasses](#adr-14-config-is-loaded-once-through-a-validating-srcconfigpy-into-frozen-dataclasses)
- [ADR-15: Acquisition downloads are `.part`-then-rename, rate limit is an explicit parameter, and only token expiry is fatal](#adr-15-acquisition-downloads-are-part-then-rename-rate-limit-is-an-explicit-parameter-and-only-token-expiry-is-fatal)
- [ADR-16: CDSE access is OData, products are raw NetCDF-4, and RPRO counts — confirmed by live query 2026-08-07](#adr-16-cdse-access-is-odata-products-are-raw-netcdf-4-and-rpro-counts--confirmed-by-live-query-2026-08-07)
- [ADR-17: Earth Engine is an optional capability, not a required credential](#adr-17-earth-engine-is-an-optional-capability-not-a-required-credential)
- [ADR-18: TROPOMI L2 is a grouped swath, not a grid — raster.py reads it accordingly](#adr-18-tropomi-l2-is-a-grouped-swath-not-a-grid--rasterpy-reads-it-accordingly)
- [ADR-19: Gap flagging and interpolation belong to raster.py, and `gap` marks any unobserved row](#adr-19-gap-flagging-and-interpolation-belong-to-rasterpy-and-gap-marks-any-unobserved-row)
- [ADR-20: Interpolated rows are feature-engineering inputs only, never composite inputs — and never baseline inputs](#adr-20-interpolated-rows-are-feature-engineering-inputs-only-never-composite-inputs--and-never-baseline-inputs)
- [ADR-21: WGS84 is validated by range and units, not by a CRS variable — the risk register overstated the control](#adr-21-wgs84-is-validated-by-range-and-units-not-by-a-crs-variable--the-risk-register-overstated-the-control)
- [ADR-22: Python 3.12 is the environment, pinned by a lockfile and enforced in CI](#adr-22-python-312-is-the-environment-pinned-by-a-lockfile-and-enforced-in-ci)
- [ADR-23: Baseline windows exclude the current year, undefined-baseline anomalies are NaN, and coverage is reported as two fractions](#adr-23-baseline-windows-exclude-the-current-year-undefined-baseline-anomalies-are-nan-and-coverage-is-reported-as-two-fractions)
- [ADR-24: Wind correction removes the wind slope only, from overpass-window scalar wind, above a minimum-observation bar](#adr-24-wind-correction-removes-the-wind-slope-only-from-overpass-window-scalar-wind-above-a-minimum-observation-bar)
- [ADR-25: Golden Week is a period, not a day — the holiday mask anchors differ by holiday](#adr-25-golden-week-is-a-period-not-a-day--the-holiday-mask-anchors-differ-by-holiday)
- [ADR-26: `gap` and "unobserved" are different things — coverage attribution keys on qa_pass_rate, not gap](#adr-26-gap-and-unobserved-are-different-things--coverage-attribution-keys-on-qa_pass_rate-not-gap)
- [ADR-27: `bulk_download` accepts a token provider — ADR-15's "re-run it yourself" does not survive an unattended run](#adr-27-bulk_download-accepts-a-token-provider--adr-15s-re-run-it-yourself-does-not-survive-an-unattended-run)
- [ADR-28: Thin-baseline anomalies are disclosed, not filtered — the composite must not silently launder them](#adr-28-thin-baseline-anomalies-are-disclosed-not-filtered--the-composite-must-not-silently-launder-them)
- [ADR-29: `wind_speed_ms` joins the persisted anomaly schema — the wind feature had no source on disk](#adr-29-wind_speed_ms-joins-the-persisted-anomaly-schema--the-wind-feature-had-no-source-on-disk)
- [ADR-30: `build_features` takes its windows as parameters and the per-ROI table as an input](#adr-30-build_features-takes-its-windows-as-parameters-and-the-per-roi-table-as-an-input)
- [ADR-31: XGBoost hyperparameters are config, as one nested mapping](#adr-31-xgboost-hyperparameters-are-config-as-one-nested-mapping)
- [ADR-32: The target is the h-day-ahead *change* in CIAI, and the directional metric differences nothing](#adr-32-the-target-is-the-h-day-ahead-change-in-ciai-and-the-directional-metric-differences-nothing)
- [ADR-33: NBS is the pre-registered PMI series; Caixin is a robustness check](#adr-33-nbs-is-the-pre-registered-pmi-series-caixin-is-a-robustness-check)
- [ADR-34: viz input contracts, the Plotly map API, and what "self-contained" is asserted against](#adr-34-viz-input-contracts-the-plotly-map-api-and-what-self-contained-is-asserted-against)
- [ADR-35: A Phase 3 stopping rule — three outcomes, decided before the number exists](#adr-35-a-phase-3-stopping-rule--three-outcomes-decided-before-the-number-exists)
- [ADR-36: Acquisition runs in bounded batches; raw scenes are transient and the manifest owns idempotency](#adr-36-acquisition-runs-in-bounded-batches-raw-scenes-are-transient-and-the-manifest-owns-idempotency)
- [ADR-37: The coverage attribution key is `low_coverage_dates_all_unobserved`, not `..._all_interpolated`](#adr-37-the-coverage-attribution-key-is-low_coverage_dates_all_unobserved-not-_all_interpolated)
- [ADR-38: `build_features` — lag semantics audited and kept, rolling windows fixed, contiguity asserted](#adr-38-build_features--lag-semantics-audited-and-kept-rolling-windows-fixed-contiguity-asserted)
- [ADR-39: Orphaned scenes are swept at batch start, on manifest membership alone](#adr-39-orphaned-scenes-are-swept-at-batch-start-on-manifest-membership-alone)
- [ADR-40: The batch loop lives in `src/`, and its sequence is pinned by call-order tests](#adr-40-the-batch-loop-lives-in-src-and-its-sequence-is-pinned-by-call-order-tests)
- [ADR-41: The horizon is calendar days, and persistence reads only the realized past](#adr-41-the-horizon-is-calendar-days-and-persistence-reads-only-the-realized-past)
- [ADR-42: ADR-35's one re-check pass — the current level enters the feature set](#adr-42-adr-35s-one-re-check-pass--the-current-level-enters-the-feature-set)
- [ADR-43: The lockfile gate resolves as of a recorded date, with a pinned uv](#adr-43-the-lockfile-gate-resolves-as-of-a-recorded-date-with-a-pinned-uv)

---

**ADR-01: Sentinel-5P over Landsat or VIIRS**
Daily global coverage (Landsat = 16-day revisit, useless for a daily indicator). Direct combustion proxy (VIIRS measures electricity/light, not combustion). Best-in-class free API. Peer-reviewed economic proxy literature exists.

**ADR-02: NO₂ over SO₂ or AOD**
NO₂ is directly tied to combustion across all industrial sectors. Short atmospheric lifetime (~hours-days) means the measurement reflects recent local activity, not accumulated background. Cleanest QA filtering on TROPOMI. Strongest existing literature as economic proxy. SO₂ is sector-specific (smelting); AOD is noisier and less causally direct.

**ADR-03: 4 regional ROIs over pixel-level analysis**
ROI spatial means are computationally tractable in Colab, interpretable in output, and sufficient for an economic indicator. Pixel-level analysis requires full-scene loading (~500MB/scene). 4 ROIs chosen to span maximum sectoral and geographic diversity with minimum acquisition surface. Data is kept in long (per-ROI-row) format specifically to keep future ROI expansion a row-addition, not a schema change.

**Tracked consequence of expanding the ROI set — `signal.compute_baseline` is O(ROIs × ISO weeks × years) in Python loops.** At the current 4 ROIs × 52 weeks × ~7 years this is irrelevant and correctness was rightly preferred: the baseline rule carries three interacting subtleties (same-ISO-week grouping, the trailing window excluding the observation's own year, and the ADR-20 exclusion of interpolated rows), and a vectorised implementation would be materially harder to read and to verify. **Deliberately not optimised, and deliberately recorded here** rather than left in a review comment, because the trigger is exactly the expansion this ADR contemplates: a meaningful increase in ROIs is the point at which this should be revisited. It is not a defect at present scale and premature optimisation is not warranted.

**ADR-04: ERA5 wind correction is non-negotiable, and it corrects the anomaly, not raw NO₂**
NO₂ disperses under high wind, creating false signal (apparent drop when factories are running normally). Skipping correction produces a confounded index. ERA5 reanalysis wind data is free via Copernicus CDS API. **Correction method: `apply_wind_correction` takes an `anomaly_df` (the output of `signal.compute_anomaly`, containing an `anomaly_score` column) and `wind_df`, and regresses `anomaly_score` on 10m wind speed per ROI — never raw NO₂ concentration.** Regressing raw concentration would conflate the wind effect with seasonal/baseline variation in one fit; regressing the anomaly isolates the wind effect on the deviation from expected, which is the causally meaningful quantity. Residuals become `wind_corrected_anomaly`. This makes `correction.py` dependent on `signal.compute_anomaly`'s output despite the file listing order in [repository_structure.md](repository_structure.md) — see the module call order note in [architecture.md](architecture.md). Known limitation not addressed: boundary layer height variation (document in MODEL_CARD.md, do not silently ignore — see [machine_learning.md](machine_learning.md)).

**ADR-05: Lunar New Year, Golden Week, and May Day masking is explicit, not learned, with per-holiday windows**
These holidays produce structured NO₂ drops that are calendar artifacts, not economic signal. If absorbed into the model it dominates feature importance nonsensically. Use `lunardate` library for dynamic LNY calculation (never hardcode dates — LNY drifts up to 4 weeks across years). Windows (all in `config/model_params.yaml`, see [configuration.md](configuration.md); all applied symmetrically around the holiday's first day):
- **LNY: `lny_window_days = 8`** (±8 calendar days). Real-world shutdown typically begins 7–10 days before the holiday and recovery takes 5–7 days after — ±8 is a rounded symmetric compromise of that asymmetric pattern, not an exact fit. ±14 would eat into genuine late-January/early-February economic signal; anything under ±7 clips the pre-holiday wind-down.
- **Golden Week: `golden_week_window_days = 4`** (±4 days around Oct 1, i.e. Sep 27–Oct 11). This is the project's own estimate: the statutory holiday is Oct 1–7, with factories typically shutting 1–2 days early and resuming 1–3 days late. ±7 would mask ~3 weeks of October, too aggressive for a holiday of this scale.
- **May Day: `may_day_window_days = 3`** (±3 days around May 1, i.e. Apr 28–May 4). Statutory holiday is 5 days (May 1–5) since 2019, but supply chains don't fully stop the way they do for Golden Week, so the window is narrower.

**ADR-06: XGBoost primary, TFT secondary and non-blocking**
XGBoost trained first: rapid iteration, SHAP explainability, legible to non-ML interviewers. TFT (pytorch-forecasting) trained second to capture long-range temporal dependencies. Dashboard and validation do not depend on TFT. If Colab GPU quota is exhausted, ship without TFT — XGBoost alone is a complete story.

**ADR-07: Google Colab as primary runtime**
No local setup required. All heavy computation in the cloud. Intermediate `.parquet` files saved to Google Drive to survive session resets, using the atomic-write pattern in ADR-11. Known limitation: session resets require re-mounting Drive and re-authenticating. Acquisition notebook must be fully idempotent (skip already-downloaded files).

**ADR-08: QA thresholds are two independent, intentionally different values at two different granularities**
- **Pixel-level QA threshold: `0.75`, hardcoded as a named constant `TROPOMI_OFFL_QA_THRESHOLD` in `raster.py`, not in config.** This is ESA's number, not ours: the TROPOMI L2 OFFL product manual defines `qa_value < 0.5` as bad (heavy cloud, snow), `0.5–0.75` as degraded, and `≥0.75` as the published recommended minimum for scientific use. The nearest alternative, 0.5, admits degraded retrievals and injects cloud-contamination noise directly into the baseline. The other direction, 0.85, discards too much data in consistently cloudy regions like YRD in summer. Because this is an externally published standard rather than a project judgment call, it is exempt from the config-only rule in [coding_standards.md](coding_standards.md) — see that document for the exact exemption criteria.
- **ROI-day coverage threshold: `roi_qa_pass_rate_threshold = 0.6` in config**, used by `build_ciai_score` (ADR-09) to decide whether an ROI's day is included in the composite at all. Accepting a ROI at 50% pixel pass-rate (the original spec) means the mean is only over the lucky cloud-free half of the ROI, introducing spatial selection bias. Matching the pixel-level bar (0.75) was considered and rejected — it would exclude entire ROIs on most cloudy days in YRD/PRD, systematically underweighting southern China in the composite. 0.6 requires a genuine majority with margin.
- **Gap interpolation: gaps of `max_gap_interpolation_days = 3` (config) are linearly interpolated; longer gaps are flagged `gap=True`, not filled.** Sentinel-5P completes roughly 14 orbits/day (sun-synchronous LEO) and achieves clear-sky revisit of any point roughly every 1–2 days; 3 days covers the realistic worst case of one orbital gap plus one additional cloudy overpass. Beyond 3 days, a gap is almost certainly a sustained weather event or sensor anomaly, not a missing observation — interpolating across it would inject a false smooth trend into a period that should be flagged, which matters most exactly when a real event (e.g. COVID lockdown onset) causes an extended gap. The rejected alternative, 7 days, would interpolate across the kind of week-long cloud event that coincides with the signal the project is built to detect.

**ADR-09: CIAI composite is equal-weighted mean across available ROIs**
On each date, CIAI score = mean of `wind_corrected_anomaly` across all ROIs where `qa_pass_rate >= roi_qa_pass_rate_threshold` (0.6 — see ADR-08). If fewer than `min_rois_for_coverage` (2) ROIs meet the threshold on a given day, that date is flagged `low_coverage=True` and excluded from PMI correlation analysis. Requiring 3 of 4 ROIs was considered and rejected — it would exclude any day with a single cloud-covered ROI, too aggressive given BTH/SX winter cloud cover. Requiring 1 would mean the "composite" is sometimes a single ROI, not a composite. 2 guarantees at least geographic diversity. Equal weighting is the baseline — GDP weighting is a documented future enhancement. **Once real data is available, report the actual `low_coverage=True` fraction across the series** (see [implementation_roadmap.md](implementation_roadmap.md) Phase 2) to confirm the 0.6 threshold isn't excluding an unexpectedly large share of days.

**ADR-10: Baseline is a same-ISO-week median across a 3-year trailing lookback, not a rolling window**
A 365-day rolling median does not control for seasonality — it averages all seasons together, so a January baseline includes summer months and vice versa, conflating true economic deviation with seasonal pattern in `anomaly_score`. The correct algorithm: for each `(date, roi_id)`, take the median of `no2_mean` from the same ISO week number across the trailing `baseline_lookback_years` (config, `= 3`) years.
- **Why 3 years, not 1:** one year is too sensitive to a single anomalous year — with a 1-year lookback, COVID-2020 would directly corrupt every 2021 baseline value.
- **Why 3, not 5:** the project's own acquisition scope (see [implementation_roadmap.md](implementation_roadmap.md) Phase 1) starts 2019-01-01; a 5-year lookback from an early test date would reach before the project's data window exists at all, regardless of instrument history.
- **Why ISO week, not a ±N-day calendar window:** a ±15-day window produces more samples per year but still mixes adjacent seasons. Industrial activity runs on weekly, not daily, schedules — ISO week is the natural unit.
- **Known limitation:** with a 3-year lookback and data starting 2019-01-01, the COVID window (Feb–Mar 2020) — the project's single most important validation event (see [project_overview.md](project_overview.md)) — has only one prior year (2019) of same-ISO-week observations available, not three. `compute_baseline` outputs a `baseline_years_used` count per row; `compute_anomaly` derives `low_confidence_baseline = baseline_years_used < baseline_lookback_years` from it. This must be disclosed in MODEL_CARD.md, not silently absorbed — same treatment as boundary layer height (ADR-04).

**ADR-11: All parquet writes are atomic**
Given ADR-07 already acknowledges Colab sessions can reset mid-pipeline, and acquisition alone can span ~20h across multiple sessions (see [data_pipeline.md](data_pipeline.md)), a crash *during* a parquet write is a realistic failure mode, not a hypothetical one — and a corrupted `no2_daily.parquet` would silently break the idempotency check acquisition resume depends on. Every save function (`save_ciai_daily`, `save_anomaly_daily`, `build_no2_daily`'s save step) writes to a temp file in the same directory, then calls `os.replace()` to the canonical path. A mid-write crash then never leaves a corrupt file at the path other steps read from. Rejected alternative: checksum-and-validate-on-read — treats the symptom rather than preventing the cause, and adds a second code path (recovery logic) that itself needs testing.

**ADR-12: Directional accuracy must beat both a random and a persistence baseline, and clear a binomial significance test**
`min_directional_accuracy = 0.58` in config. At a realistic held-out sample size, a one-sided binomial test against H₀ = 0.5 requires roughly 53–54% to clear p < 0.05 (verified: at n=500, the exact threshold is ≈53.7%) — 58% clears this with real margin even accounting for the test set's actual size varying with acquisition date. **N must be computed dynamically from the actual test-set row count at evaluation time — never hardcoded** (500 above is illustrative, not a literal constant to embed anywhere). "Trading days" is the wrong frame for N: this is daily satellite data with no weekday-only calendar, not market data.
55% (the original bar) is not raised for statistical reasons — it already clears significance — but for narrative ones: "55% directional accuracy" reads as noise to a forecasting-literate interviewer, "58% with p<0.01 against a coin-flip and against a persistence baseline" does not. The 3-point move costs nothing if the signal is real, and the COVID-drop visibility requirement (see [implementation_roadmap.md](implementation_roadmap.md) Phase 2) is itself evidence it is.
Two baselines, not one:
- **Random baseline = 0.5, a named constant `RANDOM_BASELINE_ACCURACY` in `model.py`, not config** — it's the mathematical definition of chance for a binary up/down outcome, not a tunable value, and putting it in YAML would misleadingly imply otherwise.
- **Persistence baseline: predicted direction at time *t* = the actual direction of the most recent realized change (sign at *t−1*), computed by a new `compute_persistence_baseline` function** — the standard "naive" baseline in directional-accuracy literature. The alternative, a "predict no change" baseline, was rejected: "no change" has no sign, so scoring it against a strictly binary ground truth needs an arbitrary tie-breaking rule with no principled answer, which is exactly the kind of undocumented judgment call this review process exists to eliminate.
`model.py` gains `compute_persistence_baseline`, `compare_baselines`, and `compute_binomial_significance` (see [module_specifications.md](module_specifications.md)). MODEL_CARD's Results table is a three-way comparison (model / random / persistence) plus the binomial p-value — see [machine_learning.md](machine_learning.md).

**ADR-13: PMI significance floor is p<0.05, not p<0.10, with an explicit stopping rule and a multiple-comparison disclosure**
The original framing (`p<0.10` minimum, `p<0.05` preferred) implied `p<0.10` was shippable. It isn't: that's "marginally significant" in an academic paper and "doesn't correlate" to a quant interviewer. New framing: `pmi_significance_threshold = 0.05` (minimum), `pmi_preferred_significance = 0.01` (preferred).
- **Stopping rule:** if p ≥ 0.05 after one pass of re-checking wind correction and baseline window, ship with the honest null result documented in MODEL_CARD.md. A documented honest null is better than a cherry-picked lag with p=0.09. Do not keep iterating past one re-check pass chasing significance.
- **Multiple-comparison disclosure:** `compute_cross_correlation` tests 7 lags (−3 to +3 months), and the DoD requires only that *one* clear the bar. At an uncorrected α=0.05 across 7 tests, the real false-positive rate is ≈30% (1−0.95⁷), not 5% — a familiar objection from anyone with a stats background. Rather than force a full Bonferroni correction into the gate (which would need 0.05/7 ≈ 0.007, awkwardly close to but not identical with the existing "preferred" bar), `pmi_preferred_significance = 0.01` is retained as both the preferred bar *and* an implicit multiple-comparison-aware threshold, and `summarize_validation` must additionally report `n_lags_tested` and disclose in MODEL_CARD.md that the reported lag was the best of 7 tested, uncorrected at the minimum-bar level. This turns a known weakness into a stated one instead of a discovered one.
**Max lag stays `pmi_max_lag_months = 3`.** PMI is monthly; CIAI is aggregated to monthly for this comparison. Beyond 3 months the economic interpretation breaks down — there's no physical mechanism by which atmospheric NO₂ 90+ days ago predicts today's manufacturing sentiment. ±1 month was considered and rejected as too narrow to find the optimal lead in what's meant to be a leading-indicator search; ±3 is standard in the econometric alternative-data literature.

**ADR-14: Config is loaded once through a validating `src/config.py`, into frozen dataclasses**
Nearly every function in [module_specifications.md](module_specifications.md) takes a threshold as an explicit parameter with the instruction "no defaults — must be passed explicitly from config" (`compute_baseline`, `build_ciai_score`, `get_holiday_mask`, `build_features` (ADR-30), `train_test_split_temporal`, `compute_cross_correlation`). That rule is what keeps [configuration.md](configuration.md) the single source of truth — but the original spec named no function that actually reads the YAML, which would have left each module free to `yaml.safe_load` its own copy. Nine independent readers is nine places for a key rename to silently diverge, and the "single source of truth" property would hold only in the documentation.

`src/config.py` is the one reader. It exposes `load_model_params()` and `load_rois()`.

- **Frozen dataclasses (`ModelParams`, `ROI`), not raw dicts.** These values are consumed across nine modules and hundreds of lines apart from where they're loaded; a typo'd `roi["min_lat"]` returns a `KeyError` at the point of *use*, deep inside a raster loop, whereas `ROI.min_lat` is a static-analysis error. `frozen=True` because config is read-only after load and a mutation would be an invisible cross-module side effect. List-valued keys (`lag_days`, `rolling_mean_days`) become tuples, since a frozen dataclass holding a list is only shallowly immutable.
- **Unknown keys are a hard error, not ignored.** A silently-ignored extra key is exactly how a renamed threshold ends up doing nothing while appearing configured. The key set in `model_params.yaml` must match `ModelParams`'s fields exactly — this makes `test_config.py` an executable copy of [configuration.md](configuration.md)'s inventory, which fails if the two drift.
- **No `.get(key, default)` anywhere.** A missing key raises. Defaults are precisely what the per-function "no defaults" rule exists to prevent; permitting them at the loader would reintroduce them one layer down.
- **Validation at load, not at use.** Ranges (fractions in (0, 1], positive integers, `YYYY-MM-DD` dates) and ROI geometry (`min_lon < max_lon`, latitudes within ±90, unique `id`) are checked when the file is read. A bad bounding box otherwise surfaces as an empty clip result many stages downstream, presenting as missing data rather than as a config error.
- **Paths resolve from `Path(__file__).parents[1]`, never `Path.cwd()`.** Under ADR-07 the notebooks run in Colab, where the working directory is not the repo root.
- **`yaml.safe_load` only.** Under ADR-07 config can arrive from a mounted Drive; `yaml.load` would make that an arbitrary-code-execution path.

`ROI.as_dict()` returns the `roi: dict` data contract from [configuration.md](configuration.md) verbatim, so the existing `roi: dict` signatures in [module_specifications.md](module_specifications.md) are unchanged by this decision — the dataclass is the loading and validation layer, not a new inter-module contract. Rejected alternative: a module-level singleton (`from config import PARAMS`). It reads more conveniently, but it makes every consuming function's dependency implicit and untestable without monkeypatching the module, which directly contradicts the explicit-parameter-passing rule this ADR exists to serve.

**ADR-15: Acquisition downloads are `.part`-then-rename, rate limit is an explicit parameter, and only token expiry is fatal**
> **Amended by ADR-36.** The idempotency *source of truth* moved from the
> filesystem to `data/processed/acquired_scenes.parquet`. Under batching a
> scene's `.nc` is deleted once it has been reduced to partials, so "already
> present" stopped meaning "already acquired" — it came to mean "acquired very
> recently, and not yet cleaned up". Resume keys on the manifest instead.
> Everything else below stands: downloads are still atomic, still skip work
> already done, and `acquisition.py` still holds no credentials.

Implementing `acquisition.py` surfaced four questions the original spec left open. Each is settled here because each affects correctness of the ~20h resumable bulk download (see [data_pipeline.md](data_pipeline.md)), not just style.

- **A partial `.nc` must never occupy the canonical path.** `download_scene` is idempotent by "does the file already exist" — that is the only thing making acquisition resumable across the Colab session resets ADR-07 acknowledges. If a session dies mid-stream and leaves a truncated `.nc` at the final path, the resume logic skips it *forever*, and `raster.open_nc` fails on it much later with a corrupt-file error that looks nothing like its cause. So downloads stream to `<name>.nc.part` in the destination directory and are promoted with `os.replace()` — the same temp-then-rename discipline ADR-11 mandates for parquet, applied for the same reason. A partial file is additionally rejected before promotion when the server sent a `Content-Length` that disagrees with the bytes written.
- **`cdse_rate_limit_per_hour` is passed as an explicit keyword argument, not read from YAML inside `acquisition.py`.** [module_specifications.md](module_specifications.md) said this value comes from `model_params.yaml` but gave `download_scene` no parameter to receive it — the two options were an implicit `load_model_params()` call inside the function or an added parameter. ADR-14 already rejected implicit config reads at the point of use, so `download_scene` and `bulk_download` take a required keyword-only `rate_limit_per_hour: int`. Keyword-only, so the documented positional signature is unchanged; required, so there is no default (ADR-14's "no `.get(key, default)` anywhere" rule, one layer up). The value paces two things: the minimum gap between successive scene downloads, and the floor on retry backoff.
- **Token expiry aborts the run; a single bad scene does not.** A CDSE bearer token lives ~10 minutes and a bulk download spans hours, so mid-run expiry is the expected case, not an edge case. `bulk_download` must not respond to it by iterating through hundreds of remaining scenes collecting identical 401s. `download_scene` therefore raises `TokenExpiredError` (a `RuntimeError` subclass, so the documented `RuntimeError` contract holds) on 401/403, and `bulk_download` re-raises it immediately. Every other per-scene failure is logged and skipped, because aborting a 20-hour run over one unavailable product would be worse — and a re-run costs nothing, since completed scenes are skipped. `bulk_download` returns only the paths that actually exist and logs a downloaded/skipped/failed summary, so a shortfall is visible in the return value rather than silent. Rejected alternative: making `download_scene` re-authenticate itself, which would require it to hold credentials and would put a second auth path outside `auth.py`. The caller re-authenticates and re-runs; resume makes that cheap.
- **Processing mode is enforced client-side by product name.** The ROI/date query cannot express "not NRTI" reliably across CDSE catalogue revisions, and NRTI is a low-latency, lower-quality tier that ADR-01/ADR-08's quality argument assumes away. Scenes are filtered on the processing-mode marker in the product name after the query returns. Filtering server-side on an undocumented parameter was rejected: if CDSE silently stops honouring it, the filter fails open and NRTI data enters the baseline undetected, whereas a name check cannot fail open. **Superseded in part by ADR-16:** this bullet originally excluded RPRO alongside NRTI. Live verification showed RPRO is the *only* stream available before ~2022-07, so the accepted set is now `{OFFL, RPRO}` and only NRTI is excluded. The client-side name-check mechanism is unchanged.

**ADR-16: CDSE access is OData, products are raw NetCDF-4, and RPRO counts — confirmed by live query 2026-08-07**
ADR-15 was written against assumed API behaviour; every test stubbed HTTP, so nothing had touched the real service. A single authenticated probe (`scripts/verify_live_cdse.py`, one catalogue query plus the first 4 KB of one product) settled five open questions and invalidated three assumptions. Findings are recorded here as fact, with the date they were confirmed, so they stop being implicit. Re-run the script to re-verify; it exits non-zero if any finding no longer holds.

- **The resto/OpenSearch endpoint is gone — HTTP 404, for every collection-name spelling tried (`Sentinel5P`, `SENTINEL-5P`, `Sentinel-5P`, `S5P`) and for the collection-less search path, with and without a bearer token.** `acquisition.query_scenes` was pointed at a dead URL and would have failed on its first real call. The live catalogue is OData: `GET /odata/v1/Products` with an `$filter` expression. Spatial filtering uses `OData.CSC.Intersects(area=geography'SRID=4326;POLYGON(...)')` — a closed WKT ring built from the ROI bounding box, not a `box=` parameter. Pagination is by `@odata.nextLink` (an absolute, fully-formed URL to follow), not a `page` counter; `$count=true` returns the total in `@odata.count`. The catalogue search endpoint answers unauthenticated, but the bearer token is still sent: it costs nothing and the download path requires it.
- **Product identity is top-level, not under a `properties` envelope.** Confirmed field mapping: `Id` (UUID), `Name` (the filename, which already ends in `.nc`), `ContentDate.Start` (ISO-8601 sensing start). There is no `properties` key at all. `_to_scene`'s reads of `properties.title` and `properties.startDate` were wrong on both counts. `scene_path`'s guess was *correct* — `Name` carries the extension, so the "append `.nc` if absent" branch is defensive only, and is kept as such.
- **`$value` on the catalogue host is a trap: it 301-redirects to `download.dataspace.copernicus.eu`, and HTTP clients drop the `Authorization` header across a cross-host redirect, yielding HTTP 401 `DAT-ZIP-604 "Token not found"`.** This was the most dangerous finding. `download_scene` classifies 401 as `TokenExpiredError`, which ADR-15 makes *fatal* to a bulk run — so every scene would have died on its first attempt, reporting a credential problem that did not exist, with a valid token in hand. `CDSE_DOWNLOAD_URL_TEMPLATE` therefore addresses `download.dataspace.copernicus.eu` directly, so no cross-host redirect occurs and the header survives. Rejected alternative: `Session.rebuild_auth` overriding to re-attach credentials across redirects — that re-attaches the bearer token to whatever host the server names, which is a credential-leak primitive, not a fix.
- **Products are served as raw NetCDF-4, not ZIP-wrapped.** `Content-Type: application/octet-stream`, `Content-Disposition: attachment; filename=…​.nc`, and a leading magic signature of `89 48 44 46 0d 0a 1a 0a` — the HDF5 signature, which is what NetCDF-4 is. No unzip step is needed anywhere: `download_scene` writes the response body straight to `<name>.nc`, and `raster.open_nc` opens that path directly. This was the open question blocking `raster.py`, and it resolves in favour of the simpler path.
- **Both OFFL and RPRO are required; the two are disjoint and complementary.** Measured over the BTH box: 2019-01-01…07 → 11 products, all RPRO; 2020-02-01…05 → 8, all RPRO; 2022-07-01…05 → 8, all RPRO; 2022-08-01…05 → 8, all OFFL; 2023-06 and 2025-11 → all OFFL. The changeover sits between 2022-07 and 2022-08, and **no probed date returned both modes**, so accepting both cannot double-count an overpass — which matters because `raster.build_no2_daily` merges same-day scenes by pixel-count-weighted mean and would silently double-weight a duplicated overpass. ADR-15's OFFL-only rule would have returned *zero* scenes for 2019 through mid-2022 — including Feb–Mar 2020, the COVID window that [project_overview.md](project_overview.md) names as the project's single most important validation event, and that the Phase 2 gate in [implementation_roadmap.md](implementation_roadmap.md) requires to be visible. RPRO is in fact the *higher*-quality stream (full reprocessing with a consistent algorithm version), so this widens coverage without weakening ADR-08's quality argument. NRTI remains excluded.
- **Two facts observed and relied upon, but not separately gated:** every product in the probed windows reported `Online: true` (so no offline "product ordering" flow is needed — see the open-risk note in [data_pipeline.md](data_pipeline.md)), and `ContentLength` runs ~450–470 MB per scene, consistent with the ~500 MB/scene figure ADR-03 used to justify ROI clipping over pixel-level analysis.

**ADR-17: Earth Engine is an optional capability, not a required credential**
`auth.load_env` required `GEE_PROJECT` alongside the CDSE and CDS credentials, but nothing in the pipeline calls Earth Engine: acquisition goes through CDSE (ADR-01, ADR-16) and wind through the CDS API (ADR-04). A required credential that no code path consumes is a setup blocker with no payoff — every new contributor must create a Google Cloud project and register it for Earth Engine before Phase 0 will pass, in order to satisfy a check that guards nothing.

`REQUIRED_ENV_VARS` therefore drops to `(CDSE_USERNAME, CDSE_PASSWORD, CDS_API_KEY)`, with `GEE_PROJECT` moved to a documented `OPTIONAL_ENV_VARS` tuple. `.env.example` keeps the key, commented as optional, so the capability stays discoverable.

`get_gee_client` itself is **kept, not deleted.** It is genuinely unreachable today — no module imports it and no notebook calls it after this change — so it is dead code by the strict definition. It is retained anyway because (a) it is eight lines with a test, so it costs nothing to carry, and (b) `earthengine-api` remains a declared dependency, which means deleting the function without also removing the dependency would leave a more confusing state than leaving both. The pairing is the open question, not the function: **either GEE gets a real consumer, or `get_gee_client`, its test, the `earthengine-api` dependency, and the `.env.example` entry should all be removed together.** That call is deferred rather than made silently here.

**ADR-18: TROPOMI L2 is a grouped swath, not a grid — `raster.py` reads it accordingly**
The `raster.py` contract in [module_specifications.md](module_specifications.md) described `clip_to_roi` as "slice dataset to ROI bounding box", which presumes a regular latitude/longitude grid. Inspecting a real product (`S5P_RPRO_L2__NO2____20190102T025958…​.nc`, 466 MB, downloaded 2026-08-07 per ADR-16) shows that presumption is wrong in three independent ways, each of which fails differently — one of them silently. Findings are recorded as fact.

- **All variables live in the `PRODUCT` group; the file root has zero data variables.** `xr.open_dataset(path)` therefore succeeds and returns an *empty* Dataset rather than raising — the worst failure mode available, since it would surface much later as "no NO₂ data" rather than as a read error. `open_nc` opens `group="PRODUCT"` explicitly and validates that both `nitrogendioxide_tropospheric_column` and `qa_value` are present, so an empty or restructured file fails at the read, not in the middle of a 20-hour aggregation.
- **The data is a swath: dimensions are `(time, scanline, ground_pixel)` = (1, 3245, 450), and `latitude`/`longitude` are 2-D *variables* over those dimensions, not coordinate axes.** There is no `lat`/`lon` dimension to slice, so `.sel(lat=slice(...), lon=slice(...))` cannot work at all. `clip_to_roi` builds a boolean mask from the two 2-D coordinate arrays and applies `.where(mask)`, preserving the swath shape. This also means an ROI clip does not reduce the array's footprint in memory — it only NaNs out pixels — which is fine at ~5.8 MB per variable but is the reason `open_nc` reads only the four variables it needs and never touches `averaging_kernel` (34 vertical layers, the bulk of the 466 MB). ADR-03's "never load the full scene" constraint is honoured by variable selection, not by slicing.
- **`qa_value` is stored as `uint8` with `scale_factor = 0.01`, i.e. 0–100 on disk, 0.0–1.0 after decoding.** Comparing raw storage values against `TROPOMI_OFFL_QA_THRESHOLD = 0.75` would pass essentially every pixel, silently disabling the QA filter that ADR-08 exists to enforce. `open_nc` relies on xarray's default `mask_and_scale=True` decoding and then *asserts* the decoded range is within [0, 1]; a future file that arrives undecoded fails loudly rather than quietly admitting cloud-contaminated retrievals into the baseline. `_FillValue` is likewise decoded to NaN for both `qa_value` and the NO₂ column.
- **Scene date comes from the root `time_coverage_start` attribute**, not from the filename and not from the `time` variable (which is an orbit reference epoch, "seconds since 2010-01-01", at scene rather than pixel granularity). A scene is assigned in whole to the UTC date of its coverage start. This is a documented simplification: a scene straddling midnight UTC would be attributed entirely to the earlier date. It does not bite for this project's ROIs — Sentinel-5P's sun-synchronous overpass of China falls near 03:00–05:00 UTC, nowhere near a UTC day boundary (the probed scene runs 03:21→04:19 UTC) — but it would need revisiting if ROIs were ever added at longitudes where the overpass approaches 00:00 UTC.
- **Units are confirmed as `mol m-2`**, matching the `no2_mean` schema in [data_pipeline.md](data_pipeline.md); no unit conversion is applied. The product also carries `multiplication_factor_to_convert_to_molecules_percm2`, which is deliberately *not* used — changing units would silently invalidate the schema.
- **A scene that does not intersect an ROI yields zero in-ROI pixels, and must produce no row at all.** With 4 ROIs and one swath per overpass, most (scene, ROI) pairs do not overlap: the probed scene had 699 in-ROI pixels out of 1,460,250. Emitting a zero-pixel row would inject `no2_mean = NaN` rows that are indistinguishable from real observations of nothing, and would corrupt the pixel-count-weighted merge. `extract_roi_mean` returns a row with `no2_pixel_count = 0`, and `build_no2_daily` drops those rows before aggregating, so an unobserved ROI-day becomes a genuine gap under ADR-19 rather than a fake observation.
- **Merging same-day scenes needs a pixel total the published schema does not carry.** `qa_pass_rate` is (pixels passing QA) / (pixels inside the ROI), so combining two scenes' pass rates requires each scene's in-ROI total, not just its passing count. `extract_roi_mean` therefore also returns `roi_pixel_total`, an intermediate-only column: `build_no2_daily` uses it to compute the merged pass rate and **drops it before saving**, leaving the `no2_daily.parquet` schema in [data_pipeline.md](data_pipeline.md) unchanged. Reconstructing the total as `no2_pixel_count / qa_pass_rate` was rejected — it divides by zero exactly when a scene contributes no passing pixels, which is the common case.

**ADR-19: Gap flagging and interpolation belong to `raster.py`, and `gap` marks any unobserved row**
`max_gap_interpolation_days = 3` has been in `config/model_params.yaml` and `gap` has been in the `no2_daily.parquet` schema since the original spec, but no function in [module_specifications.md](module_specifications.md) consumed either — the policy in ADR-08 had no implementation anywhere. That orphan is closed here.

- **Owner: a new `raster.flag_and_interpolate_gaps(df, max_gap_interpolation_days)`, called by `build_no2_daily`.** It belongs in `raster.py` rather than `signal.py` because it operates on the `no2_daily` table, and Phase 1's Definition of Done ("no silent NaN rows — gaps flagged explicitly") is what it satisfies; `signal.py` must be able to assume a gap-flagged, continuously-indexed input. The threshold is a **required keyword-only argument**, not read from YAML inside the function — the same resolution ADR-15 applied to `cdse_rate_limit_per_hour`, for the same ADR-14 reason. `build_no2_daily` likewise gains a required keyword-only `max_gap_interpolation_days` to pass through.
- **The date index is completed per ROI over `[min observed date, max observed date]` for that ROI** — not over the configured acquisition window. Manufacturing rows outside the range actually observed would assert coverage the download never had.
- **`gap = True` on every row that was not directly observed**, whether it was linearly interpolated or left as NaN. ADR-08's wording ("gaps of ≤3 days are linearly interpolated; longer gaps are flagged `gap=True`") admits a reading in which interpolated rows are *not* flagged. That reading is rejected: it would make a synthesised value indistinguishable from a measured one in the saved artifact, which is precisely the "silent NaN rows" failure the Phase 1 gate forbids, one step removed. Under the chosen semantics, `gap` answers "was this observed?" and `no2_mean.isna()` separately answers "was it fillable?" — two independent facts, each recoverable.
- **Synthesised rows carry `no2_pixel_count = 0` and `qa_pass_rate = NaN`.** This has a real downstream consequence that is being flagged rather than absorbed: `signal.build_ciai_score` admits an ROI-day only when `qa_pass_rate >= roi_qa_pass_rate_threshold` (ADR-09), and `NaN >= 0.6` is `False`, so **interpolated days are excluded from the CIAI composite**. Interpolation therefore serves `model.build_features` — which needs an unbroken daily index for its lags and rolling means (ADR-12 context) — and not the composite. That is defensible (an interpolated day carries no observation, so it should not vote in a coverage-thresholded composite), but it is a consequence of two independently-reasonable decisions meeting, not something either ADR-08 or ADR-09 anticipated. **Resolved in ADR-20**, which promotes this from emergent behaviour to a stated rule and closes a related leak this note missed.

**ADR-20: Interpolated rows are feature-engineering inputs only, never composite inputs — and never baseline inputs**
ADR-19 left the exclusion of interpolated rows from the CIAI composite as *emergent* behaviour: it happens because `qa_pass_rate = NaN` and `NaN >= 0.6` evaluates `False`, not because anything says it should. Behaviour that holds only by accident of IEEE-754 comparison semantics is behaviour that a later refactor — a `fillna(0)`, a `dropna()`, a switch to a nullable dtype — can silently invert. This ADR makes it a rule, and resolves the conflict between ADR-08 (interpolate short gaps) and ADR-09 (admit ROI-days above a pass-rate threshold) that neither anticipated.

**The decision.** An interpolated row is a *reconstruction*, not a measurement. It is admitted to exactly one consumer and excluded from the other two:

- **Excluded from the CIAI composite, by construction.** `signal.build_ciai_score` admits an ROI-day only when `qa_pass_rate >= roi_qa_pass_rate_threshold`; interpolated rows carry `qa_pass_rate = NaN`, which fails that comparison. This is now a required property, not a coincidence: **`build_ciai_score` must not coerce, fill, or drop NaN pass rates in a way that would admit them, and its tests must assert the exclusion directly.** The reasoning is the one that drove ADR-19's `gap` semantics one level up: a synthesised value that is indistinguishable from a measured one is a silent-NaN failure one step removed, and the composite is the project's headline number. A day whose value is partly invented should not be presented as an observation of industrial activity. Exclusion is the safer default — it costs coverage, which is measurable and reportable, rather than costing correctness, which is not.
- **Excluded from the baseline.** *This is the leak ADR-19 missed.* The exclusion above happens at `build_ciai_score`, which is the **last** stage of the chain. Interpolated `no2_mean` values flow through `signal.compute_baseline` long before they reach it — and `compute_baseline` takes a same-ISO-week median across three trailing years (ADR-10). Synthesised values entering that median would set the baseline for **other days, including fully observed ones**, so a reconstruction would silently influence the anomaly score of real measurements in adjacent years. The last-stage gate does nothing to prevent this. Therefore: **`compute_baseline` must exclude `gap = True` rows from the median.** `baseline_years_used` counts years with at least one *observed* same-week value, so ADR-10's `low_confidence_baseline` flag keeps its meaning rather than being inflated by reconstructions.
- **Admitted to feature engineering.** `model.build_features` needs an unbroken daily index for its lags and rolling means (ADR-12 context); that is the entire reason ADR-08 interpolates at all. A short interpolated gap there degrades a feature slightly and predictably. This is the one place the reconstruction earns its keep.

**Consistency with `low_coverage` — checked, and consistent.** ADR-09 defines `low_coverage = True` when fewer than `min_rois_for_coverage` (2) ROIs clear the pass-rate threshold on a date. An interpolated ROI-day fails that threshold and so does not count toward the two, which is the same treatment a cloud-obscured ROI-day gets. That is coherent: both mean "this ROI was not usefully observed today," and `low_coverage` already means "too few ROIs were usefully observed." No day can be simultaneously counted and not counted — the two flags live at different granularities and compose cleanly (`gap` is per `(date, roi_id)`, `low_coverage` is per `date`).

**But the two reported fractions are not independent, and Phase 2 must report them jointly.** [implementation_roadmap.md](implementation_roadmap.md) Phase 2 requires reporting the realised `low_coverage=True` fraction, and ADR-09 frames that as a check on whether the `0.6` threshold is too aggressive. Under this ADR, a high `gap` fraction *mechanically* inflates the `low_coverage` fraction, because interpolated ROI-days can never clear the threshold no matter what it is set to. Reporting `low_coverage` alone would therefore misattribute an acquisition-coverage problem to a threshold-tuning problem, and could prompt someone to lower `0.6` in response to missing data that no threshold can recover. **Phase 2 must report the `gap=True` fraction (Phase 1) alongside the `low_coverage=True` fraction, and attribute low-coverage dates between "observed but below threshold" and "not observed at all" before drawing any conclusion about the threshold.**

**ADR-21: WGS84 is validated by range and units, not by a CRS variable — the risk register overstated the control**
[data_pipeline.md](data_pipeline.md)'s Known Failure Modes table claimed "All geometries in WGS84 (EPSG:4326) — validate on `open_nc()`", but no such validation existed. Inspecting a real product (ADR-18) shows why the claim could not have been implemented as written: **a TROPOMI L2 file carries no CRS variable, no `grid_mapping` attribute, and no EPSG code to check against.** There is nothing to compare a declared projection to, because no projection is declared. The row described a control that cannot exist for this data source.

Rather than delete the claim or leave the mismatch, the control is narrowed to what is actually checkable, and the documentation is corrected to match. `open_nc` now validates the two properties that *are* observable and that would actually catch a non-WGS84-degrees coordinate array:

- **Value ranges:** latitude within ±90 and longitude within ±180. Projected coordinates — UTM metres, Web Mercator metres, anything in a planar CRS — are numerically enormous and fail this immediately. This is a proxy for "these are degrees", not a proof of datum.
- **Units attributes, when present:** `degrees_north` / `degrees_east`, the CF-convention values the real product carries. Checked only if the attribute exists, so the check cannot become a spurious failure on a file that omits it.

What this explicitly does **not** verify is the *datum*. Degrees on WGS84 and degrees on some other geodetic datum are numerically indistinguishable at this resolution, and no attribute in the file distinguishes them. **That WGS84 is the datum remains an assumption about the data source — documented as such — not a runtime check.** It is a safe assumption (ESA publishes the L2 products in WGS84) but it is an assumption, and the risk register now says so rather than implying a control that would catch a violation. Recorded here so the narrowing is traceable as a deliberate scope clarification rather than an oversight or silent scope creep.

**ADR-22: Python 3.12 is the environment, pinned by a lockfile and enforced in CI**
> **Amended by ADR-43.** The lock is now resolved as of the `exclude-newer`
> date in `pyproject.toml`'s `[tool.uv]`, and uv itself is pinned exactly and
> run as `python -m uv`. The regeneration command below is otherwise unchanged;
> the current form is in CI's error message and
> [project_overview.md](project_overview.md). Everything else below stands.
Development had been running on Python 3.9.6 while `pyproject.toml` declared `requires-python = ">=3.11"`. A fresh install from the declared dependencies failed outright on 3.9 (`ERROR: Package 'ciai' requires a different Python: 3.9.6 not in '>=3.11'`), which means the working `.venv` had never been built from `pyproject.toml` at all — it had been hand-populated package by package. That is how `pyarrow` came to be declared but not installed, and why the parquet tests only passed after a manual `pip install`.

**The decision: upgrade the environment to 3.12, not relax the requirement.** The declared floor was already correct; the environment was wrong. Relaxing to `>=3.9` was the alternative and is rejected because it would contradict [ADR-07](#adr-07-google-colab-as-primary-runtime), which makes Google Colab the primary runtime — Colab ships 3.12, so a 3.9 floor would mean the tested environment and the production environment diverge by three minor versions on the one platform the project is actually meant to run on. Pinning the spec down to the weakest interpreter that happened to be installed on one laptop is not a project commitment anyone would make deliberately.

The audit that preceded this found **no 3.10+/3.11+-only syntax or stdlib usage anywhere in `src/`, `tests/`, or `scripts/`** — no `match`, no `except*`, no runtime `X | Y` unions outside annotations, no `tomllib`, `datetime.UTC`, `StrEnum`, `Self`, `zip(strict=)`, or `dataclass(slots=)`. The code ran on 3.9 only because every module carries `from __future__ import annotations`, which defers annotation evaluation but backports nothing. So this upgrade is not fixing a latent crash; it is closing the gap between what is declared, what is tested, and what will actually run.

**What it costs, stated plainly so it is traceable later.** Resolving dependencies on 3.12 instead of 3.9 moves several libraries across major or near-major versions. These are now the tested baseline going into Phase 2:

| Package | was (3.9.6) | now (3.12.13) |
|---|---|---|
| pandas | 2.3.3 | **3.0.5** |
| xgboost | 2.1.4 | **3.4.0** |
| scipy | 1.13.1 | 1.18.0 |
| xarray | 2024.7.0 | 2026.7.0 |
| scikit-learn | 1.6.1 | 1.9.0 |
| numpy | 2.0.2 | 2.4.6 |
| pyarrow | 21.0.0 | 25.0.0 |

The pandas 2 → 3 step is the one to watch. Phase 1 used pandas lightly — `groupby`, `reindex`, `interpolate`, `to_parquet` — and the full suite passes on 3.0.5 with zero warnings. **Phases 2 through 5 lean much harder on pandas, xgboost, and scipy** (rolling windows and lag features in `model.build_features`, `binomtest` in `compute_binomial_significance`, the whole XGBoost training path). If something in Phase 2+ breaks in a way that looks like an API change rather than a logic error, this table is where to start: the baseline moved here, on this date, for this reason. xgboost 2 → 3 carries the same caveat for Phase 3.

**Reproducibility follow-through.** The upgrade is only durable if the environment can be rebuilt identically, so three things land with it:
- **An explicit `[build-system]`.** `pyproject.toml` declared none, so pip silently used a legacy setuptools fallback. An install that depends on a fallback is not a reproducible install.
- **A committed lockfile, `requirements.lock`.** The project had committed to no dependency manager — no poetry, uv, pdm, or pip-tools — so one had to be chosen rather than assumed. **uv** is adopted, because it *compiles* the lock from `pyproject.toml` rather than from whatever happens to be installed, which keeps `pyproject.toml` the single source of truth and makes drift mechanically detectable. Hand-freezing a `requirements.txt` from `pip freeze` was rejected for exactly the reason this ADR exists: it records the state of one machine, which is the failure being corrected, not a fix for it. pip-tools was tried first and abandoned: version 7.6.0, the current release, imports `pip._internal.utils.compat.stdlib_pkgs`, which no longer exists in pip 26 — the tool is broken against modern pip with no upgrade available. uv has no such coupling to pip internals.

  The lock is compiled `--universal`, so one file serves both arm64 macOS development and Linux CI, with platform markers where the resolutions genuinely differ (`nvidia-nccl-cu13` is Linux-only via xgboost). Regenerate with:

  ```
  rm requirements.lock && uv pip compile pyproject.toml --extra dev \
    --python-version 3.12 --universal --no-header --output-file requirements.lock
  ```

  Both flags matter. **`rm` first**: uv treats an existing output file as pin *preferences*, so recompiling in place silently carries a bad resolution forward — which it did once during this work, producing a lock that could not be installed. **`--no-header`**: uv writes the invoking command line, including the output path, into the header, so a lock and a verification copy compiled to different paths always differ there — which would make CI's drift gate either permanently red or, if papered over by ignoring comments, blind to a dependency that changes only a `# via` provenance line.
- **CI on 3.12 specifically**, pinned to that version rather than `3.x`, installing from the lockfile, running the suite and the Black check, and failing loudly if the lockfile and `pyproject.toml` have diverged. The hand-populated-venv problem was invisible for as long as it was because nothing ever checked; the drift gate is what makes it impossible to recur silently.

**One real constraint the lock process surfaced: `numpy<2.5`.** `shap` depends on `numba`, and `numba` requires `numpy<2.5`. Left unbounded, a resolver picks numpy 2.5.x, finds numba incompatible, and walks numba back to 0.53.1 — a 2021 release whose `llvmlite` requires Python <3.10, i.e. a lockfile that cannot be installed on 3.12 at all. The bound is therefore declared explicitly in `pyproject.toml` with that rationale attached, rather than left for the next person to rediscover from an incomprehensible resolution failure. It is not our preference; it is `numba`'s requirement made visible.

**Known limitation: Intel macOS is not supportable on 3.12.** `shap` constrains `llvmlite<0.46` specifically on `darwin` + `x86_64`, and no `llvmlite` below 0.46 publishes Python 3.12 wheels. The universal lock carries that branch with its marker, but it resolves to the uninstallable 2021 numba/llvmlite pair. This affects neither the development machine (arm64 macOS) nor CI (Linux), so it is documented rather than worked around — but an Intel Mac contributor will hit an uninstallable lock, and the cause is upstream in `shap`, not fixable here.

**What this forecloses.** Contributors on 3.9/3.10 can no longer install the project — deliberately. Anyone adding a dependency must regenerate the lockfile or CI fails. Intel macOS is out of support until `shap` relaxes its `llvmlite` pin. And the project is now committed to keeping up with a 3.12+ dependency set; there is no supported path back to the older pandas/xgboost line without revisiting this ADR.

**ADR-23: Baseline windows exclude the current year, undefined-baseline anomalies are NaN, and coverage is reported as two fractions**
Implementing `signal.py` surfaced four questions the spec left open. Each changes a number in `ciai_daily.parquet`, so none is a style call.

- **The trailing baseline window excludes the observation's own year.** ADR-10 says the baseline is "the median of `no2_mean` from the same ISO week number across the trailing `baseline_lookback_years` years", which does not say whether the current year counts. It must not. For a date in year *Y*, the window is *Y−1 … Y−lookback_years*. Including *Y* would put the observation being scored — or its same-week siblings — inside its own baseline, shrinking every anomaly toward zero and damping the COVID drop that Phase 2 exists to make visible. The effect is worst exactly where the signal is largest, because a large deviation would drag its own reference. This also keeps the baseline strictly historical, which is what makes CIAI usable as a nowcast rather than a hindsight statistic.
- **`compute_anomaly` takes `lookback_years` explicitly.** The spec has it deriving `low_confidence_baseline = baseline_years_used < lookback_years` while its signature is `(no2_df, baseline_df)` — it was never given the value it needs to compare against. Resolved with a required keyword-only `lookback_years: int`, the same fix ADR-15 applied to `cdse_rate_limit_per_hour` and for the same ADR-14 reason: the alternative is an implicit `load_model_params()` call at the point of use, or smuggling the number through a redundant column. The documented positional signature is unchanged.
- **A non-positive baseline yields `anomaly_score = NaN`, not an arithmetic artefact.** The anomaly is relative, `(observed − baseline) / baseline`, so a baseline of zero divides by zero and a *negative* baseline flips the sign of the result — a drop in activity would read as a rise. Negative values are not hypothetical here: TROPOMI tropospheric NO₂ retrievals legitimately go slightly negative over clean regions, because the retrieval is a difference of larger quantities with its own noise floor. Any `(date, roi_id)` whose baseline is `<= 0` or missing therefore gets `anomaly_score = NaN` rather than a number whose sign cannot be trusted. Clipping the baseline to a small positive floor was rejected: it manufactures enormous anomalies from near-zero denominators, which is a worse failure than an honest gap because it looks like signal.
- **Coverage is reported as two separate fractions, by a function that owns the obligation.** ADR-20 requires Phase 2 to report the `gap=True` fraction alongside the `low_coverage=True` fraction, and to attribute low-coverage dates between "observed but below threshold" and "not observed at all" — otherwise an acquisition shortfall is misread as the `0.6` threshold being too strict. Nothing in the spec owned that reporting, which is how it would have quietly become a number someone eyeballed once in a notebook. `signal.summarize_coverage(anomaly_df, ciai_df) -> dict` returns `gap_fraction`, `low_coverage_fraction`, and the attribution split (`low_coverage_dates_all_unobserved` — renamed from `..._all_interpolated` by ADR-37 — vs `low_coverage_dates_below_threshold`) as **distinct keys**. They are deliberately never combined into a single "coverage" number, because the two describe different failures with different remedies: one is fixed by downloading more scenes, the other by revisiting a threshold.

Two consequences worth stating rather than leaving implicit. `build_ciai_score` requires a `wind_corrected_anomaly` column, which `correction.apply_wind_correction` produces — so the Phase 2 chain cannot run end to end until `correction.py` exists, and `build_ciai_score` raises a named error rather than silently falling back to the uncorrected `anomaly_score` (ADR-04 makes wind correction non-negotiable; a silent fallback would quietly ship the confounded index the ADR exists to prevent). Likewise `save_anomaly_daily` validates a `holiday_flag` column that `calendar_utils.get_holiday_mask` supplies, so it too gates on a module not yet written. Both are contract checks, not stubs.

**ADR-24: Wind correction removes the wind slope only, from overpass-window scalar wind, above a minimum-observation bar**
ADR-04 settled *that* the correction happens and *what* it regresses (the anomaly, never raw NO₂). It left four things unstated that each change the output number. `build_ciai_score`'s hard failure when `wind_corrected_anomaly` is absent is unchanged by this ADR and must stay: the dependency is now satisfiable, which is not the same as the requirement being relaxed.

- **The corrected value keeps the intercept: `wind_corrected_anomaly = anomaly_score − slope × (wind_speed − mean_wind_speed)`.** ADR-04 says "residuals become `wind_corrected_anomaly`", and taken literally that means OLS residuals — which are demeaned by construction, forcing every ROI's mean corrected anomaly to exactly zero. That would discard the ROI's systematic deviation from its own historical baseline, which is real economic signal, not wind. Under a secular decline in Chinese NO₂ the mean anomaly is genuinely negative, and literal residuals would erase precisely that. Removing only the wind-slope term subtracts the wind-driven component and nothing else, which is what "correcting for wind" means. This is a refinement of ADR-04's wording, not a reversal of its intent: the regression, its predictor, and its per-ROI scope are all unchanged.
- **Wind is the scalar mean over the satellite overpass window, not a 24-hour vector mean.** Two separate choices, both consequential. *Scalar, not vector*: averaging the u/v components first and then taking the magnitude lets opposing directions cancel, reporting near-calm for a day that was windy in both directions — the opposite of the dispersion the correction exists to capture. Speed is computed per hour as `sqrt(u² + v²)` and then averaged. *Overpass window, not all day*: NO₂ has an atmospheric lifetime of hours (ADR-02), so the column measured at overpass reflects transport over the preceding few hours, not the following night. ADR-18 confirmed the Sentinel-5P overpass of China at ~03:00–05:00 UTC, so ERA5 hours 02:00–06:00 UTC are used. A 24-hour mean would dilute the causally relevant wind with 20 hours that cannot have influenced the measurement.
- **An ROI needs `min_wind_correction_observations` (30) paired points before its fit is trusted.** A one-predictor OLS on a handful of points produces a slope driven by noise, and applying it would inject wind-shaped artefacts into the anomaly rather than removing them. Below the bar the ROI's `wind_corrected_anomaly` is set equal to its `anomaly_score` — uncorrected but present, and logged. Dropping those ROI-days instead was rejected: it would silently shrink coverage, and `build_ciai_score` already has a coverage gate (ADR-09) that this would confound. 30 is the conventional floor for a stable simple-regression slope; it is a project judgment call, so it lives in `config/model_params.yaml` per the magic-number policy. The same fallback covers a degenerate fit — zero variance in wind speed, or fewer than two distinct values — where the slope is undefined rather than merely unstable.
- **Rows with an undefined anomaly or missing wind are excluded from the fit and emit NaN.** ADR-23 already produces `anomaly_score = NaN` wherever the baseline is unusable; those rows carry no information about the wind relationship and must not be imputed into it. Note the correction never divides by wind speed, so near-calm days are not a numerical hazard here — that hazard belongs to the rejected alternative of *normalising* NO₂ by wind speed, which blows up as speed approaches zero and which this OLS formulation avoids entirely.

**ADR-25: Golden Week is a period, not a day — the holiday mask anchors differ by holiday**
[module_specifications.md](module_specifications.md) described `get_holiday_mask` as flagging dates "within the relevant window (symmetric, ±N days) of LNY, Golden Week (Oct 1), or May Day (May 1)" — three single-day anchors. ADR-05 writes out the intended date ranges explicitly, and for Golden Week the two do not agree: **±4 days around Oct 1 is Sep 27–Oct 5, but ADR-05 states Sep 27–Oct 11.** Only one reading produces ADR-05's stated range, and it is the one that is also substantively right.

Golden Week is a *seven-day statutory holiday*, Oct 1–7. The window is ±`golden_week_window_days` around that **period**, giving Sep 27 → Oct 11, exactly as ADR-05 says. The single-day reading would stop masking on Oct 5 and leave Oct 6–7 — days on which the factories are demonstrably shut — flagged as normal operation, feeding a calendar artefact into the model as though it were economic signal. That is the precise failure ADR-05 exists to prevent.

The other two anchors stay as single days, because that is what their stated ranges require and what their rationale describes: **LNY is ±`lny_window_days` around the lunar new year's first day** (ADR-05 reasons about the shutdown starting 7–10 days *before the holiday* and recovery taking 5–7 days after — an asymmetric real pattern approximated symmetrically around one anchor), and **May Day is ±`may_day_window_days` around May 1**, giving Apr 28–May 4 as stated. May Day's statutory period has been five days (May 1–5) since 2019, so the window deliberately does not cover the whole holiday; ADR-05 says as much, reasoning that supply chains do not stop the way they do for Golden Week. That asymmetry between the three is intentional and is now stated rather than left to be inferred from arithmetic that did not check out.

So the mask does not have one uniform rule. `get_holiday_mask` anchors LNY and May Day on a single date and Golden Week on a date range, and `module_specifications.md` is corrected to say so. Making all three uniform was rejected in both directions: uniform single-day under-masks Golden Week, and uniform period-based would require inventing statutory period definitions for LNY (which drifts) and May Day (whose window ADR-05 deliberately narrowed).

**`holiday_flag` annotates; it does not exclude.** Worth stating because the three consumers treat it differently and none of them drops the row. `signal.save_anomaly_daily` persists it as a column, and `model.build_features` consumes it as a model feature (ADR-05: masking is "explicit, not learned" — the flag is handed to the model so the holiday effect is attributed to the calendar instead of being absorbed into unrelated features). No stage filters on it, and nothing in this ADR adds such a filter. `lunardate` is the sole source of truth for LNY dates, per ADR-05's prohibition on hardcoding them; Oct 1 and May 1 are fixed Gregorian dates needing no library.

**ADR-26: `gap` and "unobserved" are different things — coverage attribution keys on `qa_pass_rate`, not `gap`**
Found by running the real pipeline over 12 downloaded scenes, not by reading the code. Three ROI-days came back with `gap = True` *and* `qa_pass_rate = 0.0`: PRD on 2022-02-01 and 2022-02-02, YRD on 2022-02-02. Those ROIs **were** observed — a swath crossed them — but every pixel failed the QA threshold, so `no2_mean` is NaN and `flag_and_interpolate_gaps` marks the row as a gap. Both facts are correct; the problem is that one column was being asked to answer two different questions.

**The two signals mean different things and both are needed.**
- **`gap = True`** means *this row carries no usable measurement*. It covers a row nobody looked at and a row that was looked at through thick cloud, because for the purpose it serves — ADR-20's rule that reconstructions must not set the baseline — those two are identical. A fully-clouded day contributes nothing to a median either way. `compute_baseline` keys on `gap`, and that stays right.
- **`qa_pass_rate` is NaN** means *no observation reached this ROI-day at all*. `extract_roi_mean` returns a NaN pass rate only when the ROI had zero in-ROI pixels (ADR-18), and synthesised rows inherit NaN. A fully-clouded day has a real, measured pass rate of `0.0` — it is data, not absence.

**`summarize_coverage` was keying its attribution on `gap`, which is wrong**, and wrong in exactly the direction ADR-20 exists to prevent. It classified a fully-clouded date as "all interpolated", i.e. as an acquisition shortfall to be fixed by downloading more scenes. It is not: the scene was downloaded and the satellite looked. It is an *observed, below-threshold* date, whose cause is weather. Lowering `roi_qa_pass_rate_threshold` would not rescue a 0% pass rate either, so the row belongs in neither remedy bucket cleanly — but calling it missing data is the more misleading of the two, because it implies a fix that would change nothing. Attribution therefore keys on `qa_pass_rate.isna()`.

The measured discrepancy on the 12-scene sample is small (gap fraction 0.9934 by `gap`, 0.9927 by pass rate — 3 rows of 4404) precisely because so few scenes were downloaded that almost everything is genuinely unobserved. **On a full acquisition the gap closes and this term grows**: ADR-08 already notes YRD and PRD are cloudy enough that matching the pixel-level QA bar "would exclude entire ROIs on most cloudy days", so observed-but-clouded ROI-days are expected to be common, not rare. The bug would have quietly inflated the "download more scenes" bucket for the life of the project.

Rejected alternative: splitting `gap` into two boolean columns in `no2_daily.parquet`. It would make the distinction explicit at the cost of a schema change to a Phase 1 artifact, to encode something the schema already carries — `qa_pass_rate` NaN versus `0.0` is exactly the distinction, and it is already persisted. The fix is to read the column that already answers the question.

**ADR-27: `bulk_download` accepts a token provider — ADR-15's "re-run it yourself" does not survive an unattended run**
Found by the staged pilot, not by review. The run aborted at **scene 20 of 81** with `TokenExpiredError`, which is precisely what ADR-15 specifies: a CDSE bearer token lives ~10 minutes, and `bulk_download` treats a 401 as fatal rather than collecting one identical failure per remaining scene. **The code did exactly the right thing.** The decision behind it is what does not hold.

ADR-15 rejected self-re-authentication on the grounds that it "would require [`download_scene`] to hold credentials and would put a second auth path outside `auth.py`", concluding: "The caller re-authenticates and re-runs; resume makes that cheap." Resume *is* cheap — the 19 completed scenes were skipped instantly on the next attempt, exactly as designed. But cheap-per-resume is the wrong metric for an unattended run. Measured against the real rate limit (`cdse_rate_limit_per_hour = 100`, so 36 s of pacing between scenes), a token covers **~17 scenes**. The observed abort at scene 20 matches. Extrapolated:

| Run size | Re-authentication cycles required |
|---|---|
| 81 scenes (this pilot) | ~5 |
| 200 scenes | ~12 |
| 250 scenes | ~15 |

The full Phase 1 acquisition is a ~20-hour, 200+-scene job that [data_pipeline.md](data_pipeline.md) expects to span multiple sessions. Requiring a human to notice an abort and re-run it a dozen-plus times across an overnight run is not an operational inconvenience; it means the job cannot be started and left, which is the only way a 20-hour job gets run at all.

**The decision: `bulk_download` gains an optional keyword-only `token_provider: Callable[[], str] | None`.** When supplied, a `TokenExpiredError` causes it to call the provider for a fresh token and retry the *same* scene, up to a bounded number of consecutive re-authentications; when omitted, behaviour is exactly as before and the error still propagates. This resolves ADR-15's objection rather than overriding it: **`acquisition.py` still holds no credentials and contains no second auth path.** The caller builds a closure over `auth.get_cdse_token`, so the credential handling stays in `auth.py` where ADR-17 and ADR-15 put it, and `acquisition.py` only knows that *something* can hand it a string. The retry is bounded because an endlessly re-authenticating loop against genuinely bad credentials is a worse failure than a clean abort — a provider that returns a token CDSE immediately rejects is a credential problem, not an expiry problem, and must still surface.

`download_scene` is deliberately left alone. Retrying at the `bulk_download` level keeps the single-scene function a pure, testable unit with no auth awareness, and the expiry is a *run-level* concern — it is the loop that outlives the token, not any individual download.

Rejected alternatives: refreshing on a timer inside `download_scene` (guesses the token lifetime, and CDSE has never promised it); and pre-emptively re-authenticating every N scenes (same guess, plus it burns tokens the run does not need). Reacting to the actual 401 needs no assumption about lifetime at all.

**ADR-28: Thin-baseline anomalies are disclosed, not filtered — the composite must not silently launder them**
Found by scrutinising the staged pilot's real output. Every function involved does exactly what its own ADR says; the defect is in what none of them says about each other.

Measured over the pilot's 148 scored ROI-days:

| `baseline_years_used` | rows | median \|anomaly\| | max \|anomaly\| |
|---|---|---|---|
| 1 | 116 | 0.50 | **5.68** |
| 2 | 11 | 0.29 | 0.80 |
| 3 | 21 | 0.56 | 0.81 |

**All 24 rows with \|anomaly\| > 1.0 sit on a single prior year.** None of the two- or three-year rows exceeds 0.81. The mechanism is arithmetic, not mysterious: the anomaly is a ratio, a one-year baseline is a single observation rather than a median over several, and a small denominator inflates the quotient without limit. One pilot row reaches **+568%** off a baseline of 4e-5 mol/m².

ADR-23 already guards a baseline that is zero or negative (`anomaly_score = NaN`) and explicitly rejected clipping small positive baselines, because clipping "manufactures enormous anomalies from near-zero denominators". That reasoning stands. What it did not anticipate is that a *legitimately computed* small baseline produces the same enormous anomaly with no guard at all — and that `signal.build_ciai_score` filters only on `qa_pass_rate` (ADR-09), never on `low_confidence_baseline`. So a 568% anomaly resting on one prior year enters the headline composite **at exactly the same weight as a well-supported one**, and the only trace is a footnote ADR-10 asks MODEL_CARD.md to carry.

**The decision: disclose, do not filter.** Filtering `low_confidence_baseline` rows out of the composite was considered and firmly rejected, because it would be self-defeating in the most important way available: ADR-10 already records that the COVID window of Feb–Mar 2020 — [project_overview.md](project_overview.md)'s single most important validation event, and a Phase 2 gate item — has only **one** prior year of same-ISO-week data. Filtering thin baselines would therefore delete precisely the period the index exists to demonstrate. Winsorising or capping was rejected for the reason ADR-23 gives: it substitutes a fabricated number for an honest, if fragile, one.

Instead `signal.summarize_coverage` reports `low_confidence_fraction` and `extreme_anomaly_count` as **additional distinct keys**, following the rule ADR-20 set for the gap and low-coverage fractions: related quantities that describe different failures are reported side by side and never collapsed into one figure. A CIAI value should never be read without knowing what share of it rests on a single prior year. This is not a fix for the fragility — the fragility is inherent to a ratio against a short history and is resolved only by acquiring more years — it is a guarantee that the fragility is visible rather than inferred.

**This is not a pilot artefact and will not disappear at full scale.** The pilot's ratio is inflated by its thinned prior year, but ADR-10's known limitation means the COVID window carries `baseline_years_used = 1` in the *full* dataset too, no matter how complete the acquisition. The full run will concentrate thin baselines exactly where the index is most scrutinised. Phase 2 must report this fraction alongside the COVID-drop check, not after it.

**ADR-29: `wind_speed_ms` joins the persisted anomaly schema — the wind feature had no source on disk**
`model.build_features` is specified to produce a `wind_speed` feature, and [machine_learning.md](machine_learning.md) and the MODEL_CARD template both name it. But `wind_speed_ms` existed only *in memory*, inside `correction.apply_wind_correction`'s return value: `signal.ANOMALY_DAILY_COLUMNS` did not list it, so `save_anomaly_daily` projected it away on the path to disk. Every function did exactly what its own spec said; the column simply had no persisted source anywhere in the pipeline, and Phase 3 would have discovered this only when it tried to read one.

**The decision: `wind_speed_ms` is part of `anomaly_daily.parquet`.** It is added to `ANOMALY_DAILY_COLUMNS` and to the documented schema in [data_pipeline.md](data_pipeline.md). This is additive and costs nothing: the column is already present in the frame at save time, so no value is recomputed and no upstream stage changes.

Rejected alternative: dropping `wind_speed` from the feature set. Wind is the single confounder the project spends an entire module correcting for (ADR-04, ADR-24) — NO₂ disperses under wind, so a windy day looks like a quiet factory. Handing the model no view of the variable whose effect the pipeline works hardest to remove is a silent capability reduction, and it would have contradicted two documents that promise the feature.

**Consequence for data already on disk.** The `anomaly_daily.parquet` written before this decision carries the old seven-column schema and will fail `save_anomaly_daily`'s successor on read-modify-write. It is **not** regenerated here: doing so requires a live ERA5 fetch, which is a Phase 2 operation, not a Phase 3 one. The next run of `02_signal_engineering.ipynb` produces the current schema.

**ADR-30: `build_features` takes its windows as parameters and the per-ROI table as an input**
[module_specifications.md](module_specifications.md) published `build_features(ciai_df)` with the note that lag and window values are "read from `model_params.yaml`". ADR-14 forbids any module but `config.py` from opening a YAML file. Both rules could not hold, and the conflict is not cosmetic — ADR-14 exists precisely so that a threshold cannot be read twice in two places and drift.

**The decision: ADR-14 wins, and the signature becomes**

```python
def build_features(
    ciai_df: pd.DataFrame,
    anomaly_df: pd.DataFrame,
    *,
    lag_days: tuple[int, ...],
    rolling_mean_days: tuple[int, ...],
) -> pd.DataFrame:
```

Keyword-only, required, no defaults — identical to the pattern `compute_baseline`, `compute_anomaly`, `build_ciai_score`, `get_holiday_mask`, and `apply_wind_correction` already follow. `build_features` joins the list of functions in ADR-14 that take their thresholds explicitly.

**`anomaly_df` is a second required input, not an optional extra.** `ciai_daily.parquet` is the composite: `date, ciai_score, roi_count, low_coverage`. It carries neither `holiday_flag` nor `wind_speed_ms` (ADR-29), so two of the six documented features cannot be derived from it at all. They are aggregated per date from the per-ROI table — wind as a NaN-skipping mean across ROIs, the holiday flag as `any`, which is a reduction rather than a vote because the mask is date-keyed by construction.

Two behaviours are pinned here because both are easy to get subtly wrong. Rolling means are **shifted one day**, so no feature window includes its own row's date; this is not leakage for a *t+h* target, but the distinction is fine enough to be worth making explicit in code rather than leaving to a reader. And lags are computed **before** `low_coverage` dates are excluded, so removing a low-coverage day does not silently redefine what "7 days ago" means for the days around it. The composite is emitted as one row per date over a contiguous daily range, so a positional shift is a shift in days.

**ADR-31: XGBoost hyperparameters are config, as one nested mapping**
`train_xgboost(X_train, y_train, params: dict)` was published with the note "params read from `model_params.yaml`", but that file contained no XGBoost hyperparameters — and `config.py::_require_exact_keys` makes any undeclared key a hard load error, so there was no way to add them informally. The hyperparameters were, in effect, undefined.

**The decision: two new keys.** `forecast_horizon_days: [7, 14]` names the two models ADR-06 calls for, and `xgboost_params` carries the hyperparameters as a **nested mapping**:

```yaml
xgboost_params:
  n_estimators: 300
  max_depth: 4
  learning_rate: 0.05
  subsample: 0.8
  colsample_bytree: 0.8
  min_child_weight: 5
  random_state: 42
```

A nested mapping rather than seven flat scalars (`xgb_max_depth`, …) for two reasons. It maps directly onto the `params: dict` the published signature already takes, so no unpacking layer is invented; and adding a hyperparameter later becomes a YAML edit alone, rather than a YAML edit plus a dataclass field plus a validation-rule assignment. The flat form was rejected because it would inflate `ModelParams` with seven fields **no CIAI logic ever reads** — they are forwarded as an opaque bundle to a third-party constructor, never consulted individually, and a config schema should reflect how a value is used.

`config.py` gains a `_MAPPING_KEYS` rule group and a `_require_number_mapping` validator: non-empty mapping, string keys, numeric values, `bool` rejected explicitly because it is an `int` subclass in Python and a stray `true` would otherwise validate as 1. Values are **not** coerced to `float` — they go straight to `XGBRegressor`, which requires genuine ints for `n_estimators` and `random_state`.

**The mapping is returned as a `MappingProxyType`.** `ModelParams` is `frozen=True`, but that freezes only the field *binding*; a plain dict field would still be editable in place, which is exactly the invisible cross-module side effect ADR-14 set out to prevent. This follows the precedent already set for `lag_days`, where list-valued keys become tuples for the same reason. The one consequence is that `train_xgboost`'s parameter is typed `Mapping[str, Any]` rather than `dict` — a widening that accepts the proxy and a dict alike, and changes no behaviour.

**ADR-32: The target is the h-day-ahead *change* in CIAI, and the directional metric differences nothing**
Two defects, one root cause: nothing defined the target variable. `train_xgboost` returns an `XGBRegressor` while the Definition of Done is a *directional* metric, and no function constructed `y` at all. Compounding it, `evaluate_directional_accuracy` was documented as comparing `sign(Δpred)` to `sign(Δtrue)` — which expects *level* series and differences them internally — while `compute_persistence_baseline` already returned *directions*. Differencing a sign series is meaningless, so the two contracts could not both be honoured.

**The decision: one definition, applied consistently.**

- **Target for horizon `h`:** `y_h = ciai_score.shift(-h) - ciai_score`, the realized change in the composite `h` days ahead. Float-valued, regressed by `XGBRegressor`. *(ADR-41: `h` is calendar days, looked up by date; the positional shift was a defect on the non-contiguous feature frame.)*
- **`evaluate_directional_accuracy(y_true, y_pred)`** compares `sign(y_true) == sign(y_pred)` **directly**. Both arguments are already change series; the function differences nothing itself.
- **`compute_persistence_baseline(y_true)`** returns `y_true.shift(1)` — the most recent realized change, whose sign is the persistence prediction, exactly as ADR-12 words it. *(Superseded by ADR-41: for `h > 1` that series is not yet realized at `t`. The baseline is now `ciai_score(t) - ciai_score(t - h)`.)* It is now the same kind of object as a model prediction, which is what lets `compare_baselines` push all three through one metric function.
- **Rows where `y_true` is exactly `0.0` leave the denominator.** A zero change has no direction, and scoring it either way needs an arbitrary tie-break with no principled answer — the same objection ADR-12 raised against a "predict no change" baseline. A `y_pred` of exactly `0.0` is *not* excluded; it scores as a miss, because the model was asked for a direction and declined to give one.
- **Rows lost to `shift(-h)` at the end of the series are dropped, never filled**, as is the leading row lost to the persistence shift.
- **`n` for the binomial test is the number of rows that actually scored**, after every drop above, computed at call time by `count_scored_rows`. It is smaller than the test set, and ADR-12 is explicit that it is never assumed.

Rejected alternative: predicting the CIAI *level* at `t+h` and differencing the predictions. The level is strongly autocorrelated and largely trivial to predict, so it would dominate the regression loss while the metric that judges the model only ever looks at the change. Optimising a quantity you do not evaluate is how a model clears MSE and fails directional accuracy.

One property worth stating because it flatters nobody: with `h = 7` on daily data, consecutive targets share six of their seven daily increments, so the target series is strongly autocorrelated and **persistence is a genuinely strong baseline**. ADR-12 requires beating it, and that requirement is doing real work.

**ADR-33: NBS is the pre-registered PMI series; Caixin is a robustness check**
`load_pmi` returns two series, `pmi_nbs` and `pmi_caixin`, while `compute_cross_correlation` takes one. Testing both means 14 correlations, but `summarize_validation` reports `n_lags_tested = 7` — understating by half the multiple-comparison exposure ADR-13 exists to disclose. Worse, with two series and a single "one lag must clear the bar" gate, a null result on one series and a pass on the other has no stated resolution, which is the condition under which cherry-picking happens without anyone deciding to cherry-pick.

**The decision: NBS is the primary, pre-registered series, and the Phase 4 gate is judged on it alone.** Caixin is computed and reported as a robustness check. **If NBS fails and Caixin passes, the pre-registered test failed** — ADR-13's stopping rule applies and the honest null result is shipped and documented. Switching series at that point is precisely the cherry-pick that rule forbids.

NBS is primary because it is the official series with the longer history and the broader, state-owned-inclusive sample; Caixin skews toward smaller private exporters. Neither is "better", but one has to be named *in advance*, and naming it afterwards is not pre-registration.

`summarize_validation` keeps its four documented keys and is called once per series — its shape is fixed by ADR-13 and does not grow. The two-series disclosure belongs to the caller that ran both, so `04_validation.ipynb` and MODEL_CARD.md must state: 7 lags per series, 2 series examined, **14 correlations computed in total**, gate judged on NBS.

Rejected alternative: pooling the two series, or reporting whichever performed better. The first invents a composite index nobody publishes and no reader can check; the second is the cherry-pick stated plainly.

**ADR-34: viz input contracts, the Plotly map API, and what "self-contained" is asserted against**
Three separate defects in the published `viz.py` specification.

**(a) `make_roi_map(ciai_df, rois)` could not work.** It is specified to colour each ROI by its CIAI score, but `ciai_daily.parquet` *is* the composite — a single national number per date, with no `roi_id` column and no per-ROI decomposition. There was nothing in that frame to colour a map by. **The decision: `make_roi_map(anomaly_df, rois)`** takes the per-ROI table and colours each ROI by its most recent non-null `wind_corrected_anomaly`, placed at the bounding-box centroid computed from the `ROI` dataclass. The scale is diverging and centred on zero, because the anomaly is signed and a sequential scale would render a fall in activity and a rise as merely two shades.

**(b) `scatter_mapbox` is deprecated.** The pinned plotly is **6.9.0** (`requirements.lock`), where the Mapbox trace family still exists but is superseded by the MapLibre one. **The decision: use `go.Scattermap`**, with a token-free `carto-positron` basemap. One code path is written for the pinned version — no runtime version detection and no fallback branch, per [CLAUDE.md](CLAUDE.md) § 2's rule against speculative code.

**(c) "Self-contained" must be asserted against the markup, not against a substring search.** `export_dashboard` inlines the plotly bundle into the first figure (`include_plotlyjs="inline"`) and omits it from the rest (`include_plotlyjs=False`), composing `full_html=False` fragments into one document — so the ~3 MB library is embedded exactly once rather than fetched from a CDN, and the file opens offline.

The natural test for that, asserting the output contains no `src="http` and no `cdn.plot.ly`, **can never pass and is not used.** Plotly 6.9.0's own minified source contains the string `cdn.plot.ly` as the default value of its `topojsonURL` option, and a `https://unpkg.com/maki@2.1.0/...` icon URL inside the map code. Both are inert for these figures — `topojsonURL` is read only by choropleth and geo traces, and the maki loader only by map traces using icon images rather than the circle markers used here — but both are *present as bytes* in any correctly-inlined page. A substring search therefore fails on a perfect file, which makes it a test of plotly's minifier rather than of this project.

What is asserted instead is that the document *references* nothing external for loading: no `<script src=…>`, no `<link href="http…">`, no remote `<img>` or `<iframe>`. That is the property that actually matters and the one that can actually regress.

One honest limitation, disclosed rather than hidden: the ROI map's **basemap tiles are fetched at view time**. That is inherent to every tile-based map and is not something inlining can fix; the *data* is embedded, the backdrop is not.

**ADR-35: A Phase 3 stopping rule — three outcomes, decided before the number exists**

> **STATUS: ACCEPTED 2026-08-21**, with the third outcome added at
> ratification. It was PROPOSED across four sessions and is now settled. It is
> in force: Phase 3 is judged by the three outcomes below and by nothing else.

Phase 4 has a stopping rule and Phase 3 does not. ADR-13 says plainly: if the
PMI correlation misses `p < 0.05` after one re-check pass of wind correction and
the baseline window, ship the honest null and stop. **Phase 3 has no equivalent
sentence anywhere in the documentation.** If directional accuracy lands at 0.54
with p = 0.08 — close enough to feel reachable, far enough to fail — nothing
written down says whether to stop, retune, or reframe.

That gap matters because of *when* it gets filled. A stopping rule written after
you have a number is not a stopping rule; it is a rationalisation with a
timestamp. ADR-13 exists precisely to prevent the Phase 4 version of that, and
its reasoning transfers without modification. This is being written now, before
the acquisition has run, specifically so that nobody is attached to a result
when it is decided.

**The proposal.**

*One re-check pass* is permitted after a failing Phase 3 result, limited to:

- the **feature set** in `model.build_features`, and
- the **XGBoost hyperparameters** in `config/model_params.yaml` (`xgboost_params`,
  ADR-31).

*Fixed, and explicitly not re-adjudicated in response to a result:*

- **The target definition** (ADR-32). Redefining what is being predicted after
  seeing that it was predicted badly is not a re-check; it is a different
  experiment wearing the first one's name.
- **`test_start_date`.** The split boundary is pre-registered. Moving it to
  reach an easier regime is the temporal-data equivalent of dropping
  inconvenient observations, and `train_test_split_temporal` already refuses to
  make an empty split disappear for the same reason.
- **`min_directional_accuracy = 0.58`.** ADR-12 set the bar for narrative
  reasons on top of statistical ones and stated that 55% "reads as noise to a
  forecasting-literate interviewer". A bar lowered after a miss reads worse than
  the miss.
- **The three-way baseline comparison and the binomial test** (ADR-12). Beating
  the random baseline while losing to persistence is a failure, not a partial
  success, and it stays reported as such.

*If the model still fails after that pass:* `MODEL_CARD.md` reports the failing
numbers against all three baselines with the binomial p-value at the actual
scored N, and **the project ships with a documented negative Phase 3 result.**

**Why shipping a negative result is the right outcome rather than a
disappointment.** The index and its external validation stand independently of
whether it *forecasts*. CIAI is a nowcasting construct: Phase 2 asks whether it
detects the COVID shutdown and every Lunar New Year, and Phase 4 asks whether it
tracks or leads PMI. Both can succeed while a 7-day-ahead directional forecast
fails, and that combination is neither contradictory nor embarrassing — it is
the ordinary finding that a signal is informative about the present without
being predictive of the near future. ADR-32 already notes the specific reason to
expect difficulty here: with `h = 7` on daily data, consecutive targets share six
of their seven daily increments, so persistence is a genuinely strong baseline
and beating it is a real hurdle rather than a formality.

For the stated purpose — a quantitative research portfolio piece — a documented
negative result with a clean methodology is *more* defensible than a positive one
obtained by iterating until the number cooperated. The second is the failure mode
every reviewer of alternative-data work is trained to look for, and an
unconstrained retune loop is exactly how a project arrives there without anyone
deciding to.

**Rejected alternatives.**

*Unlimited retuning until the bar is cleared.* This is the status quo by
omission, which is what makes writing it down urgent. With five features, two
horizons, seven hyperparameters, and a directional metric on a few hundred rows,
enough passes will eventually clear 0.58 on the test set by chance alone — and
nothing in the artifact would record how many were tried. It converts the held-out
set into a training set one attempt at a time.

*A held-out validation split for tuning, leaving the test set untouched.* This is
the textbook-correct answer and it was seriously considered. It is rejected here
on grounds of sample size, not principle: carving a third split out of a test set
that starts in 2023 leaves too few rows for either half to support a binomial
test at `p < 0.01`. Revisit this if the acquisition window extends far enough
that a three-way split leaves a viable N — that condition, not a preference,
is what would reopen it.

*No re-check pass at all — one shot, then stop.* Rejected as too strict to be
credible. A first Phase 3 run can fail for reasons that are plainly mechanical
rather than substantive: a feature that is constant on real data, or
hyperparameters tuned against nothing. One pass to address that is ordinary
diligence. Two is where it stops being diligence.

**ADR-38: `build_features` — lag semantics audited and kept, rolling windows fixed, contiguity asserted**
An audit of `model.build_features` ahead of the acquisition found one thing
right and three things wrong. The one that was right is recorded here at length,
because it looks wrong at a glance and would otherwise be "fixed" by a future
reader into something that actually is wrong.

**The lag semantics are correct, and here is why.** Lags are computed with a
*positional* `.shift(n)` on a date-sorted frame:

```python
frame[name] = frame["ciai_score"].shift(lag)
```

A positional shift is normally not a calendar shift, and the difference is
exactly the kind of thing that silently corrupts a time-series model. It is a
calendar shift **here** because `signal.build_ciai_score` reindexes over every
date it saw and emits **exactly one row per date over a contiguous daily
range** — including dates where nothing qualified, which carry
`ciai_score = NaN` but still occupy a row. So row `i-7` *is* the calendar day
seven days before row `i`, and `ciai_lag_7` genuinely means seven days ago.

Two consequences follow, and both are deliberate. Features are computed
**before** the `low_coverage` filter, so removing a low-coverage day cannot
re-point its neighbours' lags at an earlier date. And a NaN score is skipped
over *by value*, not *by position* — the lag reaches the right calendar day and
finds it empty, which is the honest outcome. **Do not reindex, do not reorder,
and do not rewrite lags to count only non-null rows.** A test now pins this by
asserting a lag reaches past a NaN day by date.

**But the invariant was assumed, not checked.** The whole argument above rests
on one row per date with no holes. `build_features` rejected *duplicate* dates
and never noticed a *missing* one. A partial write or a pre-filtered frame would
have made every lag mean something different with no error raised — the worst
failure shape available, since the model would train happily on mislabelled
history. The contiguity is now asserted, and a gap raises `ModelError` naming
the count and the first missing date.

**The rolling means were broken, and the acquisition would not have fixed
them.** The shipped call was:

```python
frame["ciai_score"].rolling(window).mean().shift(1)
```

`min_periods` defaults to the full window, and **pandas does not count a NaN as
an observation**. Non-qualifying dates carry `ciai_score = NaN`, so
`ciai_roll_28` demanded **28 consecutive qualifying days**. At the ~70%
qualification rate the full acquisition is projected to produce, that is
`0.7²⁸ ≈ 5e-5`. Measured on a 1,200-day synthetic series at that rate:
`ciai_roll_28` was defined on **0.00%** of rows, `dropna` then removed
everything, and `build_features` returned **0 rows**. More data does not help —
the probability of a 28-day clean run does not improve with a longer series.

**The decision: `min_periods = ceil(window * rolling_min_periods_fraction)`,
with the fraction in config at 0.5.** A fraction rather than a fixed count,
because the two shipped windows differ by 4× and a single count that is sensible
for 28 days is either meaningless or impossible for 7. At 0.5 a 28-day window
needs 14 observations against ~19.6 expected, and a 7-day window needs 4 against
~4.9. The same synthetic series then yields **237 rows instead of 0**, with both
rolling columns fully defined.

Rejected alternative: **interpolating the composite** so the windows see a dense
series. Rejected twice over. ADR-20 exists to keep observed and reconstructed
values distinguishable, and this would blur exactly that line at the point where
it matters most — and the composite is the series the *target* is built from
(ADR-32), so imputing it would manufacture the signal the model is then credited
with predicting. A thinner honest window beats a dense fabricated one.

**`holiday_flag` coerced a failed lookup into a holiday.** `.map()` yields NaN
for a date absent from `anomaly_df`, and `NaN.astype("bool")` is `True` in
pandas. A missing holiday lookup therefore became a *holiday*, silently. The
mapped value is now left nullable so the existing `dropna` removes the row —
identical to how `wind_speed` already behaves. Deliberately **not**
`fillna(False)`: an absent flag is a data problem, and defaulting it to "not a
holiday" would hide the same failure in the other direction.

**`n` no longer travels separately from the accuracy it describes.**
`compare_baselines` aligns and drops all three series jointly, which loses the
leading row the persistence baseline cannot reach; `count_scored_rows(y_true,
y_pred_model)` keeps it. Feeding the former's `model_accuracy` and the latter's
`n` into `compute_binomial_significance` tested an accuracy against a sample
size measured over a different row set — off by one row here, but off by
construction rather than by accident. `compare_baselines` now returns
`n_scored` alongside the three accuracies, so the pairing is structural rather
than a convention a caller has to remember. This does not weaken ADR-12: it is
what makes ADR-12's "N must be computed from the actual test-set row count"
checkable at the call site.

**ADR-37: The coverage attribution key is `low_coverage_dates_all_unobserved`, not `..._all_interpolated`**
`signal.summarize_coverage` returned `low_coverage_dates_all_interpolated`,
computed from `qa_pass_rate.isna()`. ADR-26 had already settled what a NaN pass
rate means, and it is not "interpolated" — it is **unobserved**. ADR-26 exists
precisely because `gap` conflated a fully-clouded ROI-day that *was* observed
with one nothing ever looked at, and keying attribution on `qa_pass_rate` was
the fix. The implementation followed ADR-26 correctly; only the key *name* kept
the vocabulary ADR-26 had rejected.

That is not a cosmetic mismatch. Measured on the pilot the key read **1,080**
while the true interpolated count was **0** — `max_gap_interpolation_days = 3`
never fired once, because the pilot's gaps are months long. The number was
wrong, it was wrong by the entire magnitude of the series, and it was headed for
MODEL_CARD.md under a name that made it read as "we reconstructed 1,080 dates"
when the truth is "1,080 dates were never seen."

**The decision: rename to `low_coverage_dates_all_unobserved`** and correct the
docstring. The computation is unchanged and correct; only the label was lying.

**A genuine interpolated-attribution count is deliberately not added.** It
cannot be computed here. An interpolated row and a never-observed row both carry
`qa_pass_rate = NaN`, and the columns that separate them — `gap`,
`no2_pixel_count` — live in `no2_daily`, not in the `anomaly_daily` schema this
function is handed. Deriving one from what *is* available would mean guessing,
and a guessed attribution is how the ADR-26 conflation would come back under a
new name. If that count is wanted later it needs a schema change, and it should
arrive as its own key with its own ADR — never folded into this one.

This changes `summarize_coverage`'s documented return contract, so
`module_specifications.md`, `data_pipeline.md`, notebook `02` § 6, ADR-23's
prose, and `tests/test_signal.py` all move with it.

---

**Amendment at ratification (2026-08-21): a third outcome, and the both-negative case.**

The draft above handles two cases — the model clears the bar, or it is tested
and fails. The project's own numbers imply a third, and leaving it unnamed is
what makes it dangerous.

**Why a third outcome exists.** Phase 3 requires `p < 0.01` at an accuracy of
`0.58`. That is not only a quality bar, it is a **sample-size constraint**. A
one-sided binomial test of 58% against a coin flip cannot reach `p < 0.01`
until

> **n = 231**

scored rows — computed by `model.minimum_testable_n(0.58, 0.01)`, not asserted.
*(Correction, ADR-42: the next sentence is wrong as worded. Below 231, a model **at the bar accuracy** cannot clear the gate. A model well above the bar can, e.g. 0.71 at n = 155 gives p ≈ 9e-8.)*
Below that, the gate is unreachable *at any model quality*, including a perfect
one. The figure is stated here so it is readable without running code, and
computed there so it cannot drift from the config values it derives from.

That number is not the naive one. Because successes are `round(accuracy * n)`,
the p-value is **non-monotonic in n**: the first n where `p < 0.01` is 213, but
there are eleven values between 213 and 231 where the test fails again. 231 is
the smallest n from which the result holds for every larger n. A scan that stops
at the first hit reports a threshold that is not one.

The projected test set is ~313 rows — above 231, but not comfortably, and that
projection rests on a ~70% date-qualification rate estimated from **winter-only
pilot data** under an independence assumption that spatially correlated cloud
cover violates (§ 4B of the handoff measured 50% clearing on observed ROI-days).
If real qualification lands nearer 0.55–0.60, the test set falls to roughly
85–150 rows and Phase 3 becomes untestable rather than failed.

**The three outcomes.**

1. **Passes.** MODEL_CARD reports the result against all three baselines
   (ADR-12).

2. **Tested and fails.** One re-check pass, limited to the feature set and
   `xgboost_params`. The target definition (ADR-32), the split date, and the
   0.58 bar are fixed and are **not** re-adjudicated in response to a result. If
   it still fails, MODEL_CARD reports the failing numbers and the project ships
   a documented negative Phase 3.

3. **Insufficient power.** If the scored `n` falls below
   `minimum_testable_n(min_directional_accuracy, binomial_significance_threshold)`,
   report the achieved `n`, the coverage rate that produced it, and the power
   limitation. **`test_start_date` is not moved. `roi_qa_pass_rate_threshold` is
   not lowered. The lag set is not shortened to buy rows.** The finding is that
   daily coverage at ADR-09's threshold does not support a t+7/t+14 directional
   test — a real result about the data, not a failure to report.

**Why outcome 3 had to be written down in advance.** Without it, the moment
arrives as: the accuracy looks plausible, the p-value does not clear, and the
obvious move is to pull `test_start_date` earlier to manufacture test rows. It
would work. It would sound defensible. And it would be precisely the
after-the-fact choice ADR-13 exists to forbid. Naming the outcome in advance
converts that moment from a judgment made while staring at a disappointing
number into a comparison the notebook already made — `03_ml_forecasting.ipynb`
prints the achieved `n` against 231 and labels the row UNDERPOWERED itself.

**If Phase 3 and Phase 4 both return negative.** The index and its coverage
characterisation stand as the deliverable. MODEL_CARD reports both negatives
without hedging, and `project_overview.md`'s framing section absorbs it — the
documented honest null is already named there as part of the story. A signal
that is informative about the present without being predictive of the near
future is an ordinary finding, not an embarrassment; ADR-32 already records why
persistence is a genuinely hard baseline at h=7 on daily data.

**ADR-36: Acquisition runs in bounded batches; raw scenes are transient and the manifest owns idempotency**
The full corpus is **4,511 scenes averaging 598 MB — 2,512 GiB, or 2.45 TiB** —
measured from the live catalogue's own `ContentLength` values and cross-checked
against the 597 MB/scene mean of the 88 pilot files on disk. The data volume has
**792 GiB free**, and more storage is not available. Downloading the corpus and
keeping it is not an option that exists.

The observation that makes this tractable: **the pipeline is a reduction.**
2.45 TiB of NetCDF becomes a few megabytes of parquet. Nothing downstream of
`raster.py` ever reads a `.nc` file again. The raw scenes only need to exist
long enough to be summarised, and CDSE — which is a permanent public archive
with a stable OData catalogue — can serve as the archive of record instead of
the local disk.

**The decision: process in bounded batches of `acquisition_batch_scenes` (200),
deleting each batch's raw files once they have been reduced.** 200 × 598 MB ≈
117 GiB, which sits inside 792 GiB with room for the OS, the partials, and the
`acquisition_free_space_margin_gib` (100) headroom the guard enforces before
each batch starts.

**The per-batch ordering is the crash-safety contract, and it is not
negotiable:**

0. **Sweep orphaned scenes** — delete any `.nc` already recorded in the
   manifest (ADR-39). Runs *before* the free-space check, because reclaiming
   a crashed batch's files is often what makes that check pass.
1. Check free disk ≥ this batch's size + margin, sized from the catalogue's
   **exact** `ContentLength` sum rather than a mean — the guard is only as good
   as the number it compares against.
2. Download the batch (`bulk_download`, behaviour unchanged).
3. Reduce to additive partials.
4. Append the partials, atomically.
5. Record the scene IDs in the manifest, atomically.
6. **Only then** delete the `.nc` files.

A failure between 2 and 4 costs one batch of re-download. A failure after 4
costs nothing. A failure after 6 is indistinguishable from success, which is
what makes the run resumable across the 45–63 hours and multiple Colab sessions
ADR-07 expects it to span. Deleting before recording would be the one ordering
that can lose an observation permanently.

> **Corrected by the live rehearsal.** This ADR originally claimed a crash
> between steps 4 and 5 cost "nothing". That was **wrong**, and
> `scripts/rehearse_batch_loop.py` proved it against real scenes. The partials
> were written but the batch was not recorded, so the resumed run re-processed
> exactly those scenes and **their contribution was summed a second time** —
> doubling `no2_pixel_count` and skewing `qa_pass_rate` and `no2_mean` on any
> date that also received a contribution from another batch. The manifest's
> `drop_duplicates` protected the *manifest*, not the *partials*.
>
> **The fix: the partials carry `scene_name`, and `append_partials` de-duplicates
> on `(scene_name, date, roi_id)`.** Re-processing a batch now overwrites its
> earlier contribution instead of adding to it, so step 4 is idempotent and the
> original claim becomes true. `build_scene_partials` therefore does *not*
> aggregate across scenes within a batch — that identity has to survive to the
> append; the sum is deferred to `collapse_partials`, which is where it always
> belonged. Reproduced at fixture level by
> `test_reappending_a_batch_does_not_double_count_it`, which fails against the
> pre-fix code.
>
> The alternative — recording the manifest *before* appending the partials —
> was rejected: it converts a recoverable double-count into a silent
> **lost observation**, which is strictly worse.

**Additive partials are the technical core.** `build_no2_daily` consumed every
scene at once, which batching breaks: a single UTC date's scenes can straddle a
boundary, and the pixel-count-weighted mean must still come out right. So
`raster.py` splits in two. `build_scene_partials` emits **sums, never means**:

| Column | Meaning |
|---|---|
| `scene_name` | Which product contributed the row — the idempotency key |
| `no2_weighted_sum` | Σ(scene ROI mean × scene ROI pixel count) |
| `no2_pixel_count` | Σ pixels surviving QA |
| `qa_pass_count` | Σ pixels passing QA |
| `qa_total_count` | Σ in-ROI pixels considered |

Every column is additive, so partials from different batches combine by
summation, and `collapse_partials` reconstructs
`no2_mean = no2_weighted_sum / no2_pixel_count` and
`qa_pass_rate = qa_pass_count / qa_total_count`. This is **algebraically the
same quantity** as the unbatched weighted mean, not an approximation of it.

`no2_pixel_count` and `qa_pass_count` are currently the *same* number — pixels
surviving the QA mask serve as both the mean's weight and the QA numerator.
They are kept as separate columns because they are separate concepts, and a
future change to either definition should not silently move the other.

**The equivalence is tested, not asserted.** `tests/test_raster.py` processes a
fixture set as one batch and as three, with a UTC date deliberately straddling a
boundary, and compares with `assert_frame_equal(rtol=1e-12)`. The tolerance is
deliberate and not a weakening: float64 addition is not associative, so a
different summation order changes the last bits. A strict `==` would fail on
correct code, and a test that fails on correct code teaches nothing. A companion
test guards the fixture itself, so the straddling date cannot quietly stop
straddling and leave the equivalence test proving nothing.

`build_no2_daily` survives as a thin wrapper over
`collapse_partials(build_scene_partials(...))`. That is deliberate: **all 67
pre-existing `test_raster.py` tests pass unchanged**, which is the cheapest
available proof that the semantics did not move.

**Idempotency moves to a manifest.** ADR-15 defined resume as "already-present
files are skipped". Once files are deleted after processing, presence means the
opposite of what it used to, and a naive resumed run would re-download all 2.45
TiB. `data/processed/acquired_scenes.parquet` records `scene_id, name, date,
content_length, processed_at`, and resume skips any scene whose ID appears
there **regardless of whether its `.nc` still exists**. ADR-15 is amended
above rather than left to be silently contradicted.

**The `scene` contract gains `content_length`.** Step 1 cannot size a batch
without it. It is an *additional* field rather than a member of `_SCENE_KEYS`,
so `download_scene` neither needs nor requires it and hand-built scene dicts
stay valid. `_to_scene` raises if the catalogue omits it, matching the existing
loud-on-missing-field rule: a silently absent size would defeat the free-space
guard, which is the one thing standing between this design and a full volume.

Rejected alternatives. **Narrowing the ROI set or the date window** — it fits,
but it buys space by deleting the study, and ADR-03 already settled 4 ROIs while
ADR-10 needs the full history for the baselines. **Streaming each scene into
memory without touching disk** — attractive, but `open_nc` is built on
`xarray`/netCDF4 file access, ~600 MB per scene is a lot to hold, and a
transport hiccup mid-parse would lose work that a file on disk survives.
**Buying storage** — not available, which is the constraint that started this.

**Rehearsed against the live API on five scenes.** `scripts/rehearse_batch_loop.py`
downloads five real products into a scratch directory — chosen to include a
same-date pair over one ROI, a date straddling the batch boundary, and both
processing modes — and proves the three claims fixtures cannot: partials match
the unbatched path on real NetCDF (`rtol=1e-12`), a crash in the dangerous
window neither loses nor double-counts an observation, and the free-space
accounting and guard behave as specified. **21/21 checks pass.** It found the
double-count defect corrected above, which is exactly what it was for.

The rehearsal also surfaced one gap that this ADR did not cover: **files
orphaned by a crash were never swept**, because `delete_batch_files` only ever
covers the batch it just processed. That is now step 0 of the loop above and is
settled by **ADR-39**.

**ADR-39: Orphaned scenes are swept at batch start, on manifest membership alone**
`delete_batch_files` deletes only the batch it has just processed. A batch that
crashes *after* downloading therefore leaves its `.nc` files behind, and the
resumed run downloads into the same directory without clearing them. The live
rehearsal demonstrated it: after a simulated crash, five scene files persisted
with nothing in the loop that would ever remove them.

At scale this is not untidiness, it is the design defeating itself. A batch is
~117 GiB. ADR-36's working-set ceiling assumes the directory is empty at the
start of each cycle, and the free-space guard compares against a volume that
orphans are quietly consuming. A handful of crashed batches across a 23-batch
run reclaims nothing and eventually blocks the guard on space that is being held
by files nobody will ever read again.

**The decision: at the start of each batch, delete any `.nc` in the working
directory whose scene the manifest already records.** That is the entire rule.
It runs before the free-space check, because the sweep is frequently what makes
that check pass.

**Why it is safe.** ADR-11 and ADR-15 already guarantee downloads are atomic — a
partial download occupies a temp path and is promoted with `os.replace`, so it
never sits at the canonical path. Any `.nc` at a canonical path is therefore a
*complete* file. The obvious objection to any sweep — "we might discard a
partial download that a re-run could have resumed" — **cannot arise**, because
partial downloads are not there to be discarded.

**Why manifest membership is the right predicate.** A scene in the manifest has
been downloaded, reduced to partials, and recorded; nothing downstream ever
reads its `.nc` again, so its bytes are provably redundant. A scene *absent*
from the manifest is either the batch about to be processed or work still owed,
and is left alone. The predicate sweeps exactly the accumulating class and
nothing else.

**Rejected alternative: sweep everything outside the current batch.** This is
the tempting simplification and it is wrong. It would delete scenes that were
downloaded but not yet reduced — precisely the class ADR-36's crash ordering
was built to preserve — turning a recoverable re-download into a silent lost
observation.

That asymmetry is worth naming, because **this is the second time it has decided
a design question in this project**. It is the same reasoning that put
`record_acquired` *after* `append_partials` in commit `8bb4cf2`: given a choice
between a failure mode that costs redundant work and one that costs data, take
the redundant work every time, even when the safe option is the more awkward
code. A re-download costs 36 seconds. A lost observation is a hole in the series
that no later run will notice or repair.

**No config key.** This is a rule, not a threshold — there is no value here a
project could reasonably tune, so the magic-number policy does not apply.

**Every deletion is logged individually at INFO**, with a summary line of bytes
reclaimed. Over a 46-hour unattended run that log is the only record the sweep
ran at all, and a sweep whose deletions cannot be audited afterwards is one
nobody should trust with a filesystem.

The behaviour that carries the risk — a file *not* in the manifest surviving —
is pinned by `test_a_file_not_in_the_manifest_survives_the_sweep`, written
before the implementation and deliberately kept first in its section.

**ADR-40: The batch loop lives in `src/`, and its sequence is pinned by call-order tests**
The acquisition's per-batch sequence — sweep, free-space check, download, select,
reduce, record, delete — lived in a single notebook cell of **42 non-comment
lines**. Two rules this repository already had said it should not:

* `docs/repository_structure.md`: "Any notebook cell exceeding ~20 lines of
  logic → move to `src/`, import it."
* `docs/engineering_principles.md`: "Import from `src/` only — no business logic
  in notebook cells."

So this ADR is not a new principle. It records that the existing rules were
being violated, and that the violation had a measurable cost.

**The cost was not hypothetical.** Every crash-safety property this pipeline
claims lives in that sequence rather than in any one function, and no test
executed it. The consequences arrived twice:

* Commit `8bb4cf2` fixed a **silent double-count** — a crash between the partial
  write and the manifest write caused a resumed run to add a batch's
  contribution twice. Found only by running the loop against real scenes.
* Commit `df57e1a` fixed a **silent lost observation** — `record_acquired(batch)`
  recorded scenes whose download had failed, so `unacquired()` never returned
  them again. Found only by a multi-agent audit, and it had survived four
  sessions of review.

Both defects were in the *sequencing*, both were invisible to a suite that had
unit-tested every function involved, and after the second fix the repository's
own handoff recorded the residual risk in as many words: the functions are
pinned, their sequencing is not.

**The decision: the loop becomes `acquisition.run_batch_loop`, and the sequence
is asserted by tests rather than guaranteed by convention.** Thresholds arrive
explicitly from the caller (ADR-14); the notebook loads config, builds the
`token_provider` closure, calls the function, and prints the returned summary.
Progress logging moves inside, because over a 46-hour unattended run the log is
the only observability there is, and a caller that has to assemble it can
assemble it wrongly.

**What "pinned" means concretely.** Recording stubs capture the order of
operations and the tests assert on the sequence itself: deletion strictly after
the manifest write, the manifest write strictly after the partials append, the
sweep before the free-space check, and the whole sequence repeating across
batches without interleaving. Separately, an injected exception is parametrised
over each step and the resulting on-disk state is asserted — including the
crash-between-partials-and-manifest case that `8bb4cf2` fixed, which now fails
against the pre-fix behaviour rather than requiring a live rehearsal to expose.

This is what "every public function has a unit test" does not buy you. A suite
can cover every function completely and say nothing about the order they are
called in; `docs/testing_strategy.md` now says so explicitly.

**The extraction was behaviour-preserving by design.** No improvement was made
while moving it. That constraint is the reason the move is trustworthy: had
behaviour changed at the same time, a defect introduced by the extraction would
be indistinguishable from an intentional change, and the pinning tests would be
pinning the wrong thing. Any behaviour difference found during the move was to
be reported rather than applied.

Rejected alternative: **execute the notebook in CI** to cover the loop where it
already lived. It needs live CDSE credentials, ~2.5 TiB of transfer, and 46
hours. It is not a test; it is the job.

Cross-references: ADR-36 defines the ordering and its crash-cost table, ADR-39
adds the sweep as step 0, and ADR-27 supplies the `token_provider` the loop
closes over. With this ADR the loop reads end to end from one place.

> **Corrected after adversarial verification (2026-08-21).** The extraction was
> reviewed by a Verification Agent whose brief was to falsify it, not confirm
> it. Two findings changed the shipped behaviour; the rest are disclosed here
> because they were found while checking whether "behaviour-preserving" was
> actually true.
>
> **A gap the extraction inherited from ADR-39, exposed only once the whole
> sequence could be tested as a unit.** `sweep_orphaned_scenes` ran at the top
> of the per-batch loop only. A crash between the manifest write and the
> deletion of the **final** batch leaves those scenes already recorded, so on
> resume `unacquired()` returns nothing, no batch is planned, the loop body
> never executes, and the sweep that lives inside it never runs. Those files —
> up to one batch, ~117 GiB — were orphaned **permanently**, with no later run
> ever reaching them. `run_batch_loop` now sweeps once, unconditionally, before
> checking whether any batch is pending at all, in addition to the per-batch
> sweep already inside the loop. Reproduced at fixture level by
> `test_a_crash_after_the_FINAL_batchs_manifest_write_is_still_swept`, which
> fails against the code without the pre-loop sweep.
>
> **Five behaviour differences from the original cell, not three as first
> reported**, none of which needed reverting:
>
> 1. `print` → `LOGGER.info`, same information.
> 2. `select_downloaded` moved to run immediately after `bulk_download` rather
>    than between the partials append and the manifest write. Its position
>    relative to step 5 is unobservable in this loop — nothing between the two
>    call sites mutates `.nc` filesystem state — but it is not *pure*: it calls
>    `Path.resolve()`, which follows symlinks. The in-code comment originally
>    claimed purity; it now says "unobservable here," which is the claim that
>    is actually true.
> 3. **`token_provider()` is called once at the start of every run that has any
>    pending work**, even a run that resumes with zero batches after the token
>    is fetched — one extra live OAuth request per invocation beyond what the
>    original cell made, and skipped entirely only when nothing is pending at
>    all. This was disclosed by the extraction but not previously recorded
>    here; it is a real, minor cost and not a defect.
> 4. `load_manifest` / `append_partials` / `record_acquired` now take explicit
>    paths where the cell relied on module defaults — identical only because
>    the notebook happens to pass those same defaults.
> 5. A leading blank line on the per-batch log header is gone.
>
> **Two contract gaps, both closed.** `run_batch_loop`'s docstring promised
> `ValueError` for a negative `free_space_margin_gib` or a non-positive
> `rate_limit_per_hour`, but both were validated only inside functions that run
> *inside* the per-batch loop — so a fully-resumed or empty scene list skipped
> validation entirely and returned a summary instead of raising. Both are now
> validated eagerly, before the manifest is even read. Separately, `NaN` could
> reach `model.minimum_testable_n`'s search loop unrejected — every comparison
> against `NaN` is `False`, so it passed both range checks — and was caught
> only incidentally several calls downstream; it is now rejected explicitly.
>
> **`scripts/rehearse_batch_loop.py` still hand-rolls its own copy of the loop**
> rather than calling `run_batch_loop` directly, so it can diverge from the
> shipped code the same way it did once before (ADR-39's fix). Its crash/resume
> proof now calls the real `select_downloaded()` instead of a dict-membership
> stand-in, closing the divergence that mattered most for what that proof
> checks. It still does not exercise `require_free_space` or a real
> `bulk_download` call through the shipped function — rewriting it to do so
> needs mocking a live download inside `run_batch_loop` itself, which could not
> be verified this session under the standing prohibition on downloading any
> scene. Left as a known gap rather than shipped unverified; see the handoff.

**ADR-41: The horizon is calendar days, and persistence reads only the realized past**

> **STATUS: ACCEPTED 2026-10-15.** Written after Phase 3's first real run and
> **before** the corrected run, so the definitions below were fixed without
> sight of the numbers they produce. Implements ADR-12 and ADR-32 as they are
> worded; it does not amend what either decided. It is a defect fix, not
> ADR-35's re-check pass: it changes neither the feature set nor
> `xgboost_params`.

Phase 3's first run on real data (2026-10-15) printed FAIL for both horizons:
t+7 accuracy 0.506 against persistence 0.608, t+14 0.572 against 0.635. Two
defects sat under those numbers. Neither could show on the unit-test fixtures,
which are contiguous and fully covered, and both showed immediately on real
data, which is neither. This is the same pattern as D1–D4 in the handoff.

**Defect 1 — the target horizon was counted in rows, not days.** `build_target`
was `ciai_score.shift(-h) - ciai_score`, applied to `build_features`' output.
That output drops low-coverage dates (791 of 2,799 survive), so a positional
shift paired each date with whatever kept row sat `h` positions later. Measured
on the real frame, the "t+7" target spanned a **median of 17 calendar days**
(min 7, max 115) and was exactly 7 days on only 6.6% of rows. The "t+14" target
had a median of 38 days and was exactly 14 days on 0.9% of rows. ADR-38 asserted
contiguity inside `build_features` precisely so lags would be calendar shifts,
but the target is built *after* the filtering that breaks contiguity.

**Defect 2 — the persistence baseline read the future.** `compute_persistence_baseline`
returned `y_true.shift(1)`. For an `h`-day change target, the previous row's
target is `level(t-1+h) - level(t-1)`, which ends `h-1` days after `t`. ADR-12
words the baseline as "the actual direction of the most recent *realized*
change". At `t` that is `level(t) - level(t-h)`. The two agree only at `h = 1`.
ADR-32 observed that "consecutive targets share six of their seven daily
increments, so persistence is a genuinely strong baseline". The increments are
shared because the baseline had already seen six of the seven, so that strength
was lookahead, not difficulty.

**The decision.**

- `build_target`: `y_h(t) = ciai_score(t + h days) - ciai_score(t)`, looked up
  by date. If `t + h` is absent from the feature frame (a low-coverage date, a
  row dropped for a missing feature, or past the end), the target is NaN and
  the row is dropped, never filled. ADR-09 already says a low-coverage
  composite value is unreliable, and an unreliable value is not a ground truth
  to score against.
- `compute_persistence_baseline(features_df, *, horizon_days)`: at `t`, predict
  the sign of `ciai_score(t) - ciai_score(t - h days)`, which is the target dated
  `t - h`. It is NaN under the same rule. It is built on the whole frame,
  because `t - h` may fall in training.
- `train_test_split_temporal` keeps the input frame's index instead of
  resetting it, so the frame-built baseline aligns with `y_test` by label.
  `compare_baselines` is unchanged and still scores all three on one joint row
  set (ADR-38).

**Considered and rejected:** taking the persistence baseline's `t - h` value
from the full composite, including low-coverage dates. The model's lag features
do read those dates, so this would give equal information and a larger joint
`n`. It is rejected for symmetry. The baseline is "the target, `h` days ago",
under exactly the target's own coverage rule, and a rule that differed between
the two would need a justification of its own. This was decided before seeing
which choice gives the larger `n`.

**What this costs, stated in advance.** Requiring both `t` and `t + h` to be
qualifying dates, plus `t - h` for the baseline, shrinks the scored `n` well
below the 423/416 that ADR-35's coverage assessment counted. That assessment
counted rows under the defective target. If the corrected `n` falls below
`minimum_testable_n` (231), ADR-35 outcome 3 (UNDERPOWERED) applies exactly as
written: `test_start_date` is not moved, `roi_qa_pass_rate_threshold` is not
lowered, and the lag set is not shortened to buy rows. The first run's numbers
are kept in the handoff and MODEL_CARD.md as a record, not erased.

**ADR-42: ADR-35's one re-check pass — the current level enters the feature set**

> **STATUS: ACCEPTED 2026-10-15.** Written before the re-check run. This is
> ADR-35's single permitted re-check pass and it is now spent: whatever the
> run below produces, Phase 3 stops there.

After ADR-41's fix, Phase 3 printed FAIL for both horizons. t+7 scored 0.516
(n = 155) and t+14 scored 0.543 (n = 129). Persistence scored 0.290 and 0.372.
A persistence score that far *below* 0.5 means the realized change reverses,
so CIAI is strongly mean-reverting at these horizons. The model cannot use
that, because it never sees the level at `t`. Its most recent input is the
rolling mean ending at `t-1`, and its most recent lag is `t-7`.
`_NON_FEATURE_COLUMNS` excluded `ciai_score` with the note "ADR-32 predicts its
*change*, not the level itself". That reason is about the target, not the
inputs. No ADR decided that the observed level at `t` should be withheld, and
it is known at `t`, so including it is not leakage.

**The evidence comes from training data only.** On pre-2023 rows, corr(level
at `t`, `y_h`) is −0.644 for h = 7 and −0.704 for h = 14. Persistence there
scores 0.339 and 0.355. The mechanism exists before the test period. It is not
something read off the test set, although the test-set persistence number is
what prompted the check, and that is disclosed here.

**The change, and nothing else:** `ciai_score` (the level at `t`) becomes a
model input. `_NON_FEATURE_COLUMNS` becomes `("date", "target")`.
`xgboost_params`, the lag and rolling windows, the target (ADR-32/41),
`test_start_date`, and the 0.58 bar are untouched. The change is a single
feature-set edit chosen on a mechanical argument, not a search, and the test
set is scored once.

**Known in advance:** this cannot produce a PASS. The scored `n` (155 and 129)
is below `minimum_testable_n` = 231, and adding a column does not change which
rows are scored. The best reachable outcome is UNDERPOWERED, meaning the
accuracy clears 0.58 and both baselines are beaten but significance is
unreachable at this `n` (ADR-35 outcome 3). A FAIL stays a FAIL.

> **Correction (2026-10-15, after the re-check run).** The "Known in advance"
> paragraph above is wrong, and so is the sentence in ADR-35 it relied on.
> `minimum_testable_n` is the smallest `n` at which a model scoring **exactly
> the bar accuracy (0.58)** clears `p < 0.01`. A more accurate model clears it
> on fewer rows. The re-check run scored **0.710 at n = 155 (p = 9.2e-8) for
> t+7 and 0.713 at n = 129 (p = 7.0e-7) for t+14**, so both horizons are a
> PASS under ADR-12's three conditions. Notebook 03 printed an UNDERPOWERED
> note beside each PASS for the same reason. Its UNDERPOWERED test now also
> requires that significance actually missed.
>
> **A disclosure that bears on how the PASS should be read** (computed by
> `scripts/phase3_disclosures.py` on the exact scored rows, post hoc, and not
> a gate):
> the one-line rule "predict the sign of `-ciai_score(t)`", i.e. revert toward
> the baseline, scores **0.729 (t+7) and 0.775 (t+14)**. That is at or above
> the model, and the model agrees with that rule on 80% / 81% of rows. The
> forecastable content at these horizons is that CIAI's deviations from its
> seasonal baseline are transient. XGBoost does not add skill beyond that
> rule. The gate stays as ADR-12 wrote it; this goes into MODEL_CARD.md
> prominently rather than becoming a retroactive fourth baseline.
>
> Fitting the wind slopes on pre-2023 rows only, instead of the full span,
> barely changes them (e.g. BTH −0.1345 → −0.1242) or the result (t+7 0.729,
> t+14 0.713). The full-span wind fit's mild look-ahead is not what drives
> the PASS.

**ADR-43: The lockfile gate resolves as of a recorded date, with a pinned uv**
ADR-22's drift gate re-resolved `pyproject.toml` against PyPI *as it is on the day CI runs* and diffed the result against `requirements.lock`. That asks the wrong question. The drift ADR-22 exists to catch is the declared set and the locked set disagreeing; what the gate actually tested was "has anything on PyPI changed since the lock was written", and the answer to that is almost always yes. CI failed on every run, `main` included, from at least 2026-08-22 until the lock was regenerated on 2026-10-15, with `pyproject.toml` untouched throughout: patch releases (xgboost 3.4.0→3.4.1, scipy 1.18.0→1.18.1, uv 0.12.3→0.13.1, ...) were enough. A gate that is red for reasons nobody can act on gets ignored, which is the original failure ADR-22 was correcting, coming back through the gate itself. Regenerating the lock only resets the clock until the next upstream release.

**The decision: resolve as of a recorded date.** `pyproject.toml` carries `[tool.uv] exclude-newer = "<RFC 3339 timestamp>"`. uv reads that setting on every `uv pip compile` run from the project directory, so the regeneration command and the CI gate both pick it up with no flag to keep in sync. Nothing published after it is visible to the resolver, so re-resolving an unchanged `pyproject.toml` gives the same lock on any day. The first value is `2026-08-10T04:39:57Z`, the commit time of the lock on `main` (f3b0e2d), and it reproduces that lock byte-for-byte.

**uv is pinned exactly, and the gate runs that copy.** `dev = [..., "uv==0.13.1"]`, and CI calls `python -m uv`: the uv the lock has just installed. Two uv versions can write the same resolution differently, so the uv that writes the lock and the uv that checks it have to match. The old step's `pip install uv` was in practice a no-op: uv was already installed from the lock, so pip reported "already satisfied" and the gate ran the locked uv. That only worked by accident. It depended on `uv` staying in the dev extra, and nothing stated it. The exact pin also keeps uv from moving when the date moves: under a range, every date bump could bring in a new uv, which is the version mismatch this pin exists to prevent. Upgrading uv now means editing that pin on purpose.

**What moving the date means.** Moving the date forward *is* the upgrade. Adding or changing a dependency does not require moving it: the new requirement resolves as of the recorded date, and the rest of the lock stays where it is. Upgrading means setting the date to now and regenerating, which is what every regeneration did implicitly before. The upgrade is now a one-line `pyproject.toml` diff, separate from any dependency change and reviewable as such, rather than a side effect of whoever happened to regenerate last. If a new dependency was not yet published on the recorded date, resolution fails outright, and the fix is to move the date.

**Rejected: checking that the lock *satisfies* `pyproject.toml` instead of re-resolving.** The cheapest form of this keeps the gate's command and seeds the output file with a copy of the lock, so that uv uses the existing pins as preferences. It also passes on both the 2026-08 and the 2026-10 locks against current PyPI. It was tested against the same edits as the chosen design and missed one that matters: **loosening a constraint.** Dropping `numpy<2.5` passes, because the locked numpy 2.4.6 still satisfies the looser specifier, yet a fresh regeneration from that `pyproject.toml` produces exactly the uninstallable numba 0.53.1 lock that ADR-22 documents. A gate that accepts a `pyproject.toml` which no longer reproduces its own lock has stopped guarding the single-source-of-truth property ADR-22 relies on. The resolve-as-of-a-date gate catches that edit. It also catches everything the satisfies-check does, so it costs nothing in detection. A hand-written specifier-matching script was rejected for a further reason: it would have to reimplement extras, markers and the universal-lock forks, which uv already does. Re-resolving is the only check that also notices a transitive dependency appearing or disappearing.

**Verified before adoption,** on the `main` lock (uv 0.12.3) and on the 2026-10-15 lock (uv 0.13.1, date `2026-10-15T05:54:46Z`). Both reproduce byte-for-byte against PyPI as of 2026-10-15, two months and dozens of releases after the first was written. Against the `main` lock, the gate **fails** on: a runtime dependency added (`tabulate`), a dev dependency added (`ruff`), a dependency removed (`lunardate`), `numpy<2.5` removed, and the date moved without regenerating. It **passes** on a tightened specifier the lock already satisfies (`pandas>=3.0.5`), which is correct, because the lock is still exactly what that `pyproject.toml` resolves to.

**Adopted on the 2026-10-15 lock.** PR #2 regenerated `requirements.lock` with uv 0.13.1 before this ADR merged, so the recorded settings are `exclude-newer = "2026-10-15T05:54:46Z"` and `uv==0.13.1`, the second of the two verified combinations above.

**What this does not fix.** A date makes resolution stable against *new* releases, not against PyPI removing old ones. If a locked version is yanked or deleted, re-resolving will skip it and the gate will fail. That is rare, it is a real signal (the lock can no longer be installed as written), and the fix is to move the date. The setting also applies to any other `uv pip` command run from the repository root, so `uv pip install <pkg>` there will not see anything newer than the recorded date. That is consistent with the project's pinned environment, but it can surprise someone who expects the latest version.

**What this forecloses.** A lock can no longer be regenerated "as of whenever" by accident: the date is in the diff. The gate also stops accepting a lock that is a valid resolution but not *the* resolution for the recorded date, such as a hand-edited pin. Changes to the lock go through `pyproject.toml`, as ADR-22 intended.
