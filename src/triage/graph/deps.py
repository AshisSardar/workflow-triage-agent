"""Everything a node needs besides the state, passed in when the graph is built."""

from dataclasses import dataclass, field

from triage.db.repository import Conn
from triage.llm.retry import RetryPolicy
from triage.llm.structured import StructuredOutputModel


class LLMNotConfigured(RuntimeError):
    """An LLM node ran in a graph built without a model (e.g. a resume-only graph)."""


@dataclass(frozen=True)
class TriageDeps:
    conn: Conn
    llm: StructuredOutputModel | None  # None is fine when only resuming after review
    model_name: str | None  # recorded on LLM decisions
    prompt_version: str  # folder under src/triage/prompts/
    confidence_threshold: float = 0.75
    retry: RetryPolicy = field(default_factory=RetryPolicy)  # per LLM call

    def require_llm(self) -> StructuredOutputModel:
        if self.llm is None:
            raise LLMNotConfigured("this graph was built without an LLM")
        return self.llm
