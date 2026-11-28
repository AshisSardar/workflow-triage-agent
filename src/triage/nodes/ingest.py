"""ingest: validate and normalise the work item, flag missing/ambiguous fields."""

import re

from triage.db import repository as repo
from triage.graph.audit import NodeResult
from triage.graph.deps import TriageDeps
from triage.graph.state import TicketInput, TriageState

MAX_BODY_CHARS = 4000
VERY_SHORT_CHARS = 20
_SPACES = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES = re.compile(r"\n{3,}")


class InvalidWorkItem(ValueError):
    """The work item has no usable text."""


def normalise_text(text: str) -> str:
    """Collapse runs of spaces/tabs, trim each line, and squeeze blank lines."""
    lines = (_SPACES.sub(" ", line).strip() for line in text.replace("\r\n", "\n").split("\n"))
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


def normalise(item: TicketInput) -> tuple[TicketInput, bool]:
    """Return the normalised item and whether the body was truncated."""
    title, body = normalise_text(item.title), normalise_text(item.body)
    if not title and not body:
        raise InvalidWorkItem(f"work item {item.id} has no title or body")
    truncated = len(body) > MAX_BODY_CHARS
    reporter = (item.reporter or "").strip() or None
    return (
        item.model_copy(
            update={"title": title, "body": body[:MAX_BODY_CHARS], "reporter": reporter}
        ),
        truncated,
    )


def quality_flags(item: TicketInput, truncated: bool) -> list[str]:
    """Deterministic signals that the ticket is missing information (normalised item)."""
    flags = []
    if not item.title:
        flags.append("missing_title")
    if not item.body:
        flags.append("missing_body")
    if not item.reporter:
        flags.append("missing_reporter")
    if len(item.title) + len(item.body) < VERY_SHORT_CHARS:
        flags.append("very_short")
    if truncated:
        flags.append("truncated")
    return flags


def ingest(state: TriageState, deps: TriageDeps) -> NodeResult:
    item, truncated = normalise(state["work_item"])
    flags = quality_flags(item, truncated)
    repo.set_work_item_status(deps.conn, item.id, "triaging")
    return NodeResult(
        update={"work_item": item, "ingest_flags": flags},
        output={
            "status": "triaging",
            "title": item.title,
            "body_chars": len(item.body),
            "flags": flags,
        },
    )
