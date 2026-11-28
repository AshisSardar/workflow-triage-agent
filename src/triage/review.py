"""Human review: list paused runs and resume them with a reviewer's decision.

    python -m uv run python -m triage.review list
    python -m uv run python -m triage.review resume --thread-id wi-12-ab12cd34ef56 \\
        --action edit --set team=Network --set priority=P2 --reviewer asha --comment "VPN"
"""

import argparse
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from triage.config import get_settings
from triage.db import repository as repo
from triage.db.checkpointer import open_checkpointer
from triage.db.connection import connect
from triage.db.repository import Conn
from triage.graph.builder import build_graph
from triage.graph.deps import TriageDeps
from triage.logs import configure_from_settings
from triage.models.records import ReviewAction
from triage.models.review import Correction, ReviewDecision
from triage.run import NodeCallback, RunOutcome, print_outcome, settle, thread_config


class ReviewError(RuntimeError):
    """The run cannot be resumed with this decision."""


def diff_corrections(proposed: dict[str, Any], chosen: dict[str, Any]) -> dict[str, str]:
    """Fields the reviewer changed (for an 'edit'), comparing chosen values to the proposal."""
    return {k: v for k, v in chosen.items() if v is not None and v != proposed.get(k)}


def resume_run(
    thread_id: str,
    action: ReviewAction,
    corrected_fields: dict[str, str] | None,
    reviewer: str,
    comment: str | None = None,
    *,
    conn: Conn,
    checkpointer: BaseCheckpointSaver,
    on_node: NodeCallback | None = None,
) -> RunOutcome:
    """Resume a run paused in human_review. Validates everything before touching the graph.

    The human_review node writes triage.human_reviews; finalize updates the work item
    (assigned, or rejected -> manual queue). Works in a fresh process: state comes from
    the checkpointer.
    """
    run = repo.get_run_by_thread(conn, thread_id)
    if run is None:
        raise ReviewError(f"no run with thread_id {thread_id!r}")
    if run.status != "awaiting_review":
        raise ReviewError(f"run {run.run_id} is {run.status}, not awaiting_review")

    try:
        decision = ReviewDecision(
            action=action,
            reviewer=reviewer,
            comment=comment,
            corrected=Correction(**corrected_fields) if corrected_fields else None,
        )
    except ValueError as e:
        raise ReviewError(str(e)) from e
    team = decision.corrected.team if decision.corrected else None
    if team and team not in {t.name for t in repo.list_teams(conn)}:
        raise ReviewError(f"unknown team {team!r}")

    settings = get_settings()
    deps = TriageDeps(
        conn=conn, llm=None, model_name=None, prompt_version=settings.prompt_version
    )  # no LLM node runs after human_review
    graph = build_graph(deps, checkpointer)
    if not graph.get_state(thread_config(thread_id)).interrupts:
        raise ReviewError(f"thread {thread_id!r} has no pending interrupt in the checkpointer")
    # On error the run stays awaiting_review: the checkpoint is intact, so it can be retried.
    return settle(
        conn,
        graph,
        run,
        Command(resume=decision.model_dump(mode="json")),
        status_on_error="awaiting_review",
        on_node=on_node,
    )


def list_pending(conn: Conn) -> None:
    pending = repo.list_pending_reviews(conn)
    if not pending:
        print("no items waiting for review")
    for p in pending:
        print(
            f"{p.thread_id}  item {p.work_item_id}: {p.title!r}\n"
            f"    proposed {p.proposed_category} / {p.proposed_priority} / {p.proposed_team}"
            f"  (cat conf {p.category_confidence})\n    why: {p.review_reason}"
        )


def _parse_sets(pairs: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise SystemExit(f"--set expects field=value, got {pair!r}")
        out[key.strip()] = value.strip()
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Review paused triage runs.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="items waiting for review")
    r = sub.add_parser("resume", help="resume one paused run")
    r.add_argument("--thread-id", required=True)
    r.add_argument("--action", choices=["approve", "edit", "reject"], required=True)
    r.add_argument("--set", action="append", default=[], help="field=value (edit only)")
    r.add_argument("--reviewer", required=True)
    r.add_argument("--comment")
    args = parser.parse_args(argv)
    configure_from_settings()

    with connect(autocommit=True) as conn:
        if args.cmd == "list":
            list_pending(conn)
            return
        with open_checkpointer() as checkpointer:
            outcome = resume_run(
                args.thread_id,
                args.action,
                _parse_sets(args.set),
                args.reviewer,
                args.comment,
                conn=conn,
                checkpointer=checkpointer,
            )
        print_outcome(conn, outcome)


if __name__ == "__main__":
    main()
