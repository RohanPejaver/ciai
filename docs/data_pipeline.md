# Data Pipeline

> **Purpose:** Narrative walkthrough of Phase 1 (acquisition) and Phase 2 (signal engineering) — how the modules connect, what each parquet artifact's schema is, and the full risk/mitigation register for the pipeline.
> **Audience:** Implementers of Phase 1–2, AI agents debugging a pipeline issue.
> **Read when:** Working on `acquisition.py`, `raster.py`, `signal.py`, `correction.py`, or `calendar_utils.py`; diagnosing a pipeline failure.
> **Depends on:** [architecture.md](architecture.md), [module_specifications.md](module_specifications.md), [architecture_decisions.md](architecture_decisions.md), [configuration.md](configuration.md)
> **Depended on by:** [implementation_roadmap.md](implementation_roadmap.md), [machine_learning.md](machine_learning.md), [validation.md](validation.md) (for shared risk rows)

## Table of Contents
- [Phase 1 — Data Acquisition](#phase-1--data-acquisition)
- [Phase 2 — Signal Engineering](#phase-2--signal-engineering)
- [Known Failure Modes](#known-failure-modes)

---

## Phase 1 — Data Acquisition

`acquisition.py` queries CDSE for Sentinel-5P L2 NO2 scenes per ROI/date range in **both accepted processing modes, OFFL and RPRO** (ADR-16 — RPRO is required for full 2019-to-present coverage), downloads them idempotently with exponential backoff, into `data/raw/`. Raw scenes are **immutable while present but transient**: ADR-36 deletes each batch once reduced, with CDSE as the archive of record. The blanket "immutable once written" rule in [coding_standards.md](coding_standards.md) predates ADR-36 and describes only the immutability half. `raster.py` then opens each `.nc` file, applies the QA mask (`TROPOMI_OFFL_QA_THRESHOLD = 0.75` — [architecture_decisions.md](architecture_decisions.md) ADR-08), clips to each ROI's bounding box, and extracts a per-ROI-per-date mean.

Where multiple scenes intersect the same ROI on the same UTC day, they're combined by pixel-count-weighted mean, not overwrite or naive concatenation — see `collapse_partials` in [module_specifications.md](module_specifications.md).

**Acquisition is batched, and raw scenes are transient ([architecture_decisions.md](architecture_decisions.md) ADR-36).** The corpus is ~4,511 scenes at ~598 MB = **2.45 TiB**, which does not fit on the available disk. Scenes are processed `acquisition_batch_scenes` at a time, and each batch's `.nc` files are deleted once reduced — CDSE is the archive of record.

`acquisition.run_batch_loop` is that loop. It is a `src/` function, not a notebook cell: `01_data_acquisition.ipynb` supplies config, the two parquet paths, and a `token_provider` closure, then prints the summary the loop returns. It calls `unacquired` to work out what is still owed, `plan_batches` to split it, and per batch runs **sweep orphans → check free disk → download → select what landed → partials → manifest → delete**. That ordering is the crash-safety contract: a failure before the partials are written costs one batch of re-download, a failure after costs nothing. The sweep (ADR-39) deletes any `.nc` the manifest already records, reclaiming files left behind by a crashed batch; it runs first because it is often what makes the free-space check pass. A scene *not* in the manifest is never swept — it is either the current batch or work still owed. A batch that fails the free-space guard raises `OSError` and ends the run; it is not skipped.

The loop lives in `src/` precisely so the ordering is asserted — `tests/test_acquisition.py` pins the per-batch call order and the on-disk state left by a crash at each step. Every threshold arrives as an argument; the loop reads no YAML (ADR-14) and holds no credentials (ADR-27).

**Intermediate: `data/processed/no2_partials.parquet`** (ADR-36)
Schema: `scene_name` (str), `date` (UTC Timestamp), `roi_id` (str), `no2_weighted_sum` (float64), `no2_pixel_count` (int64), `qa_pass_count` (int64), `qa_total_count` (int64). `scene_name` is the idempotency key — appending is de-duplicated on `(scene_name, date, roi_id)` so a batch re-processed after a crash overwrites its earlier contribution rather than doubling it (ADR-36). The four numeric columns are **additive**, so partials from different batches combine by summation and a UTC date whose scenes straddle a batch boundary still reconstructs exactly the weighted mean. `collapse_partials` recovers `no2_mean = no2_weighted_sum / no2_pixel_count` and `qa_pass_rate = qa_pass_count / qa_total_count`. Appended atomically after every batch.

**Manifest: `data/processed/acquired_scenes.parquet`** (ADR-36, amending ADR-15)
Schema: `scene_id` (str), `name` (str), `date` (UTC Timestamp), `content_length` (int64), `processed_at` (UTC Timestamp). **This, not file presence, is what resume keys on** — a processed scene's `.nc` has been deleted, so presence would mean "acquired very recently" rather than "not yet acquired". Written atomically after every batch, before deletion.

**Output: `data/processed/no2_daily.parquet`**
Produced by `collapse_partials` over the accumulated partials — a single pass after every batch has landed.
Schema: `date` (UTC Timestamp), `roi_id` (str), `no2_mean` (float64, mol/m²), `no2_pixel_count` (int64), `qa_pass_rate` (float64), `gap` (bool). `(date, roi_id)` uniqueness is enforced before saving. Written atomically ([architecture_decisions.md](architecture_decisions.md) ADR-11).

Exact function signatures: [module_specifications.md](module_specifications.md) `src/acquisition.py` and `src/raster.py`. Phase 1 completion criteria: [implementation_roadmap.md](implementation_roadmap.md).

## Phase 2 — Signal Engineering

This is the GATE phase — see [implementation_roadmap.md](implementation_roadmap.md) for why Phase 3 cannot start until every Phase 2 item passes.

`signal.compute_baseline` computes a same-ISO-week, 3-year-trailing-lookback median per ROI ([architecture_decisions.md](architecture_decisions.md) ADR-10). `signal.compute_anomaly` turns that into `anomaly_score` (and flags `low_confidence_baseline` where fewer than 3 prior years were available). `correction.apply_wind_correction` then regresses that anomaly — not raw NO₂ — on ERA5 wind speed, producing `wind_corrected_anomaly` (ADR-04). `calendar_utils.get_holiday_mask` produces `holiday_flag`, merged in alongside. Finally `signal.build_ciai_score` aggregates across ROIs meeting the coverage threshold into the daily composite (ADR-09).

The real data dependency order — `compute_anomaly` → `apply_wind_correction` → `build_ciai_score` — crosses the `signal.py`/`correction.py` file boundary; see [architecture.md](architecture.md)'s Module Call Order section if this isn't obvious from the file listing.

**Output: `data/processed/anomaly_daily.parquet`** (per-ROI)
Schema: `date, roi_id, anomaly_score, wind_corrected_anomaly, wind_speed_ms, holiday_flag, qa_pass_rate, low_confidence_baseline`. `(date, roi_id)` uniqueness enforced. `wind_speed_ms` is persisted because `model.build_features` has no other source for its wind feature ([architecture_decisions.md](architecture_decisions.md) ADR-29).

**Output: `data/processed/ciai_daily.parquet`** (composite)
Schema: `date, ciai_score, roi_count, low_coverage`.

Both written atomically ([architecture_decisions.md](architecture_decisions.md) ADR-11). Exact function signatures: [module_specifications.md](module_specifications.md) `src/signal.py`, `src/correction.py`, `src/calendar_utils.py`. Phase 2 completion criteria, including the COVID/LNY visual checks and the wind-correction pass-rate gate: [implementation_roadmap.md](implementation_roadmap.md).

## Known Failure Modes

| Risk | Mitigation |
|---|---|
| **Raw corpus exceeds available disk** (2.45 TiB of scenes against far less free space) | Batched acquisition: `acquisition_batch_scenes` scenes per cycle, deleted after reduction to additive partials, with CDSE as the archive of record (ADR-36). `require_free_space` refuses to start a batch that would not fit, sized from the catalogue's exact `ContentLength` values plus `acquisition_free_space_margin_gib`. **Rehearsed against the live API on five scenes; unexercised at 23-batch scale.** |
| **Orphaned scenes accumulate after a crash**, consuming the working-set headroom the batch design depends on | `sweep_orphaned_scenes` runs at batch start and deletes any `.nc` the manifest already records (ADR-39). Bounded by construction: a scene absent from the manifest is never swept, so a downloaded-but-unreduced batch survives. Every deletion logged. |
| Colab session reset | Save .parquet to Google Drive after every major step, using atomic writes (ADR-11) so a mid-write crash never leaves a corrupt canonical file |
| CDSE rate limit (free tier) | Exponential backoff in acquisition.py, paced from `cdse_rate_limit_per_hour` in config (currently 100/hr — an external, mutable fact, kept in config rather than hardcoded since CDSE can change tier limits independently of this codebase); bulk download takes ~45-63h wall time across sessions for the measured 4,511 scenes |
| Large .nc files OOM in Colab | Clip to ROI bounding box before loading full array — never load full scene |
| Mixed projections | S5P lat/lon are supplied as WGS84 degrees with **no embedded CRS metadata to validate against** — no CRS variable, no `grid_mapping`, no EPSG code. The datum is therefore an assumption about the data source, not a runtime check (ADR-21). What `open_nc()` does verify is that the coordinates are geographic degrees at all: latitude within ±90, longitude within ±180, and units attributes matching `degrees_north`/`degrees_east` when present. That catches a projected CRS, which would otherwise clip to an empty ROI and read as missing data |
| LNY date drift | lunardate library only — never hardcoded dates |
| Wind dispersion false signal | ERA5 correction applied to the anomaly (not raw NO2) before composite scoring — ADR-04 |
| Boundary layer height variation | Documented limitation in MODEL_CARD.md — not corrected |
| Seasonal conflation in baseline | Same-ISO-week, 3-year-lookback baseline (ADR-10), not a naive rolling window |
| Thin COVID-period baseline | Documented limitation in MODEL_CARD.md — 2020 baseline uses only 1 prior year, not 3 (ADR-10) |
| PMI correlation too weak | Minimum viable result is p < 0.05 at any lag (ADR-13). One re-check pass of wind correction/baseline is allowed; beyond that, ship the honest null result — do not keep iterating chasing significance. See [validation.md](validation.md) |
| PMI multiple comparisons | 7 lags tested, only the best reported — disclosed explicitly in MODEL_CARD.md via n_lags_tested (ADR-13), not silently presented as a single test. See [validation.md](validation.md) |
| ROI coverage threshold excludes too many days | Report actual low_coverage=True fraction once real data exists (ADR-09) — a check, not an assumption |

All ADR references above resolve in [architecture_decisions.md](architecture_decisions.md).
