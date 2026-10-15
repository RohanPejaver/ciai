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
REQUIRED_ENV_VARS = ("CDSE_USERNAME", "CDSE_PASSWORD", "CDS_API_KEY")
OPTIONAL_ENV_VARS = ("GEE_PROJECT",)
"""GEE_PROJECT is optional: nothing in the pipeline calls Earth Engine, so
requiring it would block setup on an unused credential — ADR-17."""

def load_env() -> dict[str, str]:
    """Load and validate all required environment variables.
    Returns only REQUIRED_ENV_VARS; optional keys are not included.
    Raises EnvironmentError naming the first missing key."""

def get_cdse_token(username: str, password: str) -> str:
    """POST to CDSE OAuth2 endpoint, return bearer token.
    Raises RuntimeError on auth failure."""

def get_gee_client(project: str) -> None:
    """Initialize Google Earth Engine with the given project ID.
    Currently unreachable — no module or notebook calls this. Retained as a
    reserved capability pending the keep-or-remove decision in ADR-17; the
    caller must supply `project` itself, since load_env no longer returns it."""

def get_cds_client(api_key: str) -> cdsapi.Client:
    """Return a configured CDS API client."""
```

## `src/acquisition.py`

Failure policy, download atomicity, the `rate_limit_per_hour` parameter, and
client-side OFFL filtering are all settled in
[architecture_decisions.md](architecture_decisions.md) ADR-15.

```python
class TokenExpiredError(RuntimeError):
    """CDSE rejected the bearer token (HTTP 401/403). Fatal to a bulk run:
    the caller must re-authenticate via auth.get_cdse_token and re-run.
    Subclasses RuntimeError, so the documented contract below holds."""

def query_scenes(
    roi: dict, date_start: str, date_end: str, token: str
) -> list[dict]:
    """Query CDSE OpenSearch for Sentinel-5P OFFL L2 NO2 scenes
    intersecting the ROI bounding box. roi and date strings follow
    the data contracts in configuration.md. date_end is inclusive.
    Paginates until exhausted; NRTI/RPRO products are filtered out by
    product name (ADR-15). Returns scene metadata dicts sorted by
    (date, name), deduplicated by product id — see the scene data
    contract in configuration.md.
    Raises ValueError on a malformed or inverted date range, RuntimeError
    on a transport failure or an unexpected response shape."""

def download_scene(
    scene: dict, dest_dir: Path, token: str, *, rate_limit_per_hour: int
) -> Path:
    """Download a single .nc file with exponential backoff on 429/5xx.
    Backoff pacing comes from cdse_rate_limit_per_hour in model_params.yaml
    (external, mutable fact — not a project judgment call, but still
    config-sourced since CDSE's tier limits can change independently of
    this codebase), passed explicitly by the caller rather than read here
    (ADR-14, ADR-15). Skips download if the file already exists
    (idempotent). Streams to <name>.nc.part and promotes with os.replace,
    so a partial file never occupies the canonical path (ADR-15).
    Returns path to saved file.
    Raises TokenExpiredError on 401/403, RuntimeError on a non-retryable
    status, a truncated body, or exhausted retries."""

def bulk_download(
    scenes: list[dict],
    dest_dir: Path,
    token: str,
    *,
    rate_limit_per_hour: int,
    token_provider: Callable[[], str] | None = None,
) -> list[Path]:
    """Iterate download_scene across all scenes. Logs per-scene progress
    and a final downloaded/skipped/failed summary. Individual scene
    failures are logged and skipped.

    token_provider is required in practice for any unattended run: a CDSE
    token covers ~17 scenes at the configured pacing, measured — the staged
    pilot aborted at scene 20 of 81 (ADR-27). When supplied, a 401 triggers
    re-authentication and a retry of the SAME scene, bounded by
    _MAX_REAUTHENTICATIONS consecutive failures and reset by any success.
    When omitted, TokenExpiredError aborts the run exactly as ADR-15
    specified. acquisition.py holds no credentials — the caller closes over
    auth.get_cdse_token.

    Returns the paths that were saved successfully — a length below
    len(scenes) means some scenes failed and a re-run should be made."""

SUMMARY_KEYS = (
    "batches_planned", "batches_processed", "batches_aborted_no_space",
    "scenes_requested", "scenes_already_acquired", "scenes_downloaded",
    "scenes_deferred", "partial_rows_appended", "bytes_swept", "bytes_freed",
)
"""The keys of run_batch_loop's summary, in report order."""

