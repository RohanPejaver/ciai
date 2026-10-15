"""Tests for src/model.py.

No real CIAI data and no downloads: every fixture is a short synthetic series
built here, small enough that lag and rolling values can be checked against
numbers worked out by hand (testing_strategy.md).

The XGBoost tests train genuinely rather than stubbing the estimator — the fits
are a handful of trees on a few dozen rows, and a stub would verify only that
this module calls a mock, which is the one thing that cannot break.
"""

from __future__ import annotations

import pickle
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.model import (
    RANDOM_BASELINE_ACCURACY,
    ModelError,
    build_features,
    build_target,
    compare_baselines,
    compute_binomial_significance,
    compute_persistence_baseline,
    compute_shap,
    count_scored_rows,
    evaluate_directional_accuracy,
    load_model,
    minimum_testable_n,
    save_model,
    train_test_split_temporal,
    train_xgboost,
)

# Small enough to hand-compute; the shipped (7, 14, 28) windows would need a
# fixture longer than any assertion could be read against.
LAGS = (1, 2)
ROLLS = (2,)
# 1.0 keeps the small hand-computed fixtures below at pandas' old all-of-window
# behaviour, so their expected values stay readable. The fraction's real effect
# is exercised separately, further down.
MIN_FRAC = 1.0

XGB_PARAMS = {"n_estimators": 5, "max_depth": 2, "random_state": 42}


def _ciai(
    scores: list[float],
    *,
    start: str = "2020-01-01",
    low_coverage: list[bool] | None = None,
) -> pd.DataFrame:
    dates = pd.date_range(start, periods=len(scores), freq="D")
    return pd.DataFrame(
        {
            "date": dates,
            "ciai_score": scores,
            "roi_count": [4] * len(scores),
            "low_coverage": (
                [False] * len(scores) if low_coverage is None else low_coverage
            ),
        }
    )


def _anomaly(
    dates: pd.DatetimeIndex,
    *,
    wind: float = 3.0,
    holiday: bool = False,
) -> pd.DataFrame:
    """Two ROIs per date, matching the per-ROI anomaly_daily shape (ADR-29)."""
    return pd.DataFrame(
        {
            "date": np.repeat(dates, 2),
            "roi_id": ["BTH", "YRD"] * len(dates),
            "wind_speed_ms": [wind] * (2 * len(dates)),
            "holiday_flag": [holiday] * (2 * len(dates)),
        }
    )


def _features(
    ciai: pd.DataFrame, *, min_frac: float = MIN_FRAC, anomaly=None
) -> pd.DataFrame:
    return build_features(
        ciai,
        _anomaly(pd.DatetimeIndex(ciai["date"])) if anomaly is None else anomaly,
        lag_days=LAGS,
        rolling_mean_days=ROLLS,
        rolling_min_periods_fraction=min_frac,
    )


def _trainable(n: int = 120) -> pd.DataFrame:
    """A frame long enough to split, train, and explain."""
    rng = np.random.default_rng(0)
    frame = _features(_ciai(list(np.cumsum(rng.normal(0, 0.05, n)))))
    frame["target"] = build_target(frame, horizon_days=3)
    return frame


# --- build_features: the engineered columns ----------------------------------


def test_lag_and_rolling_features_match_hand_computed_values() -> None:
    out = _features(_ciai([1.0, 2.0, 3.0, 4.0, 5.0, 6.0]))
    # Rows 0-1 lose their lag_2 / roll_2 warm-up and are dropped, never filled.
    assert out["ciai_score"].tolist() == [3.0, 4.0, 5.0, 6.0]
    assert out["ciai_lag_1"].tolist() == [2.0, 3.0, 4.0, 5.0]
    assert out["ciai_lag_2"].tolist() == [1.0, 2.0, 3.0, 4.0]
    # rolling(2).mean() shifted one day: the window ends the day before.
    assert out["ciai_roll_2"].tolist() == [1.5, 2.5, 3.5, 4.5]


def test_rolling_window_never_includes_its_own_row() -> None:
    # The shift(1) is the whole point: roll_2 at row t averages t-2 and t-1.
    out = _features(_ciai([1.0, 2.0, 3.0, 100.0]))
    last = out.iloc[-1]
    assert last["ciai_score"] == 100.0
    assert last["ciai_roll_2"] == pytest.approx(2.5)  # mean(2, 3), not mean(3, 100)


