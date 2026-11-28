"""Phase 4: the triage graph with a mocked LLM (auto-approve path)."""

from typing import Any

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver

from tests.fakes import TOKENS_PER_CALL, FakeStructuredLLM
from triage.db import repository as repo
from triage.graph.builder import AUTO_PATH
from triage.graph.state import TicketInput
from triage.llm.retry import RetryPolicy
from triage.llm.structured import LLMOutputError, invoke_structured
from triage.models.outputs import ClassifyOutput, PrioritizeOutput, RouteOutput
from triage.models.records import NewWorkItem, WorkItem
from triage.nodes.ingest import MAX_BODY_CHARS, InvalidWorkItem, normalise, normalise_text
from triage.nodes.prioritize import more_urgent
from triage.prompts import load_prompt
from triage.run import RunOutcome, run_item

Conn = psycopg.Connection[Any]
LLM_NODES = {"classify", "prioritize", "route"}
LLM_CALLS_PER_RUN = 4  # classify x2, prioritize, route
NO_WAIT = RetryPolicy(max_attempts=3, sleep=lambda _: None)


def make_item(conn: Conn, body: str = "Query on dw-prod times out after 30 s.") -> WorkItem:
    return repo.create_work_item(
        conn, NewWorkItem(source="email", title="Report query slow", body=body, reporter="a")
    )


def run(
    conn: Conn, item: WorkItem, llm: FakeStructuredLLM, checkpointer: PostgresSaver
) -> RunOutcome:
    return run_item(
        conn,
        item.id,
        llm=llm,
        model_name="fake-model",
        prompt_version="v1",
        checkpointer=checkpointer,
        confidence_threshold=0.75,
        retry=NO_WAIT,
    )


# --- pure helpers ------------------------------------------------------------------------


def test_normalise_text() -> None:
    assert normalise_text("  a \t b  \r\n\n\n\n c  ") == "a b\n\nc"


def test_normalise_truncates_and_rejects_empty() -> None:
    item = TicketInput(id=1, source="chat", title=" t ", body="x" * (MAX_BODY_CHARS + 5))
    norm, truncated = normalise(item)
    assert truncated and len(norm.body) == MAX_BODY_CHARS and norm.title == "t"
    with pytest.raises(InvalidWorkItem):
        normalise(TicketInput(id=1, source="chat", title="  ", body="\n\n"))


@pytest.mark.parametrize(("a", "b", "expected"), [("P3", "P1", "P1"), ("P2", "P4", "P2")])
def test_more_urgent(a: str, b: str, expected: str) -> None:
    assert more_urgent(a, b) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["classify", "classify_check", "prioritize", "route"])
def test_v1_prompts_render(name: str) -> None:
    values = dict(source="s", title="t", body="b", category="c", priority="P1", teams="- x")
    system, user = load_prompt(name, "v1").render(**values)
    assert "$" not in system + user and "<<<\nb\n>>>" in user


def test_invoke_structured_raises_on_parse_error() -> None:
    class Broken(FakeStructuredLLM):
        def with_structured_output(self, schema: Any, **kw: Any) -> Any:
            from langchain_core.runnables import RunnableLambda

            return RunnableLambda(lambda _: {"raw": None, "parsed": None, "parsing_error": "bad"})

    with pytest.raises(LLMOutputError, match="ClassifyOutput"):
        invoke_structured(Broken(), ClassifyOutput, [])


# --- end to end (auto-approve) ---------------------------------------------------------------


@pytest.mark.db
def test_graph_runs_end_to_end_with_one_audit_row_per_node(
    conn: Conn, checkpointer: PostgresSaver
) -> None:
    item = make_item(conn)
    outcome = run(conn, item, FakeStructuredLLM(), checkpointer)
    assert not outcome.paused

    decisions = repo.list_decisions(conn, outcome.run.run_id)
    assert [d.node_name for d in decisions] == AUTO_PATH  # exactly one row per node, in order

    for d in decisions:
        assert d.latency_ms is not None and d.latency_ms >= 0
        assert d.work_item_id == item.id
        if d.node_name in LLM_NODES:
            expected_tokens = TOKENS_PER_CALL * (2 if d.node_name == "classify" else 1)
            assert (d.model, d.prompt_version, d.tokens) == ("fake-model", "v1", expected_tokens)
            assert d.confidence is not None and d.reasoning
        else:
            assert (d.model, d.prompt_version, d.tokens) == (None, None, None)

    final = repo.get_work_item(conn, item.id)
    database_id = next(t.id for t in repo.list_teams(conn) if t.name == "Database")
    assert final is not None
    assert (final.status, final.final_category, final.final_priority, final.final_team_id) == (
        "assigned", "incident", "P3", database_id,
    )  # fmt: skip
    assert outcome.run.status == "completed"
    assert outcome.run.total_tokens == LLM_CALLS_PER_RUN * TOKENS_PER_CALL
    assert outcome.state["needs_review"] is False


