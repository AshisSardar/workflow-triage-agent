"""Typed data access for the `triage` schema.

Functions never commit: the caller decides the transaction boundary.
"""

from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from triage.models.records import (
    AgentRun,
    Decision,
    DecisionAudit,
    HumanReview,
    MetricsSummary,
    NewDecision,
    NewHumanReview,
    NewWorkItem,
    PendingReview,
    Priority,
    RunStatus,
    Team,
    TriageMetrics,
    WorkItem,
    WorkItemStatus,
)

Conn = psycopg.Connection[Any]

_FINISHED_RUN_STATUSES: frozenset[RunStatus] = frozenset({"completed", "failed"})


class NotFoundError(LookupError):
    """Raised when a row to update does not exist."""


def _one(conn: Conn, query: str, params: tuple[Any, ...] | dict[str, Any]) -> dict[str, Any]:
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(query, params).fetchone()
    if row is None:
        raise NotFoundError(f"no row returned for params {params!r}")
    return row


def _all(
    conn: Conn, query: str, params: tuple[Any, ...] | dict[str, Any] = ()
) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


# --- teams -------------------------------------------------------------------


def list_teams(conn: Conn) -> list[Team]:
    rows = _all(conn, "SELECT id, name, description, keywords FROM triage.teams ORDER BY id")
    return [Team.model_validate(r) for r in rows]


# --- work items ----------------------------------------------------------------


_INSERT_WORK_ITEM = """
    INSERT INTO triage.work_items (source, title, body, reporter, external_ref, created_at)
    VALUES (%(source)s, %(title)s, %(body)s, %(reporter)s, %(external_ref)s,
            coalesce(%(created_at)s::timestamptz, now()))
"""


def create_work_item(conn: Conn, item: NewWorkItem) -> WorkItem:
    row = _one(conn, _INSERT_WORK_ITEM + " RETURNING *", item.model_dump())
    return WorkItem.model_validate(row)


def insert_work_item_if_new(conn: Conn, item: NewWorkItem) -> WorkItem | None:
    """Insert unless an item with the same external_ref exists; None when skipped."""
    if item.external_ref is None:
        raise ValueError("insert_work_item_if_new needs an external_ref")
    rows = _all(
        conn,
        _INSERT_WORK_ITEM + " ON CONFLICT (external_ref) DO NOTHING RETURNING *",
        item.model_dump(),  # type: ignore[arg-type]
    )
    return WorkItem.model_validate(rows[0]) if rows else None


def get_work_item(conn: Conn, work_item_id: int) -> WorkItem | None:
    rows = _all(conn, "SELECT * FROM triage.work_items WHERE id = %s", (work_item_id,))
    return WorkItem.model_validate(rows[0]) if rows else None


def set_work_item_status(conn: Conn, work_item_id: int, status: WorkItemStatus) -> WorkItem:
    row = _one(
        conn,
        "UPDATE triage.work_items SET status = %s WHERE id = %s RETURNING *",
        (status, work_item_id),
    )
    return WorkItem.model_validate(row)


def finalize_work_item(
    conn: Conn,
    work_item_id: int,
    *,
    status: WorkItemStatus,
    category: str | None,
    priority: Priority | None,
    team_id: int | None,
) -> WorkItem:
    row = _one(
        conn,
        """
        UPDATE triage.work_items
           SET status = %s, final_category = %s, final_priority = %s, final_team_id = %s
         WHERE id = %s
        RETURNING *
        """,
        (status, category, priority, team_id, work_item_id),
    )
    return WorkItem.model_validate(row)


# --- runs ----------------------------------------------------------------------


def start_run(
    conn: Conn,
    work_item_id: int,
    thread_id: str,
    *,
    model: str | None = None,
    prompt_version: str | None = None,
) -> AgentRun:
    row = _one(
        conn,
        """
        INSERT INTO triage.agent_runs (work_item_id, thread_id, model, prompt_version)
        VALUES (%s, %s, %s, %s)
        RETURNING *
        """,
        (work_item_id, thread_id, model, prompt_version),
    )
    return AgentRun.model_validate(row)


def get_run_by_thread(conn: Conn, thread_id: str) -> AgentRun | None:
    rows = _all(conn, "SELECT * FROM triage.agent_runs WHERE thread_id = %s", (thread_id,))
    return AgentRun.model_validate(rows[0]) if rows else None