def run_batch_loop(
    scenes: list[dict],
    dest_dir: Path,
    *,
    token_provider: Callable[[], str],
    manifest_path: Path,
    partials_path: Path,
    rois: dict,
    batch_scenes: int,
    free_space_margin_gib: int,
    rate_limit_per_hour: int,
) -> dict:
    """Acquire scenes in bounded batches, deleting each once reduced.

    The whole of ADR-36's per-batch cycle. Lives here, not in
    01_data_acquisition.ipynb, so the ordering below is asserted by tests
    rather than living in a notebook cell. Calls unacquired() to work out
    what is still owed and plan_batches() to split it, so resume is keyed
    on the manifest and never on file presence.

    THE PER-BATCH ORDER IS THE CRASH-SAFETY CONTRACT AND MUST NOT CHANGE:
      1. sweep_orphaned_scenes   (ADR-39; first, it is often what makes 2 pass)
      2. require_free_space
      3. bulk_download
      4. select_downloaded
      5. build_scene_partials -> append_partials
      6. record_acquired
      7. delete_batch_files
    5 -> 6 -> 7 carry the guarantee: a crash before 5 costs one batch of
    re-download, a crash between 5 and 6 re-processes the batch without
    double-counting it (the append is idempotent on scene_name), and a
    crash between 6 and 7 leaves files the next batch's sweep reclaims.
    tests/test_acquisition.py asserts this order and each crash state.

    Every threshold arrives as an argument — no YAML is read here (ADR-14)
    — and no credentials are held: the caller closes over
    auth.get_cdse_token (ADR-27). token_provider is called once to start
    the run, and again by bulk_download on each expiry. Progress is logged,
    not printed: over a ~46-hour unattended run the log is the only
    observability there is.

    Returns a summary keyed by SUMMARY_KEYS. batches_aborted_no_space is
    always 0 in any summary that is returned: require_free_space raises
    OSError and that propagates out unchanged, so a batch that will not fit
    ends the run rather than being skipped. The key fixes the summary's
    shape and gives that policy somewhere to go if it is revisited.

    Raises OSError if a batch plus the margin would not fit,
    TokenExpiredError if re-authentication keeps producing rejected tokens,
    ValueError on a non-positive batch_scenes or rate_limit_per_hour."""
```

## `src/io_utils.py`

Shared file-write primitives. Exists so the three atomic parquet writers
required by [architecture_decisions.md](architecture_decisions.md) ADR-11
(`build_no2_daily`, `save_anomaly_daily`, `save_ciai_daily`) share one
implementation without `signal.py` having to import from `raster.py`.

```python
def write_parquet_atomic(df: pd.DataFrame, path: Path) -> None:
    """Write df to path via a temp file in the same directory, then
    os.replace. A crash mid-write never leaves a corrupt file at the
    canonical path (ADR-11). Creates parent directories as needed."""
```

## `src/raster.py`

> Batched-acquisition helpers added by ADR-36 live in `src/acquisition.py`:
> `load_manifest`, `record_acquired`, `unacquired`, `plan_batches`,
> `batch_bytes`, `require_free_space`, `sweep_orphaned_scenes`,
> `delete_batch_files`, and the `run_batch_loop` orchestrator that sequences
> them — it is the one place `acquisition.py` imports from `raster.py`
> (`build_scene_partials`, `append_partials`; not a cycle, since `raster.py`
> imports only `config.py` and `io_utils.py`). The `scene`
> contract gains `content_length` (an additional field, not a member of
> `_SCENE_KEYS`, so `download_scene` does not require it).

Read-path structure (group, swath geometry, qa_value scaling, date source) is
settled in [architecture_decisions.md](architecture_decisions.md) ADR-18, and
gap semantics in ADR-19. Both were confirmed against a real product on
2026-08-07 — do not re-derive them from the ESA documentation.

```python
TROPOMI_OFFL_QA_THRESHOLD = 0.75
"""ESA-published recommended minimum qa_value for scientific use of the
TROPOMI L2 OFFL product. Externally standardized — see
architecture_decisions.md ADR-08. Not a config value; do not move to YAML."""

PRODUCT_GROUP = "PRODUCT"
"""Every data variable lives in this netCDF group; the file root has none.
Opening the root returns an EMPTY dataset rather than raising — ADR-18."""

