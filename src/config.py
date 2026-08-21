"""The single reader of ``config/*.yaml``.

No other module in ``src/`` opens a YAML file. Values are validated once, at
load time, and returned as frozen dataclasses that callers pass explicitly
into the functions that need them. See ``docs/architecture_decisions.md``
ADR-14 for why this module exists and why it does not expose a singleton.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any

import yaml

# Resolved from this file, never from the working directory: under ADR-07 the
# notebooks run in Colab, where cwd is not the repository root.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = PROJECT_ROOT / "config"
MODEL_PARAMS_PATH = CONFIG_DIR / "model_params.yaml"
ROI_DEFINITIONS_PATH = CONFIG_DIR / "roi_definitions.yaml"

_DATE_FORMAT = "%Y-%m-%d"


class ConfigError(ValueError):
    """Raised for any malformed, missing, or out-of-range config value."""


@dataclass(frozen=True)
class ROI:
    """One region of interest.

    Fields mirror the ``roi`` data contract in ``docs/configuration.md``
    exactly. Geometry is validated on construction so that an inverted or
    out-of-range bounding box fails here rather than surfacing many stages
    later as an empty clip result indistinguishable from missing data.

    Attributes:
        id: Short ROI identifier, e.g. ``"BTH"``.
        name: Human-readable region name.
        min_lon: Western bound, decimal degrees (WGS84).
        min_lat: Southern bound, decimal degrees (WGS84).
        max_lon: Eastern bound, decimal degrees (WGS84).
        max_lat: Northern bound, decimal degrees (WGS84).
        primary_sector: Dominant industrial sector, for reporting only.
    """

    id: str
    name: str
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float
    primary_sector: str

    def __post_init__(self) -> None:
        """Validate identifiers and bounding-box geometry.

        Raises:
            ConfigError: If a field is empty, non-numeric, outside valid
                geographic range, or describes an inverted bounding box.
        """
        for name in ("id", "name", "primary_sector"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ConfigError(
                    f"ROI field {name!r} must be a non-empty string, got {value!r}"
                )

        for name in ("min_lon", "max_lon"):
            _require_number_in_range(getattr(self, name), -180.0, 180.0, name, self.id)
        for name in ("min_lat", "max_lat"):
            _require_number_in_range(getattr(self, name), -90.0, 90.0, name, self.id)

        if self.min_lon >= self.max_lon:
            raise ConfigError(
                f"ROI {self.id!r}: min_lon ({self.min_lon}) must be less than "
                f"max_lon ({self.max_lon})"
            )
        if self.min_lat >= self.max_lat:
            raise ConfigError(
                f"ROI {self.id!r}: min_lat ({self.min_lat}) must be less than "
                f"max_lat ({self.max_lat})"
            )

    def as_dict(self) -> dict[str, Any]:
        """Return the ``roi: dict`` data contract from ``configuration.md``.

        This is the shape passed to every ``src/`` function whose signature
        types a parameter as ``roi: dict``.

        Returns:
            Dict with keys ``id, name, min_lon, min_lat, max_lon, max_lat,
            primary_sector``.
        """
        return {field.name: getattr(self, field.name) for field in fields(self)}


@dataclass(frozen=True)
class ModelParams:
    """Every key in ``config/model_params.yaml``, one field each.

    Field names and the YAML key set must match exactly; a missing or unknown
    key is a :class:`ConfigError` rather than a silently applied default
    (ADR-14). List-valued keys are stored as tuples and the mapping-valued
    ``xgboost_params`` as a :class:`~types.MappingProxyType`, because a frozen
    dataclass holding a list or a dict is only shallowly immutable (ADR-31).

    Rationale for each value lives in the ADR named beside it in the YAML.
    """

    roi_qa_pass_rate_threshold: float
    min_rois_for_coverage: int
    max_gap_interpolation_days: int
    baseline_lookback_years: int
    lny_window_days: int
    golden_week_window_days: int
    may_day_window_days: int
    min_wind_correction_pass_fraction: float
    min_wind_correction_observations: int
    test_start_date: str
    lag_days: tuple[int, ...]
    rolling_mean_days: tuple[int, ...]
    rolling_min_periods_fraction: float
    forecast_horizon_days: tuple[int, ...]
    xgboost_params: Mapping[str, Any]
    min_directional_accuracy: float
    binomial_significance_threshold: float
    pmi_max_lag_months: int
    pmi_significance_threshold: float
    pmi_preferred_significance: float
    cdse_rate_limit_per_hour: int
    acquisition_batch_scenes: int
    acquisition_free_space_margin_gib: int
    acquisition_start_date: str


# Validation rules, keyed by ModelParams field name. Every field must appear in
# exactly one group; _validate_model_params asserts that, so a field added to
# the dataclass without a rule fails loudly instead of going unchecked.
_FRACTION_KEYS = frozenset(
    {
        "roi_qa_pass_rate_threshold",
        "min_wind_correction_pass_fraction",
        "min_directional_accuracy",
        "binomial_significance_threshold",
        "rolling_min_periods_fraction",
        "pmi_significance_threshold",
        "pmi_preferred_significance",
    }
)
_POSITIVE_INT_KEYS = frozenset(
    {
        "min_rois_for_coverage",
        "max_gap_interpolation_days",
        "baseline_lookback_years",
        "lny_window_days",
        "golden_week_window_days",
        "may_day_window_days",
        "pmi_max_lag_months",
        "cdse_rate_limit_per_hour",
        "min_wind_correction_observations",
        "acquisition_batch_scenes",
        "acquisition_free_space_margin_gib",
    }
)
_POSITIVE_INT_LIST_KEYS = frozenset(
    {"lag_days", "rolling_mean_days", "forecast_horizon_days"}
)
_DATE_KEYS = frozenset({"test_start_date", "acquisition_start_date"})
_MAPPING_KEYS = frozenset({"xgboost_params"})


def load_model_params(path: Path | None = None) -> ModelParams:
    """Load and validate ``config/model_params.yaml``.

    Args:
        path: Override for the config location. Defaults to the canonical
            repo-relative path. Used by tests to load fixture files.

    Returns:
        A validated, immutable :class:`ModelParams`.

    Raises:
        ConfigError: On a missing file, malformed YAML, a missing or unknown
            key, a wrong type, or an out-of-range value. No default is ever
            substituted for a missing key.
    """
    resolved = MODEL_PARAMS_PATH if path is None else path
    raw = _load_yaml_mapping(resolved)
    _require_exact_keys(raw, {field.name for field in fields(ModelParams)}, resolved)
    return ModelParams(**_validate_model_params(raw, resolved))


def load_rois(path: Path | None = None) -> dict[str, ROI]:
    """Load and validate ``config/roi_definitions.yaml``.

    Args:
        path: Override for the config location. Defaults to the canonical
            repo-relative path. Used by tests to load fixture files.

    Returns:
        Mapping of ``roi_id`` to :class:`ROI`, in file order. This is the
        ``rois: dict`` argument taken by ``raster.build_no2_daily``; callers
        needing a single ``roi: dict`` pass ``rois[roi_id].as_dict()``.

    Raises:
        ConfigError: On a missing file, malformed YAML, a missing or unknown
            ROI field, invalid geometry, or a duplicate ``id``.
    """
    resolved = ROI_DEFINITIONS_PATH if path is None else path
    raw = _load_yaml_mapping(resolved)
    _require_exact_keys(raw, {"rois"}, resolved)

    entries = raw["rois"]
    if not isinstance(entries, list) or not entries:
        raise ConfigError(f"{resolved}: 'rois' must be a non-empty list")

    expected = {field.name for field in fields(ROI)}
    rois: dict[str, ROI] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ConfigError(f"{resolved}: ROI at index {index} must be a mapping")
        _require_exact_keys(entry, expected, f"{resolved} (ROI at index {index})")

        roi = ROI(**entry)
        if roi.id in rois:
            raise ConfigError(f"{resolved}: duplicate ROI id {roi.id!r}")
        rois[roi.id] = roi

    return rois


def _load_yaml_mapping(path: Path) -> dict[str, Any]:
    """Read a YAML file that must contain a top-level mapping.

    Uses ``yaml.safe_load`` only: under ADR-07 config can arrive from a
    mounted Drive, which makes ``yaml.load`` an arbitrary-code-execution path.

    Raises:
        ConfigError: If the file is missing, unreadable, not valid YAML, or
            does not contain a top-level mapping (an empty file parses to
            ``None``, which is a config error rather than an empty config).
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"Config file not found: {path}") from exc
    except OSError as exc:
        raise ConfigError(f"Could not read config file {path}: {exc}") from exc

    try:
        parsed = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Malformed YAML in {path}: {exc}") from exc

    if not isinstance(parsed, dict):
        raise ConfigError(
            f"{path}: expected a top-level mapping, got {type(parsed).__name__}"
        )
    return parsed