def set_run_status(conn: Conn, run_id: UUID, status: RunStatus) -> AgentRun:
    """Update a run's status and refresh its token/latency totals from its decisions.

    `finished_at` is set when the status is terminal (completed/failed).
    """
    row = _one(
        conn,
        """
        UPDATE triage.agent_runs r
           SET status           = %(status)s,
               finished_at      = CASE WHEN %(finished)s THEN clock_timestamp() END,
               total_tokens     = t.tokens,
               total_latency_ms = t.latency_ms
          FROM (SELECT coalesce(sum(tokens), 0)::int     AS tokens,
                       coalesce(sum(latency_ms), 0)::int AS latency_ms
                  FROM triage.agent_decisions
                 WHERE run_id = %(run_id)s) t
         WHERE r.run_id = %(run_id)s
        RETURNING r.*
        """,
        {"status": status, "finished": status in _FINISHED_RUN_STATUSES, "run_id": run_id},
    )
    return AgentRun.model_validate(row)


# --- audit log -------------------------------------------------------------------


def record_decision(conn: Conn, decision: NewDecision) -> Decision:
    """Append one row to the audit log."""
    params = decision.model_dump()
    params["input"] = Jsonb(decision.input)
    params["output"] = Jsonb(decision.output)
    row = _one(
        conn,
        """
        INSERT INTO triage.agent_decisions
            (run_id, work_item_id, node_name, input, output, confidence, reasoning,
             model, prompt_version, latency_ms, tokens)
        VALUES
            (%(run_id)s, %(work_item_id)s, %(node_name)s, %(input)s, %(output)s, %(confidence)s,
             %(reasoning)s, %(model)s, %(prompt_version)s, %(latency_ms)s, %(tokens)s)
        RETURNING *
        """,
        params,
    )
    return Decision.model_validate(row)


def list_decisions(conn: Conn, run_id: UUID) -> list[Decision]:
    rows = _all(
        conn,
        "SELECT * FROM triage.agent_decisions WHERE run_id = %s ORDER BY created_at, id",
        (run_id,),
    )
    return [Decision.model_validate(r) for r in rows]


# --- human review --------------------------------------------------------------


def record_human_review(conn: Conn, review: NewHumanReview) -> HumanReview:
    params = review.model_dump()
    params["original"] = Jsonb(review.original)
    params["corrected"] = Jsonb(review.corrected) if review.corrected is not None else None
    row = _one(
        conn,
        """
        INSERT INTO triage.human_reviews
            (run_id, work_item_id, reviewer, action, original, corrected, comment)
        VALUES
            (%(run_id)s, %(work_item_id)s, %(reviewer)s, %(action)s, %(original)s,
             %(corrected)s, %(comment)s)
        RETURNING *
        """,
        params,
    )
    return HumanReview.model_validate(row)


def list_pending_reviews(conn: Conn) -> list[PendingReview]:
    rows = _all(conn, "SELECT * FROM triage.v_pending_reviews ORDER BY waiting_since NULLS LAST")
    return [PendingReview.model_validate(r) for r in rows]


# --- audit & metrics (reviewer UI) ----------------------------------------------------------


def find_work_item(conn: Conn, key: str) -> WorkItem | None:
    """Look up by numeric id ("42") or external_ref ("WI-0042", case-insensitive)."""
    key = key.strip()
    if key.isdigit():
        return get_work_item(conn, int(key))
    rows = _all(
        conn, "SELECT * FROM triage.work_items WHERE upper(external_ref) = upper(%s)", (key,)
    )
    return WorkItem.model_validate(rows[0]) if rows else None


def get_decision_audit(conn: Conn, work_item_id: int) -> DecisionAudit | None:
    rows = _all(
        conn, "SELECT * FROM triage.v_decision_audit WHERE work_item_id = %s", (work_item_id,)
    )
    return DecisionAudit.model_validate(rows[0]) if rows else None


def list_triage_metrics(conn: Conn) -> list[TriageMetrics]:
    rows = _all(conn, "SELECT * FROM triage.v_triage_metrics ORDER BY items DESC, category")
    return [TriageMetrics.model_validate(r) for r in rows]


def get_metrics_summary(conn: Conn) -> MetricsSummary:
    """Totals across categories (rates weighted by item counts)."""
    row = _one(
        conn,
        """
        SELECT coalesce(sum(m.items), 0)::int AS items,
               round(sum(m.auto_approved)::numeric / nullif(sum(m.items), 0), 3)
                   AS auto_approval_rate,
               round(sum(m.review_edited + m.review_rejected)::numeric
                     / nullif(sum(m.reviewed), 0), 3) AS override_rate,
               round(sum(m.avg_latency_ms::numeric * m.items) / nullif(sum(m.items), 0))::int
                   AS avg_latency_ms,
               (SELECT count(*) FROM triage.v_pending_reviews)::int AS pending_reviews
          FROM triage.v_triage_metrics m
        """,
        (),
    )
    return MetricsSummary.model_validate(row)


# --- rules -----------------------------------------------------------------------


def sla_priority(conn: Conn, category: str | None, body: str) -> Priority:
    """Priority floor from triage.sla_priority() ('P4' when no rule matches)."""
    row = _one(conn, "SELECT triage.sla_priority(%s, %s) AS floor", (category, body))
    return row["floor"]
