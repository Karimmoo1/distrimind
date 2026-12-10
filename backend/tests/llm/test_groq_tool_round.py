"""The Retailer Agent's second LLM round (after a tool call) must be valid for Groq.

Real RetailerAgent.run, real build_llm_provider() -> ChatGroq -> groq SDK -> httpx,
against a fake Groq server on 127.0.0.1 with a fake key (no .env, no internet).

The fake server checks round 2 the way Groq's chat template does: every tool
result needs a function name that matches an earlier assistant tool call.
Regression: the agent sent the assistant turn without tool_calls and the tool
result without a name, and Groq answered 400 "Tools should have a name!".
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest
from app.agents.retailer.agent import RetailerAgent
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.core.config import Settings
from app.llm import build_llm_provider
from tests.conftest import make_user

FAKE_KEY = "fake-test-key-not-real"
CALL_ID = "call_orders_1"
HARMONY_ERROR = (
    "failed to template request: HarmonyError: EncodingError: Tools should have a name!"
)


def _completion(message: dict, finish_reason: str) -> dict:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 0,
        "model": "openai/gpt-oss-120b",
        "choices": [
            {"index": 0, "message": message, "finish_reason": finish_reason, "logprobs": None}
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def _template_error(messages: list[dict]) -> str | None:
    """Mimic Groq's check: each tool result must name a function the assistant called."""
    called: dict[str, str] = {}
    for message in messages:
        if message.get("role") == "assistant":
            for call in message.get("tool_calls") or []:
                called[call["id"]] = call["function"]["name"]
        if message.get("role") == "tool":
            name = message.get("name")
            if not name or called.get(message.get("tool_call_id")) != name:
                return HARMONY_ERROR
    return None


class _FakeGroqServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.bodies: list[dict] = []


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:  # noqa: N802 - http.server naming
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
        server: _FakeGroqServer = self.server  # type: ignore[assignment]
        server.bodies.append(body)
        error = _template_error(body.get("messages", []))
        if error is not None:
            self._send(400, {"error": {"message": error, "type": "invalid_request_error"}})
        elif len(server.bodies) == 1:
            # Round 1: the model asks for the orders tool.
            self._send(
                200,
                _completion(
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": CALL_ID,
                                "type": "function",
                                "function": {
                                    "name": "lookup_orders",
                                    "arguments": json.dumps({"limit": 5}),
                                },
                            }
                        ],
                    },
                    "tool_calls",
                ),
            )
        else:
            # Round 2: a normal answer.
            self._send(
                200,
                _completion({"role": "assistant", "content": "You have no orders today."}, "stop"),
            )

    def _send(self, status: int, payload: dict) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.fixture
def fake_groq(monkeypatch: pytest.MonkeyPatch) -> Iterator[_FakeGroqServer]:
    server = _FakeGroqServer()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setenv("GROQ_API_BASE", url)
    monkeypatch.setenv("GROQ_BASE_URL", url)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


class _EmptyStore:
    async def search(self, query, principal, *, top_k=5, category=None):
        return []


@pytest.mark.asyncio
async def test_tool_round_is_accepted_by_groq_template(
    fake_groq: _FakeGroqServer, session: AsyncSession, seeded
) -> None:
    user = await make_user(session, seeded, RoleName.MANAGER, "tools@groq.test")
    principal = Principal(user_id=user.id, email=user.email, role=RoleName.MANAGER)
    settings = Settings(
        _env_file=None,
        llm_provider="groq",
        llm_model="openai/gpt-oss-120b",
        groq_api_key=FAKE_KEY,
        llm_timeout_seconds=5,
        llm_max_retries=0,
    )
    agent = RetailerAgent(session, build_llm_provider(settings), _EmptyStore(), settings)  # type: ignore[arg-type]

    result = await agent.run(
        AgentRequest(question="Plan delivery routes for today's orders.", principal=principal)
    )

    assert result.answer == "You have no orders today."
    assert len(fake_groq.bodies) == 2
    # Every tool definition sent to Groq has a name (the definitions were never the problem).
    names = [tool["function"]["name"] for tool in fake_groq.bodies[0]["tools"]]
    assert names == ["lookup_product", "lookup_purchase_history", "lookup_orders"]
    # Round 2 links the tool result to the assistant's call by id and function name.
    round_two = fake_groq.bodies[1]["messages"]
    assistant = next(m for m in round_two if m.get("tool_calls"))
    tool_result = next(m for m in round_two if m["role"] == "tool")
    assert assistant["tool_calls"][0]["id"] == CALL_ID
    assert assistant["tool_calls"][0]["function"]["name"] == "lookup_orders"
    assert tool_result["tool_call_id"] == CALL_ID
    assert tool_result["name"] == "lookup_orders"
