"""Tests for src/raster.py.

Fixtures are tiny synthetic NetCDF files built to mirror the real TROPOMI L2
structure confirmed in ADR-18 — grouped under PRODUCT, swath-shaped with 2-D
latitude/longitude, and a uint8 qa_value carrying scale_factor=0.01. No real
downloaded scene is used (testing_strategy.md).
"""

from __future__ import annotations

from pathlib import Path

import netCDF4
import numpy as np
import pandas as pd
import pytest

from src import raster
from src.config import load_model_params
from src.raster import (
    NO2_DAILY_COLUMNS,
    NO2_VARIABLE,
    QA_VARIABLE,
    TROPOMI_OFFL_QA_THRESHOLD,
    RasterError,
    apply_qa_mask,
    build_no2_daily,
    clip_to_roi,
    extract_roi_mean,
    PARTIALS_COLUMNS,
    append_partials,
    build_scene_partials,
    collapse_partials,
    flag_and_interpolate_gaps,
    open_nc,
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
ROIS = {"BTH": ROI}

INSIDE_LON, INSIDE_LAT = 116.0, 39.5
OUTSIDE_LON, OUTSIDE_LAT = 100.0, 10.0


def write_scene(
    path: Path,
    *,
    lons: list[float],
    lats: list[float],
    no2: list[float],
    qa: list[float],
    coverage_start: str = "2019-01-02T03:21:33Z",
    omit: tuple[str, ...] = (),
    scale_qa: bool = True,
    lat_units: str = "degrees_north",
    lon_units: str = "degrees_east",
) -> Path:
    """Write a minimal S5P-shaped product with one scanline of pixels.

    Args:
        omit: Variable names to leave out, for the missing-variable cases.
        scale_qa: When False, qa_value is stored 0-100 with no scale_factor —
            the undecoded case that would silently defeat the QA filter.
        lat_units: Units attribute on latitude, for the coordinate checks.
        lon_units: Units attribute on longitude.
    """
    n = len(lons)
    with netCDF4.Dataset(path, "w") as ds:
        if coverage_start is not None:
            ds.time_coverage_start = coverage_start
        product = ds.createGroup("PRODUCT")
        product.createDimension("time", 1)
        product.createDimension("scanline", 1)
        product.createDimension("ground_pixel", n)
        dims = ("time", "scanline", "ground_pixel")

        def _add_float(name: str, values: list[float]) -> None:
            if name in omit:
                return
            var = product.createVariable(name, "f4", dims, fill_value=9.96921e36)
            var[0, 0, :] = np.array(values, dtype="f4")

        _add_float("latitude", lats)
        _add_float("longitude", lons)
        if "latitude" not in omit and lat_units is not None:
            product["latitude"].units = lat_units
        if "longitude" not in omit and lon_units is not None:
            product["longitude"].units = lon_units
        _add_float(NO2_VARIABLE, no2)
        if NO2_VARIABLE not in omit:
            product[NO2_VARIABLE].units = "mol m-2"

        if QA_VARIABLE not in omit:
            qa_var = product.createVariable(
                QA_VARIABLE, "u1", dims, fill_value=np.uint8(255)
            )
            if scale_qa:
                qa_var.scale_factor = np.float32(0.01)
                qa_var.add_offset = np.float32(0.0)
                qa_var[0, 0, :] = np.array(qa, dtype="f4")
            else:
                qa_var.set_auto_maskandscale(False)
                qa_var[0, 0, :] = np.array(
                    [round(value * 100) for value in qa], dtype="u1"
                )
    return path


@pytest.fixture
def scene(tmp_path: Path) -> Path:
    """One scene: two in-ROI pixels (one passing QA, one failing), one outside."""
    return write_scene(
        tmp_path / "S5P_OFFL_a.nc",
        lons=[INSIDE_LON, INSIDE_LON, OUTSIDE_LON],
        lats=[INSIDE_LAT, INSIDE_LAT, OUTSIDE_LAT],
        no2=[2.0e-4, 8.0e-4, 5.0e-4],
        qa=[0.9, 0.1, 1.0],
    )


# --- open_nc -----------------------------------------------------------------


def test_open_reads_the_product_group(scene: Path) -> None:
    # The file root has no data variables at all; opening it would silently
    # yield an empty dataset (ADR-18).
    with open_nc(scene) as ds:
        assert NO2_VARIABLE in ds.variables
        assert QA_VARIABLE in ds.variables


def test_open_attaches_the_scene_date_from_coverage_start(scene: Path) -> None:
    with open_nc(scene) as ds:
        assert ds.attrs["scene_date"] == "2019-01-02"


def test_open_decodes_qa_value_into_zero_to_one(scene: Path) -> None:
    with open_nc(scene) as ds:
        qa = ds[QA_VARIABLE]
        assert float(qa.max()) <= 1.0
        assert float(qa.max()) == pytest.approx(1.0, abs=1e-6)


def test_open_reads_only_the_four_needed_variables(scene: Path) -> None:
    # averaging_kernel is the bulk of a ~450MB product and is never needed.
    with open_nc(scene) as ds:
        assert set(ds.variables) == {
            NO2_VARIABLE,
            QA_VARIABLE,
            "latitude",
            "longitude",
        }


def test_open_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(RasterError, match="not found"):
        open_nc(tmp_path / "absent.nc")


def test_open_non_netcdf_file_raises(tmp_path: Path) -> None:
    path = tmp_path / "junk.nc"
    path.write_bytes(b"not a netcdf file at all")
    with pytest.raises(RasterError):
        open_nc(path)


@pytest.mark.parametrize(
    "missing", [NO2_VARIABLE, QA_VARIABLE, "latitude", "longitude"]
)
def test_open_missing_required_variable_raises_naming_it(
    tmp_path: Path, missing: str
) -> None:
    path = write_scene(
        tmp_path / "partial.nc",
        lons=[INSIDE_LON],
        lats=[INSIDE_LAT],
        no2=[2.0e-4],
        qa=[0.9],
        omit=(missing,),
    )
    with pytest.raises(RasterError, match=missing):
        open_nc(path)


def test_open_without_coverage_start_raises(tmp_path: Path) -> None:
    path = write_scene(
        tmp_path / "nodate.nc",
        lons=[INSIDE_LON],
        lats=[INSIDE_LAT],
        no2=[2.0e-4],
        qa=[0.9],
        coverage_start=None,
    )
    with pytest.raises(RasterError, match="time_coverage_start"):
        open_nc(path)


def test_open_rejects_an_undecoded_qa_variable(tmp_path: Path) -> None:
    # Stored 0-100 with no scale_factor: every pixel would clear a 0.75
    # threshold, silently disabling the filter ADR-08 exists to enforce.
    path = write_scene(
        tmp_path / "unscaled.nc",
        lons=[INSIDE_LON],
        lats=[INSIDE_LAT],
        no2=[2.0e-4],
        qa=[0.9],
        scale_qa=False,
    )
    with pytest.raises(RasterError, match="unscaled"):
        open_nc(path)


def test_open_accepts_coordinates_without_units_attributes(tmp_path: Path) -> None:
    # The units check is advisory: a file omitting the attribute must not fail
    # over metadata the pipeline does not otherwise rely on (ADR-21).
    path = write_scene(
        tmp_path / "nounits.nc",
        lons=[INSIDE_LON],
        lats=[INSIDE_LAT],
        no2=[2.0e-4],
        qa=[0.9],
        lat_units=None,
        lon_units=None,
    )
    with open_nc(path) as ds:
        assert "latitude" in ds.variables


@pytest.mark.parametrize(
    "lats, lons, expected",
    [
        ([4_500_000.0], [500_000.0], "latitude"),  # UTM metres
        ([39.5], [12_000_000.0], "longitude"),  # Web Mercator metres
        ([95.0], [116.0], "latitude"),  # just past the pole
        ([39.5], [200.0], "longitude"),  # 0-360 convention, not +/-180
    ],
)
def test_open_rejects_non_geographic_coordinates(
    tmp_path: Path, lats: list[float], lons: list[float], expected: str
) -> None:
    # A projected CRS would otherwise clip to an empty ROI and read as missing
    # data rather than as a bad file (ADR-21).
    path = write_scene(
        tmp_path / "projected.nc", lons=lons, lats=lats, no2=[2.0e-4], qa=[0.9]
    )
    with pytest.raises(RasterError, match=expected):
        open_nc(path)


@pytest.mark.parametrize(
    "lat_units, lon_units",
    [("metres", "degrees_east"), ("degrees_north", "metres")],
)
def test_open_rejects_contradictory_units(
    tmp_path: Path, lat_units: str, lon_units: str
) -> None:
    path = write_scene(
        tmp_path / "badunits.nc",
        lons=[INSIDE_LON],
        lats=[INSIDE_LAT],
        no2=[2.0e-4],
        qa=[0.9],
        lat_units=lat_units,
        lon_units=lon_units,
    )
    with pytest.raises(RasterError, match="expected"):
        open_nc(path)


def test_open_validates_degrees_not_datum(tmp_path: Path) -> None:
    # Degrees on WGS84 and degrees on another geodetic datum are numerically
    # indistinguishable, and no attribute in the file distinguishes them, so
    # open_nc cannot and does not gate on datum (ADR-21). Coordinates that are
    # valid degrees are accepted whatever datum produced them — this documents
    # the limit of the check rather than pretending it is stronger.
    path = write_scene(
        tmp_path / "degrees.nc",
        lons=[INSIDE_LON],
        lats=[INSIDE_LAT],
        no2=[2.0e-4],
        qa=[0.9],
    )
    with open_nc(path) as ds:
        assert float(ds["latitude"].max()) == pytest.approx(INSIDE_LAT, abs=1e-4)


# --- apply_qa_mask -----------------------------------------------------------


def test_qa_mask_nans_pixels_below_the_threshold(scene: Path) -> None:
    with open_nc(scene) as ds:
        masked = apply_qa_mask(ds)
        no2 = masked[NO2_VARIABLE].values.ravel()
    assert not np.isnan(no2[0])  # qa 0.9
    assert np.isnan(no2[1])  # qa 0.1
    assert not np.isnan(no2[2])  # qa 1.0


def test_qa_mask_default_is_the_esa_threshold() -> None:
    assert TROPOMI_OFFL_QA_THRESHOLD == 0.75


def test_qa_mask_honours_a_custom_threshold(scene: Path) -> None:
    with open_nc(scene) as ds:
        no2 = apply_qa_mask(ds, threshold=0.05)[NO2_VARIABLE].values.ravel()
    assert not np.isnan(no2[1])


def test_qa_mask_leaves_qa_value_intact(scene: Path) -> None:
    # Pass rates are computed after masking, so qa_value must survive.
    with open_nc(scene) as ds:
        masked = apply_qa_mask(ds)
        assert int(masked[QA_VARIABLE].notnull().sum()) == 3


def test_qa_mask_does_not_mutate_its_input(scene: Path) -> None:
    with open_nc(scene) as ds:
        before = int(ds[NO2_VARIABLE].notnull().sum())
        apply_qa_mask(ds)
        assert int(ds[NO2_VARIABLE].notnull().sum()) == before


# --- clip_to_roi -------------------------------------------------------------


def test_clip_nans_pixels_outside_the_box(scene: Path) -> None:
    with open_nc(scene) as ds:
        no2 = clip_to_roi(ds, ROI)[NO2_VARIABLE].values.ravel()
    assert not np.isnan(no2[0])
    assert not np.isnan(no2[1])
    assert np.isnan(no2[2])


def test_clip_preserves_swath_shape(scene: Path) -> None:
    # latitude/longitude are 2-D variables, not axes: there is nothing to slice,
    # so the array keeps its shape and out-of-ROI pixels become NaN (ADR-18).
    with open_nc(scene) as ds:
        assert clip_to_roi(ds, ROI)[NO2_VARIABLE].shape == ds[NO2_VARIABLE].shape


def test_clip_masks_qa_alongside_no2(scene: Path) -> None:
    with open_nc(scene) as ds:
        qa = clip_to_roi(ds, ROI)[QA_VARIABLE].values.ravel()
    assert np.isnan(qa[2])


def test_clip_does_not_mutate_its_input(scene: Path) -> None:
    with open_nc(scene) as ds:
        before = int(ds[NO2_VARIABLE].notnull().sum())
        clip_to_roi(ds, ROI)
        assert int(ds[NO2_VARIABLE].notnull().sum()) == before


def test_clip_to_a_non_overlapping_roi_empties_the_scene(scene: Path) -> None:
    far = {**ROI, "min_lon": 0.0, "max_lon": 1.0, "min_lat": 0.0, "max_lat": 1.0}
    with open_nc(scene) as ds:
        assert int(clip_to_roi(ds, far)[QA_VARIABLE].notnull().sum()) == 0


# --- extract_roi_mean --------------------------------------------------------


def test_extract_returns_the_documented_keys(scene: Path) -> None:
    with open_nc(scene) as ds:
        row = extract_roi_mean(clip_to_roi(apply_qa_mask(ds), ROI), "BTH", "2019-01-02")
    assert set(row) == {
        "date",
        "roi_id",
        "no2_mean",
        "no2_pixel_count",
        "qa_pass_rate",
        "roi_pixel_total",
    }


def test_extract_computes_mean_count_and_pass_rate(scene: Path) -> None:
    with open_nc(scene) as ds:
        row = extract_roi_mean(clip_to_roi(apply_qa_mask(ds), ROI), "BTH", "2019-01-02")
    # Two pixels in the ROI, one clears QA.
    assert row["no2_pixel_count"] == 1
    assert row["roi_pixel_total"] == 2
    assert row["qa_pass_rate"] == pytest.approx(0.5)
    assert row["no2_mean"] == pytest.approx(2.0e-4, rel=1e-4)


def test_extract_on_a_non_overlapping_roi_reports_zero(scene: Path) -> None:
    far = {**ROI, "min_lon": 0.0, "max_lon": 1.0, "min_lat": 0.0, "max_lat": 1.0}
    with open_nc(scene) as ds:
        row = extract_roi_mean(clip_to_roi(apply_qa_mask(ds), far), "BTH", "2019-01-02")
    assert row["roi_pixel_total"] == 0
    assert row["no2_pixel_count"] == 0
    assert np.isnan(row["no2_mean"])
    assert np.isnan(row["qa_pass_rate"])


def test_extract_when_every_pixel_fails_qa(tmp_path: Path) -> None:
    # A fully clouded ROI-day: observed, but nothing usable. Pass rate is 0.0,
    # not NaN — the ROI *was* seen.
    path = write_scene(
        tmp_path / "cloudy.nc",
        lons=[INSIDE_LON, INSIDE_LON],
        lats=[INSIDE_LAT, INSIDE_LAT],
        no2=[2.0e-4, 3.0e-4],
        qa=[0.1, 0.2],
    )
    with open_nc(path) as ds:
        row = extract_roi_mean(clip_to_roi(apply_qa_mask(ds), ROI), "BTH", "2019-01-02")
    assert row["roi_pixel_total"] == 2
    assert row["no2_pixel_count"] == 0
    assert row["qa_pass_rate"] == pytest.approx(0.0)
    assert np.isnan(row["no2_mean"])


# --- flag_and_interpolate_gaps -----------------------------------------------


def _observations(dates: list[str], values: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.to_datetime(dates),
            "roi_id": ["BTH"] * len(dates),
            "no2_mean": values,
            "no2_pixel_count": [10] * len(dates),
            "qa_pass_rate": [0.9] * len(dates),
        }
    )


