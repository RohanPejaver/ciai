"""Baseline, anomaly scoring, and CIAI composite construction.

Phase 2's core. Turns ``no2_daily.parquet`` into a seasonally-controlled
anomaly per ROI, then into the daily composite index.

Two rules from ``docs/architecture_decisions.md`` shape almost everything here
and are worth stating up front:

* **ADR-20** — an interpolated row is a reconstruction, not a measurement. It
  is excluded from the baseline median and from the composite, and admitted
  only to feature engineering downstream. Both exclusions are enforced
  explicitly rather than left to NaN comparison semantics.
* **ADR-23** — the trailing baseline window excludes the observation's own
  year, and a non-positive baseline produces ``NaN`` rather than a division
  artefact whose sign cannot be trusted.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from src.config import PROJECT_ROOT
from src.io_utils import write_parquet_atomic

LOGGER = logging.getLogger(__name__)

PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
DEFAULT_ANOMALY_DAILY_PATH = PROCESSED_DIR / "anomaly_daily.parquet"
DEFAULT_CIAI_DAILY_PATH = PROCESSED_DIR / "ciai_daily.parquet"

ANOMALY_DAILY_COLUMNS = (
    "date",
    "roi_id",
    "anomaly_score",
    "wind_corrected_anomaly",
    # Persisted, not just intermediate: model.build_features needs a wind
    # feature and this is its only source in the pipeline (ADR-29).
    "wind_speed_ms",
    "holiday_flag",
    "qa_pass_rate",
    "low_confidence_baseline",
)

CIAI_DAILY_COLUMNS = ("date", "ciai_score", "roi_count", "low_coverage")

# An anomaly beyond +/-100% of baseline. Not a filter and not a threshold on the
# index — purely a reporting tripwire for ADR-28's disclosure, since in the
# pilot every such row rested on a single prior year.
_EXTREME_ANOMALY_THRESHOLD = 1.0


class SignalError(ValueError):
    """A frame does not satisfy the contract a signal function requires.

    Distinct from a computation failure: this always means an upstream stage
    produced something the documented schema does not describe.
    """


def compute_baseline(no2_df: pd.DataFrame, lookback_years: int) -> pd.DataFrame:
    """Compute a same-ISO-week median baseline per ROI.

    For each ``(date, roi_id)`` the baseline is the median of ``no2_mean`` over
    the same ISO week number in the trailing ``lookback_years`` years,
    **excluding the observation's own year** — including it would place the
    observation inside its own reference and damp exactly the large deviations
    the index exists to detect (ADR-23).

    Only observed rows contribute. Interpolated rows (``gap = True``) are
    reconstructions; letting them into the median would allow synthesised data
    to set the baseline for other days, including fully observed ones (ADR-20).

    Args:
        no2_df: The ``no2_daily`` table — must carry ``date``, ``roi_id``,
            ``no2_mean``, and ``gap``.
        lookback_years: ``baseline_lookback_years`` from config. Required, no
            default (ADR-14).

    Returns:
        ``no2_df`` with ``baseline`` (float64) and ``baseline_years_used``
        (int64 — distinct prior years that actually contributed an observation,
        which may be fewer than ``lookback_years`` for early dates, ADR-10).

    Raises:
        SignalError: If a required column is missing.
        ValueError: If ``lookback_years`` is not a positive integer.
    """
    _require_columns(no2_df, ("date", "roi_id", "no2_mean", "gap"), "compute_baseline")
    _require_positive_int(lookback_years, "lookback_years")

    out = no2_df.copy()
    out["date"] = pd.to_datetime(out["date"])
    iso = out["date"].dt.isocalendar()
    out["_iso_year"] = iso["year"].astype("int64")
    out["_iso_week"] = iso["week"].astype("int64")

    # Only observed rows are eligible to contribute to any baseline (ADR-20).
    observed = out.loc[~out["gap"].astype(bool) & out["no2_mean"].notna()]

    # One row per (roi, iso_year, iso_week): the median of that week's
    # observations, and whether the week contributed at all.
    weekly = (
        observed.groupby(["roi_id", "_iso_year", "_iso_week"], sort=False)["no2_mean"]
        .median()
        .rename("_weekly_median")
        .reset_index()
    )

    baselines: dict[tuple, tuple[float, int]] = {}
    for (roi_id, week), group in weekly.groupby(["roi_id", "_iso_week"], sort=False):
        years = group["_iso_year"].to_numpy()
        medians = group["_weekly_median"].to_numpy()
        for iso_year in out.loc[out["roi_id"] == roi_id, "_iso_year"].unique():
            # Strictly prior years only, within the lookback window (ADR-23).
            in_window = (years < iso_year) & (years >= iso_year - lookback_years)
            if not in_window.any():
                continue
            baselines[(roi_id, iso_year, week)] = (
                float(np.median(medians[in_window])),
                int(in_window.sum()),
            )

    keys = list(zip(out["roi_id"], out["_iso_year"], out["_iso_week"]))
    out["baseline"] = [baselines.get(k, (np.nan, 0))[0] for k in keys]
    out["baseline_years_used"] = [baselines.get(k, (np.nan, 0))[1] for k in keys]
    out["baseline"] = out["baseline"].astype("float64")
    out["baseline_years_used"] = out["baseline_years_used"].astype("int64")

    return out.drop(columns=["_iso_year", "_iso_week"])


def compute_anomaly(
    no2_df: pd.DataFrame, baseline_df: pd.DataFrame, *, lookback_years: int
) -> pd.DataFrame:
    """Score each ROI-day as a relative deviation from its baseline.

    ``anomaly_score = (no2_mean - baseline) / baseline``. A baseline that is
    missing or ``<= 0`` yields ``NaN``: the ratio is undefined at zero, and a
    negative denominator inverts the sign so a fall in activity would read as a
    rise. TROPOMI retrievals do go slightly negative over clean regions, so
    this is a real case rather than a defensive one (ADR-23).

    Args:
        no2_df: The ``no2_daily`` table.
        baseline_df: Output of :func:`compute_baseline`. May be the same frame;
            if it already carries the baseline columns, ``no2_df`` is used
            as-is rather than merged twice.
        lookback_years: ``baseline_lookback_years`` from config. Required and
            keyword-only — the published signature derived
            ``low_confidence_baseline`` from a value it was never given
            (ADR-23). No default (ADR-14).

    Returns:
        The frame with ``anomaly_score`` (float64) and
        ``low_confidence_baseline`` (bool, ``baseline_years_used <
        lookback_years`` per ADR-10). This is the ``anomaly_df`` consumed by
        ``correction.apply_wind_correction``.

    Raises:
        SignalError: If a required column is missing after merging.
        ValueError: If ``lookback_years`` is not a positive integer.
    """
    _require_positive_int(lookback_years, "lookback_years")

    if {"baseline", "baseline_years_used"}.issubset(baseline_df.columns):
        merged = baseline_df.copy()
    else:
        merged = no2_df.merge(
            baseline_df[["date", "roi_id", "baseline", "baseline_years_used"]],
            on=["date", "roi_id"],
            how="left",
        )
    _require_columns(
        merged,
        ("date", "roi_id", "no2_mean", "baseline", "baseline_years_used"),
        "compute_anomaly",
    )

    baseline = merged["baseline"]
    # Undefined wherever the denominator is missing or non-positive (ADR-23).
    usable = baseline.notna() & (baseline > 0)
    merged["anomaly_score"] = np.where(
        usable, (merged["no2_mean"] - baseline) / baseline.where(usable), np.nan
    ).astype("float64")
    merged["low_confidence_baseline"] = (
        merged["baseline_years_used"] < lookback_years
    ).astype(bool)

    undefined = int((~usable).sum())
    if undefined:
        LOGGER.info(
            "%d of %d ROI-days have no usable baseline; anomaly_score is NaN there",
            undefined,
            len(merged),
        )
    return merged


def build_ciai_score(
    anomaly_df: pd.DataFrame,
    roi_qa_pass_rate_threshold: float,
    min_rois_for_coverage: int,
    weights: dict | None = None,
) -> pd.DataFrame:
    """Aggregate per-ROI corrected anomalies into the daily composite.

    On each date the score is the equal-weighted mean of
    ``wind_corrected_anomaly`` across ROIs whose ``qa_pass_rate`` clears the
    threshold (ADR-08/09). Interpolated ROI-days carry ``qa_pass_rate = NaN``
    and are excluded — enforced with an explicit ``notna()`` test rather than
    relying on ``NaN >= threshold`` evaluating False, so a later refactor
    cannot silently admit reconstructions (ADR-20).

    Args:
        anomaly_df: Output of ``correction.apply_wind_correction``. Must carry
            ``wind_corrected_anomaly``; the uncorrected ``anomaly_score`` is
            never substituted, because ADR-04 makes wind correction
            non-negotiable and a silent fallback would ship the confounded
            index that rule exists to prevent.
        roi_qa_pass_rate_threshold: From config. Required, no default.
        min_rois_for_coverage: From config. Required, no default.
        weights: Reserved for future GDP weighting; must be None today.

    Returns:
        Columns ``date``, ``ciai_score`` (float64), ``roi_count`` (int64),
        ``low_coverage`` (bool), one row per date, sorted.

    Raises:
        SignalError: If ``wind_corrected_anomaly`` or another required column
            is absent.
        ValueError: On an invalid threshold, count, or a non-None ``weights``.
    """
    _require_columns(
        anomaly_df,
        ("date", "roi_id", "wind_corrected_anomaly", "qa_pass_rate"),
        "build_ciai_score",
    )
    if not isinstance(roi_qa_pass_rate_threshold, float) or not (
        0.0 < roi_qa_pass_rate_threshold <= 1.0
    ):
        raise ValueError(
            "roi_qa_pass_rate_threshold must be a float in (0, 1], got "
            f"{roi_qa_pass_rate_threshold!r}"
        )
    _require_positive_int(min_rois_for_coverage, "min_rois_for_coverage")
    if weights is not None:
        raise ValueError(
            "weights is reserved for future GDP weighting and is not implemented; "
            "pass None (ADR-09)."
        )

    frame = anomaly_df.copy()
    frame["date"] = pd.to_datetime(frame["date"])

    # Explicit: an interpolated ROI-day has qa_pass_rate NaN and must never
    # qualify, whatever comparison semantics a future pandas adopts (ADR-20).
    qualifies = (
        frame["qa_pass_rate"].notna()
        & (frame["qa_pass_rate"] >= roi_qa_pass_rate_threshold)
        & frame["wind_corrected_anomaly"].notna()
    )
    qualified = frame.loc[qualifies]

    per_date = (
        qualified.groupby("date", sort=True)["wind_corrected_anomaly"]
        .agg(["mean", "size"])
        .rename(columns={"mean": "ciai_score", "size": "roi_count"})
    )
    # Every date in the input appears, including those where nothing qualified.
    out = per_date.reindex(pd.Index(sorted(frame["date"].unique()), name="date"))
    out["roi_count"] = out["roi_count"].fillna(0).astype("int64")
    out["ciai_score"] = out["ciai_score"].astype("float64")
    out["low_coverage"] = out["roi_count"] < min_rois_for_coverage

    result = out.reset_index()[list(CIAI_DAILY_COLUMNS)]
    LOGGER.info(
        "CIAI built for %d dates; %d flagged low_coverage",
        len(result),
        int(result["low_coverage"].sum()),
    )
    return result


def summarize_coverage(anomaly_df: pd.DataFrame, ciai_df: pd.DataFrame) -> dict:
    """Report gap and low-coverage as separate, attributable fractions.

    ADR-20 requires both, never merged: a gap is fixed by downloading more
    scenes, a below-threshold day by revisiting
    ``roi_qa_pass_rate_threshold``. Collapsing them into one "coverage" number
    would let an acquisition shortfall be misread as the threshold being too
    strict, and prompt someone to lower a threshold that was never the problem.

    Args:
        anomaly_df: Per-ROI frame carrying ``gap`` (or ``qa_pass_rate`` as a
            fallback signal for unobserved rows) and ``date``.
        ciai_df: Output of :func:`build_ciai_score`.

    Also reports how much of the series rests on a thin baseline.
    ``low_confidence_fraction`` and ``extreme_anomaly_count`` are separate keys
    for the same reason the two coverage fractions are: a CIAI value should
    never be read without knowing what share of it is built on a single prior
    year. Every extreme anomaly in the pilot sat on ``baseline_years_used = 1``
    (ADR-28). They are disclosed, not filtered — filtering would delete the
    COVID window, which ADR-10 records as having only one prior year.

    ``low_coverage_dates_all_unobserved`` counts low-coverage dates where **no
    ROI was observed at all** — every row that date has ``qa_pass_rate = NaN``,
    which ADR-26 defines as *unobserved*. It was previously named
    ``..._all_interpolated``, which named the wrong thing: on the pilot it read
    1,080 while the true interpolated count was **0** (ADR-37).

    A genuine interpolated-row count is deliberately **not** returned. It cannot
    be derived here: an interpolated row and a never-observed row both carry
    ``qa_pass_rate = NaN``, and the columns that distinguish them (``gap``,
    ``no2_pixel_count``) live in ``no2_daily``, not in the ``anomaly_daily``
    schema this function is given. Inventing the number from what is available
    would rebuild exactly the conflation ADR-26 removed.

    Returns:
        ``{gap_fraction, low_coverage_fraction,
        low_coverage_dates_all_unobserved, low_coverage_dates_below_threshold,
        low_confidence_fraction, extreme_anomaly_count, n_roi_days, n_dates}``.

    Raises:
        SignalError: If a required column is missing.
    """
    _require_columns(anomaly_df, ("date", "qa_pass_rate"), "summarize_coverage")
    _require_columns(ciai_df, ("date", "low_coverage"), "summarize_coverage")

    frame = anomaly_df.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    # Keyed on qa_pass_rate, NOT on gap (ADR-26). `gap` means "no usable
    # measurement", which lumps a fully-clouded ROI-day (observed, pass rate
    # 0.0) together with one nothing ever looked at. Only the latter is an
    # acquisition shortfall, and mislabelling the former would inflate the
    # "download more scenes" bucket with days no download can fix.
    unobserved = frame["qa_pass_rate"].isna()

    n_roi_days = len(frame)
    low_dates = set(
        pd.to_datetime(ciai_df.loc[ciai_df["low_coverage"].astype(bool), "date"])
    )

    # Split low-coverage dates by cause: nothing observed at all, versus
    # observed but not good enough. Different problems, different fixes.
    all_unobserved = 0
    for date, group in frame.loc[frame["date"].isin(low_dates)].groupby("date"):
        if bool(unobserved.loc[group.index].all()):
            all_unobserved += 1

    # Thin-baseline disclosure (ADR-28). Computed over scored rows only: an
    # unscored row has no anomaly to be over-confident about.
    scored = (
        frame.loc[frame["anomaly_score"].notna()]
        if "anomaly_score" in frame.columns
        else frame.iloc[0:0]
    )
    if len(scored) and "low_confidence_baseline" in scored.columns:
        low_confidence_fraction = float(
            scored["low_confidence_baseline"].astype(bool).mean()
        )
    else:
        low_confidence_fraction = 0.0
    extreme_anomaly_count = (
        int((scored["anomaly_score"].abs() > _EXTREME_ANOMALY_THRESHOLD).sum())
        if len(scored)
        else 0
    )

    return {
        "gap_fraction": float(unobserved.mean()) if n_roi_days else 0.0,
        "low_coverage_fraction": (
            float(ciai_df["low_coverage"].astype(bool).mean()) if len(ciai_df) else 0.0
        ),
        "low_coverage_dates_all_unobserved": all_unobserved,
        "low_coverage_dates_below_threshold": len(low_dates) - all_unobserved,
        "low_confidence_fraction": low_confidence_fraction,
        "extreme_anomaly_count": extreme_anomaly_count,
        "n_roi_days": n_roi_days,
        "n_dates": len(ciai_df),
    }


def save_anomaly_daily(df: pd.DataFrame, path: Path | None = None) -> None:
    """Validate the per-ROI schema, then save atomically (ADR-11).

    ``wind_speed_ms`` is part of the schema (ADR-29). It is already present in
    ``correction.apply_wind_correction``'s output; persisting it is what gives
    ``model.build_features`` a wind feature to read.

    Args:
        df: Frame carrying every column in :data:`ANOMALY_DAILY_COLUMNS`.
        path: Destination, defaulting to
            ``data/processed/anomaly_daily.parquet``.

    Raises:
        SignalError: If a column is missing or ``(date, roi_id)`` is not unique.
    """
    _require_columns(df, ANOMALY_DAILY_COLUMNS, "save_anomaly_daily")
    duplicated = int(df.duplicated(subset=["date", "roi_id"]).sum())
    if duplicated:
        raise SignalError(
            f"(date, roi_id) uniqueness violated on {duplicated} row(s) — refusing "
            "to save a corrupt key."
        )
    out = df[list(ANOMALY_DAILY_COLUMNS)].copy()
    out["date"] = pd.to_datetime(out["date"])
    write_parquet_atomic(out, DEFAULT_ANOMALY_DAILY_PATH if path is None else path)


def save_ciai_daily(df: pd.DataFrame, path: Path | None = None) -> None:
    """Validate the composite schema, then save atomically (ADR-11).

    Args:
        df: Frame carrying every column in :data:`CIAI_DAILY_COLUMNS`.
        path: Destination, defaulting to ``data/processed/ciai_daily.parquet``.

    Raises:
        SignalError: If a column is missing or ``date`` is not unique.
    """
    _require_columns(df, CIAI_DAILY_COLUMNS, "save_ciai_daily")
    duplicated = int(df.duplicated(subset=["date"]).sum())
    if duplicated:
        raise SignalError(
            f"date uniqueness violated on {duplicated} row(s) — refusing to save "
            "a corrupt key."
        )
    out = df[list(CIAI_DAILY_COLUMNS)].copy()
    out["date"] = pd.to_datetime(out["date"])
    write_parquet_atomic(out, DEFAULT_CIAI_DAILY_PATH if path is None else path)


def _require_columns(df: pd.DataFrame, columns: tuple[str, ...], caller: str) -> None:
    """Assert every named column is present.

    Raises:
        SignalError: Naming the missing columns and the function that needed
            them, so the failure points at the upstream stage that omitted them.
    """
    missing = [name for name in columns if name not in df.columns]
    if missing:
        raise SignalError(f"{caller}: missing required column(s): {', '.join(missing)}")


def _require_positive_int(value: object, name: str) -> None:
    """Assert a config-sourced count is a positive integer.

    Raises:
        ValueError: If the value is not an integer or is not positive. ``bool``
            is rejected explicitly, being an ``int`` subclass in Python.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value!r}")
