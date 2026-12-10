"""Contract-level tests for the Streamlit console (no live backend required)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from frontend.streamlit_app import config
from frontend.streamlit_app.api import ApiError, DistriMinClient

APP_PATH = REPO_ROOT / "frontend" / "streamlit_app" / "app.py"


class FakeResponse:
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload


def test_environment_driven_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STREAMLIT_API_BASE_URL", "http://api.test/api/v1/")
    monkeypatch.setenv("STREAMLIT_API_TIMEOUT_SECONDS", "7.5")
    monkeypatch.setenv("STREAMLIT_POLL_INTERVAL_SECONDS", "2")
    monkeypatch.setenv("STREAMLIT_POLL_TIMEOUT_SECONDS", "45")
    assert config.api_base_url() == "http://api.test/api/v1"
    assert config.request_timeout() == 7.5
    assert config.poll_interval() == 2.0
    assert config.poll_timeout() == 45.0


def test_client_login_sets_bearer_token(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        calls.append({"method": method, "url": url, **kwargs})
        if url.endswith("/auth/login"):
            return FakeResponse(
                200,
                {
                    "data": {
                        "access_token": "access-1",
                        "refresh_token": "refresh-1",
                        "token_type": "bearer",
                        "expires_in": 1800,
                    },
                    "meta": {},
                },
            )
        return FakeResponse(200, {"data": {"id": "user-1", "role": "manager"}, "meta": {}})

    monkeypatch.setattr("httpx.request", fake_request)
    client = DistriMinClient("http://api.test/api/v1")
    tokens = client.login("manager@example.test", "DemoPassw0rd!2024")
    assert tokens["access_token"] == "access-1"
    assert client.me()["role"] == "manager"
    assert calls[0]["json"] == {
        "email": "manager@example.test",
        "password": "DemoPassw0rd!2024",
    }
    assert calls[1]["headers"]["Authorization"] == "Bearer access-1"


def test_client_normalizes_error_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        return FakeResponse(
            403,
            {"error": {"code": "FORBIDDEN", "message": "Not allowed", "details": None}},
        )

    monkeypatch.setattr("httpx.request", fake_request)
    client = DistriMinClient("http://api.test/api/v1", access_token="token")
    with pytest.raises(ApiError) as exc:
        client.approve("approval-1")
    assert exc.value.status_code == 403
    assert exc.value.code == "FORBIDDEN"
    assert exc.value.message == "Not allowed"


def test_streamlit_app_renders_auth_gate() -> None:
    at = AppTest.from_file(str(APP_PATH))
    at.run(timeout=30)
    assert not at.exception, [item.value for item in at.exception]
    assert any(title.value == "DistriMin Manager Console" for title in at.title)
