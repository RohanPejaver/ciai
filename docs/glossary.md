# Glossary

> **Purpose:** Fast term → authoritative-source lookup. Pure index — every entry is a pointer, not a restated definition.
> **Audience:** AI agents (or humans) needing a quick definition without a full read of the owning document.
> **Read when:** An unfamiliar term appears in a task.
> **Depends on:** All other documents (this is a derived index with no original content of its own — it must be checked for staleness whenever a source document's terminology changes)
> **Depended on by:** All other documents, as a lookup aid (not a structural dependency)

## Table of Contents
A–C · D–L · M–P · Q–Z (alphabetical, no separate sections — table below)

---

| Term | Defined in |
|---|---|
| `anomaly_score` | [module_specifications.md](module_specifications.md) `signal.compute_anomaly`; algorithm in [architecture_decisions.md](architecture_decisions.md) ADR-10 |
| Atomic write | [architecture_decisions.md](architecture_decisions.md) ADR-11 |
| Baseline (same-ISO-week) | [architecture_decisions.md](architecture_decisions.md) ADR-10 |
| Batch loop (`run_batch_loop`) | [module_specifications.md](module_specifications.md) `src/acquisition.py`; sequence and why it moved to `src/` in [architecture_decisions.md](architecture_decisions.md) ADR-40 |
| Binomial significance test | [architecture_decisions.md](architecture_decisions.md) ADR-12; function in [module_specifications.md](module_specifications.md) `model.compute_binomial_significance` |
| Bonferroni correction | [architecture_decisions.md](architecture_decisions.md) ADR-13 |
| Boundary layer height | [architecture_decisions.md](architecture_decisions.md) ADR-04 |
| CDS (Climate Data Store) | [module_specifications.md](module_specifications.md) `src/auth.py`, `src/correction.py` |
| CDSE (Copernicus Data Space Ecosystem) | [module_specifications.md](module_specifications.md) `src/acquisition.py`; rate limit in [data_pipeline.md](data_pipeline.md) |
| Collapse (partials → daily) | [architecture_decisions.md](architecture_decisions.md) ADR-36; function in [module_specifications.md](module_specifications.md) `raster.collapse_partials` |
| CIAI score | [module_specifications.md](module_specifications.md) `signal.build_ciai_score`; weighting rule in [architecture_decisions.md](architecture_decisions.md) ADR-09 |
| Directional accuracy | [architecture_decisions.md](architecture_decisions.md) ADR-12; function in [module_specifications.md](module_specifications.md) `model.evaluate_directional_accuracy` |
| ERA5 | [architecture_decisions.md](architecture_decisions.md) ADR-04 |
| Forecast horizon (`forecast_horizon_days`) | [architecture_decisions.md](architecture_decisions.md) ADR-31; the two models in [machine_learning.md](machine_learning.md) |
| Gap flag (`gap`) | [data_pipeline.md](data_pipeline.md) Phase 1; interpolation rule in [architecture_decisions.md](architecture_decisions.md) ADR-08 |
| GEE (Google Earth Engine) | [module_specifications.md](module_specifications.md) `src/auth.py` |
| Golden Week | [architecture_decisions.md](architecture_decisions.md) ADR-05 |
| Idempotent (download) | [module_specifications.md](module_specifications.md) `acquisition.download_scene` |
| ISO week | [architecture_decisions.md](architecture_decisions.md) ADR-10 |
| Lead-lag | [validation.md](validation.md) |
| LNY (Lunar New Year) | [architecture_decisions.md](architecture_decisions.md) ADR-05 |
| `low_confidence_baseline` | [architecture_decisions.md](architecture_decisions.md) ADR-10; schema in [data_pipeline.md](data_pipeline.md) |
| `low_coverage` | [architecture_decisions.md](architecture_decisions.md) ADR-09 |
| Manifest (`acquired_scenes.parquet`) | [architecture_decisions.md](architecture_decisions.md) ADR-36, amending ADR-15; schema in [data_pipeline.md](data_pipeline.md) |
| May Day | [architecture_decisions.md](architecture_decisions.md) ADR-05 |
| Minimum testable N (`minimum_testable_n`) | [architecture_decisions.md](architecture_decisions.md) ADR-35 (231 for 0.58/0.01); function in [module_specifications.md](module_specifications.md) `model.minimum_testable_n` |
| MODEL_CARD.md | [machine_learning.md](machine_learning.md) |
| OFFL (Offline product) | [architecture_decisions.md](architecture_decisions.md) ADR-08 |
| Partials (`no2_partials.parquet`) | [architecture_decisions.md](architecture_decisions.md) ADR-36; schema in [data_pipeline.md](data_pipeline.md) |
| Persistence baseline | [architecture_decisions.md](architecture_decisions.md) ADR-12; function in [module_specifications.md](module_specifications.md) `model.compute_persistence_baseline` |
| PMI (NBS / Caixin) | [module_specifications.md](module_specifications.md) `validation.load_pmi`; usage in [validation.md](validation.md); which series gates in [architecture_decisions.md](architecture_decisions.md) ADR-33 |
| Pre-registered series (PMI) | [architecture_decisions.md](architecture_decisions.md) ADR-33; methodology in [validation.md](validation.md) |
| `qa_pass_rate` | [data_pipeline.md](data_pipeline.md) Phase 1; thresholds in [architecture_decisions.md](architecture_decisions.md) ADR-08/09 |
| Random baseline | [architecture_decisions.md](architecture_decisions.md) ADR-12 |
| Robustness check (PMI) | [architecture_decisions.md](architecture_decisions.md) ADR-33 |
| Sequencing tests (call-order) | [testing_strategy.md](testing_strategy.md); rationale in [architecture_decisions.md](architecture_decisions.md) ADR-40 |
| ROI (Region of Interest) | [configuration.md](configuration.md) |
| SHAP | [module_specifications.md](module_specifications.md) `model.compute_shap`; rationale in [architecture_decisions.md](architecture_decisions.md) ADR-06 |
| Stopping rule, Phase 3 | [architecture_decisions.md](architecture_decisions.md) ADR-35 — three outcomes, ACCEPTED 2026-08-21 |
| Stopping rule, Phase 4 | [architecture_decisions.md](architecture_decisions.md) ADR-13 |
| Target (model) | [architecture_decisions.md](architecture_decisions.md) ADR-32; definition in [machine_learning.md](machine_learning.md) |
| Underpowered (Phase 3 outcome 3) | [architecture_decisions.md](architecture_decisions.md) ADR-35 |
| TFT (Temporal Fusion Transformer) | [architecture_decisions.md](architecture_decisions.md) ADR-06 |
| TROPOMI | [project_overview.md](project_overview.md); QA threshold in [architecture_decisions.md](architecture_decisions.md) ADR-08 |
| `wind_corrected_anomaly` | [module_specifications.md](module_specifications.md) `correction.apply_wind_correction`; rationale in [architecture_decisions.md](architecture_decisions.md) ADR-04 |
| `wind_speed_ms` | [module_specifications.md](module_specifications.md) `correction.fetch_era5_wind`; why it is persisted in [architecture_decisions.md](architecture_decisions.md) ADR-29 |
| `xgboost_params` | [configuration.md](configuration.md) key inventory; rationale in [architecture_decisions.md](architecture_decisions.md) ADR-31 |
