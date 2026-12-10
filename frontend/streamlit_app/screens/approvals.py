"""Manager approval inbox backed by the approval APIs."""

from __future__ import annotations

import streamlit as st

from frontend.streamlit_app.api import DistriMinClient
from frontend.streamlit_app.components import show_error, to_frame
from frontend.streamlit_app.session import is_manager


def render_approvals(client: DistriMinClient) -> None:
    st.header("Approvals")
    if not is_manager():
        st.info("Only managers can review approval requests.")
        return

    status = st.selectbox(
        "Status", ["all", "pending", "approved", "rejected", "expired"], key="approval-status"
    )
    try:
        data = client.list_approvals(None if status == "all" else status)
    except Exception as exc:
        show_error(exc)
        return

    frame = to_frame(data.get("items", []))
    if frame.empty:
        st.success("No approval requests match this filter.")
        return
    st.dataframe(frame, use_container_width=True, hide_index=True)

    approval_id = st.selectbox(
        "Select request", options=[str(value) for value in frame["id"]], key="approval-selector"
    )
    reason = st.text_area("Decision reason", key="approval-reason")
    approve_col, reject_col = st.columns(2)
    with approve_col:
        if st.button("Approve", type="primary", use_container_width=True):
            try:
                client.approve(approval_id, reason or None)
                st.success("Approval recorded; the execution has been resumed.")
                st.rerun()
            except Exception as exc:
                show_error(exc)
    with reject_col:
        if st.button("Reject", use_container_width=True):
            if not reason.strip():
                st.warning("A reason is required to reject.")
            else:
                try:
                    client.reject(approval_id, reason.strip())
                    st.success("Request rejected.")
                    st.rerun()
                except Exception as exc:
                    show_error(exc)
