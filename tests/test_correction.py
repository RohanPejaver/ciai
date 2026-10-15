"""Tests for src/correction.py.

No network and no real ERA5 downloads: the CDS client is stubbed with a
synthetic netCDF file written to tmp_path (testing_strategy.md).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import netCDF4
import numpy as np
import pandas as pd
import pytest

from src.correction import (
    OVERPASS_HOURS_UTC,
    WindCorrectionError,
    apply_wind_correction,
    fetch_era5_wind,
)

ROI = {
    "id": "BTH",
    "name": "Beijing-Tianjin-Hebei",
    "min_lon": 114.0,
    "min_lat": 38.5,
    "max_lon": 118.0,
    "max_lat": 41.0,
    "primary_sector": "Steel, cement, coal power",
}
MIN_OBS = 30


def _anomaly(n: int, *, roi: str = "BTH", start: str = "2019-01-01") -> pd.DataFrame:
    dates = pd.date_range(start, periods=n, freq="D")
    return pd.DataFrame(
        {
            "date": dates,
            "roi_id": [roi] * n,
            "anomaly_score": np.linspace(-0.2, 0.2, n),
        }
    )


def _wind(
    dates: pd.DatetimeIndex, speeds: np.ndarray, roi: str = "BTH"
) -> pd.DataFrame:
    return pd.DataFrame(
        {"date": dates, "roi_id": [roi] * len(dates), "wind_speed_ms": speeds}
    )


def _linear_case(n: int = 60, slope: float = 0.05) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Anomaly that is exactly a linear function of wind, plus a level offset."""
    dates = pd.date_range("2019-01-01", periods=n, freq="D")
    rng = np.random.default_rng(0)
    speeds = rng.uniform(1.0, 9.0, n)
    level = 0.3
    anomaly = pd.DataFrame(
        {
            "date": dates,
            "roi_id": ["BTH"] * n,
            "anomaly_score": level + slope * speeds,
        }
    )
    return anomaly, _wind(dates, speeds)


# --- apply_wind_correction: the core behaviour -------------------------------


def test_correction_removes_the_wind_driven_variance() -> None:
    anomaly, wind = _linear_case()
    out = apply_wind_correction(anomaly, wind, min_observations=MIN_OBS)
    # Anomaly was purely wind-driven, so the corrected series must be flat.
    assert out["wind_corrected_anomaly"].std() == pytest.approx(0.0, abs=1e-9)


def test_correction_keeps_the_intercept() -> None:
    # ADR-24: literal OLS residuals would force the mean to exactly zero,
    # erasing the ROI's systematic deviation from baseline — real signal.
    anomaly, wind = _linear_case()
    out = apply_wind_correction(anomaly, wind, min_observations=MIN_OBS)
    expected_level = anomaly["anomaly_score"].mean()
    assert out["wind_corrected_anomaly"].mean() == pytest.approx(expected_level)
    assert out["wind_corrected_anomaly"].mean() != pytest.approx(0.0)


def test_correction_preserves_a_level_shift_such_as_covid() -> None:
    # A sustained drop must survive correction, or Phase 2's COVID check fails.
    n = 80
    dates = pd.date_range("2019-11-01", periods=n, freq="D")
    rng = np.random.default_rng(1)
    speeds = rng.uniform(1.0, 9.0, n)
    level = np.where(np.arange(n) >= 40, -0.5, 0.0)  # step down halfway
    anomaly = pd.DataFrame(
        {"date": dates, "roi_id": ["BTH"] * n, "anomaly_score": level + 0.05 * speeds}
    )
    out = apply_wind_correction(anomaly, _wind(dates, speeds), min_observations=MIN_OBS)
    before = out["wind_corrected_anomaly"].iloc[:40].mean()
    after = out["wind_corrected_anomaly"].iloc[40:].mean()
    assert after - before == pytest.approx(-0.5, abs=0.05)


