"""Sentinel-5P L2 NO2 scene discovery and download from CDSE.

Phase 1's entry point: ``query_scenes`` asks the CDSE OData catalogue which
products intersect an ROI over a date range, and ``download_scene`` /
``bulk_download`` fetch them into ``data/raw/``, idempotently and atomically, so
a run interrupted by a Colab session reset resumes without re-fetching or
corrupting anything (see ``docs/architecture_decisions.md`` ADR-07, ADR-15).

Every endpoint, field name, and payload format here was confirmed against the
live service on 2026-08-07 — see ADR-16, and re-run
``scripts/verify_live_cdse.py`` to re-verify. In particular the catalogue is
OData (the older resto/OpenSearch API is gone), and products arrive as raw
NetCDF-4, so nothing here unzips anything.

Nothing here interprets the ``.nc`` payloads — that is ``raster.py``'s job.
"""

from __future__ import annotations

import logging
import os
import shutil
import time
from datetime import datetime, timezone
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from src.config import PROJECT_ROOT
from src.io_utils import write_parquet_atomic

# run_batch_loop reduces each batch to partials before deleting it, so the
# orchestrator has to reach into raster.py. Not a cycle: raster.py imports only
# config.py and io_utils.py, and nothing in it imports acquisition.py.
from src.raster import append_partials, build_scene_partials

LOGGER = logging.getLogger(__name__)

# The OData product catalogue. The older resto/OpenSearch API returns 404 for
# every collection spelling — ADR-16.
CDSE_CATALOGUE_URL = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"

# Downloads address the download host directly. Requesting $value on the
# catalogue host 301-redirects here, and HTTP clients drop the Authorization
# header across a cross-host redirect, producing a 401 that looks exactly like
# an expired token and would abort the whole bulk run — ADR-16.
CDSE_DOWNLOAD_URL_TEMPLATE = (
    "https://download.dataspace.copernicus.eu/odata/v1/Products({id})/$value"
)

CDSE_COLLECTION = "SENTINEL-5P"

# CDSE's product type code for the TROPOMI L2 tropospheric NO2 column.
S5P_NO2_PRODUCT_TYPE = "L2__NO2___"

# Processing-mode markers accepted from the product name. RPRO is the only
# stream available before ~2022-07 (it covers the COVID validation window) and
# OFFL the only one after; the two are disjoint, so accepting both cannot
# double-count an overpass. NRTI — the low-latency, lower-quality tier — is
# excluded. Confirmed by live query, ADR-16.
ACCEPTED_PROCESSING_MODES = ("OFFL", "RPRO")

_DATE_FORMAT = "%Y-%m-%d"
_SECONDS_PER_HOUR = 3600
_GIB = 1024**3

# Operational constants for talking to CDSE. These are transport mechanics, not
# analysis parameters: none of them can change a value in no2_daily.parquet, so
# they are named constants here rather than entries in model_params.yaml (see
# docs/coding_standards.md — the magic-number policy governs thresholds that
# reflect a project judgment call about the *result*).
_RESULTS_PER_PAGE = 1000
# OData paginates by following @odata.nextLink; the cap only bounds a runaway
# loop if the service ever stops terminating the chain.
_MAX_PAGES = 500
_QUERY_TIMEOUT_SECONDS = 60
# (connect, read): a read timeout must tolerate CDSE's slow first byte on a
# several-hundred-megabyte product.
_DOWNLOAD_TIMEOUT_SECONDS = (30, 300)
_DOWNLOAD_CHUNK_BYTES = 1024 * 1024
_MAX_DOWNLOAD_ATTEMPTS = 5
# A full 4-ROI crawl pages through ~14k entries and takes minutes; a bare
# transport blip (e.g. a mid-crawl BrokenPipeError) must not be fatal to the
# whole query the way it would have been before this retry existed.
_MAX_QUERY_ATTEMPTS = 5
# Consecutive re-authentications tolerated before a 401 is treated as a
# credential problem rather than an expiry. Reset by any successful download,
# so a long run re-authenticates as often as it genuinely needs to (ADR-27).
_MAX_REAUTHENTICATIONS = 3
# Separate from _MAX_REAUTHENTICATIONS: bounds retries of a single token-fetch
# call that fails transiently (a network blip reaching CDSE's identity
# endpoint), not retries of a token CDSE has rejected outright.
_MAX_TOKEN_REFRESH_ATTEMPTS = 3
_BACKOFF_BASE_SECONDS = 5.0
_MAX_BACKOFF_SECONDS = 600.0

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_UNAUTHORIZED_STATUS_CODES = frozenset({401, 403})

_SCENE_KEYS = ("id", "name", "date", "download_url")


class TokenExpiredError(RuntimeError):
    """CDSE rejected the bearer token (HTTP 401/403).

    Fatal to a bulk run: CDSE tokens live on the order of minutes while a full
    download spans hours, so the caller must re-authenticate via
    :func:`src.auth.get_cdse_token` and re-run. Subclasses ``RuntimeError`` so
    callers that only catch ``RuntimeError`` still behave correctly (ADR-15).
    """


