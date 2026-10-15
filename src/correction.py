"""ERA5 wind correction.

NO₂ disperses under wind, so a windy day looks like a quiet factory. Correcting
for that is non-negotiable (``docs/architecture_decisions.md`` ADR-04) —
``signal.build_ciai_score`` refuses to run without the corrected column rather
than falling back to the uncorrected anomaly.

Two things ADR-04 left open are settled in ADR-24 and matter to the output:
the correction removes the wind *slope* only rather than taking literal OLS
residuals (which would zero each ROI's mean anomaly and erase real signal), and
the wind figure is a scalar mean over the satellite's overpass window rather
than a 24-hour vector mean.

This module consumes ``signal.compute_anomaly``'s output, not raw NO₂ — the
dependency runs opposite to the file listing order, see ``docs/architecture.md``.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

LOGGER = logging.getLogger(__name__)

ERA5_DATASET = "reanalysis-era5-single-levels"
ERA5_VARIABLES = ("10m_u_component_of_wind", "10m_v_component_of_wind")

OVERPASS_HOURS_UTC = ("02:00", "03:00", "04:00", "05:00", "06:00")
"""ERA5 hours spanning the Sentinel-5P overpass of China.

ADR-18 measured a real scene at 03:21–04:19 UTC. NO₂ has an atmospheric
lifetime of hours (ADR-02), so only wind near overpass can have shaped the
column that was measured; a 24-hour mean would dilute it with twenty hours that
could not have. Determined by the satellite's orbit rather than by a project
judgment call, so this is a named constant rather than a config entry — see
``docs/coding_standards.md``'s magic-number exemption.
"""

WIND_COLUMNS = ("date", "roi_id", "wind_speed_ms")


class WindCorrectionError(ValueError):
    """Wind data is missing, malformed, or fails the documented schema.

    Distinct from an unstable fit: too few observations is a *fallback*
    condition, not an error, because leaving an ROI uncorrected is recoverable
    while a noise-driven slope silently corrupts the anomaly (ADR-24).
    """


def fetch_era5_wind(
    roi: dict, date_start: str, date_end: str, cds_client: Any
) -> pd.DataFrame:
    """Fetch ERA5 10m wind for one ROI and reduce it to a daily speed.

    Speed is computed per hour as ``sqrt(u² + v²)`` and *then* averaged — the
    scalar mean. Averaging the components first and taking the magnitude would
    let opposing directions cancel, reporting near-calm for a day that was
    windy in both directions, which is the opposite of the dispersion this
    correction exists to capture (ADR-24).

    Args:
        roi: The ``roi`` data contract; the bounding box and ``id`` are used.
        date_start: Inclusive UTC start date, ``"YYYY-MM-DD"``.
        date_end: Inclusive UTC end date, ``"YYYY-MM-DD"``.
        cds_client: A ``cdsapi.Client`` from ``auth.get_cds_client``. The ERA5
            licence must already be accepted on the account, and the request is
            queued server-side — this can take minutes.

    Returns:
        Columns ``date`` (UTC Timestamp), ``roi_id`` (str), ``wind_speed_ms``
        (float64), one row per day.

    Raises:
        WindCorrectionError: If the request fails or the retrieved file lacks
            the documented wind variables.
    """
    start, end = pd.Timestamp(date_start), pd.Timestamp(date_end)
    if end < start:
        raise WindCorrectionError(
            f"date_end ({date_end}) must not precede date_start ({date_start})"
        )

    return pd.concat(
        [
            _fetch_era5_wind_chunk(roi, chunk_start, chunk_end, cds_client)
            for chunk_start, chunk_end in _year_chunks(start, end)
        ],
        ignore_index=True,
    )


def _year_chunks(
    start: pd.Timestamp, end: pd.Timestamp
) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Split ``[start, end]`` at calendar-year boundaries.

    A single request spanning the full acquisition window (~7.7 years) hits
    CDS's per-request cost limit ("Your request is too large") — observed
    live, 2026-09-08, on the first run at full scale; every prior run of this
    function had only ever covered the ~3-year pilot window, which happened
    to fit. A single calendar year (365 requested days, 1.69 MB returned)
    fetches cleanly, so the chunk boundary is a full year — generous headroom
    under whatever the real limit is, and it lines up with ERA5's own
    calendar-year archival structure rather than an arbitrary day count.
    """
    chunks = []
    chunk_start = start
    while chunk_start <= end:
        year_end = pd.Timestamp(year=chunk_start.year, month=12, day=31)
        chunk_end = min(year_end, end)
        chunks.append((chunk_start, chunk_end))
        chunk_start = chunk_end + pd.Timedelta(days=1)
    return chunks


