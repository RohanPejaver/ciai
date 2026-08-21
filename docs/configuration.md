# Configuration

> **Purpose:** Single source of truth for all configurable/external inputs — the 4 ROIs, the shared data contracts (`roi` dict shape, date string format), the full `model_params.yaml` key inventory, and credentials.
> **Audience:** Anyone touching config or credentials; anyone implementing a function that takes a `roi` or a date string.
> **Read when:** Setting up `.env`; adding or changing any config value; implementing a function whose signature includes `roi: dict` or a date parameter.
> **Depends on:** [architecture_decisions.md](architecture_decisions.md) (each threshold's rationale lives there)
> **Depended on by:** [module_specifications.md](module_specifications.md), [data_pipeline.md](data_pipeline.md), [machine_learning.md](machine_learning.md), [validation.md](validation.md)

## Table of Contents
- [The 4 ROIs](#the-4-rois)
- [Data Contracts](#data-contracts)
- [`config/model_params.yaml` Key Inventory](#configmodel_paramsyaml-key-inventory)
- [Credentials](#credentials-never-commit)

---

## The 4 ROIs

Defined in `config/roi_definitions.yaml`. Reproduced here for fast context.

| ID | Name | Bounding Box (min_lon, min_lat, max_lon, max_lat) | Primary Sector |
|---|---|---|---|
| `BTH` | Beijing-Tianjin-Hebei | (114.0, 38.5, 118.0, 41.0) | Steel, cement, coal power |
| `YRD` | Yangtze River Delta | (119.5, 29.5, 122.5, 32.5) | Manufacturing, auto, electronics |
| `PRD` | Pearl River Delta | (112.5, 22.0, 115.0, 23.5) | Electronics, export manufacturing |
| `SX` | Shanxi-Inner Mongolia | (110.0, 37.0, 114.0, 40.5) | Coal mining, coal power |

**Why 4 not 12:** Full pipeline must work end-to-end before expanding. These 4 cover the largest NO₂ signatures in China and span heavy industry (BTH, SX), light manufacturing (YRD), and export electronics (PRD). ROI expansion is a future enhancement, not a current task. See [architecture_decisions.md](architecture_decisions.md) ADR-03.

## Data Contracts

- **`roi: dict`** — mirrors `roi_definitions.yaml` and the ROI table above exactly: `{"id": str, "name": str, "min_lon": float, "min_lat": float, "max_lon": float, "max_lat": float, "primary_sector": str}`. This is the only shape passed as `roi` anywhere in `src/` — see [module_specifications.md](module_specifications.md) for every function that takes it.
- **Date strings** — every `date`, `date_start`, `date_end` parameter typed as `str` in [module_specifications.md](module_specifications.md) is `"YYYY-MM-DD"`, UTC. Once loaded into a DataFrame, dates are `pandas.Timestamp` per [coding_standards.md](coding_standards.md)'s Data rules.
- **`scene: dict`** — one Sentinel-5P product, as returned by `acquisition.query_scenes` and consumed by `acquisition.download_scene`: `{"id": str, "name": str, "date": str, "download_url": str, "content_length": int}`. `id` is the CDSE product UUID, `name` the product filename (which is also the local filename under `data/raw/`), `date` the UTC sensing-start date in `"YYYY-MM-DD"` form, `download_url` the CDSE OData endpoint serving the bytes, and `content_length` the product's size in bytes from the catalogue — added by ADR-36 so a batch can be sized before it is downloaded. `content_length` is an *additional* field: `download_scene` neither needs nor requires it, so hand-built scene dicts remain valid.

## `config/model_params.yaml` Key Inventory

```yaml
roi_qa_pass_rate_threshold: 0.6      # ADR-09 — ROI-day inclusion in composite
min_rois_for_coverage: 2             # ADR-09 — low_coverage flag
max_gap_interpolation_days: 3        # ADR-08
baseline_lookback_years: 3           # ADR-10
lny_window_days: 8                   # ADR-05
golden_week_window_days: 4           # ADR-05
may_day_window_days: 3               # ADR-05
min_wind_correction_pass_fraction: 0.75   # implementation_roadmap.md Phase 2 gate
min_wind_correction_observations: 30  # ADR-24 — min paired points before an ROI's OLS fit is trusted
test_start_date: "2023-01-01"        # ADR-12 context
lag_days: [7, 14, 28]                # model.py build_features
rolling_mean_days: [7, 28]           # model.py build_features
rolling_min_periods_fraction: 0.5    # ADR-38 — min observations per rolling window
forecast_horizon_days: [7, 14]       # ADR-31 — the t+7 and t+14 models
xgboost_params:                      # ADR-31 — passed verbatim to XGBRegressor
  n_estimators: 300
  max_depth: 4
  learning_rate: 0.05
  subsample: 0.8
  colsample_bytree: 0.8
  min_child_weight: 5
  random_state: 42
min_directional_accuracy: 0.58       # ADR-12
binomial_significance_threshold: 0.01  # ADR-12
pmi_max_lag_months: 3                # validation.py
pmi_significance_threshold: 0.05     # ADR-13
pmi_preferred_significance: 0.01     # ADR-13
cdse_rate_limit_per_hour: 100        # acquisition.py backoff pacing — external fact, may change
acquisition_batch_scenes: 200        # ADR-36 — scenes per download/process/delete cycle
acquisition_free_space_margin_gib: 100  # ADR-36 — headroom kept free beyond each batch
acquisition_start_date: "2019-01-01"  # implementation_roadmap.md Phase 1 coverage floor
```

Every ADR pointer above resolves in [architecture_decisions.md](architecture_decisions.md).

`xgboost_params` is the one **nested mapping** in this file; every other key is a scalar, a list of positive integers, or a quoted date. It is validated as a non-empty mapping of string keys to numbers (`bool` rejected) and returned as an immutable `MappingProxyType`, then forwarded verbatim to `xgboost.XGBRegressor` — no CIAI logic reads its members individually, which is why adding a hyperparameter is a YAML edit alone ([architecture_decisions.md](architecture_decisions.md) ADR-31).

Two values are deliberately **not** in this file — see [coding_standards.md](coding_standards.md)'s magic-number exemption: the TROPOMI QA threshold (`0.75`, a named constant in `raster.py`) and the random-baseline accuracy (`0.5`, a named constant in `model.py`).

## Credentials (never commit)

```
# .env
CDSE_USERNAME=
CDSE_PASSWORD=
CDS_API_KEY=

GEE_PROJECT=      # optional — see below
```

Loaded via `python-dotenv` in `src/auth.py`. No notebook hardcodes credentials.

`load_env()` requires the first three and raises `EnvironmentError` naming the first missing one. `GEE_PROJECT` is **optional**: no pipeline module calls Earth Engine, so requiring it would block setup on an unused credential ([architecture_decisions.md](architecture_decisions.md) ADR-17). It appears in `auth.OPTIONAL_ENV_VARS` and is read only if a GEE-backed step is added.