def query_scenes(
    roi: dict,
    date_start: str,
    date_end: str,
    token: str,
    *,
    token_provider: Callable[[], str] | None = None,
) -> list[dict]:
    """Query the CDSE OData catalogue for Sentinel-5P L2 NO2 scenes over an ROI.

    Products are returned in both accepted processing modes (OFFL and RPRO);
    NRTI is filtered out client-side. See ADR-16 for why RPRO is required.

    Args:
        roi: The ``roi`` data contract from ``docs/configuration.md``; only the
            bounding-box keys and ``id`` are read here.
        date_start: Inclusive UTC start date, ``"YYYY-MM-DD"``.
        date_end: Inclusive UTC end date, ``"YYYY-MM-DD"``.
        token: CDSE bearer token from :func:`src.auth.get_cdse_token`.
        token_provider: Optional callable returning a fresh bearer token. A
            full 4-ROI crawl pages through ~14k entries and can run past a
            single token's ~10-minute lifetime (observed live, 2026-08-24);
            without a provider, expiry mid-crawl is fatal exactly as before.
            With one, the current page is retried with a new token, up to
            ``_MAX_REAUTHENTICATIONS`` consecutive times — the same contract
            :func:`bulk_download` already gives the download side (ADR-27).

    Returns:
        Scene dicts (the ``scene`` contract in ``docs/configuration.md``),
        deduplicated by product id and sorted by ``(date, name)``. Empty if the
        window genuinely contains no products in an accepted processing mode.

    Raises:
        ValueError: If a date is malformed or ``date_end`` precedes
            ``date_start``.
        RuntimeError: On a transport failure, a non-200 response, or a response
            whose shape does not match the documented catalogue contract.
        TokenExpiredError: If the token is rejected and no ``token_provider``
            was given, or re-authentication keeps producing rejected tokens.
    """
    _parse_date(date_start, "date_start")
    _parse_date(date_end, "date_end")
    if date_end < date_start:
        raise ValueError(
            f"date_end ({date_end}) must not precede date_start ({date_start})"
        )

    url: str | None = CDSE_CATALOGUE_URL
    params: dict[str, Any] | None = {
        "$filter": build_product_filter(roi, date_start, date_end),
        "$top": _RESULTS_PER_PAGE,
        "$orderby": "ContentDate/Start asc",
    }
    scenes: dict[str, dict] = {}
    excluded = 0
    reauthentications = 0

    for _ in range(_MAX_PAGES):
        while True:
            try:
                entries, next_url = _fetch_catalogue_page(
                    url=url, params=params, token=token
                )
                break
            except TokenExpiredError:
                if token_provider is None:
                    raise
                if reauthentications >= _MAX_REAUTHENTICATIONS:
                    LOGGER.error(
                        "Token rejected %d times in a row mid-catalogue-crawl "
                        "for ROI %s; this is a credential problem, not an "
                        "expiry.",
                        reauthentications,
                        roi.get("id"),
                    )
                    raise
                reauthentications += 1
                LOGGER.warning(
                    "Token expired mid-catalogue-crawl for ROI %s; "
                    "re-authenticating (%d/%d) and retrying (ADR-27)",
                    roi.get("id"),
                    reauthentications,
                    _MAX_REAUTHENTICATIONS,
                )
                token = _refresh_token(token_provider)
        # A success means the new token works, so the allowance resets --
        # matching bulk_download's contract (bounds consecutive failures,
        # not the crawl total).
        reauthentications = 0
        url = next_url
        # @odata.nextLink is a fully-formed URL: the filter is already baked in.
        params = None
        for entry in entries:
            scene = _to_scene(entry)
            if _processing_mode(scene["name"]) not in ACCEPTED_PROCESSING_MODES:
                excluded += 1
                continue
            scenes.setdefault(scene["id"], scene)
        if url is None:
            break
    else:
        raise RuntimeError(
            f"CDSE catalogue returned more than {_MAX_PAGES} pages for ROI "
            f"{roi.get('id')!r} between {date_start} and {date_end}; "
            "narrow the date range."
        )

    LOGGER.info(
        "ROI %s: %d scenes found between %s and %s (%d excluded by processing mode)",
        roi.get("id"),
        len(scenes),
        date_start,
        date_end,
        excluded,
    )
    return sorted(scenes.values(), key=lambda scene: (scene["date"], scene["name"]))


def build_product_filter(roi: dict, date_start: str, date_end: str) -> str:
    """Build the OData ``$filter`` expression for one ROI and date window.

    Public because ``scripts/verify_live_cdse.py`` re-checks the live catalogue
    with the exact expression the pipeline uses, rather than a paraphrase of it.

    Args:
        roi: The ``roi`` data contract; only the bounding-box keys are read.
        date_start: Inclusive UTC start date, ``"YYYY-MM-DD"``.
        date_end: Inclusive UTC end date, ``"YYYY-MM-DD"``.

    Returns:
        An OData filter selecting Sentinel-5P L2 NO2 products whose footprint
        intersects the ROI box within the window. Processing-mode filtering is
        deliberately not expressed here — it happens client-side on the product
        name, which cannot fail open (ADR-15, ADR-16).
    """
    polygon = _bbox_polygon(roi)
    return (
        f"Collection/Name eq '{CDSE_COLLECTION}' "
        f"and contains(Name,'{S5P_NO2_PRODUCT_TYPE}') "
        f"and OData.CSC.Intersects(area=geography'SRID=4326;{polygon}') "
        f"and ContentDate/Start gt {date_start}T00:00:00.000Z "
        # date_end is inclusive, so the window runs to the end of that day.
        f"and ContentDate/Start lt {date_end}T23:59:59.999Z"
    )


def download_scene(
    scene: dict, dest_dir: Path, token: str, *, rate_limit_per_hour: int
) -> Path:
    """Download one scene's ``.nc`` file, idempotently and atomically.

    Returns immediately if the file is already present, which is what makes
    acquisition resumable across Colab session resets (ADR-07). The body is
    streamed to a ``.part`` sibling and promoted with :func:`os.replace`, so an
    interrupted download never leaves a truncated file at the canonical path
    where the resume check would skip it forever (ADR-15).

    Args:
        scene: The ``scene`` data contract from ``docs/configuration.md``.
        dest_dir: Destination directory, created if absent. Normally
            ``data/raw/``.
        token: CDSE bearer token.
        rate_limit_per_hour: ``cdse_rate_limit_per_hour`` from
            ``config/model_params.yaml``, passed explicitly by the caller
            (ADR-14). Sets the floor on retry backoff.

    Returns:
        Path to the saved file.

    Raises:
        ValueError: If ``scene`` is missing a required key or
            ``rate_limit_per_hour`` is not positive.
        TokenExpiredError: On HTTP 401/403 — re-authenticate and re-run.
        RuntimeError: On a non-retryable status, a body that disagrees with the
            server's ``Content-Length``, or exhausted retries.
    """
    _validate_scene(scene)
    min_interval = _min_request_interval_seconds(rate_limit_per_hour)

    dest = scene_path(scene, dest_dir)
    if dest.exists() and dest.stat().st_size > 0:
        LOGGER.debug("Skipping %s: already downloaded", dest.name)
        return dest

    dest_dir.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".part")

    last_error = ""
    for attempt in range(1, _MAX_DOWNLOAD_ATTEMPTS + 1):
        try:
            _stream_to_file(scene["download_url"], token, partial)
        except TokenExpiredError:
            partial.unlink(missing_ok=True)
            raise
        except _RetryableDownloadError as exc:
            partial.unlink(missing_ok=True)
            last_error = str(exc)
            if attempt == _MAX_DOWNLOAD_ATTEMPTS:
                break
            delay = _backoff_seconds(attempt, exc.retry_after, min_interval)
            LOGGER.warning(
                "%s: %s — retrying in %.0fs (attempt %d/%d)",
                scene["name"],
                exc,
                delay,
                attempt,
                _MAX_DOWNLOAD_ATTEMPTS,
            )
            time.sleep(delay)
        except RuntimeError:
            partial.unlink(missing_ok=True)
            raise
        else:
            os.replace(partial, dest)
            LOGGER.info("Downloaded %s (%d bytes)", dest.name, dest.stat().st_size)
            return dest

    raise RuntimeError(
        f"Giving up on {scene['name']} after {_MAX_DOWNLOAD_ATTEMPTS} attempts. "
        f"Last error: {last_error}"
    )