def _fetch_era5_wind_chunk(
    roi: dict, start: pd.Timestamp, end: pd.Timestamp, cds_client: Any
) -> pd.DataFrame:
    """Fetch and reduce one CDS-sized date range. See :func:`fetch_era5_wind`."""
    import xarray as xr  # Local: keeps module import cheap for callers that

    # only need apply_wind_correction, which needs no netCDF stack.

    date_start, date_end = start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")
    request = {
        "product_type": "reanalysis",
        "variable": list(ERA5_VARIABLES),
        "date": f"{date_start}/{date_end}",
        "time": list(OVERPASS_HOURS_UTC),
        # ERA5 area order is North/West/South/East.
        "area": [roi["max_lat"], roi["min_lon"], roi["min_lat"], roi["max_lon"]],
        "format": "netcdf",
    }

    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "era5.nc"
        try:
            cds_client.retrieve(ERA5_DATASET, request, str(target))
        except Exception as exc:
            raise WindCorrectionError(
                f"ERA5 retrieval failed for ROI {roi.get('id')!r}: {exc}. Check the "
                "ERA5 licence is accepted on the CDS account."
            ) from exc

        if not target.exists() or target.stat().st_size == 0:
            raise WindCorrectionError("ERA5 retrieval produced no data.")

        try:
            ds = xr.open_dataset(target)
        except (OSError, ValueError) as exc:
            raise WindCorrectionError(f"Could not open the ERA5 file: {exc}") from exc

        try:
            return _daily_speed_from_components(ds, str(roi["id"]))
        finally:
            ds.close()


def apply_wind_correction(
    anomaly_df: pd.DataFrame, wind_df: pd.DataFrame, *, min_observations: int
) -> pd.DataFrame:
    """Remove the wind-driven component of each ROI's anomaly.

    Fits ``anomaly_score ~ wind_speed_ms`` per ROI by OLS and subtracts only
    the slope term::

        wind_corrected_anomaly = anomaly_score - slope * (wind - mean_wind)

    Keeping the intercept is the point. Literal OLS residuals are demeaned by
    construction, which would force every ROI's mean corrected anomaly to
    exactly zero and discard its systematic deviation from baseline — real
    economic signal, not wind (ADR-24 refining ADR-04).

    An ROI with fewer than ``min_observations`` usable pairs, or with no
    variance in wind speed, is left **uncorrected** (``wind_corrected_anomaly
    = anomaly_score``) and logged. A slope fitted on a handful of points is
    noise, and applying it would inject wind-shaped artefacts rather than
    removing them.

    Args:
        anomaly_df: Output of ``signal.compute_anomaly``; must carry
            ``date``, ``roi_id``, and ``anomaly_score``.
        wind_df: Output of :func:`fetch_era5_wind`.
        min_observations: ``min_wind_correction_observations`` from config.
            Required and keyword-only, no default (ADR-14, ADR-24).

    Returns:
        ``anomaly_df`` with ``wind_corrected_anomaly`` (float64) added.

    Raises:
        WindCorrectionError: If either frame is missing a required column.
        ValueError: If ``min_observations`` is not a positive integer.
    """
    _require_columns(anomaly_df, ("date", "roi_id", "anomaly_score"), "anomaly_df")
    _require_columns(wind_df, WIND_COLUMNS, "wind_df")
    if isinstance(min_observations, bool) or not isinstance(min_observations, int):
        raise ValueError(
            f"min_observations must be an integer, got {min_observations!r}"
        )
    if min_observations <= 0:
        raise ValueError(f"min_observations must be positive, got {min_observations!r}")

    merged = anomaly_df.copy()
    merged["date"] = pd.to_datetime(merged["date"])
    wind = wind_df.copy()
    wind["date"] = pd.to_datetime(wind["date"])

    merged = merged.merge(
        wind[list(WIND_COLUMNS)].drop_duplicates(subset=["date", "roi_id"]),
        on=["date", "roi_id"],
        how="left",
    )

    corrected = pd.Series(np.nan, index=merged.index, dtype="float64")
    for roi_id, group in merged.groupby("roi_id", sort=False):
        # Only rows with both a defined anomaly (ADR-23) and a wind value can
        # inform the fit; the rest carry no information about the relationship.
        usable = group["anomaly_score"].notna() & group["wind_speed_ms"].notna()
        slope = _fit_slope(
            group.loc[usable, "wind_speed_ms"],
            group.loc[usable, "anomaly_score"],
            roi_id=str(roi_id),
            min_observations=min_observations,
        )
        if slope is None:
            corrected.loc[group.index] = group["anomaly_score"].astype("float64")
            continue
        mean_wind = float(group.loc[usable, "wind_speed_ms"].mean())
        adjustment = slope * (group["wind_speed_ms"] - mean_wind)
        corrected.loc[group.index] = (group["anomaly_score"] - adjustment).astype(
            "float64"
        )

    merged["wind_corrected_anomaly"] = corrected
    return merged


