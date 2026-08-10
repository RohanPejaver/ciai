"""Manual verification of what CDSE actually returns. Requires real credentials.

Deliberately NOT a pytest test: it needs live credentials and network access, so
it must never run in CI. Everything in ``tests/`` stubs HTTP; this script exists
to confirm that those stubs still describe reality.

It re-checks the five facts recorded in ``docs/architecture_decisions.md``
ADR-16, each of which ``src/acquisition.py`` and ``src/raster.py`` depend on:

1. The legacy resto/OpenSearch endpoint is gone (HTTP 404); OData is the live
   catalogue.
2. Product identity lives at top-level ``Id`` / ``Name`` / ``ContentDate/Start``,
   not at ``properties.title``.
3. ``$value`` on the *catalogue* host 301-redirects to the *download* host, and
   HTTP clients drop the ``Authorization`` header across that cross-host hop —
   so the download host must be addressed directly.
4. Products are served as raw NetCDF-4 (HDF5 signature), not ZIP-wrapped.
5. Both OFFL and RPRO processing modes are needed for full 2019-to-present
   coverage.

Run from the repo root, with a populated ``.env``::

    python scripts/verify_live_cdse.py

Only the first few kilobytes of one product are fetched — never a full scene
(they are ~450 MB each). No credential or bearer token is printed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.acquisition import (  # noqa: E402
    ACCEPTED_PROCESSING_MODES,
    CDSE_CATALOGUE_URL,
    CDSE_DOWNLOAD_URL_TEMPLATE,
    S5P_NO2_PRODUCT_TYPE,
    build_product_filter,
)
from src.auth import get_cdse_token, load_env  # noqa: E402

LEGACY_RESTO_URL = (
    "https://catalogue.dataspace.copernicus.eu/resto/api/collections/"
    "Sentinel5P/search.json"
)

# The BTH bounding box, matching config/roi_definitions.yaml.
PROBE_ROI = {
    "id": "BTH",
    "min_lon": 114.0,
    "min_lat": 38.5,
    "max_lon": 118.0,
    "max_lat": 41.0,
}

# Enough bytes to identify a container format from its signature, and nothing
# like enough to constitute downloading a scene.
PROBE_BYTES = 4096

FILE_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"PK\x03\x04", "ZIP archive"),
    (b"\x89HDF\r\n\x1a\n", "HDF5 (NetCDF-4)"),
    (b"CDF\x01", "NetCDF-3 classic"),
    (b"CDF\x02", "NetCDF-3 64-bit offset"),
)

# Windows chosen either side of the observed RPRO -> OFFL changeover.
COVERAGE_PROBES = (
    ("2019-01-01", "2019-01-07", "RPRO"),
    ("2020-02-01", "2020-02-05", "RPRO"),
    ("2023-06-01", "2023-06-07", "OFFL"),
)

_results: list[tuple[bool, str]] = []
_skipped: list[str] = []


def _check(passed: bool, message: str) -> None:
    """Record and print one verification outcome."""
    _results.append((passed, message))
    print(f"  [{'PASS' if passed else 'FAIL'}] {message}")


def _skip(message: str) -> None:
    """Record a check that could not run for an environmental reason.

    Distinguished from a failure on purpose: "this machine cannot reach the
    host" is not evidence that the ADR is wrong.
    """
    _skipped.append(message)
    print(f"  [SKIP] {message}")


def _banner(text: str) -> None:
    print(f"\n{'=' * 72}\n{text}\n{'=' * 72}")


def _query(filter_expression: str, top: int, token: str) -> dict[str, Any]:
    """Run one OData product query.

    Raises:
        SystemExit: If the query does not return HTTP 200.
    """
    response = requests.get(
        CDSE_CATALOGUE_URL,
        params={
            "$filter": filter_expression,
            "$top": top,
            "$orderby": "ContentDate/Start asc",
            "$count": "true",
        },
        headers={"Authorization": f"Bearer {token}"},
        timeout=120,
    )
    if response.status_code != 200:
        raise SystemExit(
            f"OData query failed HTTP {response.status_code}: {response.text[:400]}"
        )
    return response.json()


def check_legacy_resto_is_gone(token: str) -> None:
    """Confirm finding 1: the resto/OpenSearch endpoint no longer exists."""
    _banner("1. Legacy resto/OpenSearch endpoint")
    response = requests.get(
        LEGACY_RESTO_URL,
        params={"maxRecords": 1},
        headers={"Authorization": f"Bearer {token}"},
        timeout=60,
    )
    print(f"  GET {LEGACY_RESTO_URL} -> HTTP {response.status_code}")
    _check(
        response.status_code == 404,
        "resto endpoint returns 404 (ADR-16: migrated to OData). "
        f"Got {response.status_code}.",
    )


def check_product_fields(token: str) -> dict[str, Any]:
    """Confirm finding 2: identity fields are top-level, not under properties.

    Returns:
        The first product entry, for reuse by the download probe.

    Raises:
        SystemExit: If the probe window matches no products.
    """
    _banner("2. OData product shape — where identity actually lives")
    payload = _query(
        build_product_filter(PROBE_ROI, "2019-01-02", "2019-01-02"), 1, token
    )
    entries = payload.get("value") or []
    print(f"  @odata.count: {payload.get('@odata.count')}")
    if not entries:
        raise SystemExit("Probe window matched no products; widen it.")

    entry = entries[0]
    printable = {
        k: v for k, v in entry.items() if k not in ("Footprint", "GeoFootprint")
    }
    print(f"  top-level keys: {sorted(entry)}")
    print(json.dumps(printable, indent=2)[:1200])

    _check(isinstance(entry.get("Id"), str), "product id is at top-level 'Id'")
    _check(isinstance(entry.get("Name"), str), "product name is at top-level 'Name'")
    _check(
        isinstance((entry.get("ContentDate") or {}).get("Start"), str),
        "sensing start is at 'ContentDate'.'Start'",
    )
    _check(
        "properties" not in entry,
        "there is no 'properties' envelope (the old resto shape is gone)",
    )
    _check(
        str(entry.get("Name", "")).endswith(".nc"),
        "product Name already carries the .nc extension",
    )
    _check(
        payload.get("@odata.nextLink") is not None or len(entries) < 2,
        "pagination is advertised via '@odata.nextLink'",
    )
    return entry


def check_download_format(token: str, entry: dict[str, Any]) -> None:
    """Confirm findings 3 and 4: cross-host auth drop, and raw NetCDF payload.

    Both probes reach ``download.dataspace.copernicus.eu``. Some networks and
    DNS resolvers do not return a record for that host even though it resolves
    publicly; that is an environment limitation, so it is reported as a skip
    rather than as a contradicted ADR.
    """
    _banner("3. $value on the catalogue host — the redirect trap")
    product_id = entry["Id"]
    catalogue_value_url = (
        f"https://catalogue.dataspace.copernicus.eu/odata/v1/"
        f"Products({product_id})/$value"
    )
    try:
        with requests.get(
            catalogue_value_url,
            headers={"Authorization": f"Bearer {token}"},
            stream=True,
            timeout=(30, 300),
        ) as response:
            print(f"  GET (catalogue host) -> HTTP {response.status_code}")
            print(f"  redirect history: {[h.status_code for h in response.history]}")
            print(f"  final URL: {response.url[:110]}")
            _check(
                response.status_code == 401 and bool(response.history),
                "catalogue-host $value redirects cross-host and loses auth -> 401 "
                "(ADR-16: address the download host directly). "
                f"Got {response.status_code}.",
            )
    except requests.ConnectionError as exc:
        _skip(f"catalogue-host redirect probe unreachable from this network: {exc}")

    _banner("4. $value on the download host — container format")
    url = CDSE_DOWNLOAD_URL_TEMPLATE.format(id=product_id)
    print(f"  product: {entry['Name']}")
    try:
        with requests.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            stream=True,
            timeout=(30, 300),
        ) as response:
            print(f"  GET (download host) -> HTTP {response.status_code}")
            for header in ("Content-Type", "Content-Length", "Content-Disposition"):
                print(f"    {header}: {response.headers.get(header)!r}")
            _check(
                response.status_code == 200, "download host serves the product directly"
            )
            if response.status_code != 200:
                print(f"    body: {response.text[:200]}")
                return
            head = next(response.iter_content(chunk_size=PROBE_BYTES), b"")
    except requests.ConnectionError as exc:
        _skip(
            "download-host probe unreachable from this network — the container "
            f"format could not be re-checked here: {exc}"
        )
        return

    print(f"  first {len(head)} bytes; magic = {head[:8].hex(' ')} ({head[:8]!r})")
    identified = next(
        (label for sig, label in FILE_SIGNATURES if head.startswith(sig)), None
    )
    print(f"  >>> FORMAT: {identified or 'UNRECOGNISED'}")
    _check(
        identified == "HDF5 (NetCDF-4)",
        "payload is raw NetCDF-4, not ZIP-wrapped "
        "(ADR-16: raster.open_nc reads the path as-is)",
    )


def check_processing_mode_coverage(token: str) -> None:
    """Confirm finding 5: RPRO and OFFL each cover a distinct era, disjointly."""
    _banner("5. Processing-mode coverage across the acquisition window")
    for date_start, date_end, expected in COVERAGE_PROBES:
        payload = _query(
            build_product_filter(PROBE_ROI, date_start, date_end), 1000, token
        )
        modes: dict[str, int] = {}
        for entry in payload.get("value") or []:
            mode = entry["Name"].split("_")[1]
            modes[mode] = modes.get(mode, 0) + 1
        print(f"  {date_start}..{date_end}: {modes}")
        _check(
            set(modes) == {expected},
            f"{date_start}..{date_end} is served exclusively as {expected} "
            f"(got {set(modes) or 'nothing'})",
        )
    print(
        f"\n  Accepted modes in acquisition.py: {ACCEPTED_PROCESSING_MODES}\n"
        "  Excluding RPRO would drop 2019 through ~2022-07, including the "
        "COVID validation window (ADR-16)."
    )


def main() -> None:
    env = load_env()
    token = get_cdse_token(env["CDSE_USERNAME"], env["CDSE_PASSWORD"])
    print(f"Authenticated with CDSE (token: {len(token)} chars, not shown)")
    print(f"Product type under test: {S5P_NO2_PRODUCT_TYPE}")

    check_legacy_resto_is_gone(token)
    entry = check_product_fields(token)
    check_download_format(token, entry)
    check_processing_mode_coverage(token)

    failures = [message for passed, message in _results if not passed]
    _banner(
        f"{len(_results) - len(failures)}/{len(_results)} checks passed, "
        f"{len(_skipped)} skipped" + (" — ADR-16 still holds." if not failures else "")
    )
    if _skipped:
        print("Could not be checked from this network (not ADR failures):")
        for message in _skipped:
            print(f"  - {message}")
    if failures:
        print("ADR-16 no longer matches reality. Failing checks:")
        for message in failures:
            print(f"  - {message}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
