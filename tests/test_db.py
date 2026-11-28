"""Phase 2: schema, rules, views, append-only guard, and repository functions."""

from typing import Any
from uuid import uuid4

import psycopg
import pytest
from pydantic import ValidationError

from triage.db import repository as repo
from triage.db.migrate import apply_migrations, discover
from triage.models.records import AgentRun, NewDecision, NewHumanReview, NewWorkItem, WorkItem

Conn = psycopg.Connection[Any]

pytestmark = pytest.mark.db


# --- helpers -------------------------------------------------------------------


def _team_id(conn: Conn, name: str) -> int:
    return next(t.id for t in repo.list_teams(conn) if t.name == name)


def _new_item(conn: Conn, title: str = "Cannot reach reports DB") -> WorkItem:
    return repo.create_work_item(
        conn, NewWorkItem(source="email", title=title, body="Query times out", reporter="alice")
    )


def _run_through_gate(
    conn: Conn, *, category: str, confidence: float, team: str, gate: str
) -> tuple[WorkItem, AgentRun]:
    """Create an item and a run with classify/prioritize/route/confidence_gate decisions."""
    item = _new_item(conn)
    run = repo.start_run(conn, item.id, f"thread-{uuid4()}", model="m", prompt_version="v1")
    team_id = _team_id(conn, team)

    def decide(node: str, output: dict[str, Any], **kw: Any) -> None:
        repo.record_decision(
            conn,
            NewDecision(
                run_id=run.run_id, work_item_id=item.id, node_name=node, output=output, **kw
            ),
        )

    decide(
        "classify",
        {"category": category, "confidence": confidence},
        confidence=confidence,
        tokens=100,
        latency_ms=400,
    )
    decide("prioritize", {"priority": "P2"}, reasoning="slow queries", tokens=50, latency_ms=300)
    decide(
        "route",
        {"team_id": team_id, "team": team},
        reasoning="db keywords",
        tokens=40,
        latency_ms=200,
    )
    decide("confidence_gate", {"decision": gate, "reason": f"confidence {confidence}"})
    return item, run


# --- migrations ------------------------------------------------------------------


def test_all_migrations_recorded(conn: Conn) -> None:
    applied = [
        r["filename"]
        for r in conn.execute("SELECT filename FROM triage.schema_migrations ORDER BY filename")
    ]
    assert applied == [m.filename for m in discover()]
    assert applied[:3] == ["001_schema.sql", "002_seed_teams.sql", "003_seed_sla_rules.sql"]


def test_migrations_are_idempotent(migrated_db: tuple[str, str]) -> None:
    assert apply_migrations(migrated_db[1]) == []


def test_teams_seeded(conn: Conn) -> None:
    names = {t.name for t in repo.list_teams(conn)}
    assert names == {"Database", "Network", "Application Support", "Access/IAM", "Billing", "Infra"}


# --- append-only audit log ---------------------------------------------------------


TAMPER_STATEMENTS = [
    "UPDATE triage.agent_decisions SET reasoning = 'tampered' WHERE id = %s",
    "DELETE FROM triage.agent_decisions WHERE id = %s",
    "TRUNCATE triage.agent_decisions",
]


def _tamper(c: Conn, statement: str, decision_id: int) -> None:
    with c.transaction():
        c.execute(statement, (decision_id,) if "%s" in statement else None)


def _first_decision_id(c: Conn) -> int:
    _, run = _run_through_gate(
        c, category="database", confidence=0.9, team="Database", gate="auto_approve"
    )
    return repo.list_decisions(c, run.run_id)[0].id


@pytest.mark.parametrize("statement", TAMPER_STATEMENTS)
def test_app_role_cannot_tamper_with_audit_log(conn: Conn, statement: str) -> None:
    """Layer 1: triage_app has no UPDATE/DELETE/TRUNCATE privilege."""
    decision_id = _first_decision_id(conn)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        _tamper(conn, statement, decision_id)
    still = conn.execute(
        "SELECT reasoning FROM triage.agent_decisions WHERE id = %s", (decision_id,)
    ).fetchone()
    assert still == {"reasoning": None}


