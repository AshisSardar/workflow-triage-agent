"""Graph state. Nodes return partial updates; LangGraph merges them into the state.

Persisted by the Postgres checkpointer between pause and resume, so every value must be
serializable (primitives, or classes allowlisted in triage.db.checkpointer).
"""

from typing import Any, TypedDict

from pydantic import BaseModel, ConfigDict

from triage.models.records import ReviewAction
from triage.models.taxonomy import Category, Priority, TeamName


class TicketInput(BaseModel):
    """The work item as the graph sees it (normalised by `ingest`)."""

    model_config = ConfigDict(frozen=True)

    id: int
    external_ref: str | None = None
    source: str
    reporter: str | None = None
    title: str
    body: str


class TriageState(TypedDict, total=False):
    run_id: str  # triage.agent_runs.run_id
    work_item: TicketInput
    # ingest
    ingest_flags: list[str]  # e.g. very_short, missing_reporter
    # classify (two passes)
    category: Category
    category_confidence: float  # adjusted for agreement between the passes
    category_check: Category  # the second pass's answer
    classify_agreement: bool
    # prioritize
    priority: Priority
    priority_reason: str
    llm_priority: Priority
    sla_floor: Priority
    # route
    team: TeamName
    team_id: int
    route_confidence: float
    # confidence_gate
    needs_review: bool
    review_reasons: list[str]
    # human_review
    review_action: ReviewAction
    reviewer: str
    agent_proposal: dict[str, Any]  # what the agent proposed before any human change