class RasterError(RuntimeError):
    """Raised when a .nc file cannot be read or does not match the documented
    TROPOMI L2 structure. Distinguishable from transport errors so
    build_no2_daily can skip one bad file without aborting a long run."""

def open_nc(path: Path) -> xr.Dataset:
    """Open a Sentinel-5P .nc file at group PRODUCT (ADR-18). Reads only the
    four variables needed (NO2 column, qa_value, latitude, longitude) — never
    averaging_kernel, which is most of the ~450MB (ADR-03). Validates that the
    NO2 and qa_value variables are present and that decoded qa_value lies in
    [0, 1], so an undecoded uint8 file (0-100) fails loudly instead of silently
    disabling the QA filter. Validates that latitude/longitude are geographic
    degrees (±90 / ±180, and units attributes when present) — the datum itself
    is unverifiable, see ADR-21. Attaches the scene's UTC date, taken from the
    root time_coverage_start attribute, as ds.attrs['scene_date'].
    Raises RasterError."""

def apply_qa_mask(ds: xr.Dataset, threshold: float = TROPOMI_OFFL_QA_THRESHOLD) -> xr.Dataset:
    """Set NO2 values to NaN where qa_value < threshold."""

def clip_to_roi(ds: xr.Dataset, roi: dict) -> xr.Dataset:
    """Mask the dataset to an ROI bounding box. The product is a swath, not a
    grid: latitude/longitude are 2-D variables over (time, scanline,
    ground_pixel), so this builds a boolean mask and calls .where() — .sel()
    on lat/lon is impossible here (ADR-18). roi follows the data contract in
    configuration.md. Shape is preserved; out-of-ROI pixels become NaN."""

def extract_roi_mean(ds: xr.Dataset, roi_id: str, date: str) -> dict:
    """Return {date, roi_id, no2_mean, no2_pixel_count, qa_pass_rate,
    roi_pixel_total}. Expects a dataset already clipped and QA-masked.
    no2_pixel_count counts pixels surviving both; roi_pixel_total counts
    pixels inside the ROI before QA, and is intermediate only — it is what
    makes same-day pass rates combinable, and build_no2_daily drops it before
    saving (ADR-18). A scene not overlapping the ROI returns pixel counts of 0
    and NaN statistics; build_no2_daily drops those rows."""

def flag_and_interpolate_gaps(
    df: pd.DataFrame, max_gap_interpolation_days: int
) -> pd.DataFrame:
    """Complete the per-ROI daily index over [min, max] observed date for that
    ROI, then linearly interpolate no2_mean across runs of missing days no
    longer than max_gap_interpolation_days; longer runs stay NaN (ADR-08).
    gap=True on every row not directly observed, interpolated or not — so a
    synthesised value is never indistinguishable from a measured one (ADR-19).
    Synthesised rows carry no2_pixel_count=0 and qa_pass_rate=NaN, which
    excludes them from the CIAI composite; see ADR-19 for why that is intended.
    max_gap_interpolation_days comes from config — no default (ADR-14)."""

def build_scene_partials(nc_paths: list[Path], rois: dict) -> pd.DataFrame:
    """Reduce a batch of scenes to ADDITIVE per-(date, roi_id) partials.
    Emits sums, never means, so a batch can be processed and its .nc files
    deleted before the next arrives without losing the ability to combine a
    UTC date whose scenes straddle the boundary (ADR-36).
    Unreadable scenes are logged and skipped, as before.
    Rows are NOT aggregated across scenes here: scene_name must survive to
    append_partials, which uses it as the idempotency key. The sum is
    deferred to collapse_partials.
    Schema: scene_name (str), date, roi_id, no2_weighted_sum (float64),
    no2_pixel_count (int64), qa_pass_count (int64), qa_total_count
    (int64)."""

def append_partials(partials_df: pd.DataFrame, path: Path | None = None) -> Path:
    """Append a batch's partials to no2_partials.parquet, atomically
    (ADR-11). Read-concat-rewrite: parquet has no append, and the file is a
    few MB against the ~2.5 TiB of scenes it summarises.
    Must complete BEFORE the batch's .nc files are deleted — that ordering
    is ADR-36's crash-safety contract.
    IDEMPOTENT, keyed on (scene_name, date, roi_id). A crash between this
    call and record_acquired leaves the partials written but the batch
    unrecorded, so the resumed run re-processes exactly these scenes;
    without the de-duplication their contribution would be counted twice.
    Found against real scenes by scripts/rehearse_batch_loop.py."""

