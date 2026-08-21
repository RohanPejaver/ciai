"""TROPOMI L2 NO2 parsing: QA masking, ROI clipping, and daily aggregation.

Turns the ``.nc`` files ``acquisition.py`` downloads into
``data/processed/no2_daily.parquet``, the Phase 1 artifact every later stage
reads.

The read path follows the product's actual structure, confirmed against a real
scene on 2026-08-07 (``docs/architecture_decisions.md`` ADR-18): variables live
in the ``PRODUCT`` group rather than the file root, the data is a swath with
2-D latitude/longitude rather than a lat/lon grid, and ``qa_value`` is stored
as ``uint8`` with a 0.01 scale factor. Each of those breaks a different naive
assumption, and the first one breaks it silently — opening the root yields an
empty dataset instead of an error.

Gap semantics are ADR-19: ``gap`` marks any row that was not directly observed.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from src.config import PROJECT_ROOT
from src.io_utils import write_parquet_atomic

LOGGER = logging.getLogger(__name__)

TROPOMI_OFFL_QA_THRESHOLD = 0.75
"""ESA-published recommended minimum qa_value for scientific use of the TROPOMI
L2 OFFL product. Externally standardized — see architecture_decisions.md
ADR-08. Not a config value; do not move to YAML."""

PRODUCT_GROUP = "PRODUCT"
"""Every data variable lives in this netCDF group; the file root has none.
Opening the root returns an EMPTY dataset rather than raising — ADR-18."""

NO2_VARIABLE = "nitrogendioxide_tropospheric_column"
QA_VARIABLE = "qa_value"

# Only these are read. averaging_kernel alone carries 34 vertical layers and is
# the bulk of a ~450MB product; never loading it is how ADR-03's "do not load
# the full scene" constraint is honoured for a swath that cannot be sliced.
_REQUIRED_VARIABLES = (NO2_VARIABLE, QA_VARIABLE, "latitude", "longitude")

_SCENE_DATE_ATTR = "scene_date"
_COVERAGE_START_ATTR = "time_coverage_start"

DEFAULT_NO2_DAILY_PATH = PROJECT_ROOT / "data" / "processed" / "no2_daily.parquet"
DEFAULT_PARTIALS_PATH = PROJECT_ROOT / "data" / "processed" / "no2_partials.parquet"

# The batch-level intermediate (ADR-36). EVERY column is additive, which is the
# whole point: partials from different batches combine by summation, so a UTC
# date whose scenes straddle a batch boundary still reconstructs exactly the
# pixel-count-weighted mean that an unbatched run would produce.
#
# no2_pixel_count and qa_pass_count are currently the SAME quantity — pixels
# surviving the QA mask serve as both the weight for the mean and the QA
# numerator. They are kept as separate columns because they are separate
# concepts, and a future change to either definition should not silently move
# the other.
#
# scene_name carries which product contributed each row, and it is what makes
# appending IDEMPOTENT. Without it a crash between the partial write and the
# manifest write causes the batch to be re-processed on resume and its
# contribution counted twice — found by scripts/rehearse_batch_loop.py against
# real scenes, and fixed here (ADR-36).
PARTIALS_COLUMNS = (
    "scene_name",
    "date",
    "roi_id",
    "no2_weighted_sum",
    "no2_pixel_count",
    "qa_pass_count",
    "qa_total_count",
)

# The saved schema, in column order. roi_pixel_total is deliberately absent:
# it is an intermediate needed only to combine same-day pass rates (ADR-18).
NO2_DAILY_COLUMNS = (
    "date",
    "roi_id",
    "no2_mean",
    "no2_pixel_count",
    "qa_pass_rate",
    "gap",
)


class RasterError(RuntimeError):
    """A ``.nc`` file cannot be read, or does not match the TROPOMI structure.

    Distinguishable from transport errors so ``build_no2_daily`` can skip one
    unreadable file without aborting an aggregation over thousands of scenes.
    """


def open_nc(path: Path) -> xr.Dataset:
    """Open a Sentinel-5P ``.nc`` file at the ``PRODUCT`` group.

    Args:
        path: Path to a downloaded product. CDSE serves these as raw NetCDF-4,
            not archives, so no unwrapping is needed (ADR-16).

    Returns:
        A dataset holding only the four variables the pipeline needs, with the
        scene's UTC date (``YYYY-MM-DD``) in ``ds.attrs['scene_date']``.

    Raises:
        RasterError: If the file is missing, unreadable, lacks a required
            variable, carries an undecoded ``qa_value``, or has no usable
            coverage-start attribute.
    """
    if not path.exists():
        raise RasterError(f"Scene file not found: {path}")

    try:
        root = xr.open_dataset(path)
    except (OSError, ValueError) as exc:
        raise RasterError(f"Could not open {path.name}: {exc}") from exc

    try:
        coverage_start = root.attrs.get(_COVERAGE_START_ATTR)
    finally:
        root.close()

    if not isinstance(coverage_start, str) or len(coverage_start) < 10:
        raise RasterError(
            f"{path.name}: root attribute {_COVERAGE_START_ATTR!r} is missing or "
            "unusable; cannot determine the scene's UTC date."
        )

    try:
        ds = xr.open_dataset(path, group=PRODUCT_GROUP)
    except (OSError, ValueError, KeyError) as exc:
        raise RasterError(
            f"Could not open group {PRODUCT_GROUP!r} in {path.name}: {exc}"
        ) from exc

    missing = [name for name in _REQUIRED_VARIABLES if name not in ds.variables]
    if missing:
        ds.close()
        raise RasterError(
            f"{path.name}: missing required variable(s): {', '.join(missing)}"
        )

    ds = ds[list(_REQUIRED_VARIABLES)]
    _validate_qa_range(ds[QA_VARIABLE], path)
    _validate_geographic_coordinates(ds, path)
    ds.attrs[_SCENE_DATE_ATTR] = coverage_start[:10]
    return ds


def apply_qa_mask(
    ds: xr.Dataset, threshold: float = TROPOMI_OFFL_QA_THRESHOLD
) -> xr.Dataset:
    """Set NO2 values to NaN where ``qa_value`` is below ``threshold``.

    Args:
        ds: Dataset from :func:`open_nc`, optionally already clipped.
        threshold: Minimum acceptable ``qa_value``. Defaults to ESA's published
            recommendation; this is the one threshold the magic-number policy
            exempts from config (ADR-08).

    Returns:
        A new dataset with the NO2 variable masked. ``qa_value`` itself is left
        intact so pass rates remain computable afterwards.
    """
    masked = ds.copy()
    masked[NO2_VARIABLE] = ds[NO2_VARIABLE].where(ds[QA_VARIABLE] >= threshold)
    masked.attrs = dict(ds.attrs)
    return masked


def clip_to_roi(ds: xr.Dataset, roi: dict) -> xr.Dataset:
    """Mask a swath to an ROI bounding box.

    The product is a swath, not a grid: ``latitude`` and ``longitude`` are 2-D
    variables over ``(time, scanline, ground_pixel)``, so there is no axis to
    slice and ``.sel()`` cannot express this (ADR-18). Shape is preserved and
    out-of-ROI pixels become NaN.

    Args:
        ds: Dataset from :func:`open_nc`.
        roi: The ``roi`` data contract from ``docs/configuration.md``.

    Returns:
        A new dataset with NO2 and ``qa_value`` masked outside the box.
    """
    inside = _roi_mask(ds, roi)
    clipped = ds.copy()
    clipped[NO2_VARIABLE] = ds[NO2_VARIABLE].where(inside)
    clipped[QA_VARIABLE] = ds[QA_VARIABLE].where(inside)
    clipped.attrs = dict(ds.attrs)
    return clipped


def extract_roi_mean(ds: xr.Dataset, roi_id: str, date: str) -> dict:
    """Summarise one clipped, QA-masked scene over one ROI.

    Args:
        ds: Dataset already passed through :func:`clip_to_roi` and
            :func:`apply_qa_mask`.
        roi_id: Identifier recorded on the returned row.
        date: The scene's UTC date, ``"YYYY-MM-DD"``.

    Returns:
        ``{date, roi_id, no2_mean, no2_pixel_count, qa_pass_rate,
        roi_pixel_total}``. ``roi_pixel_total`` counts in-ROI pixels before QA
        and is intermediate only — it is what makes same-day pass rates
        combinable, and :func:`build_no2_daily` drops it before saving
        (ADR-18). A scene that does not overlap the ROI returns zero counts and
        NaN statistics; ``build_no2_daily`` drops those rows so the day becomes
        a genuine gap rather than a fabricated observation.
    """
    qa = ds[QA_VARIABLE]
    no2 = ds[NO2_VARIABLE]

    roi_pixel_total = int(qa.notnull().sum())
    pixel_count = int(no2.notnull().sum())

    if roi_pixel_total == 0:
        return {
            "date": date,
            "roi_id": roi_id,
            "no2_mean": float("nan"),
            "no2_pixel_count": 0,
            "qa_pass_rate": float("nan"),
            "roi_pixel_total": 0,
        }

    return {
        "date": date,
        "roi_id": roi_id,
        "no2_mean": float(no2.mean()) if pixel_count else float("nan"),
        "no2_pixel_count": pixel_count,
        "qa_pass_rate": pixel_count / roi_pixel_total,
        "roi_pixel_total": roi_pixel_total,
    }


def flag_and_interpolate_gaps(
    df: pd.DataFrame, max_gap_interpolation_days: int
) -> pd.DataFrame:
    """Complete each ROI's daily index, interpolating only short gaps.

    Runs of missing days no longer than ``max_gap_interpolation_days`` get a
    linearly interpolated ``no2_mean``; longer runs stay NaN, because
    interpolating across them would invent a smooth trend over exactly the kind
    of sustained event the index exists to detect (ADR-08).

    ``gap`` is True on every row that was not directly observed, interpolated
    or not — a synthesised value must never be indistinguishable from a
    measured one (ADR-19).

    Args:
        df: Per-``(date, roi_id)`` observations. ``date`` may be a string or a
            Timestamp.
        max_gap_interpolation_days: From ``config/model_params.yaml``. Required;
            there is deliberately no default (ADR-14).

    Returns:
        A frame covering every date in ``[min, max]`` observed per ROI, sorted
        by ``(roi_id, date)``. Synthesised rows carry ``no2_pixel_count = 0``
        and ``qa_pass_rate = NaN``.

    Raises:
        ValueError: If ``max_gap_interpolation_days`` is not a positive integer.
    """
    if isinstance(max_gap_interpolation_days, bool) or not isinstance(
        max_gap_interpolation_days, int
    ):
        raise ValueError(
            "max_gap_interpolation_days must be an integer, got "
            f"{max_gap_interpolation_days!r}"
        )
    if max_gap_interpolation_days <= 0:
        raise ValueError(
            "max_gap_interpolation_days must be positive, got "
            f"{max_gap_interpolation_days!r}"
        )

    if df.empty:
        return df.assign(gap=pd.Series(dtype=bool))

    frame = df.copy()
    frame["date"] = pd.to_datetime(frame["date"])

    completed = [
        _complete_one_roi(group, max_gap_interpolation_days)
        for _, group in frame.groupby("roi_id", sort=True)
    ]
    return pd.concat(completed, ignore_index=True)


def build_scene_partials(nc_paths: list[Path], rois: dict) -> pd.DataFrame:
    """Reduce a batch of scenes to additive per-(date, ROI) partials.

    The batch half of ADR-36's split. Emits **sums, not means**, so a batch can
    be processed and its ``.nc`` files deleted before the next batch arrives,
    without losing the ability to combine a UTC date whose scenes straddle the
    boundary. :func:`collapse_partials` reconstructs the documented
    ``no2_mean`` and ``qa_pass_rate`` from these sums, algebraically exactly.

    A file that cannot be read is logged and skipped, exactly as before: one
    corrupt scene out of thousands must not end the run, and its absence
    becomes a gap, which is already a represented state (ADR-19).

    Args:
        nc_paths: Downloaded scene paths for this batch.
        rois: Mapping of ``roi_id`` to :class:`src.config.ROI`.

    Returns:
        One row per ``(scene_name, date, roi_id)`` seen in this batch, with the
        columns in :data:`PARTIALS_COLUMNS`. Rows are **not** aggregated across
        scenes here: keeping the contributing product on each row is what lets
        :func:`append_partials` recognise work it has already recorded.

    Raises:
        ValueError: If ``rois`` is empty.
    """
    if not rois:
        raise ValueError("rois must not be empty")

    rows: list[dict] = []
    skipped = 0
    for index, path in enumerate(nc_paths, start=1):
        try:
            for row in _rows_for_scene(path, rois):
                rows.append({**row, "scene_name": path.name})
        except RasterError as exc:
            skipped += 1
            LOGGER.error(
                "[%d/%d] skipping %s: %s", index, len(nc_paths), path.name, exc
            )

    LOGGER.info(
        "Read %d of %d scenes (%d skipped); %d ROI-observations extracted",
        len(nc_paths) - skipped,
        len(nc_paths),
        skipped,
        len(rows),
    )

    frame = pd.DataFrame(rows, columns=(*_OBSERVED_COLUMNS, "scene_name"))
    if frame.empty:
        return pd.DataFrame(
            {
                name: pd.Series(dtype=_PARTIALS_DTYPES.get(name, "object"))
                for name in PARTIALS_COLUMNS
            }
        )

    frame["date"] = pd.to_datetime(frame["date"])
    # no2_mean is NaN exactly when no2_pixel_count is 0, so filling with 0.0
    # before multiplying contributes nothing rather than poisoning the sum.
    frame["no2_weighted_sum"] = frame["no2_mean"].fillna(0.0) * frame["no2_pixel_count"]
    frame["qa_pass_count"] = frame["no2_pixel_count"]
    frame["qa_total_count"] = frame["roi_pixel_total"]

    # Grouped by scene as well as by (date, roi_id): a scene contributes one
    # row per ROI it overlaps, and that identity must survive to the append.
    partials = (
        frame.groupby(["scene_name", "date", "roi_id"], sort=True)[
            ["no2_weighted_sum", "no2_pixel_count", "qa_pass_count", "qa_total_count"]
        ]
        .sum()
        .reset_index()
    )
    return partials[list(PARTIALS_COLUMNS)].astype(_PARTIALS_DTYPES)


def append_partials(partials_df: pd.DataFrame, path: Path | None = None) -> Path:
    """Append a batch's partials to the running partials table, atomically.

    Read-concat-rewrite rather than a true append: parquet has no append, and
    the file stays small (one row per ROI-date, a few MB at full coverage)
    while the raw scenes it summarises are ~2.5 TiB. Written through
    ``io_utils.write_parquet_atomic`` so a crash mid-write cannot leave a
    half-written table where the canonical one was (ADR-11).

    This is step 4 of ADR-36's ordering, and it must complete **before** the
    batch's ``.nc`` files are deleted. That ordering is the crash-safety
    contract: a failure before it costs one batch of re-download, a failure
    after it costs nothing.

    **The append is idempotent**, keyed on ``(scene_name, date, roi_id)``. It
    has to be: a crash between this call and ``record_acquired`` leaves the
    partials written but the batch unrecorded, so the resumed run re-processes
    exactly these scenes. Without the de-duplication their contribution would be
    summed twice, silently doubling ``no2_pixel_count`` and skewing
    ``qa_pass_rate`` on any date that also received a contribution from another
    batch. That was not a hypothetical: it was reproduced against real scenes by
    ``scripts/rehearse_batch_loop.py`` before being fixed.

    Args:
        partials_df: Output of :func:`build_scene_partials`.
        path: Destination, defaulting to
            ``data/processed/no2_partials.parquet``.

    Returns:
        The path written.

    Raises:
        ValueError: If ``partials_df`` does not carry the documented columns.
    """
    missing = [c for c in PARTIALS_COLUMNS if c not in partials_df.columns]
    if missing:
        raise ValueError(
            f"append_partials: missing required column(s): {', '.join(missing)}"
        )

    resolved = DEFAULT_PARTIALS_PATH if path is None else path
    incoming = partials_df[list(PARTIALS_COLUMNS)].astype(_PARTIALS_DTYPES)
    if resolved.exists():
        existing = pd.read_parquet(resolved)
        combined = pd.concat([existing, incoming], ignore_index=True)
    else:
        combined = incoming
    # keep="last": a re-processed scene overwrites its earlier contribution
    # rather than adding to it.
    combined = combined.drop_duplicates(
        subset=["scene_name", "date", "roi_id"], keep="last"
    ).reset_index(drop=True)
    write_parquet_atomic(combined, resolved)
    LOGGER.info(
        "Appended %d partial rows; %s now holds %d",
        len(incoming),
        resolved.name,
        len(combined),
    )
    return resolved


def collapse_partials(
    partials_df: pd.DataFrame,
    *,
    max_gap_interpolation_days: int,
    dest: Path | None = None,
) -> pd.DataFrame:
    """Collapse accumulated partials into the documented daily NO2 table.

    Sums every partial per ``(date, roi_id)`` — including rows contributed by
    different batches — then reconstructs
    ``no2_mean = no2_weighted_sum / no2_pixel_count`` and
    ``qa_pass_rate = qa_pass_count / qa_total_count``. That is the *same*
    pixel-count-weighted mean an unbatched run produces, differing only in
    float64 summation order (ADR-36).

    Gap flagging, short-gap interpolation, schema finalisation, the
    ``(date, roi_id)`` uniqueness check and the atomic write are unchanged from
    :func:`build_no2_daily`, which now delegates here.

    Args:
        partials_df: Accumulated partials, typically read from
            ``data/processed/no2_partials.parquet``.
        max_gap_interpolation_days: From ``config/model_params.yaml``. Required;
            no default (ADR-14).
        dest: Destination parquet path. Defaults to
            ``data/processed/no2_daily.parquet``.

    Returns:
        The saved frame: ``date, roi_id, no2_mean, no2_pixel_count,
        qa_pass_rate, gap`` with unique ``(date, roi_id)``.

    Raises:
        ValueError: If a required column is missing, if
            ``max_gap_interpolation_days`` is invalid, or if ``(date, roi_id)``
            uniqueness fails.
    """
    missing = [c for c in PARTIALS_COLUMNS if c not in partials_df.columns]
    if missing:
        raise ValueError(
            f"collapse_partials: missing required column(s): {', '.join(missing)}"
        )

    if partials_df.empty:
        observed = pd.DataFrame(columns=list(_MERGED_COLUMNS))
    else:
        frame = partials_df.copy()
        frame["date"] = pd.to_datetime(frame["date"])
        summed = (
            frame.groupby(["date", "roi_id"], sort=True)[
                [
                    "no2_weighted_sum",
                    "no2_pixel_count",
                    "qa_pass_count",
                    "qa_total_count",
                ]
            ]
            .sum()
            .reset_index()
        )
        pixels = summed["no2_pixel_count"]
        totals = summed["qa_total_count"]
        summed["no2_mean"] = np.where(
            pixels > 0, summed["no2_weighted_sum"] / pixels.where(pixels > 0), np.nan
        )
        summed["qa_pass_rate"] = np.where(
            totals > 0,
            summed["qa_pass_count"] / totals.where(totals > 0),
            np.nan,
        )
        observed = summed[list(_MERGED_COLUMNS)]

    daily = flag_and_interpolate_gaps(observed, max_gap_interpolation_days)
    daily = _finalise_schema(daily)

    duplicated = daily.duplicated(subset=["date", "roi_id"]).sum()
    if duplicated:
        raise ValueError(
            f"(date, roi_id) uniqueness violated on {duplicated} row(s) — refusing "
            "to save a corrupt key."
        )

    resolved = DEFAULT_NO2_DAILY_PATH if dest is None else dest
    write_parquet_atomic(daily, resolved)
    LOGGER.info(
        "Wrote %d rows to %s (%d flagged as gaps)",
        len(daily),
        resolved,
        int(daily["gap"].sum()),
    )
    return daily


def build_no2_daily(
    nc_paths: list[Path],
    rois: dict,
    *,
    max_gap_interpolation_days: int,
    dest: Path | None = None,
) -> pd.DataFrame:
    """Aggregate every scene across every ROI into the daily NO2 table.

    Where several scenes cover the same ROI on the same UTC date, they are
    combined by pixel-count-weighted mean — a scene contributing more valid
    pixels moves that day's value more. Neither overwrite nor naive concat is
    acceptable: both corrupt the ``(date, roi_id)`` key the whole pipeline is
    indexed on.

    A file that cannot be read is logged and skipped. One corrupt scene out of
    thousands must not end an aggregation that takes hours, and the scene's
    absence becomes a gap, which is already a represented state (ADR-19).

    Args:
        nc_paths: Downloaded scene paths, typically from
            ``acquisition.bulk_download``.
        rois: Mapping of ``roi_id`` to :class:`src.config.ROI`, from
            ``config.load_rois``.
        max_gap_interpolation_days: From ``config/model_params.yaml``. Required;
            no default (ADR-14).
        dest: Destination parquet path. Defaults to
            ``data/processed/no2_daily.parquet``.

    Returns:
        The saved frame, with columns ``date, roi_id, no2_mean,
        no2_pixel_count, qa_pass_rate, gap`` and unique ``(date, roi_id)``.

    Raises:
        ValueError: If ``rois`` is empty, if ``max_gap_interpolation_days`` is
            invalid, or if ``(date, roi_id)`` uniqueness fails after merging.
    """
    return collapse_partials(
        build_scene_partials(nc_paths, rois),
        max_gap_interpolation_days=max_gap_interpolation_days,
        dest=dest,
    )


_MERGED_COLUMNS = (
    "date",
    "roi_id",
    "no2_mean",
    "no2_pixel_count",
    "qa_pass_rate",
)

_PARTIALS_DTYPES = {
    "date": "datetime64[ns]",
    "no2_weighted_sum": "float64",
    "no2_pixel_count": "int64",
    "qa_pass_count": "int64",
    "qa_total_count": "int64",
}

_OBSERVED_COLUMNS = (
    "date",
    "roi_id",
    "no2_mean",
    "no2_pixel_count",
    "qa_pass_rate",
    "roi_pixel_total",
)


def _validate_qa_range(qa: xr.DataArray, path: Path) -> None:
    """Assert ``qa_value`` decoded to the documented 0-1 range.

    On disk it is ``uint8`` with ``scale_factor = 0.01``. If a file ever arrives
    undecoded, every pixel would clear a 0.75 threshold and the QA filter ADR-08
    exists to enforce would be silently disabled.

    Raises:
        RasterError: If the decoded values fall outside [0, 1].
    """
    if qa.count() == 0:
        return
    low, high = float(qa.min()), float(qa.max())
    if low < 0.0 or high > 1.0:
        raise RasterError(
            f"{path.name}: qa_value decoded to [{low}, {high}], expected [0, 1]. "
            "The file appears to be unscaled (uint8 0-100); a QA threshold "
            "would silently pass every pixel."
        )


def _validate_geographic_coordinates(ds: xr.Dataset, path: Path) -> None:
    """Assert latitude/longitude are geographic degrees, not projected units.

    This is the honest remainder of the risk register's "validate WGS84" row.
    A TROPOMI L2 file carries no CRS variable, no ``grid_mapping``, and no EPSG
    code, so the *datum* cannot be verified — that WGS84 is the datum stays an
    assumption about the data source (ADR-21). What is checkable is that the
    coordinates are degrees at all: any planar CRS (UTM or Web Mercator metres,
    say) produces values orders of magnitude outside these bounds, which would
    otherwise surface as an ROI clip that silently matches nothing.

    Raises:
        RasterError: If a coordinate falls outside its geographic range, or if
            a units attribute is present and contradicts degrees.
    """
    for name, limit, expected_units in (
        ("latitude", 90.0, "degrees_north"),
        ("longitude", 180.0, "degrees_east"),
    ):
        coordinate = ds[name]
        if coordinate.count() == 0:
            continue

        low, high = float(coordinate.min()), float(coordinate.max())
        if low < -limit or high > limit:
            raise RasterError(
                f"{path.name}: {name} spans [{low}, {high}], outside the "
                f"geographic range +/-{limit}. The coordinates do not look like "
                "degrees; a projected CRS would clip to an empty ROI instead of "
                "failing here."
            )

        # Checked only when present, so a file that omits the attribute is not
        # rejected over metadata the pipeline does not otherwise rely on.
        units = coordinate.attrs.get("units")
        if units is not None and units != expected_units:
            raise RasterError(
                f"{path.name}: {name} declares units {units!r}, expected "
                f"{expected_units!r}."
            )


def _roi_mask(ds: xr.Dataset, roi: dict) -> xr.DataArray:
    """Build the boolean in-ROI mask from the swath's 2-D coordinates."""
    lat, lon = ds["latitude"], ds["longitude"]
    return (
        (lon >= roi["min_lon"])
        & (lon <= roi["max_lon"])
        & (lat >= roi["min_lat"])
        & (lat <= roi["max_lat"])
    )


