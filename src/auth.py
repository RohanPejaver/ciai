"""Authentication for CDSE, Google Earth Engine, and CDS APIs.

Credentials come from ``.env`` via ``python-dotenv``; no notebook hardcodes
them (see ``docs/configuration.md``). Nothing in this module logs, echoes, or
embeds a credential in an exception message.
"""

from __future__ import annotations

import os

import cdsapi
import ee
import requests
from dotenv import load_dotenv

CDSE_TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/"
    "protocol/openid-connect/token"
)

CDS_API_URL = "https://cds.climate.copernicus.eu/api"

# GEE_PROJECT is deliberately absent: no pipeline module calls Earth Engine
# (acquisition goes through CDSE, wind through CDS), so requiring it would block
# setup on a credential nothing consumes. get_gee_client still reads it from the
# environment if a GEE-backed step is ever added — see ADR-17.
REQUIRED_ENV_VARS = ("CDSE_USERNAME", "CDSE_PASSWORD", "CDS_API_KEY")

OPTIONAL_ENV_VARS = ("GEE_PROJECT",)

# CDSE's token endpoint is a Keycloak public client; the id is fixed and public,
# not a secret.
CDSE_CLIENT_ID = "cdse-public"

_TOKEN_REQUEST_TIMEOUT_SECONDS = 30


def load_env() -> dict[str, str]:
    """Load and validate all required environment variables.

    Reads ``.env`` if present, without overriding variables already set in the
    process environment. A variable that is present but empty is treated as
    missing, since a blank ``.env`` line is the common setup mistake.

    Returns:
        Dict of the four required credential values, keyed by variable name.

    Raises:
        EnvironmentError: Naming the first missing key, in the declaration
            order of :data:`REQUIRED_ENV_VARS`.
    """
    load_dotenv()
    values: dict[str, str] = {}
    for key in REQUIRED_ENV_VARS:
        value = os.environ.get(key, "").strip()
        if not value:
            raise EnvironmentError(
                f"Missing required environment variable: {key}. "
                "Copy .env.example to .env and fill it in."
            )
        values[key] = value
    return values


def get_cdse_token(username: str, password: str) -> str:
    """POST to the CDSE OAuth2 endpoint and return a bearer token.

    The returned token is short-lived (on the order of minutes). Callers that
    run longer than that — notably ``acquisition.bulk_download``, which spans
    hours — must re-authenticate rather than hold this value.

    Args:
        username: CDSE account username.
        password: CDSE account password. Never included in raised errors.

    Returns:
        The bearer token string.

    Raises:
        RuntimeError: On any authentication or transport failure. The message
            distinguishes bad credentials from a transient service problem so
            callers can tell what is worth retrying, and never contains the
            password.
    """
    try:
        response = requests.post(
            CDSE_TOKEN_URL,
            data={
                "client_id": CDSE_CLIENT_ID,
                "username": username,
                "password": password,
                "grant_type": "password",
            },
            timeout=_TOKEN_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise RuntimeError(
            f"CDSE authentication request failed (transient, retryable): {exc}"
        ) from exc

    if response.status_code == 401:
        raise RuntimeError(
            "CDSE authentication failed: invalid username or password "
            "(HTTP 401). Check CDSE_USERNAME and CDSE_PASSWORD in .env. "
            "Not retryable."
        )
    if response.status_code >= 500 or response.status_code == 429:
        raise RuntimeError(
            f"CDSE authentication unavailable (HTTP {response.status_code}): "
            "service error or rate limit. Transient, retryable."
        )
    if response.status_code != 200:
        raise RuntimeError(
            f"CDSE authentication failed with HTTP {response.status_code}."
        )

    try:
        token = response.json()["access_token"]
    except (ValueError, KeyError) as exc:
        raise RuntimeError(
            "CDSE returned HTTP 200 without an access_token field; the token "
            "endpoint contract may have changed."
        ) from exc

    if not isinstance(token, str) or not token:
        raise RuntimeError("CDSE returned an empty access_token.")
    return token


def get_gee_client(project: str) -> None:
    """Initialize Google Earth Engine with the given project ID.

    Reserved capability: no pipeline module currently calls Earth Engine
    (acquisition goes through CDSE, wind through CDS). Kept so a GEE-backed
    step can be added without a Phase 0 change — but ``GEE_PROJECT`` is not a
    required environment variable, so callers must supply the project id
    themselves rather than expecting :func:`load_env` to return one (ADR-17).

    Args:
        project: Google Cloud project ID registered for Earth Engine use.

    Raises:
        RuntimeError: If authentication or initialization fails.
    """
    try:
        ee.Authenticate()
        ee.Initialize(project=project)
    except Exception as exc:
        raise RuntimeError(
            f"Google Earth Engine initialization failed for project "
            f"{project!r}: {exc}"
        ) from exc


def get_cds_client(api_key: str) -> cdsapi.Client:
    """Return a configured CDS API client.

    Constructing the client does not contact the server, so an invalid key or
    an unaccepted ERA5 licence surfaces on the first request, not here. Phase 0
    verification must therefore make a real call, not just build the client.

    Args:
        api_key: Copernicus Climate Data Store personal access token.

    Returns:
        A ``cdsapi.Client`` bound to the CDS API endpoint.

    Raises:
        RuntimeError: If the client cannot be constructed.
    """
    try:
        return cdsapi.Client(url=CDS_API_URL, key=api_key)
    except Exception as exc:
        raise RuntimeError(f"Could not construct the CDS API client: {exc}") from exc