def collapse_partials(
    partials_df: pd.DataFrame,
    *,
    max_gap_interpolation_days: int,
    dest: Path | None = None,
) -> pd.DataFrame:
    """Collapse accumulated partials into the documented daily table.
    Sums partials per (date, roi_id) across every batch, then recovers
    no2_mean = no2_weighted_sum / no2_pixel_count and
    qa_pass_rate = qa_pass_count / qa_total_count — algebraically the same
    quantity an unbatched run produces, differing only in float64 summation
    order (ADR-36). Gap flagging, interpolation, the (date, roi_id)
    uniqueness check and the atomic write are unchanged.
    Schema: date, roi_id, no2_mean, no2_pixel_count, qa_pass_rate, gap."""

def build_no2_daily(
    nc_paths: list[Path],
    rois: dict,
    *,
    max_gap_interpolation_days: int,
    dest: Path | None = None,
) -> pd.DataFrame:
    """Loop all scenes x all ROIs. Where multiple scenes intersect the same
    ROI on the same UTC date, aggregate by pixel-count-weighted mean
    (a scene with more valid pixels contributes more to that day's value) —
    never simple overwrite or naive concat, both of which corrupt the
    (date, roi_id) key. Drops non-overlapping (scene, ROI) pairs rather than
    emitting empty rows (ADR-18). Then applies flag_and_interpolate_gaps.
    Enforces (date, roi_id) uniqueness before saving.
    A file that cannot be read is logged and skipped, not fatal — one corrupt
    scene must not end a multi-hour aggregation.
    Saves atomically (architecture_decisions.md ADR-11) to dest, defaulting to
    data/processed/no2_daily.parquet.
    Schema: date (UTC Timestamp), roi_id (str), no2_mean (float64, mol/m²),
    no2_pixel_count (int64), qa_pass_rate (float64), gap (bool)."""
```

## `src/calendar_utils.py`
```python
def get_lny_dates(years: list[int]) -> list[pd.Timestamp]:
    """Return first day of Lunar New Year for each year using lunardate."""

GOLDEN_WEEK_PERIOD = (10, 1, 10, 7)   # Oct 1-7, the statutory holiday
MAY_DAY_ANCHOR = (5, 1)

def get_holiday_mask(
    date_range: pd.DatetimeIndex,
    lny_window_days: int,
    golden_week_window_days: int,
    may_day_window_days: int,
) -> pd.Series:
    """Boolean Series, True within the window of LNY, Golden Week, or May Day.

    The anchors are NOT uniform (ADR-25):
      - LNY:         +/- lny_window_days around the lunar new year's FIRST DAY
      - Golden Week: +/- golden_week_window_days around the PERIOD Oct 1-7,
                     giving Sep 27 - Oct 11. A single-day anchor would stop
                     masking on Oct 5 and leave Oct 6-7 — still statutory
                     holiday — flagged as normal operation.
      - May Day:     +/- may_day_window_days around May 1, giving Apr 28-May 4.
                     Deliberately does not span the full May 1-5 statutory
                     period; see ADR-05.

    All three window values come from config/model_params.yaml (see
    configuration.md, ADR-05) — no defaults; callers must pass them
    explicitly. Index matches date_range.
    The flag ANNOTATES; no stage filters rows on it (ADR-25)."""
```

## `src/correction.py`
```python
OVERPASS_HOURS_UTC = ("02:00", "03:00", "04:00", "05:00", "06:00")
"""ERA5 hours spanning the Sentinel-5P overpass of China (~03:00-05:00 UTC,
confirmed in ADR-18). NO2 lives hours, so only wind near overpass can have
shaped the measured column — ADR-24. Externally determined by the satellite's
orbit, not a project judgment call, so it is a constant rather than config."""

class WindCorrectionError(ValueError):
    """Wind data is missing, malformed, or does not match the documented
    schema. Distinct from an unstable fit, which falls back rather than
    raising (ADR-24)."""