@pytest.mark.db
def test_audit_rows_follow_output_contract(conn: Conn, checkpointer: PostgresSaver) -> None:
    """The views in 001_schema.sql read these keys."""
    item = make_item(conn)
    outcome = run(conn, item, FakeStructuredLLM(), checkpointer)
    out = {d.node_name: d.output for d in repo.list_decisions(conn, outcome.run.run_id)}
    assert {"category", "confidence", "check_category", "agreement"} <= out["classify"].keys()
    assert {"priority", "llm_priority", "sla_floor"} <= out["prioritize"].keys()
    assert {"team_id", "team"} <= out["route"].keys()
    assert out["confidence_gate"]["decision"] == "auto_approve"
    assert out["finalize"] | {} == out["finalize"] and out["finalize"]["decided_by"] == "agent"

    audit = conn.execute(
        "SELECT decisions FROM triage.v_decision_audit WHERE work_item_id = %s", (item.id,)
    ).fetchone()
    assert audit is not None and set(audit["decisions"]) == set(AUTO_PATH)


@pytest.mark.db
def test_sla_floor_raises_llm_priority(conn: Conn, checkpointer: PostgresSaver) -> None:
    item = make_item(conn, body="Production down for the checkout service since 10:00.")
    outcome = run(conn, item, FakeStructuredLLM(), checkpointer)  # LLM says P3
    assert outcome.state["priority"] == "P1"
    prio = next(
        d for d in repo.list_decisions(conn, outcome.run.run_id) if d.node_name == "prioritize"
    )
    assert prio.output == {
        "priority": "P1", "llm_priority": "P3", "sla_floor": "P1", "sla_override": True,
    }  # fmt: skip
    assert "raised priority from P3 to P1" in (prio.reasoning or "")


@pytest.mark.db
def test_llm_priority_kept_when_more_urgent_than_floor(
    conn: Conn, checkpointer: PostgresSaver
) -> None:
    llm = FakeStructuredLLM(
        {PrioritizeOutput: PrioritizeOutput(priority="P2", confidence=0.9, reasoning="Blocked.")}
    )
    outcome = run(conn, make_item(conn), llm, checkpointer)
    assert (outcome.state["priority"], outcome.state["sla_floor"]) == ("P2", "P4")


@pytest.mark.db
def test_route_prompt_lists_teams_from_db(conn: Conn, checkpointer: PostgresSaver) -> None:
    llm = FakeStructuredLLM()
    run(conn, make_item(conn), llm, checkpointer)
    route_text = "\n".join(llm.prompts_for(RouteOutput))
    for team in repo.list_teams(conn):
        assert f"- {team.name}: {team.description}" in route_text


@pytest.mark.db
def test_failing_node_is_audited_and_run_marked_failed(
    conn: Conn, checkpointer: PostgresSaver
) -> None:
    item = make_item(conn)
    llm = FakeStructuredLLM({PrioritizeOutput: TimeoutError("provider timed out")})
    with pytest.raises(TimeoutError):
        run(conn, item, llm, checkpointer)
    assert sum(1 for s, _ in llm.calls if s is PrioritizeOutput) == NO_WAIT.max_attempts

    row = conn.execute(
        "SELECT run_id, status FROM triage.agent_runs WHERE work_item_id = %s", (item.id,)
    ).fetchone()
    assert row is not None and row["status"] == "failed"
    decisions = repo.list_decisions(conn, row["run_id"])
    assert [d.node_name for d in decisions] == ["ingest", "classify", "prioritize"]
    assert decisions[-1].output == {"error": "TimeoutError", "message": "provider timed out"}
    after = repo.get_work_item(conn, item.id)
    assert after is not None and after.status == "new"  # retryable


@pytest.mark.db
def test_transient_llm_error_is_retried_inside_one_audited_node(
    conn: Conn, checkpointer: PostgresSaver
) -> None:
    ok = PrioritizeOutput(priority="P3", confidence=0.8, reasoning="One team.")
    llm = FakeStructuredLLM({PrioritizeOutput: [TimeoutError("blip"), ok]})
    outcome = run(conn, make_item(conn), llm, checkpointer)
    assert outcome.run.status == "completed"
    nodes = [d.node_name for d in repo.list_decisions(conn, outcome.run.run_id)]
    assert nodes == AUTO_PATH  # the retry is invisible to the audit log: still one row per node
