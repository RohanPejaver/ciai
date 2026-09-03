"""Tests for src/acquisition.py. No network calls and no real .nc data: the
CDSE catalogue and download endpoints are stubbed, and time.sleep is
neutralised so backoff paths run instantly.

The stub shapes mirror what the live service actually returns, confirmed
2026-08-07 and recorded in ADR-16: OData entries with top-level Id/Name/
ContentDate, and @odata.nextLink pagination. scripts/verify_live_cdse.py
re-checks that these stubs still describe reality.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Iterator

import pandas as pd
import pytest
import requests

from src import acquisition, raster
from src.acquisition import (
    TokenExpiredError,
    bulk_download,
    download_scene,
    query_scenes,
    scene_path,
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

RATE_LIMIT = 100
OFFL_NAME = "S5P_OFFL_L2__NO2____20190101T041200_0001.nc"
RPRO_NAME = "S5P_RPRO_L2__NO2____20190101T041200_0003.nc"
NRTI_NAME = "S5P_NRTI_L2__NO2____20190101T041200_0002.nc"


# A real S5P NO2 product is ~598 MB; the exact value only has to be an int.
_CONTENT_LENGTH = 598_000_000


def _entry(
    product_id: str,
    name: str,
    start: str = "2019-01-01T04:12:00.000000Z",
    content_length: int | None = _CONTENT_LENGTH,
) -> dict:
    """One OData product entry, shaped as the live catalogue returns it.

    ContentLength is part of every live response and batched acquisition sizes
    each batch from it before downloading (ADR-36), so the fixture carries it.
    """
    entry = {"Id": product_id, "Name": name, "ContentDate": {"Start": start}}
    if content_length is not None:
        entry["ContentLength"] = content_length
    return entry


def _page(entries: list[dict], next_link: str | None = None) -> dict:
    """One OData response page."""
    payload: dict[str, Any] = {"value": entries}
    if next_link is not None:
        payload["@odata.nextLink"] = next_link
    return payload


def _scene(product_id: str = "abc", name: str = OFFL_NAME) -> dict:
    return {
        "id": product_id,
        "name": name,
        "date": "2019-01-01",
        "download_url": f"https://example.invalid/{product_id}",
    }


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record backoff/pacing delays instead of actually waiting them out."""
    delays: list[float] = []
    monkeypatch.setattr(acquisition.time, "sleep", delays.append)
    return delays


class _QueryResponse:
    """Minimal stand-in for a catalogue search response."""

    def __init__(self, status_code: int = 200, payload: Any = None) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("no JSON body")
        return self._payload


class _DownloadResponse:
    """Minimal stand-in for a streamed product response."""

    def __init__(
        self,
        status_code: int = 200,
        body: bytes = b"netcdf-bytes",
        headers: dict[str, str] | None = None,
        declare_length: bool = True,
    ) -> None:
        self.status_code = status_code
        self._body = body
        self.headers = dict(headers or {})
        if declare_length and "Content-Length" not in self.headers:
            self.headers["Content-Length"] = str(len(body))

    def __enter__(self) -> "_DownloadResponse":
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def iter_content(self, chunk_size: int) -> Iterator[bytes]:
        for offset in range(0, len(self._body), chunk_size):
            yield self._body[offset : offset + chunk_size]


def _stub_get(monkeypatch: pytest.MonkeyPatch, *responses: Any) -> list[dict]:
    """Serve the given responses in order, recording each call's kwargs.

    The final response repeats once the sequence is exhausted, so a test only
    has to spell out the responses it cares about.
    """
    calls: list[dict] = []
    queue = list(responses)

    def _get(url: str, **kwargs: Any) -> Any:
        calls.append({"url": url, **kwargs})
        response = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(acquisition.requests, "get", _get)
    return calls


# --- query_scenes ------------------------------------------------------------


def test_query_returns_scenes_in_the_contract_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_get(monkeypatch, _QueryResponse(payload=_page([_entry("p1", OFFL_NAME)])))

    scenes = query_scenes(ROI, "2019-01-01", "2019-01-31", "tok")

    assert scenes == [
        {
            "id": "p1",
            "name": OFFL_NAME,
            "date": "2019-01-01",
            "download_url": acquisition.CDSE_DOWNLOAD_URL_TEMPLATE.format(id="p1"),
            # Added by ADR-36 so a batch can be sized before it is downloaded.
            # Not in _SCENE_KEYS: download_scene does not require it.
            "content_length": _CONTENT_LENGTH,
        }
    ]


def test_query_targets_the_odata_catalogue(monkeypatch: pytest.MonkeyPatch) -> None:
    # The resto/OpenSearch endpoint returns 404 for every spelling (ADR-16).
    calls = _stub_get(monkeypatch, _QueryResponse(payload=_page([])))

    query_scenes(ROI, "2019-01-01", "2019-01-31", "tok")

    assert calls[0]["url"] == acquisition.CDSE_CATALOGUE_URL
    assert "odata" in acquisition.CDSE_CATALOGUE_URL
    assert "resto" not in acquisition.CDSE_CATALOGUE_URL
    assert calls[0]["headers"]["Authorization"] == "Bearer tok"


def test_query_sends_the_bounding_polygon_and_inclusive_date_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _stub_get(monkeypatch, _QueryResponse(payload=_page([])))

    query_scenes(ROI, "2019-01-01", "2019-01-31", "tok")

    filter_expression = calls[0]["params"]["$filter"]
    assert "SRID=4326" in filter_expression
    assert f"contains(Name,'{acquisition.S5P_NO2_PRODUCT_TYPE}')" in filter_expression
    assert "ContentDate/Start gt 2019-01-01T00:00:00.000Z" in filter_expression
    # date_end is inclusive, so the window must run to the end of that day.
    assert "ContentDate/Start lt 2019-01-31T23:59:59.999Z" in filter_expression


def test_bounding_polygon_is_a_closed_ring_of_the_roi_box() -> None:
    filter_expression = acquisition.build_product_filter(
        ROI, "2019-01-01", "2019-01-02"
    )
    assert (
        "POLYGON((114.0 38.5,118.0 38.5,118.0 41.0,114.0 41.0,114.0 38.5))"
        in filter_expression
    )


def test_query_filter_does_not_constrain_processing_mode() -> None:
    # Mode filtering is client-side precisely so it cannot fail open (ADR-16).
    filter_expression = acquisition.build_product_filter(
        ROI, "2019-01-01", "2019-01-02"
    )
    for mode in (*acquisition.ACCEPTED_PROCESSING_MODES, "NRTI"):
        assert mode not in filter_expression


