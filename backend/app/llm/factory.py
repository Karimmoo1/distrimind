"""Central provider factory: vendor choice is an environment decision only."""

from __future__ import annotations

import asyncio
import weakref

from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI

from app.core.config import Settings, get_settings
from app.core.errors import ValidationError
from app.llm.provider import LLMProvider, LLMProviderCapabilities, LangChainLLMProvider

# Defaults are deliberately conservative. Open-source serving stacks expose an
# OpenAI-compatible API, but tool/JSON support depends on the loaded model.
_PROVIDER_DEFAULTS: dict[str, LLMProviderCapabilities] = {
    "groq": LLMProviderCapabilities(tool_calling=True, structured_output=True),
    "openai": LLMProviderCapabilities(tool_calling=True, structured_output=True),
    "ollama": LLMProviderCapabilities(tool_calling=True, structured_output=False),
    "vllm": LLMProviderCapabilities(tool_calling=True, structured_output=False),
}


def _capabilities(settings: Settings, provider: str) -> LLMProviderCapabilities:
    defaults = _PROVIDER_DEFAULTS[provider]
    return LLMProviderCapabilities(
        tool_calling=(
            defaults.tool_calling
            if settings.llm_supports_tools is None
            else settings.llm_supports_tools
        ),
        structured_output=(
            defaults.structured_output
            if settings.llm_supports_structured_output is None
            else settings.llm_supports_structured_output
        ),
    )


def build_llm_provider(settings: Settings | None = None) -> LLMProvider:
    """Build the configured chat model without leaking vendor choices to agents."""
    config = settings or get_settings()
    provider = config.llm_provider.strip().lower()
    if provider not in _PROVIDER_DEFAULTS:
        raise ValidationError(
            f"Unsupported LLM_PROVIDER '{provider}'. Expected one of: "
            + ", ".join(sorted(_PROVIDER_DEFAULTS))
        )
    capabilities = _capabilities(config, provider)
    common = {
        "model": config.llm_model,
        "temperature": config.llm_temperature,
        "timeout": config.llm_timeout_seconds,
        "max_retries": 0,  # Retries are handled uniformly in LangChainLLMProvider.
    }

    if provider == "groq":
        if not config.groq_api_key:
            raise ValidationError("GROQ_API_KEY is required when LLM_PROVIDER=groq")
        model = ChatGroq(api_key=config.groq_api_key, **common)
    elif provider == "openai":
        if not config.openai_api_key:
            raise ValidationError("OPENAI_API_KEY is required when LLM_PROVIDER=openai")
        model = ChatOpenAI(api_key=config.openai_api_key, **common)
    elif provider == "ollama":
        # Ollama exposes an OpenAI-compatible endpoint and does not require a key.
        model = ChatOpenAI(
            base_url=config.ollama_base_url,
            api_key="ollama",
            **common,
        )
    else:
        model = ChatOpenAI(
            base_url=config.vllm_base_url,
            api_key=config.vllm_api_key or "vllm",
            **common,
        )

    return LangChainLLMProvider(
        model,
        capabilities,
        timeout_seconds=config.llm_timeout_seconds,
        max_retries=config.llm_max_retries,
    )


# The chat model's async HTTP client keeps pooled connections that belong to the
# event loop that opened them. Celery runs every task in a new event loop
# (asyncio.run), so a process-wide cache gives task 2 connections from task 1's
# closed loop. Cache one provider per running event loop instead.
_providers_by_loop: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, LLMProvider] = (
    weakref.WeakKeyDictionary()
)
_provider_outside_loop: LLMProvider | None = None


def get_llm_provider() -> LLMProvider:
    """One cached provider per event loop; tests inject their own implementation."""
    global _provider_outside_loop
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # called from sync code (e.g. a FastAPI sync dependency)
        if _provider_outside_loop is None:
            _provider_outside_loop = build_llm_provider()
        return _provider_outside_loop
    provider = _providers_by_loop.get(loop)
    if provider is None:
        provider = build_llm_provider()
        _providers_by_loop[loop] = provider
    return provider
