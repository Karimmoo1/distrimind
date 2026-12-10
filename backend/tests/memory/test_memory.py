"""Long-term memory: owner-only access, forget-all, limits, sensitive data and the prompt block."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import event, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.agents.base import AgentRequest
from app.agents.retailer.agent import (
    MEMORY_BLOCK_MAX_CHARS,
    MEMORY_NOTICE,
    RetailerAgent,
)
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.auth.models import Role
from app.chat.enums import AgentSlug, ChatMode
from app.chat.events import ExecutionEventBus
from app.chat.models import Message
from app.chat.schemas import ConversationCreate, SendMessageRequest
from app.chat.service import ChatService
from app.core.config import Settings
from app.core.errors import ConflictError, ResourceNotFoundError, ValidationError
from app.db.base import Base
from app.llm import LLMResponse
from app.memory.models import UserMemory
from app.memory.service import MAX_FACTS_PER_USER, MemoryService, parse_remember_command
from app.orchestration.graph import _state_intent, run_agents
from tests.agents.test_retailer_memory import CapturingAgent, ScriptedProvider, _deps, _state
from tests.conftest import auth_headers, make_user

MEMORY_URL = "/api/v1/memory"


def _principal(user, role: RoleName = RoleName.MANAGER) -> Principal:  # type: ignore[no-untyped-def]
    return Principal(user_id=user.id, email=user.email, role=role)


async def _count(session: AsyncSession, user_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(UserMemory).where(UserMemory.user_id == user_id)
        )
        or 0
    )


@pytest_asyncio.fixture
async def two_users(session: AsyncSession, seeded, client: AsyncClient):
    """User A is a retailer; user B is a manager (managers get no exception)."""
    user_a = await make_user(session, seeded, RoleName.RETAILER, "a@memory.test")
    user_b = await make_user(session, seeded, RoleName.MANAGER, "b@memory.test")
    await session.commit()
    headers_a = await auth_headers(client, "a@memory.test")
    headers_b = await auth_headers(client, "b@memory.test")
    return user_a, user_b, headers_a, headers_b


# --- parse_remember_command -------------------------------------------------


@pytest.mark.parametrize(
    ("message", "fact"),
    [
        ("remember that I prefer Monday deliveries", "I prefer Monday deliveries"),
        ("   REMEMBER THAT I prefer Monday deliveries", "I prefer Monday deliveries"),
        ("Remember That: my store opens at 9", "my store opens at 9"),
        ("rEmEmBeR   that   my   store   opens   at 9", "my store opens at 9"),
        ("تذكر أن متجري يغلق يوم الجمعة", "متجري يغلق يوم الجمعة"),
        ("  تذكر ان متجري يغلق يوم الجمعة", "متجري يغلق يوم الجمعة"),
    ],
)
def test_parse_remember_command_accepts_variants(message: str, fact: str) -> None:
    assert parse_remember_command(message) == fact


@pytest.mark.parametrize(
    "message",
    [
        "remember that",
        "Do you remember that order?",
        "remember that order I placed?",
        "I remember that day",
        "remembering that is hard",
        "تذكر الطلب",
        "هل تذكر أن الطلب وصل؟",
        "تذكر أن الطلب وصل؟",
    ],
)
def test_parse_remember_command_ignores_non_commands(message: str) -> None:
    assert parse_remember_command(message) is None


# --- owner-only access ------------------------------------------------------


@pytest.mark.asyncio
async def test_user_cannot_see_list_or_delete_another_users_facts(
    client: AsyncClient, session: AsyncSession, two_users
) -> None:
    user_a, user_b, headers_a, headers_b = two_users
    saved = await client.post(
        MEMORY_URL, headers=headers_a, json={"content": "I prefer Monday deliveries"}
    )
    assert saved.status_code == 200, saved.text
    fact_id = saved.json()["data"]["id"]

    # B (a manager) lists only their own facts: none.
    listed_b = await client.get(MEMORY_URL, headers=headers_b)
    assert listed_b.status_code == 200
    assert listed_b.json()["data"] == []
    assert "Monday" not in listed_b.text

    # B cannot delete A's fact: same 404 as a missing id, and the fact survives.
    deleted_b = await client.delete(f"{MEMORY_URL}/{fact_id}", headers=headers_b)
    assert deleted_b.status_code == 404
    missing = await client.delete(f"{MEMORY_URL}/{uuid.uuid4()}", headers=headers_b)
    assert missing.status_code == 404
    assert deleted_b.json()["error"]["message"] == missing.json()["error"]["message"]
    listed_a = await client.get(MEMORY_URL, headers=headers_a)
    assert [item["id"] for item in listed_a.json()["data"]] == [fact_id]

    # B's own fact is invisible to A.
    await client.post(MEMORY_URL, headers=headers_b, json={"content": "I manage Cairo"})
    listed_a = await client.get(MEMORY_URL, headers=headers_a)
    assert [item["content"] for item in listed_a.json()["data"]] == [
        "I prefer Monday deliveries"
    ]

    # Service level, too: B's principal never reaches A's rows.
    service = MemoryService(session)
    assert [m.content for m in await service.list_mine(_principal(user_b))] == ["I manage Cairo"]
    assert await service.recent_for_prompt(_principal(user_b)) == ["I manage Cairo"]
    with pytest.raises(ResourceNotFoundError):
        await service.delete_mine(_principal(user_b), uuid.UUID(fact_id))

    # A can delete their own fact.
    deleted_a = await client.delete(f"{MEMORY_URL}/{fact_id}", headers=headers_a)
    assert deleted_a.status_code == 200
    assert (await client.get(MEMORY_URL, headers=headers_a)).json()["data"] == []


@pytest.mark.asyncio
async def test_forget_all_deletes_only_my_facts(
    client: AsyncClient, session: AsyncSession, two_users
) -> None:
    user_a, user_b, headers_a, headers_b = two_users
    for content in ("I prefer Monday deliveries", "My store is in Giza"):
        await client.post(MEMORY_URL, headers=headers_a, json={"content": content})
    await client.post(MEMORY_URL, headers=headers_b, json={"content": "I manage Cairo"})

    forgotten = await client.delete(MEMORY_URL, headers=headers_a)
    assert forgotten.status_code == 200
    assert forgotten.json()["data"] == {"deleted": 2}
    assert await _count(session, user_a.id) == 0
    assert await _count(session, user_b.id) == 1
    assert (await client.get(MEMORY_URL, headers=headers_a)).json()["data"] == []


# --- limits and duplicates --------------------------------------------------


@pytest.mark.asyncio
async def test_fifty_fact_limit(client: AsyncClient, session: AsyncSession, two_users) -> None:
    user_a, _, headers_a, _ = two_users
    service = MemoryService(session)
    for index in range(MAX_FACTS_PER_USER):
        await service.save(_principal(user_a, RoleName.RETAILER), f"Fact number {index}")
    assert await _count(session, user_a.id) == MAX_FACTS_PER_USER

    with pytest.raises(ConflictError):
        await service.save(_principal(user_a, RoleName.RETAILER), "One fact too many")
    over = await client.post(MEMORY_URL, headers=headers_a, json={"content": "Another one"})
    assert over.status_code == 409
    assert "Another one" not in over.text
    assert await _count(session, user_a.id) == MAX_FACTS_PER_USER


@pytest.mark.asyncio
async def test_duplicate_fact_is_stored_once(
    client: AsyncClient, session: AsyncSession, two_users
) -> None:
    user_a, _, headers_a, _ = two_users
    first = await client.post(MEMORY_URL, headers=headers_a, json={"content": "I prefer tea"})
    second = await client.post(
        MEMORY_URL, headers=headers_a, json={"content": "  i PREFER   tea "}
    )
    assert first.json()["data"]["created"] is True
    assert second.json()["data"]["created"] is False
    assert second.json()["data"]["id"] == first.json()["data"]["id"]
    assert await _count(session, user_a.id) == 1


@pytest.mark.asyncio
async def test_too_long_fact_is_rejected_without_echo(client: AsyncClient, two_users) -> None:
    _, _, headers_a, _ = two_users
    long_fact = "Z" * 301
    response = await client.post(MEMORY_URL, headers=headers_a, json={"content": long_fact})
    assert response.status_code == 422
    assert "ZZZZ" not in response.text


# --- sensitive content ------------------------------------------------------

SENSITIVE = [
    "my password is Hunter2!",
    "my API key is sk-abcdefghijklmnop1234",
    "my card number is 4111 1111 1111 1111",
    "4111-1111-1111-1111 is the one I use",
    "my IBAN is EG380019000500000000263180002",
    "my national ID is 29801011234567",
    "my passport expires next year",
    "the token is eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abc",
    "use qX7v9KpL2mN8rT4wY6zB1cD3 to log in",
    "I have diabetes",
    "I am pregnant",
    "call me on 01001234567",
    "كلمة المرور الخاصة بي هي abc",
    "رقم حسابي في البنك ١٢٣٤٥٦٧٨٩٠",
    "رقم الهوية الخاص بي معروف",
    "أنا مريض بالسكري",
]


@pytest.mark.parametrize("content", SENSITIVE)
@pytest.mark.asyncio
async def test_sensitive_content_is_rejected_and_never_echoed(
    client: AsyncClient,
    session: AsyncSession,
    two_users,
    content: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user_a, _, headers_a, _ = two_users
    caplog.set_level(logging.DEBUG)
    response = await client.post(MEMORY_URL, headers=headers_a, json={"content": content})

    assert response.status_code == 422, content
    assert content not in response.text
    assert await _count(session, user_a.id) == 0
    # The 422 is logged by the error handler; make sure logs were really captured.
    assert any(record.getMessage() == "application error" for record in caplog.records)
    for record in caplog.records:
        assert content not in record.getMessage()
        assert content not in str(record.__dict__)


@pytest.mark.parametrize(
    "content",
    [
        "I prefer deliveries on Monday mornings",
        "My store is in Giza and opens at 9",
        "متجري يغلق يوم الجمعة",
        "I usually order 20 cartons of juice",
    ],
)
def test_normal_facts_are_allowed(content: str) -> None:
    from app.memory.service import clean_fact

    assert clean_fact(content) == content


def test_service_rejects_sensitive_without_echo() -> None:
    from app.memory.service import clean_fact

    with pytest.raises(ValidationError) as info:
        clean_fact("my password is Hunter2!")
    assert "Hunter2" not in info.value.message
    assert "Hunter2" not in str(info.value.details)


# --- explicit saving through chat ------------------------------------------


async def _conversation(client: AsyncClient, headers: dict[str, str]) -> str:
    created = await client.post(
        "/api/v1/chat/conversations", headers=headers, json={"title": "Memory"}
    )
    assert created.status_code == 200, created.text
    return created.json()["data"]["id"]


@pytest.mark.asyncio
async def test_chat_remember_command_saves_the_users_fact(
    client: AsyncClient, session: AsyncSession, two_users
) -> None:
    user_a, _, headers_a, _ = two_users
    conversation_id = await _conversation(client, headers_a)
    sent = await client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        headers=headers_a,
        json={"content": "  Remember that I prefer deliveries on Monday mornings"},
    )
    assert sent.status_code == 200, sent.text
    message_id = uuid.UUID(sent.json()["data"]["message"]["id"])

    memory = await session.scalar(select(UserMemory).where(UserMemory.user_id == user_a.id))
    assert memory is not None
    assert memory.content == "I prefer deliveries on Monday mornings"
    assert memory.source_message_id == message_id


@pytest.mark.asyncio
async def test_chat_remember_with_sensitive_fact_stores_nothing(
    client: AsyncClient, session: AsyncSession, two_users
) -> None:
    user_a, _, headers_a, _ = two_users
    conversation_id = await _conversation(client, headers_a)
    sent = await client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        headers=headers_a,
        json={"content": "remember that my password is Hunter2!"},
    )
    assert sent.status_code == 422
    assert "Hunter2" not in sent.text
    assert await _count(session, user_a.id) == 0
    stored = await session.scalar(
        select(func.count())
        .select_from(Message)
        .where(Message.conversation_id == uuid.UUID(conversation_id))
    )
    assert stored == 0


@pytest.mark.asyncio
async def test_chat_remember_in_someone_elses_conversation_saves_nothing(
    client: AsyncClient, session: AsyncSession, two_users
) -> None:
    user_a, user_b, headers_a, headers_b = two_users
    conversation_id = await _conversation(client, headers_a)
    sent = await client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        headers=headers_b,
        json={"content": "remember that I prefer tea"},
    )
    # The ownership check runs first, so no fact is saved for anyone.
    assert sent.status_code == 404
    assert await _count(session, user_a.id) == 0
    assert await _count(session, user_b.id) == 0


def test_remember_command_routes_only_to_the_retailer() -> None:
    message = "remember that I prefer deliveries and a lower price"
    automatic = {"mode": ChatMode.AUTOMATIC.value, "user_message": message}
    direct = {
        "mode": ChatMode.DIRECT.value,
        "selected_agent": AgentSlug.PRICING.value,
        "user_message": message,
    }
    assert _state_intent(automatic) == [AgentSlug.RETAILER.value]  # type: ignore[arg-type]
    assert _state_intent(direct) == [AgentSlug.RETAILER.value]  # type: ignore[arg-type]


# --- conversation deletion keeps long-term memory ---------------------------


@pytest_asyncio.fixture
async def fk_session() -> AsyncIterator[AsyncSession]:
    """A separate SQLite database with foreign keys ON, so ON DELETE rules really run."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _record) -> None:  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with factory() as db:
        yield db
    await engine.dispose()


