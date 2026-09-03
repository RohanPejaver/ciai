"""Tests for src/config.py — the single reader of config/*.yaml (ADR-14)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any, Callable

import pytest

from src.config import (
    ROI,
    ConfigError,
    ModelParams,
    load_model_params,
    load_rois,
)
from tests.conftest import VALID_MODEL_PARAMS, VALID_ROI

WriteYaml = Callable[..., Path]


# --- The shipped config matches the documented inventory ---------------------
# These two are the executable form of docs/configuration.md: they fail if the
# checked-in YAML and the documentation drift apart.


def test_shipped_model_params_match_documented_inventory() -> None:
    params = load_model_params()
    assert params == ModelParams(
        roi_qa_pass_rate_threshold=0.6,
        min_rois_for_coverage=2,
        max_gap_interpolation_days=3,
        baseline_lookback_years=3,
        lny_window_days=8,
        golden_week_window_days=4,
        may_day_window_days=3,
        min_wind_correction_pass_fraction=0.75,
        min_wind_correction_observations=30,
        test_start_date="2023-01-01",
        lag_days=(7, 14, 28),
        rolling_mean_days=(7, 28),
        rolling_min_periods_fraction=0.5,
        forecast_horizon_days=(7, 14),
        xgboost_params={
            "n_estimators": 300,
            "max_depth": 4,
            "learning_rate": 0.05,
            "subsample": 0.8,
            "colsample_bytree": 0.8,
            "min_child_weight": 5,
            "random_state": 42,
        },
        min_directional_accuracy=0.58,
        binomial_significance_threshold=0.01,
        pmi_max_lag_months=3,
        pmi_significance_threshold=0.05,
        pmi_preferred_significance=0.01,
        cdse_rate_limit_per_hour=100,
        acquisition_batch_scenes=200,
        acquisition_free_space_margin_gib=100,
        acquisition_start_date="2019-01-01",
    )


def test_shipped_rois_match_documented_bounding_boxes() -> None:
    rois = load_rois()
    assert list(rois) == ["BTH", "YRD", "PRD", "SX"]
    assert rois["SX"].as_dict() == {
        "id": "SX",
        "name": "Shanxi-Inner Mongolia",
        "min_lon": 110.0,
        "min_lat": 37.0,
        "max_lon": 114.0,
        "max_lat": 40.5,
        "primary_sector": "Coal mining, coal power",
    }


def test_config_paths_resolve_independently_of_cwd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # ADR-07: Colab's working directory is not the repository root.
    monkeypatch.chdir(tmp_path)
    assert load_model_params().baseline_lookback_years == 3
    assert len(load_rois()) == 4


# --- ModelParams loading -----------------------------------------------------


def test_list_valued_keys_become_tuples(write_yaml: WriteYaml) -> None:
    params = load_model_params(write_yaml(VALID_MODEL_PARAMS))
    assert params.lag_days == (7, 14, 28)
    assert params.rolling_mean_days == (7, 28)


def test_forecast_horizons_become_a_tuple(write_yaml: WriteYaml) -> None:
    params = load_model_params(write_yaml(VALID_MODEL_PARAMS))
    assert params.forecast_horizon_days == (7, 14)


def test_xgboost_params_load_verbatim_without_coercion(
    write_yaml: WriteYaml,
) -> None:
    # Forwarded straight to XGBRegressor, which needs genuine ints for
    # n_estimators and random_state — a blanket float() would break it.
    params = load_model_params(write_yaml(VALID_MODEL_PARAMS))
    assert dict(params.xgboost_params) == VALID_MODEL_PARAMS["xgboost_params"]
    assert isinstance(params.xgboost_params["n_estimators"], int)
    assert isinstance(params.xgboost_params["learning_rate"], float)


def test_xgboost_params_cannot_be_mutated_through_the_loaded_config(
    write_yaml: WriteYaml,
) -> None:
    # frozen=True only makes the field binding immutable; a plain dict would
    # still be editable in place, making a config edit an invisible
    # cross-module side effect (ADR-31, following the lag_days precedent).
    path = write_yaml(VALID_MODEL_PARAMS)
    params = load_model_params(path)
    with pytest.raises(TypeError):
        params.xgboost_params["max_depth"] = 99  # type: ignore[index]
    assert load_model_params(path).xgboost_params["max_depth"] == 4


def test_model_params_are_frozen(write_yaml: WriteYaml) -> None:
    params = load_model_params(write_yaml(VALID_MODEL_PARAMS))
    with pytest.raises(FrozenInstanceError):
        params.baseline_lookback_years = 5  # type: ignore[misc]


def test_missing_key_raises_naming_it(write_yaml: WriteYaml) -> None:
    incomplete = {k: v for k, v in VALID_MODEL_PARAMS.items() if k != "lny_window_days"}
    with pytest.raises(ConfigError, match="lny_window_days"):
        load_model_params(write_yaml(incomplete))


def test_unknown_key_raises_naming_it(write_yaml: WriteYaml) -> None:
    # A silently ignored extra key is how a renamed threshold stops taking
    # effect while still looking configured (ADR-14).
    extra = {**VALID_MODEL_PARAMS, "lny_window_dayz": 8}
    with pytest.raises(ConfigError, match="lny_window_dayz"):
        load_model_params(write_yaml(extra))


def test_missing_file_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_model_params(tmp_path / "absent.yaml")


def test_empty_file_raises_rather_than_attribute_error(tmp_path: Path) -> None:
    path = tmp_path / "empty.yaml"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ConfigError, match="top-level mapping"):
        load_model_params(path)


def test_malformed_yaml_raises_config_error(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("key: [unclosed\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="Malformed YAML"):
        load_model_params(path)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("roi_qa_pass_rate_threshold", 1.5),  # above 1
        ("roi_qa_pass_rate_threshold", 0.0),  # a 0 threshold disables the gate
        ("roi_qa_pass_rate_threshold", -0.1),
        ("roi_qa_pass_rate_threshold", "0.6"),  # string, not number
        ("min_directional_accuracy", True),  # bool is an int subclass in Python
        ("min_rois_for_coverage", 0),
        ("min_rois_for_coverage", -1),
        ("min_rois_for_coverage", 2.5),
        ("baseline_lookback_years", "3"),
        ("lag_days", []),  # empty feature list
        ("lag_days", [7, 0]),
        ("lag_days", [7, -14]),
        ("lag_days", 7),  # scalar, not a list
        ("acquisition_batch_scenes", 0),
        ("acquisition_batch_scenes", -1),
        ("acquisition_batch_scenes", 2.5),
        ("rolling_min_periods_fraction", 0.0),  # 0 disables the guard entirely
        ("rolling_min_periods_fraction", 1.5),
        ("rolling_min_periods_fraction", "0.5"),
        ("forecast_horizon_days", []),
        ("forecast_horizon_days", [7, 0]),
        ("forecast_horizon_days", [7, -14]),
        ("forecast_horizon_days", 7),  # scalar, not a list
        ("xgboost_params", {}),  # empty mapping configures nothing
        ("xgboost_params", {"max_depth": "4"}),  # non-numeric value
        ("xgboost_params", {"max_depth": True}),  # bool is an int subclass
        ("xgboost_params", [4, 5]),  # list, not a mapping
        ("test_start_date", "01-01-2023"),
        ("test_start_date", "2023-13-01"),
        ("test_start_date", "not-a-date"),
    ],
)
def test_out_of_range_or_wrong_type_raises(
    write_yaml: WriteYaml, key: str, value: Any
) -> None:
    with pytest.raises(ConfigError, match=key.split("_")[0]):
        load_model_params(write_yaml({**VALID_MODEL_PARAMS, key: value}))


def test_unquoted_date_is_rejected(tmp_path: Path) -> None:
    # Bare 2023-01-01 in YAML parses to datetime.date, not str. The quoted form
    # is canonical, per the date contract in docs/configuration.md.
    lines = [f"{k}: {v!r}" for k, v in VALID_MODEL_PARAMS.items()]
    text = "\n".join(lines).replace(
        "test_start_date: '2023-01-01'", "test_start_date: 2023-01-01"
    )
    path = tmp_path / "unquoted.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match="test_start_date"):
        load_model_params(path)


def test_every_model_params_field_has_a_validation_rule(
    write_yaml: WriteYaml,
) -> None:
    # Guards against a field added to the dataclass but to no rule group,
    # which would otherwise load unchecked.
    load_model_params(write_yaml(VALID_MODEL_PARAMS))


# --- ROI loading -------------------------------------------------------------


def test_rois_keyed_by_id_in_file_order(write_yaml: WriteYaml) -> None:
    second = {**VALID_ROI, "id": "YRD", "name": "Yangtze River Delta"}
    rois = load_rois(write_yaml({"rois": [VALID_ROI, second]}))
    assert list(rois) == ["BTH", "YRD"]
    assert isinstance(rois["BTH"], ROI)


def test_roi_as_dict_matches_data_contract(write_yaml: WriteYaml) -> None:
    rois = load_rois(write_yaml({"rois": [VALID_ROI]}))
    assert rois["BTH"].as_dict() == VALID_ROI


def test_duplicate_roi_id_raises(write_yaml: WriteYaml) -> None:
    with pytest.raises(ConfigError, match="duplicate"):
        load_rois(write_yaml({"rois": [VALID_ROI, {**VALID_ROI, "name": "Copy"}]}))


def test_empty_roi_list_raises(write_yaml: WriteYaml) -> None:
    with pytest.raises(ConfigError, match="non-empty list"):
        load_rois(write_yaml({"rois": []}))


def test_missing_roi_field_raises(write_yaml: WriteYaml) -> None:
    partial = {k: v for k, v in VALID_ROI.items() if k != "max_lat"}
    with pytest.raises(ConfigError, match="max_lat"):
        load_rois(write_yaml({"rois": [partial]}))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("min_lon", 118.0),  # equals max_lon — zero-width box
        ("min_lon", 119.0),  # exceeds max_lon — inverted box
        ("min_lat", 41.0),  # equals max_lat
        ("max_lat", 91.0),  # outside valid latitude
        ("min_lon", -181.0),  # outside valid longitude
        ("id", ""),
        ("name", "   "),
    ],
)
def test_invalid_roi_geometry_raises(
    write_yaml: WriteYaml, field: str, value: Any
) -> None:
    # An inverted box would otherwise surface far downstream as an empty clip,
    # indistinguishable from genuinely missing satellite data.
    with pytest.raises(ConfigError):
        load_rois(write_yaml({"rois": [{**VALID_ROI, field: value}]}))