def test_query_excludes_nrti_but_keeps_offl_and_rpro(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # RPRO is the only stream before ~2022-07 and covers the COVID window;
    # excluding it would empty 2019 through mid-2022 (ADR-16). NRTI is the
    # low-latency tier and would degrade the baseline (ADR-15).
    _stub_get(
        monkeypatch,
        _QueryResponse(
            payload=_page(
                [
                    _entry("p1", NRTI_NAME),
                    _entry("p2", OFFL_NAME),
                    _entry("p3", RPRO_NAME),
                ]
            )
        ),
    )

    scenes = query_scenes(ROI, "2019-01-01", "2019-01-02", "tok")
    assert sorted(s["id"] for s in scenes) == ["p2", "p3"]


def test_query_excludes_an_unparseable_processing_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_get(
        monkeypatch, _QueryResponse(payload=_page([_entry("p1", "not-a-product-name")]))
    )
    assert query_scenes(ROI, "2019-01-01", "2019-01-02", "tok") == []


def test_query_follows_the_odata_next_link(monkeypatch: pytest.MonkeyPatch) -> None:
    next_url = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products?skip=1000"
    calls = _stub_get(
        monkeypatch,
        _QueryResponse(payload=_page([_entry("p1", OFFL_NAME)], next_link=next_url)),
        _QueryResponse(payload=_page([_entry("p2", RPRO_NAME)])),
    )

    scenes = query_scenes(ROI, "2019-01-01", "2019-12-31", "tok")

    assert [call["url"] for call in calls] == [acquisition.CDSE_CATALOGUE_URL, next_url]
    # nextLink is fully formed; re-sending params would double the query.
    assert calls[1]["params"] is None
    assert len(scenes) == 2


def test_query_stops_when_no_next_link_is_returned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _stub_get(
        monkeypatch, _QueryResponse(payload=_page([_entry("p1", OFFL_NAME)]))
    )

    query_scenes(ROI, "2019-01-01", "2019-12-31", "tok")

    assert len(calls) == 1


def test_query_deduplicates_products_repeated_across_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    duplicated = _page([_entry("p1", OFFL_NAME), _entry("p1", OFFL_NAME)])
    _stub_get(monkeypatch, _QueryResponse(payload=duplicated))

    assert len(query_scenes(ROI, "2019-01-01", "2019-01-02", "tok")) == 1


def test_query_sorts_by_date_then_name(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_get(
        monkeypatch,
        _QueryResponse(
            payload=_page(
                [
                    _entry("p2", OFFL_NAME, "2019-03-05T04:00:00.000000Z"),
                    _entry("p1", OFFL_NAME, "2019-01-09T04:00:00.000000Z"),
                ]
            )
        ),
    )

    scenes = query_scenes(ROI, "2019-01-01", "2019-12-31", "tok")
    assert [s["date"] for s in scenes] == ["2019-01-09", "2019-03-05"]


def test_query_returns_empty_list_when_nothing_matches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_get(monkeypatch, _QueryResponse(payload=_page([])))
    assert query_scenes(ROI, "2019-01-01", "2019-01-02", "tok") == []


@pytest.mark.parametrize(
    "date_start, date_end",
    [
        ("2019-13-01", "2019-12-31"),
        ("2019-01-01", "not-a-date"),
        ("01-01-2019", "2019-12-31"),
    ],
)
def test_query_rejects_malformed_dates(
    monkeypatch: pytest.MonkeyPatch, date_start: str, date_end: str
) -> None:
    _stub_get(monkeypatch, _QueryResponse(payload=_page([])))
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        query_scenes(ROI, date_start, date_end, "tok")


def test_query_rejects_an_inverted_date_range(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_get(monkeypatch, _QueryResponse(payload=_page([])))
    with pytest.raises(ValueError, match="must not precede"):
        query_scenes(ROI, "2019-12-31", "2019-01-01", "tok")


def test_query_reports_a_rejected_token_as_token_expiry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_get(monkeypatch, _QueryResponse(status_code=401))
    with pytest.raises(TokenExpiredError, match="Re-authenticate"):
        query_scenes(ROI, "2019-01-01", "2019-01-02", "tok")


def test_query_reauthenticates_mid_crawl_and_continues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A full 4-ROI crawl pages through ~14k entries and can outlast a single
    # token's ~10-minute lifetime (observed live, 2026-08-24) -- with a
    # provider, expiry mid-crawl retries the current page instead of losing
    # the whole query, matching bulk_download's existing contract (ADR-27).
    next_url = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products?skip=1000"
    calls = _stub_get(
        monkeypatch,
        _QueryResponse(payload=_page([_entry("p1", OFFL_NAME)], next_link=next_url)),
        _QueryResponse(status_code=401),
        _QueryResponse(payload=_page([_entry("p2", RPRO_NAME)])),
    )
    tokens = iter(["fresh"])

    scenes = query_scenes(
        ROI,
        "2019-01-01",
        "2019-12-31",
        "stale",
        token_provider=lambda: next(tokens),
    )

    assert len(scenes) == 2
    assert calls[2]["headers"]["Authorization"] == "Bearer fresh"


def test_query_without_a_provider_still_raises_token_expiry_mid_crawl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # ADR-15's behaviour is unchanged when no provider is supplied.
    next_url = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products?skip=1000"
    _stub_get(
        monkeypatch,
        _QueryResponse(payload=_page([_entry("p1", OFFL_NAME)], next_link=next_url)),
        _QueryResponse(status_code=401),
    )
    with pytest.raises(TokenExpiredError):
        query_scenes(ROI, "2019-01-01", "2019-12-31", "stale")


def test_query_gives_up_when_reauthentication_keeps_failing_mid_crawl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A provider returning tokens CDSE keeps rejecting is a credential
    # problem, not an expiry, and must surface rather than loop forever.
    _stub_get(monkeypatch, _QueryResponse(status_code=401))
    attempts = []

    def _provider() -> str:
        attempts.append(1)
        return "still-bad"

    with pytest.raises(TokenExpiredError):
        query_scenes(ROI, "2019-01-01", "2019-01-02", "stale", token_provider=_provider)
    assert len(attempts) == acquisition._MAX_REAUTHENTICATIONS


def test_query_wraps_a_transport_failure_after_exhausting_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_get(monkeypatch, requests.ConnectionError("dns failure"))
    with pytest.raises(RuntimeError, match="catalogue query failed"):
        query_scenes(ROI, "2019-01-01", "2019-01-02", "tok")


def test_query_retries_a_transient_transport_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A single mid-crawl BrokenPipeError/ChunkedEncodingError (observed live,
    # 2026-08-22, twice, at different ROIs on a ~14k-entry catalogue crawl)
    # must not be fatal to the whole query the way it was before this retry
    # existed — bulk_download already tolerates exactly this transport-error
    # shape (see test_download_retries_a_transport_error).
    calls = _stub_get(
        monkeypatch,
        requests.ConnectionError("connection broken: BrokenPipeError"),
        _QueryResponse(payload=_page([_entry("p1", OFFL_NAME)])),
    )

    scenes = query_scenes(ROI, "2019-01-01", "2019-01-31", "tok")

    assert [s["id"] for s in scenes] == ["p1"]
    assert len(calls) == 2


def test_query_rejects_a_response_without_a_value_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_get(monkeypatch, _QueryResponse(payload={"unexpected": "shape"}))
    with pytest.raises(RuntimeError, match="contract may have changed"):
        query_scenes(ROI, "2019-01-01", "2019-01-02", "tok")


def test_query_rejects_the_old_resto_response_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # If CDSE ever answers with the retired GeoJSON envelope, fail loudly rather
    # than silently reporting zero scenes (ADR-16).
    _stub_get(
        monkeypatch,
        _QueryResponse(
            payload={"features": [{"id": "p1", "properties": {"title": OFFL_NAME}}]}
        ),
    )
    with pytest.raises(RuntimeError, match="contract may have changed"):
        query_scenes(ROI, "2019-01-01", "2019-01-02", "tok")


@pytest.mark.parametrize(
    "entry",
    [
        {
            "Name": OFFL_NAME,
            "ContentDate": {"Start": "2019-01-01T00:00:00.000000Z"},
            "ContentLength": _CONTENT_LENGTH,
        },
        {
            "Id": "p1",
            "ContentDate": {"Start": "2019-01-01T00:00:00.000000Z"},
            "ContentLength": _CONTENT_LENGTH,
        },
        {"Id": "p1", "Name": OFFL_NAME},
        {"Id": "p1", "Name": OFFL_NAME, "ContentDate": {}},
        {"Id": "p1", "Name": OFFL_NAME, "ContentDate": {"Start": "nonsense-x"}},
        {"Id": "p1", "Name": OFFL_NAME, "ContentDate": "2019-01-01"},
        # No ContentLength: batching cannot size the batch without it (ADR-36).
        _entry("p1", OFFL_NAME, content_length=None),
        {**_entry("p1", OFFL_NAME), "ContentLength": "598000000"},
    ],
)
def test_query_fails_loudly_on_an_unusable_entry(
    monkeypatch: pytest.MonkeyPatch, entry: dict
) -> None:
    # Silently dropping a product would leave an unexplained hole in the series.
    _stub_get(monkeypatch, _QueryResponse(payload=_page([entry])))
    with pytest.raises(RuntimeError):
        query_scenes(ROI, "2019-01-01", "2019-01-02", "tok")


# --- download_scene ----------------------------------------------------------


def test_download_url_targets_the_download_host_directly() -> None:
    # Requesting $value on the catalogue host 301-redirects cross-host, and HTTP
    # clients drop the Authorization header on that hop. The resulting 401 is
    # indistinguishable from token expiry, which ADR-15 makes fatal — so every
    # scene in a bulk run would die on its first attempt (ADR-16).
    url = acquisition.CDSE_DOWNLOAD_URL_TEMPLATE.format(id="p1")
    assert url.startswith("https://download.dataspace.copernicus.eu/")
    assert "catalogue.dataspace.copernicus.eu" not in url


def test_download_writes_the_file_and_returns_its_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_get(monkeypatch, _DownloadResponse(body=b"netcdf"))

    path = download_scene(
        _scene(), tmp_path / "raw", "tok", rate_limit_per_hour=RATE_LIMIT
    )

    assert path == tmp_path / "raw" / OFFL_NAME
    assert path.read_bytes() == b"netcdf"


def test_download_leaves_no_part_file_behind(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_get(monkeypatch, _DownloadResponse())
    download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)
    assert list(tmp_path.glob("*.part")) == []


def test_download_is_idempotent_and_makes_no_request(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    existing = tmp_path / OFFL_NAME
    existing.write_bytes(b"already here")
    calls = _stub_get(monkeypatch, _DownloadResponse())

    path = download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)

    assert path.read_bytes() == b"already here"
    assert calls == []


def test_download_replaces_an_empty_file_from_a_dead_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / OFFL_NAME).write_bytes(b"")
    _stub_get(monkeypatch, _DownloadResponse(body=b"netcdf"))

    path = download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)
    assert path.read_bytes() == b"netcdf"


def test_download_retries_a_rate_limit_then_succeeds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, no_sleep: list[float]
) -> None:
    _stub_get(
        monkeypatch,
        _DownloadResponse(status_code=429),
        _DownloadResponse(body=b"netcdf"),
    )

    path = download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)

    assert path.read_bytes() == b"netcdf"
    assert len(no_sleep) == 1