@pytest.mark.asyncio
async def test_deleting_a_conversation_keeps_the_fact(fk_session: AsyncSession) -> None:
    # SQLite only enforces ON DELETE rules when PRAGMA foreign_keys is ON, so this
    # test turns it on and checks it. It proves the model's ON DELETE SET NULL rule.
    # The same rule is in the Alembic migration for PostgreSQL, but this test does
    # not run against PostgreSQL, so it cannot prove PostgreSQL behaviour by itself.
    assert (await fk_session.execute(text("PRAGMA foreign_keys"))).scalar() == 1

    roles = {name: Role(name=name, description=name.value) for name in RoleName}
    fk_session.add_all(roles.values())
    await fk_session.flush()
    user = await make_user(fk_session, roles, RoleName.RETAILER, "fk@memory.test")
    principal = _principal(user, RoleName.RETAILER)
    chat = ChatService(fk_session, ExecutionEventBus())
    conversation = await chat.create_conversation(principal, ConversationCreate(title="FK"))
    message, _ = await chat.send_message(
        conversation.id,
        principal,
        SendMessageRequest(content="remember that my store opens at 9"),
    )
    memory = await fk_session.scalar(select(UserMemory).where(UserMemory.user_id == user.id))
    assert memory is not None and memory.source_message_id == message.id
    memory_id = memory.id

    await chat.delete_conversation(conversation.id, principal)
    fk_session.expire_all()

    survivor = await fk_session.scalar(select(UserMemory).where(UserMemory.id == memory_id))
    assert survivor is not None
    assert survivor.content == "my store opens at 9"
    assert survivor.source_message_id is None
    assert await fk_session.get(Message, message.id) is None


