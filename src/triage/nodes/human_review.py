"""human_review: pause with interrupt(proposal); on resume, apply the reviewer's decision.

LangGraph re-runs this node from the top when resumed, so nothing before interrupt() may
have side effects. The human_reviews row and the audit row are written after it returns.
"""

from typing import Any

from langgraph.types import interrupt

from triage.db import repository as repo
from triage.graph.audit import NodeResult
from triage.graph.deps import TriageDeps
from triage.graph.state import TriageState
from triage.models.records import NewHumanReview
from triage.models.review import ReviewDecision


def agent_proposal(state: TriageState) -> dict[str, Any]:
    return {
        "category": state["category"],
        "priority": state["priority"],
        "team": state["team"],
        "team_id": state["team_id"],
    }


def build_interrupt_payload(state: TriageState) -> dict[str, Any]:
    """What the reviewer sees."""
    item = state["work_item"]
    return {
        "run_id": state["run_id"],
        "work_item": item.model_dump(),
        "proposed": agent_proposal(state),
        "category_confidence": state["category_confidence"],
        "category_check": state.get("category_check"),
        "route_confidence": state["route_confidence"],
        "priority_reason": state.get("priority_reason"),
        "llm_priority": state["llm_priority"],
        "sla_floor": state["sla_floor"],
        "review_reasons": state["review_reasons"],
    }


def team_id_for(deps: TriageDeps, team: str) -> int:
    for t in repo.list_teams(deps.conn):
        if t.name == team:
            return t.id
    raise ValueError(f"unknown team {team!r}")


def human_review(state: TriageState, deps: TriageDeps) -> NodeResult:
    proposal = agent_proposal(state)
    raw = interrupt(build_interrupt_payload(state))  # pauses here until Command(resume=...)

    decision = ReviewDecision.model_validate(raw)
    changes = decision.corrected.changed() if decision.corrected else {}
    final = {**proposal, **changes}
    if "team" in changes:
        final["team_id"] = team_id_for(deps, changes["team"])

    review = repo.record_human_review(
        deps.conn,
        NewHumanReview(
            run_id=state["run_id"],
            work_item_id=state["work_item"].id,
            reviewer=decision.reviewer,
            action=decision.action,
            original=proposal,
            corrected=changes or None,
            comment=decision.comment,
        ),
    )
    update: dict[str, Any] = {
        "review_action": decision.action,
        "reviewer": decision.reviewer,
        "agent_proposal": proposal,
    }
    if decision.action == "edit":
        update |= {k: final[k] for k in ("category", "priority", "team", "team_id")}
    return NodeResult(
        update=update,
        output={
            "action": decision.action,
            "reviewer": decision.reviewer,
            "comment": decision.comment,
            "proposed": proposal,
            "corrected": changes or None,
            "final": final if decision.action != "reject" else None,
            "human_review_id": review.id,
        },
        reasoning=decision.comment,
    )
