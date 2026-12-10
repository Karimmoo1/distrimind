"""Streamlit session-state helpers for authentication and client reuse."""

from __future__ import annotations

from typing import Any

import streamlit as st

from frontend.streamlit_app.api import DistriMinClient


def get_client() -> DistriMinClient:
    if "api_client" not in st.session_state:
        st.session_state["api_client"] = DistriMinClient()
    return st.session_state["api_client"]


def set_session(tokens: dict[str, Any], user: dict[str, Any]) -> None:
    client = get_client()
    client.set_token(str(tokens["access_token"]))
    st.session_state["refresh_token"] = tokens.get("refresh_token")
    st.session_state["user"] = user


def clear_session() -> None:
    client = get_client()
    client.set_token(None)
    st.session_state.pop("refresh_token", None)
    st.session_state.pop("user", None)
    st.session_state.pop("conversation_id", None)


def current_user() -> dict[str, Any] | None:
    return st.session_state.get("user")


def role() -> str | None:
    user = current_user()
    if not user:
        return None
    value = user.get("role")
    return value.value if hasattr(value, "value") else str(value)


def is_manager() -> bool:
    return role() == "manager"


def can_view_analytics() -> bool:
    return role() in {"manager", "sales_rep"}
