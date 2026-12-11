"""Direct provider adapters using the OpenAI-compatible chat-completions API."""

from .openrouter_adapter import OpenRouterAdapter


class GeminiAdapter(OpenRouterAdapter):
    name = "gemini"
    provider_label = "Gemini"
    api_key_env = "GEMINI_API_KEY"
    model_env = "GEMINI_MODEL"
    default_model = "gemini-3.5-flash-lite"
    base_url_env = "GEMINI_BASE_URL"
    default_base_url = "https://generativelanguage.googleapis.com/v1beta/openai"
    timeout_env = "GEMINI_TIMEOUT"


class OpenAIAdapter(OpenRouterAdapter):
    name = "openai"
    provider_label = "OpenAI"
    api_key_env = "OPENAI_API_KEY"
    model_env = "OPENAI_MODEL"
    default_model = "gpt-4.1-mini"
    base_url_env = "OPENAI_BASE_URL"
    default_base_url = "https://api.openai.com/v1"
    timeout_env = "OPENAI_TIMEOUT"
