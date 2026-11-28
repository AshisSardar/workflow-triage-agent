"""Phase 7: evaluation metrics (pure), the runner (fake LLM, test DB), and the report."""

from datetime import datetime
from typing import Any

import psycopg
import pytest

from tests.fakes import FakeStructuredLLM
from triage.data.load import EVAL_FILE, read_items
from triage.eval.metrics import Prediction, accuracy, by_group, cost, gate_metrics
from triage.eval.report import RunInfo, render, summary_lines
from triage.eval.runner import EVAL_REF_PREFIX, EvalConfig, UsageMeter, evaluate
from triage.models.dataset import Labels
from triage.models.outputs import ClassifyOutput

Conn = psycopg.Connection[Any]


def pred(
    ref: str,
    truth: tuple[str, str, str],
    got: tuple[str, str, str],
    *,
    cat_conf: float = 0.9,
    route_conf: float = 0.9,
    llm_priority: str | None = None,
    sla_floor: str = "P4",
    expected_review: bool = False,
    hard_type: str | None = None,
    tokens: tuple[int, int] = (900, 100),
) -> Prediction:
    category, priority, team = got
    return Prediction(
        ref=ref,
        hard_type=hard_type,
        expected_review=expected_review,
        truth=Labels(category=truth[0], priority=truth[1], team=truth[2]),  # type: ignore[arg-type]
        category=category,
        priority=priority,
        llm_priority=llm_priority or priority,
        team=team,
        gate_state={
            "category": category,
            "category_check": category,
            "classify_agreement": True,
            "category_confidence": cat_conf,
            "route_confidence": route_conf,
            "priority": priority,
            "llm_priority": llm_priority or priority,
            "sla_floor": sla_floor,
            "ingest_flags": [],
        },  # fmt: skip
        latency_ms=3000,
        wall_ms=3100,
        tokens=sum(tokens),
        input_tokens=tokens[0],
        output_tokens=tokens[1],
    )


T = ("incident", "P3", "Database")
PREDS = [
    pred("A", T, T, cat_conf=0.95),  # right, confident -> auto
    pred("B", T, T, cat_conf=0.65),  # right, unsure -> human at 0.7+
    pred("C", T, ("question", "P3", "Database"), cat_conf=0.85),  # wrong cat, confident
    pred("D", T, ("incident", "P1", "Database"), llm_priority="P3", sla_floor="P1"),  # P1 rule
    pred(
        "E",
        T,
        ("incident", "P2", "Network"),
        route_conf=0.55,
        expected_review=True,
        hard_type="vague",
    ),  # fmt: skip
]


def test_accuracy() -> None:
    a = accuracy(PREDS)
    assert a.n == 5
    assert a.category == pytest.approx(4 / 5)
    assert a.priority_exact == pytest.approx(3 / 5)
    assert a.priority_within_one == pytest.approx(4 / 5)  # D is 2 levels off
    assert a.llm_priority_exact == pytest.approx(4 / 5)  # D's LLM said P3
    assert a.routing == pytest.approx(4 / 5)
    assert a.all_correct == pytest.approx(2 / 5)


@pytest.mark.parametrize(
    ("threshold", "auto", "auto_wrong", "wrong_caught"),
    [
        (0.6, {"A", "B", "C"}, 1, 2 / 3),  # C slips through
        (0.7, {"A", "C"}, 1, 2 / 3),
        (0.9, {"A"}, 0, 1.0),  # C (0.85) now caught
    ],
)
def test_gate_metrics(
    threshold: float, auto: set[str], auto_wrong: int, wrong_caught: float
) -> None:
    g = gate_metrics(PREDS, threshold)
    assert {p.ref for p in PREDS if not p.sent_to_human(threshold)} == auto
    assert (g.auto, g.human, g.auto_wrong) == (len(auto), 5 - len(auto), auto_wrong)
    assert g.wrong_caught == pytest.approx(wrong_caught)
    assert g.expected_review_caught == 1.0  # E always caught (route conf 0.55)


