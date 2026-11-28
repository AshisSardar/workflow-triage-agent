"""Run the real graph over labelled items without leaving anything in the database.

Each item runs inside one outer transaction that is always rolled back, with an in-memory
checkpointer, so the dev DB's SLA rules and teams are used but no audit rows, runs or paused
items remain. LLM calls use a patient retry policy (free-tier rate limits are per minute);
an item that still fails becomes a failed Prediction and the run continues.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from langchain_core.runnables import Runnable, RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

from triage.db import repository as repo
from triage.db.checkpointer import SERDE
from triage.db.repository import Conn
from triage.eval.metrics import GATE_KEYS, Prediction
from triage.llm.retry import RetryPolicy
from triage.llm.structured import StructuredOutputModel
from triage.models.dataset import DatasetItem
from triage.models.records import NewWorkItem
from triage.run import run_item

EVAL_REF_PREFIX = "EVAL-"


class UsageMeter:
    """Wraps a chat model and adds up input/output tokens from every structured call."""

    def __init__(self, llm: StructuredOutputModel) -> None:
        self.llm = llm
        self.input_tokens = 0
        self.output_tokens = 0

    def with_structured_output(
        self, schema: type[BaseModel], *, include_raw: bool = False, **kwargs: Any
    ) -> Runnable[Any, Any]:
        inner = self.llm.with_structured_output(schema, include_raw=include_raw, **kwargs)
        return inner | RunnableLambda(self._record)

    def _record(self, reply: Any) -> Any:
        usage = getattr(
            reply.get("raw") if isinstance(reply, dict) else None, "usage_metadata", None
        )
        if usage:
            self.input_tokens += usage.get("input_tokens", 0)
            self.output_tokens += usage.get("output_tokens", 0)
        return reply

    def snapshot(self) -> tuple[int, int]:
        return self.input_tokens, self.output_tokens


@dataclass(frozen=True)
class EvalConfig:
    model_name: str | None
    prompt_version: str
    threshold: float  # used inside the graph run; metrics re-score every threshold offline
    max_attempts: int = 7  # per LLM call; waits 10s, 20s, 40s, then 90s (or retry-after)

    def retry_policy(self, sleep: Callable[[float], None]) -> RetryPolicy:
        return RetryPolicy(self.max_attempts, base_delay=10.0, max_delay=90.0, sleep=sleep)


ProgressFn = Callable[[int, int, Prediction], None]


def _predict_once(
    conn: Conn, item: DatasetItem, llm: UsageMeter, cfg: EvalConfig, retry: RetryPolicy
) -> Prediction:
    before_in, before_out = llm.snapshot()
    start = perf_counter()
    with conn.transaction():  # savepoint: a failed attempt leaves nothing behind
        wi = repo.create_work_item(
            conn,
            NewWorkItem(
                source=item.source,
                title=item.title,
                body=item.body,
                reporter=item.reporter,
                external_ref=EVAL_REF_PREFIX + item.external_ref,
                created_at=item.created_at,
            ),
        )
        outcome = run_item(
            conn,
            wi.id,
            llm=llm,
            model_name=cfg.model_name,
            prompt_version=cfg.prompt_version,
            checkpointer=InMemorySaver(serde=SERDE),
            confidence_threshold=cfg.threshold,
            retry=retry,
        )
    s = outcome.state
    after_in, after_out = llm.snapshot()
    return Prediction(
        ref=item.external_ref,
        hard_type=item.hard_type,
        expected_review=item.expected_review,
        truth=item.labels,
        category=s.get("category"),
        priority=s.get("priority"),
        llm_priority=s.get("llm_priority"),
        team=s.get("team"),
        gate_state={k: s[k] for k in GATE_KEYS if k in s},  # type: ignore[literal-required]
        latency_ms=outcome.run.total_latency_ms,
        wall_ms=round((perf_counter() - start) * 1000),
        tokens=outcome.run.total_tokens,
        input_tokens=after_in - before_in,
        output_tokens=after_out - before_out,
    )


def predict(
    conn: Conn,
    item: DatasetItem,
    llm: UsageMeter,
    cfg: EvalConfig,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> Prediction:
    """One item; an error that survives the LLM retry policy becomes a failed Prediction."""
    try:
        return _predict_once(conn, item, llm, cfg, cfg.retry_policy(sleep))
    except Exception as e:
        return Prediction(
            ref=item.external_ref,
            hard_type=item.hard_type,
            expected_review=item.expected_review,
            truth=item.labels,
            error=f"{type(e).__name__}: {str(e)[:200]}",
        )


def evaluate(
    conn: Conn,
    items: Sequence[DatasetItem],
    llm: StructuredOutputModel,
    cfg: EvalConfig,
    *,
    progress: ProgressFn | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Prediction]:
    """Predict every item; all database writes are rolled back at the end."""
    meter = UsageMeter(llm)
    preds: list[Prediction] = []
    with conn.transaction(force_rollback=True):
        for i, item in enumerate(items, 1):
            pred = predict(conn, item, meter, cfg, sleep=sleep)
            preds.append(pred)
            if progress:
                progress(i, len(items), pred)
    return preds
