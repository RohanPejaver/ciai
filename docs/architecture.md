# Architecture

> **Purpose:** System-level design — how the modules, notebooks, and data artifacts relate to each other. The logical view, as opposed to the physical file layout.
> **Audience:** Engineers or AI agents about to touch more than one module, or trying to understand how a change ripples through the pipeline.
> **Read when:** Before implementing anything that crosses module boundaries; before writing a notebook; before proposing a change to call order.
> **Depends on:** [project_overview.md](project_overview.md), [repository_structure.md](repository_structure.md)
> **Depended on by:** [data_pipeline.md](data_pipeline.md), [machine_learning.md](machine_learning.md), [validation.md](validation.md), [module_specifications.md](module_specifications.md)

## Table of Contents
- [Pipeline Stage Flow](#pipeline-stage-flow)
- [Notebook ↔ Phase Mapping](#notebook--phase-mapping)
- [Module Call Order](#module-call-order)
- [Data Flow](#data-flow)

---

## Pipeline Stage Flow

The end-to-end logical pipeline, independent of which file each function lives in:

```
auth
  → acquisition            (query + download .nc scenes)
    → raster                (parse, QA-mask, clip, extract ROI means)
      → signal.compute_anomaly       (baseline + anomaly_score)
        → correction.apply_wind_correction   (wind_corrected_anomaly)
          → signal.build_ciai_score          (composite CIAI score)
            → model                (features, XGBoost, SHAP, baselines)
              → validation          (PMI cross-correlation)
                → viz               (dashboard)
```

`calendar_utils` (holiday masking) is consumed alongside `signal.compute_anomaly`'s output rather than sitting in the linear chain — it produces `holiday_flag`, merged into the per-ROI anomaly table.

## Notebook ↔ Phase Mapping

| Notebook | Phase | Primary modules called |
|---|---|---|
| `00_setup_and_auth.ipynb` | Phase 0 — Setup | `auth.py` |
| `01_data_acquisition.ipynb` | Phase 1 — Data Acquisition | `acquisition.py`, `raster.py` |
| `02_signal_engineering.ipynb` | Phase 2 — Signal Engineering | `signal.py`, `correction.py`, `calendar_utils.py` |
| `03_ml_forecasting.ipynb` | Phase 3 — ML Forecasting | `model.py` |
| `04_validation.ipynb` | Phase 4 — Validation | `validation.py` |
| `05_dashboard.ipynb` | Phase 5 — Dashboard | `viz.py` |

Phase completion criteria for each of these live in [implementation_roadmap.md](implementation_roadmap.md); function-level detail for each module lives in [module_specifications.md](module_specifications.md).

Notebooks call `src/`; they do not orchestrate it. `01_data_acquisition.ipynb` is the case that used to blur this: its batch loop is now `acquisition.run_batch_loop`, and the notebook supplies config, paths, and a `token_provider` closure. `acquisition.run_batch_loop` is also the single place `acquisition.py` imports from `raster.py` (`build_scene_partials`, `append_partials`) — the batch cycle spans both modules by construction, and there is no cycle because `raster.py` imports neither.

## Module Call Order

The `src/` file listing order in [repository_structure.md](repository_structure.md) is conventional, **not** call order. In particular: `correction.py` consumes `signal.py`'s anomaly output, not raw NO₂ — the actual Phase 2 data dependency is `signal.compute_anomaly` → `correction.apply_wind_correction` → `signal.build_ciai_score`, despite `signal.py` being listed before `correction.py` in the repo tree.

Rationale for why the correction step operates on the anomaly rather than raw NO₂: see [architecture_decisions.md](architecture_decisions.md) ADR-04.

## Data Flow

```
data/raw/*.nc  (immutable)
  → data/processed/no2_partials.parquet → no2_daily.parquet          (Phase 1)
    → data/processed/anomaly_daily.parquet     (Phase 2, per-ROI)
    → data/processed/ciai_daily.parquet        (Phase 2, composite)
      → outputs/models/xgb_t7.pkl, xgb_t14.pkl (Phase 3)
      → outputs/figures/shap_summary.png       (Phase 3)
      → data/external/china_pmi.csv → outputs/figures/lead_lag.png  (Phase 4)
        → outputs/figures/dashboard.html       (Phase 5)
```

Exact schemas for each `.parquet` artifact live in [data_pipeline.md](data_pipeline.md).