def test_correction_is_fitted_per_roi() -> None:
    n = 60
    dates = pd.date_range("2019-01-01", periods=n, freq="D")
    rng = np.random.default_rng(2)
    speeds = rng.uniform(1.0, 9.0, n)
    frames, winds = [], []
    for roi, slope in (("BTH", 0.05), ("YRD", -0.08)):
        frames.append(
            pd.DataFrame(
                {
                    "date": dates,
                    "roi_id": [roi] * n,
                    "anomaly_score": slope * speeds,
                }
            )
        )
        winds.append(_wind(dates, speeds, roi))
    out = apply_wind_correction(
        pd.concat(frames, ignore_index=True),
        pd.concat(winds, ignore_index=True),
        min_observations=MIN_OBS,
    )
    # Opposite slopes must both be removed, not averaged into one fit.
    for roi in ("BTH", "YRD"):
        sub = out.loc[out["roi_id"] == roi, "wind_corrected_anomaly"]
        assert sub.std() == pytest.approx(0.0, abs=1e-9)


def test_correction_adds_the_column_signal_requires() -> None:
    anomaly, wind = _linear_case()
    out = apply_wind_correction(anomaly, wind, min_observations=MIN_OBS)
    assert "wind_corrected_anomaly" in out.columns
    assert out["wind_corrected_anomaly"].dtype == "float64"


# --- the minimum-observation bar and degenerate fits (ADR-24) ----------------


def test_too_few_observations_leaves_the_roi_uncorrected() -> None:
    # A slope from a handful of points is noise; applying it would inject
    # wind-shaped artefacts rather than removing them (ADR-24).
    anomaly, wind = _linear_case(n=10)
    out = apply_wind_correction(anomaly, wind, min_observations=MIN_OBS)
    pd.testing.assert_series_equal(
        out["wind_corrected_anomaly"],
        out["anomaly_score"].astype("float64"),
        check_names=False,
    )


def test_uncorrected_fallback_keeps_rows_rather_than_dropping_them() -> None:
    # Dropping would silently shrink coverage and confound ADR-09's gate.
    anomaly, wind = _linear_case(n=10)
    out = apply_wind_correction(anomaly, wind, min_observations=MIN_OBS)
    assert len(out) == len(anomaly)


def test_exactly_at_the_minimum_is_corrected() -> None:
    anomaly, wind = _linear_case(n=MIN_OBS)
    out = apply_wind_correction(anomaly, wind, min_observations=MIN_OBS)
    assert out["wind_corrected_anomaly"].std() == pytest.approx(0.0, abs=1e-9)


def test_zero_variance_wind_leaves_the_roi_uncorrected() -> None:
    # Slope is undefined with a constant predictor.
    n = 60
    dates = pd.date_range("2019-01-01", periods=n, freq="D")
    anomaly = _anomaly(n)
    out = apply_wind_correction(
        anomaly, _wind(dates, np.full(n, 4.0)), min_observations=MIN_OBS
    )
    pd.testing.assert_series_equal(
        out["wind_corrected_anomaly"],
        out["anomaly_score"].astype("float64"),
        check_names=False,
    )


# --- edge cases in wind speed ------------------------------------------------


def test_near_zero_wind_speeds_do_not_blow_up() -> None:
    # The correction never divides by wind speed — that hazard belongs to the
    # rejected "normalise NO2 by wind" formulation (ADR-24).
    n = 60
    dates = pd.date_range("2019-01-01", periods=n, freq="D")
    speeds = np.concatenate([np.full(30, 1e-9), np.linspace(1.0, 5.0, 30)])
    out = apply_wind_correction(
        _anomaly(n), _wind(dates, speeds), min_observations=MIN_OBS
    )
    assert np.isfinite(out["wind_corrected_anomaly"]).all()


def test_exactly_zero_wind_speed_is_handled() -> None:
    n = 60
    dates = pd.date_range("2019-01-01", periods=n, freq="D")
    speeds = np.concatenate([np.zeros(30), np.linspace(1.0, 5.0, 30)])
    out = apply_wind_correction(
        _anomaly(n), _wind(dates, speeds), min_observations=MIN_OBS
    )
    assert np.isfinite(out["wind_corrected_anomaly"]).all()


def test_rows_with_undefined_anomaly_emit_nan() -> None:
    # ADR-23 leaves anomaly_score NaN where the baseline is unusable; those
    # rows carry no information and must not be imputed into the fit.
    anomaly, wind = _linear_case()
    anomaly.loc[0:4, "anomaly_score"] = np.nan
    out = apply_wind_correction(anomaly, wind, min_observations=MIN_OBS)
    assert out["wind_corrected_anomaly"].iloc[:5].isna().all()
    assert out["wind_corrected_anomaly"].iloc[5:].notna().all()


