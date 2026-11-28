"""Wrap a node so every execution writes exactly one triage.agent_decisions row."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any
from uuid import UUID

from langgraph.errors import GraphBubbleUp
from pydantic_core import to_jsonable_python

from triage.db import repository as repo
from triage.graph.deps import TriageDeps
from triage.graph.state import TriageState
from triage.logs import log_event
from triage.models.records import NewDecision, NodeName

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class NodeResult:
    """What a node decided: the state update plus what goes in the audit row."""

    update: dict[str, Any]
    output: dict[str, Any]
    confidence: float | None = None
    reasoning: str | None = None
    tokens: int | None = None
    uses_llm: bool = False
    extra_input: dict[str, Any] = field(default_factory=dict)  # e.g. the team list shown


NodeFn = Callable[[TriageState, TriageDeps], NodeResult]


def _jsonable(value: Any) -> dict[str, Any]:
    return to_jsonable_python(value)


def audited_node(
    name: NodeName, fn: NodeFn, deps: TriageDeps
) -> Callable[[TriageState], dict[str, Any]]:
    """Return a LangGraph node that runs `fn` and records its decision (or its failure)."""

    def node(state: TriageState) -> dict[str, Any]:
        run_id = UUID(state["run_id"])
        work_item_id = state["work_item"].id
        start = perf_counter()

        def record(result: NodeResult | None, error: Exception | None) -> None:
            uses_llm = result.uses_llm if result else name in _LLM_NODES
            latency_ms = round((perf_counter() - start) * 1000)
            repo.record_decision(
                deps.conn,
                NewDecision(
                    run_id=run_id,
                    work_item_id=work_item_id,
                    node_name=name,
                    input=_jsonable({**state, **(result.extra_input if result else {})}),
                    output=(
                        _jsonable(result.output)
                        if result
                        else {"error": type(error).__name__, "message": str(error)[:500]}
                    ),
                    confidence=result.confidence if result else None,
                    reasoning=result.reasoning if result else None,
                    model=deps.model_name if uses_llm else None,
                    prompt_version=deps.prompt_version if uses_llm else None,
                    latency_ms=latency_ms,
                    tokens=result.tokens if result else None,
                ),
            )
            fields = {"run_id": str(run_id), "work_item_id": work_item_id, "node": name}
            if result:
                log_event(
                    log,
                    logging.INFO,
                    "node_completed",
                    **fields,
                    latency_ms=latency_ms,
                    tokens=result.tokens,
                    confidence=result.confidence,
                )
            else:
                log_event(
                    log,
                    logging.ERROR,
                    "node_failed",
                    **fields,
                    latency_ms=latency_ms,
                    error=type(error).__name__,
                    detail=str(error)[:200],
                )

        try:
            result = fn(state, deps)
        except GraphBubbleUp:
            # interrupt(): the node is paused, not finished. It re-runs on resume and is
            # audited then, so each node still gets exactly one row.
            raise
        except Exception as e:
            record(None, e)
            raise
        record(result, None)
        return result.update

    node.__name__ = f"{name}_node"
    return node


_LLM_NODES: frozenset[str] = frozenset({"classify", "prioritize", "route"})