def test_low_coverage_dates_are_excluded_from_the_feature_frame() -> None:
    flags = [False, False, False, True, False, False]
    out = _features(_ciai([1.0, 2.0, 3.0, 4.0, 5.0, 6.0], low_coverage=flags))
    assert pd.Timestamp("2020-01-04") not in set(out["date"])
    assert len(out) == 3


def test_low_coverage_removal_does_not_shift_what_a_lag_means() -> None:
    # Features are computed before the exclusion, so the surviving neighbour's
    # lag_1 still points at the excluded day's real value, not past it.
    flags = [False, False, False, True, False, False]
    out = _features(_ciai([1.0, 2.0, 3.0, 4.0, 5.0, 6.0], low_coverage=flags))
    row = out.loc[out["date"] == pd.Timestamp("2020-01-05")].iloc[0]
    assert row["ciai_lag_1"] == 4.0


def test_month_encoding_is_continuous_across_the_december_boundary() -> None:
    out = _features(_ciai([float(i) for i in range(400)], start="2019-06-01"))
    monthly = (
        out.assign(month=out["date"].dt.month)
        .groupby("month")[["month_sin", "month_cos"]]
        .first()
    )
    step = lambda a, b: float(  # noqa: E731 - local, single-expression helper
        np.hypot(
            monthly.loc[a, "month_sin"] - monthly.loc[b, "month_sin"],
            monthly.loc[a, "month_cos"] - monthly.loc[b, "month_cos"],
        )
    )
    # December sits next to January, not eleven units away from it.
    assert step(12, 1) == pytest.approx(step(1, 2))
    assert step(12, 1) == pytest.approx(step(6, 7))


def test_wind_and_holiday_are_aggregated_from_the_per_roi_table() -> None:
    ciai = _ciai([1.0, 2.0, 3.0, 4.0])
    anomaly = _anomaly(pd.DatetimeIndex(ciai["date"]), wind=5.0, holiday=True)
    # One ROI missing its ERA5 value must not erase the other ROI's reading.
    anomaly.loc[0, "wind_speed_ms"] = np.nan
    out = build_features(
        ciai,
        anomaly,
        lag_days=LAGS,
        rolling_mean_days=ROLLS,
        rolling_min_periods_fraction=MIN_FRAC,
    )
    assert out["wind_speed"].tolist() == [5.0, 5.0]
    assert out["holiday_flag"].tolist() == [True, True]


def test_feature_frame_keeps_date_and_reindexes_from_zero() -> None:
    out = _features(_ciai([1.0, 2.0, 3.0, 4.0, 5.0]))
    assert "date" in out.columns
    assert out.index.tolist() == list(range(len(out)))


@pytest.mark.parametrize(
    ("frame", "dropped", "expected"),
    [
        ("ciai", "ciai_score", "ciai_score"),
        ("ciai", "low_coverage", "low_coverage"),
        ("anomaly", "wind_speed_ms", "wind_speed_ms"),
        ("anomaly", "holiday_flag", "holiday_flag"),
    ],
)
def test_missing_input_column_raises_naming_it(
    frame: str, dropped: str, expected: str
) -> None:
    ciai = _ciai([1.0, 2.0, 3.0, 4.0])
    anomaly = _anomaly(pd.DatetimeIndex(ciai["date"]))
    if frame == "ciai":
        ciai = ciai.drop(columns=[dropped])
    else:
        anomaly = anomaly.drop(columns=[dropped])
    with pytest.raises(ModelError, match=expected):
        build_features(
            ciai,
            anomaly,
            lag_days=LAGS,
            rolling_mean_days=ROLLS,
            rolling_min_periods_fraction=MIN_FRAC,
        )


def test_duplicate_dates_raise_rather_than_producing_meaningless_lags() -> None:
    ciai = pd.concat([_ciai([1.0, 2.0, 3.0, 4.0])] * 2, ignore_index=True)
    with pytest.raises(ModelError, match="duplicate date"):
        build_features(
            ciai,
            _anomaly(pd.DatetimeIndex(ciai["date"].unique())),
            lag_days=LAGS,
            rolling_mean_days=ROLLS,
            rolling_min_periods_fraction=MIN_FRAC,
        )


