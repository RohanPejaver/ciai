"""Plotly figure factories and the self-contained dashboard writer.

Phase 5. Every function here returns a :class:`plotly.graph_objects.Figure` and
nothing else writes a file except :func:`export_dashboard`. There is no
business logic in this module: aggregation, correction, and scoring all happen
upstream, so a figure can never disagree with the artifact it was drawn from.

Two things are settled by ADR-34 and visible in the code:

* :func:`make_roi_map` takes the **per-ROI** anomaly table, not the composite.
  ``ciai_daily.parquet`` has no ``roi_id`` — the composite is a single national
  number with no per-ROI decomposition — so colouring a map from it was never
  possible.
* The map uses the MapLibre ``Scattermap`` trace, not the deprecated
  ``Scattermapbox``. The pinned plotly is **6.9.0** (``requirements.lock``),
  where ``scatter_mapbox`` still exists but is deprecated. One code path is
  written for the pinned version; there is no runtime version fallback.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import shap

from src.calendar_utils import get_lny_dates

LOGGER = logging.getLogger(__name__)

# The first COVID-19 industrial shutdown in China. A historical event with
# published dates, not a project judgment call, so it is a named constant per
# the magic-number exemption in docs/coding_standards.md. Phase 2's DoD names
# this exact window (implementation_roadmap.md).
COVID_WINDOW_START = pd.Timestamp("2020-02-01")
COVID_WINDOW_END = pd.Timestamp("2020-03-31")

# Signed data needs a diverging scale anchored at zero: on a sequential scale a
# -0.4 anomaly and a +0.1 anomaly are just "two shades", which misrepresents
# the one quantity the map exists to show.
ANOMALY_COLORSCALE = "RdBu_r"

# Token-free basemap. MapLibre resolves this style name client-side.
MAP_STYLE = "carto-positron"


class VizError(ValueError):
    """A frame handed to a figure factory does not satisfy its contract."""


def make_roi_map(anomaly_df: pd.DataFrame, rois: dict) -> go.Figure:
    """Map each ROI at its bounding-box centroid, coloured by latest anomaly.

    Colour is each ROI's **most recent non-null** ``wind_corrected_anomaly``,
    not its mean: the map answers "where is activity unusual right now", and a
    three-year mean would answer a different question while looking identical.

    The scale is diverging and centred on zero because the anomaly is signed —
    a relative deviation from baseline, where the sign is the whole message.

    Args:
        anomaly_df: The ``anomaly_daily`` table — ``date``, ``roi_id``,
            ``wind_corrected_anomaly``.
        rois: ``roi_id`` to :class:`~src.config.ROI`, from
            ``config.load_rois``. Supplies the bounding box each marker is
            centred in, plus the name and sector shown on hover.

    Returns:
        A one-trace figure. The basemap tiles are fetched by the viewer's
        browser, so the map needs network access to draw its backdrop even
        though the data itself is embedded.

    Raises:
        VizError: If a required column is missing, or if no ROI has a non-null
            corrected anomaly to colour by.
    """
    _require_columns(
        anomaly_df, ("date", "roi_id", "wind_corrected_anomaly"), "anomaly_df"
    )

    frame = anomaly_df.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    scored = frame.loc[frame["wind_corrected_anomaly"].notna()].sort_values("date")
    latest = scored.groupby("roi_id").last()

    lons, lats, values, labels, sectors = [], [], [], [], []
    for roi_id, row in latest.iterrows():
        roi = rois.get(roi_id)
        if roi is None:
            LOGGER.warning("ROI %s is in the data but not in config; skipping", roi_id)
            continue
        lons.append((roi.min_lon + roi.max_lon) / 2.0)
        lats.append((roi.min_lat + roi.max_lat) / 2.0)
        values.append(float(row["wind_corrected_anomaly"]))
        labels.append(roi.name)
        sectors.append(roi.primary_sector)

    if not values:
        raise VizError(
            "make_roi_map: no ROI has a non-null wind_corrected_anomaly to "
            "colour by. There is nothing to map."
        )

    figure = go.Figure(
        go.Scattermap(
            lon=lons,
            lat=lats,
            mode="markers",
            marker=go.scattermap.Marker(
                size=24,
                color=values,
                colorscale=ANOMALY_COLORSCALE,
                cmid=0.0,
                colorbar=go.scattermap.marker.ColorBar(
                    title="Wind-corrected<br>anomaly"
                ),
            ),
            customdata=list(zip(labels, sectors)),
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>%{customdata[1]}"
                "<br>Anomaly: %{marker.color:+.3f}<extra></extra>"
            ),
        )
    )
    figure.update_layout(
        title="CIAI — latest wind-corrected anomaly by ROI",
        map={
            "style": MAP_STYLE,
            "center": {
                "lon": sum(lons) / len(lons),
                "lat": sum(lats) / len(lats),
            },
            "zoom": 3,
        },
        margin={"l": 0, "r": 0, "t": 40, "b": 0},
    )
    return figure


def make_timeseries(ciai_df: pd.DataFrame, pmi_df: pd.DataFrame) -> go.Figure:
    """Plot CIAI against PMI on a dual axis, with COVID and every LNY marked.

    Two axes because the two series share no unit: CIAI is a dimensionless
    relative anomaly centred near zero, PMI a diffusion index centred on 50.
    Forcing them onto one axis would flatten CIAI into a horizontal line.

    Both PMI series are drawn. Per ADR-33 ``pmi_nbs`` is the pre-registered
    series the Phase 4 gate is judged on and ``pmi_caixin`` is a robustness
    check; the legend says so, so a reader cannot mistake the second line for a
    second chance at the gate.

    Lunar New Year dates come from ``calendar_utils.get_lny_dates`` for exactly
    the years present in the data. They are never hardcoded — LNY drifts by up
    to four weeks, so a literal table silently rots (ADR-05).

    Args:
        ciai_df: The ``ciai_daily`` table — ``date`` and ``ciai_score``.
        pmi_df: Output of ``validation.load_pmi``.

    Returns:
        A three-trace figure: CIAI on the left axis, both PMI series right.

    Raises:
        VizError: If a required column is missing from either frame.
    """
    _require_columns(ciai_df, ("date", "ciai_score"), "ciai_df")
    _require_columns(pmi_df, ("date", "pmi_nbs", "pmi_caixin"), "pmi_df")

    ciai = ciai_df.copy()
    ciai["date"] = pd.to_datetime(ciai["date"])
    pmi = pmi_df.copy()
    pmi["date"] = pd.to_datetime(pmi["date"])

    figure = go.Figure(
        [
            go.Scatter(
                x=ciai["date"],
                y=ciai["ciai_score"],
                name="CIAI",
                mode="lines",
                yaxis="y",
            ),
            go.Scatter(
                x=pmi["date"],
                y=pmi["pmi_nbs"],
                name="PMI — NBS (pre-registered)",
                mode="lines+markers",
                yaxis="y2",
            ),
            go.Scatter(
                x=pmi["date"],
                y=pmi["pmi_caixin"],
                name="PMI — Caixin (robustness check)",
                mode="lines+markers",
                yaxis="y2",
            ),
        ]
    )

    figure.add_vrect(
        x0=COVID_WINDOW_START,
        x1=COVID_WINDOW_END,
        fillcolor="grey",
        opacity=0.2,
        line_width=0,
        annotation_text="COVID shutdown",
        annotation_position="top left",
    )

    span_years = range(
        int(ciai["date"].dt.year.min()), int(ciai["date"].dt.year.max()) + 1
    )
    for lny in get_lny_dates(list(span_years)):
        figure.add_vline(
            x=lny,
            line_dash="dot",
            line_color="firebrick",
            annotation_text=f"LNY {lny.year}",
            annotation_position="top right",
        )

    figure.update_layout(
        title="CIAI against China manufacturing PMI",
        xaxis={"title": "Date"},
        yaxis={"title": "CIAI (relative anomaly)", "side": "left"},
        yaxis2={
            "title": "PMI (diffusion index)",
            "side": "right",
            "overlaying": "y",
        },
        legend={"orientation": "h", "y": -0.2},
    )
    return figure


def make_shap_summary(shap_values: shap.Explanation) -> go.Figure:
    """Rank features by mean absolute SHAP value, strongest at the top.

    Mean *absolute* value, because a feature that pushes predictions hard in
    both directions is influential; averaging the signed values would cancel it
    to near zero and rank it as irrelevant.

    Args:
        shap_values: Output of ``model.compute_shap``. Feature names are read
            off the :class:`shap.Explanation` rather than passed separately,
            which is what keeps the labels attached to the right bars.

    Returns:
        A one-trace horizontal dot plot.

    Raises:
        VizError: If the explanation carries no feature names.
    """
    names = getattr(shap_values, "feature_names", None)
    if not names:
        raise VizError(
            "make_shap_summary: the Explanation carries no feature names, so its "
            "values cannot be labelled. Pass the Explanation from "
            "model.compute_shap rather than a bare array."
        )

    importance = (
        pd.Series(
            abs(shap_values.values).mean(axis=0),
            index=list(names),
            name="mean_abs_shap",
        )
        # Ascending: plotly stacks the first category at the bottom, so this
        # puts the strongest feature at the top of the chart.
        .sort_values(ascending=True)
    )

    figure = go.Figure(
        go.Scatter(
            x=importance.to_numpy(),
            y=importance.index.tolist(),
            mode="markers",
            marker={"size": 12},
            hovertemplate="%{y}: %{x:.4f}<extra></extra>",
        )
    )
    figure.update_layout(
        title="Feature importance — mean |SHAP| value",
        xaxis={"title": "Mean |SHAP| value"},
        yaxis={"title": "Feature", "type": "category"},
    )
    return figure


def export_dashboard(figures: list[go.Figure], path: Path) -> None:
    """Compose figures into one genuinely self-contained HTML file.

    The plotly bundle is inlined into the **first** figure
    (``include_plotlyjs="inline"``) and omitted from the rest
    (``include_plotlyjs=False``), so the ~3 MB library is embedded exactly
    once. The alternative default, a CDN ``<script src>``, produces a file that
    renders blank offline or after the CDN moves — which is a poor property for
    an artifact whose whole purpose is to be shared and opened later.

    Written atomically for the ADR-11 reason: a half-written dashboard still
    opens in a browser and shows a partial, plausible-looking page.

    Args:
        figures: Figures to stack vertically, in order. Must be non-empty.
        path: Destination ``.html``. Parent directories are created if absent.

    Raises:
        VizError: If ``figures`` is empty — there would be no first figure to
            carry the inlined library.
        OSError: If the file cannot be written. The canonical path is left
            untouched in that case.
    """
    if not figures:
        raise VizError("export_dashboard: no figures to write.")

    fragments = [
        figure.to_html(
            full_html=False,
            include_plotlyjs="inline" if index == 0 else False,
        )
        for index, figure in enumerate(figures)
    ]
    document = (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>CIAI Dashboard</title>\n</head>\n<body>\n"
        + "\n".join(fragments)
        + "\n</body>\n</html>\n"
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.tmp")
    try:
        partial.write_text(document, encoding="utf-8")
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)
    LOGGER.info("Wrote %d figures to %s", len(figures), path)


def _require_columns(df: pd.DataFrame, columns: tuple[str, ...], label: str) -> None:
    """Assert every named column is present.

    Raises:
        VizError: Naming the missing columns and the frame that lacked them.
    """
    missing = [name for name in columns if name not in df.columns]
    if missing:
        raise VizError(f"{label}: missing required column(s): {', '.join(missing)}")
