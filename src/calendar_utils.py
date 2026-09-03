"""Chinese holiday calendar: Lunar New Year, Golden Week, and May Day masking.

The ROIs are all Chinese industrial clusters (``docs/configuration.md``), so
this is the PRC statutory calendar and nothing else. These three holidays
produce structured NO₂ drops that are calendar artifacts rather than economic
signal; flagging them explicitly keeps the model from absorbing the effect into
unrelated features (``docs/architecture_decisions.md`` ADR-05).

The flag **annotates**. No stage in the pipeline filters rows on it: it is
persisted by ``signal.save_anomaly_daily`` and consumed as a model feature by
``model.build_features`` (ADR-25).

Anchors are deliberately not uniform across the three holidays — see ADR-25,
and :func:`get_holiday_mask`.
"""

from __future__ import annotations

import logging

import pandas as pd
from lunardate import LunarDate

LOGGER = logging.getLogger(__name__)

# Golden Week is the statutory Oct 1-7 National Day holiday, anchored as a
# PERIOD rather than a single day (ADR-25).
GOLDEN_WEEK_START = (10, 1)
GOLDEN_WEEK_END = (10, 7)

# May Day is anchored on its first day only; ADR-05 deliberately keeps this
# window narrower than the full May 1-5 statutory period.
MAY_DAY_ANCHOR = (5, 1)


def get_lny_dates(years: list[int]) -> list[pd.Timestamp]:
    """Return the first day of Lunar New Year for each year.

    Computed with ``lunardate``, never hardcoded: LNY drifts by up to four
    weeks across years, so a hardcoded table would silently rot (ADR-05).

    Args:
        years: Gregorian years to resolve.

    Returns:
        One Timestamp per input year, in the order given.

    Raises:
        ValueError: If ``years`` is empty or holds a non-integer, or if
            ``lunardate`` cannot resolve a year.
    """
    if not years:
        raise ValueError("years must not be empty")

    dates: list[pd.Timestamp] = []
    for year in years:
        if isinstance(year, bool) or not isinstance(year, int):
            raise ValueError(f"years must contain integers, got {year!r}")
        try:
            # lunardate exposes to_solar_date on current releases and
            # toSolarDate on older ones; prefer the current spelling.
            lunar = LunarDate(year, 1, 1)
            solar = (
                lunar.to_solar_date()
                if hasattr(lunar, "to_solar_date")
                else lunar.toSolarDate()
            )
        except Exception as exc:
            raise ValueError(
                f"Could not resolve Lunar New Year for {year}: {exc}"
            ) from exc
        dates.append(pd.Timestamp(solar))
    return dates


def get_holiday_mask(
    date_range: pd.DatetimeIndex,
    lny_window_days: int,
    golden_week_window_days: int,
    may_day_window_days: int,
) -> pd.Series:
    """Flag dates falling within a Chinese holiday window.

    The three anchors are **not** uniform, and the difference is deliberate
    (ADR-25):

    * **LNY** — ±``lny_window_days`` around the lunar new year's *first day*.
    * **Golden Week** — ±``golden_week_window_days`` around the *period*
      Oct 1–7, giving Sep 27 – Oct 11. Anchoring on Oct 1 alone would stop
      masking at Oct 5 and leave Oct 6–7, still statutory holiday, flagged as
      normal operation.
    * **May Day** — ±``may_day_window_days`` around May 1, giving Apr 28 –
      May 4. This does not span the full May 1–5 statutory period, by design:
      supply chains do not stop the way they do for Golden Week (ADR-05).

    Args:
        date_range: Dates to classify. The result's index matches it exactly.
        lny_window_days: From ``config/model_params.yaml``. No default.
        golden_week_window_days: From config. No default.
        may_day_window_days: From config. No default.

    Returns:
        Boolean Series indexed by ``date_range``, True inside any window.

    Raises:
        ValueError: If ``date_range`` is not a DatetimeIndex, or any window is
            not a positive integer.
    """
    if not isinstance(date_range, pd.DatetimeIndex):
        raise ValueError(
            f"date_range must be a DatetimeIndex, got {type(date_range).__name__}"
        )
    for name, value in (
        ("lny_window_days", lny_window_days),
        ("golden_week_window_days", golden_week_window_days),
        ("may_day_window_days", may_day_window_days),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be an integer, got {value!r}")
        if value <= 0:
            raise ValueError(f"{name} must be positive, got {value!r}")

    mask = pd.Series(False, index=date_range)
    if len(date_range) == 0:
        return mask

    # Span the calendar years present, plus one either side: a window can
    # straddle a year boundary (an LNY in late January reaches into December).
    years = list(range(date_range.min().year - 1, date_range.max().year + 2))

    for lny in get_lny_dates(years):
        mask |= _within(date_range, lny, lny, lny_window_days)

    for year in years:
        start = pd.Timestamp(
            year=year, month=GOLDEN_WEEK_START[0], day=GOLDEN_WEEK_START[1]
        )
        end = pd.Timestamp(year=year, month=GOLDEN_WEEK_END[0], day=GOLDEN_WEEK_END[1])
        mask |= _within(date_range, start, end, golden_week_window_days)

        may_day = pd.Timestamp(
            year=year, month=MAY_DAY_ANCHOR[0], day=MAY_DAY_ANCHOR[1]
        )
        mask |= _within(date_range, may_day, may_day, may_day_window_days)

    LOGGER.info(
        "Holiday mask: %d of %d dates flagged", int(mask.sum()), len(date_range)
    )
    return mask


def _within(
    date_range: pd.DatetimeIndex,
    period_start: pd.Timestamp,
    period_end: pd.Timestamp,
    window_days: int,
) -> pd.Series:
    """Return a mask for dates within ``window_days`` of a holiday period.

    A single-day holiday passes the same Timestamp as start and end, which
    collapses to the symmetric ±N case.
    """
    delta = pd.Timedelta(days=window_days)
    inside = (date_range >= period_start - delta) & (date_range <= period_end + delta)
    return pd.Series(inside, index=date_range)
