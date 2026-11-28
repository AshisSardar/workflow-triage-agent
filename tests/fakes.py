"""A fake chat model for tests: returns canned structured outputs, records every call."""

from typing import Any

from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from triage.models.outputs import ClassifyOutput, PrioritizeOutput, RouteOutput

TOKENS_PER_CALL = 42
Canned = BaseModel | Exception | list[BaseModel | Exception]


class FakeStructuredLLM:
    """Implements the `with_structured_output(..., include_raw=True)` contract."""

    def __init__(
        self,
        responses: dict[type[BaseModel], Canned] | None = None,
        tokens: int = TOKENS_PER_CALL,
    ) -> None:
        """`responses[schema]` is one canned reply, or a list replayed call by call
        (e.g. [primary, check] for the two classify passes)."""
        self.responses: dict[type[BaseModel], Canned] = {
            ClassifyOutput: ClassifyOutput(
                category="incident", confidence=0.91, reasoning="Something is broken."
            ),
            PrioritizeOutput: PrioritizeOutput(
                priority="P3", confidence=0.8, reasoning="Single team affected."
            ),
            RouteOutput: RouteOutput(
                team="Database", confidence=0.88, reasoning="Database error in the body."
            ),
            **(responses or {}),
        }
        self.tokens = tokens
        self.calls: list[tuple[type[BaseModel], list[BaseMessage]]] = []

    def with_structured_output(
        self, schema: type[BaseModel], *, include_raw: bool = False, **kwargs: Any
    ) -> Runnable[Any, Any]:
        assert include_raw, "triage.llm.structured must request include_raw=True"

        def respond(messages: list[BaseMessage]) -> dict[str, Any]:
            self.calls.append((schema, messages))
            canned = self.responses[schema]
            if isinstance(canned, list):
                n = sum(1 for s, _ in self.calls if s is schema)
                canned = canned[min(n, len(canned)) - 1]
            if isinstance(canned, Exception):
                raise canned
            raw = AIMessage(
                content="",
                usage_metadata={
                    "input_tokens": self.tokens - 10,
                    "output_tokens": 10,
                    "total_tokens": self.tokens,
                },
            )
            return {"raw": raw, "parsed": canned, "parsing_error": None}

        return RunnableLambda(respond)

    def prompts_for(self, schema: type[BaseModel]) -> list[str]:
        """All message texts sent for `schema` (system + user)."""
        return [str(m.content) for s, msgs in self.calls if s is schema for m in msgs]
