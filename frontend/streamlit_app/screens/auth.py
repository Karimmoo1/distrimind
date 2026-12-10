"""Login and retailer registration screens backed by the public auth endpoints."""

from __future__ import annotations

import streamlit as st

from frontend.streamlit_app.api import ApiError
from frontend.streamlit_app.components import show_error
from frontend.streamlit_app.session import current_user, get_client, set_session


def _complete_login(email: str, password: str) -> None:
    client = get_client()
    tokens = client.login(email, password)
    user = client.me()
    set_session(tokens, user)
    st.rerun()


def render_auth() -> bool:
    """Render auth screens; return True only when a session is available."""
    if current_user():
        return True

    st.title("DistriMin Manager Console")
    st.caption("Sign in with the same account used by the FastAPI backend.")
    login_tab, signup_tab = st.tabs(["Sign in", "Retailer registration"])

    with login_tab:
        with st.form("login-form", clear_on_submit=False):
            email = st.text_input("Email", key="login-email")
            password = st.text_input("Password", type="password", key="login-password")
            submitted = st.form_submit_button("Sign in", use_container_width=True)
        if submitted:
            try:
                _complete_login(email.strip(), password)
            except Exception as exc:
                show_error(exc)

    with signup_tab:
        with st.form("signup-form", clear_on_submit=False):
            business_name = st.text_input("Business name", key="signup-business")
            signup_email = st.text_input("Email", key="signup-email")
            full_name = st.text_input("Full name", key="signup-name")
            new_password = st.text_input(
                "Password (at least 12 characters)", type="password", key="signup-password"
            )
            submitted = st.form_submit_button("Create retailer account", use_container_width=True)
        if submitted:
            try:
                get_client().signup(
                    {
                        "email": signup_email.strip(),
                        "password": new_password,
                        "full_name": full_name.strip(),
                        "business_name": business_name.strip(),
                    }
                )
                _complete_login(signup_email.strip(), new_password)
            except ApiError as exc:
                show_error(exc)
            except Exception as exc:
                show_error(exc)
    return False