def _require_exact_keys(
    mapping: dict[str, Any], expected: set[str], source: Path | str
) -> None:
    """Assert a mapping's key set matches ``expected`` exactly.

    Unknown keys are rejected as firmly as missing ones: a silently ignored
    extra key is how a renamed threshold ends up doing nothing while still
    appearing configured (ADR-14).

    Raises:
        ConfigError: Listing the missing and/or unknown keys.
    """
    present = set(mapping)
    missing = sorted(expected - present)
    unknown = sorted(present - expected)
    if missing:
        raise ConfigError(f"{source}: missing required key(s): {', '.join(missing)}")
    if unknown:
        raise ConfigError(f"{source}: unknown key(s): {', '.join(unknown)}")


def _validate_model_params(raw: dict[str, Any], source: Path) -> dict[str, Any]:
    """Type- and range-check every model parameter, returning coerced values.

    Raises:
        ConfigError: On any wrong type or out-of-range value, or if a
            ``ModelParams`` field has no validation rule assigned.
    """
    validated: dict[str, Any] = {}
    for field in fields(ModelParams):
        key = field.name
        value = raw[key]

        if key in _FRACTION_KEYS:
            _require_number_in_range(value, 0.0, 1.0, key, source, exclusive_min=True)
            validated[key] = float(value)
        elif key in _POSITIVE_INT_KEYS:
            validated[key] = _require_positive_int(value, key, source)
        elif key in _POSITIVE_INT_LIST_KEYS:
            validated[key] = _require_positive_int_tuple(value, key, source)
        elif key in _DATE_KEYS:
            validated[key] = _require_date_string(value, key, source)
        elif key in _MAPPING_KEYS:
            validated[key] = _require_number_mapping(value, key, source)
        else:
            raise ConfigError(
                f"No validation rule defined for ModelParams field {key!r}. "
                "Add it to one of the rule groups in src/config.py."
            )

    return validated