def fetch_era5_wind(
    roi: dict, date_start: str, date_end: str, cds_client: cdsapi.Client
) -> pd.DataFrame:
    """Fetch ERA5 10m u/v wind components for the ROI bounding box.
    Wind speed is the SCALAR mean of hourly sqrt(u^2+v^2) over
    OVERPASS_HOURS_UTC, spatially averaged across the ROI box — never the
    magnitude of vector-averaged components, which lets opposing directions
    cancel and reports calm for a windy day (ADR-24).
    Requires an accepted ERA5 licence on the CDS account; the request is
    queued server-side and can take minutes.
    Schema: date (UTC Timestamp), roi_id (str), wind_speed_ms (float64)."""

def apply_wind_correction(
    anomaly_df: pd.DataFrame,
    wind_df: pd.DataFrame,
    *,
    min_observations: int,
) -> pd.DataFrame:
    """OLS regression of anomaly_score (NOT raw NO2) on wind speed per ROI —
    see architecture_decisions.md ADR-04. anomaly_df must already contain
    an anomaly_score column, i.e. must be the output of
    signal.compute_anomaly, not raw no2_daily.

    Removes the wind SLOPE only, keeping the intercept:
        wind_corrected_anomaly = anomaly_score - slope*(wind - mean_wind)
    Literal OLS residuals would be demeaned, forcing every ROI's mean
    corrected anomaly to exactly zero and erasing real economic signal
    (ADR-24 refines ADR-04's "residuals" wording).

    min_observations is required and keyword-only: below it, or on a
    degenerate fit (no variance in wind), the ROI is left UNCORRECTED —
    wind_corrected_anomaly = anomaly_score — and logged, rather than having a
    noise-driven slope applied (ADR-24). From config
    (min_wind_correction_observations), no default (ADR-14).

    Rows with NaN anomaly_score or missing wind are excluded from the fit and
    emit NaN. Never divides by wind speed, so near-calm days are not a
    numerical hazard (ADR-24).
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
    lookback_years years, EXCLUDING the observation's own year: for a date in
    year Y the window is Y-1 .. Y-lookback_years (ADR-23). Including Y would
    put the observation inside its own baseline and damp exactly the large
    deviations the index exists to detect. No default for lookback_years —
    must be passed explicitly from config.
    MUST exclude gap=True rows from the median (ADR-20): interpolated values
    are reconstructions, and admitting them would let synthesized data set the
    baseline for other days, including fully observed ones. baseline_years_used
    counts years with at least one OBSERVED same-week value, so ADR-10's
    low_confidence_baseline keeps its meaning.
    Returns df with added columns baseline (float64) and
    baseline_years_used (int64, count of years actually available,
    may be < lookback_years for early dates — see ADR-10)."""

def compute_anomaly(
    no2_df: pd.DataFrame, baseline_df: pd.DataFrame, *, lookback_years: int
) -> pd.DataFrame:
    """(observed - baseline) / baseline per ROI.
    lookback_years is required and keyword-only (ADR-23): the spec derived
    low_confidence_baseline from it without giving the function the value.
    From config, no default (ADR-14).
    A baseline that is missing or <= 0 yields anomaly_score = NaN rather than
    a division artefact — TROPOMI NO2 retrievals go legitimately negative over
    clean regions, and a negative denominator would invert the sign of the
    result (ADR-23).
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
    Interpolated ROI-days carry qa_pass_rate=NaN and MUST remain excluded
    (ADR-20). Do not fillna, coerce, or dropna in any way that would admit
    them, and assert the exclusion directly in tests rather than relying on
    NaN comparison semantics holding by accident.
    Requires a wind_corrected_anomaly column (from
    correction.apply_wind_correction). Raises rather than falling back to the
    uncorrected anomaly_score: ADR-04 makes wind correction non-negotiable, and
    a silent fallback would ship the confounded index it exists to prevent.
    Schema: date, ciai_score (float64), roi_count (int64),
    low_coverage (bool)."""

def summarize_coverage(anomaly_df: pd.DataFrame, ciai_df: pd.DataFrame) -> dict:
    """Report the gap and low-coverage fractions as SEPARATE numbers, plus the
    attribution split ADR-20 requires before either can be interpreted.
    Attribution keys on qa_pass_rate.isna(), NOT on gap (ADR-26): gap means
    "no usable measurement" and so includes fully-clouded ROI-days that WERE
    observed, which are a weather problem, not an acquisition shortfall.
    Returns {gap_fraction, low_coverage_fraction,
    low_coverage_dates_all_unobserved, low_coverage_dates_below_threshold,
    low_confidence_fraction, extreme_anomaly_count, n_roi_days, n_dates}.
    The unobserved key was renamed from ..._all_interpolated, which named
    the wrong thing — a NaN pass rate is UNOBSERVED, not interpolated
    (ADR-26, ADR-37). A true interpolated count is not returned: the
    columns that would distinguish the two live in no2_daily, not in the
    anomaly_daily schema this function receives. Never combine these into one "coverage" figure: a
    gap is fixed by downloading more scenes, a below-threshold day by
    revisiting roi_qa_pass_rate_threshold (ADR-20, ADR-23)."""