@pytest.mark.parametrize("windows", [(), (0, 7), (-1,), (7, True), 7])
def test_invalid_window_specification_raises(windows: object) -> None:
    ciai = _ciai([1.0, 2.0, 3.0, 4.0])
    with pytest.raises(ValueError):
        build_features(
            ciai,
            _anomaly(pd.DatetimeIndex(ciai["date"])),
            lag_days=windows,  # type: ignore[arg-type]
            rolling_mean_days=ROLLS,
            rolling_min_periods_fraction=MIN_FRAC,
        )


# --- build_target: the ADR-32 change target ----------------------------------


def test_target_is_exactly_the_h_day_ahead_change_in_level() -> None:
    frame = _features(_ciai([1.0, 2.0, 4.0, 8.0, 16.0, 32.0]))
    # Surviving levels are [4, 8, 16, 32].
    target = build_target(frame, horizon_days=2)
    assert target.iloc[0] == pytest.approx(16.0 - 4.0)
    assert target.iloc[1] == pytest.approx(32.0 - 8.0)


def test_target_leaves_the_unrealized_tail_as_nan_rather_than_filling_it() -> None:
    frame = _features(_ciai([1.0, 2.0, 4.0, 8.0, 16.0, 32.0]))
    target = build_target(frame, horizon_days=2)
    assert target.iloc[-2:].isna().all()
    assert target.notna().sum() == len(frame) - 2


@pytest.mark.parametrize("horizon", [0, -7, 1.5, True, "7"])
def test_invalid_horizon_raises(horizon: object) -> None:
    frame = _features(_ciai([1.0, 2.0, 3.0, 4.0, 5.0]))
    with pytest.raises(ValueError, match="horizon_days"):
        build_target(frame, horizon_days=horizon)  # type: ignore[arg-type]


def _holed_features() -> pd.DataFrame:
    """Features whose dates have the real data's shape: low-coverage holes.

    build_features drops 2020-01-05 and 2020-01-06 (low coverage) after the
    lag warm-up drops 01-01 and 01-02, leaving 01-03, 01-04, 01-07 .. 01-10
    with levels 4, 8, 64, 128, 256, 512 (ADR-09, ADR-41).
    """
    low = [False] * 10
    low[4] = low[5] = True
    return _features(_ciai([float(2**i) for i in range(10)], low_coverage=low))


def test_target_horizon_is_calendar_days_not_rows() -> None:
    # A positional shift(-2) would pair 01-03 with 01-07, four days ahead. The
    # target is the change h *days* ahead (ADR-32), so 01-03 and 01-04, whose
    # day t+2 is a dropped low-coverage date, have no realized target (ADR-41).
    frame = _holed_features()
    assert frame["date"].dt.day.tolist() == [3, 4, 7, 8, 9, 10]
    target = build_target(frame, horizon_days=2)
    assert target.isna().tolist() == [True, True, False, False, True, True]
    assert target.iloc[2] == pytest.approx(256.0 - 64.0)
    assert target.iloc[3] == pytest.approx(512.0 - 128.0)


# --- train_test_split_temporal ----------------------------------------------


def test_split_is_chronological_with_no_overlap() -> None:
    frame = _trainable()
    frame_with_date = frame.copy()
    X_train, X_test, y_train, y_test = train_test_split_temporal(
        frame_with_date, "2020-03-01"
    )
    boundary = pd.Timestamp("2020-03-01")
    kept = frame.loc[frame["target"].notna()]
    assert len(X_train) == int((kept["date"] < boundary).sum())
    assert len(X_test) == int((kept["date"] >= boundary).sum())
    assert len(y_train) == len(X_train) and len(y_test) == len(X_test)


def test_every_training_date_strictly_precedes_every_test_date() -> None:
    # The direct form of "no shuffle": asserted on the dates themselves rather
    # than inferred from row counts. date is dropped from X, so the check runs
    # against the frame the split partitions.
    frame = _trainable()
    boundary = pd.Timestamp("2020-03-01")
    kept = frame.loc[frame["target"].notna()]
    train_dates = kept.loc[kept["date"] < boundary, "date"]
    test_dates = kept.loc[kept["date"] >= boundary, "date"]

    X_train, X_test, _, _ = train_test_split_temporal(frame, "2020-03-01")
    assert (len(X_train), len(X_test)) == (len(train_dates), len(test_dates))
    assert train_dates.max() < test_dates.min()


