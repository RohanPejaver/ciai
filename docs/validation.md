# Validation

> **Purpose:** Phase 4 narrative — PMI ingestion, cross-correlation methodology, significance framing, the stopping rule, and the multiple-comparison disclosure requirement.
> **Audience:** Implementer of `validation.py`, AI agent working on Phase 4.
> **Read when:** Working on `validation.py`; writing the PMI section of MODEL_CARD.md.
> **Depends on:** [data_pipeline.md](data_pipeline.md) (`ciai_daily.parquet` schema), [module_specifications.md](module_specifications.md), [architecture_decisions.md](architecture_decisions.md) (ADR-13)
> **Depended on by:** [implementation_roadmap.md](implementation_roadmap.md), [machine_learning.md](machine_learning.md) (MODEL_CARD cross-references)

## Table of Contents
- [Phase 4 Overview](#phase-4-overview)

---

## Phase 4 Overview

`validation.load_pmi` ingests NBS and Caixin PMI CSVs from `data/external/china_pmi.csv` into a standardized monthly schema. `ciai_daily.parquet` (see [data_pipeline.md](data_pipeline.md)) is aggregated to monthly for comparison.

`compute_cross_correlation` tests Pearson r and p-value at each of 7 lags, `-pmi_max_lag_months` to `+pmi_max_lag_months` (config, `= 3` — see [configuration.md](configuration.md)). Beyond ±3 months the economic interpretation breaks down; see [architecture_decisions.md](architecture_decisions.md) ADR-13 for the full rationale on why ±3, not ±1.

**Significance framing (ADR-13):** the minimum bar to ship is `pmi_significance_threshold = 0.05`, not the originally weaker `0.10`. `pmi_preferred_significance = 0.01` is preferred, and doubles as an implicit multiple-comparison-aware bar given 7 lags are tested.

**Stopping rule:** if p ≥ 0.05 after one re-check pass of wind correction and the baseline window, ship the honest null result, documented in MODEL_CARD.md. Do not keep iterating past that one pass chasing significance — see ADR-13.

**Multiple-comparison disclosure:** `summarize_validation` returns `n_lags_tested` alongside `best_r`, `best_lag`, `p_value`, specifically so MODEL_CARD.md can disclose that the reported lag is the best of `n_lags_tested` tested, not a single pre-registered hypothesis. See [machine_learning.md](machine_learning.md)'s MODEL_CARD template, Known Limitations section, for exactly how this is worded.

Exact function signatures: [module_specifications.md](module_specifications.md) `src/validation.py`. Phase 4 completion criteria: [implementation_roadmap.md](implementation_roadmap.md). Related risk-register rows (PMI weak correlation, PMI multiple comparisons): [data_pipeline.md](data_pipeline.md) Known Failure Modes table.