@pytest.mark.parametrize("statement", TAMPER_STATEMENTS)
def test_trigger_blocks_owner_tampering(owner_conn: Conn, statement: str) -> None:
    """Layer 2: even the owner (which has the privileges) is stopped by the trigger."""
    decision_id = _first_decision_id(owner_conn)
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        _tamper(owner_conn, statement, decision_id)
    still = owner_conn.execute(
        "SELECT reasoning FROM triage.agent_decisions WHERE id = %s", (decision_id,)
    ).fetchone()
    assert still == {"reasoning": None}


def test_app_role_cannot_disable_audit_trigger(conn: Conn) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
        conn.execute(
            "ALTER TABLE triage.agent_decisions DISABLE TRIGGER agent_decisions_append_only"
        )


def test_audit_log_allows_insert(conn: Conn) -> None:
    _, run = _run_through_gate(
        conn, category="database", confidence=0.9, team="Database", gate="auto_approve"
    )
    nodes = [d.node_name for d in repo.list_decisions(conn, run.run_id)]
    assert nodes == ["classify", "prioritize", "route", "confidence_gate"]


# --- SLA rules ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("Major OUTAGE in eu-west", "P1"),
        ("production down since 9am", "P1"),
        ("Prod is down for the checkout service", "P1"),
        ("possible data loss after migration", "P1"),
        ("All users see slow dashboards", "P2"),
        ("I can't log in to the portal", "P2"),
        ("payments failing for card customers", "P2"),
        ("urgent: please update my invoice address", "P3"),
        ("Please add a new column to the report", "P4"),
        ("the downstream job is slow", "P4"),  # 'down' only as a whole phrase
    ],
)
def test_sla_priority(conn: Conn, body: str, expected: str) -> None:
    assert repo.sla_priority(conn, None, body) == expected


def test_sla_priority_category_specific_rule(owner_conn: Conn) -> None:
    # Rules are owner-managed config, so the owner adds one.
    owner_conn.execute(
        "INSERT INTO triage.sla_rules (pattern, min_priority, category) "
        "VALUES ('refund', 'P2', 'billing')"
    )
    assert repo.sla_priority(owner_conn, "billing", "refund please") == "P2"
    assert repo.sla_priority(owner_conn, "network", "refund please") == "P4"


# --- app role privileges -------------------------------------------------------------


def test_app_role_identity(conn: Conn) -> None:
    row = conn.execute(
        "SELECT current_user AS u, rolsuper FROM pg_roles WHERE rolname = current_user"
    ).fetchone()
    assert row == {"u": "triage_app", "rolsuper": False}
    owners = conn.execute(
        "SELECT DISTINCT pg_get_userbyid(c.relowner) AS o FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'triage'"
    ).fetchall()
    assert owners == [{"o": "triage_owner"}]


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO triage.teams (name) VALUES ('Rogue')",
        "UPDATE triage.teams SET description = 'x'",
        "INSERT INTO triage.sla_rules (pattern, min_priority) VALUES ('x', 'P1')",
        "DELETE FROM triage.sla_rules",
        "UPDATE triage.human_reviews SET comment = 'x'",
        "DELETE FROM triage.human_reviews",
        "DELETE FROM triage.work_items",
        "DELETE FROM triage.agent_runs",
        "DELETE FROM triage.schema_migrations",
        "CREATE TABLE triage.rogue (id int)",
        "DROP VIEW triage.v_triage_metrics",
    ],
)
def test_app_role_denied(conn: Conn, statement: str) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
        conn.execute(statement)


# --- work items, runs, reviews -------------------------------------------------------


def test_work_item_lifecycle(conn: Conn) -> None:
    item = _new_item(conn)
    assert item.status == "new"
    assert repo.get_work_item(conn, item.id) == item

    assert repo.set_work_item_status(conn, item.id, "triaging").status == "triaging"

    team_id = _team_id(conn, "Database")
    done = repo.finalize_work_item(
        conn, item.id, status="assigned", category="database", priority="P2", team_id=team_id
    )
    assert (done.status, done.final_priority, done.final_team_id) == ("assigned", "P2", team_id)


