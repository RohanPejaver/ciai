"""Tests for src/signal.py.

Small synthetic frames only, never real downloaded data (testing_strategy.md).

The ADR-20 exclusions are asserted here *directly* — raster.py's tests were
explicitly labelled characterisation placeholders for exactly these, because
they could only observe the property that makes the rule hold, not the rule.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.signal import (
    ANOMALY_DAILY_COLUMNS,
    CIAI_DAILY_COLUMNS,
    SignalError,
    build_ciai_score,
    compute_anomaly,
    compute_baseline,
    save_anomaly_daily,
    save_ciai_daily,
    summarize_coverage,
)


def _no2(rows: list[tuple[str, str, float, bool]]) -> pd.DataFrame:
    """Build a no2_daily-shaped frame from (date, roi_id, no2_mean, gap)."""
    return pd.DataFrame(
        {
            "date": pd.to_datetime([r[0] for r in rows]),
            "roi_id": [r[1] for r in rows],
            "no2_mean": [r[2] for r in rows],
            "gap": [r[3] for r in rows],
            "no2_pixel_count": [0 if r[3] else 100 for r in rows],
            "qa_pass_rate": [np.nan if r[3] else 0.9 for r in rows],
        }
    )


def _anomaly(rows: list[tuple[str, str, float, float]]) -> pd.DataFrame:
    """Build a corrected-anomaly frame from (date, roi, wind_corrected, qa)."""
    return pd.DataFrame(
        {
            "date": pd.to_datetime([r[0] for r in rows]),
            "roi_id": [r[1] for r in rows],
            "wind_corrected_anomaly": [r[2] for r in rows],
            "qa_pass_rate": [r[3] for r in rows],
        }
    )


# --- compute_baseline --------------------------------------------------------


def test_baseline_is_the_median_of_prior_same_week_years() -> None:
    # Same ISO week across 2019/2020/2021, scored in 2022.
    rows = [
        ("2019-01-09", "BTH", 1.0, False),
        ("2020-01-08", "BTH", 2.0, False),
        ("2021-01-13", "BTH", 6.0, False),
        ("2022-01-12", "BTH", 99.0, False),
    ]
    out = compute_baseline(_no2(rows), 3).set_index("date")
    assert out.loc["2022-01-12", "baseline"] == pytest.approx(2.0)
    assert out.loc["2022-01-12", "baseline_years_used"] == 3


def test_baseline_excludes_the_observations_own_year() -> None:
    # The 2022 value (99.0) must not enter its own baseline (ADR-23): with it
    # the median of [1, 2, 6, 99] would be 4.0, without it the median of
    # [1, 2, 6] is 2.0.
    rows = [
        ("2019-01-09", "BTH", 1.0, False),
        ("2020-01-08", "BTH", 2.0, False),
        ("2021-01-13", "BTH", 6.0, False),
        ("2022-01-12", "BTH", 99.0, False),
    ]
    out = compute_baseline(_no2(rows), 3).set_index("date")
    assert out.loc["2022-01-12", "baseline"] == pytest.approx(2.0)
    assert out.loc["2022-01-12", "baseline"] != pytest.approx(4.0)


def test_baseline_excludes_interpolated_rows() -> None:
    # ADR-20's baseline rule, asserted directly: the 2020 row is a
    # reconstruction and must not set the baseline for 2022. With it the median
    # of [1, 500, 6] is 6.0; without it the median of [1, 6] is 3.5.
    rows = [
        ("2019-01-09", "BTH", 1.0, False),
        ("2020-01-08", "BTH", 500.0, True),
        ("2021-01-13", "BTH", 6.0, False),
        ("2022-01-12", "BTH", 99.0, False),
    ]
    out = compute_baseline(_no2(rows), 3).set_index("date")
    assert out.loc["2022-01-12", "baseline"] == pytest.approx(3.5)
    assert out.loc["2022-01-12", "baseline_years_used"] == 2


def test_baseline_years_used_counts_only_observed_years() -> None:
    rows = [
        ("2019-01-09", "BTH", 1.0, False),
        ("2020-01-08", "BTH", 2.0, True),
        ("2021-01-13", "BTH", 3.0, True),
        ("2022-01-12", "BTH", 9.0, False),
    ]
    out = compute_baseline(_no2(rows), 3).set_index("date")
    assert out.loc["2022-01-12", "baseline_years_used"] == 1


def test_baseline_respects_the_lookback_window() -> None:
    # 2018 is outside a 3-year window from 2022 and must not contribute.
    rows = [
        ("2018-01-10", "BTH", 1000.0, False),
        ("2019-01-09", "BTH", 1.0, False),
        ("2020-01-08", "BTH", 2.0, False),
        ("2021-01-13", "BTH", 6.0, False),
        ("2022-01-12", "BTH", 9.0, False),
    ]
    out = compute_baseline(_no2(rows), 3).set_index("date")
    assert out.loc["2022-01-12", "baseline"] == pytest.approx(2.0)
    assert out.loc["2022-01-12", "baseline_years_used"] == 3


def test_baseline_is_computed_per_roi_independently() -> None:
    rows = [
        ("2019-01-09", "BTH", 1.0, False),
        ("2019-01-09", "YRD", 100.0, False),
        ("2020-01-08", "BTH", 5.0, False),
        ("2020-01-08", "YRD", 500.0, False),
    ]
    out = compute_baseline(_no2(rows), 3).set_index(["roi_id", "date"])
    assert out.loc[("BTH", "2020-01-08"), "baseline"] == pytest.approx(1.0)
    assert out.loc[("YRD", "2020-01-08"), "baseline"] == pytest.approx(100.0)


def test_baseline_is_nan_with_no_prior_years() -> None:
    out = compute_baseline(_no2([("2019-01-09", "BTH", 1.0, False)]), 3)
    assert np.isnan(out.loc[0, "baseline"])
    assert out.loc[0, "baseline_years_used"] == 0


def test_baseline_does_not_mix_iso_weeks() -> None:
    rows = [
        ("2019-01-09", "BTH", 1.0, False),  # ISO week 2
        ("2019-03-06", "BTH", 50.0, False),  # ISO week 10
        ("2020-01-08", "BTH", 9.0, False),  # ISO week 2
    ]
    out = compute_baseline(_no2(rows), 3).set_index("date")
    assert out.loc["2020-01-08", "baseline"] == pytest.approx(1.0)


@pytest.mark.parametrize("bad", [0, -1, True, 2.5, "3"])
def test_baseline_rejects_an_invalid_lookback(bad: object) -> None:
    with pytest.raises(ValueError, match="lookback_years"):
        compute_baseline(_no2([("2019-01-09", "BTH", 1.0, False)]), bad)


def test_baseline_requires_the_gap_column() -> None:
    # Without gap there is no way to honour ADR-20's exclusion, so failing is
    # the only safe behaviour.
    frame = _no2([("2019-01-09", "BTH", 1.0, False)]).drop(columns=["gap"])
    with pytest.raises(SignalError, match="gap"):
        compute_baseline(frame, 3)


# --- compute_anomaly ---------------------------------------------------------


def test_anomaly_is_relative_deviation() -> None:
    rows = [("2019-01-09", "BTH", 2.0, False), ("2020-01-08", "BTH", 3.0, False)]
    base = compute_baseline(_no2(rows), 3)
    out = compute_anomaly(_no2(rows), base, lookback_years=3).set_index("date")
    # baseline 2.0, observed 3.0 -> +0.5
    assert out.loc["2020-01-08", "anomaly_score"] == pytest.approx(0.5)


def test_anomaly_flags_low_confidence_baselines() -> None:
    rows = [("2019-01-09", "BTH", 2.0, False), ("2020-01-08", "BTH", 3.0, False)]
    base = compute_baseline(_no2(rows), 3)
    out = compute_anomaly(_no2(rows), base, lookback_years=3).set_index("date")
    # Only one prior year available against a 3-year lookback (ADR-10).
    assert bool(out.loc["2020-01-08", "low_confidence_baseline"]) is True


def test_anomaly_not_flagged_when_full_lookback_available() -> None:
    rows = [
        ("2019-01-09", "BTH", 1.0, False),
        ("2020-01-08", "BTH", 2.0, False),
        ("2021-01-13", "BTH", 3.0, False),
        ("2022-01-12", "BTH", 4.0, False),
    ]
    base = compute_baseline(_no2(rows), 3)
    out = compute_anomaly(_no2(rows), base, lookback_years=3).set_index("date")
    assert bool(out.loc["2022-01-12", "low_confidence_baseline"]) is False


@pytest.mark.parametrize("baseline_value", [0.0, -1.0e-5])
def test_anomaly_is_nan_for_a_non_positive_baseline(baseline_value: float) -> None:
    # A zero denominator is undefined and a negative one inverts the sign, so a
    # drop would read as a rise. TROPOMI does return slightly negative columns
    # over clean regions, so this is a real case (ADR-23).
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-01-08"]),
            "roi_id": ["BTH"],
            "no2_mean": [1.0],
            "baseline": [baseline_value],
            "baseline_years_used": [3],
        }
    )
    out = compute_anomaly(frame, frame, lookback_years=3)
    assert np.isnan(out.loc[0, "anomaly_score"])


def test_anomaly_is_nan_when_baseline_missing() -> None:
    rows = [("2019-01-09", "BTH", 1.0, False)]
    base = compute_baseline(_no2(rows), 3)
    out = compute_anomaly(_no2(rows), base, lookback_years=3)
    assert np.isnan(out.loc[0, "anomaly_score"])


@pytest.mark.parametrize("bad", [0, -1, True, 2.5])
def test_anomaly_rejects_an_invalid_lookback(bad: object) -> None:
    rows = [("2019-01-09", "BTH", 1.0, False)]
    base = compute_baseline(_no2(rows), 3)
    with pytest.raises(ValueError, match="lookback_years"):
        compute_anomaly(_no2(rows), base, lookback_years=bad)


# --- build_ciai_score --------------------------------------------------------


def test_ciai_is_the_equal_weighted_mean_of_qualifying_rois() -> None:
    df = _anomaly(
        [
            ("2020-02-01", "BTH", 1.0, 0.9),
            ("2020-02-01", "YRD", 3.0, 0.8),
        ]
    )
    out = build_ciai_score(df, 0.6, 2)
    assert out.loc[0, "ciai_score"] == pytest.approx(2.0)
    assert out.loc[0, "roi_count"] == 2
    assert bool(out.loc[0, "low_coverage"]) is False


def test_ciai_excludes_rois_below_the_pass_rate_threshold() -> None:
    df = _anomaly(
        [
            ("2020-02-01", "BTH", 1.0, 0.9),
            ("2020-02-01", "YRD", 99.0, 0.3),
            ("2020-02-01", "PRD", 3.0, 0.7),
        ]
    )
    out = build_ciai_score(df, 0.6, 2)
    assert out.loc[0, "ciai_score"] == pytest.approx(2.0)
    assert out.loc[0, "roi_count"] == 2


def test_ciai_excludes_interpolated_roi_days() -> None:
    # ADR-20, asserted directly rather than via NaN comparison semantics: the
    # interpolated ROI carries qa_pass_rate NaN and must not vote, even though
    # it has a wind_corrected_anomaly value.
    df = _anomaly(
        [
            ("2020-02-01", "BTH", 1.0, 0.9),
            ("2020-02-01", "YRD", 3.0, 0.9),
            ("2020-02-01", "PRD", 999.0, np.nan),
        ]
    )
    out = build_ciai_score(df, 0.6, 2)
    assert out.loc[0, "roi_count"] == 2
    assert out.loc[0, "ciai_score"] == pytest.approx(2.0)


def test_ciai_exclusion_survives_a_filled_pass_rate_column() -> None:
    # If a future refactor filled qa_pass_rate, the NaN comparison would stop
    # protecting us. This documents that the *value* is what disqualifies:
    # a filled 0.0 still fails the threshold.
    df = _anomaly([("2020-02-01", "BTH", 1.0, 0.9), ("2020-02-01", "YRD", 999.0, 0.0)])
    out = build_ciai_score(df, 0.6, 1)
    assert out.loc[0, "roi_count"] == 1
    assert out.loc[0, "ciai_score"] == pytest.approx(1.0)


def test_ciai_flags_low_coverage_below_the_minimum() -> None:
    df = _anomaly([("2020-02-01", "BTH", 1.0, 0.9), ("2020-02-01", "YRD", 2.0, 0.2)])
    out = build_ciai_score(df, 0.6, 2)
    assert out.loc[0, "roi_count"] == 1
    assert bool(out.loc[0, "low_coverage"]) is True


def test_ciai_keeps_dates_where_nothing_qualified() -> None:
    df = _anomaly([("2020-02-01", "BTH", 1.0, 0.9), ("2020-02-02", "BTH", 2.0, 0.1)])
    out = build_ciai_score(df, 0.6, 1).set_index("date")
    assert len(out) == 2
    assert out.loc["2020-02-02", "roi_count"] == 0
    assert np.isnan(out.loc["2020-02-02", "ciai_score"])
    assert bool(out.loc["2020-02-02", "low_coverage"]) is True


def test_ciai_requires_the_wind_corrected_column() -> None:
    # ADR-04 makes wind correction non-negotiable; silently falling back to the
    # uncorrected anomaly would ship the confounded index it forbids.
    df = _anomaly([("2020-02-01", "BTH", 1.0, 0.9)]).rename(
        columns={"wind_corrected_anomaly": "anomaly_score"}
    )
    with pytest.raises(SignalError, match="wind_corrected_anomaly"):
        build_ciai_score(df, 0.6, 2)


def test_ciai_schema_and_dtypes() -> None:
    out = build_ciai_score(_anomaly([("2020-02-01", "BTH", 1.0, 0.9)]), 0.6, 1)
    assert list(out.columns) == list(CIAI_DAILY_COLUMNS)
    assert out["roi_count"].dtype == "int64"
    assert out["ciai_score"].dtype == "float64"
    assert out["low_coverage"].dtype == bool


@pytest.mark.parametrize("bad", [0.0, 1.5, -0.1, "0.6", 1])
def test_ciai_rejects_an_invalid_threshold(bad: object) -> None:
    with pytest.raises(ValueError, match="roi_qa_pass_rate_threshold"):
        build_ciai_score(_anomaly([("2020-02-01", "BTH", 1.0, 0.9)]), bad, 2)


@pytest.mark.parametrize("bad", [0, -1, True, 2.5])
def test_ciai_rejects_an_invalid_minimum(bad: object) -> None:
    with pytest.raises(ValueError, match="min_rois_for_coverage"):
        build_ciai_score(_anomaly([("2020-02-01", "BTH", 1.0, 0.9)]), 0.6, bad)


def test_ciai_rejects_unimplemented_weights() -> None:
    with pytest.raises(ValueError, match="reserved"):
        build_ciai_score(
            _anomaly([("2020-02-01", "BTH", 1.0, 0.9)]), 0.6, 1, weights={"BTH": 1.0}
        )


# --- summarize_coverage: the two fractions must stay separate ----------------


def test_coverage_reports_gap_and_low_coverage_as_distinct_keys() -> None:
    anomaly = _anomaly(
        [("2020-02-01", "BTH", 1.0, 0.9), ("2020-02-01", "YRD", 2.0, np.nan)]
    )
    ciai = build_ciai_score(anomaly, 0.6, 2)
    summary = summarize_coverage(anomaly, ciai)

    assert "gap_fraction" in summary and "low_coverage_fraction" in summary
    assert summary["gap_fraction"] == pytest.approx(0.5)
    assert summary["low_coverage_fraction"] == pytest.approx(1.0)
    # Distinct numbers, never merged into one "coverage" figure (ADR-20).
    assert summary["gap_fraction"] != summary["low_coverage_fraction"]


def test_coverage_fractions_diverge_high_gaps_but_good_coverage() -> None:
    # The divergence case ADR-20 warns about: many interpolated ROI-days, yet
    # every date still has two observed ROIs clearing the threshold. A single
    # merged "coverage" number would misreport this as degraded; tracked
    # separately, it reads correctly as good coverage with a gap problem.
    rows = []
    for day in ("2020-02-01", "2020-02-02", "2020-02-03"):
        rows.append((day, "BTH", 1.0, 0.9))  # observed
        rows.append((day, "YRD", 2.0, 0.9))  # observed
        rows.append((day, "PRD", 5.0, np.nan))  # interpolated
        rows.append((day, "SX", 5.0, np.nan))  # interpolated
    anomaly = _anomaly(rows)
    ciai = build_ciai_score(anomaly, 0.6, 2)
    summary = summarize_coverage(anomaly, ciai)

    assert summary["gap_fraction"] == pytest.approx(0.5)  # half of all ROI-days
    assert summary["low_coverage_fraction"] == pytest.approx(0.0)  # none flagged
    assert not ciai["low_coverage"].any()
    assert (ciai["roi_count"] == 2).all()


def test_coverage_attributes_low_coverage_dates_by_cause() -> None:
    # One date is fully unobserved; another is observed but below threshold.
    # The remedies differ (download more scenes vs revisit the threshold), so
    # the split must be reported, not just the total.
    anomaly = _anomaly(
        [
            ("2020-02-01", "BTH", 1.0, np.nan),
            ("2020-02-01", "YRD", 1.0, np.nan),
            ("2020-02-02", "BTH", 1.0, 0.3),
            ("2020-02-02", "YRD", 1.0, 0.2),
        ]
    )
    ciai = build_ciai_score(anomaly, 0.6, 2)
    summary = summarize_coverage(anomaly, ciai)

    assert summary["low_coverage_dates_all_interpolated"] == 1
    assert summary["low_coverage_dates_below_threshold"] == 1


def test_coverage_counts_are_reported_alongside_fractions() -> None:
    anomaly = _anomaly([("2020-02-01", "BTH", 1.0, 0.9)])
    ciai = build_ciai_score(anomaly, 0.6, 1)
    summary = summarize_coverage(anomaly, ciai)
    assert summary["n_roi_days"] == 1
    assert summary["n_dates"] == 1


# --- save_anomaly_daily / save_ciai_daily ------------------------------------


def _full_anomaly_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-02-01", "2020-02-02"]),
            "roi_id": ["BTH", "BTH"],
            "anomaly_score": [0.1, 0.2],
            "wind_corrected_anomaly": [0.05, 0.15],
            # Persisted since ADR-29 — model.build_features' only wind source.
            "wind_speed_ms": [3.2, 4.8],
            "holiday_flag": [False, True],
            "qa_pass_rate": [0.9, 0.8],
            "low_confidence_baseline": [False, True],
        }
    )


def test_save_anomaly_writes_the_documented_schema(tmp_path: Path) -> None:
    dest = tmp_path / "anomaly_daily.parquet"
    save_anomaly_daily(_full_anomaly_frame(), dest)
    loaded = pd.read_parquet(dest)
    assert list(loaded.columns) == list(ANOMALY_DAILY_COLUMNS)
    assert len(loaded) == 2


def test_save_anomaly_rejects_a_missing_column(tmp_path: Path) -> None:
    frame = _full_anomaly_frame().drop(columns=["holiday_flag"])
    with pytest.raises(SignalError, match="holiday_flag"):
        save_anomaly_daily(frame, tmp_path / "x.parquet")


def test_save_anomaly_rejects_duplicate_keys(tmp_path: Path) -> None:
    frame = pd.concat([_full_anomaly_frame().head(1)] * 2, ignore_index=True)
    with pytest.raises(SignalError, match="uniqueness"):
        save_anomaly_daily(frame, tmp_path / "x.parquet")


def test_save_anomaly_leaves_no_temp_file(tmp_path: Path) -> None:
    save_anomaly_daily(_full_anomaly_frame(), tmp_path / "a.parquet")
    assert list(tmp_path.glob("*.tmp")) == []


def test_save_anomaly_survives_an_interrupted_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ADR-11: a Colab session dying mid-write must not corrupt the canonical
    # artifact every later stage reads.
    dest = tmp_path / "anomaly_daily.parquet"
    save_anomaly_daily(_full_anomaly_frame(), dest)
    original = pd.read_parquet(dest)

    def _boom(self: pd.DataFrame, target: object, **kwargs: object) -> None:
        Path(str(target)).write_bytes(b"half-written")
        raise OSError("session reset mid-write")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", _boom)
    with pytest.raises(OSError):
        save_anomaly_daily(_full_anomaly_frame().assign(anomaly_score=9.9), dest)

    monkeypatch.undo()
    pd.testing.assert_frame_equal(pd.read_parquet(dest), original)
    assert list(tmp_path.glob("*.tmp")) == []


def test_save_ciai_writes_the_documented_schema(tmp_path: Path) -> None:
    dest = tmp_path / "ciai_daily.parquet"
    ciai = build_ciai_score(_anomaly([("2020-02-01", "BTH", 1.0, 0.9)]), 0.6, 1)
    save_ciai_daily(ciai, dest)
    assert list(pd.read_parquet(dest).columns) == list(CIAI_DAILY_COLUMNS)


def test_save_ciai_rejects_a_missing_column(tmp_path: Path) -> None:
    ciai = build_ciai_score(_anomaly([("2020-02-01", "BTH", 1.0, 0.9)]), 0.6, 1)
    with pytest.raises(SignalError, match="roi_count"):
        save_ciai_daily(ciai.drop(columns=["roi_count"]), tmp_path / "x.parquet")


def test_save_ciai_rejects_duplicate_dates(tmp_path: Path) -> None:
    ciai = build_ciai_score(_anomaly([("2020-02-01", "BTH", 1.0, 0.9)]), 0.6, 1)
    with pytest.raises(SignalError, match="uniqueness"):
        save_ciai_daily(
            pd.concat([ciai] * 2, ignore_index=True), tmp_path / "x.parquet"
        )


def test_save_ciai_survives_an_interrupted_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = tmp_path / "ciai_daily.parquet"
    ciai = build_ciai_score(_anomaly([("2020-02-01", "BTH", 1.0, 0.9)]), 0.6, 1)
    save_ciai_daily(ciai, dest)
    original = pd.read_parquet(dest)

    def _boom(self: pd.DataFrame, target: object, **kwargs: object) -> None:
        Path(str(target)).write_bytes(b"half-written")
        raise OSError("session reset mid-write")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", _boom)
    with pytest.raises(OSError):
        save_ciai_daily(ciai.assign(ciai_score=9.9), dest)

    monkeypatch.undo()
    pd.testing.assert_frame_equal(pd.read_parquet(dest), original)
    assert list(tmp_path.glob("*.tmp")) == []


def test_coverage_does_not_count_a_clouded_day_as_unobserved() -> None:
    # ADR-26, found on real data: a fully-clouded ROI-day has qa_pass_rate 0.0,
    # not NaN — it WAS observed. Attributing it to "nothing was downloaded"
    # would inflate a bucket whose remedy (download more scenes) cannot help.
    anomaly = _anomaly(
        [
            ("2020-02-01", "BTH", 1.0, 0.0),  # observed, fully clouded
            ("2020-02-01", "YRD", 1.0, 0.0),  # observed, fully clouded
            ("2020-02-02", "BTH", 1.0, np.nan),  # never observed
            ("2020-02-02", "YRD", 1.0, np.nan),  # never observed
        ]
    )
    ciai = build_ciai_score(anomaly, 0.6, 2)
    summary = summarize_coverage(anomaly, ciai)

    # Both dates are low coverage, but for different reasons.
    assert summary["low_coverage_fraction"] == pytest.approx(1.0)
    assert summary["low_coverage_dates_all_interpolated"] == 1
    assert summary["low_coverage_dates_below_threshold"] == 1
    # Only the genuinely unobserved rows count toward the gap fraction.
    assert summary["gap_fraction"] == pytest.approx(0.5)


def test_coverage_ignores_a_gap_column_that_disagrees_with_pass_rate() -> None:
    # raster.flag_and_interpolate_gaps sets gap=True on clouded rows too, which
    # is correct for its own purpose (baseline exclusion) but wrong here.
    anomaly = _anomaly(
        [("2020-02-01", "BTH", 1.0, 0.0), ("2020-02-01", "YRD", 1.0, 0.0)]
    ).assign(gap=True)
    ciai = build_ciai_score(anomaly, 0.6, 2)
    summary = summarize_coverage(anomaly, ciai)

    assert summary["gap_fraction"] == pytest.approx(0.0)
    assert summary["low_coverage_dates_below_threshold"] == 1


def test_coverage_discloses_thin_baseline_share() -> None:
    # ADR-28: every extreme anomaly in the pilot sat on a single prior year, and
    # build_ciai_score does not filter on low_confidence_baseline — so the share
    # must be visible rather than inferred.
    anomaly = _anomaly(
        [("2020-02-01", "BTH", 1.0, 0.9), ("2020-02-01", "YRD", 2.0, 0.9)]
    ).assign(
        anomaly_score=[5.68, 0.42],
        low_confidence_baseline=[True, False],
    )
    ciai = build_ciai_score(anomaly, 0.6, 2)
    summary = summarize_coverage(anomaly, ciai)

    assert summary["low_confidence_fraction"] == pytest.approx(0.5)
    assert summary["extreme_anomaly_count"] == 1
    # Reported as distinct keys, never folded into the coverage fractions.
    assert summary["gap_fraction"] != summary["low_confidence_fraction"]


def test_coverage_thin_baseline_keys_absent_data_are_zero() -> None:
    anomaly = _anomaly([("2020-02-01", "BTH", 1.0, 0.9)])
    ciai = build_ciai_score(anomaly, 0.6, 1)
    summary = summarize_coverage(anomaly, ciai)
    assert summary["low_confidence_fraction"] == 0.0
    assert summary["extreme_anomaly_count"] == 0
