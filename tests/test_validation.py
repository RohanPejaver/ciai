"""Tests for src/validation.py.

No real PMI data: `data/external/china_pmi.csv` is user-supplied and must never
be invented, so every fixture here is a synthetic CSV written to tmp_path
(testing_strategy.md).

The lead/lag sign convention is the load-bearing assertion in this file. A
positive lag means CIAI *leads* PMI, and the project's entire leading-indicator
claim inverts if that is implemented backwards — so the convention is pinned by
constructing a series with a known lead and reading the answer back, not by
trusting the docstring.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.validation import (
    PMI_PLAUSIBLE_MAX,
    ValidationError,
    aggregate_ciai_monthly,
    compute_cross_correlation,
    find_lead_lag,
    load_pmi,
    summarize_validation,
)

MAX_LAG = 3  # pmi_max_lag_months as shipped in config/model_params.yaml.


def _write_pmi(
    tmp_path: Path,
    *,
    months: int = 24,
    nbs: list[float] | None = None,
    caixin: list[float] | None = None,
    dates: list[str] | None = None,
) -> Path:
    index = (
        pd.date_range("2019-01-01", periods=months, freq="MS").strftime("%Y-%m-%d")
        if dates is None
        else dates
    )
    frame = pd.DataFrame(
        {
            "date": index,
            "pmi_nbs": nbs if nbs is not None else np.linspace(48.0, 53.0, len(index)),
            "pmi_caixin": (
                caixin if caixin is not None else np.linspace(49.0, 52.0, len(index))
            ),
        }
    )
    path = tmp_path / "china_pmi.csv"
    frame.to_csv(path, index=False)
    return path


def _ciai_daily(
    values: list[float], start: str = "2019-01-01", low_coverage: bool = False
) -> pd.DataFrame:
    dates = pd.date_range(start, periods=len(values), freq="D")
    return pd.DataFrame(
        {
            "date": dates,
            "ciai_score": values,
            "roi_count": [4] * len(values),
            "low_coverage": [low_coverage] * len(values),
        }
    )


def _leading_pair(lead_months: int, n: int = 36) -> tuple[pd.Series, pd.Series]:
    """CIAI that leads PMI by exactly ``lead_months``: pmi[t] = ciai[t - lead]."""
    months = pd.date_range("2019-01-01", periods=n, freq="MS")
    rng = np.random.default_rng(7)
    signal = rng.normal(0.0, 1.0, n)
    ciai = pd.Series(signal, index=months, name="ciai_monthly")
    pmi = pd.Series(
        np.concatenate([np.full(lead_months, np.nan), signal[:-lead_months]]) + 50.0,
        index=months,
        name="pmi_nbs",
    ).dropna()
    return ciai, pmi


# --- load_pmi ----------------------------------------------------------------


def test_absent_pmi_file_raises_naming_the_path_and_its_provenance(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "china_pmi.csv"
    with pytest.raises(FileNotFoundError) as excinfo:
        load_pmi(missing)
    message = str(excinfo.value)
    assert str(missing) in message
    assert "user-supplied" in message
    # The pipeline must never be read as able to produce this file itself.
    assert "does not create, download, or synthesise it" in message


def test_pmi_loads_to_the_documented_schema(tmp_path: Path) -> None:
    frame = load_pmi(_write_pmi(tmp_path))
    assert list(frame.columns) == ["date", "pmi_nbs", "pmi_caixin"]
    assert frame["pmi_nbs"].dtype == "float64"
    assert frame["pmi_caixin"].dtype == "float64"
    assert (frame["date"].dt.day == 1).all()


def test_mid_month_dates_normalise_to_the_first_of_the_month(tmp_path: Path) -> None:
    path = _write_pmi(tmp_path, dates=["2019-01-17", "2019-02-28", "2019-03-05"])
    frame = load_pmi(path)
    assert frame["date"].tolist() == [
        pd.Timestamp("2019-01-01"),
        pd.Timestamp("2019-02-01"),
        pd.Timestamp("2019-03-01"),
    ]


@pytest.mark.parametrize("bad", [3.7, 150.0, -50.0, PMI_PLAUSIBLE_MAX + 0.1])
def test_out_of_range_pmi_values_raise(tmp_path: Path, bad: float) -> None:
    # A diffusion index cannot read 3.7 or 150 — that is a percent-change
    # column or a stray header, not a PMI.
    values = [50.0, 51.0, bad, 49.0]
    with pytest.raises(ValidationError, match="plausible PMI range"):
        load_pmi(_write_pmi(tmp_path, months=4, nbs=values))


def test_duplicate_months_raise(tmp_path: Path) -> None:
    path = _write_pmi(tmp_path, dates=["2019-01-01", "2019-01-15", "2019-02-01"])
    with pytest.raises(ValidationError, match="duplicate month"):
        load_pmi(path)


def test_missing_pmi_column_raises_naming_it(tmp_path: Path) -> None:
    path = _write_pmi(tmp_path)
    pd.read_csv(path).drop(columns=["pmi_caixin"]).to_csv(path, index=False)
    with pytest.raises(ValidationError, match="pmi_caixin"):
        load_pmi(path)


# --- aggregate_ciai_monthly --------------------------------------------------


def test_monthly_aggregate_is_the_mean_of_each_calendar_month() -> None:
    daily = _ciai_daily([float(i) for i in range(1, 32)])  # January 2019
    monthly = aggregate_ciai_monthly(daily)
    assert monthly.index.tolist() == [pd.Timestamp("2019-01-01")]
    assert monthly.iloc[0] == pytest.approx(16.0)  # mean(1..31)


def test_low_coverage_days_do_not_pull_the_monthly_mean() -> None:
    good = _ciai_daily([10.0] * 15, start="2019-01-01")
    bad = _ciai_daily([1000.0] * 16, start="2019-01-16", low_coverage=True)
    monthly = aggregate_ciai_monthly(pd.concat([good, bad], ignore_index=True))
    assert monthly.iloc[0] == pytest.approx(10.0)


def test_a_month_with_no_usable_day_is_absent_rather_than_nan() -> None:
    jan = _ciai_daily([5.0] * 31, start="2019-01-01")
    feb = _ciai_daily([5.0] * 28, start="2019-02-01", low_coverage=True)
    monthly = aggregate_ciai_monthly(pd.concat([jan, feb], ignore_index=True))
    assert monthly.index.tolist() == [pd.Timestamp("2019-01-01")]


# --- compute_cross_correlation: the sign convention --------------------------


def test_a_two_month_lead_is_reported_as_positive_two() -> None:
    # THE test for the sign convention. A positive lag means CIAI leads PMI;
    # if this ever returns -2, the project's central claim has inverted.
    ciai, pmi = _leading_pair(2)
    corr = compute_cross_correlation(ciai, pmi, MAX_LAG)
    assert find_lead_lag(corr) == 2
    assert corr.loc[corr["lag"] == 2, "r"].iloc[0] == pytest.approx(1.0)


def test_a_lagging_ciai_is_reported_as_a_negative_lag() -> None:
    # Mirror image: build PMI leading CIAI and confirm the sign flips.
    pmi_lead, ciai_follow = _leading_pair(2)
    corr = compute_cross_correlation(
        ciai_follow.rename("ciai_monthly"), pmi_lead.rename("pmi_nbs"), MAX_LAG
    )
    assert find_lead_lag(corr) == -2


def test_the_table_holds_one_row_per_lag_from_minus_max_to_plus_max() -> None:
    ciai, pmi = _leading_pair(1)
    corr = compute_cross_correlation(ciai, pmi, MAX_LAG)
    assert corr["lag"].tolist() == [-3, -2, -1, 0, 1, 2, 3]
    assert len(corr) == 2 * MAX_LAG + 1


def test_insufficient_overlap_at_any_lag_raises(tmp_path: Path) -> None:
    # Pearson r on two points is +/-1.0 by construction and means nothing.
    months = pd.date_range("2019-01-01", periods=4, freq="MS")
    ciai = pd.Series([1.0, 2.0, 3.0, 4.0], index=months)
    pmi = pd.Series([50.0, 51.0, 52.0, 53.0], index=months)
    with pytest.raises(ValidationError, match="overlapping month"):
        compute_cross_correlation(ciai, pmi, MAX_LAG)


@pytest.mark.parametrize("max_lag", [0, -2, 2.5, True, "3"])
def test_invalid_max_lag_raises(max_lag: object) -> None:
    ciai, pmi = _leading_pair(1)
    with pytest.raises(ValidationError, match="max_lag"):
        compute_cross_correlation(ciai, pmi, max_lag)  # type: ignore[arg-type]


# --- find_lead_lag -----------------------------------------------------------


def test_strongest_absolute_correlation_wins_regardless_of_sign() -> None:
    corr = pd.DataFrame(
        {"lag": [-1, 0, 1], "r": [0.3, -0.9, 0.4], "p_value": [0.4, 0.001, 0.3]}
    )
    assert find_lead_lag(corr) == 0


def test_a_tie_resolves_toward_the_shorter_lead() -> None:
    corr = pd.DataFrame(
        {"lag": [-3, 1, 3], "r": [0.8, 0.8, 0.8], "p_value": [0.01, 0.01, 0.01]}
    )
    assert find_lead_lag(corr) == 1


def test_a_tie_between_plus_and_minus_k_resolves_to_the_negative_lag() -> None:
    # The conservative reading: credit CIAI with no lead it did not earn.
    corr = pd.DataFrame({"lag": [-2, 2], "r": [0.7, 0.7], "p_value": [0.02, 0.02]})
    assert find_lead_lag(corr) == -2


def test_empty_correlation_table_raises() -> None:
    with pytest.raises(ValidationError, match="empty"):
        find_lead_lag(pd.DataFrame({"lag": [], "r": []}))


# --- summarize_validation ----------------------------------------------------


def test_summary_returns_exactly_the_four_adr_13_keys() -> None:
    # Asserted as a set, not a subset: ADR-13 fixes this shape, so a future
    # addition must fail here loudly rather than quietly widening the contract.
    ciai, pmi = _leading_pair(2)
    summary = summarize_validation(compute_cross_correlation(ciai, pmi, MAX_LAG))
    assert set(summary) == {"best_r", "best_lag", "p_value", "n_lags_tested"}


def test_n_lags_tested_is_the_real_multiple_comparison_denominator() -> None:
    # ADR-13's disclosure: the reported lag is the best of this many tested.
    ciai, pmi = _leading_pair(2)
    summary = summarize_validation(compute_cross_correlation(ciai, pmi, MAX_LAG))
    assert summary["n_lags_tested"] == 2 * MAX_LAG + 1


def test_summary_reports_the_winning_lags_own_r_and_p_value() -> None:
    corr = pd.DataFrame(
        {"lag": [-1, 0, 1], "r": [0.2, 0.95, 0.3], "p_value": [0.5, 0.0001, 0.4]}
    )
    summary = summarize_validation(corr)
    assert summary["best_lag"] == 0
    assert summary["best_r"] == pytest.approx(0.95)
    assert summary["p_value"] == pytest.approx(0.0001)
