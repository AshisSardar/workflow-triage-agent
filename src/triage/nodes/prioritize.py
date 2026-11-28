"""prioritize: LLM priority, raised to the SLA floor from triage.sla_priority() if needed."""

from triage.db import repository as repo
from triage.graph.audit import NodeResult
from triage.graph.deps import TriageDeps
from triage.graph.state import TriageState
from triage.llm.structured import build_messages, invoke_structured
from triage.models.outputs import PrioritizeOutput
from triage.models.taxonomy import Priority
from triage.prompts import load_prompt


def more_urgent(a: Priority, b: Priority) -> Priority:
    """'P1' is the most urgent; the labels sort lexically in urgency order."""
    return min(a, b)


def prioritize(state: TriageState, deps: TriageDeps) -> NodeResult:
    item, category = state["work_item"], state["category"]
    system, user = load_prompt("prioritize", deps.prompt_version).render(
        category=category, source=item.source, title=item.title, body=item.body
    )
    result = invoke_structured(
        deps.require_llm(), PrioritizeOutput, build_messages(system, user), retry=deps.retry
    )
    llm_priority = result.parsed.priority
    sla_floor = repo.sla_priority(deps.conn, category, f"{item.title}\n{item.body}")
    final = more_urgent(llm_priority, sla_floor)
    overridden = final != llm_priority

    reason = result.parsed.reasoning
    if overridden:
        reason += f" SLA rule raised priority from {llm_priority} to {sla_floor}."
    return NodeResult(
        update={
            "priority": final,
            "priority_reason": reason,
            "llm_priority": llm_priority,
            "sla_floor": sla_floor,
        },
        output={
            "priority": final,
            "llm_priority": llm_priority,
            "sla_floor": sla_floor,
            "sla_override": overridden,
        },
        confidence=result.parsed.confidence,
        reasoning=reason,
        tokens=result.tokens,
        uses_llm=True,
    )