def bulk_download(
    scenes: list[dict],
    dest_dir: Path,
    token: str,
    *,
    rate_limit_per_hour: int,
    token_provider: Callable[[], str] | None = None,
) -> list[Path]:
    """Download every scene, logging progress and surviving individual failures.

    A single unavailable product must not end a run that takes ~20 hours, so
    per-scene failures are logged and skipped; a re-run retries them for free
    because completed scenes are skipped.

    A CDSE token lives ~10 minutes, which at the configured pacing covers only
    ~17 scenes — measured, not estimated: the staged pilot aborted at scene 20
    of 81 (ADR-27). Supply ``token_provider`` for an unattended run and expiry
    is handled in place; omit it and expiry stays fatal exactly as ADR-15
    specified.

    Args:
        scenes: Scene dicts, typically from :func:`query_scenes`.
        dest_dir: Destination directory, normally ``data/raw/``.
        token: CDSE bearer token to start with.
        rate_limit_per_hour: ``cdse_rate_limit_per_hour`` from
            ``config/model_params.yaml``. Paces the gap between successive
            downloads so the run stays inside CDSE's free-tier quota.
        token_provider: Optional callable returning a fresh bearer token. On a
            401 the current scene is retried with a new token, up to
            ``_MAX_REAUTHENTICATIONS`` consecutive times. ``acquisition.py``
            holds no credentials: the caller closes over
            :func:`src.auth.get_cdse_token`, keeping auth in ``auth.py``
            (ADR-27 resolving ADR-15's objection).

    Returns:
        Paths saved successfully, in input order. A length below ``len(scenes)``
        means some scenes failed — the summary log names how many.

    Raises:
        ValueError: If ``rate_limit_per_hour`` is not positive.
        TokenExpiredError: If the token is rejected and no ``token_provider``
            was given, or if re-authentication keeps producing rejected tokens
            — that is a credential problem, not an expiry, and must surface.
    """
    min_interval = _min_request_interval_seconds(rate_limit_per_hour)

    saved: list[Path] = []
    skipped = 0
    failed = 0
    reauthentications = 0
    total = len(scenes)

    for index, scene in enumerate(scenes, start=1):
        name = scene.get("name", "<unnamed>")
        already_present = _is_already_downloaded(scene, dest_dir)
        LOGGER.info("[%d/%d] %s", index, total, name)
        try:
            token, reauthentications = _download_with_reauth(
                scene,
                dest_dir,
                token,
                rate_limit_per_hour=rate_limit_per_hour,
                token_provider=token_provider,
                reauthentications=reauthentications,
                saved=saved,
                index=index,
                total=total,
            )
        except TokenExpiredError:
            LOGGER.error(
                "Token rejected at scene %d/%d; aborting. Re-authenticate and "
                "re-run — the %d completed scenes will be skipped.",
                index,
                total,
                len(saved),
            )
            raise
        except (RuntimeError, ValueError) as exc:
            failed += 1
            LOGGER.error("[%d/%d] %s failed: %s", index, total, name, exc)
            continue

        if already_present:
            skipped += 1
        elif index < total:
            # Pace only real network fetches; skipped files cost CDSE nothing.
            time.sleep(min_interval)

    LOGGER.info(
        "Bulk download complete: %d downloaded, %d already present, %d failed",
        len(saved) - skipped,
        skipped,
        failed,
    )
    return saved


def _download_with_reauth(
    scene: dict,
    dest_dir: Path,
    token: str,
    *,
    rate_limit_per_hour: int,
    token_provider: Callable[[], str] | None,
    reauthentications: int,
    saved: list[Path],
    index: int,
    total: int,
) -> tuple[str, int]:
    """Download one scene, re-authenticating in place if the token has expired.

    Retrying here rather than inside :func:`download_scene` keeps that function
    a pure single-scene unit with no auth awareness: the expiry is a run-level
    concern, since it is the loop that outlives the token (ADR-27).

    Args:
        saved: The caller's results list, appended to on success so a scene is
            recorded exactly once regardless of how many attempts it took.
        reauthentications: Consecutive re-auths so far; reset on success.

    Returns:
        The token now in use (possibly refreshed) and the updated consecutive
        re-authentication count.

    Raises:
        TokenExpiredError: If no provider was given, or the allowance is spent.
    """
    while True:
        try:
            saved.append(
                download_scene(
                    scene, dest_dir, token, rate_limit_per_hour=rate_limit_per_hour
                )
            )
        except TokenExpiredError:
            if token_provider is None:
                raise
            if reauthentications >= _MAX_REAUTHENTICATIONS:
                LOGGER.error(
                    "Token rejected %d times in a row at scene %d/%d; this is a "
                    "credential problem, not an expiry.",
                    reauthentications,
                    index,
                    total,
                )
                raise
            reauthentications += 1
            LOGGER.warning(
                "Token expired at scene %d/%d; re-authenticating (%d/%d) and "
                "retrying (ADR-27)",
                index,
                total,
                reauthentications,
                _MAX_REAUTHENTICATIONS,
            )
            token = _refresh_token(token_provider)
            continue
        # A success means the new token works, so the allowance resets.
        return token, 0


def _refresh_token(token_provider: Callable[[], str]) -> str:
    """Call ``token_provider``, retrying a transient failure with backoff.

    ``auth.get_cdse_token`` labels some of its own ``RuntimeError``s
    "transient, retryable" (a network blip fetching a fresh token, as opposed
    to CDSE rejecting the credentials outright) but nothing previously
    retried them: one hiccup mid-refresh was enough to abandon the whole
    scene rather than just the token fetch. Observed live 2026-08-22/23
    during an overnight local network outage (DNS resolution failures
    alongside broken pipes) — scene 50/200 of batch 2 was lost this way,
    stuck exhausting all three of ``_MAX_REAUTHENTICATIONS``' allowance one
    network blip at a time instead of retrying the failed refresh itself.
    A genuinely bad credential fails identically on every attempt, so
    retrying costs it nothing beyond a few extra seconds before the same
    error surfaces.
    """
    last_error = ""
    for attempt in range(1, _MAX_TOKEN_REFRESH_ATTEMPTS + 1):
        try:
            return token_provider()
        except RuntimeError as exc:
            last_error = str(exc)
            if attempt == _MAX_TOKEN_REFRESH_ATTEMPTS:
                raise
            delay = _backoff_seconds(attempt, None, _BACKOFF_BASE_SECONDS)
            LOGGER.warning(
                "Token refresh failed: %s — retrying in %.0fs (attempt %d/%d)",
                last_error,
                delay,
                attempt,
                _MAX_TOKEN_REFRESH_ATTEMPTS,
            )
            time.sleep(delay)
    raise RuntimeError(last_error)  # pragma: no cover - loop always returns or raises


def scene_path(scene: dict, dest_dir: Path) -> Path:
    """Return the canonical local path for a scene.

    Shared by the download and the resume check so the two can never disagree
    about where a scene lives.

    Args:
        scene: The ``scene`` data contract from ``docs/configuration.md``.
        dest_dir: Destination directory, normally ``data/raw/``.

    Returns:
        ``dest_dir`` joined with the product name. CDSE's ``Name`` already ends
        in ``.nc`` (confirmed live, ADR-16), and the payload is a raw NetCDF-4
        file rather than an archive, so the path is directly openable by
        ``raster.open_nc``. The extension branch below is defensive only.
    """
    name = scene["name"]
    return dest_dir / (name if name.endswith(".nc") else f"{name}.nc")


