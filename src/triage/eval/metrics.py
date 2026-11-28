"""Pure metric calculations over agent predictions (no I/O, no LLM)."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from triage.models.dataset import Labels
from triage.nodes.confidence_gate import review_reasons

GATE_KEYS = (
    "category", "category_check", "classify_agreement", "category_confidence",
    "route_confidence", "priority", "llm_priority", "sla_floor", "ingest_flags",
)  # fmt: skip


@dataclass(frozen=True)
class Prediction:
    """The agent's output for one labelled item, plus what the gate needs to re-decide."""

    ref: str
    hard_type: str | None
    expected_review: bool
    truth: Labels
    category: str | None = None
    priority: str | None = None
    llm_priority: str | None = None
    team: str | None = None
    gate_state: dict[str, Any] = field(default_factory=dict)  # GATE_KEYS from the state
    latency_ms: int | None = None  # sum of node latencies
    wall_ms: int | None = None
    tokens: int | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def category_correct(self) -> bool:
        return self.category == self.truth.category

    @property
    def priority_correct(self) -> bool:
        return self.priority == self.truth.priority

    @property
    def priority_within_one(self) -> bool:
        return (
            self.priority is not None and abs(rank(self.priority) - rank(self.truth.priority)) <= 1
        )

    @property
    def llm_priority_correct(self) -> bool:
        return self.llm_priority == self.truth.priority

    @property
    def team_correct(self) -> bool:
        return self.team == self.truth.team

    @property
    def all_correct(self) -> bool:
        """'Right' means category, exact priority and team all match the label."""
        return self.category_correct and self.priority_correct and self.team_correct

    def gate_reasons(self, threshold: float) -> list[str]:
        return review_reasons(self.gate_state, threshold)  # type: ignore[arg-type]

    def sent_to_human(self, threshold: float) -> bool:
        return bool(self.gate_reasons(threshold))


def rank(priority: str) -> int:
    return int(priority[1])


def _rate(hits: int, total: int) -> float | None:
    return hits / total if total else None


@dataclass(frozen=True)
class Accuracy:
    n: int
    category: float | None
    priority_exact: float | None
    priority_within_one: float | None
    llm_priority_exact: float | None  # before the SLA floor was applied
    routing: float | None
    all_correct: float | None


def accuracy(preds: Sequence[Prediction]) -> Accuracy:
    ok = [p for p in preds if p.ok]
    n = len(ok)
    return Accuracy(
        n=n,
        category=_rate(sum(p.category_correct for p in ok), n),
        priority_exact=_rate(sum(p.priority_correct for p in ok), n),
        priority_within_one=_rate(sum(p.priority_within_one for p in ok), n),
        llm_priority_exact=_rate(sum(p.llm_priority_correct for p in ok), n),
        routing=_rate(sum(p.team_correct for p in ok), n),
        all_correct=_rate(sum(p.all_correct for p in ok), n),
    )


@dataclass(frozen=True)
class GateMetrics:
    threshold: float
    n: int
    auto: int
    human: int
    auto_rate: float | None
    human_rate: float | None
    auto_accuracy: float | None  # all-correct rate among auto-approved items
    auto_wrong: int  # wrong items that slipped through without review
    wrong_caught: float | None  # of wrong items, share the gate sent to a human
    expected_review_caught: float | None  # of items labelled expected_review, share sent


def gate_metrics(preds: Sequence[Prediction], threshold: float) -> GateMetrics:
    ok = [p for p in preds if p.ok]
    human = [p for p in ok if p.sent_to_human(threshold)]
    auto = [p for p in ok if not p.sent_to_human(threshold)]
    wrong = [p for p in ok if not p.all_correct]
    expected = [p for p in ok if p.expected_review]
    return GateMetrics(
        threshold=threshold,
        n=len(ok),
        auto=len(auto),
        human=len(human),
        auto_rate=_rate(len(auto), len(ok)),
        human_rate=_rate(len(human), len(ok)),
        auto_accuracy=_rate(sum(p.all_correct for p in auto), len(auto)),
        auto_wrong=sum(not p.all_correct for p in auto),
        wrong_caught=_rate(sum(p.sent_to_human(threshold) for p in wrong), len(wrong)),
        expected_review_caught=_rate(
            sum(p.sent_to_human(threshold) for p in expected), len(expected)
        ),
    )


@dataclass(frozen=True)
class Cost:
    avg_latency_ms: float | None
    avg_wall_ms: float | None
    avg_tokens: float | None
    avg_input_tokens: float | None
    avg_output_tokens: float | None
    usd_per_1000: float | None  # None when the model's price is unknown


def _avg(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def cost(preds: Sequence[Prediction], price_in: float | None, price_out: float | None) -> Cost:
    """`price_in` / `price_out` are USD per 1M tokens."""
    ok = [p for p in preds if p.ok]
    avg_in = _avg([p.input_tokens for p in ok])
    avg_out = _avg([p.output_tokens for p in ok])
    usd = None
    if (
        price_in is not None
        and price_out is not None
        and avg_in is not None
        and avg_out is not None
    ):
        usd = (avg_in * price_in + avg_out * price_out) / 1_000_000 * 1000
    return Cost(
        avg_latency_ms=_avg([p.latency_ms for p in ok if p.latency_ms is not None]),
        avg_wall_ms=_avg([p.wall_ms for p in ok if p.wall_ms is not None]),
        avg_tokens=_avg([p.tokens for p in ok if p.tokens is not None]),
        avg_input_tokens=avg_in,
        avg_output_tokens=avg_out,
        usd_per_1000=usd,
    )


def by_group(preds: Sequence[Prediction]) -> dict[str, Accuracy]:
    """Accuracy per hard type ('normal' for ordinary items)."""
    groups: dict[str, list[Prediction]] = {}
    for p in preds:
        groups.setdefault(p.hard_type or "normal", []).append(p)
    return {k: accuracy(v) for k, v in sorted(groups.items(), key=lambda kv: kv[0] != "normal")}