def _fit_slope(
    wind: pd.Series, anomaly: pd.Series, *, roi_id: str, min_observations: int
) -> float | None:
    """Return the OLS slope, or None when the fit cannot be trusted.

    None means "leave this ROI uncorrected" — both for too few points and for a
    degenerate design (no spread in wind speed), since neither yields a slope
    that describes anything real (ADR-24).
    """
    n = int(len(wind))
    if n < min_observations:
        LOGGER.warning(
            "ROI %s: %d usable observations is below min_wind_correction_observations "
            "(%d); leaving uncorrected (ADR-24)",
            roi_id,
            n,
            min_observations,
        )
        return None
    if float(wind.std()) == 0.0 or wind.nunique() < 2:
        LOGGER.warning(
            "ROI %s: wind speed has no variance; slope is undefined, leaving "
            "uncorrected (ADR-24)",
            roi_id,
        )
        return None

    slope, _intercept = np.polyfit(
        wind.to_numpy(dtype=float), anomaly.to_numpy(dtype=float), 1
    )
    LOGGER.info("ROI %s: wind slope %.5f fitted on %d observations", roi_id, slope, n)
    return float(slope)


def _daily_speed_from_components(ds: Any, roi_id: str) -> pd.DataFrame:
    """Reduce an ERA5 u/v dataset to one scalar wind speed per day.

    Raises:
        WindCorrectionError: If the expected wind components are absent.
    """
    names = {str(v).lower(): str(v) for v in getattr(ds, "variables", {})}
    u_name = _find_component(names, ("u10", "10m_u_component_of_wind"))
    v_name = _find_component(names, ("v10", "10m_v_component_of_wind"))
    if u_name is None or v_name is None:
        raise WindCorrectionError(
            f"ERA5 file lacks 10m wind components; found {sorted(names)}"
        )

    # Scalar speed per grid cell per hour, then averaged — never the magnitude
    # of a vector average (ADR-24).
    speed = np.sqrt(ds[u_name] ** 2 + ds[v_name] ** 2)
    spatial_dims = [d for d in speed.dims if d not in ("time", "valid_time")]
    speed = speed.mean(dim=spatial_dims)

    time_dim = "valid_time" if "valid_time" in speed.dims else "time"
    frame = speed.to_dataframe(name="wind_speed_ms").reset_index()
    frame["date"] = pd.to_datetime(frame[time_dim]).dt.normalize()
    daily = frame.groupby("date", as_index=False)["wind_speed_ms"].mean()
    daily["roi_id"] = roi_id
    return daily[list(WIND_COLUMNS)].astype({"wind_speed_ms": "float64"})


def _find_component(names: dict[str, str], candidates: tuple[str, ...]) -> str | None:
    """Resolve an ERA5 variable name across CDS naming conventions."""
    for candidate in candidates:
        if candidate in names:
            return names[candidate]
    return None


def _require_columns(df: pd.DataFrame, columns: tuple[str, ...], label: str) -> None:
    """Assert every named column is present.

    Raises:
        WindCorrectionError: Naming the missing columns and the frame.
    """
    missing = [name for name in columns if name not in df.columns]
    if missing:
        raise WindCorrectionError(
            f"{label}: missing required column(s): {', '.join(missing)}"
        )