def test_split_excludes_date_and_target_but_keeps_the_level_as_an_input() -> None:
    X_train, _, _, _ = train_test_split_temporal(_trainable(), "2020-03-01")
    assert "date" not in X_train.columns
    assert "target" not in X_train.columns
    # The level at t is observed at t; the change target mean-reverts in it
    # (ADR-42).
    assert "ciai_score" in X_train.columns


def test_rows_without_a_realized_future_never_reach_either_side() -> None:
    frame = _trainable()
    X_train, X_test, _, _ = train_test_split_temporal(frame, "2020-03-01")
    assert len(X_train) + len(X_test) == int(frame["target"].notna().sum())


def test_empty_test_set_raises_naming_the_split_date_and_the_data_span() -> None:
    # The pilot's exact shape: data ends well before test_start_date. This is
    # the expected outcome on staged data, and it must never pass silently.
    n = 40
    frame = _features(_ciai([float(i) for i in range(n)], start="2019-01-29"))
    frame["target"] = build_target(frame, horizon_days=3)
    with pytest.raises(ModelError) as excinfo:
        train_test_split_temporal(frame, "2023-01-01")
    message = str(excinfo.value)
    assert "Temporal split at 2023-01-01 leaves the test set empty" in message
    assert "2019-01-31" in message  # actual span start, after the warm-up
    assert "do not lower test_start_date" in message


def test_empty_train_set_raises_distinctly_from_an_empty_test_set() -> None:
    frame = _trainable()
    with pytest.raises(ModelError, match="leaves the train set empty"):
        train_test_split_temporal(frame, "2019-01-01")


def test_split_with_no_defined_target_anywhere_raises() -> None:
    frame = _trainable()
    frame["target"] = np.nan
    with pytest.raises(ModelError, match="no rows with a defined target"):
        train_test_split_temporal(frame, "2020-03-01")


# --- train_xgboost -----------------------------------------------------------


def test_training_uses_the_supplied_hyperparameters_verbatim() -> None:
    # ADR-31: no hyperparameter is set, defaulted, or overridden in src/.
    X_train, _, y_train, _ = train_test_split_temporal(_trainable(), "2020-03-01")
    model = train_xgboost(X_train, y_train, XGB_PARAMS)
    assert model.n_estimators == XGB_PARAMS["n_estimators"]
    assert model.max_depth == XGB_PARAMS["max_depth"]
    assert model.random_state == XGB_PARAMS["random_state"]


def test_a_trained_model_predicts_one_value_per_test_row() -> None:
    X_train, X_test, y_train, _ = train_test_split_temporal(_trainable(), "2020-03-01")
    model = train_xgboost(X_train, y_train, XGB_PARAMS)
    assert model.predict(X_test).shape == (len(X_test),)


# --- directional accuracy ----------------------------------------------------


def test_perfectly_aligned_signs_score_one() -> None:
    y_true = pd.Series([0.5, -0.2, 0.3, -0.9])
    y_pred = pd.Series([9.0, -0.1, 0.001, -4.0])
    assert evaluate_directional_accuracy(y_true, y_pred) == 1.0


def test_perfectly_opposed_signs_score_zero() -> None:
    y_true = pd.Series([0.5, -0.2, 0.3])
    y_pred = pd.Series([-1.0, 0.4, -0.7])
    assert evaluate_directional_accuracy(y_true, y_pred) == 0.0


def test_zero_change_rows_leave_the_denominator_entirely() -> None:
    # A zero change has no direction, so it is neither a hit nor a miss —
    # scoring it either way would need an arbitrary tie-break (ADR-32).
    y_true = pd.Series([0.5, 0.0, 0.0, -0.2])
    y_pred = pd.Series([1.0, 1.0, -1.0, -1.0])
    assert count_scored_rows(y_true, y_pred) == 2
    assert evaluate_directional_accuracy(y_true, y_pred) == 1.0


def test_nan_rows_on_either_side_leave_the_denominator() -> None:
    y_true = pd.Series([0.5, np.nan, 0.3, -0.2])
    y_pred = pd.Series([1.0, 1.0, np.nan, -1.0])
    assert count_scored_rows(y_true, y_pred) == 2
    assert evaluate_directional_accuracy(y_true, y_pred) == 1.0


