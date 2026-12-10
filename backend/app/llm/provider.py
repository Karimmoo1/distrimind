"""Normalized chat-model interface used by every agent.

The rest of the application never depends on a concrete vendor SDK. A provider
exposes only normalized messages, tool calls and an explicit capability set so
that agents can refuse an operation instead of assuming every model behaves
the same way.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from pydantic import BaseModel

from app.core.errors import AgentError, DependencyUnavailableError, ValidationError
from app.core.logging import get_logger
from app.observability.langfuse import observed, record_generation_usage
from app.observability.metrics import LLM_CALLS, LLM_DURATION, LLM_FAILURES

logger = get_logger(__name__)

MessageRole = Literal["system", "user", "assistant", "tool"]


@dataclass(frozen=True, slots=True)
class LLMProviderCapabilities:
    """Capabilities that must be verified before binding tools or structured output."""

    tool_calling: bool
    structured_output: bool


@dataclass(frozen=True, slots=True)
class LLMMessage:
    role: MessageRole
    content: str
    tool_call_id: str | None = None
    name: str | None = None
    # For an assistant turn that requested tools: the calls it made, so each
    # following tool result can be matched to its call (id and function name).
    tool_calls: tuple[LLMToolCall, ...] = ()


@dataclass(frozen=True, slots=True)
class LLMToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True, slots=True)
class LLMResponse:
    content: str
    tool_calls: tuple[LLMToolCall, ...] = ()
    usage: dict[str, Any] | None = None


@runtime_checkable
class LLMProvider(Protocol):
    capabilities: LLMProviderCapabilities

    async def invoke(
        self,
        messages: Sequence[LLMMessage],
        *,
        tools: Sequence[BaseTool] | None = None,
        response_format: type[BaseModel] | None = None,
    ) -> LLMResponse: ...


def _to_langchain_message(message: LLMMessage) -> BaseMessage:
    if message.role == "system":
        return SystemMessage(content=message.content)
    if message.role == "user":
        return HumanMessage(content=message.content)
    if message.role == "assistant":
        return AIMessage(
            content=message.content,
            tool_calls=[
                {"id": call.id, "name": call.name, "args": call.args, "type": "tool_call"}
                for call in message.tool_calls
            ],
        )
    if message.tool_call_id is None:
        raise ValidationError("Tool messages require a tool_call_id")
    return ToolMessage(
        content=message.content,
        tool_call_id=message.tool_call_id,
        name=message.name,
        # langchain_groq only sends "name" from additional_kwargs.
        additional_kwargs={"name": message.name} if message.name else {},
    )


def _is_retryable(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if status in {408, 409, 425, 429, 500, 502, 503, 504}:
        return True
    status = getattr(exc, "response", None)
    status_code = getattr(status, "status_code", None)
    if status_code in {408, 409, 425, 429, 500, 502, 503, 504}:
        return True
    text = f"{type(exc).__name__} {exc}".lower()
    return any(
        token in text
        for token in (
            "ratelimit",
            "rate limit",
            "temporarily unavailable",
            "timed out",
            "timeout",
            "service unavailable",
            "internal server error",
        )
    )


class LangChainLLMProvider:
    """Wraps a LangChain chat model with bounded retries and explicit capabilities."""

    def __init__(
        self,
        model: Any,
        capabilities: LLMProviderCapabilities,
        *,
        timeout_seconds: int = 30,
        max_retries: int = 2,
    ) -> None:
        if timeout_seconds < 1 or max_retries < 0:
            raise ValidationError("Invalid LLM timeout or retry configuration")
        self._model = model
        self.capabilities = capabilities
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries

    @observed(name="llm.invoke", as_type="generation")
    async def invoke(
        self,
        messages: Sequence[LLMMessage],
        *,
        tools: Sequence[BaseTool] | None = None,
        response_format: type[BaseModel] | None = None,
    ) -> LLMResponse:
        started = time.perf_counter()
        provider_name = type(self._model).__name__
        LLM_CALLS.labels(provider_name).inc()
        if not messages:
            raise ValidationError("LLM invocation requires at least one message")
        if tools and not self.capabilities.tool_calling:
            raise ValidationError("Configured model does not support tool calling")
        if response_format and not self.capabilities.structured_output:
            raise ValidationError("Configured model does not support structured output")
        if tools and response_format:
            raise ValidationError("Choose either tools or structured output, not both")

        bound: Any = self._model
        if tools:
            bound = bound.bind_tools(list(tools))
        if response_format:
            bound = bound.with_structured_output(response_format)
        payload = [_to_langchain_message(message) for message in messages]

        for attempt in range(self._max_retries + 1):
            try:
                response = await asyncio.wait_for(
                    bound.ainvoke(payload), timeout=self._timeout_seconds
                )
                normalized = self._normalize(response, structured=response_format is not None)
                latency_ms = (time.perf_counter() - started) * 1000
                LLM_DURATION.labels(provider_name).observe(latency_ms / 1000)
                record_generation_usage(
                    model=str(getattr(self._model, "model_name", provider_name)),
                    usage=normalized.usage,
                    latency_ms=latency_ms,
                )
                return normalized
            except asyncio.TimeoutError as exc:
                logger.warning("llm_timeout", extra={"attempt": attempt + 1})
                if attempt >= self._max_retries:
                    LLM_FAILURES.labels(provider_name).inc()
                    raise DependencyUnavailableError("LLM request timed out") from exc
            except Exception as exc:  # noqa: BLE001 - vendor exceptions vary by provider
                if not _is_retryable(exc) or attempt >= self._max_retries:
                    LLM_FAILURES.labels(provider_name).inc()
                    if _is_retryable(exc):
                        logger.warning("llm_retries_exhausted", extra={"attempt": attempt + 1})
                        raise DependencyUnavailableError("LLM provider is unavailable") from exc
                    raise AgentError(f"LLM invocation failed: {exc}") from exc
                logger.warning(
                    "llm_retry",
                    extra={"attempt": attempt + 1, "reason": type(exc).__name__},
                )
            await asyncio.sleep(min(2**attempt, 4))

        LLM_FAILURES.labels(provider_name).inc()
        raise DependencyUnavailableError("LLM provider is unavailable")

    @staticmethod
    def _normalize(response: Any, *, structured: bool) -> LLMResponse:
        if structured:
            if isinstance(response, BaseModel):
                content = response.model_dump_json()
            elif isinstance(response, dict):
                content = json.dumps(response, ensure_ascii=False, default=str)
            else:
                content = str(response)
            return LLMResponse(content=content)

        if isinstance(response, str):
            return LLMResponse(content=response)
        if not isinstance(response, AIMessage):
            return LLMResponse(content=str(response))

        tool_calls: list[LLMToolCall] = []
        for call in response.tool_calls or []:
            tool_calls.append(
                LLMToolCall(
                    id=str(call.get("id", "")),
                    name=str(call.get("name", "")),
                    args=dict(call.get("args") or {}),
                )
            )
        if response.invalid_tool_calls:
            names = [str(call.get("name", "unknown")) for call in response.invalid_tool_calls]
            raise AgentError(f"LLM returned invalid tool calls: {', '.join(names)}")
        usage = None
        if isinstance(response.usage_metadata, dict):
            usage = dict(response.usage_metadata)
        return LLMResponse(
            content=response.content if isinstance(response.content, str) else str(response.content),
            tool_calls=tuple(tool_calls),
            usage=usage,
        )
