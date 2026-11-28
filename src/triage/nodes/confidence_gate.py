"""confidence_gate: decide auto-approve vs human review, with every reason spelled out."""

from triage.db import repository as repo
from triage.graph.audit import NodeResult
from triage.graph.deps import TriageDeps
from triage.graph.state import TriageState

SLA_DISAGREEMENT_LEVELS = 2


def _rank(priority: str) -> int:
    return int(priority[1])  # "P1" -> 1


def review_reasons(state: TriageState, threshold: float) -> list[str]:
    """Return why this item needs a human; empty means it can be auto-approved."""
    reasons: list[str] = []

    cat_conf = state["category_confidence"]
    if cat_conf < threshold:
        detail = ""
        if not state.get("classify_agreement", True):
            detail = (
                f" (classify passes disagreed: {state['category']} vs {state['category_check']})"
            )
        reasons.append(f"category confidence {cat_conf:.2f} < {threshold:.2f}{detail}")

    route_conf = state["route_confidence"]
    if route_conf < threshold:
        reasons.append(f"route confidence {route_conf:.2f} < {threshold:.2f}")

    if state["priority"] == "P1":
        reasons.append("priority P1 is always human-checked")

    # A floor of P4 means "no SLA rule matched", so only a rule that fired can disagree.
    llm, floor = state["llm_priority"], state["sla_floor"]
    gap = _rank(llm) - _rank(floor)
    if gap >= SLA_DISAGREEMENT_LEVELS:
        reasons.append(f"LLM priority {llm} and SLA rule {floor} disagree by {gap} levels")

    for flag in state.get("ingest_flags", []):
        reasons.append(f"ingest flagged {flag}")
    return reasons


def confidence_gate(state: TriageState, deps: TriageDeps) -> NodeResult:
    reasons = review_reasons(state, deps.confidence_threshold)
    needs_review = bool(reasons)
    if needs_review:
        repo.set_work_item_status(deps.conn, state["work_item"].id, "pending_review")
    return NodeResult(
        update={"needs_review": needs_review, "review_reasons": reasons},
        output={
            "decision": "human_review" if needs_review else "auto_approve",
            "reason": "; ".join(reasons) if reasons else "all checks passed",
            "reasons": reasons,
            "threshold": deps.confidence_threshold,
            "category_confidence": state["category_confidence"],
            "route_confidence": state["route_confidence"],
        },
    )