def test_download_honours_retry_after(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, no_sleep: list[float]
) -> None:
    _stub_get(
        monkeypatch,
        _DownloadResponse(status_code=503, headers={"Retry-After": "42"}),
        _DownloadResponse(),
    )

    download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)
    assert no_sleep == [42.0]


def test_download_backoff_grows_and_is_capped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, no_sleep: list[float]
) -> None:
    _stub_get(monkeypatch, _DownloadResponse(status_code=503))

    with pytest.raises(RuntimeError, match="Giving up"):
        download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)

    assert no_sleep == sorted(no_sleep)
    assert max(no_sleep) <= acquisition._MAX_BACKOFF_SECONDS
    assert len(no_sleep) == acquisition._MAX_DOWNLOAD_ATTEMPTS - 1


def test_download_retries_a_transport_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_get(
        monkeypatch, requests.ConnectionError("reset by peer"), _DownloadResponse()
    )
    assert download_scene(
        _scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT
    ).exists()


@pytest.mark.parametrize("status", [401, 403])
def test_download_raises_token_expiry_without_retrying(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, no_sleep: list[float], status: int
) -> None:
    _stub_get(monkeypatch, _DownloadResponse(status_code=status))

    with pytest.raises(TokenExpiredError, match="Re-authenticate"):
        download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)

    assert no_sleep == []


def test_download_does_not_retry_a_permanent_status(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, no_sleep: list[float]
) -> None:
    _stub_get(monkeypatch, _DownloadResponse(status_code=404))

    with pytest.raises(RuntimeError, match="HTTP 404"):
        download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)

    assert no_sleep == []


def test_download_rejects_a_truncated_body(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Promoting a short file would poison the resume check permanently (ADR-15).
    _stub_get(
        monkeypatch,
        _DownloadResponse(body=b"short", headers={"Content-Length": "9999"}),
    )

    with pytest.raises(RuntimeError, match="Giving up"):
        download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)

    assert not (tmp_path / OFFL_NAME).exists()
    assert list(tmp_path.glob("*.part")) == []


def test_download_accepts_a_chunked_body_without_content_length(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_get(monkeypatch, _DownloadResponse(body=b"netcdf", declare_length=False))
    path = download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)
    assert path.read_bytes() == b"netcdf"


def test_download_rejects_an_empty_body(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_get(monkeypatch, _DownloadResponse(body=b"", declare_length=False))
    with pytest.raises(RuntimeError, match="Giving up"):
        download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)


def test_download_creates_the_destination_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_get(monkeypatch, _DownloadResponse())
    dest = tmp_path / "data" / "raw"
    assert (
        download_scene(_scene(), dest, "tok", rate_limit_per_hour=RATE_LIMIT).parent
        == dest
    )


@pytest.mark.parametrize("missing", list(acquisition._SCENE_KEYS))
def test_download_rejects_an_incomplete_scene(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, missing: str
) -> None:
    _stub_get(monkeypatch, _DownloadResponse())
    scene = _scene()
    del scene[missing]
    with pytest.raises(ValueError, match=missing):
        download_scene(scene, tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)


@pytest.mark.parametrize("rate_limit", [0, -1, True, 2.5])
def test_download_rejects_an_invalid_rate_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, rate_limit: Any
) -> None:
    _stub_get(monkeypatch, _DownloadResponse())
    with pytest.raises(ValueError, match="rate_limit_per_hour"):
        download_scene(_scene(), tmp_path, "tok", rate_limit_per_hour=rate_limit)


def test_scene_path_appends_the_extension_when_absent(tmp_path: Path) -> None:
    scene = _scene(name="S5P_OFFL_L2__NO2____20190101T041200_0001")
    assert scene_path(scene, tmp_path).name.endswith(".nc")


# --- bulk_download -----------------------------------------------------------


def test_bulk_returns_every_saved_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_get(monkeypatch, _DownloadResponse())
    scenes = [_scene("p1", "S5P_OFFL_a.nc"), _scene("p2", "S5P_OFFL_b.nc")]

    saved = bulk_download(scenes, tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)

    assert [p.name for p in saved] == ["S5P_OFFL_a.nc", "S5P_OFFL_b.nc"]


def test_bulk_paces_between_downloads_but_not_after_the_last(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, no_sleep: list[float]
) -> None:
    _stub_get(monkeypatch, _DownloadResponse())
    scenes = [_scene(f"p{i}", f"S5P_OFFL_{i}.nc") for i in range(3)]

    bulk_download(scenes, tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)

    assert no_sleep == [3600 / RATE_LIMIT] * 2


def test_bulk_does_not_pace_for_already_present_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, no_sleep: list[float]
) -> None:
    scenes = [_scene(f"p{i}", f"S5P_OFFL_{i}.nc") for i in range(3)]
    for scene in scenes:
        scene_path(scene, tmp_path).write_bytes(b"cached")
    _stub_get(monkeypatch, _DownloadResponse())

    saved = bulk_download(scenes, tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)

    assert len(saved) == 3
    assert no_sleep == []


