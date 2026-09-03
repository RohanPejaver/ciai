"""Shared fixtures. Tests use small synthetic config written to tmp_path,
never the real config/ files, except where a test deliberately asserts that
the shipped config matches docs/configuration.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import pytest
import yaml

VALID_MODEL_PARAMS: dict[str, Any] = {
    "roi_qa_pass_rate_threshold": 0.6,
    "min_rois_for_coverage": 2,
    "max_gap_interpolation_days": 3,
    "baseline_lookback_years": 3,
    "lny_window_days": 8,
    "golden_week_window_days": 4,
    "may_day_window_days": 3,
    "min_wind_correction_pass_fraction": 0.75,
    "min_wind_correction_observations": 30,
    "test_start_date": "2023-01-01",
    "lag_days": [7, 14, 28],
    "rolling_mean_days": [7, 28],
    "rolling_min_periods_fraction": 0.5,
    "forecast_horizon_days": [7, 14],
    "xgboost_params": {
        "n_estimators": 300,
        "max_depth": 4,
        "learning_rate": 0.05,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
        "min_child_weight": 5,
        "random_state": 42,
    },
    "min_directional_accuracy": 0.58,
    "binomial_significance_threshold": 0.01,
    "pmi_max_lag_months": 3,
    "pmi_significance_threshold": 0.05,
    "pmi_preferred_significance": 0.01,
    "cdse_rate_limit_per_hour": 100,
    "acquisition_batch_scenes": 200,
    "acquisition_free_space_margin_gib": 100,
    "acquisition_start_date": "2019-01-01",
}

VALID_ROI: dict[str, Any] = {
    "id": "BTH",
    "name": "Beijing-Tianjin-Hebei",
    "min_lon": 114.0,
    "min_lat": 38.5,
    "max_lon": 118.0,
    "max_lat": 41.0,
    "primary_sector": "Steel, cement, coal power",
}


@pytest.fixture(autouse=True)
def redirect_default_data_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Point the module-level default *write* paths at ``tmp_path``, every test.

    Redirects exactly two module-level defaults, both of which a ``path=None``
    call would otherwise resolve into the real ``data/`` tree:
    ``acquisition.DEFAULT_MANIFEST_PATH``
    (``data/processed/acquired_scenes.parquet``) and
    ``raster.DEFAULT_PARTIALS_PATH`` (``data/processed/no2_partials.parquet``).
    No test today calls a manifest- or partials-writing function without an
    explicit path; this fixture is what stops one written tomorrow from
    overwriting the real artefacts by omission. Autouse because the test that
    needs it is the one nobody thought to protect.

    **It is not a guard against deleting ``data/raw/``, and cannot be.**
    ``sweep_orphaned_scenes`` and ``delete_batch_files`` are the functions that
    unlink scene files, and both take ``dest_dir`` as a required positional
    argument with no default — there is no module-level path for this fixture
    to redirect. A test that passes a real directory to either one deletes from
    it regardless of this fixture. Keeping ``dest_dir`` inside ``tmp_path`` is
    each test's own responsibility.
    """
    monkeypatch.setattr(
        "src.acquisition.DEFAULT_MANIFEST_PATH",
        tmp_path / "acquired_scenes.parquet",
    )
    monkeypatch.setattr(
        "src.raster.DEFAULT_PARTIALS_PATH",
        tmp_path / "no2_partials.parquet",
    )


@pytest.fixture
def write_yaml(tmp_path: Path) -> Callable[[Any], Path]:
    """Return a helper that dumps an object to a temp YAML file and returns
    its path."""

    def _write(content: Any, name: str = "cfg.yaml") -> Path:
        path = tmp_path / name
        path.write_text(yaml.safe_dump(content), encoding="utf-8")
        return path

    return _write
