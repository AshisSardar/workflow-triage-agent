"""finalize: write the final assignment (or the rejection) and close the item."""

from triage.db import repository as repo
from triage.graph.audit import NodeResult
from triage.graph.deps import TriageDeps
from triage.graph.state import TriageState


def finalize(state: TriageState, deps: TriageDeps) -> NodeResult:
    item_id = state["work_item"].id
    action = state.get("review_action")
    decided_by = "human" if action else "agent"

    if action == "reject":
        item = repo.finalize_work_item(
            deps.conn, item_id, status="rejected", category=None, priority=None, team_id=None
        )
        return NodeResult(
            update={},
            output={"status": item.status, "queue": "manual", "decided_by": decided_by},
        )

    item = repo.finalize_work_item(
        deps.conn,
        item_id,
        status="assigned",
        category=state["category"],
        priority=state["priority"],
        team_id=state["team_id"],
    )
    return NodeResult(
        update={},
        output={
            "status": item.status,
            "category": item.final_category,
            "priority": item.final_priority,
            "team_id": item.final_team_id,
            "team": state["team"],
            "decided_by": decided_by,
        },
    )
