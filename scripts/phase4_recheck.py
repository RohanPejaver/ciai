"""ADR-13's one re-check pass: wind correction and baseline window, verified.

Read as *verification*, not a parameter search. Trying lookback windows or
correction variants until PMI clears p < 0.05 is the cherry-pick ADR-13's
stopping rule forbids. This script recomputes both Phase 2 stages
independently from ``no2_daily.parquet``, with plain loops rather than
``src.signal``/``src.correction``, and compares them to
``anomaly_daily.parquet``. If they agree, the null result ships.

Run from the repo root, after notebook 02::

    python scripts/phase4_recheck.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.config import load_model_params  # noqa: E402

PROCESSED = REPO_ROOT / "data" / "processed"
SAMPLE_ROWS = 400
SEED = 0


def main() -> None:
    lookback = load_model_params().baseline_lookback_years
    no2 = pd.read_parquet(PROCESSED / "no2_daily.parquet")
    anomaly = pd.read_parquet(PROCESSED / "anomaly_daily.parquet")
    for frame in (no2, anomaly):
        frame["date"] = pd.to_datetime(frame["date"])
    iso = no2["date"].dt.isocalendar()
    no2["iso_year"], no2["iso_week"] = iso["year"], iso["week"]
    observed = no2.loc[~no2["gap"] & no2["no2_mean"].notna()]

    # 1. Baseline window: median over strictly prior ISO years in the lookback
    #    of each year's same-ISO-week median; anomaly = (x - b) / b.
    merged = anomaly.merge(
        no2[["date", "roi_id", "no2_mean", "iso_year", "iso_week"]],
        on=["date", "roi_id"],
    )
    sample = merged.loc[merged["anomaly_score"].notna()].sample(
        SAMPLE_ROWS, random_state=SEED
    )
    worst = 0.0
    for _, row in sample.iterrows():
        prior = observed.loc[
            (observed["roi_id"] == row["roi_id"])
            & (observed["iso_week"] == row["iso_week"])
            & (observed["iso_year"] < row["iso_year"])
            & (observed["iso_year"] >= row["iso_year"] - lookback)
        ]
        baseline = prior.groupby("iso_year")["no2_mean"].median().median()
        expected = (row["no2_mean"] - baseline) / baseline
        worst = max(worst, abs(expected - row["anomaly_score"]))
    print(
        f"baseline/anomaly: {SAMPLE_ROWS} sampled ROI-days, max |difference| "
        f"= {worst:.3g}"
    )

    # 2. Wind correction: corrected = anomaly - slope * (wind - mean wind),
    #    slope from OLS of anomaly on wind per ROI; intercept kept (ADR-24).
    for roi_id, group in anomaly.groupby("roi_id"):
        usable = group["anomaly_score"].notna() & group["wind_speed_ms"].notna()
        x = group.loc[usable, "wind_speed_ms"].to_numpy()
        y = group.loc[usable, "anomaly_score"].to_numpy()
        slope = ((x - x.mean()) * (y - y.mean())).sum() / ((x - x.mean()) ** 2).sum()
        expected = group["anomaly_score"] - slope * (group["wind_speed_ms"] - x.mean())
        diff = (expected - group["wind_corrected_anomaly"]).abs().max()
        print(
            f"wind correction {roi_id}: slope {slope:+.4f}, n={usable.sum()}, "
            f"max |difference| = {diff:.3g}"
        )


if __name__ == "__main__":
    main()
