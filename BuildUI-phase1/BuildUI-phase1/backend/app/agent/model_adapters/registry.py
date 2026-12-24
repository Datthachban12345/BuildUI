import os
from typing import Optional

from .base import ModelAdapter
from .deterministic_adapter import DeterministicAdapter
from .native_adapters import GeminiAdapter, OpenAIAdapter
from .openrouter_adapter import OpenRouterAdapter


def get_adapter() -> ModelAdapter:
    """Select a provider explicitly, or the first configured provider in auto mode."""
    requested = os.getenv("LLM_PROVIDER", "auto").strip().lower()
    factories = {
        "openrouter": OpenRouterAdapter,
        "gemini": GeminiAdapter,
        "openai": OpenAIAdapter,
    }
    if requested in {"chatgpt", "gpt"}:
        requested = "openai"
    if requested == "deterministic":
        return DeterministicAdapter()
    if requested in factories:
        return factories[requested]()
    if requested == "auto":
        for adapter_type in (OpenRouterAdapter, GeminiAdapter, OpenAIAdapter):
            adapter = adapter_type()
            if adapter.api_key:
                return adapter
        return DeterministicAdapter()
    raise ValueError(
        "Unsupported LLM_PROVIDER. Choose auto, openrouter, gemini, openai/chatgpt, or deterministic."
    )


def configured_provider() -> str:
    return get_adapter().name
