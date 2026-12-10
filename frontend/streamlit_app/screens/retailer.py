"""Retailer-facing product, order and purchase-history views."""

from __future__ import annotations

import streamlit as st

from frontend.streamlit_app.api import DistriMinClient
from frontend.streamlit_app.components import show_error, to_frame


def render_retailer(client: DistriMinClient) -> None:
    st.header("Retailer workspace")
    question = st.chat_input("Ask about products, policies, purchase history or orders")
    if question:
        try:
            answer = client.ask_agent("retailer", question)
            st.markdown(str(answer.get("answer", "")))
            citations = answer.get("citations") or []
            if citations:
                with st.expander("Sources"):
                    for citation in citations:
                        st.markdown(
                            f"- {citation.get('title', 'Source')}: {citation.get('excerpt', '')}"
                        )
        except Exception as exc:
            show_error(exc)

    st.subheader("My orders")
    try:
        orders = client.business("orders", limit=50)
        frame = to_frame(orders)
        if frame.empty:
            st.info("No orders available for this account.")
        else:
            st.dataframe(frame, use_container_width=True, hide_index=True)
    except Exception as exc:
        show_error(exc)

    st.subheader("Purchase history")
    try:
        sales = client.business("sales", limit=100)
        frame = to_frame(sales)
        if frame.empty:
            st.info("No sales history available for this account.")
        else:
            st.dataframe(frame, use_container_width=True, hide_index=True)
    except Exception as exc:
        show_error(exc)