def test_gaps_completes_the_daily_index() -> None:
    df = _observations(["2019-01-01", "2019-01-04"], [1.0, 4.0])
    out = flag_and_interpolate_gaps(df, 3)
    assert list(out["date"].dt.strftime("%Y-%m-%d")) == [
        "2019-01-01",
        "2019-01-02",
        "2019-01-03",
        "2019-01-04",
    ]


def test_short_gap_is_linearly_interpolated() -> None:
    df = _observations(["2019-01-01", "2019-01-04"], [1.0, 4.0])
    out = flag_and_interpolate_gaps(df, 3).set_index("date")
    assert out.loc["2019-01-02", "no2_mean"] == pytest.approx(2.0)
    assert out.loc["2019-01-03", "no2_mean"] == pytest.approx(3.0)


def test_interpolated_rows_are_still_flagged_as_gaps() -> None:
    # A synthesised value must never be indistinguishable from a measured one
    # (ADR-19).
    df = _observations(["2019-01-01", "2019-01-03"], [1.0, 3.0])
    out = flag_and_interpolate_gaps(df, 3).set_index("date")
    assert bool(out.loc["2019-01-02", "gap"]) is True
    assert not np.isnan(out.loc["2019-01-02", "no2_mean"])


def test_observed_rows_are_not_flagged() -> None:
    df = _observations(["2019-01-01", "2019-01-02"], [1.0, 2.0])
    assert not flag_and_interpolate_gaps(df, 3)["gap"].any()


