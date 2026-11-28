"""Typed rows for the `triage` schema (inputs to and results from db.repository)."""

from datetime import datetime
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from triage.models.taxonomy import Priority

__all__ = ["Priority"]  # re-exported for existing imports

WorkItemStatus = Literal["new", "triaging", "pending_review", "assigned", "rejected"]
RunStatus = Literal["running", "awaiting_review", "completed", "failed"]
NodeName = Literal[
    "ingest", "classify", "prioritize", "route", "confidence_gate", "human_review", "finalize"
]
ReviewAction = Literal["approve", "edit", "reject"]


class _Row(BaseModel):
    model_config = ConfigDict(frozen=True)


class Team(_Row):
    id: int
    name: str
    description: str
    keywords: list[str]


class NewWorkItem(_Row):
    source: str = Field(min_length=1)
    title: str = Field(min_length=1)
    body: str
    reporter: str | None = None
    external_ref: str | None = None  # id in the source system; unique when set
    created_at: datetime | None = None  # None -> now()


class WorkItem(NewWorkItem):
    id: int
    created_at: datetime
    updated_at: datetime
    status: WorkItemStatus
    final_category: str | None
    final_priority: Priority | None
    final_team_id: int | None


class AgentRun(_Row):
    run_id: UUID
    work_item_id: int
    thread_id: str
    started_at: datetime
    finished_at: datetime | None
    status: RunStatus
    model: str | None
    prompt_version: str | None
    total_tokens: int | None
    total_latency_ms: int | None


class NewDecision(_Row):
    run_id: UUID
    work_item_id: int
    node_name: NodeName
    input: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=dict)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    reasoning: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    latency_ms: int | None = Field(default=None, ge=0)
    tokens: int | None = Field(default=None, ge=0)


class Decision(NewDecision):
    id: int
    created_at: datetime


class NewHumanReview(_Row):
    run_id: UUID
    work_item_id: int
    reviewer: str = Field(min_length=1)
    action: ReviewAction
    original: dict[str, Any]
    corrected: dict[str, Any] | None = None
    comment: str | None = None

    @model_validator(mode="after")
    def _edit_needs_correction(self) -> Self:
        if self.action == "edit" and self.corrected is None:
            raise ValueError("an 'edit' review must include 'corrected'")
        return self


class HumanReview(NewHumanReview):
    id: int
    created_at: datetime


class PendingReview(_Row):
    work_item_id: int
    title: str
    body: str
    reporter: str | None
    source: str
    created_at: datetime
    run_id: UUID
    thread_id: str
    proposed_category: str | None
    category_confidence: float | None
    proposed_priority: Priority | None
    priority_reason: str | None
    proposed_team_id: int | None
    proposed_team: str | None
    route_reason: str | None
    review_reason: str | None
    waiting_since: datetime | None
    external_ref: str | None = None
    priority_confidence: float | None = None
    route_confidence: float | None = None
    review_reasons: list[str] = Field(default_factory=list)
    llm_priority: Priority | None = None
    sla_floor: Priority | None = None
    category_check: str | None = None
    category_reason: str | None = None


class DecisionAudit(_Row):
    """One row of triage.v_decision_audit: an item's latest run with every node's decision."""

    work_item_id: int
    title: str
    status: WorkItemStatus
    final_category: str | None
    final_priority: Priority | None
    final_team: str | None
    run_id: UUID | None
    thread_id: str | None
    run_status: RunStatus | None
    model: str | None
    prompt_version: str | None
    total_tokens: int | None
    total_latency_ms: int | None
    decisions: dict[str, dict[str, Any]] | None
    review_action: ReviewAction | None
    reviewer: str | None
    review_comment: str | None

    def timeline(self) -> list[tuple[str, dict[str, Any]]]:
        """(node_name, decision) in the order they were recorded."""
        return sorted((self.decisions or {}).items(), key=lambda kv: str(kv[1].get("at")))


class TriageMetrics(_Row):
    """One row of triage.v_triage_metrics (per agent-proposed category)."""

    category: str
    items: int
    auto_approved: int
    sent_to_review: int
    reviewed: int
    review_approved: int
    review_edited: int
    review_rejected: int
    auto_approval_rate: float | None
    override_rate: float | None
    avg_latency_ms: int | None
    avg_tokens: int | None


class MetricsSummary(_Row):
    items: int
    auto_approval_rate: float | None
    override_rate: float | None
    avg_latency_ms: int | None
    pending_reviews: int