def test_cost_per_thousand() -> None:
    c = cost(PREDS, price_in=0.15, price_out=0.60)
    # (900 * 0.15 + 100 * 0.60) / 1e6 * 1000 = $0.195 per 1,000 items
    assert c.usd_per_1000 == pytest.approx(0.195)
    assert c.avg_tokens == 1000
    assert cost(PREDS, None, None).usd_per_1000 is None


def test_failed_predictions_are_excluded_but_counted() -> None:
    failed = Prediction(ref="F", hard_type=None, expected_review=False,
                        truth=Labels(category="incident", priority="P3", team="Database"),
                        error="Boom")  # fmt: skip
    assert accuracy([*PREDS, failed]).n == 5
    info = _info()
    assert "1 failed" in render([*PREDS, failed], info)


def test_by_group_puts_normal_first() -> None:
    assert list(by_group(PREDS)) == ["normal", "vague"]


def _info() -> RunInfo:
    return RunInfo(
        started=datetime(2026, 11, 28, 18, 0), dataset="data/eval_set.jsonl", provider="groq",
        model="openai/gpt-oss-120b", prompt_version="v1", configured_threshold=0.75,
        thresholds=(0.6, 0.7, 0.8, 0.9), price_in=0.15, price_out=0.60, price_source="test",
    )  # fmt: skip


def test_report_has_every_section_and_threshold_row() -> None:
    md = render(PREDS, _info())
    for heading in ("## Accuracy", "## Human-in-the-loop", "## Cost and latency",
                    "## Threshold trade-off", "## By item type", "## Per item"):  # fmt: skip
        assert heading in md
    for t in ("| 0.6 |", "| 0.7 |", "| 0.75 (current) |", "| 0.8 |", "| 0.9 |"):
        assert t in md
    assert "$0.20" in md  # cost per 1,000 rounded
    assert len(summary_lines(PREDS, _info())) == 4 + 5


# --- runner on the test DB with a fake LLM ---------------------------------------------------


class RateLimitError(Exception):
    status_code = 429


@pytest.mark.db
def test_evaluate_runs_items_and_leaves_no_trace(conn: Conn) -> None:
    items = read_items(EVAL_FILE)[:3]
    llm = FakeStructuredLLM()
    preds = evaluate(conn, items, llm, EvalConfig("fake", "v1", 0.75), sleep=lambda _: None)

    assert [p.ref for p in preds] == [i.external_ref for i in items]
    assert all(p.ok and p.category == "incident" and p.team == "Database" for p in preds)
    assert all(p.input_tokens == 4 * 32 and p.output_tokens == 4 * 10 for p in preds)
    left = conn.execute(
        "SELECT count(*) AS n FROM triage.work_items WHERE external_ref LIKE %s",
        (EVAL_REF_PREFIX + "%",),
    ).fetchone()
    assert left == {"n": 0}  # everything rolled back


@pytest.mark.db
def test_evaluate_retries_rate_limits(conn: Conn) -> None:
    items = read_items(EVAL_FILE)[:1]
    ok = ClassifyOutput(category="incident", confidence=0.9, reasoning="x")
    llm = FakeStructuredLLM({ClassifyOutput: [RateLimitError("slow down"), ok]})
    waits: list[float] = []
    (p,) = evaluate(conn, items, llm, EvalConfig("fake", "v1", 0.75), sleep=waits.append)
    assert p.ok and waits == [10.0]


@pytest.mark.db
def test_evaluate_records_other_failures(conn: Conn) -> None:
    items = read_items(EVAL_FILE)[:1]
    llm = FakeStructuredLLM({ClassifyOutput: ValueError("bad output")})
    (p,) = evaluate(conn, items, llm, EvalConfig("fake", "v1", 0.75), sleep=lambda _: None)
    assert not p.ok and p.error == "ValueError: bad output"


def test_usage_meter_counts_tokens() -> None:
    meter = UsageMeter(FakeStructuredLLM())
    meter.with_structured_output(ClassifyOutput, include_raw=True).invoke([])
    assert meter.snapshot() == (32, 10)
