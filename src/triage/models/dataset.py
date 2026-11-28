"""Schema of a labelled work item in data/*.jsonl."""

from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from triage.models.taxonomy import Category, HardType, Priority, TeamName

Source = Literal["email", "portal", "chat", "phone", "monitoring"]


class Labels(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    category: Category
    priority: Priority
    team: TeamName


class DatasetItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    external_ref: str = Field(pattern=r"^WI-\d{4}$")
    source: Source
    reporter: str
    created_at: datetime
    language: str = Field(min_length=2)
    title: str = Field(min_length=1)
    body: str = Field(min_length=1)
    labels: Labels
    difficulty: Literal["normal", "hard"]
    hard_type: HardType | None = None
    expected_review: bool = False
    secondary_labels: Labels | None = None
    label_note: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.difficulty == "hard") != (self.hard_type is not None):
            raise ValueError("hard_type must be set exactly when difficulty is 'hard'")
        if (self.hard_type == "multi_issue") != (self.secondary_labels is not None):
            raise ValueError("secondary_labels must be set exactly for multi_issue items")
        if (self.hard_type == "non_english") == (self.language == "en"):
            raise ValueError("non_english items need a non-'en' language, and only they do")
        if self.difficulty == "hard" and not self.label_note:
            raise ValueError("hard items must explain their label in label_note")
        if self.created_at.tzinfo is None:
            raise ValueError("created_at must be timezone-aware")
        return self