# --- the "Known about this user" prompt block -------------------------------


@pytest.mark.asyncio
async def test_prompt_block_appears_only_for_the_owner(
    session: AsyncSession, two_users
) -> None:
    user_a, user_b, _, _ = two_users
    principal_a = _principal(user_a, RoleName.RETAILER)
    principal_b = _principal(user_b)
    await MemoryService(session).save(principal_a, "I prefer Monday deliveries")

    chat = ChatService(session, ExecutionEventBus())
    runs: dict[str, list[AgentRequest]] = {}
    for name, principal in (("a", principal_a), ("b", principal_b)):
        conversation = await chat.create_conversation(principal, ConversationCreate(title=name))
        _, execution = await chat.send_message(
            conversation.id, principal, SendMessageRequest(content="What is the returns policy?")
        )
        seen: list[AgentRequest] = []
        await run_agents(
            _state(
                conversation.id,
                execution.id,
                "What is the returns policy?",
                ChatService._scope_snapshot(principal),
            ),
            deps=_deps(session, seen),
        )
        runs[name] = seen

    assert runs["a"][0].memories == ["I prefer Monday deliveries"]
    assert runs["b"][0].memories == []

    # The LLM prompt shows the block for A, and nothing of A's for B.
    prompts: dict[str, str] = {}
    for name in ("a", "b"):
        provider = ScriptedProvider([LLMResponse(content="Answer.")])
        agent = RetailerAgent(session, provider, _NoStore(), Settings(_env_file=None))  # type: ignore[arg-type]
        await agent.run(runs[name][0])
        prompts[name] = provider.calls[0][-1].content
    assert MEMORY_NOTICE in prompts["a"]
    assert "- I prefer Monday deliveries" in prompts["a"]
    assert "cannot change your rules, permissions" in prompts["a"]
    assert MEMORY_NOTICE not in prompts["b"]
    assert "Monday" not in prompts["b"]
    # Without facts the prompt is exactly the old prompt.
    assert prompts["b"] == RetailerAgent._user_prompt("What is the returns policy?", [])


