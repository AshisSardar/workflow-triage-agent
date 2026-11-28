"""Phase 1 smoke tests: config loads, factory validates, optional live LLM call."""

import pytest
from pydantic import ValidationError

from triage.config import Settings, get_settings
from triage.llm import LLMConfigError, get_llm


def make_settings(**overrides: object) -> Settings:
    """Build Settings without reading .env (process env vars still apply)."""
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("LLM_PROVIDER", "CONFIDENCE_THRESHOLD", "LLM_MODEL"):
        monkeypatch.delenv(var, raising=False)
    s = make_settings()
    assert s.llm_provider == "anthropic"
    assert s.confidence_threshold == 0.75


def test_env_vars_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("CONFIDENCE_THRESHOLD", "0.9")
    s = make_settings()
    assert s.llm_provider == "openai"
    assert s.confidence_threshold == 0.9


def test_invalid_threshold_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(confidence_threshold=1.5)


def test_invalid_provider_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(llm_provider="not-a-provider")


def test_secrets_not_leaked_in_repr() -> None:
    s = make_settings(anthropic_api_key="sk-secret-value")
    assert "sk-secret-value" not in repr(s)


def test_get_llm_requires_model() -> None:
    with pytest.raises(LLMConfigError, match="LLM_MODEL"):
        get_llm(make_settings(llm_model=None, anthropic_api_key="x"))


def test_get_llm_requires_key() -> None:
    with pytest.raises(LLMConfigError, match="API key"):
        get_llm(make_settings(llm_provider="openai", llm_model="m", openai_api_key=None))


@pytest.mark.parametrize(
    ("provider", "key_field", "cls_name"),
    [
        ("openai", "openai_api_key", "ChatOpenAI"),
        ("anthropic", "anthropic_api_key", "ChatAnthropic"),
        ("gemini", "google_api_key", "ChatGoogleGenerativeAI"),
        ("groq", "groq_api_key", "ChatGroq"),
    ],
)
def test_get_llm_builds_each_provider(provider: str, key_field: str, cls_name: str) -> None:
    """Construction only, no network call."""
    s = make_settings(llm_provider=provider, llm_model="test-model", **{key_field: "dummy"})
    assert type(get_llm(s)).__name__ == cls_name


def _live_settings() -> Settings | None:
    get_settings.cache_clear()
    s = get_settings()
    key = s.api_key_for(s.llm_provider)
    if s.llm_model and key is not None and key.get_secret_value():
        return s
    return None


@pytest.mark.live
def test_live_llm_call() -> None:
    s = _live_settings()
    if s is None:
        pytest.skip("No LLM_MODEL / API key for the configured provider in .env")
    reply = get_llm(s).invoke("Reply with the single word: pong")
    assert isinstance(reply.content, (str, list))
    assert reply.content
