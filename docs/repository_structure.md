# Repository Structure

> **Purpose:** Physical file and directory layout — where things live, and where new code/config/tests belong.
> **Audience:** Anyone adding a new file to the repo.
> **Read when:** Before creating any new file.
> **Depends on:** [architecture.md](architecture.md) (for the logical grouping rationale behind this layout)
> **Depended on by:** [module_specifications.md](module_specifications.md), [configuration.md](configuration.md), [testing_strategy.md](testing_strategy.md)

## Table of Contents
- [Directory Tree](#directory-tree)
- [Decision Rule for New Code](#decision-rule-for-new-code)

---

## Directory Tree

Rule: **logic lives in `src/`, notebooks only call `src/`.**

```
src/
  config.py           ← The only reader of config/*.yaml; validates into frozen dataclasses (ADR-14)
  auth.py             ← Copernicus OAuth2, GEE, CDS authentication
  io_utils.py         ← Atomic parquet writes, shared by raster.py and signal.py (ADR-11)
  acquisition.py      ← Sentinel-5P CDSE query + download + idempotent resume
  raster.py           ← NetCDF4 parsing, ROI clipping, QA masking
  signal.py           ← Baseline, anomaly scoring, CIAI composite construction, coverage reporting
  correction.py       ← ERA5 wind correction (consumes signal.py's anomaly output — see architecture.md)
  calendar_utils.py   ← Chinese holiday calendar, Lunar New Year masking
  model.py            ← XGBoost training, SHAP values, baseline comparison (TFT is phase 3b, non-blocking)
  validation.py       ← PMI ingestion, cross-correlation, lead-lag stats
  viz.py               ← All Plotly chart factory functions

config/
  roi_definitions.yaml    ← 4 ROI bounding boxes (THE ONLY PLACE coordinates live) — see configuration.md
  model_params.yaml       ← All hyperparameters and thresholds (no magic numbers in code — see coding_standards.md) — full key inventory in configuration.md

notebooks/
  00_setup_and_auth.ipynb
  01_data_acquisition.ipynb
  02_signal_engineering.ipynb
  03_ml_forecasting.ipynb
  04_validation.ipynb
  05_dashboard.ipynb

scripts/              ← Manual, credential-requiring tools. Never run in CI.
  verify_live_cdse.py ← Re-checks ADR-16's live findings against the real CDSE API

.github/workflows/
  ci.yml              ← Python 3.12 pinned; installs from the lock, runs tests + Black,
                        and fails if requirements.lock drifts from pyproject.toml (ADR-22)

pyproject.toml        ← Dependency declarations — the single source of truth
requirements.lock     ← Compiled from pyproject.toml by uv. Install from THIS, not
                        from pyproject.toml directly (ADR-22)

data/                 ← GITIGNORED. Never commit.
  raw/                ← Downloaded .nc files (immutable while present, and
                        TRANSIENT — deleted per batch after reduction, ADR-36)
  processed/          ← .parquet outputs from each pipeline stage
    no2_partials.parquet   ← Phase 1 batch intermediate, additive sums (ADR-36)
    acquired_scenes.parquet ← Phase 1 manifest; owns resume/idempotency (ADR-36)
    no2_daily.parquet      ← Phase 1 output (per ROI-date), collapsed from partials
    anomaly_daily.parquet  ← Phase 2 output, per-ROI
    ciai_daily.parquet     ← Phase 2 output, composite
  external/           ← PMI CSVs, holiday calendars

outputs/              ← GITIGNORED. Generated figures and model artifacts.
  figures/
  models/

tests/                ← One test file per src/ module.
  conftest.py         ← Shared fixtures (tmp-path config files)
  test_config.py
  test_auth.py
  test_io_utils.py
  test_acquisition.py
  test_raster.py
  test_signal.py
  test_correction.py
  test_calendar_utils.py
  test_model.py
  test_validation.py
  test_viz.py
```

Exact schemas for the three `data/processed/` parquet files are in [data_pipeline.md](data_pipeline.md). Full `model_params.yaml` key inventory and the `roi`/date data contracts are in [configuration.md](configuration.md). Exact function signatures for every `src/` file are in [module_specifications.md](module_specifications.md).

## Decision Rule for New Code

- Business logic → `src/<relevant_module>.py`
- New constant or threshold → `config/` (unless it qualifies for the magic-number exemption — see [coding_standards.md](coding_standards.md))
- Visualization → `src/viz.py`
- Any notebook cell exceeding ~20 lines of logic → move to `src/`, import it