def test_a_prediction_of_exactly_zero_scores_as_a_miss() -> None:
    # The model was asked for a direction and declined to give one.
    y_true = pd.Series([0.5, -0.5])
    y_pred = pd.Series([0.0, -1.0])
    assert evaluate_directional_accuracy(y_true, y_pred) == 0.5


def test_an_empty_evaluation_raises_rather_than_reporting_zero() -> None:
    # A silent 0.0 would read as a catastrophic model, not an absent one.
    with pytest.raises(ModelError, match="undefined, not zero"):
        evaluate_directional_accuracy(pd.Series([0.0, 0.0]), pd.Series([1.0, 1.0]))


# --- baselines ---------------------------------------------------------------


def test_persistence_is_the_change_realized_over_the_last_h_days() -> None:
    # At t the most recent fully realized h-day change is level(t) - level(t-h),
    # i.e. the target dated t-h. Dates whose t-h is absent have none (ADR-41).
    frame = _holed_features()
    baseline = compute_persistence_baseline(frame, horizon_days=2)
    assert baseline.isna().tolist() == [True, True, True, True, False, False]
    assert baseline.iloc[4] == pytest.approx(256.0 - 64.0)
    assert baseline.iloc[5] == pytest.approx(512.0 - 128.0)


def test_persistence_never_reads_a_level_after_its_own_date() -> None:
    # The defect ADR-41 fixes: y_true.shift(1) for h=7 is level(t+6) - level(t-1),
    # six days of future. Corrupting every level after a row must leave that
    # row's persistence prediction unchanged.
    frame = _features(_ciai([float(i % 5) for i in range(30)]))
    baseline = compute_persistence_baseline(frame, horizon_days=7)
    cut = 20
    corrupted = frame.copy()
    corrupted.loc[cut + 1 :, "ciai_score"] = 999.0
    after = compute_persistence_baseline(corrupted, horizon_days=7)
    pd.testing.assert_series_equal(baseline.iloc[: cut + 1], after.iloc[: cut + 1])


def test_split_keeps_the_frame_index_so_frame_built_series_align_by_label() -> None:
    # The persistence baseline is built on the whole frame (its t-h may fall in
    # training), so the test rows must be addressable by the frame's labels.
    frame = _trainable()
    _, X_test, _, y_test = train_test_split_temporal(frame, "2020-03-01")
    assert X_test.index.equals(y_test.index)
    pd.testing.assert_series_equal(
        frame.loc[y_test.index, "target"], y_test, check_names=False
    )


def test_all_three_baselines_are_scored_on_one_identical_row_set() -> None:
    # Persistence loses its leading row; scoring the model over a row
    # persistence cannot reach would flatter it by exactly that row.
    y_true = pd.Series([0.5, -0.5, 0.5, -0.5, 0.5])
    persistence = y_true.shift(1)
    model = pd.Series([1.0, 1.0, 1.0, 1.0, 1.0])
    result = compare_baselines(y_true, model, persistence)

    scorable = y_true.iloc[1:]  # row 0 has no persistence prediction
    assert result["model_accuracy"] == pytest.approx(
        evaluate_directional_accuracy(scorable, model.iloc[1:])
    )
    assert result["persistence_accuracy"] == pytest.approx(
        evaluate_directional_accuracy(scorable, persistence.iloc[1:])
    )
    assert result["random_baseline_accuracy"] == RANDOM_BASELINE_ACCURACY


def test_compare_baselines_returns_the_three_adr_12_keys_plus_its_own_n() -> None:
    y_true = pd.Series([0.5, -0.5, 0.5, -0.5])
    result = compare_baselines(y_true, pd.Series([1.0] * 4), y_true.shift(1))
    assert set(result) == {
        "model_accuracy",
        "random_baseline_accuracy",
        "persistence_accuracy",
        "n_scored",
    }


def test_the_returned_n_matches_the_rows_the_accuracies_were_scored_on() -> None:
    # count_scored_rows(y_true, model) keeps the leading row that persistence
    # cannot reach, so pairing it with model_accuracy would test an accuracy
    # against a sample size that is not its own (ADR-38).
    y_true = pd.Series([0.5, -0.5, 0.5, -0.5, 0.5])
    model = pd.Series([1.0] * 5)
    result = compare_baselines(y_true, model, y_true.shift(1))
    assert result["n_scored"] == 4
    assert count_scored_rows(y_true, model) == 5


