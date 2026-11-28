"""Triage one work item: runs until finalize, or pauses for human review.

python -m uv run python -m triage.run --item-id 42
python -m uv run python -m triage.run --ref WI-0042
"""

import argparse
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from triage.config import get_settings
from triage.db import repository as repo
from triage.db.checkpointer import open_checkpointer
from triage.db.connection import connect
from triage.db.repository import Conn
from triage.graph.builder import build_graph
from triage.graph.deps import TriageDeps
from triage.graph.state import TicketInput, TriageState
from triage.llm.retry import RetryPolicy
from triage.llm.structured import StructuredOutputModel
from triage.logs import configure_from_settings, log_event
from triage.models.records import AgentRun, RunStatus

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunOutcome:
    run: AgentRun
    state: TriageState
    interrupt: dict[str, Any] | None  # proposal shown to the reviewer, if paused

    @property
    def paused(self) -> bool:
        return self.interrupt is not None


def thread_config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


NodeCallback = Callable[[str, AgentRun], None]
"""Called after each node finishes (its audit row is already written): (node_name, run)."""


def settle(
    conn: Conn,
    graph: CompiledStateGraph,
    run: AgentRun,
    invoke_input: Any,
    *,
    status_on_error: RunStatus = "failed",
    on_node: NodeCallback | None = None,
) -> RunOutcome:
    """Run the graph for `run`'s thread and record whether it paused or completed."""
    config = thread_config(run.thread_id)
    try:
        for chunk in graph.stream(invoke_input, config, stream_mode="updates"):
            for node_name in chunk:
                if on_node is not None and not node_name.startswith("__"):
                    on_node(node_name, run)
    except Exception as e:
        repo.set_run_status(conn, run.run_id, status_on_error)
        log_event(
            log,
            logging.ERROR,
            "run_failed",
            run_id=str(run.run_id),
            work_item_id=run.work_item_id,
            status=status_on_error,
            error=type(e).__name__,
        )
        raise
    snapshot = graph.get_state(config)
    status: RunStatus = "awaiting_review" if snapshot.interrupts else "completed"
    updated = repo.set_run_status(conn, run.run_id, status)
    values = snapshot.values
    log_event(
        log,
        logging.INFO,
        "run_settled",
        run_id=str(run.run_id),
        work_item_id=run.work_item_id,
        status=status,
        category=values.get("category"),
        priority=values.get("priority"),
        team=values.get("team"),
        tokens=updated.total_tokens,
        latency_ms=updated.total_latency_ms,
    )
    interrupt = snapshot.interrupts[0].value if snapshot.interrupts else None
    return RunOutcome(updated, values, interrupt)  # type: ignore[arg-type]


def run_item(
    conn: Conn,
    work_item_id: int,
    *,
    llm: StructuredOutputModel,
    model_name: str | None,
    prompt_version: str,
    checkpointer: BaseCheckpointSaver,
    confidence_threshold: float = 0.75,
    retry: RetryPolicy | None = None,
    on_node: NodeCallback | None = None,
) -> RunOutcome:
    """Create an agent run and execute the graph until it finishes or pauses for review.

    Does not commit; use an autocommit connection to keep partial audit trails on failure.
    `retry` applies to each LLM call (default: LLM_MAX_ATTEMPTS from settings).
    """
    item = repo.get_work_item(conn, work_item_id)
    if item is None:
        raise repo.NotFoundError(f"work item {work_item_id} not found")
    run = repo.start_run(
        conn,
        item.id,
        thread_id=f"wi-{item.id}-{uuid4().hex[:12]}",
        model=model_name,
        prompt_version=prompt_version,
    )
    deps = TriageDeps(
        conn=conn,
        llm=llm,
        model_name=model_name,
        prompt_version=prompt_version,
        confidence_threshold=confidence_threshold,
        retry=retry or get_settings().retry_policy(),
    )
    initial: TriageState = {
        "run_id": str(run.run_id),
        "work_item": TicketInput.model_validate(item.model_dump()),
    }
    try:
        return settle(conn, build_graph(deps, checkpointer), run, initial, on_node=on_node)
    except Exception:
        repo.set_work_item_status(conn, item.id, "new")  # so it can be retried
        raise


def print_decisions(conn: Conn, run_id: UUID) -> None:
    for d in repo.list_decisions(conn, run_id):
        conf = f"{d.confidence:.2f}" if d.confidence is not None else "  - "
        print(
            f"  {d.node_name:<16} conf={conf} {d.latency_ms:>5} ms  tok={d.tokens or '-':<5} "
            f"{d.output}"
        )


def print_outcome(conn: Conn, outcome: RunOutcome) -> None:
    s, run = outcome.state, outcome.run
    print(
        f"run {run.run_id} [{run.status}] thread={run.thread_id}: "
        f"{s.get('category')} / {s.get('priority')} / {s.get('team')} "
        f"({run.total_tokens} tokens, {run.total_latency_ms} ms)"
    )
    if outcome.interrupt:
        print("  paused for human review:")
        for reason in outcome.interrupt["review_reasons"]:
            print(f"    - {reason}")
    print_decisions(conn, run.run_id)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Triage one work item.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--item-id", type=int, help="triage.work_items.id")
    target.add_argument("--ref", help="external_ref, e.g. WI-0042")
    args = parser.parse_args(argv)
    configure_from_settings()

    from triage.llm import get_llm  # deferred: only the CLI needs a real provider

    settings = get_settings()
    with connect(autocommit=True) as conn, open_checkpointer() as checkpointer:
        item_id = args.item_id
        if args.ref:
            row = conn.execute(
                "SELECT id FROM triage.work_items WHERE external_ref = %s", (args.ref,)
            ).fetchone()
            if row is None:
                raise SystemExit(f"no work item with external_ref {args.ref}")
            item_id = row["id"]
        outcome = run_item(
            conn,
            item_id,
            llm=get_llm(settings),
            model_name=settings.llm_model,
            prompt_version=settings.prompt_version,
            checkpointer=checkpointer,
            confidence_threshold=settings.confidence_threshold,
        )
        print_outcome(conn, outcome)


if __name__ == "__main__":
    main()
