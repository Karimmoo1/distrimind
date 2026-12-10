"""Conversation UI: history, agent mode selection, execution and status polling."""

from __future__ import annotations

import time
from typing import Any

import streamlit as st

from frontend.streamlit_app.api import DistriMinClient
from frontend.streamlit_app.components import show_error
from frontend.streamlit_app.config import poll_interval, poll_timeout
from frontend.streamlit_app.session import clear_session

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
AGENTS = ["forecasting", "inventory", "routing", "pricing", "retailer"]


def _refresh_conversations(client: DistriMinClient) -> list[dict[str, Any]]:
    data = client.list_conversations()
    return list(data.get("items", []))


def _selected_conversation(conversations: list[dict[str, Any]]) -> str | None:
    if not conversations:
        return None
    labels = {str(item["id"]): str(item.get("title", "Untitled")) for item in conversations}
    selected = st.selectbox(
        "Conversation",
        options=list(labels.keys()),
        format_func=lambda value: labels[value],
        key="conversation-selector",
    )
    chosen = next((item for item in conversations if str(item.get("id")) == selected), None)
    if chosen is not None:
        st.session_state["chat-mode"] = str(chosen.get("mode", "automatic"))
    return selected


def _poll_execution(client: DistriMinClient, execution_id: str, placeholder: Any) -> dict[str, Any]:
    deadline = time.monotonic() + poll_timeout()
    status: dict[str, Any] = {}
    while True:
        try:
            status = client.get_execution(execution_id)
        except Exception as exc:
            show_error(exc)
            break
        current = str(status.get("status", "queued"))
        placeholder.info(f"Execution status: **{current}**")
        if current in TERMINAL_STATUSES or time.monotonic() >= deadline:
            break
        time.sleep(poll_interval())
    return status


def render_chat(client: DistriMinClient) -> None:
    st.header("Agent chat")
    sidebar, main = st.columns([1, 2], gap="large")

    with sidebar:
        if st.button("Refresh conversations", use_container_width=True):
            try:
                st.session_state["conversations"] = _refresh_conversations(client)
            except Exception as exc:
                show_error(exc)

        conversations: list[dict[str, Any]] = st.session_state.get("conversations") or []
        if not conversations:
            try:
                conversations = _refresh_conversations(client)
                st.session_state["conversations"] = conversations
            except Exception as exc:
                show_error(exc)

        conversation_id = _selected_conversation(conversations)
        st.subheader("New conversation")
        with st.form("new-conversation", clear_on_submit=True):
            title = st.text_input("Title", value="Distribution analysis")
            mode = st.selectbox("Mode", ["automatic", "direct"])
            agent = st.selectbox("Agent (direct mode)", AGENTS) if mode == "direct" else None
            created = st.form_submit_button("Create", use_container_width=True)
        if created:
            try:
                created_conversation = client.create_conversation(
                    title,
                    mode,
                    agent if mode == "direct" else None,
                )
                st.session_state["conversations"] = _refresh_conversations(client)
                st.session_state["conversation_id"] = str(created_conversation["id"])
                st.rerun()
            except Exception as exc:
                show_error(exc)

        if st.button("Sign out", use_container_width=True):
            clear_session()
            st.rerun()

    with main:
        if not conversation_id:
            st.info("Create a conversation to start chatting with the agents.")
            return
        try:
            for message in client.list_messages(conversation_id):
                role = str(message.get("role", "user"))
                with st.chat_message(role):
                    st.markdown(str(message.get("content", "")))
        except Exception as exc:
            show_error(exc)

        question = st.chat_input("Ask about demand, stock, routes, prices or your orders")
        if question:
            try:
                sent = client.send_message(
                    conversation_id,
                    question,
                    mode=str(st.session_state.get("chat-mode", "automatic")),
                )
                execution_id = str(sent["execution"]["execution_id"])
                client.run_execution(execution_id)
                st.session_state["active_execution"] = execution_id
                st.rerun()
            except Exception as exc:
                show_error(exc)

        active_execution = st.session_state.get("active_execution")
        if active_execution:
            placeholder = st.empty()
            status = _poll_execution(client, str(active_execution), placeholder)
            if status.get("result"):
                st.json(status["result"])
            if status.get("error"):
                show_error(status["error"])
            if str(status.get("status")) in TERMINAL_STATUSES:
                st.session_state.pop("active_execution", None)