def _rows_for_scene(path: Path, rois: dict) -> list[dict]:
    """Extract one row per ROI that the scene actually overlaps.

    Raises:
        RasterError: If the scene cannot be read.
    """
    ds = open_nc(path)
    try:
        date = ds.attrs[_SCENE_DATE_ATTR]
        masked = apply_qa_mask(ds)
        rows = []
        for roi_id, roi in rois.items():
            roi_dict = roi.as_dict() if hasattr(roi, "as_dict") else roi
            row = extract_roi_mean(clip_to_roi(masked, roi_dict), roi_id, date)
            # A scene that misses this ROI contributes nothing; emitting the row
            # would fabricate an observation of nothing (ADR-18).
            if row["roi_pixel_total"] > 0:
                rows.append(row)
        return rows
    finally:
        ds.close()


def _merge_same_day_scenes(df: pd.DataFrame) -> pd.DataFrame:
    """Combine multiple scenes covering one ROI on one date.

    ``no2_mean`` is weighted by each scene's valid-pixel count; ``qa_pass_rate``
    is recomputed from summed passing and in-ROI totals rather than averaged,
    since averaging two ratios over different denominators is not the ratio of
    the sums.
    """
    if df.empty:
        return df

    def _combine(group: pd.DataFrame) -> pd.Series:
        weights = group["no2_pixel_count"]
        total_weight = int(weights.sum())
        roi_total = int(group["roi_pixel_total"].sum())
        if total_weight > 0:
            mean = float(np.average(group["no2_mean"], weights=weights))
        else:
            mean = float("nan")
        return pd.Series(
            {
                "no2_mean": mean,
                "no2_pixel_count": total_weight,
                "qa_pass_rate": total_weight / roi_total if roi_total else float("nan"),
            }
        )

    merged = df.groupby(["date", "roi_id"], sort=True).apply(
        _combine, include_groups=False
    )
    return merged.reset_index()


