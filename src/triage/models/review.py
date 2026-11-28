"""A reviewer's decision, passed to the paused graph via Command(resume=...)."""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from triage.models.records import ReviewAction
from triage.models.taxonomy import Category, Priority, TeamName


class Correction(BaseModel):
    """Fields a reviewer may override. Unset fields keep the agent's proposal."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: Category | None = None
    priority: Priority | None = None
    team: TeamName | None = None

    def changed(self) -> dict[str, str]:
        return self.model_dump(exclude_none=True)


class ReviewDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action: ReviewAction
    reviewer: str = Field(min_length=1)
    comment: str | None = None
    corrected: Correction | None = None

    @model_validator(mode="after")
    def _corrections_match_action(self) -> Self:
        has_changes = bool(self.corrected and self.corrected.changed())
        if self.action == "edit" and not has_changes:
            raise ValueError("'edit' needs at least one corrected field (category/priority/team)")
        if self.action != "edit" and has_changes:
            raise ValueError(f"'{self.action}' cannot carry corrections; use 'edit'")
        return self
