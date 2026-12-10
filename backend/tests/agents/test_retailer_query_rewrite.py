"""Retailer Agent standalone-question rewrite: search-only, bounded, safe fallbacks."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest, HistoryMessage
from app.agents.retailer.agent import MAX_REWRITE_CHARS, REWRITE_PROMPT, RetailerAgent
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.core.config import Settings
from app.llm import LLMMessage, LLMProviderCapabilities, LLMResponse, LLMToolCall

ORIGINAL = "When does that one expire?"
REWRITTEN = "When does the 14-day returns policy expire?"
ANSWER = "Answer."
HISTORY = [
    HistoryMessage(role="user", content="What is the returns policy?"),
    HistoryMessage(role="assistant", content="Returns are accepted within 14 days."),
]


class FakeLLM:
    """Returns scripted responses in order; an Exception in the script is raised."""

    def __init__(self, script: list[LLMResponse | Exception]) -> None:
        self.script = script
        self.calls: list[list[LLMMessage]] = []
        self.tools_per_call: list[list | None] = []
        self.capabilities = LLMProviderCapabilities(tool_calling=True, structured_output=False)

    async def invoke(self, messages, *, tools=None, response_format=None) -> LLMResponse:
        self.calls.append(list(messages))
        self.tools_per_call.append(tools)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class RecordingStore:
    """Remembers every query and principal it was searched with."""

    def __init__(self) -> None:
        self.searches: list[tuple[str, Principal]] = []

    async def search(self, query, principal, *, top_k=5, category=None):
        self.searches.append((query, principal))
        return []


def _principal() -> Principal:
    return Principal(user_id=uuid.uuid4(), email="m@rewrite.test", role=RoleName.MANAGER)


async def _run(
    session: AsyncSession,
    script: list[LLMResponse | Exception],
    history: list[HistoryMessage],
) -> tuple[FakeLLM, RecordingStore, AgentRequest, str]:
    llm = FakeLLM(script)
    store = RecordingStore()
    request = AgentRequest(question=ORIGINAL, principal=_principal(), history=history)
    agent = RetailerAgent(session, llm, store, Settings(_env_file=None))  # type: ignore[arg-type]
    result = await agent.run(request)
    return llm, store, request, result.answer


@pytest.mark.asyncio
async def test_no_history_makes_no_rewrite_call(session: AsyncSession) -> None:
    llm, store, _, answer = await _run(session, [LLMResponse(content=ANSWER)], [])

    assert len(llm.calls) == 1  # only the answer call
    assert llm.calls[0][0].content != REWRITE_PROMPT
    assert [query for query, _ in store.searches] == [ORIGINAL]
    assert answer == ANSWER


@pytest.mark.asyncio
async def test_rewrite_is_used_only_for_search(session: AsyncSession) -> None:
    llm, store, _, answer = await _run(
        session,
        [LLMResponse(content=f"  {REWRITTEN}  "), LLMResponse(content=ANSWER)],
        HISTORY,
    )

    assert len(llm.calls) == 2
    # Rewrite call: its own prompt, no tools, sees the history and the question.
    rewrite_call = llm.calls[0]
    assert rewrite_call[0].content == REWRITE_PROMPT
    assert llm.tools_per_call[0] is None
    assert "Returns are accepted within 14 days." in rewrite_call[1].content
    assert ORIGINAL in rewrite_call[1].content
    # Search uses the trimmed rewritten question.
    assert [query for query, _ in store.searches] == [REWRITTEN]
    # Answer prompt uses the original question, never the rewrite.
    answer_prompt = llm.calls[1][-1].content
    assert f"Question: {ORIGINAL}" in answer_prompt
    assert REWRITTEN not in answer_prompt
    assert answer == ANSWER


@pytest.mark.asyncio
async def test_rewritten_search_keeps_the_same_principal(session: AsyncSession) -> None:
    llm, store, request, _ = await _run(
        session,
        [LLMResponse(content=REWRITTEN), LLMResponse(content=ANSWER)],
        HISTORY,
    )

    assert len(store.searches) == 1
    query, searched_principal = store.searches[0]
    assert query == REWRITTEN
    assert searched_principal is request.principal
    assert searched_principal == request.principal


@pytest.mark.parametrize(
    "bad_rewrite",
    [
        pytest.param(RuntimeError("provider down"), id="call-raises"),
        pytest.param(LLMResponse(content=""), id="empty"),
        pytest.param(LLMResponse(content="   \n  "), id="only-whitespace"),
        pytest.param(LLMResponse(content="First line?\nSecond line?"), id="two-lines"),
        pytest.param(LLMResponse(content="x" * (MAX_REWRITE_CHARS + 1)), id="301-chars"),
        pytest.param(
            LLMResponse(
                content="",
                tool_calls=(LLMToolCall(id="c1", name="lookup_orders", args={}),),
            ),
            id="asks-for-tool",
        ),
    ],
)
@pytest.mark.asyncio
async def test_bad_rewrite_falls_back_to_original(
    session: AsyncSession, bad_rewrite: LLMResponse | Exception
) -> None:
    llm, store, _, answer = await _run(
        session, [bad_rewrite, LLMResponse(content=ANSWER)], HISTORY
    )

    assert len(llm.calls) == 2  # exactly one rewrite attempt, then the answer
    assert [query for query, _ in store.searches] == [ORIGINAL]
    assert f"Question: {ORIGINAL}" in llm.calls[1][-1].content
    assert answer == ANSWER


@pytest.mark.asyncio
async def test_rewrite_of_exactly_max_chars_is_accepted(session: AsyncSession) -> None:
    exact = "q" * MAX_REWRITE_CHARS
    _, store, _, _ = await _run(
        session, [LLMResponse(content=exact), LLMResponse(content=ANSWER)], HISTORY
    )

    assert [query for query, _ in store.searches] == [exact]
