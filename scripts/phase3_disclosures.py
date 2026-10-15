"""Phase 3 disclosure diagnostics behind ADR-42's correction and MODEL_CARD.md.

Not a gate. ADR-12's verdict is what notebooks/03_ml_forecasting.ipynb prints.
This script reproduces two post-hoc checks that bear on how that verdict reads:

1. Naive mean-reversion rules, scored on exactly the rows the model and
   persistence were scored on (``compare_baselines``' joint row set).
2. The whole Phase 3 run repeated with each ROI's wind slope and mean wind
   fitted on pre-``test_start_date`` rows only, instead of the full span
   ``correction.apply_wind_correction`` uses.

Run from the repo root, after notebook 02::

    python scripts/phase3_disclosures.py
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
from src.model import (  # noqa: E402
    build_features,
    build_target,
    compare_baselines,
    compute_binomial_significance,
    compute_persistence_baseline,
    train_test_split_temporal,
    train_xgboost,
)
from src.signal import build_ciai_score  # noqa: E402

PROCESSED = REPO_ROOT / "data" / "processed"


def _report(ciai_daily: pd.DataFrame, anomaly_daily: pd.DataFrame, label: str) -> None:
    params = load_model_params()
    features = build_features(
        ciai_daily,
        anomaly_daily,
        lag_days=params.lag_days,
        rolling_mean_days=params.rolling_mean_days,
        rolling_min_periods_fraction=params.rolling_min_periods_fraction,
    )
    for horizon in params.forecast_horizon_days:
        frame = features.copy()
        frame["target"] = build_target(frame, horizon_days=horizon)
        X_train, X_test, y_train, y_test = train_test_split_temporal(
            frame, params.test_start_date
        )
        model = train_xgboost(X_train, y_train, params.xgboost_params)
        y_pred = pd.Series(model.predict(X_test), index=y_test.index)
        persistence = compute_persistence_baseline(frame, horizon_days=horizon)
        accuracies = compare_baselines(y_test, y_pred, persistence)

        # The same joint row set compare_baselines scores on.
        joint = pd.DataFrame(
            {"y": y_test, "model": y_pred, "persistence": persistence}
        ).dropna()
        joint = joint.loc[joint["y"] != 0.0]
        level = frame.loc[joint.index, "ciai_score"]
        roll_28 = frame.loc[joint.index, "ciai_roll_28"]

        def score(prediction: pd.Series) -> float:
            return float((np.sign(joint["y"]) == np.sign(prediction)).mean())

        p_value = compute_binomial_significance(
            accuracies["model_accuracy"], accuracies["n_scored"]
        )
        print(
            f"[{label}] t+{horizon}: model {accuracies['model_accuracy']:.3f} "
            f"persistence {accuracies['persistence_accuracy']:.3f} "
            f"p={p_value:.3g} n={accuracies['n_scored']}\n"
            f"    anti-persistence {score(-joint['persistence']):.3f} | "
            f"revert-to-baseline sign(-level) {score(-level):.3f} | "
            f"revert-to-28d-mean {score(roll_28 - level):.3f} | "
            f"model agrees with sign(-level) on "
            f"{float((np.sign(joint['model']) == np.sign(-level)).mean()):.3f}"
        )


def _train_only_wind_correction(
    anomaly_daily: pd.DataFrame, test_start: pd.Timestamp
) -> pd.DataFrame:
    """Re-derive ``wind_corrected_anomaly`` from pre-test rows' slope only."""
    out = anomaly_daily.copy()
    out["date"] = pd.to_datetime(out["date"])
    for roi_id, group in out.groupby("roi_id"):
        usable = group["anomaly_score"].notna() & group["wind_speed_ms"].notna()
        full_slope = np.polyfit(
            group.loc[usable, "wind_speed_ms"], group.loc[usable, "anomaly_score"], 1
        )[0]
        train = usable & (group["date"] < test_start)
        slope = np.polyfit(
            group.loc[train, "wind_speed_ms"], group.loc[train, "anomaly_score"], 1
        )[0]
        mean_wind = group.loc[train, "wind_speed_ms"].mean()
        out.loc[group.index, "wind_corrected_anomaly"] = group["anomaly_score"] - (
            slope * (group["wind_speed_ms"] - mean_wind)
        )
        print(
            f"ROI {roi_id}: wind slope full-span {full_slope:.4f}, "
            f"pre-test only {slope:.4f}"
        )
    return out


def main() -> None:
    params = load_model_params()
    anomaly_daily = pd.read_parquet(PROCESSED / "anomaly_daily.parquet")
    ciai_daily = pd.read_parquet(PROCESSED / "ciai_daily.parquet")
    _report(ciai_daily, anomaly_daily, "shipped")

    refit = _train_only_wind_correction(
        anomaly_daily, pd.Timestamp(params.test_start_date)
    )
    refit_ciai = build_ciai_score(
        refit, params.roi_qa_pass_rate_threshold, params.min_rois_for_coverage
    )
    _report(refit_ciai, anomaly_daily, "pre-test wind fit")


if __name__ == "__main__":
    main()