def test_bulk_skips_a_failed_scene_and_continues(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # One unavailable product must not end a ~20h run (ADR-15).
    _stub_get(monkeypatch, _DownloadResponse(status_code=404), _DownloadResponse())
    scenes = [_scene("p1", "S5P_OFFL_a.nc"), _scene("p2", "S5P_OFFL_b.nc")]

    saved = bulk_download(scenes, tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)

    assert [p.name for p in saved] == ["S5P_OFFL_b.nc"]


def test_bulk_skips_a_malformed_scene_and_continues(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_get(monkeypatch, _DownloadResponse())
    saved = bulk_download(
        [{"id": "p1"}, _scene("p2", "S5P_OFFL_b.nc")],
        tmp_path,
        "tok",
        rate_limit_per_hour=RATE_LIMIT,
    )
    assert [p.name for p in saved] == ["S5P_OFFL_b.nc"]


def test_bulk_aborts_immediately_on_token_expiry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Continuing would collect one identical 401 per remaining scene.
    calls = _stub_get(monkeypatch, _DownloadResponse(status_code=401))
    scenes = [_scene(f"p{i}", f"S5P_OFFL_{i}.nc") for i in range(5)]

    with pytest.raises(TokenExpiredError):
        bulk_download(scenes, tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT)

    assert len(calls) == 1


def test_bulk_accepts_an_empty_scene_list(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub_get(monkeypatch, _DownloadResponse())
    assert bulk_download([], tmp_path, "tok", rate_limit_per_hour=RATE_LIMIT) == []


# --- ADR-27: token expiry during an unattended run ---------------------------


def test_bulk_reauthenticates_and_continues(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A CDSE token covers ~17 scenes at the configured pacing; the pilot aborted
    # at scene 20 of 81. With a provider the run continues instead (ADR-27).
    calls = _stub_get(
        monkeypatch,
        _DownloadResponse(status_code=401),
        _DownloadResponse(),
    )
    scenes = [_scene(f"p{i}", f"S5P_OFFL_{i}.nc") for i in range(3)]
    tokens = iter(["fresh-1", "fresh-2"])

    saved = bulk_download(
        scenes,
        tmp_path,
        "stale",
        rate_limit_per_hour=RATE_LIMIT,
        token_provider=lambda: next(tokens),
    )

    assert len(saved) == 3
    assert calls[1]["headers"]["Authorization"] == "Bearer fresh-1"


def test_bulk_retries_the_same_scene_not_the_next_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The scene that hit the 401 must be the one retried, or it is silently lost.
    _stub_get(monkeypatch, _DownloadResponse(status_code=401), _DownloadResponse())
    scenes = [_scene("p0", "S5P_OFFL_0.nc"), _scene("p1", "S5P_OFFL_1.nc")]

    saved = bulk_download(
        scenes,
        tmp_path,
        "stale",
        rate_limit_per_hour=RATE_LIMIT,
        token_provider=lambda: "fresh",
    )

    assert [p.name for p in saved] == ["S5P_OFFL_0.nc", "S5P_OFFL_1.nc"]


def test_bulk_without_a_provider_still_aborts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # ADR-15's behaviour is unchanged when no provider is supplied.
    _stub_get(monkeypatch, _DownloadResponse(status_code=401))
    with pytest.raises(TokenExpiredError):
        bulk_download([_scene()], tmp_path, "stale", rate_limit_per_hour=RATE_LIMIT)


def test_bulk_gives_up_when_reauthentication_keeps_failing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A provider returning tokens CDSE rejects is a credential problem, not an
    # expiry, and must surface rather than loop forever (ADR-27).
    _stub_get(monkeypatch, _DownloadResponse(status_code=401))
    attempts = []

    def _provider() -> str:
        attempts.append(1)
        return "still-bad"

    with pytest.raises(TokenExpiredError):
        bulk_download(
            [_scene()],
            tmp_path,
            "stale",
            rate_limit_per_hour=RATE_LIMIT,
            token_provider=_provider,
        )
    assert len(attempts) == acquisition._MAX_REAUTHENTICATIONS


def test_bulk_reauth_allowance_resets_after_a_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A 20-hour run needs to re-authenticate a dozen-plus times; the allowance
    # bounds *consecutive* failures, not the run total.
    _stub_get(
        monkeypatch,
        _DownloadResponse(status_code=401),
        _DownloadResponse(),
        _DownloadResponse(status_code=401),
        _DownloadResponse(),
        _DownloadResponse(status_code=401),
        _DownloadResponse(),
    )
    scenes = [_scene(f"p{i}", f"S5P_OFFL_{i}.nc") for i in range(3)]
    provider_calls = []

    saved = bulk_download(
        scenes,
        tmp_path,
        "stale",
        rate_limit_per_hour=RATE_LIMIT,
        token_provider=lambda: (provider_calls.append(1), "fresh")[1],
    )

    assert len(saved) == 3
    assert len(provider_calls) > acquisition._MAX_REAUTHENTICATIONS - 1


def test_bulk_retries_a_transient_token_refresh_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # auth.get_cdse_token labels some of its own RuntimeErrors "transient,
    # retryable" (a network blip fetching a fresh token), but nothing
    # previously retried them -- one hiccup mid-refresh was enough to
    # abandon the whole scene. Observed live 2026-08-22/23 during an
    # overnight network outage: scene 50/200 of batch 2 was lost this way.
    _stub_get(monkeypatch, _DownloadResponse(status_code=401), _DownloadResponse())
    calls: list[int] = []

    def _provider() -> str:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError(
                "CDSE authentication request failed (transient, retryable): "
                "Connection aborted."
            )
        return "fresh"

    saved = bulk_download(
        [_scene()],
        tmp_path,
        "stale",
        rate_limit_per_hour=RATE_LIMIT,
        token_provider=_provider,
    )

    assert len(saved) == 1
    assert len(calls) == 2


def test_bulk_gives_up_when_token_refresh_keeps_failing_transiently(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A refresh that never recovers must still bound out rather than loop
    # forever, and the scene is reported failed, not silently swallowed.
    _stub_get(monkeypatch, _DownloadResponse(status_code=401))
    calls: list[int] = []

    def _provider() -> str:
        calls.append(1)
        raise RuntimeError("CDSE authentication request failed (transient, retryable)")

    saved = bulk_download(
        [_scene()],
        tmp_path,
        "stale",
        rate_limit_per_hour=RATE_LIMIT,
        token_provider=_provider,
    )

    assert saved == []
    assert len(calls) == acquisition._MAX_TOKEN_REFRESH_ATTEMPTS


# --- ADR-36: manifest, batching, and the free-space guard --------------------


def _batch_scene(index: int, *, size: int = _CONTENT_LENGTH) -> dict:
    return {
        "id": f"p{index}",
        "name": f"S5P_OFFL_L2__NO2____{index:04d}.nc",
        "date": "2019-01-01",
        "download_url": f"https://example.invalid/{index}",
        "content_length": size,
    }


def test_an_absent_manifest_reads_as_empty_not_as_an_error(tmp_path: Path) -> None:
    # The correct state before the first batch.
    manifest = acquisition.load_manifest(tmp_path / "absent.parquet")
    assert manifest.empty
    assert list(manifest.columns) == list(acquisition.MANIFEST_COLUMNS)


def test_recorded_scenes_are_skipped_even_after_their_files_are_deleted(
    tmp_path: Path,
) -> None:
    """The whole reason the manifest exists (ADR-15 as amended by ADR-36).

    Resume keys on the manifest, never on file presence — under batching the
    ``.nc`` is deleted as soon as it has been reduced, so presence would mean
    "acquired very recently" rather than "not yet acquired", and a resumed run
    would re-download the entire corpus.
    """
    dest = tmp_path / "manifest.parquet"
    scenes = [_batch_scene(i) for i in range(5)]
    acquisition.record_acquired(scenes[:3], dest)

    # No .nc file exists anywhere; the manifest alone must drive the decision.
    remaining = acquisition.unacquired(scenes, acquisition.load_manifest(dest))
    assert [s["id"] for s in remaining] == ["p3", "p4"]


def test_the_manifest_accumulates_across_batches_without_duplicating(
    tmp_path: Path,
) -> None:
    dest = tmp_path / "manifest.parquet"
    scenes = [_batch_scene(i) for i in range(4)]
    acquisition.record_acquired(scenes[:2], dest)
    acquisition.record_acquired(scenes[1:], dest)  # p1 overlaps

    manifest = acquisition.load_manifest(dest)
    assert len(manifest) == 4
    assert sorted(manifest["scene_id"]) == ["p0", "p1", "p2", "p3"]
    assert list(tmp_path.rglob("*.tmp")) == []


# --- ADR-36 step 5: record only what actually downloaded ---------------------


def test_only_the_scenes_that_downloaded_are_selected(tmp_path: Path) -> None:
    """The line of the batch loop that decides whether an observation survives.

    ``bulk_download`` survives per-scene failures and returns only successes.
    Recording the whole batch would mark a failed scene acquired, and
    ``unacquired`` keys on the manifest and never on file presence — so no
    later run would ever retry it. That is a silent, permanent loss, against a
    redundant re-download of minutes on the other side.
    """
    batch = [_batch_scene(i) for i in range(5)]
    # Deliberately out of batch order: the result must follow ``batch``.
    saved = [acquisition.scene_path(batch[i], tmp_path) for i in (3, 0)]

    selected = acquisition.select_downloaded(batch, saved, tmp_path)

    assert selected == [batch[0], batch[3]]


def test_a_batch_that_downloaded_nothing_records_nothing(tmp_path: Path) -> None:
    # Every scene stays unacquired, so the next run retries the whole batch.
    batch = [_batch_scene(i) for i in range(3)]
    assert acquisition.select_downloaded(batch, [], tmp_path) == []


def test_a_fully_downloaded_batch_is_selected_whole(tmp_path: Path) -> None:
    # The normal case must not deviate from the pre-ADR-36 behaviour.
    batch = [_batch_scene(i) for i in range(4)]
    saved = [acquisition.scene_path(scene, tmp_path) for scene in batch]
    assert acquisition.select_downloaded(batch, saved, tmp_path) == batch


def test_selection_matches_through_the_writers_extension_normalisation(
    tmp_path: Path,
) -> None:
    # A name without .nc lands on disk as <name>.nc, so a matcher comparing raw
    # names would drop a scene that in fact downloaded perfectly — and drop it
    # into the "never recorded, endlessly re-downloaded" direction.
    scene = {**_batch_scene(0), "name": "S5P_X"}
    saved = [tmp_path / "S5P_X.nc"]

    assert acquisition.select_downloaded([scene], saved, tmp_path) == [scene]


def test_batches_preserve_order_and_the_last_may_be_short() -> None:
    scenes = [_batch_scene(i) for i in range(7)]
    batches = acquisition.plan_batches(scenes, 3)
    assert [len(b) for b in batches] == [3, 3, 1]
    assert [s["id"] for s in batches[0]] == ["p0", "p1", "p2"]


@pytest.mark.parametrize("size", [0, -1, 2.5, True])
def test_an_invalid_batch_size_raises(size: object) -> None:
    with pytest.raises(ValueError, match="batch_size"):
        acquisition.plan_batches([_batch_scene(0)], size)  # type: ignore[arg-type]


def test_batch_bytes_sums_exact_catalogue_sizes_not_a_mean() -> None:
    scenes = [
        _batch_scene(0, size=100),
        _batch_scene(1, size=250),
        _batch_scene(2, size=7),
    ]
    assert acquisition.batch_bytes(scenes) == 357


def test_a_batch_that_would_not_fit_refuses_to_start(tmp_path: Path) -> None:
    # An enormous margin stands in for a nearly-full volume without needing one.
    huge_margin = 1 << 60
    with pytest.raises(OSError, match="will not fit"):
        acquisition.require_free_space(
            [_batch_scene(0)], tmp_path / "raw", margin_bytes=huge_margin
        )


def test_a_batch_that_fits_returns_the_free_space(tmp_path: Path) -> None:
    free = acquisition.require_free_space(
        [_batch_scene(0, size=1)], tmp_path / "raw", margin_bytes=0
    )
    assert free > 0
    assert (tmp_path / "raw").is_dir()


@pytest.mark.parametrize("margin", [-1, 2.5, True])
def test_an_invalid_margin_raises(tmp_path: Path, margin: object) -> None:
    with pytest.raises(ValueError, match="margin_bytes"):
        acquisition.require_free_space(
            [_batch_scene(0)], tmp_path, margin_bytes=margin  # type: ignore[arg-type]
        )


def test_deleting_a_batch_reports_the_bytes_it_reclaimed(tmp_path: Path) -> None:
    scenes = [_batch_scene(i) for i in range(3)]
    for scene in scenes:
        (tmp_path / scene["name"]).write_bytes(b"x" * 1000)

    freed = acquisition.delete_batch_files(scenes, tmp_path)

    assert freed == 3000
    assert not any((tmp_path / s["name"]).exists() for s in scenes)


def test_deleting_an_already_absent_file_is_not_an_error(tmp_path: Path) -> None:
    # A resumed run may have deleted the batch already.
    assert acquisition.delete_batch_files([_batch_scene(0)], tmp_path) == 0


def test_deletion_refuses_a_scene_name_that_escapes_the_directory(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A ``..`` in a name must not reach outside ``dest_dir``.

    ``scene_path`` joins the name onto ``dest_dir`` and does no containment
    check, so ``../victim.nc`` resolves to a sibling of the working directory.
    The deleters run unattended for ~46 hours; the file has to survive, and the
    refusal has to be visible afterwards without aborting the run.
    """
    dest = tmp_path / "raw"
    dest.mkdir(parents=True)
    outside = tmp_path / "victim.nc"
    outside.write_bytes(b"\0" * 64)
    escaping = {**_batch_scene(0), "name": "../victim.nc"}

    with caplog.at_level(logging.WARNING, logger="src.acquisition"):
        freed = acquisition.delete_batch_files([escaping], dest)

    assert outside.exists(), "a target outside dest_dir must never be deleted"
    assert freed == 0
    assert "Refusing to delete" in caplog.text


# --- ADR-39: the orphan sweep ------------------------------------------------


def _write_nc(dest_dir: Path, scene: dict, *, size: int = 2048) -> Path:
    """Materialise a scene's .nc file with a known size."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / scene["name"]
    path.write_bytes(b"\0" * size)
    return path


def test_a_file_not_in_the_manifest_survives_the_sweep(tmp_path: Path) -> None:
    """The test holding the whole risk down — write it first, keep it first.

    The sweep runs unattended for ~46 hours and deletes as it goes. An
    over-eager sweep removes a scene that was downloaded but not yet reduced,
    which is a silent lost observation rather than a recoverable re-download —
    the same asymmetry that put ``record_acquired`` after ``append_partials``
    in ADR-36.
    """
    dest, manifest_path = tmp_path / "raw", tmp_path / "manifest.parquet"
    processed, in_flight = _batch_scene(0), _batch_scene(1)
    _write_nc(dest, processed)
    survivor = _write_nc(dest, in_flight)
    acquisition.record_acquired([processed], manifest_path)

    acquisition.sweep_orphaned_scenes(dest, acquisition.load_manifest(manifest_path))

    assert survivor.exists(), "a scene not yet reduced must never be swept"
    assert not (dest / processed["name"]).exists()


def test_the_current_batch_survives_a_sweep_mid_processing(tmp_path: Path) -> None:
    # The sweep runs at batch start, so the batch about to be processed is on
    # disk and is not in the manifest. It must be left entirely alone.
    dest, manifest_path = tmp_path / "raw", tmp_path / "manifest.parquet"
    done = [_batch_scene(i) for i in range(3)]
    current = [_batch_scene(i) for i in (3, 4)]
    for scene in [*done, *current]:
        _write_nc(dest, scene)
    acquisition.record_acquired(done, manifest_path)

    acquisition.sweep_orphaned_scenes(dest, acquisition.load_manifest(manifest_path))

    assert sorted(p.name for p in dest.glob("*.nc")) == sorted(
        s["name"] for s in current
    )


def test_a_file_in_the_manifest_is_removed(tmp_path: Path) -> None:
    dest, manifest_path = tmp_path / "raw", tmp_path / "manifest.parquet"
    scenes = [_batch_scene(i) for i in range(3)]
    for scene in scenes:
        _write_nc(dest, scene)
    acquisition.record_acquired(scenes, manifest_path)

    freed = acquisition.sweep_orphaned_scenes(
        dest, acquisition.load_manifest(manifest_path)
    )

    assert list(dest.glob("*.nc")) == []
    assert freed == 3 * 2048


def test_reported_bytes_match_the_files_actually_removed(tmp_path: Path) -> None:
    dest, manifest_path = tmp_path / "raw", tmp_path / "manifest.parquet"
    swept, kept = _batch_scene(0), _batch_scene(1)
    _write_nc(dest, swept, size=5000)
    _write_nc(dest, kept, size=9000)
    acquisition.record_acquired([swept], manifest_path)

    freed = acquisition.sweep_orphaned_scenes(
        dest, acquisition.load_manifest(manifest_path)
    )

    # The survivor's bytes must not be counted, only the file actually deleted.
    assert freed == 5000


def test_an_empty_manifest_sweeps_nothing(tmp_path: Path) -> None:
    dest = tmp_path / "raw"
    scenes = [_batch_scene(i) for i in range(2)]
    for scene in scenes:
        _write_nc(dest, scene)

    freed = acquisition.sweep_orphaned_scenes(
        dest, acquisition.load_manifest(tmp_path / "absent.parquet")
    )

    assert freed == 0
    assert len(list(dest.glob("*.nc"))) == 2


def test_a_manifest_entry_whose_file_is_gone_is_a_no_op(tmp_path: Path) -> None:
    # The normal steady state: delete_batch_files already removed it.
    dest, manifest_path = tmp_path / "raw", tmp_path / "manifest.parquet"
    dest.mkdir(parents=True)
    acquisition.record_acquired([_batch_scene(0)], manifest_path)

    freed = acquisition.sweep_orphaned_scenes(
        dest, acquisition.load_manifest(manifest_path)
    )

    assert freed == 0


def test_an_absent_directory_is_a_no_op(tmp_path: Path) -> None:
    # Before the first batch there is no working directory yet.
    manifest_path = tmp_path / "manifest.parquet"
    acquisition.record_acquired([_batch_scene(0)], manifest_path)
    freed = acquisition.sweep_orphaned_scenes(
        tmp_path / "never_created", acquisition.load_manifest(manifest_path)
    )
    assert freed == 0


def test_the_sweep_is_idempotent(tmp_path: Path) -> None:
    # Bytes are freed once; a second sweep finds nothing left to do.
    dest, manifest_path = tmp_path / "raw", tmp_path / "manifest.parquet"
    scenes = [_batch_scene(i) for i in range(2)]
    for scene in scenes:
        _write_nc(dest, scene)
    acquisition.record_acquired(scenes, manifest_path)
    manifest = acquisition.load_manifest(manifest_path)

    first = acquisition.sweep_orphaned_scenes(dest, manifest)
    second = acquisition.sweep_orphaned_scenes(dest, manifest)

    assert first == 2 * 2048
    assert second == 0


def test_the_sweep_refuses_a_manifest_name_that_escapes_the_directory(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The manifest is the sweep's only input, and it drives an ``unlink``.

    ``scene_path`` does no containment check, so a ``name`` of ``../victim.nc``
    resolves to a sibling of the working directory. The sweep must skip it and
    say so: never delete, and never raise either — an unattended 46-hour run
    should not be ended by one malformed row.
    """
    dest = tmp_path / "raw"
    dest.mkdir(parents=True)
    outside = tmp_path / "victim.nc"
    outside.write_bytes(b"\0" * 64)
    manifest_path = tmp_path / "manifest.parquet"
    escaping = {**_batch_scene(0), "name": "../victim.nc"}
    acquisition.record_acquired([escaping], manifest_path)

    with caplog.at_level(logging.WARNING, logger="src.acquisition"):
        freed = acquisition.sweep_orphaned_scenes(
            dest, acquisition.load_manifest(manifest_path)
        )

    assert outside.exists(), "a target outside dest_dir must never be swept"
    assert freed == 0
    assert "Refusing to sweep" in caplog.text


def test_a_manifest_name_without_the_extension_is_still_swept(
    tmp_path: Path,
) -> None:
    # The sweep resolves through scene_path, so the defensive extension branch
    # has to hold on the deleting side too: otherwise an orphan whose manifest
    # name lacks .nc accumulates unnoticed across the whole run.
    dest, manifest_path = tmp_path / "raw", tmp_path / "manifest.parquet"
    _write_nc(dest, {"name": "S5P_X.nc"}, size=4096)
    acquisition.record_acquired([{**_batch_scene(0), "name": "S5P_X"}], manifest_path)

    freed = acquisition.sweep_orphaned_scenes(
        dest, acquisition.load_manifest(manifest_path)
    )

    assert freed == 4096
    assert list(dest.glob("*.nc")) == []


def test_the_sweep_log_names_the_file_it_actually_deleted(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Over a 46-hour unattended run this log is the only deletion audit trail.

    After the extension normalisation the manifest's ``name`` and the file on
    disk can differ, and a record that names a file other than the one unlinked
    is worse than no record at all.
    """
    dest, manifest_path = tmp_path / "raw", tmp_path / "manifest.parquet"
    _write_nc(dest, {"name": "S5P_X.nc"})
    acquisition.record_acquired([{**_batch_scene(0), "name": "S5P_X"}], manifest_path)

    with caplog.at_level(logging.INFO, logger="src.acquisition"):
        acquisition.sweep_orphaned_scenes(
            dest, acquisition.load_manifest(manifest_path)
        )

    swept = [m for m in caplog.messages if m.startswith("Swept orphaned scene")]
    assert len(swept) == 1
    assert "S5P_X.nc" in swept[0]


# --- run_batch_loop: sequencing, crash state, and idempotency ----------------
#
# The unit tests above cover each step in isolation. Nothing above covers the
# ORDER the steps are called in, which is the whole of ADR-36's crash-safety
# contract: partials -> manifest -> delete. A loop that called them in any
# other order would pass every test above and still lose observations.

# The reducer stub reads only the keys, so one ROI dict serves for both.
_LOOP_ROIS = {"BTH": ROI, "PRD": ROI}

# Small enough that a real require_free_space call against tmp_path's volume
# always passes, and large enough that swept/freed byte counts are non-zero.
_SCENE_BYTES = 4096

# The sequence one batch must produce, in order. "free_space_report" is the
# trailing zero-margin reading the progress log ends with; it can never raise.
_BATCH_SEQUENCE = (
    "sweep",
    "free_space",
    "download",
    "select",
    "partials",
    "append",
    "manifest",
    "delete",
    "free_space_report",
)

# Every step a crash is injected at. The trailing report is excluded: it runs
# after the batch is already durable, so there is no state left to corrupt.
_CRASHABLE_STEPS = _BATCH_SEQUENCE[:-1]


class _InjectedCrash(Exception):
    """A crash planted at one step of the loop.

    Deliberately not a ``RuntimeError``: ``bulk_download`` swallows those
    per-scene, and a crash test that gets swallowed asserts nothing.
    """


def _partial_date(index: int) -> "pd.Timestamp":
    """The UTC date the stub reducer attributes scene ``index`` to.

    ``(index + 1) // 2`` puts scenes 1 and 2 on the same date, so with batches
    of two that date **straddles the batch boundary** — the one thing batching
    threatens, and the case a double-counted resume would corrupt.
    """
    return pd.Timestamp("2019-01-01") + pd.Timedelta(days=(index + 1) // 2)


class _LoopHarness:
    """Recording stubs around every step of :func:`run_batch_loop`.

    ``ops`` accumulates one entry per step in the order the loop calls them,
    which is the thing under test. Only the two steps that cannot run in a test
    are faked — ``bulk_download`` (network) and ``build_scene_partials``
    (real NetCDF). Every step that writes to disk runs for real, so the
    on-disk state the crash tests assert on is the genuine article rather than
    a stub's idea of it.

    ``crash_before`` raises at the *start* of the named step, before it does
    its work. ``"download"`` is the exception: it writes the batch's first
    scene and then raises, which is what a transfer interrupted mid-batch
    actually leaves behind.
    """

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.ops: list[str] = []
        self._swept_this_run = False
        self.fetched: list[str] = []
        self.tokens: list[str] = []
        self.absent: set[str] = set()
        self.crash_before: str | None = None
        self.dest = tmp_path / "raw"
        self.manifest_path = tmp_path / "acquired_scenes.parquet"
        self.partials_path = tmp_path / "no2_partials.parquet"
        self.daily_path = tmp_path / "no2_daily.parquet"
        self._index_by_name: dict[str, int] = {}
        self._install(monkeypatch)

    # -- setup ---------------------------------------------------------------

    def make_scenes(self, count: int) -> list[dict]:
        """Build ``count`` scenes and remember which index each name carries."""
        scenes = [_batch_scene(i, size=_SCENE_BYTES) for i in range(count)]
        self._index_by_name = {scene["name"]: i for i, scene in enumerate(scenes)}
        return scenes

    def run(
        self, scenes: list[dict], *, batch_scenes: int = 2, margin_gib: int = 0
    ) -> dict:
        self._swept_this_run = False
        return acquisition.run_batch_loop(
            scenes,
            self.dest,
            token_provider=self._token,
            manifest_path=self.manifest_path,
            partials_path=self.partials_path,
            rois=_LOOP_ROIS,
            batch_scenes=batch_scenes,
            free_space_margin_gib=margin_gib,
            rate_limit_per_hour=RATE_LIMIT,
        )

    # -- reading the state back ----------------------------------------------

    def batch_ops(self) -> list[list[str]]:
        """``ops`` split into one list per batch, on the batch-start sweep.

        The leading ``"presweep"`` (the unconditional pre-loop reclaim) is
        dropped: it precedes every batch and is not part of any one batch's
        shape.
        """
        batches: list[list[str]] = []
        for op in self.ops:
            if op == "presweep":
                continue
            if op == "sweep" or not batches:
                batches.append([])
            batches[-1].append(op)
        return batches

    def manifest_ids(self) -> set[str]:
        manifest = acquisition.load_manifest(self.manifest_path)
        return set() if manifest.empty else set(manifest["scene_id"].astype(str))

    def partials(self) -> "pd.DataFrame":
        if not self.partials_path.exists():
            return pd.DataFrame(columns=list(raster.PARTIALS_COLUMNS))
        return pd.read_parquet(self.partials_path)

    def files(self) -> list[str]:
        if not self.dest.is_dir():
            return []
        return sorted(path.name for path in self.dest.glob("*.nc"))

    def collapsed(self) -> "pd.DataFrame":
        return raster.collapse_partials(
            self.partials(), max_gap_interpolation_days=3, dest=self.daily_path
        )

    # -- the stubs -----------------------------------------------------------

    def _enter(self, name: str) -> None:
        self.ops.append(name)
        if self.crash_before == name:
            raise _InjectedCrash(f"injected crash at {name}")

    def _token(self) -> str:
        self.tokens.append(f"token-{len(self.tokens) + 1}")
        return self.tokens[-1]

    def _install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Wrap each step, keeping the real implementation where one can run."""
        real_sweep = acquisition.sweep_orphaned_scenes
        real_free = acquisition.require_free_space
        real_select = acquisition.select_downloaded
        real_append = acquisition.append_partials
        real_record = acquisition.record_acquired
        real_delete = acquisition.delete_batch_files

        def sweep(dest_dir: Path, manifest: "pd.DataFrame") -> int:
            # The pre-loop sweep is unconditional and runs exactly once per
            # run_batch_loop() CALL, before any batch: it is what reclaims a
            # final batch's files after a crash between the manifest write
            # and the delete, when no batch is left pending to trigger the
            # in-loop sweep. Labelled apart (by a per-call flag, not by
            # "ops is empty" — ops accumulates across repeated loop.run()
            # calls in a test) so the per-batch sequence assertions describe
            # one batch's shape.
            is_presweep = not self._swept_this_run
            self._swept_this_run = True
            self._enter("presweep" if is_presweep else "sweep")
            return real_sweep(dest_dir, manifest)

        def free_space(scenes: list[dict], dest_dir: Path, *, margin_bytes: int) -> int:
            # The zero-margin trailing call is a reading for the log, not a
            # guard; naming it apart keeps it out of the sequence assertions.
            self._enter("free_space" if scenes else "free_space_report")
            return real_free(scenes, dest_dir, margin_bytes=margin_bytes)

        def bulk(
            batch: list[dict],
            dest_dir: Path,
            token: str,
            *,
            rate_limit_per_hour: int,
            token_provider: Any = None,
        ) -> list[Path]:
            self.ops.append("download")
            saved: list[Path] = []
            for scene in batch:
                if self.crash_before == "download" and saved:
                    raise _InjectedCrash("injected crash during download")
                if scene["id"] in self.absent:
                    continue
                path = scene_path(scene, dest_dir)
                # Mirrors the real function's idempotency: an already-present
                # file is returned without being re-fetched.
                if not path.exists():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"\0" * _SCENE_BYTES)
                    self.fetched.append(scene["name"])
                saved.append(path)
            return saved

        def select(batch: list[dict], saved: list[Path], dest_dir: Path) -> list[dict]:
            self._enter("select")
            return real_select(batch, saved, dest_dir)

        def partials(nc_paths: list[Path], rois: dict) -> "pd.DataFrame":
            self._enter("partials")
            rows = [
                {
                    "scene_name": path.name,
                    "date": _partial_date(self._index_by_name[path.name]),
                    "roi_id": roi_id,
                    "no2_weighted_sum": float(self._index_by_name[path.name] + 1),
                    "no2_pixel_count": self._index_by_name[path.name] + 1,
                    "qa_pass_count": self._index_by_name[path.name] + 1,
                    "qa_total_count": 2 * (self._index_by_name[path.name] + 1),
                }
                for path in nc_paths
                for roi_id in rois
            ]
            return pd.DataFrame(rows, columns=list(raster.PARTIALS_COLUMNS))

        def append(partials_df: "pd.DataFrame", path: Path | None = None) -> Path:
            self._enter("append")
            return real_append(partials_df, path)

        def record(scenes: list[dict], path: Path | None = None) -> Path:
            self._enter("manifest")
            return real_record(scenes, path)

        def delete(scenes: list[dict], dest_dir: Path) -> int:
            self._enter("delete")
            return real_delete(scenes, dest_dir)

        monkeypatch.setattr(acquisition, "sweep_orphaned_scenes", sweep)
        monkeypatch.setattr(acquisition, "require_free_space", free_space)
        monkeypatch.setattr(acquisition, "bulk_download", bulk)
        monkeypatch.setattr(acquisition, "select_downloaded", select)
        monkeypatch.setattr(acquisition, "build_scene_partials", partials)
        monkeypatch.setattr(acquisition, "append_partials", append)
        monkeypatch.setattr(acquisition, "record_acquired", record)
        monkeypatch.setattr(acquisition, "delete_batch_files", delete)


@pytest.fixture
def loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _LoopHarness:
    return _LoopHarness(tmp_path, monkeypatch)


def _expected_pixel_counts(count: int) -> dict[tuple["pd.Timestamp", str], int]:
    """Pixel counts per ``(date, roi_id)`` for a clean run over ``count`` scenes.

    Derived from the stub reducer's arithmetic, independently of anything the
    loop wrote — so a doubled contribution shows up as a mismatch rather than
    being compared against an equally doubled expectation.
    """
    totals: dict[tuple["pd.Timestamp", str], int] = {}
    for index in range(count):
        for roi_id in _LOOP_ROIS:
            key = (_partial_date(index), roi_id)
            totals[key] = totals.get(key, 0) + index + 1
    return totals


def _actual_pixel_counts(loop: _LoopHarness) -> dict[tuple["pd.Timestamp", str], int]:
    daily = loop.collapsed()
    observed = daily[~daily["gap"]]
    return {
        (row.date, row.roi_id): int(row.no2_pixel_count)
        for row in observed.itertuples()
    }


# -- call order ---------------------------------------------------------------


def test_deletion_follows_the_manifest_write_in_every_batch(
    loop: _LoopHarness,
) -> None:
    """The half of ADR-36 that cannot be recovered from if it is wrong.

    Deleting before the manifest is written and then crashing loses the record
    that the scenes were ever fetched, with the files already gone.
    """
    loop.run(loop.make_scenes(4))

    batches = loop.batch_ops()
    assert len(batches) == 2
    for ops in batches:
        assert ops.index("delete") > ops.index("manifest")


def test_the_manifest_write_follows_the_partials_append(loop: _LoopHarness) -> None:
    # Recording a scene acquired before its partials are on disk means a crash
    # between the two loses the observation: resume skips a scene that was
    # never reduced.
    loop.run(loop.make_scenes(4))

    for ops in loop.batch_ops():
        assert ops.index("manifest") > ops.index("append")


def test_the_sweep_precedes_the_free_space_check(loop: _LoopHarness) -> None:
    # ADR-39: the sweep is often what makes the free-space check pass, so a
    # check that ran first would refuse batches that in fact fit.
    loop.run(loop.make_scenes(4))

    for ops in loop.batch_ops():
        assert ops.index("sweep") < ops.index("free_space")


def test_two_batches_repeat_the_full_sequence_without_interleaving(
    loop: _LoopHarness,
) -> None:
    loop.run(loop.make_scenes(4))

    # One unconditional presweep before the loop, then each batch's full
    # sequence with no interleaving between them.
    assert loop.ops == ["presweep", *_BATCH_SEQUENCE, *_BATCH_SEQUENCE]


def test_the_sequence_is_the_documented_one(loop: _LoopHarness) -> None:
    # Pinning the whole order in one place, so a reordering fails here with a
    # readable diff rather than only in the pairwise tests above.
    loop.run(loop.make_scenes(2))

    assert loop.ops == ["presweep", *_BATCH_SEQUENCE]


# -- crash state --------------------------------------------------------------


@pytest.mark.parametrize("step", _CRASHABLE_STEPS)
def test_resume_never_skips_a_scene_that_was_never_reduced(
    loop: _LoopHarness, step: str
) -> None:
    """Crash at every step in turn; the resumed run must still be complete.

    The invariant that matters is not "the crash was handled" but "no scene
    was silently dropped and none was counted twice" — asserted against
    arithmetic derived independently of what the loop wrote.
    """
    scenes = loop.make_scenes(4)
    loop.crash_before = step

    with pytest.raises(_InjectedCrash):
        loop.run(scenes)

    loop.crash_before = None
    loop.run(scenes)

    assert loop.manifest_ids() == {scene["id"] for scene in scenes}
    partials = loop.partials()
    assert not partials.duplicated(subset=["scene_name", "date", "roi_id"]).any()
    assert _actual_pixel_counts(loop) == _expected_pixel_counts(4)
    assert loop.files() == [], "every processed scene's file must be reclaimed"


def test_a_crash_during_download_leaves_nothing_recorded_and_deletes_nothing(
    loop: _LoopHarness,
) -> None:
    scenes = loop.make_scenes(4)
    loop.crash_before = "download"

    with pytest.raises(_InjectedCrash):
        loop.run(scenes)

    assert not loop.partials_path.exists(), "no partials before a batch completes"
    assert not loop.manifest_path.exists(), "no manifest before the partials"
    assert "delete" not in loop.ops, "nothing may be deleted before it is recorded"
    # The bytes that did land stay on disk: they are not in the manifest, so
    # they are work still owed, not an orphan.
    assert loop.files() == [scenes[0]["name"]]


def test_a_crash_between_the_partials_and_the_manifest_does_not_double_count(
    loop: _LoopHarness,
) -> None:
    """The worst moment to crash: the partials are durable, the record is not.

    Resume re-processes exactly those scenes, so the append must recognise its
    own earlier contribution. Scene 1 and scene 2 share a date across the batch
    boundary, which is where a doubled count would show.
    """
    scenes = loop.make_scenes(4)
    loop.crash_before = "manifest"

    with pytest.raises(_InjectedCrash):
        loop.run(scenes)

    assert len(loop.partials()) == 2 * len(_LOOP_ROIS), "batch 1's partials landed"
    assert loop.manifest_ids() == set(), "nothing was recorded as acquired"

    loop.crash_before = None
    loop.run(scenes)

    assert _actual_pixel_counts(loop) == _expected_pixel_counts(4)
    assert len(loop.partials()) == 4 * len(_LOOP_ROIS)


def test_a_crash_between_the_manifest_and_the_deletion_is_swept_on_resume(
    loop: _LoopHarness,
) -> None:
    scenes = loop.make_scenes(4)
    loop.crash_before = "delete"

    with pytest.raises(_InjectedCrash):
        loop.run(scenes)

    recorded = {scene["id"] for scene in scenes[:2]}
    assert loop.manifest_ids() == recorded
    assert loop.files() == sorted(scene["name"] for scene in scenes[:2])
    fetched_before = list(loop.fetched)

    loop.crash_before = None
    summary = loop.run(scenes)

    assert loop.fetched == fetched_before + [
        scene["name"] for scene in scenes[2:]
    ], "a recorded scene must never be downloaded again"


def test_a_crash_after_the_FINAL_batchs_manifest_write_is_still_swept(
    loop: _LoopHarness,
) -> None:
    """The regression test for the gap the multi-agent verifier found.

    The prior test crashes on batch 1 of 2, so batch 2's in-loop sweep still
    reclaims batch 1's orphaned files — it passes whether or not a pre-loop
    sweep exists, and so does not actually prove one is needed.

    Here the run is exactly ONE batch. A crash between its manifest write and
    its delete means every scene is already recorded, so on resume
    ``unacquired()`` returns nothing, ``plan_batches`` returns no batches, and
    the loop body — where the in-loop sweep lives — never executes. Only an
    UNCONDITIONAL sweep before the loop can ever reclaim these files. Fails
    against the code before that pre-loop sweep was added: the crashed
    scene's ``.nc`` files were left on disk forever, with no later run ever
    touching them again.
    """
    scenes = loop.make_scenes(2)
    loop.crash_before = "delete"

    with pytest.raises(_InjectedCrash):
        loop.run(scenes, batch_scenes=2)  # exactly one batch

    assert loop.manifest_ids() == {scene["id"] for scene in scenes}
    orphaned = sorted(scene["name"] for scene in scenes)
    assert loop.files() == orphaned, "the crash leaves both files behind"

    loop.crash_before = None
    summary = loop.run(scenes, batch_scenes=2)

    assert (
        summary["batches_planned"] == 0
    ), "nothing is pending — the bug's precondition"
    assert loop.files() == [], "the orphaned files must be gone after resume"
    assert summary["bytes_swept"] > 0, "the resume run must report reclaiming them"
    assert summary["scenes_already_acquired"] == 2
    assert summary["bytes_swept"] == 2 * _SCENE_BYTES
    assert loop.files() == []


# -- the free-space guard -----------------------------------------------------


def test_a_batch_that_will_not_fit_aborts_before_downloading(
    loop: _LoopHarness,
) -> None:
    """The guard exists to stop a 46-hour run filling the volume mid-transfer.

    Checking after the download would be no guard at all — the bytes it is
    protecting against are already on disk by then.
    """
    scenes = loop.make_scenes(4)

    with pytest.raises(OSError):
        loop.run(scenes, margin_gib=1_000_000)

    # presweep (unconditional, before the loop), then the in-loop sweep and
    # the guard that aborts before any bytes move.
    assert loop.ops == ["presweep", "sweep", "free_space"]
    assert loop.fetched == []
    assert loop.files() == []
    assert not loop.partials_path.exists()
    assert not loop.manifest_path.exists()


def test_a_requested_scene_that_never_arrives_is_neither_manifested_nor_counted(
    loop: _LoopHarness,
) -> None:
    # bulk_download survives a per-scene failure, so a scene can be requested
    # and simply not arrive. Manifesting it would make it permanently
    # invisible: unacquired keys on the manifest, never on file presence.
    scenes = loop.make_scenes(4)
    loop.absent = {scenes[1]["id"]}

    summary = loop.run(scenes)

    assert scenes[1]["id"] not in loop.manifest_ids()
    assert summary["scenes_downloaded"] == 3
    assert summary["scenes_deferred"] == 1
    assert scenes[1]["name"] not in set(loop.partials()["scene_name"])

    # Still pending, so a later run picks it up rather than losing it.
    loop.absent = set()
    resumed = loop.run(scenes)
    assert resumed["scenes_already_acquired"] == 3
    assert loop.manifest_ids() == {scene["id"] for scene in scenes}


def test_a_negative_margin_raises_even_when_nothing_is_pending(
    loop: _LoopHarness,
) -> None:
    # require_free_space only runs inside the per-batch loop, which never
    # executes on an empty scene list — so without eager validation this
    # silently accepted a negative margin instead of raising as documented.
    with pytest.raises(ValueError, match="free_space_margin_gib"):
        loop.run([], margin_gib=-1)


@pytest.mark.parametrize("rate", [0, -1])
def test_a_non_positive_rate_limit_raises_even_when_nothing_is_pending(
    loop: _LoopHarness, rate: int
) -> None:
    with pytest.raises(ValueError, match="rate_limit_per_hour"):
        acquisition.run_batch_loop(
            [],
            loop.dest,
            token_provider=loop._token,
            manifest_path=loop.manifest_path,
            partials_path=loop.partials_path,
            rois=_LOOP_ROIS,
            batch_scenes=2,
            free_space_margin_gib=0,
            rate_limit_per_hour=rate,
        )


# -- idempotency --------------------------------------------------------------


def test_a_second_run_over_the_same_scenes_downloads_nothing(
    loop: _LoopHarness,
) -> None:
    scenes = loop.make_scenes(4)
    first = loop.run(scenes)
    before = loop.collapsed()
    fetched_after_first = list(loop.fetched)
    ops_after_first = list(loop.ops)

    second = loop.run(scenes)

    assert first["scenes_downloaded"] == 4
    assert second["batches_planned"] == 0
    assert second["scenes_downloaded"] == 0
    assert second["scenes_already_acquired"] == 4
    assert loop.fetched == fetched_after_first
    # The loop body itself must not run again (nothing pending) — but the
    # unconditional presweep still fires exactly once, which is the fix for
    # the case where the prior run crashed after its last batch's manifest
    # write and left files only a presweep would ever reach.
    assert loop.ops == ops_after_first + [
        "presweep"
    ], "a no-op run must not enter the loop body, but must still presweep"
    assert loop.tokens == ["token-1"], "nothing pending, so nothing to authenticate"
    pd.testing.assert_frame_equal(loop.collapsed(), before)


def test_the_summary_accounts_for_every_key_on_a_clean_run(
    loop: _LoopHarness,
) -> None:
    # The prior tests only ever assert on a handful of SUMMARY_KEYS. This
    # pins the rest: batches_processed, scenes_requested, partial_rows and
    # bytes_freed — the disk-reclaim accounting the whole batching design
    # turns on.
    scenes = loop.make_scenes(4)  # batch_scenes default 2 -> 2 batches

    summary = loop.run(scenes)

    assert summary["batches_processed"] == 2
    assert summary["scenes_requested"] == 4
    assert summary["partial_rows_appended"] == 4 * len(_LOOP_ROIS)
    assert summary["bytes_freed"] == 4 * _SCENE_BYTES
    assert summary["bytes_swept"] == 0, "nothing crashed, so nothing to reclaim"
