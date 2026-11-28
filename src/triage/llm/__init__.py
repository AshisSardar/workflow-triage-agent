"""Single entry point for all LLM access (mock this package in tests)."""

from triage.llm.factory import LLMConfigError, get_llm

__all__ = ["LLMConfigError", "get_llm"]