def save_anomaly_daily(df: pd.DataFrame, path: Path | None = None) -> None:
    """Validate schema then save atomically (ADR-11) to
    data/processed/anomaly_daily.parquet. path defaults to that location.
    Schema: date, roi_id, anomaly_score, wind_corrected_anomaly,
    wind_speed_ms, holiday_flag, qa_pass_rate, low_confidence_baseline.
    wind_speed_ms is persisted because model.build_features has no other
    source for its wind feature (ADR-29)."""

def save_ciai_daily(df: pd.DataFrame, path: Path | None = None) -> None:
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

def build_features(
    ciai_df: pd.DataFrame,
    anomaly_df: pd.DataFrame,
    *,
    lag_days: tuple[int, ...],
    rolling_mean_days: tuple[int, ...],
    rolling_min_periods_fraction: float,
) -> pd.DataFrame:
    """Engineered features: ciai_lag_{n} for each lag_days entry,
    ciai_roll_{n} for each rolling_mean_days entry, plus wind_speed,
    holiday_flag, month_sin, month_cos.
    Windows are passed explicitly from config, never read here — ADR-14
    makes config.py the only YAML reader (ADR-30).
    anomaly_df is required, not optional: ciai_daily.parquet carries
    neither holiday_flag nor wind_speed_ms, so both are aggregated per
    date from the per-ROI table (ADR-29, ADR-30).
    Rolling means are shifted one day so no window includes its own row's
    date, and require ceil(n * rolling_min_periods_fraction) observations
    rather than pandas' default of all n — the default demands a run of
    CONSECUTIVE qualifying days, which a 28-day window never gets (ADR-38).
    Lags are computed BEFORE low_coverage dates are excluded, so removing a
    low-coverage day does not redefine what "7 days ago" means for its
    neighbours. Lag semantics were audited and are CORRECT: a positional
    shift is a calendar shift because the composite is one contiguous row
    per date. That contiguity is now asserted, not assumed — a missing date
    row raises (ADR-38). Do not reindex or rewrite lags to skip NaN rows.
    holiday_flag is left nullable so a date absent from anomaly_df is
    dropped; NaN.astype("bool") is True, so coercing it would invent a
    holiday (ADR-38).
    Excludes low_coverage=True dates. Rows with any NaN feature (the
    lag/rolling warm-up) are dropped, never imputed.
    Returns date, ciai_score, and one column per feature, indexed 0..n-1."""


def build_target(features_df: pd.DataFrame, *, horizon_days: int) -> pd.Series:
    """The ADR-32 target: ciai_score(t + horizon_days days) - ciai_score(t),
    the realized change in the composite horizon_days CALENDAR days ahead,
    looked up by date — never a positional shift, because features_df has
    low-coverage holes (ADR-41). Float-valued and regressed, even though the
    metric judging it is directional.
    NaN wherever t + h is absent from the frame (a dropped low-coverage
    date, or past the end); left for train_test_split_temporal to drop,
    never filled. Rejected alternative: predicting the level at t+h and
    differencing predictions (ADR-32)."""