def test_compare_baselines_raises_when_nothing_is_jointly_scorable() -> None:
    y_true = pd.Series([0.0, 0.0, 0.0])
    with pytest.raises(ModelError, match="scorable by all three"):
        compare_baselines(y_true, pd.Series([1.0] * 3), pd.Series([1.0] * 3))


# --- binomial significance ---------------------------------------------------


def test_binomial_p_value_matches_a_hand_derived_case() -> None:
    # Ten of ten correct against a fair coin is exactly 0.5**10.
    assert compute_binomial_significance(1.0, 10) == pytest.approx(0.5**10)


def test_binomial_p_value_moves_when_n_moves_at_fixed_accuracy() -> None:
    # The executable form of ADR-12's "N must never be hardcoded": the same
    # accuracy is decisive on a long test set and meaningless on a short one.
    small = compute_binomial_significance(0.6, 20)
    large = compute_binomial_significance(0.6, 400)
    assert large < small
    assert small > 0.1 and large < 0.001


@pytest.mark.parametrize(
    ("accuracy", "n"),
    [(0.6, 0), (0.6, -5), (0.6, 2.5), (0.6, True), (1.5, 10), (-0.1, 10)],
)
def test_invalid_significance_arguments_raise(accuracy: float, n: object) -> None:
    with pytest.raises(ValueError):
        compute_binomial_significance(accuracy, n)  # type: ignore[arg-type]


# --- minimum testable n ------------------------------------------------------

# The shipped gate: min_directional_accuracy and binomial_significance_threshold
# from config/model_params.yaml. Passed explicitly here exactly as the notebook
# passes them (ADR-14) — the threshold is derived from these two, never stored.
GATE_ACCURACY = 0.58
GATE_ALPHA = 0.01
GATE_MINIMUM_N = 231


def test_minimum_testable_n_for_the_shipped_gate() -> None:
    # ADR-13's outcome 3 turns on this number: below 231 scored rows the
    # significance gate is unreachable at any model quality.
    assert minimum_testable_n(GATE_ACCURACY, GATE_ALPHA) == GATE_MINIMUM_N


def test_the_returned_n_is_a_real_boundary_not_an_arbitrary_hit() -> None:
    # Clears at 231, fails at 230 — so it is the *first* n that works, not
    # merely some n that happens to.
    assert compute_binomial_significance(GATE_ACCURACY, GATE_MINIMUM_N) < GATE_ALPHA
    assert (
        compute_binomial_significance(GATE_ACCURACY, GATE_MINIMUM_N - 1) >= GATE_ALPHA
    )


def test_the_naive_first_hit_would_be_wrong_because_p_is_not_monotonic() -> None:
    # successes = round(accuracy * n) makes the p-value sawtooth in n. The
    # first n that clears alpha is 213, but the test fails again above it, so
    # 213 is not a threshold and the function must not return it. This test
    # exists to fail loudly if anyone "simplifies" the scan to first-hit.
    naive_first_hit = 213
    assert compute_binomial_significance(GATE_ACCURACY, naive_first_hit) < GATE_ALPHA
    relapses = [
        n
        for n in range(naive_first_hit + 1, GATE_MINIMUM_N)
        if compute_binomial_significance(GATE_ACCURACY, n) >= GATE_ALPHA
    ]
    assert relapses, "expected the test to fail again above the naive first hit"
    assert minimum_testable_n(GATE_ACCURACY, GATE_ALPHA) > max(relapses)


def test_a_tighter_alpha_never_needs_fewer_rows() -> None:
    lenient = minimum_testable_n(GATE_ACCURACY, 0.05)
    standard = minimum_testable_n(GATE_ACCURACY, 0.01)
    strict = minimum_testable_n(GATE_ACCURACY, 0.001)
    assert lenient <= standard <= strict


def test_a_higher_accuracy_needs_fewer_rows() -> None:
    assert minimum_testable_n(0.70, GATE_ALPHA) < minimum_testable_n(
        GATE_ACCURACY, GATE_ALPHA
    )