def _is_inside(target: Path, dest_dir: Path) -> bool:
    """Report whether ``target`` resolves to a location strictly under ``dest_dir``.

    :func:`scene_path` joins a caller-supplied ``name`` onto ``dest_dir``, and a
    name of ``../victim.nc`` — or an absolute path — resolves outside it. The
    deleters below run unattended for ~46 hours, so a malformed or hostile
    manifest entry is the one input in this module that can reach files the
    project never wrote. Containment is therefore checked where the ``unlink``
    happens rather than trusted from the manifest.

    Both sides are resolved, so a symlink planted inside ``dest_dir`` that
    points outside it is refused too.

    Returns:
        ``True`` only if the resolved target lies strictly within the resolved
        ``dest_dir``. Any resolution failure returns ``False``, which is the
        fail-safe direction: every caller responds to ``False`` by keeping the
        file.
    """
    try:
        resolved, root = target.resolve(), dest_dir.resolve()
    except OSError:
        return False
    return resolved != root and resolved.is_relative_to(root)


class _RetryableDownloadError(RuntimeError):
    """A transient download failure worth another attempt.

    Internal to this module: it never escapes ``download_scene``, which either
    retries it or converts exhausted retries into a plain ``RuntimeError``.
    """

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def _bbox_polygon(roi: dict) -> str:
    """Render an ROI bounding box as a closed WKT polygon ring.

    OData spatial filtering takes a polygon, not a bounding box; the ring must
    repeat its first vertex to close.
    """
    min_lon, min_lat = roi["min_lon"], roi["min_lat"]
    max_lon, max_lat = roi["max_lon"], roi["max_lat"]
    corners = (
        (min_lon, min_lat),
        (max_lon, min_lat),
        (max_lon, max_lat),
        (min_lon, max_lat),
        (min_lon, min_lat),
    )
    return "POLYGON((" + ",".join(f"{lon} {lat}" for lon, lat in corners) + "))"


def _processing_mode(name: str) -> str:
    """Extract the processing-mode field from a Sentinel-5P product name.

    Names are underscore-delimited with the mode in the second position, e.g.
    ``S5P_OFFL_L2__NO2____...`` or ``S5P_RPRO_L2__NO2____...``.

    Returns:
        The mode marker, or an empty string if the name does not parse — which
        excludes the product, since an unrecognised name is not a mode we have
        agreed to accept.
    """
    parts = name.split("_")
    return parts[1] if len(parts) > 1 else ""