def test_assigned_requires_final_fields(conn: Conn) -> None:
    item = _new_item(conn)
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
        repo.set_work_item_status(conn, item.id, "assigned")


def test_update_missing_item_raises(conn: Conn) -> None:
    with pytest.raises(repo.NotFoundError):
        repo.set_work_item_status(conn, 999_999_999, "triaging")


def test_run_totals_come_from_decisions(conn: Conn) -> None:
    _, run = _run_through_gate(
        conn, category="database", confidence=0.9, team="Database", gate="auto_approve"
    )
    paused = repo.set_run_status(conn, run.run_id, "awaiting_review")
    assert paused.finished_at is None
    finished = repo.set_run_status(conn, run.run_id, "completed")
    assert (finished.total_tokens, finished.total_latency_ms) == (190, 900)
    assert finished.finished_at is not None


def test_edit_review_requires_correction() -> None:
    with pytest.raises(ValidationError, match="corrected"):
        NewHumanReview(run_id=uuid4(), work_item_id=1, reviewer="bob", action="edit", original={})


def test_edit_review_requires_correction_in_db(conn: Conn) -> None:
    item, run = _run_through_gate(
        conn, category="database", confidence=0.5, team="Database", gate="human_review"
    )
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
        conn.execute(
            "INSERT INTO triage.human_reviews (run_id, work_item_id, reviewer, action, original) "
            "VALUES (%s, %s, 'bob', 'edit', '{}')",
            (run.run_id, item.id),
        )


# --- views ---------------------------------------------------------------------------


def test_pending_reviews_view(conn: Conn) -> None:
    item, run = _run_through_gate(
        conn, category="database", confidence=0.55, team="Database", gate="human_review"
    )
    repo.set_work_item_status(conn, item.id, "pending_review")

    pending = [p for p in repo.list_pending_reviews(conn) if p.work_item_id == item.id]
    assert len(pending) == 1
    p = pending[0]
    assert p.run_id == run.run_id
    assert (p.proposed_category, p.proposed_priority, p.proposed_team) == (
        "database",
        "P2",
        "Database",
    )
    assert p.category_confidence == pytest.approx(0.55)
    assert p.review_reason == "confidence 0.55"


def test_decision_audit_view_has_every_node(conn: Conn) -> None:
    item, run = _run_through_gate(
        conn, category="database", confidence=0.55, team="Database", gate="human_review"
    )
    repo.record_human_review(
        conn,
        NewHumanReview(
            run_id=run.run_id,
            work_item_id=item.id,
            reviewer="bob",
            action="edit",
            original={"priority": "P2"},
            corrected={"priority": "P1"},
        ),
    )
    row = conn.execute(
        "SELECT * FROM triage.v_decision_audit WHERE work_item_id = %s", (item.id,)
    ).fetchone()
    assert row is not None
    assert set(row["decisions"]) == {"classify", "prioritize", "route", "confidence_gate"}
    assert row["decisions"]["classify"]["output"]["category"] == "database"
    assert (row["review_action"], row["reviewer"]) == ("edit", "bob")


def test_triage_metrics_view(conn: Conn) -> None:
    category = f"metrics-{uuid4().hex[:8]}"  # isolate from other rows in the view
    _run_through_gate(conn, category=category, confidence=0.9, team="Network", gate="auto_approve")
    _run_through_gate(conn, category=category, confidence=0.9, team="Network", gate="auto_approve")
    for action in ("approve", "edit"):
        item, run = _run_through_gate(
            conn, category=category, confidence=0.4, team="Network", gate="human_review"
        )
        repo.record_human_review(
            conn,
            NewHumanReview(
                run_id=run.run_id,
                work_item_id=item.id,
                reviewer="bob",
                action=action,
                original={},
                corrected={} if action == "edit" else None,
            ),
        )

    m = conn.execute(
        "SELECT * FROM triage.v_triage_metrics WHERE category = %s", (category,)
    ).fetchone()
    assert m is not None
    assert (m["items"], m["auto_approved"], m["sent_to_review"], m["reviewed"]) == (4, 2, 2, 2)
    assert float(m["auto_approval_rate"]) == 0.5
    assert float(m["override_rate"]) == 0.5
