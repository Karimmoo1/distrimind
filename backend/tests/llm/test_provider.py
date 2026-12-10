"""Provider factory, capability guards and uniform retry behavior."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage

from app.core.config import Settings
from app.core.errors import ValidationError
from app.llm import (
    LLMMessage,
    LLMToolCall,
    LLMProviderCapabilities,
    LangChainLLMProvider,
    build_llm_provider,
)
from app.llm.factory import ChatGroq, ChatOpenAI


class FlakyChatModel:
    def __init__(self, failures: int = 1) -> None:
        self.failures = failures
        self.attempts = 0

    def bind_tools(self, tools: Any) -> "FlakyChatModel":
        assert tools
        return self

    async def ainvoke(self, messages: Any) -> AIMessage:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise RuntimeError("Rate limit exceeded")
        return AIMessage(content="recovered", tool_calls=[])


@pytest.mark.parametrize(
    ("provider", "api_key_field", "expected_type"),
    [
        ("groq", "groq_api_key", ChatGroq),
        ("openai", "openai_api_key", ChatOpenAI),
        ("ollama", None, ChatOpenAI),
        ("vllm", None, ChatOpenAI),
    ],
)
def test_factory_maps_provider_without_embedding_vendor_coupling(
    provider: str, api_key_field: str | None, expected_type: type
) -> None:
    values: dict[str, object] = {
        "llm_provider": provider,
        "llm_model": "test-model",
        "llm_timeout_seconds": 5,
    }
    if api_key_field:
        values[api_key_field] = "test-key"
    settings = Settings(_env_file=None, **values)
    wrapper = build_llm_provider(settings)
    assert isinstance(wrapper._model, expected_type)
    assert wrapper.capabilities.tool_calling is True


def test_factory_rejects_unknown_provider() -> None:
    settings = Settings(_env_file=None, llm_provider="unknown")
    with pytest.raises(ValidationError, match="Unsupported LLM_PROVIDER"):
        build_llm_provider(settings)


def test_explicit_capability_override_is_respected() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="ollama",
        llm_model="llama3",
        llm_supports_tools=False,
        llm_supports_structured_output=True,
    )
    wrapper = build_llm_provider(settings)
    assert wrapper.capabilities == LLMProviderCapabilities(
        tool_calling=False, structured_output=True
    )


@pytest.mark.asyncio
async def test_provider_retries_rate_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr("app.llm.provider.asyncio.sleep", no_sleep)
    model = FlakyChatModel(failures=1)
    provider = LangChainLLMProvider(
        model,
        LLMProviderCapabilities(tool_calling=True, structured_output=True),
        timeout_seconds=2,
        max_retries=2,
    )
    response = await provider.invoke([LLMMessage(role="user", content="hi")])
    assert response.content == "recovered"
    assert model.attempts == 2


@pytest.mark.asyncio
async def test_provider_blocks_tools_when_capability_is_false() -> None:
    provider = LangChainLLMProvider(
        FlakyChatModel(),
        LLMProviderCapabilities(tool_calling=False, structured_output=False),
    )
    from langchain_core.tools import StructuredTool

    async def noop(value: str) -> str:
        """No-op tool."""
        return value

    tool = StructuredTool.from_function(coroutine=noop, name="noop", description="No-op")
    with pytest.raises(ValidationError, match="tool calling"):
        await provider.invoke([LLMMessage(role="user", content="hi")], tools=[tool])


def test_tool_calls_are_normalized() -> None:
    message = AIMessage(
        content="",
        tool_calls=[{"name": "lookup_orders", "args": {"limit": 1}, "id": "call-1"}],
    )
    normalized = LangChainLLMProvider._normalize(message, structured=False)
    assert normalized.tool_calls == (
        LLMToolCall(id="call-1", name="lookup_orders", args={"limit": 1}),
    )
