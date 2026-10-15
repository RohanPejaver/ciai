"""Feature engineering, the horizon models, and their directional evaluation.

Phase 3's core. Consumes ``ciai_daily.parquet`` (the composite) and
``anomaly_daily.parquet`` (the per-ROI table, which is where the wind and
holiday features live — ADR-29), and produces one ``XGBRegressor`` per entry in
``forecast_horizon_days`` plus its SHAP explanation.

Three decisions shape everything here:

* **ADR-12** — the metric is directional accuracy, judged against *two*
  baselines (random and persistence) and a binomial significance test whose
  ``n`` is the actual scored row count, never an assumed one.
* **ADR-31** — the XGBoost hyperparameters are config, passed in as an opaque
  mapping. No hyperparameter is set, defaulted, or overridden in this module.
* **ADR-32** — the target is the *h-day-ahead change* in the composite, so
  ``evaluate_directional_accuracy`` compares the signs of two change series
  directly and differences nothing itself.

No function here reads YAML. Every threshold arrives as an explicit parameter
from the caller (ADR-14).
"""

from __future__ import annotations

import logging
import math
import os
import pickle
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import shap
import xgboost as xgb
from scipy.stats import binomtest

LOGGER = logging.getLogger(__name__)

RANDOM_BASELINE_ACCURACY = 0.5
"""Mathematical baseline for binary directional accuracy — derived, not tuned.

Not a config value; do not move to YAML. Chance for a binary up/down outcome is
0.5 by definition, and putting it in ``model_params.yaml`` would misleadingly
imply it is something a project could tune. See ADR-12 and the magic-number
exemption in ``docs/coding_standards.md``.
"""

MONTHS_PER_YEAR = 12
"""Divisor for the cyclical month encoding — a property of the calendar."""

_STABILITY_WINDOW_N = 500
"""How many consecutive ``n`` must clear ``alpha`` before :func:`minimum_testable_n`
believes the threshold.

Not a project judgment call and not a config value: it is a search parameter
sized against the arithmetic it is searching. The p-value's non-monotonicity in
``n`` comes from rounding ``accuracy * n`` to whole successes, so the failures
above a first hit arrive in a run whose gaps are bounded by that rounding
period. Measured across accuracies 0.51–0.9 at alpha 0.05/0.01/0.001, the
largest gap between consecutive failures after the first hit is 39 (at the
worst case, accuracy 0.51). 500 is an order of magnitude of headroom over that.
"""

_MAX_TESTABLE_N = 100_000
"""Upper bound on :func:`minimum_testable_n`'s scan, so a near-0.5 accuracy
terminates instead of running away.

Required n scales as roughly ``1 / (accuracy - 0.5) ** 2``: this cap covers
accuracies down to about 0.505 at the strictest alpha the project uses, which
is far below any bar ADR-12 would set. Above it the honest answer is "not
testable", which the function raises rather than returns.
"""

_NON_FEATURE_COLUMNS = ("date", "target")
"""Columns that ride along in the feature frame but are never model inputs.

``date`` drives the temporal split and ``target`` is the label. ``ciai_score``
— the level at ``t`` — *is* an input: it is observed at ``t``, and the change
target is strongly mean-reverting in it (ADR-42). Naming them in one place keeps
:func:`train_test_split_temporal`'s notion of "a feature" from drifting away
from :func:`build_features`' output.
"""


class ModelError(ValueError):
    """A frame or split does not satisfy the contract a model function requires.

    Distinct from a training failure: this always means the caller handed over
    something the documented schema or the data span does not support.
    """