def _require_number_in_range(
    value: Any,
    minimum: float,
    maximum: float,
    key: str,
    source: Path | str,
    exclusive_min: bool = False,
) -> float:
    """Assert ``value`` is a real number within the given inclusive bounds.

    ``bool`` is rejected explicitly: it is a subclass of ``int`` in Python, so
    a stray ``true`` in YAML would otherwise validate as the number 1.

    Raises:
        ConfigError: If the value is not numeric or falls outside the range.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{source}: {key} must be a number, got {value!r}")
    if value < minimum or value > maximum or (exclusive_min and value == minimum):
        low = f"({minimum}" if exclusive_min else f"[{minimum}"
        raise ConfigError(
            f"{source}: {key} must be within {low}, {maximum}], got {value!r}"
        )
    return float(value)


def _require_positive_int(value: Any, key: str, source: Path | str) -> int:
    """Assert ``value`` is an integer strictly greater than zero.

    Raises:
        ConfigError: If the value is not an integer or is not positive.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{source}: {key} must be an integer, got {value!r}")
    if value <= 0:
        raise ConfigError(f"{source}: {key} must be positive, got {value!r}")
    return value


def _require_positive_int_tuple(
    value: Any, key: str, source: Path | str
) -> tuple[int, ...]:
    """Assert ``value`` is a non-empty list of positive integers.

    Raises:
        ConfigError: If the value is not a non-empty list, or any element is
            not a positive integer.
    """
    if not isinstance(value, list) or not value:
        raise ConfigError(f"{source}: {key} must be a non-empty list, got {value!r}")
    return tuple(
        _require_positive_int(item, f"{key} element", source) for item in value
    )


def _require_number_mapping(
    value: Any, key: str, source: Path | str
) -> Mapping[str, Any]:
    """Assert ``value`` is a non-empty mapping of string keys to numbers.

    Returned as a :class:`~types.MappingProxyType` over a copy, for the same
    reason list keys become tuples: ``ModelParams`` is ``frozen=True``, but a
    plain dict field would still be mutable in place, making a cross-module
    config edit an invisible side effect (ADR-14, ADR-31).

    Values are left in their parsed types rather than coerced to ``float``:
    they are forwarded verbatim to ``xgboost.XGBRegressor``, which requires
    ``n_estimators`` and ``random_state`` to be genuine ints.

    Raises:
        ConfigError: If the value is not a non-empty mapping, or any key is
            not a string, or any value is not a number. ``bool`` is rejected
            explicitly, being an ``int`` subclass in Python.
    """
    if not isinstance(value, dict) or not value:
        raise ConfigError(f"{source}: {key} must be a non-empty mapping, got {value!r}")
    for name, item in value.items():
        if not isinstance(name, str):
            raise ConfigError(f"{source}: {key} keys must be strings, got {name!r}")
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ConfigError(
                f"{source}: {key}[{name!r}] must be a number, got {item!r}"
            )
    return MappingProxyType(dict(value))


def _require_date_string(value: Any, key: str, source: Path | str) -> str:
    """Assert ``value`` is a ``YYYY-MM-DD`` date string.

    A bare ``2023-01-01`` in YAML parses to a ``datetime.date``, not a string;
    that is rejected so the quoted form in the config file stays canonical and
    matches the date contract in ``docs/configuration.md``.

    Raises:
        ConfigError: If the value is not a string in ``YYYY-MM-DD`` form.
    """
    if not isinstance(value, str):
        raise ConfigError(
            f"{source}: {key} must be a quoted 'YYYY-MM-DD' string, got "
            f"{value!r} ({type(value).__name__})"
        )
    try:
        datetime.strptime(value, _DATE_FORMAT)
    except ValueError as exc:
        raise ConfigError(
            f"{source}: {key} must be a 'YYYY-MM-DD' date, got {value!r}"
        ) from exc
    return value
