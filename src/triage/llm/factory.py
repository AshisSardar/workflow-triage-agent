"""Build a LangChain chat model for the configured provider.

Provider packages are imported lazily so only the selected one has to load.
"""

from langchain_core.language_models.chat_models import BaseChatModel

from triage.config import Settings, get_settings


class LLMConfigError(RuntimeError):
    """Raised when the LLM settings are incomplete or invalid."""


def get_llm(settings: Settings | None = None) -> BaseChatModel:
    """Return a chat model for `settings.llm_provider` / `settings.llm_model`."""
    settings = settings or get_settings()
    provider = settings.llm_provider

    if not settings.llm_model:
        raise LLMConfigError("LLM_MODEL is not set.")
    api_key = settings.api_key_for(provider)
    if api_key is None or not api_key.get_secret_value():
        raise LLMConfigError(f"No API key configured for provider '{provider}'.")

    # SDK retries off: triage.llm.retry.RetryPolicy is the single, logged retry layer.
    common = {
        "model": settings.llm_model,
        "api_key": api_key,
        "temperature": settings.llm_temperature,
        "timeout": settings.llm_timeout_seconds,
        "max_retries": 0,
    }

    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(**common)
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(**common)
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(**common)
    if provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(**common)

    raise LLMConfigError(f"Unsupported LLM_PROVIDER '{provider}'.")