def test_missing_wind_for_some_days_emits_nan_there() -> None:
    anomaly, wind = _linear_case()
    out = apply_wind_correction(
        anomaly, wind.iloc[5:].reset_index(drop=True), min_observations=MIN_OBS
    )
    assert out["wind_corrected_anomaly"].iloc[:5].isna().all()


def test_duplicate_wind_rows_do_not_multiply_the_anomaly_rows() -> None:
    anomaly, wind = _linear_case()
    doubled = pd.concat([wind, wind], ignore_index=True)
    out = apply_wind_correction(anomaly, doubled, min_observations=MIN_OBS)
    assert len(out) == len(anomaly)


# --- contract failures -------------------------------------------------------


@pytest.mark.parametrize("missing", ["date", "roi_id", "anomaly_score"])
def test_missing_anomaly_column_raises(missing: str) -> None:
    anomaly, wind = _linear_case()
    with pytest.raises(WindCorrectionError, match=missing):
        apply_wind_correction(
            anomaly.drop(columns=[missing]), wind, min_observations=MIN_OBS
        )


@pytest.mark.parametrize("missing", ["date", "roi_id", "wind_speed_ms"])
def test_missing_wind_column_raises(missing: str) -> None:
    anomaly, wind = _linear_case()
    with pytest.raises(WindCorrectionError, match=missing):
        apply_wind_correction(
            anomaly, wind.drop(columns=[missing]), min_observations=MIN_OBS
        )


@pytest.mark.parametrize("bad", [0, -1, True, 2.5])
def test_invalid_min_observations_raises(bad: object) -> None:
    anomaly, wind = _linear_case()
    with pytest.raises(ValueError, match="min_observations"):
        apply_wind_correction(anomaly, wind, min_observations=bad)


# --- fetch_era5_wind (stubbed CDS client) ------------------------------------