def test_gap_longer_than_the_limit_is_left_unfilled() -> None:
    # 4 missing days with a limit of 3: interpolating would invent a trend over
    # exactly the kind of sustained event the index exists to detect (ADR-08).
    df = _observations(["2019-01-01", "2019-01-06"], [1.0, 6.0])
    out = flag_and_interpolate_gaps(df, 3).set_index("date")
    assert out.loc["2019-01-02":"2019-01-05", "no2_mean"].isna().all()
    assert out.loc["2019-01-02":"2019-01-05", "gap"].all()


def test_gap_exactly_at_the_limit_is_filled() -> None:
    df = _observations(["2019-01-01", "2019-01-05"], [1.0, 5.0])
    out = flag_and_interpolate_gaps(df, 3).set_index("date")
    assert out.loc["2019-01-02":"2019-01-04", "no2_mean"].notna().all()


def test_synthesised_rows_carry_zero_pixels_and_nan_pass_rate() -> None:
    # qa_pass_rate NaN is what excludes interpolated days from the CIAI
    # composite; see ADR-19 for why that is intended, not incidental.
    df = _observations(["2019-01-01", "2019-01-03"], [1.0, 3.0])
    out = flag_and_interpolate_gaps(df, 3).set_index("date")
    assert out.loc["2019-01-02", "no2_pixel_count"] == 0
    assert np.isnan(out.loc["2019-01-02", "qa_pass_rate"])


