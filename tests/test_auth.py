"""Tests for src/auth.py. No network calls: the CDSE token endpoint is stubbed.

Every test that exercises load_env neutralises load_dotenv first. Without
that, a real .env on disk repopulates variables the test just deleted, and the
suite's result depends on the developer's local credential file.
"""

from __future__ import annotations

from typing import Any

import pytest
import requests

from src import auth
from src.auth import get_cdse_token, load_env

CREDENTIALS = {
    "CDSE_USERNAME": "user",
    "CDSE_PASSWORD": "s3cret-pw",
    "CDS_API_KEY": "key",
}


@pytest.fixture(autouse=True)
def isolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Detach the process environment from any real .env file."""
    monkeypatch.setattr(auth, "load_dotenv", lambda *a, **k: False)
    for key in (*auth.REQUIRED_ENV_VARS, *auth.OPTIONAL_ENV_VARS):
        monkeypatch.delenv(key, raising=False)


class _StubResponse:
    def __init__(self, status_code: int, payload: Any = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("no JSON body")
        return self._payload


def _stub_post(monkeypatch: pytest.MonkeyPatch, response: _StubResponse) -> None:
    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: response)


# --- load_env ----------------------------------------------------------------


def test_load_env_returns_all_values(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in CREDENTIALS.items():
        monkeypatch.setenv(key, value)
    assert load_env() == CREDENTIALS


def test_load_env_succeeds_without_the_optional_gee_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Nothing calls Earth Engine, so setup must not block on it (ADR-17).
    for key, value in CREDENTIALS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("GEE_PROJECT", raising=False)

    assert "GEE_PROJECT" not in load_env()
    assert "GEE_PROJECT" not in auth.REQUIRED_ENV_VARS
    assert "GEE_PROJECT" in auth.OPTIONAL_ENV_VARS


def test_load_env_omits_optional_vars_even_when_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key, value in CREDENTIALS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("GEE_PROJECT", "some-project")

    assert load_env() == CREDENTIALS


@pytest.mark.parametrize("missing", list(CREDENTIALS))
def test_load_env_raises_naming_the_missing_var(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    for key, value in CREDENTIALS.items():
        if key != missing:
            monkeypatch.setenv(key, value)
    with pytest.raises(EnvironmentError, match=missing):
        load_env()


def test_load_env_treats_blank_value_as_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A blank `.env` line is the common setup mistake; it must not pass as set.
    for key, value in CREDENTIALS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("CDS_API_KEY", "   ")
    with pytest.raises(EnvironmentError, match="CDS_API_KEY"):
        load_env()


def test_load_env_reports_the_first_missing_var(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # All four absent: the error names the first in declaration order.
    with pytest.raises(EnvironmentError, match=auth.REQUIRED_ENV_VARS[0]):
        load_env()


# --- get_cdse_token ----------------------------------------------------------


def test_returns_token_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_post(monkeypatch, _StubResponse(200, {"access_token": "tok-123"}))
    assert get_cdse_token("user", "pw") == "tok-123"


def test_401_is_reported_as_not_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_post(monkeypatch, _StubResponse(401, text="invalid_grant"))
    with pytest.raises(RuntimeError, match="Not retryable"):
        get_cdse_token("user", "pw")


@pytest.mark.parametrize("status", [429, 500, 503])
def test_transient_statuses_are_reported_as_retryable(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    _stub_post(monkeypatch, _StubResponse(status))
    with pytest.raises(RuntimeError, match="retryable"):
        get_cdse_token("user", "pw")


def test_network_failure_is_wrapped_as_runtime_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise(*args: Any, **kwargs: Any) -> None:
        raise requests.ConnectionError("dns failure")

    monkeypatch.setattr(auth.requests, "post", _raise)
    with pytest.raises(RuntimeError, match="retryable"):
        get_cdse_token("user", "pw")


def test_200_without_access_token_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_post(monkeypatch, _StubResponse(200, {"unexpected": "shape"}))
    with pytest.raises(RuntimeError, match="access_token"):
        get_cdse_token("user", "pw")


def test_empty_access_token_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_post(monkeypatch, _StubResponse(200, {"access_token": ""}))
    with pytest.raises(RuntimeError, match="empty access_token"):
        get_cdse_token("user", "pw")


@pytest.mark.parametrize("status", [401, 429, 500])
def test_password_never_appears_in_error_message(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    # Notebook tracebacks are pasted into issues and shared screens.
    password = "s3cret-pw"
    _stub_post(monkeypatch, _StubResponse(status, text=f"rejected {password}"))
    with pytest.raises(RuntimeError) as excinfo:
        get_cdse_token("user", password)
    assert password not in str(excinfo.value)
