"""Application settings, loaded from environment variables and `.env`."""

from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    from triage.llm.retry import RetryPolicy

LLMProvider = Literal["openai", "anthropic", "gemini", "groq"]


class Settings(BaseSettings):
    """Typed configuration. Field names map to upper-case env vars (e.g. LLM_PROVIDER)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Runtime login (triage_app): DML only, owns nothing.
    database_url: SecretStr | None = None
    # Schema owner login (triage_owner): used only by migrations.
    migration_database_url: SecretStr | None = None
    # Same pair for pytest; the DB name must contain "test" (tests drop the schema).
    test_database_url: SecretStr | None = None
    test_migration_database_url: SecretStr | None = None
    # Superuser login, used only by `triage.db.bootstrap` (one-time role/database setup).
    admin_database_url: SecretStr | None = None

    llm_provider: LLMProvider = "anthropic"
    llm_model: str | None = None
    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    # Per-request timeout, and total attempts per LLM call (transient errors only).
    llm_timeout_seconds: float = Field(default=60.0, gt=0)
    llm_max_attempts: int = Field(default=3, ge=1, le=10)

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "text"] = "json"

    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    google_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None

    confidence_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    # Folder under src/triage/prompts/ to load prompts from; recorded on every LLM decision.
    prompt_version: str = Field(default="v1", pattern=r"^v\d+$")

    def api_key_for(self, provider: LLMProvider) -> SecretStr | None:
        """Return the API key configured for `provider`, if any."""
        keys: dict[LLMProvider, SecretStr | None] = {
            "openai": self.openai_api_key,
            "anthropic": self.anthropic_api_key,
            "gemini": self.google_api_key,
            "groq": self.groq_api_key,
        }
        return keys[provider]

    def retry_policy(self) -> "RetryPolicy":
        from triage.llm.retry import RetryPolicy

        return RetryPolicy(max_attempts=self.llm_max_attempts)


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance (cached)."""
    return Settings()
