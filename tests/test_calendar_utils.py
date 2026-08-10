"""Tests for src/calendar_utils.py.

Anchors differ by holiday (ADR-25); the boundary tests below are the executable
form of ADR-05's stated date ranges and fail if the two drift apart.
"""

from __future__ import annotations

import pandas as pd
import pytest

from src.calendar_utils import get_holiday_mask, get_lny_dates

# Windows as shipped in config/model_params.yaml.
LNY_W, GW_W, MD_W = 8, 4, 3


def _range(start: str, end: str) -> pd.DatetimeIndex:
    return pd.date_range(start, end, freq="D")


def _mask(start: str, end: str) -> pd.Series:
    return get_holiday_mask(_range(start, end), LNY_W, GW_W, MD_W)


# --- get_lny_dates -----------------------------------------------------------


def test_lny_dates_are_correct_for_the_data_window() -> None:
    # Verified against the published Chinese lunar calendar. Never hardcoded in
    # src/ — LNY drifts up to four weeks, so lunardate is the source (ADR-05).
    expected = {
        2019: "2019-02-05",
        2020: "2020-01-25",
        2021: "2021-02-12",
        2022: "2022-02-01",
        2023: "2023-01-22",
        2024: "2024-02-10",
        2025: "2025-01-29",
    }
    got = get_lny_dates(list(expected))
    assert [d.strftime("%Y-%m-%d") for d in got] == list(expected.values())


def test_lny_dates_span_the_full_seven_year_data_window() -> None:
    years = list(range(2019, 2026))
    assert len(get_lny_dates(years)) == len(years)


def test_lny_drifts_by_weeks_across_years() -> None:
    # The reason hardcoding is forbidden: 2020-01-25 vs 2021-02-12 is 18 days.
    dates = get_lny_dates([2020, 2021])
    assert abs((dates[1].dayofyear - dates[0].dayofyear)) > 14


def test_lny_dates_preserve_input_order() -> None:
    got = get_lny_dates([2021, 2019])
    assert got[0].year == 2021 and got[1].year == 2019


def test_lny_rejects_an_empty_year_list() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        get_lny_dates([])


@pytest.mark.parametrize("bad", [["2019"], [2019.5], [True]])
def test_lny_rejects_non_integer_years(bad: list) -> None:
    with pytest.raises(ValueError, match="integers"):
        get_lny_dates(bad)


# --- Golden Week: the period anchor (ADR-25) ---------------------------------


def test_golden_week_masks_the_full_adr05_range() -> None:
    # ADR-05 states Sep 27 - Oct 11. That range is only reachable by anchoring
    # on the Oct 1-7 PERIOD, not on Oct 1 alone (ADR-25).
    mask = _mask("2019-09-20", "2019-10-20")
    assert mask["2019-09-27"]
    assert mask["2019-10-11"]
    assert not mask["2019-09-26"]
    assert not mask["2019-10-12"]


def test_golden_week_covers_the_late_statutory_days() -> None:
    # The bug the period anchor exists to prevent: a single-day anchor stops at
    # Oct 5, leaving Oct 6-7 — still statutory holiday — unflagged.
    mask = _mask("2019-09-20", "2019-10-20")
    assert mask["2019-10-06"]
    assert mask["2019-10-07"]


def test_golden_week_applies_every_year() -> None:
    for year in range(2019, 2026):
        mask = _mask(f"{year}-09-20", f"{year}-10-20")
        assert mask[f"{year}-10-07"], f"Oct 7 unflagged in {year}"


# --- May Day: single-day anchor ----------------------------------------------


def test_may_day_masks_the_adr05_range() -> None:
    mask = _mask("2019-04-20", "2019-05-15")
    assert mask["2019-04-28"]
    assert mask["2019-05-04"]
    assert not mask["2019-04-27"]
    assert not mask["2019-05-05"]


def test_may_day_deliberately_stops_short_of_the_statutory_period() -> None:
    # ADR-05 narrows this on purpose: supply chains do not stop the way they do
    # for Golden Week. May 5 is statutory holiday but intentionally unflagged.
    mask = _mask("2019-04-20", "2019-05-15")
    assert not mask["2019-05-05"]