def test_each_roi_gets_its_own_date_range() -> None:
    df = pd.concat(
        [
            _observations(["2019-01-01", "2019-01-03"], [1.0, 3.0]),
            _observations(["2019-02-01", "2019-02-02"], [1.0, 2.0]).assign(
                roi_id="YRD"
            ),
        ],
        ignore_index=True,
    )
    out = flag_and_interpolate_gaps(df, 3)
    # No January-to-February bridge is manufactured between the two ROIs.
    assert len(out[out["roi_id"] == "BTH"]) == 3
    assert len(out[out["roi_id"] == "YRD"]) == 2


def test_range_never_extends_beyond_observed_dates() -> None:
    df = _observations(["2019-01-05", "2019-01-06"], [1.0, 2.0])
    out = flag_and_interpolate_gaps(df, 3)
    assert out["date"].min() == pd.Timestamp("2019-01-05")
    assert out["date"].max() == pd.Timestamp("2019-01-06")


@pytest.mark.parametrize("bad", [0, -1, True, 2.5, "3"])
def test_invalid_gap_limit_raises(bad: object) -> None:
    df = _observations(["2019-01-01"], [1.0])
    with pytest.raises(ValueError, match="max_gap_interpolation_days"):
        flag_and_interpolate_gaps(df, bad)  # type: ignore[arg-type]


