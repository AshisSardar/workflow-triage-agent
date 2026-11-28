"""Phase 5: confidence gate, two-pass classify, interrupt/resume with the Postgres
checkpointer, and the audit trail of agent proposal vs human override."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver

from tests.fakes import FakeStructuredLLM
from tests.test_graph import make_item, run
from triage.db import repository as repo
from triage.db.checkpointer import open_checkpointer
from triage.db.connection import connect
from triage.graph.builder import REVIEW_PATH
from triage.graph.state import TicketInput
from triage.models.outputs import ClassifyOutput, PrioritizeOutput, RouteOutput
from triage.models.review import ReviewDecision
from triage.nodes.classify import DISAGREEMENT_PENALTY, combined_confidence
from triage.nodes.confidence_gate import review_reasons
from triage.nodes.ingest import quality_flags
from triage.review import ReviewError, resume_run

Conn = psycopg.Connection[Any]
ROOT = Path(__file__).resolve().parents[1]


def low_confidence_llm() -> FakeStructuredLLM:
    return FakeStructuredLLM(
        {
            ClassifyOutput: ClassifyOutput(category="incident", confidence=0.5, reasoning="?"),
            RouteOutput: RouteOutput(team="Database", confidence=0.9, reasoning="db"),
        }
    )


def review_resume(
    conn: Conn, checkpointer: PostgresSaver, thread_id: str, action: str, **kw: Any
) -> Any:
    return resume_run(
        thread_id,
        action,  # type: ignore[arg-type]
        kw.get("corrected"),
        kw.get("reviewer", "asha"),
        kw.get("comment"),
        conn=conn,
        checkpointer=checkpointer,
    )


# --- pure logic --------------------------------------------------------------------------


def _gate_state(**over: Any) -> dict[str, Any]:
    base = dict(
        category="incident", category_check="incident", classify_agreement=True,
        category_confidence=0.9, route_confidence=0.9, priority="P3",
        llm_priority="P3", sla_floor="P4", ingest_flags=[],
    )  # fmt: skip
    return base | over


@pytest.mark.parametrize(
    ("over", "expected"),
    [
        ({}, []),
        ({"category_confidence": 0.6}, ["category confidence 0.60 < 0.75"]),
        ({"route_confidence": 0.7}, ["route confidence 0.70 < 0.75"]),
        # LLM P1 vs floor P4 is not a disagreement: P4 just means no SLA rule matched.
        ({"priority": "P1", "llm_priority": "P1"}, ["priority P1 is always human-checked"]),
        ({"llm_priority": "P3", "sla_floor": "P1", "priority": "P1"},
         ["priority P1 is always human-checked",
          "LLM priority P3 and SLA rule P1 disagree by 2 levels"]),
        ({"llm_priority": "P3", "sla_floor": "P2", "priority": "P2"}, []),  # 1 level: fine
        ({"ingest_flags": ["very_short"]}, ["ingest flagged very_short"]),
    ],
)  # fmt: skip
def test_review_reasons(over: dict[str, Any], expected: list[str]) -> None:
    assert review_reasons(_gate_state(**over), 0.75) == expected  # type: ignore[arg-type]


def test_review_reason_names_disagreeing_categories() -> None:
    state = _gate_state(
        category_confidence=0.45, classify_agreement=False, category_check="question"
    )
    (reason,) = review_reasons(state, 0.75)  # type: ignore[arg-type]
    assert "disagreed: incident vs question" in reason


def test_disagreement_lowers_confidence() -> None:
    a = ClassifyOutput(category="incident", confidence=0.96, reasoning="")
    b = ClassifyOutput(category="question", confidence=0.9, reasoning="")
    same = ClassifyOutput(category="incident", confidence=0.8, reasoning="")
    assert combined_confidence(a, same) == 0.8  # agree: the lower one
    assert combined_confidence(a, b) == pytest.approx(0.9 * DISAGREEMENT_PENALTY)


def test_quality_flags() -> None:
    item = TicketInput(id=1, source="chat", reporter=None, title="", body="vpn")
    assert quality_flags(item, truncated=False) == [
        "missing_title", "missing_reporter", "very_short",
    ]  # fmt: skip


@pytest.mark.parametrize(
    "kwargs",
    [
        {"action": "edit", "reviewer": "a"},  # edit without corrections
        {"action": "approve", "reviewer": "a", "corrected": {"team": "Network"}},
        {"action": "approve", "reviewer": ""},
    ],
)
def test_review_decision_validation(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        ReviewDecision.model_validate(kwargs)


# --- pause / resume in-process ----------------------------------------------------------------


@pytest.mark.db
def test_low_confidence_item_pauses(conn: Conn, checkpointer: PostgresSaver) -> None:
    item = make_item(conn)
    outcome = run(conn, item, low_confidence_llm(), checkpointer)

    assert outcome.paused and outcome.run.status == "awaiting_review"
    assert outcome.interrupt is not None
    assert outcome.interrupt["proposed"]["category"] == "incident"
    assert outcome.interrupt["review_reasons"] == ["category confidence 0.50 < 0.75"]
    after = repo.get_work_item(conn, item.id)
    assert after is not None and after.status == "pending_review"

    nodes = [d.node_name for d in repo.list_decisions(conn, outcome.run.run_id)]
    assert nodes == REVIEW_PATH[:-2]  # gate decided; human_review not audited until resumed
    pending = [p for p in repo.list_pending_reviews(conn) if p.work_item_id == item.id]
    assert len(pending) == 1 and pending[0].thread_id == outcome.run.thread_id


@pytest.mark.db
def test_classify_disagreement_sends_to_review(conn: Conn, checkpointer: PostgresSaver) -> None:
    llm = FakeStructuredLLM(
        {
            ClassifyOutput: [
                ClassifyOutput(category="service_request", confidence=0.96, reasoning="data ask"),
                ClassifyOutput(category="question", confidence=0.93, reasoning="info only"),
            ]
        }
    )
    outcome = run(conn, make_item(conn), llm, checkpointer)
    assert outcome.paused
    assert outcome.state["category_confidence"] == pytest.approx(0.93 * DISAGREEMENT_PENALTY)
    (reason,) = outcome.state["review_reasons"]
    assert "disagreed: service_request vs question" in reason


@pytest.mark.db
def test_p1_always_reviewed(conn: Conn, checkpointer: PostgresSaver) -> None:
    llm = FakeStructuredLLM(
        {PrioritizeOutput: PrioritizeOutput(priority="P1", confidence=0.99, reasoning="All down")}
    )
    outcome = run(conn, make_item(conn), llm, checkpointer)
    assert outcome.paused
    assert "priority P1 is always human-checked" in outcome.state["review_reasons"]


@pytest.mark.db
def test_approve_keeps_agent_proposal(conn: Conn, checkpointer: PostgresSaver) -> None:
    item = make_item(conn)
    paused = run(conn, item, low_confidence_llm(), checkpointer)
    done = review_resume(conn, checkpointer, paused.run.thread_id, "approve", comment="ok")

    assert done.run.status == "completed" and not done.paused
    final = repo.get_work_item(conn, item.id)
    assert final is not None
    assert (final.status, final.final_category, final.final_priority) == (
        "assigned", "incident", "P3",
    )  # fmt: skip
    nodes = [d.node_name for d in repo.list_decisions(conn, paused.run.run_id)]
    assert nodes == REVIEW_PATH  # one row per node, human_review included


@pytest.mark.db
def test_reject_goes_to_manual_queue(conn: Conn, checkpointer: PostgresSaver) -> None:
    item = make_item(conn)
    paused = run(conn, item, low_confidence_llm(), checkpointer)
    review_resume(conn, checkpointer, paused.run.thread_id, "reject", comment="spam ticket")

    final = repo.get_work_item(conn, item.id)
    assert final is not None and final.status == "rejected"
    assert (final.final_category, final.final_priority, final.final_team_id) == (None, None, None)
    queue = conn.execute(
        "SELECT reviewer, comment, agent_proposal FROM triage.v_manual_queue "
        "WHERE work_item_id = %s",
        (item.id,),
    ).fetchone()
    assert queue is not None
    assert (queue["reviewer"], queue["comment"]) == ("asha", "spam ticket")
    assert queue["agent_proposal"]["category"] == "incident"


@pytest.mark.db
def test_resume_validation(conn: Conn, checkpointer: PostgresSaver) -> None:
    paused = run(conn, make_item(conn), low_confidence_llm(), checkpointer)
    tid = paused.run.thread_id
    with pytest.raises(ReviewError, match="no run"):
        review_resume(conn, checkpointer, "no-such-thread", "approve")
    with pytest.raises(ReviewError, match="at least one corrected field"):
        review_resume(conn, checkpointer, tid, "edit", corrected={})
    with pytest.raises(ReviewError):
        review_resume(conn, checkpointer, tid, "edit", corrected={"team": "Facilities"})
    # still resumable after the rejected attempts
    review_resume(conn, checkpointer, tid, "approve")
    with pytest.raises(ReviewError, match="not awaiting_review"):
        review_resume(conn, checkpointer, tid, "approve")


# --- the headline test: pause, restart the process, resume with an edit ------------------------


@pytest.mark.db
def test_pause_survives_process_restart_and_edit_is_applied(migrated_db: tuple[str, str]) -> None:
    app_url = migrated_db[0]

    # 1. A separate Python process runs the item until it pauses, then exits.
    proc = subprocess.run(
        [sys.executable, "-m", "tests.pause_worker"],
        cwd=ROOT, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    started = json.loads(proc.stdout.strip().splitlines()[-1])
    assert started["paused"] and started["run_status"] == "awaiting_review"

    # 2. This process has none of that process's objects: fresh connections, fresh graph.
    with connect(app_url, autocommit=True) as conn, open_checkpointer(app_url) as checkpointer:
        done = resume_run(
            started["thread_id"],
            "edit",
            {"team": "Network", "priority": "P2", "category": "incident"},
            "asha.k",
            "Floor-wide VPN drops: Network, P2.",
            conn=conn,
            checkpointer=checkpointer,
        )
        assert done.run.status == "completed"

        # 3. Final assignment == the human correction.
        item = repo.get_work_item(conn, started["work_item_id"])
        network_id = next(t.id for t in repo.list_teams(conn) if t.name == "Network")
        assert item is not None
        assert (item.status, item.final_category, item.final_priority, item.final_team_id) == (
            "assigned", "incident", "P2", network_id,
        )  # fmt: skip

        # 4. Audit trail: the agent's proposal AND the human override, one row per node.
        decisions = {d.node_name: d for d in repo.list_decisions(conn, done.run.run_id)}
        assert list(decisions) == REVIEW_PATH
        assert decisions["classify"].output["category"] == "performance"  # agent said
        assert decisions["route"].output["team"] == "Application Support"  # agent said
        assert decisions["confidence_gate"].output["decision"] == "human_review"
        hr = decisions["human_review"].output
        assert hr["action"] == "edit" and hr["reviewer"] == "asha.k"
        assert hr["proposed"]["team"] == "Application Support"
        assert hr["final"]["team"] == "Network" and hr["final"]["priority"] == "P2"
        assert decisions["finalize"].output["decided_by"] == "human"

        review = conn.execute(
            "SELECT action, original, corrected, comment FROM triage.human_reviews "
            "WHERE run_id = %s",
            (done.run.run_id,),
        ).fetchone()
        assert review is not None and review["action"] == "edit"
        assert review["original"]["team"] == "Application Support"
        assert review["corrected"] == {"category": "incident", "priority": "P2", "team": "Network"}

        audit = conn.execute(
            "SELECT review_action, reviewer, final_team, decisions FROM triage.v_decision_audit "
            "WHERE work_item_id = %s",
            (started["work_item_id"],),
        ).fetchone()
        assert audit is not None
        assert (audit["review_action"], audit["reviewer"], audit["final_team"]) == (
            "edit", "asha.k", "Network",
        )  # fmt: skip
        assert audit["decisions"]["route"]["output"]["team"] == "Application Support"
