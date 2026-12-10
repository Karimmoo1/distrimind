"""Reusable, logic-free presentation helpers for the Streamlit console."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from frontend.streamlit_app.api import ApiError


def show_error(exc: Exception) -> None:
    if isinstance(exc, ApiError):
        st.error(f"{exc.code}: {exc.message}")
    else:
        st.error(str(exc))


def to_frame(rows: list[dict[str, Any]] | Any) -> pd.DataFrame:
    if not isinstance(rows, list):
        return pd.DataFrame()
    return pd.DataFrame(rows)


def render_table(rows: list[dict[str, Any]] | Any, *, empty: str = "No records available.") -> None:
    frame = to_frame(rows)
    if frame.empty:
        st.info(empty)
        return
    st.dataframe(frame, use_container_width=True, hide_index=True)


def metric_cards(items: dict[str, Any]) -> None:
    columns = st.columns(len(items))
    for column, (label, value) in zip(columns, items.items()):
        column.metric(label, value)


def bar_chart(frame: pd.DataFrame, *, label: str, value: str, title: str) -> None:
    if frame.empty or label not in frame or value not in frame:
        st.info(f"No data available for {title.lower()}.")
        return
    chart = frame[[label, value]].copy()
    chart[value] = pd.to_numeric(chart[value], errors="coerce").fillna(0)
    st.bar_chart(chart.set_index(label), use_container_width=True)