def build_features(
    ciai_df: pd.DataFrame,
    anomaly_df: pd.DataFrame,
    *,
    lag_days: tuple[int, ...],
    rolling_mean_days: tuple[int, ...],
    rolling_min_periods_fraction: float,
) -> pd.DataFrame:
    """Engineer the model's feature matrix from the two Phase 2 artifacts.

    ``anomaly_df`` is a required second input rather than an optional extra:
    ``ciai_daily.parquet`` carries neither ``holiday_flag`` nor
    ``wind_speed_ms``, so the wind and holiday features can only come from the
    per-ROI table (ADR-30, ADR-29).

    Features produced:

    * ``ciai_lag_{n}`` for each ``n`` in ``lag_days``.
    * ``ciai_roll_{n}`` for each ``n`` in ``rolling_mean_days`` — the rolling
      mean of ``ciai_score`` over ``n`` days, **shifted one day** so no feature
      window includes its own row's date. Including day *t* would not be
      leakage for a *t+h* target, but the distinction is subtle enough that
      pinning it explicitly is worth one line of code.
      Each window requires ``ceil(n * rolling_min_periods_fraction)``
      observations rather than pandas' default of all ``n``. Non-qualifying
      dates carry ``ciai_score = NaN`` and pandas does not count a NaN as an
      observation, so the default demanded ``n`` *consecutive* qualifying days
      — which at a realistic qualification rate is never satisfied for a
      28-day window, leaving the column NaN always (ADR-38).
    * ``wind_speed`` — the NaN-skipping mean of ``wind_speed_ms`` across ROIs
      on that date.
    * ``holiday_flag`` — True if any ROI row that date is flagged. The mask is
      date-keyed (``calendar_utils.get_holiday_mask``), so this is identical
      across ROIs by construction and the ``any`` is a reduction, not a vote.
    * ``month_sin``, ``month_cos`` — cyclical month encoding, so December and
      January are adjacent rather than 11 units apart.

    Lags and rolling windows are computed positionally, which equals a shift in
    *days* because ``signal.build_ciai_score`` emits exactly one row per date
    over a contiguous daily range. They are computed **before** low-coverage
    dates are removed, so removing a low-coverage day does not silently
    redefine what "7 days ago" means for its neighbours. That contiguity is the
    only thing making a positional shift a calendar shift, so it is **asserted**
    here rather than assumed — a single missing date row would otherwise change
    what every lag means with no error raised (ADR-38).

    Args:
        ciai_df: The ``ciai_daily`` table — ``date``, ``ciai_score``,
            ``roi_count``, ``low_coverage``.
        anomaly_df: The ``anomaly_daily`` table (ADR-29 schema). Only ``date``,
            ``wind_speed_ms``, and ``holiday_flag`` are read.
        lag_days: ``lag_days`` from config. Required and keyword-only, no
            default (ADR-14, ADR-30).
        rolling_mean_days: ``rolling_mean_days`` from config. Same contract.
        rolling_min_periods_fraction: ``rolling_min_periods_fraction`` from
            config — the share of each window that must hold an observation.
            Same contract. Scales with the window, so one value governs both a
            7-day and a 28-day mean (ADR-38).

    Returns:
        A frame indexed ``0..n-1`` carrying ``date``, ``ciai_score``, and one
        column per feature. ``low_coverage`` dates are excluded (the training
        set MODEL_CARD.md promises), as are the leading rows whose lags and
        rolling windows are undefined — dropped, never imputed, because an
        imputed lag is a fabricated observation of the past.

    Raises:
        ModelError: If a required column is missing from either frame, if
            ``ciai_df`` holds a duplicate date, or if its dates are not a
            contiguous daily range.
        ValueError: If either window tuple is empty or holds a non-positive
            integer, or if ``rolling_min_periods_fraction`` is outside
            ``(0, 1]``.
    """
    _require_columns(
        ciai_df, ("date", "ciai_score", "roi_count", "low_coverage"), "ciai_df"
    )
    _require_columns(
        anomaly_df, ("date", "wind_speed_ms", "holiday_flag"), "anomaly_df"
    )
    _require_positive_int_sequence(lag_days, "lag_days")
    _require_positive_int_sequence(rolling_mean_days, "rolling_mean_days")
    if isinstance(rolling_min_periods_fraction, bool) or not isinstance(
        rolling_min_periods_fraction, (int, float)
    ):
        raise ValueError(
            "rolling_min_periods_fraction must be a number, got "
            f"{rolling_min_periods_fraction!r}"
        )
    if not 0.0 < rolling_min_periods_fraction <= 1.0:
        raise ValueError(
            "rolling_min_periods_fraction must be within (0, 1], got "
            f"{rolling_min_periods_fraction!r}"
        )

    frame = ciai_df.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    duplicated = int(frame.duplicated(subset=["date"]).sum())
    if duplicated:
        raise ModelError(
            f"build_features: ciai_df holds {duplicated} duplicate date(s); the "
            "composite must carry exactly one row per date before lags mean "
            "anything."
        )
    frame = frame.sort_values("date").reset_index(drop=True)
    _require_contiguous_daily_dates(frame["date"])

    feature_names: list[str] = []
    for lag in lag_days:
        name = f"ciai_lag_{lag}"
        frame[name] = frame["ciai_score"].shift(lag)
        feature_names.append(name)
    for window in rolling_mean_days:
        name = f"ciai_roll_{window}"
        # min_periods: pandas' default is the full window, and it does not
        # count a NaN as an observation, so the default silently demands a run
        # of consecutive qualifying days (ADR-38).
        min_periods = math.ceil(window * rolling_min_periods_fraction)
        # shift(1): the window ends the day before the row it describes.
        frame[name] = (
            frame["ciai_score"].rolling(window, min_periods=min_periods).mean().shift(1)
        )
        feature_names.append(name)

    per_date = _aggregate_anomaly_per_date(anomaly_df)
    frame["wind_speed"] = frame["date"].map(per_date["wind_speed"])
    # Left nullable on purpose. A date absent from anomaly_df maps to NaN, and
    # NaN.astype("bool") is True — a failed lookup would become a holiday. The
    # row is dropped below instead, exactly as a missing wind_speed already is.
    # Not fillna(False): a silently absent flag is a data problem, not a False.
    frame["holiday_flag"] = frame["date"].map(per_date["holiday_flag"])
    feature_names += ["wind_speed", "holiday_flag"]

    angle = 2.0 * np.pi * frame["date"].dt.month / MONTHS_PER_YEAR
    frame["month_sin"] = np.sin(angle)
    frame["month_cos"] = np.cos(angle)
    feature_names += ["month_sin", "month_cos"]

    kept = frame.loc[~frame["low_coverage"].astype(bool)].dropna(subset=feature_names)
    LOGGER.info(
        "build_features: %d of %d dates survive low-coverage exclusion and the "
        "lag/rolling warm-up",
        len(kept),
        len(frame),
    )
    out = kept[["date", "ciai_score", *feature_names]].reset_index(drop=True)
    # Safe only after the dropna above has removed every unmapped date.
    return out.astype({"holiday_flag": "bool"})


