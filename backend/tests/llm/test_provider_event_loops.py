"""The real LLM client must keep working across Celery tasks (one event loop per task).

These tests use the real get_llm_provider(), ChatGroq, groq SDK and httpx. Only the
Groq server is fake: a tiny HTTP/1.1 keep-alive server on 127.0.0.1. A fake API key
is used, no .env file is read, and nothing leaves this machine.

Regression: task 1 left a pooled keep-alive connection from its (now closed) event
loop in the cached client; the first LLM call of task 2 (the follow-up rewrite)
failed before any HTTP request was sent.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from langchain_core.tools import tool

from app.agents.base import AgentRequest, HistoryMessage
from app.agents.retailer.agent import RetailerAgent
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.core.config import Settings
from app.llm import LLMMessage
from app.llm import factory
from app.workers.tasks import run_async

FAKE_KEY = "fake-test-key-not-real"
REWRITTEN = "How can a retailer avoid the small-order fee?"


class _FakeGroqServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _FakeGroqHandler)
        self.requests: list[str] = []


class _FakeGroqHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep-alive, like the real API

    def do_POST(self) -> None:  # noqa: N802 - http.server naming
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        self.server.requests.append(self.path)  # type: ignore[attr-defined]
        body = json.dumps(
            {
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 0,
                "model": "llama-3.3-70b-versatile",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": REWRITTEN},
                        "finish_reason": "stop",
                        "logprobs": None,
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def _clear_provider_cache() -> None:
    clear = getattr(factory.get_llm_provider, "cache_clear", None)
    if clear is not None:
        clear()


@pytest.fixture
def fake_groq(monkeypatch: pytest.MonkeyPatch) -> Iterator[_FakeGroqServer]:
    server = _FakeGroqServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    # Both the LangChain wrapper and the groq SDK read a base-URL variable.
    monkeypatch.setenv("GROQ_API_BASE", url)
    monkeypatch.setenv("GROQ_BASE_URL", url)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(
        _env_file=None,
        llm_provider="groq",
        groq_api_key=FAKE_KEY,
        llm_timeout_seconds=5,
        llm_max_retries=0,
    )
    monkeypatch.setattr(factory, "get_settings", lambda: settings)
    _clear_provider_cache()
    try:
        yield server
    finally:
        _clear_provider_cache()
        server.shutdown()
        server.server_close()


def _principal() -> Principal:
    return Principal(user_id=uuid.uuid4(), email="loops@llm.test", role=RoleName.MANAGER)


@tool
def lookup_nothing(sku: str) -> str:
    """Placeholder tool so task 1 uses the same tools=... path as the real answer call."""
    return sku


def test_follow_up_rewrite_works_in_a_second_worker_task(
    fake_groq: _FakeGroqServer, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)

    async def first_question_task() -> str:
        provider = factory.get_llm_provider()
        response = await provider.invoke(
            [LLMMessage(role="user", content="What is the small-order fee?")],
            tools=[lookup_nothing],
        )
        return response.content

    async def follow_up_task() -> str:
        # Same construction as default_agent_factory: get_llm_provider() per task.
        agent = RetailerAgent(
            None,  # type: ignore[arg-type] - _search_query does not use the session
            factory.get_llm_provider(),
            None,  # type: ignore[arg-type] - nor the vector store
            Settings(_env_file=None),
        )
        request = AgentRequest(
            question="and how can I avoid it?",
            principal=_principal(),
            history=[
                HistoryMessage(role="user", content="What is the small-order fee?"),
                HistoryMessage(role="assistant", content="Orders under the minimum pay a fee."),
            ],
        )
        return await agent._search_query(request)

    # Each run_async is one Celery task with its own fresh event loop.
    assert run_async(first_question_task()) == REWRITTEN
    rewritten = run_async(follow_up_task())

    failures = [r for r in caplog.records if r.getMessage() == "retailer_query_rewrite_failed"]
    revealed = [
        logging.Formatter().formatException(r.exc_info) for r in failures if r.exc_info
    ]
    assert not failures, "rewrite failed in task 2:\n" + "\n".join(revealed)
    assert rewritten == REWRITTEN
    assert fake_groq.requests == ["/openai/v1/chat/completions"] * 2


def test_first_llm_call_works_in_every_worker_task(fake_groq: _FakeGroqServer) -> None:
    """Also covers a new conversation's first answer call in a later task."""

    async def one_task() -> str:
        provider = factory.get_llm_provider()
        response = await provider.invoke([LLMMessage(role="user", content="hello")])
        return response.content

    for _ in range(3):
        assert run_async(one_task()) == REWRITTEN
    assert len(fake_groq.requests) == 3