def test_empty_frame_is_handled() -> None:
    empty = pd.DataFrame(
        columns=["date", "roi_id", "no2_mean", "no2_pixel_count", "qa_pass_rate"]
    )
    assert flag_and_interpolate_gaps(empty, 3).empty


# --- build_no2_daily ---------------------------------------------------------


def test_build_produces_the_documented_schema(scene: Path, tmp_path: Path) -> None:
    dest = tmp_path / "no2_daily.parquet"
    df = build_no2_daily([scene], ROIS, max_gap_interpolation_days=3, dest=dest)

    assert list(df.columns) == list(NO2_DAILY_COLUMNS)
    assert df["no2_pixel_count"].dtype == "int64"
    assert df["qa_pass_rate"].dtype == "float64"
    assert df["no2_mean"].dtype == "float64"
    assert df["gap"].dtype == "bool"
    assert pd.api.types.is_datetime64_any_dtype(df["date"])


def test_build_writes_the_parquet_atomically(scene: Path, tmp_path: Path) -> None:
    dest = tmp_path / "nested" / "no2_daily.parquet"
    build_no2_daily([scene], ROIS, max_gap_interpolation_days=3, dest=dest)
    assert dest.exists()
    assert list(dest.parent.glob("*.tmp")) == []
    pd.read_parquet(dest)


def test_build_drops_the_intermediate_pixel_total(scene: Path, tmp_path: Path) -> None:
    df = build_no2_daily(
        [scene], ROIS, max_gap_interpolation_days=3, dest=tmp_path / "o.parquet"
    )
    assert "roi_pixel_total" not in df.columns


def test_build_enforces_date_roi_uniqueness(scene: Path, tmp_path: Path) -> None:
    df = build_no2_daily(
        [scene, scene], ROIS, max_gap_interpolation_days=3, dest=tmp_path / "o.parquet"
    )
    assert not df.duplicated(subset=["date", "roi_id"]).any()


def test_build_merges_same_day_scenes_by_pixel_count_weight(tmp_path: Path) -> None:
    # Three passing pixels at 1e-4 and one at 5e-4 must average to 2e-4, not to
    # the unweighted 3e-4 a naive mean of scene means would give.
    heavy = write_scene(
        tmp_path / "heavy.nc",
        lons=[INSIDE_LON] * 3,
        lats=[INSIDE_LAT] * 3,
        no2=[1.0e-4] * 3,
        qa=[0.9] * 3,
    )
    light = write_scene(
        tmp_path / "light.nc",
        lons=[INSIDE_LON],
        lats=[INSIDE_LAT],
        no2=[5.0e-4],
        qa=[0.9],
    )
    df = build_no2_daily(
        [heavy, light], ROIS, max_gap_interpolation_days=3, dest=tmp_path / "o.parquet"
    )

    assert len(df) == 1
    assert df.loc[0, "no2_mean"] == pytest.approx(2.0e-4, rel=1e-3)
    assert df.loc[0, "no2_pixel_count"] == 4


def test_build_recomputes_pass_rate_from_summed_totals(tmp_path: Path) -> None:
    # Averaging two ratios over different denominators is not the ratio of the
    # sums: 3/3 and 0/1 must give 3/4, not 0.5 (ADR-18).
    clear = write_scene(
        tmp_path / "clear.nc",
        lons=[INSIDE_LON] * 3,
        lats=[INSIDE_LAT] * 3,
        no2=[1.0e-4] * 3,
        qa=[0.9] * 3,
    )
    cloudy = write_scene(
        tmp_path / "cloudy.nc",
        lons=[INSIDE_LON],
        lats=[INSIDE_LAT],
        no2=[9.0e-4],
        qa=[0.1],
    )
    df = build_no2_daily(
        [clear, cloudy], ROIS, max_gap_interpolation_days=3, dest=tmp_path / "o.parquet"
    )
    assert df.loc[0, "qa_pass_rate"] == pytest.approx(0.75)


def test_build_omits_rois_the_scene_does_not_cover(scene: Path, tmp_path: Path) -> None:
    # An unobserved ROI must become a gap, not a fabricated zero-pixel row.
    rois = {
        "BTH": ROI,
        "FAR": {
            **ROI,
            "id": "FAR",
            "min_lon": 0.0,
            "max_lon": 1.0,
            "min_lat": 0.0,
            "max_lat": 1.0,
        },
    }
    df = build_no2_daily(
        [scene], rois, max_gap_interpolation_days=3, dest=tmp_path / "o.parquet"
    )
    assert set(df["roi_id"]) == {"BTH"}


def test_build_skips_an_unreadable_scene_and_continues(
    scene: Path, tmp_path: Path
) -> None:
    # One corrupt file out of thousands must not end a multi-hour aggregation.
    broken = tmp_path / "broken.nc"
    broken.write_bytes(b"corrupt")
    df = build_no2_daily(
        [broken, scene], ROIS, max_gap_interpolation_days=3, dest=tmp_path / "o.parquet"
    )
    assert len(df) == 1


