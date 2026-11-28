"""Structured outputs requested from the LLM (one per LLM node)."""

from pydantic import BaseModel, ConfigDict, Field

from triage.models.taxonomy import Category, Priority, TeamName


class _LLMOutput(BaseModel):
    model_config = ConfigDict(frozen=True)

    confidence: float = Field(
        ge=0.0, le=1.0, description="Probability (0-1) that your answer is correct."
    )
    reasoning: str = Field(description="One or two sentences explaining the decision.")


class ClassifyOutput(_LLMOutput):
    """Category of the work item."""

    category: Category = Field(description="Exactly one category from the list.")


class PrioritizeOutput(_LLMOutput):
    """Priority of the work item."""

    priority: Priority = Field(description="P1 (most urgent) to P4.")


class RouteOutput(_LLMOutput):
    """Team that should own the work item."""

    team: TeamName = Field(description="Exactly one team name from the list.")