def _write_era5(path: Path, hours: int = 10, u: float = 3.0, v: float = 4.0) -> None:
    """Write a minimal ERA5-shaped netCDF with constant u/v components."""
    with netCDF4.Dataset(path, "w") as ds:
        ds.createDimension("valid_time", hours)
        ds.createDimension("latitude", 2)
        ds.createDimension("longitude", 2)
        t = ds.createVariable("valid_time", "i8", ("valid_time",))
        t.units = "seconds since 1970-01-01"
        # Two days x five overpass hours.
        base = pd.Timestamp("2019-01-01T02:00:00").value // 10**9
        t[:] = [base + 3600 * h + 86400 * (h // 5) for h in range(hours)]
        for name, value in (("u10", u), ("v10", v)):
            var = ds.createVariable(name, "f4", ("valid_time", "latitude", "longitude"))
            var[:] = np.full((hours, 2, 2), value, dtype="f4")


class _StubCDS:
    """Stands in for cdsapi.Client, recording the request it was given."""

    def __init__(self, writer: Any = None, fail: bool = False) -> None:
        self.requests: list[dict] = []
        self._writer = writer
        self._fail = fail

    def retrieve(self, dataset: str, request: dict, target: str) -> None:
        self.requests.append({"dataset": dataset, **request})
        if self._fail:
            raise RuntimeError("licence not accepted")
        if self._writer is not None:
            self._writer(Path(target))


def test_fetch_computes_scalar_wind_speed(tmp_path: Path) -> None:
    # u=3, v=4 -> speed 5 exactly, so the scalar reduction is checkable.
    client = _StubCDS(writer=lambda p: _write_era5(p, u=3.0, v=4.0))
    out = fetch_era5_wind(ROI, "2019-01-01", "2019-01-02", client)
    assert np.allclose(out["wind_speed_ms"].to_numpy(), 5.0)


def test_fetch_returns_the_documented_schema(tmp_path: Path) -> None:
    client = _StubCDS(writer=_write_era5)
    out = fetch_era5_wind(ROI, "2019-01-01", "2019-01-02", client)
    assert list(out.columns) == ["date", "roi_id", "wind_speed_ms"]
    assert out["wind_speed_ms"].dtype == "float64"
    assert set(out["roi_id"]) == {"BTH"}
    assert pd.api.types.is_datetime64_any_dtype(out["date"])


def test_fetch_aggregates_to_one_row_per_day(tmp_path: Path) -> None:
    client = _StubCDS(writer=lambda p: _write_era5(p, hours=10))
    out = fetch_era5_wind(ROI, "2019-01-01", "2019-01-02", client)
    assert out["date"].is_unique


def test_fetch_requests_only_the_overpass_hours(tmp_path: Path) -> None:
    # A 24h mean would dilute the causally relevant wind with hours that could
    # not have shaped the measured column (ADR-24).
    client = _StubCDS(writer=_write_era5)
    fetch_era5_wind(ROI, "2019-01-01", "2019-01-02", client)
    assert client.requests[0]["time"] == list(OVERPASS_HOURS_UTC)


def test_fetch_requests_the_roi_bounding_box(tmp_path: Path) -> None:
    client = _StubCDS(writer=_write_era5)
    fetch_era5_wind(ROI, "2019-01-01", "2019-01-02", client)
    # ERA5 area order is North/West/South/East.
    assert client.requests[0]["area"] == [41.0, 114.0, 38.5, 118.0]


def test_fetch_wraps_a_retrieval_failure(tmp_path: Path) -> None:
    client = _StubCDS(fail=True)
    with pytest.raises(WindCorrectionError, match="licence"):
        fetch_era5_wind(ROI, "2019-01-01", "2019-01-02", client)


# --- fetch_era5_wind chunking (ADR: CDS per-request cost limit) --------------


def test_fetch_splits_a_multi_year_range_at_year_boundaries(tmp_path: Path) -> None:
    # A single request spanning the full ~7.7-year acquisition window hit
    # CDS's cost limit live, 2026-09-08 -- every prior run only ever covered
    # the ~3-year pilot window, which happened to fit under it.
    client = _StubCDS(writer=_write_era5)
    fetch_era5_wind(ROI, "2019-06-15", "2021-03-10", client)
    dates = [r["date"] for r in client.requests]
    assert dates == [
        "2019-06-15/2019-12-31",
        "2020-01-01/2020-12-31",
        "2021-01-01/2021-03-10",
    ]


def test_fetch_concatenates_every_chunk(tmp_path: Path) -> None:
    # _write_era5 hands back fixed canned dates regardless of what was
    # requested (it doesn't inspect the request), so this checks that every
    # chunk's rows land in the concatenated output -- not their date values,
    # which only the real CDS service determines.
    client = _StubCDS(writer=lambda p: _write_era5(p, hours=10))
    out = fetch_era5_wind(ROI, "2019-12-30", "2020-01-02", client)
    assert len(client.requests) == 2
    assert len(out) == 4  # 2 rows/chunk (10 hours / 5-per-day) x 2 chunks


def test_fetch_within_one_year_makes_a_single_request(tmp_path: Path) -> None:
    client = _StubCDS(writer=_write_era5)
    fetch_era5_wind(ROI, "2019-01-01", "2019-12-31", client)
    assert len(client.requests) == 1


def test_fetch_reports_the_failing_chunk(tmp_path: Path) -> None:
    # A failure partway through a multi-year fetch must still name the ROI,
    # not swallow which chunk it was.
    client = _StubCDS(fail=True)
    with pytest.raises(WindCorrectionError, match="BTH"):
        fetch_era5_wind(ROI, "2019-06-15", "2021-03-10", client)


def test_fetch_rejects_an_inverted_date_range(tmp_path: Path) -> None:
    with pytest.raises(WindCorrectionError, match="must not precede"):
        fetch_era5_wind(ROI, "2019-12-31", "2019-01-01", _StubCDS())


def test_fetch_raises_when_no_file_is_produced(tmp_path: Path) -> None:
    with pytest.raises(WindCorrectionError, match="no data"):
        fetch_era5_wind(ROI, "2019-01-01", "2019-01-02", _StubCDS(writer=None))


def test_fetch_raises_when_wind_components_are_absent(tmp_path: Path) -> None:
    def _write_wrong(path: Path) -> None:
        with netCDF4.Dataset(path, "w") as ds:
            ds.createDimension("valid_time", 2)
            var = ds.createVariable("t2m", "f4", ("valid_time",))
            var[:] = np.array([1.0, 2.0], dtype="f4")

    with pytest.raises(WindCorrectionError, match="wind components"):
        fetch_era5_wind(ROI, "2019-01-01", "2019-01-02", _StubCDS(writer=_write_wrong))