def build_target(features_df: pd.DataFrame, *, horizon_days: int) -> pd.Series:
    """Build the ADR-32 target: the realized change in CIAI ``h`` days ahead.

    ``y_h(t) = ciai_score(t + h days) - ciai_score(t)``. Float-valued, so it is
    a regression target even though the metric that judges it is directional.

    The horizon is in **calendar days**, looked up by date — never a
    positional ``shift(-h)``. ``build_features`` drops low-coverage dates, so
    its output is not contiguous, and a row shift on it would pair each date
    with whatever kept row sat ``h`` positions later (a median of 17 days for
    ``h = 7`` on the real data). A date whose ``t + h`` is not in the frame —
    dropped as low coverage, or past the end — has no realized target (ADR-41).

    The alternative — predicting the CIAI *level* at ``t+h`` and differencing
    the predictions — was rejected in ADR-32: the level is autocorrelated and
    largely trivial to predict, so it would dominate the loss while the metric
    only ever looks at the change. Optimising a quantity you do not evaluate is
    how a model clears MSE and fails directional accuracy.

    Args:
        features_df: Output of :func:`build_features`; only ``date`` and
            ``ciai_score`` are read, and the result is aligned to this frame's
            index.
        horizon_days: One entry from ``forecast_horizon_days``. Required and
            keyword-only, no default (ADR-14).

    Returns:
        A float64 Series named ``target``, NaN wherever ``t + h`` is absent
        from the frame — including the trailing dates with no realized future
        yet. Left NaN for :func:`train_test_split_temporal` to drop, never
        filled.

    Raises:
        ModelError: If ``date`` or ``ciai_score`` is absent.
        ValueError: If ``horizon_days`` is not a positive integer.
    """
    _require_columns(features_df, ("date", "ciai_score"), "features_df")
    _require_positive_horizon(horizon_days)
    level = features_df["ciai_score"].astype("float64")
    future = _level_days_away(features_df, horizon_days)
    return (future - level).rename("target")