def _fetch_catalogue_page(
    *, url: str | None, params: dict[str, Any] | None, token: str
) -> tuple[list[dict], str | None]:
    """Fetch one page of OData catalogue results.

    Args:
        url: The page URL. The first call passes the catalogue root with
            ``params``; subsequent calls pass the ``@odata.nextLink`` returned
            by the previous page, which already carries the query.
        params: Query parameters for the first page only; None thereafter.
        token: CDSE bearer token.

    Returns:
        The page's product entries, and the next page's URL (None when the
        result set is exhausted).

    Raises:
        TokenExpiredError: On HTTP 401/403.
        RuntimeError: On a transport failure, a non-200 status, or a body
            without the documented ``value`` list.
    """
    if url is None:
        raise RuntimeError("Catalogue page URL is missing.")

    response = None
    last_error = ""
    for attempt in range(1, _MAX_QUERY_ATTEMPTS + 1):
        try:
            response = requests.get(
                url,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
                timeout=_QUERY_TIMEOUT_SECONDS,
            )
            break
        except requests.RequestException as exc:
            last_error = str(exc)
            if attempt == _MAX_QUERY_ATTEMPTS:
                raise RuntimeError(
                    f"CDSE catalogue query failed after {_MAX_QUERY_ATTEMPTS} "
                    f"attempts: {last_error}"
                ) from exc
            delay = _backoff_seconds(attempt, None, _BACKOFF_BASE_SECONDS)
            LOGGER.warning(
                "Catalogue page request failed: %s — retrying in %.0fs "
                "(attempt %d/%d)",
                last_error,
                delay,
                attempt,
                _MAX_QUERY_ATTEMPTS,
            )
            time.sleep(delay)
    assert response is not None  # loop only exits via break or raise above

    if response.status_code in _UNAUTHORIZED_STATUS_CODES:
        raise TokenExpiredError(
            f"CDSE rejected the bearer token (HTTP {response.status_code}). "
            "Re-authenticate with auth.get_cdse_token."
        )
    if response.status_code != 200:
        raise RuntimeError(
            f"CDSE catalogue query returned HTTP {response.status_code}."
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("CDSE catalogue returned a non-JSON body.") from exc

    entries = payload.get("value") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise RuntimeError(
            "CDSE catalogue response has no 'value' list; the catalogue "
            "contract may have changed."
        )

    next_link = payload.get("@odata.nextLink")
    return entries, next_link if isinstance(next_link, str) and next_link else None


MANIFEST_COLUMNS = (
    "scene_id",
    "name",
    "date",
    "content_length",
    "processed_at",
)

DEFAULT_MANIFEST_PATH = PROJECT_ROOT / "data" / "processed" / "acquired_scenes.parquet"


def load_manifest(path: Path | None = None) -> pd.DataFrame:
    """Read the acquired-scene manifest, or an empty frame if none exists.

    ADR-15 originally defined idempotent resume as "already-present files are
    skipped". Under ADR-36 a scene's ``.nc`` is deleted once it has been
    reduced to partials, so file presence no longer means "not yet acquired" —
    it means "acquired very recently". This manifest is the replacement source
    of truth, and without it a resumed run would re-download the entire corpus.

    Args:
        path: Manifest location, defaulting to
            ``data/processed/acquired_scenes.parquet``.

    Returns:
        A frame with :data:`MANIFEST_COLUMNS`; empty when the file is absent,
        which is the correct state before the first batch.
    """
    resolved = DEFAULT_MANIFEST_PATH if path is None else path
    if not resolved.exists():
        return pd.DataFrame(
            {name: pd.Series(dtype="object") for name in MANIFEST_COLUMNS}
        )
    return pd.read_parquet(resolved)


def select_downloaded(
    batch: list[dict], saved: list[Path], dest_dir: Path
) -> list[dict]:
    """Return the batch members whose file actually landed on disk.

    Exists so that step 5 of ADR-36's ordering records what was *downloaded*
    rather than what was *attempted*. :func:`bulk_download` survives per-scene
    failures and returns only its successes, so a scene whose transfer failed
    is absent from ``saved`` while still present in ``batch``. Handing the whole
    batch to :func:`record_acquired` marks that scene acquired, and
    :func:`unacquired` keys on the manifest and never on file presence — so no
    later run would ever retry it. The scene becomes permanently invisible: an
    observation lost, silently, with no file left behind to notice it by.

    Passing only the successes costs at worst a redundant re-download of a few
    minutes. That is the same asymmetry that puts ``append_partials`` before
    ``record_acquired`` in ADR-36, and it resolves the same way — prefer
    redundant work to lost data.

    Matching goes through :func:`scene_path`, the helper the download itself
    writes through, so a ``name`` carrying no ``.nc`` extension resolves to the
    same file here as it did for the writer.

    Args:
        batch: The scenes handed to :func:`bulk_download`, in batch order.
        saved: The paths :func:`bulk_download` returned.
        dest_dir: The directory the scenes were downloaded into, normally
            ``data/raw/``.

    Returns:
        The subset of ``batch`` present in ``saved``, in ``batch`` order.
        Scenes left out stay unrecorded and so remain visible to
        :func:`unacquired` for a later run to retry.
    """
    downloaded = {path.resolve() for path in saved}
    return [
        scene for scene in batch if scene_path(scene, dest_dir).resolve() in downloaded
    ]


def record_acquired(scenes: list[dict], path: Path | None = None) -> Path:
    """Append scenes to the manifest, atomically.

    Step 5 of ADR-36's per-batch ordering. It must complete **before** the
    batch's ``.nc`` files are deleted: a crash between the two costs one batch
    of re-download, whereas deleting first and crashing would lose the record
    that the scenes were ever fetched.

    Args:
        scenes: Scene dicts just reduced to partials.
        path: Manifest location, defaulting to the canonical path.

    Returns:
        The path written.
    """
    now = pd.Timestamp(datetime.now(timezone.utc)).tz_localize(None)
    incoming = pd.DataFrame(
        [
            {
                "scene_id": scene["id"],
                "name": scene["name"],
                "date": pd.Timestamp(scene["date"]),
                "content_length": int(scene.get("content_length", 0)),
                "processed_at": now,
            }
            for scene in scenes
        ],
        columns=list(MANIFEST_COLUMNS),
    )

    resolved = DEFAULT_MANIFEST_PATH if path is None else path
    existing = load_manifest(resolved)
    combined = (
        incoming
        if existing.empty
        else pd.concat([existing, incoming], ignore_index=True)
    )
    combined = combined.drop_duplicates(subset=["scene_id"], keep="first")
    write_parquet_atomic(combined, resolved)
    LOGGER.info("Manifest: +%d scenes, %d total recorded", len(incoming), len(combined))
    return resolved


def unacquired(scenes: list[dict], manifest: pd.DataFrame) -> list[dict]:
    """Return the scenes not yet recorded in the manifest, in input order.

    Keyed on ``scene_id``, never on file presence — that is the whole point of
    the manifest (ADR-15 as amended by ADR-36).

    Args:
        scenes: Candidate scenes, typically from :func:`query_scenes`.
        manifest: Output of :func:`load_manifest`.

    Returns:
        The subset still to be downloaded and reduced.
    """
    done = set() if manifest.empty else set(manifest["scene_id"].astype(str))
    return [scene for scene in scenes if scene["id"] not in done]


def plan_batches(scenes: list[dict], batch_size: int) -> list[list[dict]]:
    """Split scenes into fixed-size batches, preserving order.

    Args:
        scenes: Scenes to process, typically the output of :func:`unacquired`.
        batch_size: ``acquisition_batch_scenes`` from config. Required, no
            default (ADR-14).

    Returns:
        A list of batches; the last may be shorter.

    Raises:
        ValueError: If ``batch_size`` is not a positive integer.
    """
    if isinstance(batch_size, bool) or not isinstance(batch_size, int):
        raise ValueError(f"batch_size must be an integer, got {batch_size!r}")
    if batch_size <= 0:
        raise ValueError(f"batch_size must be positive, got {batch_size!r}")
    return [scenes[i : i + batch_size] for i in range(0, len(scenes), batch_size)]


def batch_bytes(scenes: list[dict]) -> int:
    """Sum a batch's exact catalogue sizes.

    Uses each scene's ``content_length`` from the catalogue rather than a mean
    scene size: exact per-product figures are already available, and the
    free-space guard is only as trustworthy as the number it compares against.
    """
    return int(sum(int(scene.get("content_length", 0)) for scene in scenes))


def require_free_space(scenes: list[dict], dest_dir: Path, *, margin_bytes: int) -> int:
    """Assert the volume can hold this batch plus a margin, or refuse to start.

    The corpus is ~2.45 TiB against far less free space, so filling the volume
    is the expected failure mode rather than a remote one, and a disk-full
    error part-way through a 45-hour run is both destructive and hard to
    unpick (ADR-36).

    Args:
        scenes: The batch about to be downloaded.
        dest_dir: Directory the scenes land in; its filesystem is measured.
        margin_bytes: Headroom to keep free beyond the batch itself, from
            ``acquisition_free_space_margin_gib`` in config. Required and
            keyword-only, no default (ADR-14).

    Returns:
        Free bytes remaining on the volume.

    Raises:
        ValueError: If ``margin_bytes`` is negative.
        OSError: If the batch plus the margin would not fit, naming all three
            figures.
    """
    if isinstance(margin_bytes, bool) or not isinstance(margin_bytes, int):
        raise ValueError(f"margin_bytes must be an integer, got {margin_bytes!r}")
    if margin_bytes < 0:
        raise ValueError(f"margin_bytes must not be negative, got {margin_bytes!r}")

    dest_dir.mkdir(parents=True, exist_ok=True)
    free = int(shutil.disk_usage(dest_dir).free)
    needed = batch_bytes(scenes) + margin_bytes
    if free < needed:
        gib = 1024**3
        raise OSError(
            f"Refusing to start a batch that will not fit: {len(scenes)} scenes "
            f"need {batch_bytes(scenes)/gib:.1f} GiB plus a "
            f"{margin_bytes/gib:.1f} GiB margin = {needed/gib:.1f} GiB, but only "
            f"{free/gib:.1f} GiB is free on {dest_dir}. Free space or reduce "
            "acquisition_batch_scenes."
        )
    return free


def sweep_orphaned_scenes(dest_dir: Path, manifest: pd.DataFrame) -> int:
    """Delete ``.nc`` files whose scenes the manifest already records (ADR-39).

    Runs at the **start** of each batch, before the free-space check — the
    sweep is often what makes that check pass. ADR-36's per-batch deletion only
    ever covers the batch it just processed, so a batch that crashes after
    downloading leaves its files behind and a resumed run downloads into the
    same directory without clearing them. At ~117 GiB per batch those orphans
    accumulate into exactly the headroom ADR-36 exists to enforce.

    **The predicate is manifest membership, and nothing else.** A scene in the
    manifest has been downloaded, reduced to partials, and recorded, so its
    bytes are provably redundant — nothing downstream reads the ``.nc`` again.
    A scene absent from the manifest is either the batch about to be processed
    or work still owed, and is left untouched. Membership is checked by the
    manifest's ``name`` column, which is the on-disk filename and is one-to-one
    with ``scene_id`` within the manifest.

    Sweeping everything outside the current batch was rejected: it would delete
    scenes downloaded but not yet reduced, converting a recoverable
    re-download into a silent lost observation (ADR-39).

    A ``name`` that resolves outside ``dest_dir`` — ``../victim.nc``, or an
    absolute path — is logged at WARNING and skipped. It is never deleted and
    never raised: see :func:`_is_inside`.

    Args:
        dest_dir: The working directory holding downloaded scenes. An absent
            directory is a no-op — there is none before the first batch.
        manifest: Output of :func:`load_manifest`. An empty manifest sweeps
            nothing, which is the correct behaviour on a first run.

    Returns:
        Bytes reclaimed. Zero when there is nothing to sweep, which is the
        normal steady state; the count is non-zero only after a crash.
    """
    if manifest.empty or not dest_dir.is_dir():
        return 0

    freed = 0
    removed: list[str] = []
    for name in manifest["name"].astype(str):
        # Resolved through the writer's own helper: a deleter that builds the
        # path differently would look in a place nothing was ever written.
        target = scene_path({"name": name}, dest_dir)
        if not _is_inside(target, dest_dir):
            # A manifest name of ``../victim.nc`` or an absolute path escapes
            # the working directory. Skipped rather than deleted, and skipped
            # rather than raised: the sweep runs unattended, so refusing one
            # entry costs a redundant file, while obeying it or aborting the
            # run costs something nobody chose.
            LOGGER.warning(
                "Refusing to sweep %r: it resolves outside %s", name, dest_dir
            )
            continue
        if not target.exists():
            continue
        size = target.stat().st_size
        target.unlink()
        freed += size
        removed.append(target.name)
        # Named individually and at INFO: over a 46-hour unattended run this
        # log is the only record that the sweep ran, and a sweep whose
        # deletions cannot be audited afterwards is one nobody should trust.
        # It names ``target.name`` and not the manifest's ``name``: after the
        # extension normalisation the two can differ, and an audit trail that
        # names a file other than the one unlinked is worse than none.
        LOGGER.info("Swept orphaned scene %s (%.1f MB)", target.name, size / 1e6)

    if removed:
        LOGGER.info(
            "Orphan sweep reclaimed %.1f GiB across %d already-processed "
            "scene file(s) in %s",
            freed / 1024**3,
            len(removed),
            dest_dir,
        )
    return freed


def delete_batch_files(scenes: list[dict], dest_dir: Path) -> int:
    """Delete a processed batch's ``.nc`` files and report the bytes freed.

    Step 6 of ADR-36's ordering, and it runs **last**: only after the partials
    and the manifest are both safely on disk. Raw scenes are transient under
    ADR-36, with CDSE as the archive of record — they remain immutable while
    present, which is unchanged.

    Args:
        scenes: The batch just reduced and recorded.
        dest_dir: Directory holding the ``.nc`` files.

    Returns:
        Bytes reclaimed. A scene whose file is already gone contributes zero
        rather than raising: a resumed run may have deleted it already. A scene
        whose name resolves outside ``dest_dir`` is refused exactly as in
        :func:`sweep_orphaned_scenes` — logged at WARNING and skipped.
    """
    freed = 0
    for scene in scenes:
        # Same helper the download writes through, so writer and deleter agree
        # about a scene's location by construction rather than by coincidence.
        target = scene_path(scene, dest_dir)
        if not _is_inside(target, dest_dir):
            # As in the sweep: a name that escapes ``dest_dir`` is skipped and
            # logged, never unlinked and never raised.
            LOGGER.warning(
                "Refusing to delete %r: it resolves outside %s",
                scene.get("name"),
                dest_dir,
            )
            continue
        if target.exists():
            freed += target.stat().st_size
            target.unlink()
    LOGGER.info(
        "Deleted %d scene file(s), reclaiming %.1f GiB", len(scenes), freed / 1024**3
    )
    return freed


SUMMARY_KEYS = (
    "batches_planned",
    "batches_processed",
    "batches_aborted_no_space",
    "scenes_requested",
    "scenes_already_acquired",
    "scenes_downloaded",
    "scenes_deferred",
    "partial_rows_appended",
    "bytes_swept",
    "bytes_freed",
)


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
    """Acquire ``scenes`` in bounded batches, deleting each once it is reduced.

    The whole of ADR-36's per-batch cycle, lifted out of
    ``notebooks/01_data_acquisition.ipynb`` so it is testable and so the
    ordering below is asserted somewhere rather than living in a notebook cell.
    Resume is keyed on the manifest, never on file presence: a processed
    scene's ``.nc`` has already been deleted (ADR-15 as amended by ADR-36).

    **The per-batch order is the crash-safety contract and must not change:**

    1. :func:`sweep_orphaned_scenes` — reclaim what a crashed batch left behind
       (ADR-39). First, because it is often what makes step 2 pass.
    2. :func:`require_free_space` — refuse a batch that would not fit.
    3. :func:`bulk_download` — fetch, re-authenticating in place (ADR-27).
    4. :func:`select_downloaded` — the subset that actually landed.
    5. :func:`src.raster.build_scene_partials` →
       :func:`src.raster.append_partials` — reduce to additive partials.
    6. :func:`record_acquired` — mark those scenes acquired.
    7. :func:`delete_batch_files` — only now reclaim the disk.

    Steps 5 → 6 → 7 carry the guarantee: a crash before 5 costs one batch of
    re-download, a crash between 5 and 6 re-processes the batch without
    double-counting it (the partials append is idempotent on ``scene_name``),
    and a crash between 6 and 7 leaves files the next batch's sweep reclaims.

    Every threshold arrives as an argument — this function opens no YAML
    (ADR-14) — and nothing here holds credentials: the caller closes over
    :func:`src.auth.get_cdse_token` (ADR-27).

    Progress is logged rather than printed. Over a ~46-hour unattended run the
    log is the only observability there is.

    Args:
        scenes: Every candidate scene, typically the deduplicated union of
            :func:`query_scenes` across ROIs. Ones already in the manifest are
            filtered out here by :func:`unacquired`.
        dest_dir: Working directory for ``.nc`` files, normally ``data/raw/``.
        token_provider: Callable returning a fresh CDSE bearer token. Called
            once to start the run and again by :func:`bulk_download` whenever
            the token expires mid-batch.
        manifest_path: ``data/processed/acquired_scenes.parquet``.
        partials_path: ``data/processed/no2_partials.parquet``.
        rois: Mapping of ``roi_id`` to :class:`src.config.ROI`, as
            :func:`src.raster.build_scene_partials` takes it.
        batch_scenes: ``acquisition_batch_scenes`` from config.
        free_space_margin_gib: ``acquisition_free_space_margin_gib`` from
            config, in GiB. Converted to bytes here.
        rate_limit_per_hour: ``cdse_rate_limit_per_hour`` from config.

    Returns:
        A summary with the keys in :data:`SUMMARY_KEYS`:

        * ``batches_planned`` — batches the run set out to do.
        * ``batches_processed`` — batches that completed all seven steps.
        * ``batches_aborted_no_space`` — batches the free-space guard refused.
          **Always 0 in any summary this function returns**, because
          :func:`require_free_space` raises ``OSError`` and that exception
          propagates out of here unchanged, exactly as it did from the notebook
          cell this replaces: a batch that will not fit ends the run rather
          than being skipped. The key is present so the summary's shape is
          fixed, and so it has somewhere to go if that policy is ever revisited.
        * ``scenes_requested`` — ``len(scenes)``.
        * ``scenes_already_acquired`` — of those, how many the manifest already
          held, and so were never downloaded again.
        * ``scenes_downloaded`` — scene files present after
          :func:`bulk_download`, summed over batches. Includes any that were
          already on disk within a batch.
        * ``scenes_deferred`` — requested but not downloaded, summed over
          batches. These stay out of the manifest, so a later run retries them.
        * ``partial_rows_appended`` — partial rows handed to
          :func:`src.raster.append_partials`, summed over batches. Before
          de-duplication, so a re-processed batch counts its rows again.
        * ``bytes_swept`` — reclaimed by step 1, summed. Non-zero only after a
          crash.
        * ``bytes_freed`` — reclaimed by step 7, summed.

    Raises:
        OSError: If a batch plus the margin would not fit on the volume. Ends
            the run; see ``batches_aborted_no_space`` above.
        TokenExpiredError: If re-authentication keeps producing rejected
            tokens — a credential problem, not an expiry (ADR-27).
        ValueError: If ``batch_scenes`` or ``rate_limit_per_hour`` is not a
            positive integer, or ``free_space_margin_gib`` is negative.
    """
    # Validated eagerly, before anything else: require_free_space and
    # bulk_download only run inside the per-batch loop, which never executes
    # on a fully-resumed or empty scene list. Without this, a negative margin
    # or rate limit would pass silently whenever nothing is pending — quietly
    # contradicting the ValueError this function documents.
    if isinstance(free_space_margin_gib, bool) or not isinstance(
        free_space_margin_gib, int
    ):
        raise ValueError(
            f"free_space_margin_gib must be an integer, got "
            f"{free_space_margin_gib!r}"
        )
    if free_space_margin_gib < 0:
        raise ValueError(
            f"free_space_margin_gib must not be negative, got "
            f"{free_space_margin_gib!r}"
        )
    if isinstance(rate_limit_per_hour, bool) or not isinstance(
        rate_limit_per_hour, int
    ):
        raise ValueError(
            f"rate_limit_per_hour must be an integer, got {rate_limit_per_hour!r}"
        )
    if rate_limit_per_hour <= 0:
        raise ValueError(
            f"rate_limit_per_hour must be positive, got {rate_limit_per_hour!r}"
        )

    margin_bytes = free_space_margin_gib * _GIB

    # Resume from the manifest, not from file presence: a processed scene's
    # .nc is already gone (ADR-36).
    manifest = load_manifest(manifest_path)
    pending = unacquired(scenes, manifest)
    batches = plan_batches(pending, batch_scenes)

    LOGGER.info("%d scenes already acquired", len(manifest))
    LOGGER.info(
        "%d remaining -> %d batches of up to %d",
        len(pending),
        len(batches),
        batch_scenes,
    )

    summary = {key: 0 for key in SUMMARY_KEYS}
    summary["batches_planned"] = len(batches)
    summary["scenes_requested"] = len(scenes)
    summary["scenes_already_acquired"] = len(scenes) - len(pending)

    # Reclaim anything a crashed batch left behind, UNCONDITIONALLY, before
    # checking whether any batch is even pending. A crash between recording
    # the manifest and deleting the FINAL batch's files leaves pending == []
    # on resume, so the per-batch sweep below would never run again for
    # those files — orphaning up to one batch (~117 GiB) permanently. This
    # sweep runs regardless of len(batches), which is what closes that gap.
    summary["bytes_swept"] += sweep_orphaned_scenes(
        dest_dir, load_manifest(manifest_path)
    )

    # One token to start with; bulk_download refreshes it from token_provider
    # when it expires mid-batch (ADR-27). Not fetched at all when nothing is
    # pending, so a fully-resumed run authenticates nothing.
    token = token_provider() if batches else ""

    for index, batch in enumerate(batches, start=1):
        # 1. Reclaim anything the PREVIOUS batch in this same run left behind
        #    (ADR-39). Normally 0 — the pre-loop sweep above already caught a
        #    crash from an earlier invocation; this one covers a crash within
        #    the current run between one batch's delete and the next batch's
        #    start, which nothing else in this function would catch.
        reclaimed = sweep_orphaned_scenes(dest_dir, load_manifest(manifest_path))
        summary["bytes_swept"] += reclaimed

        # 2. Refuse to start a batch that would not fit. The OSError is
        #    deliberately not caught: it ends the run.
        free = require_free_space(batch, dest_dir, margin_bytes=margin_bytes)
        LOGGER.info(
            "[batch %d/%d] %d scenes, %.1f GiB needed, %.1f GiB free%s",
            index,
            len(batches),
            len(batch),
            batch_bytes(batch) / _GIB,
            free / _GIB,
            f", {reclaimed / _GIB:.1f} GiB swept" if reclaimed else "",
        )

        # 3. Download (token_provider re-authenticates in place, ADR-27).
        saved = bulk_download(
            batch,
            dest_dir,
            token,
            rate_limit_per_hour=rate_limit_per_hour,
            token_provider=token_provider,
        )

        # 4. What actually landed — see select_downloaded for why recording the
        #    whole batch would lose an observation for good. It resolves paths
        #    on the real filesystem (Path.resolve() follows symlinks), so it
        #    is not pure in the strict sense, but nothing between here and
        #    step 5 mutates .nc filesystem state, so its position relative to
        #    step 5 is unobservable in this loop; it sits here to match the
        #    order the contract is written in.
        acquired = select_downloaded(batch, saved, dest_dir)

        # 5. Reduce to additive partials and append them, before anything is
        #    lost. Everything after this point is recoverable; nothing before
        #    it is.
        partials = build_scene_partials(saved, rois)
        append_partials(partials, partials_path)

        # 6. Record the manifest, still before deleting.
        record_acquired(acquired, manifest_path)
        deferred = len(batch) - len(acquired)
        if deferred:
            LOGGER.warning(
                "[batch %d/%d] %d scene(s) failed to download and stay "
                "unacquired for a later run to retry",
                index,
                len(batches),
                deferred,
            )

        # 7. Only now reclaim the disk.
        freed = delete_batch_files(batch, dest_dir)

        summary["batches_processed"] += 1
        summary["scenes_downloaded"] += len(saved)
        summary["scenes_deferred"] += deferred
        summary["partial_rows_appended"] += len(partials)
        summary["bytes_freed"] += freed
        LOGGER.info(
            "[batch %d/%d] downloaded %d/%d, %d partial rows appended, "
            "%.1f GiB freed, %d scenes processed this session, %.1f GiB free",
            index,
            len(batches),
            len(saved),
            len(batch),
            len(partials),
            freed / _GIB,
            summary["scenes_downloaded"],
            require_free_space([], dest_dir, margin_bytes=0) / _GIB,
        )

    LOGGER.info(
        "All batches done. Manifest now holds %d scenes.",
        len(load_manifest(manifest_path)),
    )
    return summary


def _to_scene(entry: dict) -> dict:
    """Convert one OData product entry into the ``scene`` contract.

    Field placement was confirmed live (ADR-16): identity is top-level ``Id`` /
    ``Name``, and sensing start is ``ContentDate.Start``. There is no
    ``properties`` envelope.

    Raises:
        RuntimeError: If the entry lacks an Id, Name, or parseable sensing start
            date. This is loud on purpose: a missing field means the catalogue
            contract changed, and silently dropping products would leave
            unexplained holes in the time series.
    """
    if not isinstance(entry, dict):
        raise RuntimeError(f"CDSE catalogue entry is not an object: {entry!r}")

    product_id = entry.get("Id")
    name = entry.get("Name")
    content_date = entry.get("ContentDate")
    start = content_date.get("Start") if isinstance(content_date, dict) else None

    if not isinstance(product_id, str) or not product_id:
        raise RuntimeError(f"CDSE catalogue entry has no Id: {entry!r}")
    if not isinstance(name, str) or not name:
        raise RuntimeError(f"CDSE product {product_id} has no Name.")
    if not isinstance(start, str) or len(start) < len(_DATE_FORMAT):
        raise RuntimeError(
            f"CDSE product {product_id} has no usable ContentDate.Start."
        )

    date = start[:10]
    _parse_date(date, f"ContentDate.Start of product {product_id}", error=RuntimeError)

    content_length = entry.get("ContentLength")
    if not isinstance(content_length, int) or isinstance(content_length, bool):
        raise RuntimeError(
            f"CDSE product {product_id} has no integer ContentLength. Batched "
            "acquisition sizes each batch from this field before downloading "
            "it (ADR-36); guessing would defeat the free-space guard."
        )

    return {
        "id": product_id,
        "name": name,
        "date": date,
        "download_url": CDSE_DOWNLOAD_URL_TEMPLATE.format(id=product_id),
        # Additive extra, not part of _SCENE_KEYS: download_scene neither needs
        # nor requires it, so scenes built by hand stay valid (ADR-36).
        "content_length": content_length,
    }


def _stream_to_file(url: str, token: str, partial: Path) -> None:
    """Stream one product to ``partial``, verifying the byte count.

    Raises:
        TokenExpiredError: On HTTP 401/403.
        _RetryableDownloadError: On a transport error or a retryable status.
        RuntimeError: On any other non-200 status, or if the bytes written
            disagree with the server's ``Content-Length`` — a truncated body
            must never be promoted to the canonical path (ADR-15).
    """
    expected: int | None = None
    written = 0
    try:
        with requests.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            stream=True,
            timeout=_DOWNLOAD_TIMEOUT_SECONDS,
        ) as response:
            if response.status_code in _UNAUTHORIZED_STATUS_CODES:
                raise TokenExpiredError(
                    f"CDSE rejected the bearer token (HTTP "
                    f"{response.status_code}). Re-authenticate with "
                    "auth.get_cdse_token and re-run; completed scenes are "
                    "skipped on resume."
                )
            if response.status_code in _RETRYABLE_STATUS_CODES:
                raise _RetryableDownloadError(
                    f"HTTP {response.status_code}",
                    retry_after=_parse_retry_after(response.headers.get("Retry-After")),
                )
            if response.status_code != 200:
                raise RuntimeError(f"Download failed with HTTP {response.status_code}.")

            expected = _parse_content_length(response.headers.get("Content-Length"))
            with partial.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=_DOWNLOAD_CHUNK_BYTES):
                    if chunk:
                        handle.write(chunk)
                        written += len(chunk)
    except requests.RequestException as exc:
        raise _RetryableDownloadError(f"transport error: {exc}") from exc

    if expected is not None and written != expected:
        raise _RetryableDownloadError(
            f"truncated download: got {written} bytes, expected {expected}"
        )
    if written == 0:
        raise _RetryableDownloadError("server returned an empty body")