# --- LNY: single-day anchor --------------------------------------------------


def test_lny_window_is_symmetric_around_the_first_day() -> None:
    # LNY 2019 is Feb 5; +/-8 gives Jan 28 - Feb 13.
    mask = _mask("2019-01-15", "2019-03-01")
    assert mask["2019-01-28"]
    assert mask["2019-02-13"]
    assert not mask["2019-01-27"]
    assert not mask["2019-02-14"]


def test_lny_window_tracks_the_drifting_date() -> None:
    # 2020's LNY is Jan 25, so the window sits in January, not February.
    mask = _mask("2020-01-01", "2020-03-01")
    assert mask["2020-01-25"]
    assert mask["2020-02-02"]
    assert not mask["2020-02-05"]  # 2019's LNY date, not 2020's


def test_covid_window_overlaps_the_2020_lny_mask() -> None:
    # Phase 2's COVID check runs Feb-Mar 2020; the LNY mask must be separable
    # from it or the drop gets attributed to the wrong cause (ADR-05).
    mask = _mask("2020-01-01", "2020-03-31")
    assert mask["2020-02-02"]  # inside LNY window
    assert not mask["2020-03-01"]  # COVID period, no holiday


# --- General behaviour -------------------------------------------------------


def test_mask_index_matches_the_input_range() -> None:
    index = _range("2019-01-01", "2019-12-31")
    mask = get_holiday_mask(index, LNY_W, GW_W, MD_W)
    assert mask.index.equals(index)
    assert mask.dtype == bool


def test_ordinary_days_are_not_flagged() -> None:
    mask = _mask("2019-01-01", "2019-12-31")
    for day in ("2019-03-15", "2019-06-20", "2019-08-08", "2019-11-20"):
        assert not mask[day], f"{day} should not be a holiday"


def test_window_straddling_a_year_boundary_is_caught() -> None:
    # 2023's LNY is Jan 22; -8 days reaches Jan 14, but a late-January LNY in
    # another year can pull the window into the previous December. The mask
    # spans years either side so such a window is not truncated.
    mask = get_holiday_mask(_range("2022-12-25", "2023-01-31"), LNY_W, GW_W, MD_W)
    assert mask["2023-01-14"]
    assert not mask["2022-12-25"]


def test_mask_covers_a_seven_year_range_without_error() -> None:
    mask = _mask("2019-01-01", "2025-12-31")
    assert len(mask) == len(_range("2019-01-01", "2025-12-31"))
    # Three holidays a year over seven years, each a couple of weeks wide.
    assert 200 < int(mask.sum()) < 500


def test_empty_range_returns_empty_mask() -> None:
    empty = pd.DatetimeIndex([])
    assert len(get_holiday_mask(empty, LNY_W, GW_W, MD_W)) == 0


def test_wider_windows_flag_strictly_more_days() -> None:
    index = _range("2019-01-01", "2019-12-31")
    narrow = get_holiday_mask(index, 4, 2, 1).sum()
    wide = get_holiday_mask(index, 12, 8, 6).sum()
    assert wide > narrow


@pytest.mark.parametrize("bad", [0, -1, True, 2.5, "8"])
def test_rejects_invalid_window_values(bad: object) -> None:
    index = _range("2019-01-01", "2019-01-31")
    with pytest.raises(ValueError, match="window_days"):
        get_holiday_mask(index, bad, GW_W, MD_W)
    with pytest.raises(ValueError, match="window_days"):
        get_holiday_mask(index, LNY_W, bad, MD_W)
    with pytest.raises(ValueError, match="window_days"):
        get_holiday_mask(index, LNY_W, GW_W, bad)


def test_rejects_a_non_datetime_index() -> None:
    with pytest.raises(ValueError, match="DatetimeIndex"):
        get_holiday_mask(pd.Index([1, 2, 3]), LNY_W, GW_W, MD_W)
