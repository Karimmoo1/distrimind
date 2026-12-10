"""Frontend configuration sourced only from environment variables."""

from __future__ import annotations

import os


def api_base_url() -> str:
    """Return the FastAPI v1 base URL (no trailing slash)."""
    value = os.getenv("STREAMLIT_API_BASE_URL", "http://localhost:8000/api/v1")
    return value.rstrip("/")


def request_timeout() -> float:
    try:
        value = float(os.getenv("STREAMLIT_API_TIMEOUT_SECONDS", "30"))
    except ValueError:
        return 30.0
    return value if value > 0 else 30.0


def poll_interval() -> float:
    try:
        value = float(os.getenv("STREAMLIT_POLL_INTERVAL_SECONDS", "1"))
    except ValueError:
        return 1.0
    return value if 0 < value <= 30 else 1.0


def poll_timeout() -> float:
    try:
        value = float(os.getenv("STREAMLIT_POLL_TIMEOUT_SECONDS", "120"))
    except ValueError:
        return 120.0
    return value if value > 0 else 120.0