@pytest.mark.parametrize("accuracy", [0.5, 0.4, 0.0, -0.1])
def test_an_accuracy_at_or_below_chance_raises(accuracy: float) -> None:
    # No n suffices: a coin flip never beats a coin flip.
    with pytest.raises(ValueError):
        minimum_testable_n(accuracy, GATE_ALPHA)


@pytest.mark.parametrize("alpha", [0.0, 1.0, -0.01, 1.5, True])
def test_an_alpha_outside_the_open_unit_interval_raises(alpha: object) -> None:
    with pytest.raises(ValueError):
        minimum_testable_n(GATE_ACCURACY, alpha)  # type: ignore[arg-type]


def test_nan_is_rejected_rather_than_silently_reaching_the_search_loop() -> None:
    # Every comparison against NaN is False, so it would otherwise slip past
    # both range checks and be caught only incidentally, several calls deep
    # into the search.
    with pytest.raises(ValueError, match="NaN"):
        minimum_testable_n(float("nan"), GATE_ALPHA)
    with pytest.raises(ValueError, match="NaN"):
        minimum_testable_n(GATE_ACCURACY, float("nan"))


# --- SHAP and persistence to disk --------------------------------------------


def test_shap_explanation_carries_the_training_feature_names() -> None:
    X_train, X_test, y_train, _ = train_test_split_temporal(_trainable(), "2020-03-01")
    model = train_xgboost(X_train, y_train, XGB_PARAMS)
    explanation = compute_shap(model, X_test)
    assert list(explanation.feature_names) == list(X_test.columns)
    assert explanation.values.shape == (len(X_test), X_test.shape[1])


def test_saved_model_round_trips_and_leaves_no_temp_file(tmp_path: Path) -> None:
    X_train, X_test, y_train, _ = train_test_split_temporal(_trainable(), "2020-03-01")
    model = train_xgboost(X_train, y_train, XGB_PARAMS)
    dest = tmp_path / "models" / "xgb_t3.pkl"

    save_model(model, dest)

    assert dest.exists()
    assert list(tmp_path.rglob("*.tmp")) == []
    with dest.open("rb") as handle:
        reloaded = pickle.load(handle)
    np.testing.assert_allclose(reloaded.predict(X_test), model.predict(X_test))


def test_load_model_round_trips_what_save_model_wrote(tmp_path: Path) -> None:
    X_train, X_test, y_train, _ = train_test_split_temporal(_trainable(), "2020-03-01")
    model = train_xgboost(X_train, y_train, XGB_PARAMS)
    dest = tmp_path / "xgb_t3.pkl"
    save_model(model, dest)
    np.testing.assert_allclose(load_model(dest).predict(X_test), model.predict(X_test))


def test_loading_an_absent_model_points_at_the_notebook_that_makes_it(
    tmp_path: Path,
) -> None:
    with pytest.raises(FileNotFoundError, match="03_ml_forecasting"):
        load_model(tmp_path / "absent.pkl")


# --- ADR-38: the feature-engineering defects ---------------------------------


def test_a_lag_reaches_back_by_calendar_day_not_by_non_null_position() -> None:
    # An unqualified date carries ciai_score = NaN but still occupies a row, so
    # a positional shift is a calendar shift. If lags ever counted only non-null
    # rows, ciai_lag_2 here would reach 1.0 instead of the NaN day's neighbour.
    ciai = _ciai([1.0, np.nan, 3.0, 4.0, 5.0, 6.0])
    out = _features(ciai)
    row = out.loc[out["date"] == pd.Timestamp("2020-01-05")].iloc[0]
    assert row["ciai_lag_1"] == 4.0  # 2020-01-04
    assert row["ciai_lag_2"] == 3.0  # 2020-01-03, not 1.0