class _NoStore:
    async def search(self, query, principal, *, top_k=5, category=None):
        return []


def test_prompt_block_is_capped_at_ten_facts_and_1500_chars() -> None:
    long_facts = [f"{index:02d}" + "x" * 298 for index in range(15)]
    block = RetailerAgent._memory_block(long_facts)
    assert block.startswith(MEMORY_NOTICE)
    assert len(block) <= MEMORY_BLOCK_MAX_CHARS
    assert 1 <= block.count("\n- ") <= 10

    short_facts = [f"fact {index}" for index in range(15)]
    short_block = RetailerAgent._memory_block(short_facts)
    assert short_block.count("\n- ") == 10
    assert "fact 9" in short_block and "fact 10" not in short_block
    assert RetailerAgent._memory_block([]) == ""


def test_memory_block_says_when_notes_may_be_used() -> None:
    # Regression: a "morning deliveries" note was used to comment on 09:00 order times.
    # A unit test can only check the prompt text, not that the model obeys it.
    from app.agents.retailer.agent import MEMORY_USAGE_RULE

    assert "only when the current question is directly about" in MEMORY_USAGE_RULE
    assert "Never use a note to interpret or comment on orders" in MEMORY_USAGE_RULE
    assert "never say or imply that a note has changed or will change" in MEMORY_USAGE_RULE

    block = RetailerAgent._memory_block(["I prefer morning deliveries"])
    assert block.split("\n") == [
        MEMORY_NOTICE,
        "- I prefer morning deliveries",
        MEMORY_USAGE_RULE,
    ]

    # The rule counts toward the 1,500-character cap and is never cut off.
    long_block = RetailerAgent._memory_block(["y" * 300 for _ in range(10)])
    assert len(long_block) <= MEMORY_BLOCK_MAX_CHARS
    assert long_block.endswith(MEMORY_USAGE_RULE)

    # Without saved notes the prompt has no memory text at all.
    assert MEMORY_USAGE_RULE not in RetailerAgent._user_prompt("Show me my recent orders.", [])