def test_build_with_no_readable_scenes_returns_empty_schema(tmp_path: Path) -> None:
    broken = tmp_path / "broken.nc"
    broken.write_bytes(b"corrupt")
    df = build_no2_daily(
        [broken], ROIS, max_gap_interpolation_days=3, dest=tmp_path / "o.parquet"
    )
    assert df.empty
    assert list(df.columns) == list(NO2_DAILY_COLUMNS)


def test_build_rejects_empty_rois(scene: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="rois must not be empty"):
        build_no2_daily([scene], {}, max_gap_interpolation_days=3, dest=tmp_path / "o")


def test_build_rejects_an_invalid_gap_limit(scene: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="max_gap_interpolation_days"):
        build_no2_daily(
            [scene], ROIS, max_gap_interpolation_days=0, dest=tmp_path / "o.parquet"
        )


def test_build_accepts_roi_dataclasses_from_config(scene: Path, tmp_path: Path) -> None:
    from src.config import load_rois

    rois = {"BTH": load_rois()["BTH"]}
    df = build_no2_daily(
        [scene], rois, max_gap_interpolation_days=3, dest=tmp_path / "o.parquet"
    )
    assert set(df["roi_id"]) == {"BTH"}


def test_build_defaults_to_the_canonical_path(
    scene: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = tmp_path / "canonical.parquet"
    monkeypatch.setattr(raster, "DEFAULT_NO2_DAILY_PATH", dest)
    build_no2_daily([scene], ROIS, max_gap_interpolation_days=3)
    assert dest.exists()


# --- ADR-20: interpolated rows are features-only ------------------------------
# signal.build_ciai_score and model.build_features do not exist yet, so these
# tests lock in the *properties raster.py guarantees* that make ADR-20's rule
# hold. They are the characterisation tests referenced by ADR-20; when signal.py
# lands, its own tests must assert the exclusion directly rather than relying on
# NaN comparison semantics continuing to hold by accident.


def _interpolated_frame() -> pd.DataFrame:
    """One ROI observed on the 1st and 3rd; the 2nd is interpolated."""
    df = _observations(["2019-01-01", "2019-01-03"], [1.0, 3.0])
    return flag_and_interpolate_gaps(df, 3).set_index("date")


def test_interpolated_row_is_excluded_by_the_composite_threshold() -> None:
    out = _interpolated_frame()
    threshold = load_model_params().roi_qa_pass_rate_threshold

    interpolated = out.loc["2019-01-02"]
    observed = out.loc["2019-01-01"]

    # This is precisely the filter build_ciai_score applies (ADR-09).
    assert not (interpolated["qa_pass_rate"] >= threshold)
    assert observed["qa_pass_rate"] >= threshold


def test_interpolated_row_is_still_available_to_feature_engineering() -> None:
    # The same row that the composite rejects must remain usable for lags and
    # rolling means — that is the only reason ADR-08 interpolates at all.
    out = _interpolated_frame()
    interpolated = out.loc["2019-01-02"]

    assert not np.isnan(interpolated["no2_mean"])
    assert interpolated["no2_mean"] == pytest.approx(2.0)
    assert len(out) == 3  # unbroken daily index


def test_interpolated_row_is_identifiable_without_relying_on_nan() -> None:
    # A refactor that filled or coerced qa_pass_rate would silently admit
    # reconstructions into the composite. gap is the durable signal, and
    # compute_baseline must exclude on it (ADR-20).
    out = _interpolated_frame()
    assert bool(out.loc["2019-01-02", "gap"]) is True
    assert not out.loc[["2019-01-01", "2019-01-03"], "gap"].any()


def test_a_baseline_median_over_observed_rows_only_ignores_reconstructions() -> None:
    # ADR-20's baseline rule, expressed as the filter compute_baseline must use:
    # excluding gap rows changes the median, so the exclusion is load-bearing.
    out = _interpolated_frame().reset_index()
    with_reconstruction = out["no2_mean"].median()
    observed_only = out.loc[~out["gap"], "no2_mean"].median()

    assert with_reconstruction == pytest.approx(2.0)
    assert observed_only == pytest.approx(2.0)

    # Make the divergence unambiguous with an asymmetric gap.
    skewed = flag_and_interpolate_gaps(
        _observations(["2019-01-01", "2019-01-05"], [1.0, 9.0]), 3
    )
    assert skewed["no2_mean"].median() == pytest.approx(5.0)
    assert skewed.loc[~skewed["gap"], "no2_mean"].median() == pytest.approx(5.0)
    # Counts differ even where medians coincide: 5 rows vs 2 observations.
    assert len(skewed) == 5
    assert int((~skewed["gap"]).sum()) == 2


def test_build_leaves_a_prior_parquet_intact_when_the_write_fails(
    scene: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ADR-11's whole point: a Colab session dying mid-write must not corrupt the
    # canonical artifact that every later stage reads.
    dest = tmp_path / "no2_daily.parquet"
    first = build_no2_daily([scene], ROIS, max_gap_interpolation_days=3, dest=dest)

    def _boom(self: pd.DataFrame, target: object, **kwargs: object) -> None:
        Path(str(target)).write_bytes(b"half-written")
        raise OSError("session reset mid-write")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", _boom)
    with pytest.raises(OSError):
        build_no2_daily([scene], ROIS, max_gap_interpolation_days=3, dest=dest)

    monkeypatch.undo()
    pd.testing.assert_frame_equal(pd.read_parquet(dest), first)
    assert list(tmp_path.glob("*.tmp")) == []


# --- ADR-36: batched partials collapse to the same table as an unbatched run --


def _batch_fixture(tmp_path: Path) -> list[Path]:
    """Six scenes over three UTC dates, two scenes per date.

    2019-01-03 is the straddling date: its two scenes land in different batches
    under the 3-batch split below, which is precisely the case that breaks a
    naive per-batch mean.
    """
    spec = [
        ("a", "2019-01-02T03:21:33Z", [2.0e-4, 8.0e-4], [0.9, 0.4]),
        ("b", "2019-01-02T05:02:11Z", [3.0e-4, 7.0e-4], [0.8, 0.5]),
        ("c", "2019-01-03T03:10:00Z", [4.0e-4, 6.0e-4], [0.95, 0.3]),
        ("d", "2019-01-03T04:55:00Z", [5.0e-4, 9.0e-4], [0.85, 0.2]),
        ("e", "2019-01-04T03:30:00Z", [1.0e-4, 2.5e-4], [0.99, 0.6]),
        ("f", "2019-01-04T05:15:00Z", [6.0e-4, 3.5e-4], [0.77, 0.45]),
    ]
    paths = []
    for tag, start, no2, qa in spec:
        paths.append(
            write_scene(
                tmp_path / f"S5P_OFFL_{tag}.nc",
                lons=[INSIDE_LON, INSIDE_LON, OUTSIDE_LON],
                lats=[INSIDE_LAT, INSIDE_LAT, OUTSIDE_LAT],
                no2=[*no2, 5.0e-4],
                qa=[*qa, 0.99],
                coverage_start=start,
            )
        )
    return paths


def test_batched_partials_collapse_to_the_unbatched_table(tmp_path: Path) -> None:
    """The claim ADR-36 rests on, stated as a test.

    Without this, batching is an assertion rather than a guarantee. Compared
    with ``rtol=1e-12`` rather than ``==``: float64 addition is not
    associative, so summing in a different order changes the last bits. That
    difference is expected and is not a design failure — a strict equality
    check here would fail on correct code.
    """
    scenes = _batch_fixture(tmp_path)

    one_shot = collapse_partials(
        build_scene_partials(scenes, ROIS),
        max_gap_interpolation_days=3,
        dest=tmp_path / "one.parquet",
    )

    # Three batches of two, splitting 2019-01-03's two scenes across a boundary.
    accumulated = pd.concat(
        [build_scene_partials(scenes[i : i + 2], ROIS) for i in (0, 2, 4)],
        ignore_index=True,
    )
    batched = collapse_partials(
        accumulated,
        max_gap_interpolation_days=3,
        dest=tmp_path / "three.parquet",
    )

    pd.testing.assert_frame_equal(one_shot, batched, rtol=1e-12)


def test_a_straddling_date_is_the_case_that_would_break_a_naive_split(
    tmp_path: Path,
) -> None:
    # Guards the fixture itself: if 2019-01-03 ever stopped being split across
    # two batches, the test above would still pass while proving nothing.
    scenes = _batch_fixture(tmp_path)
    first = build_scene_partials(scenes[2:3], ROIS)
    second = build_scene_partials(scenes[3:4], ROIS)
    straddle = pd.Timestamp("2019-01-03")
    assert straddle in set(first["date"])
    assert straddle in set(second["date"])
    # And each half alone carries only part of the day's pixels. Summed, not
    # .iloc[0]: since ADR-36's idempotency fix a date carries one row per
    # contributing scene, so the first row is only one scene's share.
    combined = build_scene_partials(scenes[2:4], ROIS)
    assert int(
        combined.loc[combined["date"] == straddle, "no2_pixel_count"].sum()
    ) > int(first.loc[first["date"] == straddle, "no2_pixel_count"].sum())


def test_partials_are_additive_across_batches(tmp_path: Path) -> None:
    scenes = _batch_fixture(tmp_path)
    whole = build_scene_partials(scenes, ROIS)
    halves = pd.concat(
        [
            build_scene_partials(scenes[:3], ROIS),
            build_scene_partials(scenes[3:], ROIS),
        ],
        ignore_index=True,
    )
    regrouped = (
        halves.groupby(["scene_name", "date", "roi_id"], sort=True)[
            ["no2_weighted_sum", "no2_pixel_count", "qa_pass_count", "qa_total_count"]
        ]
        .sum()
        .reset_index()
    )
    pd.testing.assert_frame_equal(
        whole.reset_index(drop=True), regrouped[list(PARTIALS_COLUMNS)], rtol=1e-12
    )


def test_partials_carry_the_documented_columns(tmp_path: Path) -> None:
    partials = build_scene_partials(_batch_fixture(tmp_path), ROIS)
    assert list(partials.columns) == list(PARTIALS_COLUMNS)
    assert not partials.empty


def test_append_partials_accumulates_atomically(tmp_path: Path) -> None:
    scenes = _batch_fixture(tmp_path)
    dest = tmp_path / "processed" / "no2_partials.parquet"

    append_partials(build_scene_partials(scenes[:2], ROIS), dest)
    first_len = len(pd.read_parquet(dest))
    append_partials(build_scene_partials(scenes[2:], ROIS), dest)

    stored = pd.read_parquet(dest)
    assert len(stored) > first_len
    assert list(stored.columns) == list(PARTIALS_COLUMNS)
    assert list(tmp_path.rglob("*.tmp")) == []


def test_collapsing_appended_partials_matches_the_unbatched_table(
    tmp_path: Path,
) -> None:
    # The end-to-end shape of the real loop: append per batch, collapse once.
    scenes = _batch_fixture(tmp_path)
    dest = tmp_path / "no2_partials.parquet"
    for start in (0, 2, 4):
        append_partials(build_scene_partials(scenes[start : start + 2], ROIS), dest)

    via_disk = collapse_partials(
        pd.read_parquet(dest),
        max_gap_interpolation_days=3,
        dest=tmp_path / "via_disk.parquet",
    )
    one_shot = build_no2_daily(
        scenes, ROIS, max_gap_interpolation_days=3, dest=tmp_path / "one.parquet"
    )
    pd.testing.assert_frame_equal(one_shot, via_disk, rtol=1e-12)


def test_empty_partials_collapse_without_error(tmp_path: Path) -> None:
    empty = build_scene_partials([], ROIS)
    out = collapse_partials(
        empty, max_gap_interpolation_days=3, dest=tmp_path / "empty.parquet"
    )
    assert out.empty


@pytest.mark.parametrize("dropped", ["no2_weighted_sum", "qa_total_count"])
def test_collapse_rejects_a_partials_frame_missing_a_column(
    tmp_path: Path, dropped: str
) -> None:
    partials = build_scene_partials(_batch_fixture(tmp_path), ROIS)
    with pytest.raises(ValueError, match=dropped):
        collapse_partials(
            partials.drop(columns=[dropped]),
            max_gap_interpolation_days=3,
            dest=tmp_path / "x.parquet",
        )


def test_reappending_a_batch_does_not_double_count_it(tmp_path: Path) -> None:
    """The crash-resume defect, reproduced against fixtures.

    ADR-36's loop appends partials, records the manifest, then deletes. A crash
    between the first two leaves the partials written and the batch unrecorded,
    so the resumed run re-processes exactly those scenes. Before the append was
    made idempotent, their contribution was summed twice — doubling
    ``no2_pixel_count`` and, on any date that also received a contribution from
    another batch, skewing ``qa_pass_rate``.

    Found by ``scripts/rehearse_batch_loop.py`` against real scenes. This is the
    fixture-level reproduction; it fails against the pre-fix ``append_partials``.
    """
    scenes = _batch_fixture(tmp_path)
    dest = tmp_path / "partials.parquet"

    # The clean path: batch 0 once, batch 1 once.
    append_partials(build_scene_partials(scenes[:3], ROIS), dest)
    append_partials(build_scene_partials(scenes[3:], ROIS), dest)
    clean = collapse_partials(
        pd.read_parquet(dest),
        max_gap_interpolation_days=3,
        dest=tmp_path / "clean.parquet",
    )

    # The crashed path: batch 0 appended, crash before the manifest, resume
    # re-processes batch 0 and then batch 1.
    crashed = tmp_path / "crashed.parquet"
    append_partials(build_scene_partials(scenes[:3], ROIS), crashed)
    append_partials(build_scene_partials(scenes[:3], ROIS), crashed)  # the resume
    append_partials(build_scene_partials(scenes[3:], ROIS), crashed)
    resumed = collapse_partials(
        pd.read_parquet(crashed),
        max_gap_interpolation_days=3,
        dest=tmp_path / "resumed.parquet",
    )

    pd.testing.assert_frame_equal(clean, resumed, rtol=1e-12)


def test_partials_carry_the_contributing_scene_name(tmp_path: Path) -> None:
    # The identity that makes the append idempotent.
    scenes = _batch_fixture(tmp_path)
    partials = build_scene_partials(scenes[:2], ROIS)
    assert set(partials["scene_name"]) == {scenes[0].name, scenes[1].name}
    assert not partials.duplicated(subset=["scene_name", "date", "roi_id"]).any()


def test_two_scenes_on_one_date_stay_separate_rows_until_collapse(
    tmp_path: Path,
) -> None:
    # Aggregating within the batch would destroy the identity the append needs,
    # so the sum is deferred to collapse_partials.
    scenes = _batch_fixture(tmp_path)
    partials = build_scene_partials(scenes[:2], ROIS)  # both are 2019-01-02
    same_day = partials.loc[partials["date"] == pd.Timestamp("2019-01-02")]
    assert len(same_day) == 2
