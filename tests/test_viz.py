"""Tests for src/viz.py.

Figures are inspected as objects — trace counts, axis wiring, marker values —
rather than rendered, so nothing here needs a browser or an image backend.
Fixtures are small synthetic frames (testing_strategy.md).

Two assertions carry real weight. The LNY annotations are checked against
`calendar_utils.get_lny_dates` rather than a literal date table, which is the
executable form of ADR-05's no-hardcoding rule. And the exported dashboard is
checked for external *load-time* references — see the note on
`test_exported_dashboard_loads_nothing_from_the_network`.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest
import shap

from src.calendar_utils import get_lny_dates
from src.config import ROI
from src.viz import (
    VizError,
    export_dashboard,
    make_roi_map,
    make_shap_summary,
    make_timeseries,
)

ROIS = {
    "BTH": ROI("BTH", "Beijing-Tianjin-Hebei", 114.0, 38.5, 118.0, 41.0, "Steel"),
    "YRD": ROI("YRD", "Yangtze River Delta", 118.0, 29.5, 122.0, 32.5, "Electronics"),
}


def _anomaly(values_by_roi: dict[str, list[float]], start: str = "2020-01-01"):
    rows = []
    for roi_id, values in values_by_roi.items():
        dates = pd.date_range(start, periods=len(values), freq="D")
        rows.append(
            pd.DataFrame(
                {
                    "date": dates,
                    "roi_id": roi_id,
                    "wind_corrected_anomaly": values,
                }
            )
        )
    return pd.concat(rows, ignore_index=True)


def _ciai(start: str = "2019-01-01", days: int = 800) -> pd.DataFrame:
    dates = pd.date_range(start, periods=days, freq="D")
    rng = np.random.default_rng(3)
    return pd.DataFrame({"date": dates, "ciai_score": rng.normal(0.0, 0.1, days)})


def _pmi(start: str = "2019-01-01", months: int = 27) -> pd.DataFrame:
    dates = pd.date_range(start, periods=months, freq="MS")
    rng = np.random.default_rng(4)
    return pd.DataFrame(
        {
            "date": dates,
            "pmi_nbs": rng.uniform(46.0, 54.0, months),
            "pmi_caixin": rng.uniform(46.0, 54.0, months),
        }
    )


def _explanation(n_features: int = 4) -> shap.Explanation:
    rng = np.random.default_rng(5)
    return shap.Explanation(
        values=rng.normal(0.0, 1.0, (40, n_features)),
        feature_names=[f"feat_{i}" for i in range(n_features)],
    )


# --- make_roi_map ------------------------------------------------------------


def test_roi_map_is_one_trace_with_a_marker_per_configured_roi() -> None:
    figure = make_roi_map(_anomaly({"BTH": [0.1, 0.2], "YRD": [-0.3, -0.4]}), ROIS)
    assert isinstance(figure, go.Figure)
    assert len(figure.data) == 1
    assert len(figure.data[0].lon) == 2


def test_markers_sit_at_the_bounding_box_centroid() -> None:
    figure = make_roi_map(_anomaly({"BTH": [0.1]}), ROIS)
    trace = figure.data[0]
    assert trace.lon[0] == pytest.approx((114.0 + 118.0) / 2)
    assert trace.lat[0] == pytest.approx((38.5 + 41.0) / 2)


def test_colour_is_the_latest_non_null_anomaly_not_the_mean() -> None:
    # The map answers "where is activity unusual right now".
    figure = make_roi_map(_anomaly({"BTH": [0.1, 0.2, 0.9]}), ROIS)
    assert figure.data[0].marker.color[0] == pytest.approx(0.9)


def test_a_trailing_null_falls_through_to_the_last_real_observation() -> None:
    figure = make_roi_map(_anomaly({"BTH": [0.1, 0.7, np.nan]}), ROIS)
    assert figure.data[0].marker.color[0] == pytest.approx(0.7)


def test_the_colour_scale_is_diverging_and_centred_on_zero() -> None:
    # The anomaly is signed; a sequential scale would misrepresent it.
    figure = make_roi_map(_anomaly({"BTH": [0.1], "YRD": [-0.5]}), ROIS)
    assert figure.data[0].marker.cmid == 0.0


def test_hover_exposes_the_roi_name_and_primary_sector() -> None:
    figure = make_roi_map(_anomaly({"BTH": [0.1]}), ROIS)
    assert list(figure.data[0].customdata[0]) == ["Beijing-Tianjin-Hebei", "Steel"]


def test_an_roi_absent_from_config_is_skipped_rather_than_mislocated() -> None:
    frame = _anomaly({"BTH": [0.1], "ZZZ": [0.9]})
    figure = make_roi_map(frame, ROIS)
    assert len(figure.data[0].lon) == 1


def test_a_map_with_nothing_to_colour_raises() -> None:
    frame = _anomaly({"BTH": [np.nan, np.nan]})
    with pytest.raises(VizError, match="nothing to map"):
        make_roi_map(frame, ROIS)


def test_roi_map_missing_column_raises_naming_it() -> None:
    frame = _anomaly({"BTH": [0.1]}).drop(columns=["wind_corrected_anomaly"])
    with pytest.raises(VizError, match="wind_corrected_anomaly"):
        make_roi_map(frame, ROIS)


# --- make_timeseries ---------------------------------------------------------


def test_timeseries_draws_ciai_plus_both_pmi_series() -> None:
    figure = make_timeseries(_ciai(), _pmi())
    assert len(figure.data) == 3
    assert [trace.yaxis for trace in figure.data] == ["y", "y2", "y2"]


def test_timeseries_has_two_independent_y_axes() -> None:
    # CIAI is a relative anomaly near zero, PMI a diffusion index near 50;
    # one shared axis would flatten CIAI into a horizontal line.
    figure = make_timeseries(_ciai(), _pmi())
    assert figure.layout.yaxis2.overlaying == "y"
    assert figure.layout.yaxis2.side == "right"
    assert figure.layout.yaxis.side == "left"


def test_the_legend_marks_nbs_as_pre_registered_and_caixin_as_robustness() -> None:
    # ADR-33: a reader must not mistake the second line for a second chance
    # at the Phase 4 gate.
    names = [trace.name for trace in make_timeseries(_ciai(), _pmi()).data]
    assert "pre-registered" in names[1]
    assert "robustness" in names[2]


def test_lny_annotations_come_from_the_calendar_not_a_hardcoded_table() -> None:
    # The executable form of ADR-05: LNY drifts by up to four weeks a year, so
    # a literal date table in viz.py would silently rot.
    ciai = _ciai(start="2019-01-01", days=800)  # spans 2019-2021
    figure = make_timeseries(ciai, _pmi())
    years = list(range(2019, 2022))
    expected = {f"LNY {d.year}" for d in get_lny_dates(years)}

    annotated = {a.text for a in figure.layout.annotations if a.text.startswith("LNY")}
    assert annotated == expected

    # And the lines sit on the real dates, not just carry the right labels.
    drawn = {pd.Timestamp(shape.x0).normalize() for shape in figure.layout.shapes}
    for lny in get_lny_dates(years):
        assert lny.normalize() in drawn


def test_the_covid_window_is_annotated() -> None:
    figure = make_timeseries(_ciai(), _pmi())
    texts = [a.text for a in figure.layout.annotations]
    assert any("COVID" in text for text in texts)


def test_timeseries_missing_column_raises_naming_it() -> None:
    with pytest.raises(VizError, match="pmi_nbs"):
        make_timeseries(_ciai(), _pmi().drop(columns=["pmi_nbs"]))


# --- make_shap_summary -------------------------------------------------------


def test_shap_summary_is_one_trace_with_a_point_per_feature() -> None:
    figure = make_shap_summary(_explanation(4))
    assert len(figure.data) == 1
    assert len(figure.data[0].y) == 4


def test_features_are_ranked_by_mean_absolute_shap_strongest_at_the_top() -> None:
    values = np.array([[10.0, -1.0, 0.1], [-10.0, 1.0, -0.1]])
    explanation = shap.Explanation(
        values=values, feature_names=["strong", "middle", "weak"]
    )
    figure = make_shap_summary(explanation)
    # Plotly stacks the first category at the bottom, so ascending order here
    # renders as strongest-at-the-top.
    assert list(figure.data[0].y) == ["weak", "middle", "strong"]
    assert figure.data[0].x[-1] == pytest.approx(10.0)


def test_signed_shap_values_do_not_cancel_to_zero_importance() -> None:
    # A feature pushing hard in both directions is influential, not irrelevant.
    values = np.array([[5.0], [-5.0]])
    figure = make_shap_summary(
        shap.Explanation(values=values, feature_names=["swinger"])
    )
    assert figure.data[0].x[0] == pytest.approx(5.0)


def test_an_explanation_without_feature_names_raises() -> None:
    rng = np.random.default_rng(6)
    with pytest.raises(VizError, match="no feature names"):
        make_shap_summary(shap.Explanation(values=rng.normal(0, 1, (5, 2))))


# --- export_dashboard --------------------------------------------------------


def _dashboard(tmp_path: Path) -> tuple[Path, str]:
    figures = [
        make_roi_map(_anomaly({"BTH": [0.1], "YRD": [-0.2]}), ROIS),
        make_timeseries(_ciai(), _pmi()),
        make_shap_summary(_explanation()),
    ]
    dest = tmp_path / "figures" / "dashboard.html"
    export_dashboard(figures, dest)
    return dest, dest.read_text(encoding="utf-8")


def test_dashboard_is_written_with_parents_created_and_no_temp_left(
    tmp_path: Path,
) -> None:
    dest, html = _dashboard(tmp_path)
    assert dest.exists()
    assert list(tmp_path.rglob("*.tmp")) == []
    assert html.startswith("<!DOCTYPE html>")


def test_every_figure_reaches_the_document(tmp_path: Path) -> None:
    _, html = _dashboard(tmp_path)
    assert html.count("Plotly.newPlot") >= 3


def test_the_plotly_library_is_inlined_exactly_once(tmp_path: Path) -> None:
    # include_plotlyjs="inline" on the first figure and False on the rest: the
    # ~3 MB bundle must be embedded, but only one copy of it.
    _, html = _dashboard(tmp_path)
    assert len(html) > 1_000_000
    assert html.count("<script") == 5  # one bundle + one per figure + MathJax


def test_exported_dashboard_loads_nothing_from_the_network(tmp_path: Path) -> None:
    """No external resource is fetched when the page loads.

    Asserted against the *markup* rather than by searching the whole file for
    the substring ``cdn.plot.ly``. Plotly 6.9.0's own minified source contains
    that string as the default value of its ``topojsonURL`` option, and a
    ``maki`` icon URL inside the map code, so a raw substring search fails on
    every correctly-inlined page and would never pass. What actually matters
    is that nothing is *referenced* for loading, which is what these check.
    """
    _, html = _dashboard(tmp_path)
    assert re.search(r"<script[^>]+\bsrc\s*=", html) is None
    assert re.search(r'<link[^>]+href\s*=\s*"http', html) is None
    assert re.search(r'<(?:img|iframe)[^>]+src\s*=\s*"http', html) is None


def test_exporting_no_figures_raises(tmp_path: Path) -> None:
    with pytest.raises(VizError, match="no figures"):
        export_dashboard([], tmp_path / "empty.html")