def test_a_rolling_window_needs_exactly_min_periods_observations() -> None:
    # The ADR-38 defect in miniature: pandas does not count a NaN as an
    # observation, so the default min_periods demanded a run of qualifying days.
    # Jan-03 is unqualified. For Jan-05 the 2-day window covers Jan-03/Jan-04,
    # i.e. exactly one observation — while its lag_1 (Jan-04) is defined, so the
    # rolling window is the only thing that can drop the row.
    ciai = _ciai([1.0, 2.0, np.nan, 4.0, 5.0, 6.0])
    kwargs = dict(lag_days=(1,), rolling_mean_days=(2,))

    lenient = build_features(
        ciai,
        _anomaly(pd.DatetimeIndex(ciai["date"])),
        rolling_min_periods_fraction=0.5,  # ceil(2 * 0.5) = 1
        **kwargs,
    )
    fifth = lenient.loc[lenient["date"] == pd.Timestamp("2020-01-05")].iloc[0]
    assert fifth["ciai_roll_2"] == 4.0  # mean of [NaN, 4.0] over one observation

    strict = build_features(
        ciai,
        _anomaly(pd.DatetimeIndex(ciai["date"])),
        rolling_min_periods_fraction=1.0,  # both slots must be observed
        **kwargs,
    )
    assert pd.Timestamp("2020-01-05") not in set(strict["date"])


def test_realistic_qualification_yields_a_usable_feature_frame() -> None:
    """The regression test for the whole ADR-38 defect.

    At the ~70% date-qualification rate the acquisition is projected to
    produce, the shipped 28-day window with pandas' default ``min_periods``
    needs 28 *consecutive* qualifying days — probability 0.7**28 ~= 5e-5. Every
    rolling column was NaN, ``dropna`` removed every row, and the function
    returned nothing. This fails against the pre-ADR-38 code.
    """
    rng = np.random.default_rng(0)
    n = 1200
    qualifies = rng.random(n) < 0.70
    scores = np.where(qualifies, np.cumsum(rng.normal(0, 0.05, n)), np.nan)
    ciai = _ciai(list(scores), low_coverage=[not q for q in qualifies])

    out = build_features(
        ciai,
        _anomaly(pd.DatetimeIndex(ciai["date"])),
        lag_days=(7, 14, 28),
        rolling_mean_days=(7, 28),
        rolling_min_periods_fraction=0.5,
    )
    # 0.7 qualifying x 0.7**3 for the three lags ~= 24% of calendar dates.
    assert len(out) > 200, f"expected a usable frame, got {len(out)} rows"
    assert out["ciai_roll_28"].notna().all()
    assert out["ciai_roll_7"].notna().all()


def test_a_missing_date_row_raises_naming_the_gap() -> None:
    # The contiguity invariant the lag semantics rest on, now asserted.
    ciai = _ciai([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    holed = ciai.drop(index=3)  # removes 2020-01-04
    with pytest.raises(ModelError, match="not a contiguous daily range"):
        build_features(
            holed,
            _anomaly(pd.DatetimeIndex(ciai["date"])),
            lag_days=LAGS,
            rolling_mean_days=ROLLS,
            rolling_min_periods_fraction=MIN_FRAC,
        )
    with pytest.raises(ModelError, match="2020-01-04"):
        build_features(
            holed,
            _anomaly(pd.DatetimeIndex(ciai["date"])),
            lag_days=LAGS,
            rolling_mean_days=ROLLS,
            rolling_min_periods_fraction=MIN_FRAC,
        )


def test_a_date_missing_from_anomaly_df_is_dropped_not_marked_a_holiday() -> None:
    # NaN.astype("bool") is True, so the old coercion turned a failed lookup
    # into a holiday. The row must be dropped instead, as wind_speed already is.
    ciai = _ciai([1.0, 2.0, 3.0, 4.0, 5.0])
    dates = pd.DatetimeIndex(ciai["date"])
    partial = _anomaly(dates)
    partial = partial.loc[partial["date"] != pd.Timestamp("2020-01-04")]

    out = _features(ciai, anomaly=partial)
    assert pd.Timestamp("2020-01-04") not in set(out["date"])
    assert out["holiday_flag"].dtype == bool
    assert not out["holiday_flag"].any()


@pytest.mark.parametrize("fraction", [0.0, -0.1, 1.5, "0.5", True])
def test_an_invalid_min_periods_fraction_raises(fraction: object) -> None:
    ciai = _ciai([1.0, 2.0, 3.0, 4.0])
    with pytest.raises(ValueError, match="rolling_min_periods_fraction"):
        build_features(
            ciai,
            _anomaly(pd.DatetimeIndex(ciai["date"])),
            lag_days=LAGS,
            rolling_mean_days=ROLLS,
            rolling_min_periods_fraction=fraction,  # type: ignore[arg-type]
        )
