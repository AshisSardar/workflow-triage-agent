"""Phase 6: the Streamlit pages, driven headlessly with streamlit.testing.AppTest against the
test database (the app reads DATABASE_URL, pointed at the test DB here) and a fake LLM."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from tests.fakes import FakeStructuredLLM
from triage.config import get_settings
from triage.db import repository as repo
from triage.db.checkpointer import open_checkpointer
from triage.db.connection import connect
from triage.models.outputs import ClassifyOutput, RouteOutput
from triage.models.records import NewWorkItem
from triage.review import diff_corrections
from triage.run import RunOutcome, run_item

APP = Path(__file__).resolve().parents[1] / "app"
TIMEOUT = 60
pytestmark = pytest.mark.db


@pytest.fixture
def app_db(migrated_db: tuple[str, str], monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Point the app (which reads DATABASE_URL) at the test database."""
    monkeypatch.setenv("DATABASE_URL", migrated_db[0])
    get_settings.cache_clear()
    yield migrated_db[0]
    get_settings.cache_clear()


def page(name: str, **session: Any) -> AppTest:
    at = AppTest.from_file(str(APP / name), default_timeout=TIMEOUT)
    for k, v in session.items():
        at.session_state[k] = v
    return at


def pause_new_item(url: str, title: str) -> RunOutcome:
    """Create (committed) an item and run it until it pauses for review."""
    llm = FakeStructuredLLM(
        {
            ClassifyOutput: ClassifyOutput(category="incident", confidence=0.5, reasoning="?"),
            RouteOutput: RouteOutput(team="Database", confidence=0.9, reasoning="db"),
        }
    )
    with connect(url, autocommit=True) as conn, open_checkpointer(url) as cp:
        item = repo.create_work_item(
            conn, NewWorkItem(source="chat", title=title, body="<b>body</b> text", reporter="r")
        )
        return run_item(
            conn, item.id, llm=llm, model_name="fake", prompt_version="v1", checkpointer=cp
        )


def final_item(url: str, item_id: int) -> Any:
    with connect(url, autocommit=True) as conn:
        return repo.get_work_item(conn, item_id)


def html_text(at: AppTest) -> str:
    return "\n".join(str(getattr(e, "proto", e)) for e in at.get("html"))


# --- pure helper ----------------------------------------------------------------------------


def test_diff_corrections() -> None:
    proposed = {"category": "incident", "priority": "P3", "team": "Database"}
    chosen = {"category": "incident", "priority": "P2", "team": "Network"}
    assert diff_corrections(proposed, chosen) == {"priority": "P2", "team": "Network"}
    assert diff_corrections(proposed, proposed) == {}


# --- pages -----------------------------------------------------------------------------------


def test_submit_runs_agent_and_shows_each_node(app_db: str) -> None:
    at = page("submit.py", llm_override=FakeStructuredLLM()).run()
    assert not at.exception
    at.text_input(key="submit-title").set_value("Report query slow")
    at.text_area(key="submit-body").set_value("Query on dw-prod times out after 30 s.")
    at.text_input(key="submit-reporter").set_value("a@corp.example")
    at.button(key="submit-run").click().run()

    assert not at.exception, at.exception
    rendered = html_text(at)
    for label in ("Ingest", "Classify", "Prioritize", "Route", "Confidence gate", "Finalize"):
        assert label in rendered
    assert any("Assigned to Database" in s.value for s in at.success)


def test_submit_requires_title(app_db: str) -> None:
    at = page("submit.py", llm_override=FakeStructuredLLM()).run()
    at.text_area(key="submit-body").set_value("no title")
    at.button(key="submit-run").click().run()
    assert any("title is required" in e.value for e in at.error)


def test_review_queue_shows_proposal_and_escapes_ticket(app_db: str) -> None:
    paused = pause_new_item(app_db, "Queue render check")
    at = page("review_queue.py", reviewer="asha").run()
    assert not at.exception, at.exception
    rendered = html_text(at)
    assert "Queue render check" in rendered
    assert "&lt;b&gt;body&lt;/b&gt;" in rendered  # ticket HTML is escaped
    assert "category confidence 0.50 &lt; 0.75" in rendered  # review reason shown
    assert at.button(key=f"approve-{paused.run.thread_id}")