def _complete_one_roi(group: pd.DataFrame, max_gap_days: int) -> pd.DataFrame:
    """Reindex one ROI to a continuous daily range and interpolate short gaps."""
    ordered = group.sort_values("date").set_index("date")
    full_index = pd.date_range(ordered.index.min(), ordered.index.max(), freq="D")
    reindexed = ordered.reindex(full_index)

    observed = reindexed["no2_mean"].notna()
    reindexed["gap"] = ~observed
    reindexed["roi_id"] = group["roi_id"].iloc[0]
    reindexed["no2_pixel_count"] = (
        reindexed["no2_pixel_count"].fillna(0).astype("int64")
    )

    short_gap = _short_gap_mask(observed, max_gap_days)
    if short_gap.any():
        interpolated = reindexed["no2_mean"].interpolate(
            method="time", limit_area="inside"
        )
        reindexed["no2_mean"] = reindexed["no2_mean"].where(~short_gap, interpolated)

    return reindexed.rename_axis("date").reset_index()


def _short_gap_mask(observed: pd.Series, max_gap_days: int) -> pd.Series:
    """Mark missing rows belonging to a run no longer than ``max_gap_days``.

    Interior runs only: a gap at either end of an ROI's series has no second
    endpoint to interpolate between, so it is left unfilled regardless of length.
    """
    missing = ~observed
    # Number each consecutive run of identical observed/missing status, then
    # size each run; only runs that are missing and short enough qualify.
    run_id = (observed != observed.shift()).cumsum()
    run_size = missing.groupby(run_id).transform("size")
    short = missing & (run_size <= max_gap_days)
    if not short.any():
        return short
    interior = observed.cumsum().gt(0) & observed[::-1].cumsum()[::-1].gt(0)
    return short & interior


def _finalise_schema(df: pd.DataFrame) -> pd.DataFrame:
    """Drop intermediates, enforce dtypes and column order, and sort."""
    if df.empty:
        empty = pd.DataFrame(columns=list(NO2_DAILY_COLUMNS))
        return empty.astype(
            {
                "roi_id": "object",
                "no2_mean": "float64",
                "no2_pixel_count": "int64",
                "qa_pass_rate": "float64",
                "gap": "bool",
            }
        )

    out = df.copy()
    out["date"] = pd.to_datetime(out["date"])
    out["roi_id"] = out["roi_id"].astype(str)
    out["no2_mean"] = out["no2_mean"].astype("float64")
    out["no2_pixel_count"] = out["no2_pixel_count"].fillna(0).astype("int64")
    out["qa_pass_rate"] = out["qa_pass_rate"].astype("float64")
    out["gap"] = out["gap"].astype(bool)
    return (
        out[list(NO2_DAILY_COLUMNS)]
        .sort_values(["roi_id", "date"])
        .reset_index(drop=True)
    )
