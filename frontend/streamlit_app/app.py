"""Entry point: `streamlit run frontend/streamlit_app/app.py`.

All data comes from the FastAPI client; this console contains no business rules.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Streamlit sets the script directory as sys.path[0]; add the repository root so
# the shared `frontend` package imports work both locally and in tests.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import streamlit as st

from frontend.streamlit_app.api import DistriMinClient
from frontend.streamlit_app.screens.approvals import render_approvals
from frontend.streamlit_app.screens.auth import render_auth
from frontend.streamlit_app.screens.chat import render_chat
from frontend.streamlit_app.screens.dashboards import render_dashboards
from frontend.streamlit_app.screens.retailer import render_retailer
from frontend.streamlit_app.session import (
    can_view_analytics,
    current_user,
    get_client,
    is_manager,
    role,
)


def main() -> None:
    st.set_page_config(page_title="DistriMin Console", page_icon="📦", layout="wide")
    if not render_auth():
        return

    user = current_user() or {}
    st.sidebar.title("DistriMin")
    st.sidebar.caption(f"{user.get('email', '')} · {role() or ''}")
    options = ["Chat"]
    if is_manager():
        options.append("Approvals")
    if can_view_analytics():
        options.append("Dashboards")
    if role() == "retailer":
        options.append("Retailer")
    choice = st.sidebar.radio("Workspace", options)

    client: DistriMinClient = get_client()
    if choice == "Chat":
        render_chat(client)
    elif choice == "Approvals":
        render_approvals(client)
    elif choice == "Dashboards":
        render_dashboards(client)
    else:
        render_retailer(client)


if __name__ == "__main__":
    main()