def _backoff_seconds(
    attempt: int, retry_after: float | None, min_interval: float
) -> float:
    """Return the delay before the next attempt.

    The server's ``Retry-After`` wins when present — it is the authoritative
    statement of when the quota frees up. Otherwise the delay doubles per
    attempt, floored at the configured inter-request interval and capped so a
    long night's run cannot stall indefinitely.
    """
    if retry_after is not None:
        delay = retry_after
    else:
        delay = _BACKOFF_BASE_SECONDS * (2 ** (attempt - 1))
    return min(max(delay, min_interval), _MAX_BACKOFF_SECONDS)


def _min_request_interval_seconds(rate_limit_per_hour: int) -> float:
    """Convert an hourly request quota into a minimum inter-request gap.

    Raises:
        ValueError: If the quota is not a positive integer. Config validation
            already guarantees this for values loaded through ``config.py``;
            the check catches a caller passing a literal.
    """
    if isinstance(rate_limit_per_hour, bool) or not isinstance(
        rate_limit_per_hour, int
    ):
        raise ValueError(
            f"rate_limit_per_hour must be an integer, got {rate_limit_per_hour!r}"
        )
    if rate_limit_per_hour <= 0:
        raise ValueError(
            f"rate_limit_per_hour must be positive, got {rate_limit_per_hour!r}"
        )
    return _SECONDS_PER_HOUR / rate_limit_per_hour


