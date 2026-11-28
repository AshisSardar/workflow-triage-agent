"""The one place LLM calls happen: structured output, retries and token accounting.

Nodes call `invoke_structured`; tests pass a fake model that implements
`with_structured_output`, so no network is needed.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from pydantic import BaseModel

from triage.llm.retry import NO_RETRY, RetryPolicy, is_transient


class StructuredOutputModel(Protocol):
    """What we need from a chat model (BaseChatModel satisfies it)."""

    def with_structured_output(
        self, schema: type[BaseModel], *, include_raw: bool = False, **kwargs: Any
    ) -> Runnable[Any, Any]: ...


class LLMOutputError(RuntimeError):
    """The model's reply could not be parsed into the requested schema."""


def is_retryable(error: BaseException) -> bool:
    """Transient provider errors, and malformed structured output (a re-ask often works)."""
    return isinstance(error, LLMOutputError) or is_transient(error)


@dataclass(frozen=True)
class StructuredResult[T: BaseModel]:
    parsed: T
    tokens: int | None


def build_messages(system: str, user: str) -> list[BaseMessage]:
    return [SystemMessage(content=system), HumanMessage(content=user)]


def _invoke_once[T: BaseModel](
    llm: StructuredOutputModel, schema: type[T], messages: list[BaseMessage]
) -> StructuredResult[T]:
    reply = llm.with_structured_output(schema, include_raw=True).invoke(messages)
    parsed, error = reply.get("parsed"), reply.get("parsing_error")
    if error is not None or not isinstance(parsed, schema):
        raise LLMOutputError(f"{schema.__name__}: could not parse model output ({error!r})")
    usage = getattr(reply.get("raw"), "usage_metadata", None) or {}
    return StructuredResult(parsed=parsed, tokens=usage.get("total_tokens"))


def invoke_structured[T: BaseModel](
    llm: StructuredOutputModel,
    schema: type[T],
    messages: list[BaseMessage],
    *,
    retry: RetryPolicy = NO_RETRY,
) -> StructuredResult[T]:
    """Call `llm` with `schema` as structured output; return the parsed object and tokens.

    Tokens of failed attempts are not counted (providers report usage only on success).
    """
    return retry.call(
        lambda: _invoke_once(llm, schema, messages),
        what=schema.__name__,
        retry_on=is_retryable,
    )
