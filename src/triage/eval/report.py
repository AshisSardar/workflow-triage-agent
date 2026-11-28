"""Render evaluation results as Markdown."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from triage.eval.metrics import Prediction, accuracy, by_group, cost, gate_metrics


@dataclass(frozen=True)
class RunInfo:
    started: datetime
    dataset: str
    provider: str
    model: str | None
    prompt_version: str
    configured_threshold: float
    thresholds: tuple[float, ...]
    price_in: float | None
    price_out: float | None
    price_source: str


def pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.0%}"


def num(x: float | None, fmt: str = ",.0f") -> str:
    return "—" if x is None else format(x, fmt)


def _mark(ok: bool) -> str:
    return "✓" if ok else "✗"


def render(preds: Sequence[Prediction], info: RunInfo) -> str:
    acc = accuracy(preds)
    c = cost(preds, info.price_in, info.price_out)
    failed = [p for p in preds if not p.ok]
    thresholds = sorted({*info.thresholds, info.configured_threshold})
    gates = [gate_metrics(preds, t) for t in thresholds]
    current = next(g for g in gates if g.threshold == info.configured_threshold)
    price = (
        f"${info.price_in}/1M in, ${info.price_out}/1M out ({info.price_source})"
        if info.price_in is not None and info.price_out is not None
        else "unknown for this model — pass --price-in/--price-out"
    )

    out: list[str] = [
        f"# Triage agent evaluation — {info.started:%Y-%m-%d %H:%M}",
        "",
        f"- **Dataset:** `{info.dataset}` — {len(preds)} items"
        f" ({sum(p.hard_type is not None for p in preds)} hard), {len(failed)} failed",
        f"- **Model:** {info.provider} / `{info.model}` · prompts `{info.prompt_version}`",
        f"- **Configured threshold:** {info.configured_threshold}",
        f"- **Pricing:** {price}",
        "- **Correct** = category, exact priority and team all match the label.",
        "",
        "## Accuracy (threshold-independent)",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Category accuracy | {pct(acc.category)} |",
        f"| Priority accuracy — exact | {pct(acc.priority_exact)} |",
        f"| Priority accuracy — within one level | {pct(acc.priority_within_one)} |",
        f"| Priority accuracy — LLM alone, before SLA floor | {pct(acc.llm_priority_exact)} |",
        f"| Routing accuracy | {pct(acc.routing)} |",
        f"| All three correct | {pct(acc.all_correct)} |",
        "",
        f"## Human-in-the-loop at the configured threshold ({info.configured_threshold})",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Auto-approved | {pct(current.auto_rate)} ({current.auto}) |",
        f"| Sent to human | {pct(current.human_rate)} ({current.human}) |",
        f"| Accuracy of auto-approved items alone | {pct(current.auto_accuracy)} |",
        f"| Wrong items the gate sent to a human | {pct(current.wrong_caught)} |",
        f"| Wrong items auto-approved (slipped through) | {current.auto_wrong} |",
        f"| `expected_review` items sent to a human | {pct(current.expected_review_caught)} |",
        "",
        "## Cost and latency per item",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Avg agent latency (sum of node times) | {num(c.avg_latency_ms)} ms |",
        f"| Avg wall time | {num(c.avg_wall_ms)} ms |",
        f"| Avg tokens | {num(c.avg_tokens)} ({num(c.avg_input_tokens)} in / "
        f"{num(c.avg_output_tokens)} out) |",
        f"| Estimated cost per 1,000 items | "
        f"{'—' if c.usd_per_1000 is None else f'${c.usd_per_1000:,.2f}'} |",
        "",
        "## Threshold trade-off",
        "",
        "The LLM ran once per item; the gate was re-scored offline at each threshold. Rules that "
        "don't depend on the threshold (P1, SLA disagreement, ingest flags) apply at every row.",
        "",
        "| Threshold | Auto-approved | Sent to human | Auto-approved accuracy | Wrong caught | "
        "Wrong slipped through | `expected_review` caught |",
        "|---|---|---|---|---|---|---|",
    ]
    for g in gates:
        star = " (current)" if g.threshold == info.configured_threshold else ""
        out.append(
            f"| {g.threshold}{star} | {pct(g.auto_rate)} ({g.auto}) | {pct(g.human_rate)} "
            f"({g.human}) | {pct(g.auto_accuracy)} | {pct(g.wrong_caught)} | {g.auto_wrong} | "
            f"{pct(g.expected_review_caught)} |"
        )

    out += [
        "",
        "## By item type",
        "",
        "| Type | n | Category | Priority exact | Priority ±1 | Routing | All correct |",
        "|---|---|---|---|---|---|---|",
    ]
    for group, a in by_group(preds).items():
        out.append(
            f"| {group} | {a.n} | {pct(a.category)} | {pct(a.priority_exact)} | "
            f"{pct(a.priority_within_one)} | {pct(a.routing)} | {pct(a.all_correct)} |"
        )

    out += [
        "",
        "## Per item",
        "",
        f"Gate column uses the configured threshold ({info.configured_threshold}).",
        "",
        "| Ref | Type | Label (cat / pri / team) | Agent (cat / pri / team) | C P T | "
        "Cat conf | Route conf | Gate |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for p in preds:
        t = p.truth
        label = f"{t.category} / {t.priority} / {t.team}"
        if not p.ok:
            out.append(f"| {p.ref} | {p.hard_type or ''} | {label} | **failed:** {p.error} "
                       f"| | | | |")  # fmt: skip
            continue
        agent = f"{p.category} / {p.priority} / {p.team}"
        if p.llm_priority != p.priority:
            agent += f" (LLM {p.llm_priority})"
        marks = " ".join(_mark(x) for x in (p.category_correct, p.priority_correct, p.team_correct))
        reasons = p.gate_reasons(info.configured_threshold)
        gate = "human: " + "; ".join(reasons) if reasons else "auto"
        cc = p.gate_state.get("category_confidence")
        rc = p.gate_state.get("route_confidence")
        out.append(
            f"| {p.ref} | {p.hard_type or ''} | {label} | {agent} | {marks} | "
            f"{num(cc, '.2f')} | {num(rc, '.2f')} | {gate.replace('|', '/')} |"
        )
    return "\n".join(out) + "\n"


def summary_lines(preds: Sequence[Prediction], info: RunInfo) -> list[str]:
    acc = accuracy(preds)
    c = cost(preds, info.price_in, info.price_out)
    lines = [
        f"items {len(preds)} (failed {sum(not p.ok for p in preds)}) · model {info.model}",
        f"category {pct(acc.category)} · priority {pct(acc.priority_exact)} exact / "
        f"{pct(acc.priority_within_one)} ±1 (LLM alone {pct(acc.llm_priority_exact)}) · "
        f"routing {pct(acc.routing)} · all three {pct(acc.all_correct)}",
        f"avg {num(c.avg_latency_ms)} ms, {num(c.avg_tokens)} tokens/item · "
        + ("cost n/a" if c.usd_per_1000 is None else f"${c.usd_per_1000:,.2f} per 1,000 items"),
        "threshold  auto  human  auto-acc  wrong-caught  slipped",
    ]
    for t in sorted({*info.thresholds, info.configured_threshold}):
        g = gate_metrics(preds, t)
        lines.append(
            f"  {t:<8} {pct(g.auto_rate):>5} {pct(g.human_rate):>6} {pct(g.auto_accuracy):>9} "
            f"{pct(g.wrong_caught):>13} {g.auto_wrong:>8}"
        )
    return lines