def train_test_split_temporal(
    df: pd.DataFrame, test_start: str
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    """Time-aware split. No shuffle. test_start comes from config
    (test_start_date, default reasoning documented in
    architecture_decisions.md ADR-12 context — no in-code default).
    Drops rows with a NaN target before splitting.
    RAISES if either side is empty, naming test_start and the data's
    actual span. Never returns an empty test set and never adjusts
    test_start to make a split produce rows — on pilot data an empty test
    set is the expected, correct result.
    date and target are excluded from X. ciai_score — the level at t — IS
    an input: it is observed at t, and the change target mean-reverts in
    it (ADR-42).
    Returns X_train, X_test, y_train, y_test, each keeping df's index so a
    series built on df (the persistence baseline) aligns by label (ADR-41)."""

def train_xgboost(
    X_train: pd.DataFrame, y_train: pd.Series, params: Mapping[str, Any]
) -> xgb.XGBRegressor:
    """Train XGBoost regressor. params is ModelParams.xgboost_params,
    passed by the caller and forwarded verbatim — no hyperparameter is
    set, defaulted, or overridden here (ADR-31). Typed Mapping rather than
    dict because config returns an immutable proxy."""

def evaluate_directional_accuracy(
    y_true: pd.Series, y_pred: pd.Series
) -> float:
    """Primary metric: fraction of rows where sign(y_true) == sign(y_pred).
    Both arguments are ALREADY change series (ADR-32), so this differences
    nothing itself — handing it two level series silently measures the
    wrong thing.
    Rows where either side is NaN, and rows where y_true is exactly 0.0,
    leave the denominator: a zero change has no direction and scoring it
    would need an arbitrary tie-break. A y_pred of exactly 0.0 is NOT
    excluded — it scores as a miss.
    Raises if no rows remain, rather than returning 0.0, which would read
    as a catastrophic model rather than an empty evaluation."""

def compute_persistence_baseline(
    features_df: pd.DataFrame, *, horizon_days: int
) -> pd.Series:
    """Naive/persistence directional baseline: the most recent FULLY
    REALIZED h-day change, ciai_score(t) - ciai_score(t - h days) — the
    target dated t-h. Not y_true.shift(1), which for h > 1 reads h-1 days
    of the future (ADR-41). Built on the whole frame, since t-h may fall
    in training; aligned to features_df's index. NaN where t-h is absent,
    dropped at scoring time, never filled. Because the target is already a
    change series (ADR-32), the result is the same kind of object as a
    model prediction, which is what lets compare_baselines push all three
    through one metric function.
    See architecture_decisions.md ADR-12 for why this is preferred over a
    'predict no change' baseline (which has no principled tie-breaking
    rule for a binary directional metric)."""

def compare_baselines(
    y_true: pd.Series, y_pred_model: pd.Series, y_pred_persistence: pd.Series
) -> dict:
    """Returns {model_accuracy, random_baseline_accuracy
    (= RANDOM_BASELINE_ACCURACY), persistence_accuracy, n_scored}. Per
    ADR-12, the model must strictly exceed both baselines, not just clear
    min_directional_accuracy in isolation.
    All three are scored on ONE jointly-aligned row set, and n_scored is
    that set's size. Pass n_scored — not count_scored_rows(y_true,
    y_pred_model) — to compute_binomial_significance: the latter keeps the
    leading row persistence cannot reach, so pairing them would test an
    accuracy against a sample size that is not its own (ADR-38)."""

def compute_binomial_significance(accuracy: float, n: int) -> float:
    """One-sided binomial test of accuracy against H0=0.5 (scipy.stats.
    binomtest). n MUST be the actual held-out test-set row count computed
    at call time — never a hardcoded/assumed sample size (ADR-12).
    Returns the p-value."""

def count_scored_rows(y_true: pd.Series, y_pred: pd.Series) -> int:
    """Number of rows evaluate_directional_accuracy actually scores, after
    NaN and zero-change rows drop out. Exists so n for
    compute_binomial_significance is measured rather than assumed — it is
    smaller than the test set, and ADR-12 forbids a hardcoded N."""

def compute_shap(
    model: xgb.XGBRegressor, X: pd.DataFrame
) -> shap.Explanation:
    """Return SHAP values for full feature matrix. Returns the Explanation
    rather than raw arrays, because viz.make_shap_summary reads feature
    names off it."""

def save_model(model: xgb.XGBRegressor, path: Path) -> None:
    """Pickle the model to path atomically — temp file then os.replace,
    the same ADR-11 pattern as io_utils.write_parquet_atomic. Written
    inline rather than generalising io_utils, which exists to share the
    parquet writer among three callers. Creates parent directories."""

def load_model(path: Path) -> xgb.XGBRegressor:
    """Read back a regressor written by save_model, so 05_dashboard can
    explain the model Phase 3 saved rather than retraining a second copy
    that could silently diverge. pickle.load executes arbitrary code — for
    artifacts this pipeline wrote, never a downloaded file.
    Raises FileNotFoundError naming the notebook that produces it."""
```

## `src/validation.py`
```python
def load_pmi(path: Path) -> pd.DataFrame:
    """Ingest the user-supplied NBS + Caixin PMI CSV. Standardize columns.
    NEVER creates, downloads, or synthesises this file — raises
    FileNotFoundError naming the path and its provenance if absent.
    Validates monthly frequency, no duplicate months, and values inside a
    plausible diffusion-index range (outside it is a parsing error, not a
    reading).
    Schema: date (UTC Timestamp, first of month), pmi_nbs (float64),
    pmi_caixin (float64)."""

def aggregate_ciai_monthly(ciai_df: pd.DataFrame) -> pd.Series:
    """Mean ciai_score per calendar month, indexed by month start,
    excluding low_coverage=True days. PMI is monthly and CIAI is daily;
    aggregating up loses less than interpolating down. Months with no
    usable day are absent rather than NaN."""

def compute_cross_correlation(
    ciai_monthly: pd.Series, pmi: pd.Series, max_lag: int
) -> pd.DataFrame:
    """Pearson r and p-value at each lag from -max_lag to +max_lag months.
    max_lag comes from config (pmi_max_lag_months, ADR-13) — no default.
    SIGN CONVENTION: a positive lag means CIAI LEADS PMI by that many
    months; at lag k the pairs correlated are (ciai[t], pmi[t + k]).
    Inverting this inverts the project's central claim, so it is asserted
    in tests, not merely documented.
    Called once per series — NBS decides the gate, Caixin is a robustness
    check, never pooled (ADR-33).
    Raises if any lag has fewer than 3 overlapping months: a Pearson r on
    two points is +/-1.0 by construction.
    Schema: lag (int), r (float64), p_value (float64), sorted by lag."""

def find_lead_lag(corr_df: pd.DataFrame) -> int:
    """Return lag (months) at maximum absolute r. Absolute, not signed: a
    strong negative correlation is as much evidence of a relationship as a
    positive one. Ties break toward the smaller |lag| (the less
    extravagant claim); a remaining tie between +k and -k breaks to -k,
    crediting CIAI with no lead it did not earn."""

def summarize_validation(corr_df: pd.DataFrame) -> dict:
    """Return {best_r, best_lag, p_value, n_lags_tested}. n_lags_tested
    (= 2*max_lag + 1) must be reported alongside the result so MODEL_CARD
    can disclose the multiple-comparison context per
    architecture_decisions.md ADR-13 — the reported lag is the best of
    n_lags_tested tested, not a single pre-registered hypothesis."""
```

## `src/viz.py`
```python
def make_roi_map(anomaly_df: pd.DataFrame, rois: dict) -> go.Figure:
    """Plotly go.Scattermap colored by each ROI's most recent non-null
    wind_corrected_anomaly, at its bounding-box centroid.
    Takes the PER-ROI table: ciai_daily.parquet is the composite and has
    no roi_id, so there was never a per-ROI value in it to colour by
    (ADR-34). Diverging scale centred on zero — the anomaly is signed.
    go.Scattermap, not the deprecated Scattermapbox: plotly is pinned at
    6.9.0, and one code path is written for it (ADR-34)."""

def make_timeseries(
    ciai_df: pd.DataFrame, pmi_df: pd.DataFrame
) -> go.Figure:
    """Dual y-axis: CIAI left, both PMI series right. COVID window and
    every LNY annotated. LNY dates come from calendar_utils.get_lny_dates,
    never hardcoded (ADR-05). The legend marks NBS pre-registered and
    Caixin a robustness check, so the second line cannot be misread as a
    second attempt at the Phase 4 gate (ADR-33)."""

def make_shap_summary(shap_values: shap.Explanation) -> go.Figure:
    """Plotly dot plot of mean absolute SHAP values by feature."""

def export_dashboard(figures: list[go.Figure], path: Path) -> None:
    """Write one self-contained HTML document, atomically (ADR-11).
    The plotly bundle is inlined into the FIRST figure
    (include_plotlyjs="inline") and omitted from the rest
    (include_plotlyjs=False), all as full_html=False fragments, so the
    library is embedded exactly once and the file opens offline.
    Self-containment is asserted against the MARKUP — no <script src>, no
    external <link>/<img>/<iframe> — not by searching for the substring
    "cdn.plot.ly", which plotly's own minified source always contains
    (ADR-34). Basemap tiles are still fetched at view time; that is
    inherent to any tile map."""
```
