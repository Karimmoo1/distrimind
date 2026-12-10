"""Typed HTTP client for the single FastAPI contract used by both frontends."""

from __future__ import annotations

from typing import Any

import httpx

from frontend.streamlit_app.config import api_base_url, request_timeout


class ApiError(Exception):
    """Normalized backend error; never contains credentials."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details


class DistriMinClient:
    """Stateless request wrapper with an in-memory bearer token."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float | None = None,
        access_token: str | None = None,
    ) -> None:
        self.base_url = (base_url or api_base_url()).rstrip("/")
        self.timeout = timeout if timeout is not None else request_timeout()
        self.access_token = access_token

    def set_token(self, token: str | None) -> None:
        self.access_token = token

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        authenticated: bool = True,
    ) -> Any:
        headers: dict[str, str] = {"Accept": "application/json"}
        if authenticated:
            if not self.access_token:
                raise ApiError("Please sign in before making this request", code="UNAUTHENTICATED")
            headers["Authorization"] = f"Bearer {self.access_token}"
        cleaned_params = {
            key: value for key, value in (params or {}).items() if value is not None
        }
        url = f"{self.base_url}{path}"
        try:
            response = httpx.request(
                method,
                url,
                json=json,
                params=cleaned_params,
                headers=headers,
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise ApiError(f"Cannot reach the API: {exc}", code="NETWORK_ERROR") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise ApiError(
                f"API returned invalid JSON (HTTP {response.status_code})",
                status_code=response.status_code,
            ) from exc

        if response.status_code >= 400:
            error = payload.get("error") if isinstance(payload, dict) else None
            error = error if isinstance(error, dict) else {}
            raise ApiError(
                str(error.get("message") or f"API error ({response.status_code})"),
                status_code=response.status_code,
                code=str(error.get("code") or "API_ERROR"),
                details=error.get("details"),
            )
        if not isinstance(payload, dict) or "data" not in payload:
            raise ApiError("API response did not contain a data envelope", status_code=response.status_code)
        return payload["data"]

    def login(self, email: str, password: str) -> dict[str, Any]:
        data = self._request(
            "POST", "/auth/login", json={"email": email, "password": password}, authenticated=False
        )
        self.set_token(str(data["access_token"]))
        return data

    def signup(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/auth/signup", json=payload, authenticated=False)

    def me(self) -> dict[str, Any]:
        return self._request("GET", "/auth/me")

    def logout(self, refresh_token: str | None = None) -> None:
        if refresh_token:
            self._request("POST", "/auth/logout", json={"refresh_token": refresh_token})
        self.set_token(None)

    # Chat -----------------------------------------------------------------
    def list_conversations(self, page: int = 1, page_size: int = 50) -> dict[str, Any]:
        return self._request(
            "GET", "/chat/conversations", params={"page": page, "page_size": page_size}
        )

    def create_conversation(
        self, title: str, mode: str, agent_slug: str | None = None
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/chat/conversations",
            json={"title": title, "mode": mode, "agent_slug": agent_slug},
        )

    def rename_conversation(self, conversation_id: str, title: str) -> dict[str, Any]:
        return self._request(
            "PATCH", f"/chat/conversations/{conversation_id}", json={"title": title}
        )

    def delete_conversation(self, conversation_id: str) -> dict[str, Any]:
        return self._request("DELETE", f"/chat/conversations/{conversation_id}")

    def list_messages(self, conversation_id: str, limit: int = 200) -> list[dict[str, Any]]:
        return self._request(
            "GET", f"/chat/conversations/{conversation_id}/messages", params={"limit": limit}
        )

    def send_message(
        self, conversation_id: str, content: str, *, mode: str, agent_slug: str | None = None
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/chat/conversations/{conversation_id}/messages",
            json={"content": content, "mode": mode, "agent_slug": agent_slug},
        )

    def run_execution(self, execution_id: str) -> dict[str, Any]:
        return self._request("POST", f"/chat/executions/{execution_id}/run")

    def get_execution(self, execution_id: str) -> dict[str, Any]:
        return self._request("GET", f"/chat/executions/{execution_id}")

    # Approvals -------------------------------------------------------------
    def list_approvals(self, status: str | None = None) -> dict[str, Any]:
        return self._request("GET", "/approvals", params={"status": status})

    def approve(self, approval_id: str, reason: str | None = None) -> dict[str, Any]:
        return self._request(
            "POST", f"/approvals/{approval_id}/approve", json={"reason": reason}
        )

    def reject(self, approval_id: str, reason: str) -> dict[str, Any]:
        return self._request("POST", f"/approvals/{approval_id}/reject", json={"reason": reason})

    # Agents & business data ------------------------------------------------
    def ask_agent(
        self, slug: str, question: str, metadata: dict[str, str] | None = None
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/agents/{slug}/ask",
            json={"question": question, "metadata": metadata or {}},
        )

    def business(self, resource: str, **params: Any) -> Any:
        return self._request("GET", f"/business/{resource}", params=params)