def train_test_split_temporal(
    df: pd.DataFrame, test_start: str
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    """Split chronologically at ``test_start``. No shuffle, ever.

    Rows whose target is NaN — the trailing ``horizon_days`` rows that have no
    realized future — are dropped *before* the split, so they cannot land in
    either side and quietly shrink it.

    Both halves are checked for emptiness and an empty one raises. Returning an
    empty test set would let a downstream metric be computed on nothing and
    reported as though it meant something; on the pilot data this guard is the
    expected outcome, not a defect.

    Args:
        df: Feature frame carrying ``date``, the feature columns, and a
            ``target`` column.
        test_start: ``test_start_date`` from config, ``"YYYY-MM-DD"``. No
            in-code default (ADR-12, ADR-14).

    Returns:
        ``(X_train, X_test, y_train, y_test)``. ``date`` and the other
        non-feature columns are excluded from both ``X`` frames. Each keeps
        ``df``'s index, so a series built on ``df`` — the persistence baseline
        — aligns with ``y_test`` by label (ADR-41).

    Raises:
        ModelError: If a required column is missing, or if either side of the
            split is empty — naming ``test_start`` and the data's actual span.
    """
    _require_columns(df, ("date", "target"), "df")

    frame = df.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame = frame.loc[frame["target"].notna()].sort_values("date")

    if frame.empty:
        raise ModelError(
            f"Temporal split at {test_start} has no rows with a defined target; "
            "every row lost its target to the forecast horizon. Nothing can be "
            "trained or evaluated on this data."
        )

    span_lo = frame["date"].min().strftime("%Y-%m-%d")
    span_hi = frame["date"].max().strftime("%Y-%m-%d")
    boundary = pd.Timestamp(test_start)
    train = frame.loc[frame["date"] < boundary]
    test = frame.loc[frame["date"] >= boundary]

    if test.empty:
        raise ModelError(
            f"Temporal split at {test_start} leaves the test set empty; data "
            f"spans {span_lo} to {span_hi}. This is the expected result on pilot "
            "data — do not lower test_start_date."
        )
    if train.empty:
        raise ModelError(
            f"Temporal split at {test_start} leaves the train set empty; data "
            f"spans {span_lo} to {span_hi}. Every row falls on or after "
            "test_start_date, so there is nothing to train on."
        )

    features = [c for c in frame.columns if c not in _NON_FEATURE_COLUMNS]
    LOGGER.info(
        "Temporal split at %s: %d train rows (%s..), %d test rows (..%s)",
        test_start,
        len(train),
        span_lo,
        len(test),
        span_hi,
    )
    return (
        train[features],
        test[features],
        train["target"],
        test["target"],
    )


def train_xgboost(
    X_train: pd.DataFrame, y_train: pd.Series, params: Mapping[str, Any]
) -> xgb.XGBRegressor:
    """Fit an ``XGBRegressor`` on the ADR-32 change target.

    Every hyperparameter comes from ``params``. None is set, defaulted, or
    overridden here — that is the whole point of ADR-31 putting them in
    ``model_params.yaml``, and a quiet in-code override would make the config
    file a decoration.

    Args:
        X_train: Feature matrix from :func:`train_test_split_temporal`.
        y_train: The matching change target.
        params: ``ModelParams.xgboost_params``, forwarded verbatim. Typed as a
            ``Mapping`` rather than ``dict`` because config returns an
            immutable proxy (ADR-31).

    Returns:
        The fitted regressor.
    """
    model = xgb.XGBRegressor(**params)
    model.fit(X_train, y_train)
    LOGGER.info(
        "Trained XGBRegressor on %d rows x %d features", len(X_train), X_train.shape[1]
    )
    return model


def evaluate_directional_accuracy(y_true: pd.Series, y_pred: pd.Series) -> float:
    """Fraction of rows where the predicted change has the true change's sign.

    Both arguments are **already change series** (ADR-32), so this compares
    ``sign(y_true) == sign(y_pred)`` directly and differences nothing itself.
    Handing it two level series would silently measure the wrong thing.

    Rows where ``y_true`` is exactly ``0.0`` are excluded from the denominator:
    a zero change has no direction, and scoring it either way would need an
    arbitrary tie-break rule with no principled answer — the same objection
    ADR-12 raised against a "predict no change" baseline. A ``y_pred`` of
    exactly ``0.0`` is *not* excluded; it scores as a miss, because the model
    was asked for a direction and declined to give one.

    Args:
        y_true: Realized ``h``-day change, from :func:`build_target`.
        y_pred: Predicted ``h``-day change.

    Returns:
        Accuracy in ``[0, 1]`` over the scored rows.

    Raises:
        ModelError: If no rows remain after dropping NaNs and zero-change rows.
            A silent ``0.0`` here would read as a catastrophic model rather
            than an empty evaluation.
    """
    scored = _align_for_scoring(y_true, y_pred)
    if scored.empty:
        raise ModelError(
            "evaluate_directional_accuracy: no rows left to score after dropping "
            "NaNs and zero-change rows. The accuracy is undefined, not zero."
        )
    hits = np.sign(scored["y_true"]) == np.sign(scored["y_pred"])
    return float(hits.mean())


def count_scored_rows(y_true: pd.Series, y_pred: pd.Series) -> int:
    """Number of rows :func:`evaluate_directional_accuracy` actually scores.

    Exists so ``n`` for :func:`compute_binomial_significance` is *measured*
    rather than assumed. ADR-12 is explicit that the held-out row count is
    computed at evaluation time and never hardcoded, and the count is not the
    length of the test set — NaN rows and zero-change rows drop out first.

    Args:
        y_true: Realized change series.
        y_pred: Predicted change series.

    Returns:
        The scored row count, which may be zero.
    """
    return int(len(_align_for_scoring(y_true, y_pred)))


def compute_persistence_baseline(
    features_df: pd.DataFrame, *, horizon_days: int
) -> pd.Series:
    """Naive baseline: predict that the last fully realized change repeats.

    At date *t* the most recent ``h``-day change that has actually been
    observed is ``ciai_score(t) - ciai_score(t - h days)`` — the target dated
    ``t - h``. Its sign is the persistence prediction, which is ADR-12's "most
    recent realized change". The original ``y_true.shift(1)`` matched that only
    for ``h = 1``: for ``h = 7`` it is ``level(t+6) - level(t-1)``, six days of
    the future, which made the baseline unattainable rather than naive
    (ADR-41).

    Built on the whole feature frame, not the test slice, because ``t - h``
    may fall in the training period; :func:`train_test_split_temporal` keeps
    the frame's index, so the result aligns with ``y_test`` by label.

    ADR-12 rejected a "predict no change" baseline instead: "no change" has no
    sign, so scoring it against a strictly binary ground truth would need an
    arbitrary tie-breaking rule with no principled answer.

    Args:
        features_df: Output of :func:`build_features`; only ``date`` and
            ``ciai_score`` are read, and the result is aligned to its index.
        horizon_days: The horizon the baseline competes at. Required and
            keyword-only, no default (ADR-14).

    Returns:
        The realized ``h``-day change ending at each date. NaN where
        ``t - h`` is absent from the frame — dropped at scoring time, never
        filled.

    Raises:
        ModelError: If ``date`` or ``ciai_score`` is absent.
        ValueError: If ``horizon_days`` is not a positive integer.
    """
    _require_columns(features_df, ("date", "ciai_score"), "features_df")
    _require_positive_horizon(horizon_days)
    level = features_df["ciai_score"].astype("float64")
    past = _level_days_away(features_df, -horizon_days)
    return (level - past).rename("persistence")


def compare_baselines(
    y_true: pd.Series, y_pred_model: pd.Series, y_pred_persistence: pd.Series
) -> dict:
    """Score the model against both ADR-12 baselines on one identical row set.

    The three numbers are only comparable if they are computed over the same
    rows, so the frames are aligned and dropped jointly first: the persistence
    series loses its leading row, and scoring the model over rows persistence
    could not reach would flatter it by exactly that row.

    Per ADR-12 the model must strictly exceed **both** baselines, not merely
    clear ``min_directional_accuracy`` in isolation.

    Args:
        y_true: Realized change series.
        y_pred_model: Model-predicted change series.
        y_pred_persistence: Output of :func:`compute_persistence_baseline`.

    Returns:
        ``{"model_accuracy", "random_baseline_accuracy", "persistence_accuracy",
        "n_scored"}``. ``n_scored`` is the size of that shared row set, and is
        returned rather than left to the caller because it is **not**
        ``count_scored_rows(y_true, y_pred_model)`` — that figure keeps the
        leading row persistence cannot reach. Pairing this function's
        ``model_accuracy`` with that ``n`` would hand
        :func:`compute_binomial_significance` an accuracy and a sample size
        measured over different rows (ADR-38).

    Raises:
        ModelError: If no rows survive the joint alignment.
    """
    joint = pd.DataFrame(
        {
            "y_true": y_true,
            "model": y_pred_model,
            "persistence": y_pred_persistence,
        }
    ).dropna()
    joint = joint.loc[joint["y_true"] != 0.0]
    if joint.empty:
        raise ModelError(
            "compare_baselines: no rows are scorable by all three of model, "
            "persistence, and truth simultaneously."
        )
    return {
        "model_accuracy": evaluate_directional_accuracy(
            joint["y_true"], joint["model"]
        ),
        "random_baseline_accuracy": RANDOM_BASELINE_ACCURACY,
        "persistence_accuracy": evaluate_directional_accuracy(
            joint["y_true"], joint["persistence"]
        ),
        "n_scored": int(len(joint)),
    }


def compute_binomial_significance(accuracy: float, n: int) -> float:
    """One-sided binomial test of ``accuracy`` against H₀ = 0.5.

    ``alternative="greater"``: the question is whether the model beats a coin
    flip, not whether it differs from one, so a two-sided test would spend half
    its power on an outcome nobody would ship.

    Args:
        accuracy: Directional accuracy in ``[0, 1]``.
        n: The **actual** scored row count from :func:`count_scored_rows`.
            ADR-12 forbids a hardcoded or assumed sample size; the p-value is
            meaningless without the real ``n``.

    Returns:
        The p-value.

    Raises:
        ValueError: If ``n`` is not a positive integer, or ``accuracy`` falls
            outside ``[0, 1]``.
    """
    if isinstance(n, bool) or not isinstance(n, int):
        raise ValueError(f"n must be an integer, got {n!r}")
    if n <= 0:
        raise ValueError(f"n must be positive, got {n!r}")
    if not isinstance(accuracy, (int, float)) or isinstance(accuracy, bool):
        raise ValueError(f"accuracy must be a number, got {accuracy!r}")
    if not 0.0 <= accuracy <= 1.0:
        raise ValueError(f"accuracy must be within [0, 1], got {accuracy!r}")

    successes = int(round(accuracy * n))
    return float(
        binomtest(successes, n, RANDOM_BASELINE_ACCURACY, alternative="greater").pvalue
    )


def minimum_testable_n(accuracy: float, alpha: float) -> int:
    """Smallest ``n`` from which ``accuracy`` clears ``alpha`` and never stops.

    Answers ADR-13's "insufficient power" question: below this many scored
    rows, the ADR-12 significance gate could not have been cleared *at any
    model quality*, so a failing p-value says nothing about the model. The
    caller passes both figures explicitly from config (ADR-14) — this is a
    derived quantity, not a stored one, so it has no config key of its own.

    **The p-value is not monotonic in ``n``, and that is the whole point of
    this function.** Successes are ``round(accuracy * n)``, so as ``n`` grows
    the realized success rate sawtooths above and below ``accuracy`` and the
    p-value jitters with it. A naive "return the first ``n`` where
    ``p < alpha``" scan therefore returns a number that is not a threshold: for
    ``(0.58, 0.01)`` the first hit is ``n = 213``, but the test *fails again*
    at 11 of the 18 values between 213 and 231 (214–219, 221, 223, 225, 228,
    230). 231 is the first ``n`` that clears and stays clear, and 231 is what
    this returns. Do not "simplify" this back to the first hit.

    Args:
        accuracy: The directional accuracy the gate demands, strictly above
            :data:`RANDOM_BASELINE_ACCURACY`.
        alpha: The significance threshold, in ``(0, 1)`` exclusive.

    Returns:
        The smallest ``n`` such that :func:`compute_binomial_significance`
        returns a p-value below ``alpha`` at that ``n`` and at every larger
        ``n``, judged over a stability window (see ``_STABILITY_WINDOW_N``).

    Raises:
        ValueError: If ``accuracy`` is at or below the random baseline — no
            ``n`` suffices, because a coin flip never beats a coin flip — or if
            ``alpha`` is outside ``(0, 1)``, or if either is not a number.
        ModelError: If no stable threshold appears below ``_MAX_TESTABLE_N``.
            An accuracy that close to 0.5 needs more rows than any realistic
            held-out set contains, and silently returning the cap would read as
            an answer.
    """
    if not isinstance(accuracy, (int, float)) or isinstance(accuracy, bool):
        raise ValueError(f"accuracy must be a number, got {accuracy!r}")
    if not isinstance(alpha, (int, float)) or isinstance(alpha, bool):
        raise ValueError(f"alpha must be a number, got {alpha!r}")
    # NaN is a float, and every comparison against it is False, so it would
    # otherwise slip past both range checks below and reach the search loop
    # unrejected — caught only incidentally, several calls downstream.
    if math.isnan(accuracy) or math.isnan(alpha):
        raise ValueError(
            f"accuracy and alpha must not be NaN, got {accuracy!r}, {alpha!r}"
        )
    if accuracy <= RANDOM_BASELINE_ACCURACY:
        raise ValueError(
            f"accuracy must exceed the random baseline "
            f"({RANDOM_BASELINE_ACCURACY}) for any n to suffice, got {accuracy!r}"
        )
    if accuracy > 1.0:
        raise ValueError(f"accuracy must be within (0.5, 1], got {accuracy!r}")
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must be within (0, 1) exclusive, got {alpha!r}")

    candidate: int | None = None
    for n in range(1, _MAX_TESTABLE_N + 1):
        if compute_binomial_significance(accuracy, n) < alpha:
            if candidate is None:
                candidate = n
            if n - candidate + 1 >= _STABILITY_WINDOW_N:
                return candidate
        else:
            candidate = None

    raise ModelError(
        f"minimum_testable_n: no sample size below {_MAX_TESTABLE_N} makes "
        f"accuracy {accuracy} significant at alpha {alpha}. An accuracy this "
        f"close to {RANDOM_BASELINE_ACCURACY} is not testable on any held-out "
        f"set this project could produce."
    )


def compute_shap(model: xgb.XGBRegressor, X: pd.DataFrame) -> shap.Explanation:
    """Explain the model's predictions over ``X`` with TreeSHAP.

    Returns the :class:`shap.Explanation` rather than the raw value array,
    because ``viz.make_shap_summary`` reads feature names off it — passing bare
    arrays around would mean re-supplying the column order by hand at every
    call site, which is how a mislabelled feature-importance chart happens.

    Args:
        model: A fitted regressor from :func:`train_xgboost`.
        X: Feature matrix to explain, with the training column order.

    Returns:
        The SHAP explanation for every row of ``X``.
    """
    return shap.TreeExplainer(model)(X)


def save_model(model: xgb.XGBRegressor, path: Path) -> None:
    """Pickle ``model`` to ``path`` atomically.

    Same temp-file-then-:func:`os.replace` pattern as
    ``io_utils.write_parquet_atomic``, and for the same ADR-11 reason: under
    ADR-07 a Colab session can reset mid-write, and a half-written ``.pkl``
    that still loads is worse than one that is absent. Written inline rather
    than generalising ``io_utils``, which exists specifically to share the
    *parquet* writer among three callers.

    Args:
        model: The fitted regressor to persist.
        path: Destination ``.pkl``. Parent directories are created if absent.

    Raises:
        OSError: If the directory cannot be created or the file cannot be
            written. The canonical path is left untouched in that case.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.tmp")
    try:
        with partial.open("wb") as handle:
            pickle.dump(model, handle)
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)


def load_model(path: Path) -> xgb.XGBRegressor:
    """Read back a regressor written by :func:`save_model`.

    The counterpart to :func:`save_model`, added for the same reason: the
    dashboard notebook explains a model it did not train, and without this it
    would have to retrain one — duplicating Phase 3 inside Phase 5, where the
    two copies could silently diverge.

    ``pickle.load`` executes whatever the file tells it to, so this is for
    artifacts this pipeline wrote into ``outputs/models/`` and nothing else.
    Never point it at a downloaded or user-supplied file.

    Args:
        path: A ``.pkl`` previously written by :func:`save_model`.

    Returns:
        The fitted regressor.

    Raises:
        FileNotFoundError: If the artifact is absent, naming the notebook that
            produces it.
    """
    if not path.exists():
        raise FileNotFoundError(
            f"Model artifact not found: {path}. Run notebooks/03_ml_forecasting.ipynb "
            "to train and save it."
        )
    with path.open("rb") as handle:
        model: xgb.XGBRegressor = pickle.load(handle)
    return model


def _require_contiguous_daily_dates(dates: pd.Series) -> None:
    """Assert a sorted date column is a complete daily range with no holes.

    This is what makes a positional ``.shift(n)`` a shift of ``n`` *calendar
    days*. ``signal.build_ciai_score`` guarantees it by reindexing over every
    date it saw, but a partially written or pre-filtered frame would not, and
    the resulting lags would be wrong rather than absent (ADR-38).

    Raises:
        ModelError: Naming how many dates are missing and the first of them.
    """
    if dates.empty:
        return
    expected = pd.date_range(dates.iloc[0], dates.iloc[-1], freq="D")
    if len(expected) == len(dates):
        return
    missing = expected.difference(pd.DatetimeIndex(dates))
    raise ModelError(
        f"build_features: ciai_df is not a contiguous daily range — "
        f"{len(missing)} date(s) missing between "
        f"{dates.iloc[0]:%Y-%m-%d} and {dates.iloc[-1]:%Y-%m-%d}, first is "
        f"{missing[0]:%Y-%m-%d}. Lags are positional, so a hole would silently "
        "change what every lag means."
    )


def _level_days_away(features_df: pd.DataFrame, days: int) -> pd.Series:
    """``ciai_score`` at each row's date plus ``days``, looked up by date.

    NaN where that date is absent from the frame. A lookup rather than a
    positional shift, because the feature frame has low-coverage holes (ADR-41).
    """
    dates = pd.to_datetime(features_df["date"])
    by_date = pd.Series(
        features_df["ciai_score"].astype("float64").to_numpy(), index=dates
    )
    shifted = dates + pd.Timedelta(days=days)
    return pd.Series(shifted.map(by_date).to_numpy(), index=features_df.index)


def _require_positive_horizon(horizon_days: object) -> None:
    if isinstance(horizon_days, bool) or not isinstance(horizon_days, int):
        raise ValueError(f"horizon_days must be an integer, got {horizon_days!r}")
    if horizon_days <= 0:
        raise ValueError(f"horizon_days must be positive, got {horizon_days!r}")


def _aggregate_anomaly_per_date(anomaly_df: pd.DataFrame) -> pd.DataFrame:
    """Reduce the per-ROI table to one wind and holiday value per date."""
    frame = anomaly_df.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    grouped = frame.groupby("date", sort=True)
    return pd.DataFrame(
        {
            # NaN-skipping: an ROI with no ERA5 value that day should not
            # erase the wind reading of the ROIs that have one.
            "wind_speed": grouped["wind_speed_ms"].mean(),
            "holiday_flag": grouped["holiday_flag"].any(),
        }
    )


def _align_for_scoring(y_true: pd.Series, y_pred: pd.Series) -> pd.DataFrame:
    """Align two change series and drop everything unscorable.

    Removes rows where either side is NaN, then rows where the true change is
    exactly zero and therefore has no direction (ADR-32). Shared by
    :func:`evaluate_directional_accuracy` and :func:`count_scored_rows` so the
    accuracy and its ``n`` can never be computed over different row sets.
    """
    joint = pd.DataFrame({"y_true": y_true, "y_pred": y_pred}).dropna()
    return joint.loc[joint["y_true"] != 0.0]


def _require_columns(df: pd.DataFrame, columns: tuple[str, ...], label: str) -> None:
    """Assert every named column is present.

    Raises:
        ModelError: Naming the missing columns and the frame that lacked them.
    """
    missing = [name for name in columns if name not in df.columns]
    if missing:
        raise ModelError(f"{label}: missing required column(s): {', '.join(missing)}")


def _require_positive_int_sequence(value: object, name: str) -> None:
    """Assert a config-sourced window list is a non-empty run of positive ints.

    Raises:
        ValueError: If the sequence is empty or holds a non-positive integer.
            ``bool`` is rejected explicitly, being an ``int`` subclass.
    """
    if not isinstance(value, (tuple, list)) or not value:
        raise ValueError(f"{name} must be a non-empty sequence, got {value!r}")
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int):
            raise ValueError(f"{name} must hold integers, got {item!r}")
        if item <= 0:
            raise ValueError(f"{name} must hold positive integers, got {item!r}")
