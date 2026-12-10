"""Retailer Agent short-term memory: bounded, owner-only, no repeats, no change without history."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.base import AgentRequest, AgentResult, BaseAgent, HistoryMessage
from app.agents.retailer.agent import SYSTEM_PROMPT, RetailerAgent
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.chat.enums import AgentSlug, MessageRole
from app.chat.events import ExecutionEventBus
from app.chat.models import Message
from app.chat.schemas import ConversationCreate, SendMessageRequest
from app.chat.service import HISTORY_MESSAGE_MAX_CHARS, ChatService
from app.core.config import Settings
from app.core.errors import ResourceNotFoundError
from app.db.base import utcnow
from app.llm import LLMMessage, LLMProviderCapabilities, LLMResponse
from app.orchestration.dependencies import OrchestrationDependencies
from app.orchestration.graph import run_agents
from app.orchestration.state import new_state

from tests.conftest import make_user


class ScriptedProvider:
    def __init__(self, responses: list[LLMResponse]) -> None:
        self.responses = responses
        self.calls: list[list[LLMMessage]] = []
        self.capabilities = LLMProviderCapabilities(tool_calling=True, structured_output=False)

    async def invoke(self, messages, *, tools=None, response_format=None) -> LLMResponse:
        self.calls.append(list(messages))
        return self.responses.pop(0)


class EmptyStore:
    async def search(self, query, principal, *, top_k=5, category=None):
        return []


class CapturingAgent(BaseAgent):
    """Records every request so tests can inspect the history it received."""

    def __init__(self, slug: AgentSlug, seen: list[AgentRequest]) -> None:
        self.slug = slug
        self.seen = seen

    async def run(self, request: AgentRequest) -> AgentResult:
        self.seen.append(request)
        return AgentResult(agent=self.slug, answer="ok")


def _principal(user) -> Principal:  # type: ignore[no-untyped-def]
    return Principal(user_id=user.id, email=user.email, role=RoleName.MANAGER)


async def _conversation_with_turns(
    session: AsyncSession, principal: Principal, turns: list[tuple[str, str]]
) -> uuid.UUID:
    """Create a conversation and add earlier messages with increasing timestamps."""
    conversation = await ChatService(session, ExecutionEventBus()).create_conversation(
        principal, ConversationCreate(title="Memory")
    )
    start = utcnow() - timedelta(hours=1)
    for index, (role, content) in enumerate(turns):
        session.add(
            Message(
                conversation_id=conversation.id,
                role=role,
                content=content,
                created_at=start + timedelta(seconds=index),
            )
        )
    await session.commit()
    return conversation.id


def _deps(session: AsyncSession, seen: list[AgentRequest]) -> OrchestrationDependencies:
    return OrchestrationDependencies(
        settings=Settings(_env_file=None),
        session_factory=async_sessionmaker(
            bind=session.bind, expire_on_commit=False, autoflush=False
        ),
        agent_factory=lambda slug, db: CapturingAgent(slug, seen),
        event_bus=ExecutionEventBus(),
    )


def _state(conversation_id: uuid.UUID, execution_id: uuid.UUID, question: str, scope: dict):
    state = new_state(
        conversation_id=conversation_id,
        execution_id=execution_id,
        thread_id=f"conversation:{conversation_id}",
        user_message=question,
        principal=scope,
        mode="automatic",
        selected_agent=None,
        metadata={},
        trace_id=str(execution_id),
    )
    state["intent"] = [AgentSlug.RETAILER.value]
    return state


@pytest.mark.asyncio
async def test_history_is_bounded_ordered_and_skips_other_roles(
    session: AsyncSession, seeded
) -> None:
    user = await make_user(session, seeded, RoleName.MANAGER, "bounded@memory.test")
    principal = _principal(user)
    turns: list[tuple[str, str]] = []
    for index in range(10):
        role = MessageRole.USER.value if index % 2 == 0 else MessageRole.ASSISTANT.value
        turns.append((role, f"m{index}:" + "x" * 2_000))
    turns.append((MessageRole.SYSTEM.value, "system secret"))
    turns.append((MessageRole.TOOL.value, "tool output"))
    conversation_id = await _conversation_with_turns(session, principal, turns)
    service = ChatService(session, ExecutionEventBus())
    current, _ = await service.send_message(
        conversation_id, principal, SendMessageRequest(content="current question")
    )

    history = await service.recent_history(
        conversation_id,
        principal,
        current_message_id=current.id,
        max_messages=6,
        max_chars=3_000,
    )

    assert len(history) <= 6
    assert all(len(item.content) <= HISTORY_MESSAGE_MAX_CHARS for item in history)
    assert sum(len(item.content) for item in history) <= 3_000
    # 6 newest turns at 800 chars = 4,800 > 3,000, so only the 3 newest are kept,
    # oldest first.
    assert [item.content[:3] for item in history] == ["m7:", "m8:", "m9:"]
    assert all(item.role in {"user", "assistant"} for item in history)
    assert not any("secret" in item.content or "tool" in item.content for item in history)


@pytest.mark.asyncio
async def test_another_users_conversation_is_never_read(
    session: AsyncSession, seeded
) -> None:
    owner = await make_user(session, seeded, RoleName.MANAGER, "owner@memory.test")
    intruder = await make_user(session, seeded, RoleName.MANAGER, "intruder@memory.test")
    owner_principal = _principal(owner)
    intruder_principal = _principal(intruder)
    conversation_id = await _conversation_with_turns(
        session, owner_principal, [(MessageRole.USER.value, "owner private note")]
    )
    current, execution = await ChatService(session, ExecutionEventBus()).send_message(
        conversation_id, owner_principal, SendMessageRequest(content="next question")
    )

    # Service level: the ownership check fails before any message is read.
    with pytest.raises(ResourceNotFoundError):
        await ChatService(session).recent_history(
            conversation_id,
            intruder_principal,
            current_message_id=current.id,
            max_messages=6,
            max_chars=3_000,
        )

    # Orchestrator level: the retailer step fails and the agent never runs.
    seen: list[AgentRequest] = []
    result = await run_agents(
        _state(
            conversation_id,
            execution.id,
            "next question",
            ChatService._scope_snapshot(intruder_principal),
        ),
        deps=_deps(session, seen),
    )
    assert seen == []
    assert result["agent_results"] == []
    assert any(error.startswith("retailer:") for error in result["errors"])


@pytest.mark.asyncio
async def test_current_message_is_not_repeated(session: AsyncSession, seeded) -> None:
    user = await make_user(session, seeded, RoleName.MANAGER, "repeat@memory.test")
    principal = _principal(user)
    conversation_id = await _conversation_with_turns(
        session,
        principal,
        [
            (MessageRole.USER.value, "What is the returns policy?"),
            (MessageRole.ASSISTANT.value, "Returns are accepted within 14 days."),
        ],
    )
    service = ChatService(session, ExecutionEventBus())
    question = "And for damaged goods?"
    _, execution = await service.send_message(
        conversation_id, principal, SendMessageRequest(content=question)
    )
    # A message sent later must not leak into this execution's memory.
    session.add(
        Message(
            conversation_id=conversation_id,
            role=MessageRole.USER.value,
            content="a later message",
            created_at=utcnow() + timedelta(minutes=5),
        )
    )
    await session.commit()

    seen: list[AgentRequest] = []
    await run_agents(
        _state(conversation_id, execution.id, question, ChatService._scope_snapshot(principal)),
        deps=_deps(session, seen),
    )
    history = seen[0].history
    assert [item.content for item in history] == [
        "What is the returns policy?",
        "Returns are accepted within 14 days.",
    ]

    # The LLM sees the history once and the current question exactly once.
    # First scripted answer is the standalone-question rewrite; the second is the answer.
    provider = ScriptedProvider(
        [
            LLMResponse(content="What is the returns policy for damaged goods?"),
            LLMResponse(content="Damaged goods are replaced."),
        ]
    )
    agent = RetailerAgent(session, provider, EmptyStore(), Settings(_env_file=None))  # type: ignore[arg-type]
    await agent.run(seen[0])
    sent = provider.calls[1]
    assert [message.role for message in sent] == ["system", "user", "assistant", "user"]
    assert sum(question in message.content for message in sent) == 1


@pytest.mark.asyncio
async def test_without_history_the_agent_behaves_exactly_as_before(
    session: AsyncSession, seeded
) -> None:
    user = await make_user(session, seeded, RoleName.MANAGER, "same@memory.test")
    principal = _principal(user)
    question = "What is the returns policy?"

    provider = ScriptedProvider([LLMResponse(content="Answer.")])
    agent = RetailerAgent(session, provider, EmptyStore(), Settings(_env_file=None))  # type: ignore[arg-type]
    result = await agent.run(AgentRequest(question=question, principal=principal))

    assert provider.calls[0] == [
        LLMMessage(role="system", content=SYSTEM_PROMPT),
        LLMMessage(role="user", content=RetailerAgent._user_prompt(question, [])),
    ]
    assert result.answer == "Answer."
    assert AgentRequest(question=question, principal=principal).history == []


def test_history_message_accepts_only_user_and_assistant() -> None:
    with pytest.raises(PydanticValidationError):
        HistoryMessage(role="system", content="no")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "overrides",
    [
        {"memory_window_messages": -1},
        {"memory_window_messages": 51},
        {"memory_window_max_chars": -1},
        {"memory_window_max_chars": 20_001},
    ],
)
def test_memory_settings_are_validated(overrides: dict[str, int]) -> None:
    with pytest.raises(PydanticValidationError):
        Settings(_env_file=None, **overrides)
