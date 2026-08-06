# Module Specifications

> **Purpose:** Exact function signatures and docstrings for every `src/` module — the API contract. Implement these; do not invent alternatives.
> **Audience:** Implementers, AI agents writing or reviewing code.
> **Read when:** Immediately before writing or reviewing any `src/` function.
> **Depends on:** [architecture_decisions.md](architecture_decisions.md) (rationale pointers), [configuration.md](configuration.md) (data contracts, config key names)
> **Depended on by:** [data_pipeline.md](data_pipeline.md), [machine_learning.md](machine_learning.md), [validation.md](validation.md), [testing_strategy.md](testing_strategy.md)

## Table of Contents
- [src/config.py](#srcconfigpy)
- [src/auth.py](#srcauthpy)
- [src/acquisition.py](#srcacquisitionpy)
- [src/raster.py](#srcrasterpy)
- [src/calendar_utils.py](#srccalendar_utilspy)
- [src/correction.py](#srccorrectionpy)
- [src/signal.py](#srcsignalpy)
- [src/model.py](#srcmodelpy)
- [src/validation.py](#srcvalidationpy)
- [src/viz.py](#srcvizpy)

---

## `src/config.py`

The single reader of `config/*.yaml` — see [architecture_decisions.md](architecture_decisions.md) ADR-14. No other module opens a YAML file.

```python
class ConfigError(ValueError):
    """Raised for any malformed, missing, or out-of-range config value."""

@dataclass(frozen=True)
class ROI:
    """One region of interest. Fields mirror the roi data contract in
    configuration.md exactly. Validated on construction: min_lon < max_lon,
    min_lat < max_lat, longitudes within +/-180, latitudes within +/-90."""
    id: str
    name: str
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float
    primary_sector: str

    def as_dict(self) -> dict:
        """Return the roi: dict data contract from configuration.md verbatim.
        This is what gets passed to every src/ function typed roi: dict."""

@dataclass(frozen=True)
class ModelParams:
    """Every key in config/model_params.yaml, one field each. Field names
    and the YAML key set must match exactly — unknown or missing keys are
    a ConfigError (ADR-14). List-valued keys are stored as tuples."""

def load_model_params(path: Path | None = None) -> ModelParams:
    """Load and validate config/model_params.yaml. path defaults to the
    repo-root-relative canonical location, resolved from __file__ rather
    than cwd (ADR-07: Colab's cwd is not the repo root).
    Raises ConfigError on a missing key, an unknown key, a wrong type, or
    an out-of-range value. Never applies a default for a missing key."""

def load_rois(path: Path | None = None) -> dict[str, ROI]:
    """Load and validate config/roi_definitions.yaml.
    Returns a mapping of roi_id -> ROI, which is the rois: dict argument
    taken by raster.build_no2_daily. Callers needing a single roi: dict
    pass rois[roi_id].as_dict().
    Raises ConfigError on duplicate ids or invalid geometry."""
```

## `src/auth.py`
```python
def load_env() -> dict[str, str]:
    """Load and validate all required environment variables.
    Raises EnvironmentError naming the first missing key."""

def get_cdse_token(username: str, password: str) -> str:
    """POST to CDSE OAuth2 endpoint, return bearer token.
    Raises RuntimeError on auth failure."""

def get_gee_client(project: str) -> None:
    """Initialize Google Earth Engine with the given project ID."""

def get_cds_client(api_key: str) -> cdsapi.Client:
    """Return a configured CDS API client."""
```

## `src/acquisition.py`
```python
def query_scenes(
    roi: dict, date_start: str, date_end: str, token: str
) -> list[dict]:
    """Query CDSE OpenSearch for Sentinel-5P OFFL L2 NO2 scenes
    intersecting the ROI bounding box. roi and date strings follow
    the data contracts in configuration.md. Returns list of scene
    metadata dicts."""

def download_scene(
    scene: dict, dest_dir: Path, token: str
) -> Path:
    """Download a single .nc file with exponential backoff on 429/503.
    Backoff pacing reads cdse_rate_limit_per_hour from model_params.yaml
    (external, mutable fact — not a project judgment call, but still
    config-sourced since CDSE's tier limits can change independently
    of this codebase). Skips download if file already exists (idempotent).
    Returns path to saved file."""

def bulk_download(
    scenes: list[dict], dest_dir: Path, token: str
) -> list[Path]:
    """Iterate download_scene across all scenes. Logs progress.
    Returns list of saved paths."""
```

## `src/raster.py`
```python
TROPOMI_OFFL_QA_THRESHOLD = 0.75
"""ESA-published recommended minimum qa_value for scientific use of the
TROPOMI L2 OFFL product. Externally standardized — see
architecture_decisions.md ADR-08. Not a config value; do not move to YAML."""

def open_nc(path: Path) -> xr.Dataset:
    """Open a Sentinel-5P .nc file. Validates presence of
    nitrogendioxide_tropospheric_column and qa_value variables."""

def apply_qa_mask(ds: xr.Dataset, threshold: float = TROPOMI_OFFL_QA_THRESHOLD) -> xr.Dataset:
    """Set NO2 values to NaN where qa_value < threshold."""

def clip_to_roi(ds: xr.Dataset, roi: dict) -> xr.Dataset:
    """Slice dataset to ROI bounding box. roi follows the data contract
    in configuration.md."""

def extract_roi_mean(ds: xr.Dataset, roi_id: str, date: str) -> dict:
    """Return {date, roi_id, no2_mean, no2_pixel_count, qa_pass_rate}."""

def build_no2_daily(nc_paths: list[Path], rois: dict) -> pd.DataFrame:
    """Loop all scenes x all ROIs. Where multiple scenes intersect the same
    ROI on the same UTC date, aggregate by pixel-count-weighted mean
    (a scene with more valid pixels contributes more to that day's value) —
    never simple overwrite or naive concat, both of which corrupt the
    (date, roi_id) key. Enforces (date, roi_id) uniqueness before saving.
    Saves atomically (architecture_decisions.md ADR-11) to
    data/processed/no2_daily.parquet.
    Schema: date (UTC Timestamp), roi_id (str), no2_mean (float64, mol/m²),
    no2_pixel_count (int64), qa_pass_rate (float64), gap (bool)."""
```

## `src/calendar_utils.py`
```python
def get_lny_dates(years: list[int]) -> list[pd.Timestamp]:
    """Return first day of Lunar New Year for each year using lunardate."""

def get_holiday_mask(
    date_range: pd.DatetimeIndex,
    lny_window_days: int,
    golden_week_window_days: int,
    may_day_window_days: int,
) -> pd.Series:
    """Boolean Series, True within the relevant window (symmetric, ±N days)
    of LNY, Golden Week (Oct 1), or May Day (May 1). All three window
    values come from config/model_params.yaml (see configuration.md,
    architecture_decisions.md ADR-05) — no defaults; callers must pass
    them explicitly. Index matches date_range."""
```

## `src/correction.py`
```python
def fetch_era5_wind(
    roi: dict, date_start: str, date_end: str, cds_client: cdsapi.Client
) -> pd.DataFrame:
    """Fetch ERA5 10m u/v wind components for ROI bounding box.
    Returns daily wind speed (m/s) per ROI.
    Schema: date (UTC Timestamp), roi_id (str), wind_speed_ms (float64)."""

def apply_wind_correction(
    anomaly_df: pd.DataFrame, wind_df: pd.DataFrame
) -> pd.DataFrame:
    """OLS regression of anomaly_score (NOT raw NO2) on wind speed per ROI —
    see architecture_decisions.md ADR-04. anomaly_df must already contain
    an anomaly_score column, i.e. must be the output of
    signal.compute_anomaly, not raw no2_daily.
    Returns anomaly_df with added column wind_corrected_anomaly (float64)."""
```

## `src/signal.py`
```python
def compute_baseline(
    no2_df: pd.DataFrame, lookback_years: int
) -> pd.DataFrame:
    """Same-ISO-week median baseline per ROI across the trailing
    lookback_years (from config/model_params.yaml — see configuration.md,
    architecture_decisions.md ADR-10). For each (date, roi_id), baseline =
    median(no2_mean) over the same ISO week number in the trailing
    lookback_years years. No default for lookback_years — must be passed
    explicitly from config.
    Returns df with added columns baseline (float64) and
    baseline_years_used (int64, count of years actually available,
    may be < lookback_years for early dates — see ADR-10)."""

def compute_anomaly(
    no2_df: pd.DataFrame, baseline_df: pd.DataFrame
) -> pd.DataFrame:
    """(observed - baseline) / baseline per ROI.
    Returns df with added columns anomaly_score (float64) and
    low_confidence_baseline (bool, = baseline_years_used < lookback_years,
    per ADR-10). This is the anomaly_df consumed by
    correction.apply_wind_correction."""

def build_ciai_score(
    anomaly_df: pd.DataFrame,
    roi_qa_pass_rate_threshold: float,
    min_rois_for_coverage: int,
    weights: dict | None = None,
) -> pd.DataFrame:
    """Equal-weighted mean of wind_corrected_anomaly across ROIs
    where qa_pass_rate >= roi_qa_pass_rate_threshold (config,
    architecture_decisions.md ADR-08/09). Flags low_coverage=True when
    fewer than min_rois_for_coverage ROIs meet the threshold (config,
    ADR-09). No defaults for the two thresholds — must be passed
    explicitly from config. weights param reserved for future
    GDP-weighting.
    Schema: date, ciai_score (float64), roi_count (int64),
    low_coverage (bool)."""

def save_anomaly_daily(df: pd.DataFrame, path: Path) -> None:
    """Validate schema then save atomically (ADR-11) to
    data/processed/anomaly_daily.parquet.
    Schema: date, roi_id, anomaly_score, wind_corrected_anomaly,
    holiday_flag, qa_pass_rate, low_confidence_baseline."""

def save_ciai_daily(df: pd.DataFrame, path: Path) -> None:
    """Validate schema then save atomically (ADR-11) to
    data/processed/ciai_daily.parquet.
    Schema: date, ciai_score, roi_count, low_coverage."""
```

## `src/model.py`
```python
RANDOM_BASELINE_ACCURACY = 0.5
"""Mathematical baseline for binary directional accuracy — derived, not
tuned. Not a config value; do not move to YAML. See
architecture_decisions.md ADR-12."""

def build_features(ciai_df: pd.DataFrame) -> pd.DataFrame:
    """Engineered features: lags and rolling means read from
    model_params.yaml (lag_days: [7, 14, 28], rolling_mean_days: [7, 28] —
    see configuration.md, ADR-12 context), plus wind_speed, holiday_flag,
    month_sin, month_cos. No magic numbers — all lag/window values read
    from model_params.yaml."""

def train_test_split_temporal(
    df: pd.DataFrame, test_start: str
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    """Time-aware split. No shuffle. test_start comes from config
    (test_start_date, default reasoning documented in
    architecture_decisions.md ADR-12 context — no in-code default).
    Returns X_train, X_test, y_train, y_test."""

def train_xgboost(
    X_train: pd.DataFrame, y_train: pd.Series, params: dict
) -> xgb.XGBRegressor:
    """Train XGBoost regressor. params read from model_params.yaml."""

def evaluate_directional_accuracy(
    y_true: pd.Series, y_pred: pd.Series
) -> float:
    """Primary metric: fraction of periods where sign(Δpred) == sign(Δtrue)."""

def compute_persistence_baseline(y_true: pd.Series) -> pd.Series:
    """Naive/persistence directional baseline: predicted direction at t
    = actual direction of the most recent realized change (sign at t-1).
    See architecture_decisions.md ADR-12 for why this is preferred over a
    'predict no change' baseline (which has no principled tie-breaking
    rule for a binary directional metric)."""

def compare_baselines(
    y_true: pd.Series, y_pred_model: pd.Series, y_pred_persistence: pd.Series
) -> dict:
    """Returns {model_accuracy, random_baseline_accuracy
    (= RANDOM_BASELINE_ACCURACY), persistence_accuracy}. Per ADR-12,
    the model must strictly exceed both baselines, not just clear
    min_directional_accuracy in isolation."""

def compute_binomial_significance(accuracy: float, n: int) -> float:
    """One-sided binomial test of accuracy against H0=0.5 (scipy.stats.
    binomtest). n MUST be the actual held-out test-set row count computed
    at call time — never a hardcoded/assumed sample size (ADR-12).
    Returns the p-value."""

def compute_shap(
    model: xgb.XGBRegressor, X: pd.DataFrame
) -> shap.Explanation:
    """Return SHAP values for full feature matrix."""
```

## `src/validation.py`
```python
def load_pmi(path: Path) -> pd.DataFrame:
    """Ingest NBS + Caixin PMI CSVs. Standardize columns.
    Schema: date (UTC Timestamp, first of month), pmi_nbs (float64),
    pmi_caixin (float64)."""

def compute_cross_correlation(
    ciai_monthly: pd.Series, pmi: pd.Series, max_lag: int
) -> pd.DataFrame:
    """Pearson r and p-value at each lag from -max_lag to +max_lag months.
    max_lag comes from config (pmi_max_lag_months, ADR-13) — no default.
    Schema: lag (int), r (float64), p_value (float64)."""

def find_lead_lag(corr_df: pd.DataFrame) -> int:
    """Return lag (months) at maximum absolute r."""

def summarize_validation(corr_df: pd.DataFrame) -> dict:
    """Return {best_r, best_lag, p_value, n_lags_tested}. n_lags_tested
    (= 2*max_lag + 1) must be reported alongside the result so MODEL_CARD
    can disclose the multiple-comparison context per
    architecture_decisions.md ADR-13 — the reported lag is the best of
    n_lags_tested tested, not a single pre-registered hypothesis."""
```

## `src/viz.py`
```python
def make_roi_map(ciai_df: pd.DataFrame, rois: dict) -> go.Figure:
    """Plotly scatter_mapbox colored by current CIAI score per ROI."""

def make_timeseries(
    ciai_df: pd.DataFrame, pmi_df: pd.DataFrame
) -> go.Figure:
    """Dual y-axis: CIAI left, PMI right. COVID and LNY annotated."""

def make_shap_summary(shap_values: shap.Explanation) -> go.Figure:
    """Plotly dot plot of mean absolute SHAP values by feature."""

def export_dashboard(figures: list[go.Figure], path: Path) -> None:
    """Write single self-contained HTML via plotly.io.write_html."""
```