def _is_already_downloaded(scene: dict, dest_dir: Path) -> bool:
    """Report whether a scene is already on disk, tolerating a malformed scene.

    Used only for logging and pacing; ``download_scene`` performs the
    authoritative check and validates the scene properly.
    """
    if not isinstance(scene.get("name"), str):
        return False
    path = scene_path(scene, dest_dir)
    return path.exists() and path.stat().st_size > 0


def _validate_scene(scene: dict) -> None:
    """Assert a scene carries every key of the ``scene`` data contract.

    Raises:
        ValueError: Naming the missing or empty keys.
    """
    if not isinstance(scene, dict):
        raise ValueError(f"scene must be a dict, got {type(scene).__name__}")
    bad = [
        key
        for key in _SCENE_KEYS
        if not isinstance(scene.get(key), str) or not scene[key]
    ]
    if bad:
        raise ValueError(
            f"scene is missing or has empty required key(s): {', '.join(bad)}"
        )


def _parse_retry_after(value: str | None) -> float | None:
    """Parse a ``Retry-After`` header expressed in seconds.

    The HTTP-date form is deliberately not supported: CDSE sends the delta form,
    and an unparseable value simply falls back to exponential backoff.
    """
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


def _parse_content_length(value: str | None) -> int | None:
    """Parse a ``Content-Length`` header, returning None when absent or invalid.

    A chunked response has no ``Content-Length``; that is not an error, it just
    means the byte-count check cannot run.
    """
    if value is None:
        return None
    try:
        length = int(value)
    except ValueError:
        return None
    return length if length >= 0 else None


def _parse_date(
    value: str, label: str, error: type[Exception] = ValueError
) -> datetime:
    """Parse a ``YYYY-MM-DD`` date string.

    Raises:
        The exception type given by ``error``: ``ValueError`` for caller input,
        ``RuntimeError`` for a value that came back from CDSE.
    """
    if not isinstance(value, str):
        raise error(f"{label} must be a 'YYYY-MM-DD' string, got {value!r}")
    try:
        return datetime.strptime(value, _DATE_FORMAT)
    except ValueError as exc:
        raise error(f"{label} must be a 'YYYY-MM-DD' date, got {value!r}") from exc