def test_review_queue_approve(app_db: str) -> None:
    paused = pause_new_item(app_db, "Approve me")
    at = page("review_queue.py", reviewer="asha").run()
    at.button(key=f"approve-{paused.run.thread_id}").click().run()
    assert not at.exception, at.exception
    item = final_item(app_db, paused.state["work_item"].id)
    assert (item.status, item.final_team_id is not None) == ("assigned", True)


def test_review_queue_edit_applies_dropdowns(app_db: str) -> None:
    paused = pause_new_item(app_db, "Edit me")
    tid = paused.run.thread_id
    at = page("review_queue.py", reviewer="asha").run()
    at.selectbox(key=f"team-{tid}").set_value("Network")
    at.selectbox(key=f"priority-{tid}").set_value("P2")
    at.button(key=f"edit-{tid}").click().run()
    assert not at.exception, at.exception

    item = final_item(app_db, paused.state["work_item"].id)
    with connect(app_db, autocommit=True) as conn:
        network = next(t.id for t in repo.list_teams(conn) if t.name == "Network")
        review = conn.execute(
            "SELECT action, corrected, reviewer FROM triage.human_reviews WHERE run_id = %s",
            (paused.run.run_id,),
        ).fetchone()
    assert (item.status, item.final_priority, item.final_team_id) == ("assigned", "P2", network)
    assert review == {"action": "edit", "corrected": {"priority": "P2", "team": "Network"},
                      "reviewer": "asha"}  # fmt: skip


def test_review_queue_edit_without_changes_is_refused(app_db: str) -> None:
    paused = pause_new_item(app_db, "No-op edit")
    at = page("review_queue.py", reviewer="asha").run()
    at.button(key=f"edit-{paused.run.thread_id}").click().run()
    assert any("Nothing changed" in e.value for e in at.error)
    assert final_item(app_db, paused.state["work_item"].id).status == "pending_review"


def test_review_queue_reject_needs_comment(app_db: str) -> None:
    paused = pause_new_item(app_db, "Reject me")
    tid = paused.run.thread_id
    at = page("review_queue.py", reviewer="asha").run()
    at.button(key=f"reject-{tid}").click().run()
    assert any("comment is required" in e.value for e in at.error)

    at.text_input(key=f"comment-{tid}").set_value("duplicate of WI-0001")
    at.button(key=f"reject-{tid}").click().run()
    assert not at.exception, at.exception
    assert final_item(app_db, paused.state["work_item"].id).status == "rejected"


def test_review_queue_requires_reviewer_name(app_db: str) -> None:
    paused = pause_new_item(app_db, "Who are you")
    at = page("review_queue.py").run()
    at.button(key=f"approve-{paused.run.thread_id}").click().run()
    assert any("Reviewer" in e.value for e in at.error)


def test_audit_page_shows_metrics_and_timeline(app_db: str) -> None:
    paused = pause_new_item(app_db, "Audit me")
    item_id = paused.state["work_item"].id
    at = page("audit.py").run()
    assert not at.exception, at.exception
    labels = [m.label for m in at.metric]
    assert labels == ["Items triaged", "Auto-approval", "Override rate", "Avg latency",
                      "Pending review"]  # fmt: skip

    at.text_input(key="audit-key").set_value(str(item_id)).run()
    assert not at.exception, at.exception
    rendered = html_text(at)
    for label in ("Ingest", "Classify", "Prioritize", "Route", "Confidence gate"):
        assert label in rendered
    assert "sent to human review" in rendered


def test_audit_page_unknown_item(app_db: str) -> None:
    at = page("audit.py").run()
    at.text_input(key="audit-key").set_value("WI-9999").run()
    assert any("No work item" in w.value for w in at.warning)


def test_entry_script_builds_navigation(app_db: str) -> None:
    at = AppTest.from_file(str(APP / "streamlit_app.py"), default_timeout=TIMEOUT)
    at.session_state["llm_override"] = FakeStructuredLLM()
    at.run()
    assert not at.exception, at.exception
