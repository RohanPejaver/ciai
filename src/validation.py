"""External validation of CIAI against China's published PMI series.

Phase 4. Aggregates the daily composite to monthly, cross-correlates it against
the manufacturing PMI at a range of leads and lags, and reports the result with
the multiple-comparison context ADR-13 requires.

Two rules govern how the answer may be read:

* **ADR-13** — the gate is ``p < pmi_significance_threshold`` at *one* lag out
  of ``2 * max_lag + 1`` tested, so ``n_lags_tested`` travels with every
  result. A best-of-seven correlation reported as though it were a single
  pre-registered hypothesis overstates its own significance by roughly six
  times its false-positive rate.
* **ADR-33** — **NBS is the pre-registered series and the gate is judged on it
  alone.** Caixin is computed as a robustness check. If NBS fails and Caixin
  passes, the honest result is that the pre-registered test failed; swapping to
  Caixin at that point is the exact cherry-pick ADR-13's stopping rule forbids.

This module never fetches PMI. The CSV is user-supplied from NBS and Caixin —
see :func:`load_pmi`.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd
from scipy.stats import pearsonr

LOGGER = logging.getLogger(__name__)

PMI_COLUMNS = ("date", "pmi_nbs", "pmi_caixin")

# A PMI is a diffusion index: bounded [0, 100] by construction, centred on 50,
# and in five decades neither series has left the 35-60 band even at the depth
# of a crisis. These bounds are therefore a parse-error tripwire — they catch a
# percent-change column read as an index level, or a stray header row — and not
# a project threshold on any result, so they are named constants rather than
# config entries, following _EXTREME_ANOMALY_THRESHOLD in signal.py.
PMI_PLAUSIBLE_MIN = 20.0
PMI_PLAUSIBLE_MAX = 80.0

# Pearson r on two points is +/-1.0 by construction and its p-value is
# undefined; three is the smallest overlap at which the statistic carries any
# information at all. Mathematically derived, not chosen.
MIN_OVERLAP_MONTHS = 3


class ValidationError(ValueError):
    """PMI data or a correlation input does not satisfy its documented contract.

    Distinct from a null result: a failed correlation is an *answer* under
    ADR-13's stopping rule, whereas this means the comparison could not be
    computed at all.
    """


def load_pmi(path: Path) -> pd.DataFrame:
    """Load the user-supplied NBS and Caixin manufacturing PMI series.

    This file is **not** created, downloaded, or synthesised by the pipeline.
    Both series are published monthly by their respective owners under terms
    the project does not control, so they are sourced by hand and checked in
    by the user. Fabricating them would invalidate the only external validation
    the project has.

    Args:
        path: CSV carrying ``date``, ``pmi_nbs``, ``pmi_caixin``. ``date`` is
            parsed to a UTC Timestamp and normalised to the first of the month.

    Returns:
        Columns ``date`` (Timestamp, first of month), ``pmi_nbs`` (float64),
        ``pmi_caixin`` (float64), sorted by date.

    Raises:
        FileNotFoundError: Naming the expected path and the fact that the file
            is user-supplied.
        ValidationError: If a column is missing, a month repeats, the series is
            not monthly, or a value falls outside the plausible PMI range —
            which indicates a parsing error rather than a real reading.
    """
    if not path.exists():
        raise FileNotFoundError(
            f"PMI file not found: {path}. This file is user-supplied — download "
            "the manufacturing PMI from NBS (stats.gov.cn) and Caixin/S&P Global "
            f"and save it as {path.name} with columns {', '.join(PMI_COLUMNS)}. "
            "The pipeline does not create, download, or synthesise it."
        )

    frame = pd.read_csv(path)
    missing = [name for name in PMI_COLUMNS if name not in frame.columns]
    if missing:
        raise ValidationError(
            f"{path}: missing required column(s): {', '.join(missing)}"
        )

    out = pd.DataFrame(
        {
            "date": pd.to_datetime(frame["date"]).dt.to_period("M").dt.to_timestamp(),
            "pmi_nbs": pd.to_numeric(frame["pmi_nbs"], errors="coerce").astype(
                "float64"
            ),
            "pmi_caixin": pd.to_numeric(frame["pmi_caixin"], errors="coerce").astype(
                "float64"
            ),
        }
    ).sort_values("date")

    duplicated = int(out.duplicated(subset=["date"]).sum())
    if duplicated:
        raise ValidationError(
            f"{path}: {duplicated} duplicate month(s) after normalising to month "
            "start — a PMI series carries exactly one reading per month."
        )

    for column in ("pmi_nbs", "pmi_caixin"):
        values = out[column].dropna()
        if values.empty:
            raise ValidationError(f"{path}: {column} holds no numeric values.")
        outside = values[(values < PMI_PLAUSIBLE_MIN) | (values > PMI_PLAUSIBLE_MAX)]
        if not outside.empty:
            raise ValidationError(
                f"{path}: {column} has {len(outside)} value(s) outside the "
                f"plausible PMI range [{PMI_PLAUSIBLE_MIN}, {PMI_PLAUSIBLE_MAX}], "
                f"e.g. {outside.iloc[0]!r}. A diffusion index cannot read this — "
                "the column is almost certainly not an index level."
            )

    LOGGER.info(
        "Loaded %d months of PMI, %s to %s",
        len(out),
        out["date"].min().strftime("%Y-%m"),
        out["date"].max().strftime("%Y-%m"),
    )
    return out.reset_index(drop=True)


def aggregate_ciai_monthly(ciai_df: pd.DataFrame) -> pd.Series:
    """Reduce the daily composite to a monthly mean for PMI comparison.

    PMI is monthly and CIAI is daily, so one of them has to move; aggregating
    the daily series up loses less than interpolating the monthly one down.

    ``low_coverage`` days are excluded before averaging, for the same reason
    they are excluded from the model's training set: a month's mean should not
    be pulled by days the composite itself flags as unreliable.

    Args:
        ciai_df: The ``ciai_daily`` table — ``date``, ``ciai_score``,
            ``low_coverage``.

    Returns:
        Mean ``ciai_score`` per calendar month, indexed by month start and
        named ``ciai_monthly``. Months with no usable day are absent rather
        than NaN, so they simply do not participate in any correlation.

    Raises:
        ValidationError: If a required column is missing.
    """
    _require_columns(ciai_df, ("date", "ciai_score", "low_coverage"), "ciai_df")

    frame = ciai_df.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    usable = frame.loc[
        ~frame["low_coverage"].astype(bool) & frame["ciai_score"].notna()
    ]

    monthly = (
        usable.groupby(usable["date"].dt.to_period("M"))["ciai_score"]
        .mean()
        .rename("ciai_monthly")
    )
    monthly.index = monthly.index.to_timestamp()
    monthly.index.name = "date"
    LOGGER.info("Aggregated %d usable days into %d months", len(usable), len(monthly))
    return monthly


def compute_cross_correlation(
    ciai_monthly: pd.Series, pmi: pd.Series, max_lag: int
) -> pd.DataFrame:
    """Correlate CIAI against PMI at every lag from ``-max_lag`` to ``+max_lag``.

    **Sign convention: a positive lag means CIAI *leads* PMI by that many
    months.** At lag ``k`` the pairs correlated are ``(ciai[t], pmi[t + k])``,
    so a positive ``k`` scoring highest says today's CIAI resembles PMI ``k``
    months from now — which is the leading-indicator claim the whole project
    rests on. Inverting this convention inverts that claim, so it is asserted
    in the tests rather than merely documented.

    Each lag is computed on the overlapping months only; the overlap shrinks by
    one month for every month of lag.

    Args:
        ciai_monthly: Output of :func:`aggregate_ciai_monthly`.
        pmi: One PMI series indexed by month start. Per ADR-33 the gate is
            judged on ``pmi_nbs``; ``pmi_caixin`` is passed separately as a
            robustness check, never pooled with it.
        max_lag: ``pmi_max_lag_months`` from config. Required, no default
            (ADR-13, ADR-14).

    Returns:
        One row per lag with ``lag`` (int), ``r`` (float64), ``p_value``
        (float64), sorted ascending by lag. Its length is
        ``2 * max_lag + 1``, which is what :func:`summarize_validation` reports
        as ``n_lags_tested``.

    Raises:
        ValidationError: If either series is not indexed by date, or if any lag
            has fewer than :data:`MIN_OVERLAP_MONTHS` overlapping months.
        ValueError: If ``max_lag`` is not a positive integer.
    """
    if isinstance(max_lag, bool) or not isinstance(max_lag, int):
        raise ValidationError(f"max_lag must be an integer, got {max_lag!r}")
    if max_lag <= 0:
        raise ValidationError(f"max_lag must be positive, got {max_lag!r}")

    left = _as_dated_series(ciai_monthly, "ciai_monthly")
    right = _as_dated_series(pmi, "pmi")

    rows = []
    for lag in range(-max_lag, max_lag + 1):
        # Shift PMI's index back by `lag` months so that position t holds
        # pmi[t + lag]; joining then pairs ciai[t] with pmi[t + lag].
        shifted = right.copy()
        shifted.index = right.index - pd.DateOffset(months=lag)
        joined = pd.concat(
            [left.rename("ciai"), shifted.rename("pmi")], axis=1, join="inner"
        ).dropna()

        if len(joined) < MIN_OVERLAP_MONTHS:
            raise ValidationError(
                f"Lag {lag:+d} has only {len(joined)} overlapping month(s); at "
                f"least {MIN_OVERLAP_MONTHS} are needed for a Pearson r to carry "
                "any information. Widen the CIAI series or narrow max_lag."
            )

        r, p_value = pearsonr(joined["ciai"], joined["pmi"])
        rows.append({"lag": lag, "r": float(r), "p_value": float(p_value)})

    return pd.DataFrame(rows).astype(
        {"lag": "int64", "r": "float64", "p_value": "float64"}
    )


def find_lead_lag(corr_df: pd.DataFrame) -> int:
    """Return the lag with the strongest correlation, by absolute ``r``.

    Absolute, not signed: a strong negative correlation is as much evidence of
    a relationship as a strong positive one, and which sign to expect depends
    on the ROI mix rather than on anything the method fixes in advance.

    Tie-breaking, in order:

    1. The smaller ``|lag|`` wins — the shorter lead is the less extravagant
       claim, and the two fit the data equally well.
    2. A remaining tie between ``+k`` and ``-k`` resolves to ``-k``. That
       credits CIAI with *no* lead rather than one it did not earn, which is
       the conservative reading of an ambiguous result.

    Args:
        corr_df: Output of :func:`compute_cross_correlation`.

    Returns:
        The winning lag in months, positive meaning CIAI leads PMI.

    Raises:
        ValidationError: If ``corr_df`` is empty or lacks a required column.
    """
    _require_columns(corr_df, ("lag", "r"), "corr_df")
    if corr_df.empty:
        raise ValidationError("find_lead_lag: corr_df is empty.")

    ranked = corr_df.assign(
        _abs_r=corr_df["r"].abs(), _abs_lag=corr_df["lag"].abs()
    ).sort_values(
        ["_abs_r", "_abs_lag", "lag"],
        ascending=[False, True, True],
        na_position="last",
    )
    return int(ranked.iloc[0]["lag"])


def summarize_validation(corr_df: pd.DataFrame) -> dict:
    """Reduce a correlation table to the four figures ADR-13 requires.

    ``n_lags_tested`` is not decoration: the DoD needs only *one* lag to clear
    the bar, so at an uncorrected α = 0.05 across 7 lags the real
    false-positive rate is ≈30%, not 5%. Reporting the best lag without its
    denominator is how that gets lost.

    The key set is fixed by ADR-13 and deliberately does not grow. The
    two-series disclosure (ADR-33 — 7 lags each for NBS and Caixin, 14
    correlations, gate on NBS) belongs to the caller that ran both, not to a
    function that saw one.

    Args:
        corr_df: Output of :func:`compute_cross_correlation` for a single
            series.

    Returns:
        ``{"best_r", "best_lag", "p_value", "n_lags_tested"}`` — exactly.

    Raises:
        ValidationError: If ``corr_df`` is empty or lacks a required column.
    """
    _require_columns(corr_df, ("lag", "r", "p_value"), "corr_df")
    best_lag = find_lead_lag(corr_df)
    best = corr_df.loc[corr_df["lag"] == best_lag].iloc[0]
    return {
        "best_r": float(best["r"]),
        "best_lag": int(best_lag),
        "p_value": float(best["p_value"]),
        "n_lags_tested": int(len(corr_df)),
    }


def _as_dated_series(series: pd.Series, label: str) -> pd.Series:
    """Return ``series`` with a DatetimeIndex, raising if it cannot have one."""
    if not isinstance(series, pd.Series):
        raise ValidationError(
            f"{label} must be a pandas Series, got {type(series).__name__}"
        )
    out = series.copy()
    try:
        out.index = pd.DatetimeIndex(out.index)
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            f"{label} must be indexed by date; its index is not convertible to "
            f"a DatetimeIndex ({exc})"
        ) from exc
    return out.astype("float64")


def _require_columns(df: pd.DataFrame, columns: tuple[str, ...], label: str) -> None:
    """Assert every named column is present.

    Raises:
        ValidationError: Naming the missing columns and the frame that lacked
            them.
    """
    missing = [name for name in columns if name not in df.columns]
    if missing:
        raise ValidationError(
            f"{label}: missing required column(s): {', '.join(missing)}"
        )
