"""Evaluate the triage agent on the held-out set and write eval/results_<date>.md.

    python -m uv run python scripts/evaluate.py
    python -m uv run python scripts/evaluate.py --limit 10 --thresholds 0.6,0.7,0.8,0.9

Runs the real graph with the configured LLM (one pass per item) against DATABASE_URL for
the SLA function and teams; every database write is rolled back. Per-item predictions are
saved next to the report as results_<date>.jsonl.
"""

import argparse
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from triage.config import get_settings
from triage.data.load import EVAL_FILE, read_items
from triage.db.connection import connect
from triage.eval.metrics import Prediction
from triage.eval.pricing import PRICE_SOURCE, price_for
from triage.eval.report import RunInfo, render, summary_lines
from triage.eval.runner import EvalConfig, evaluate
from triage.llm import get_llm
from triage.logs import configure_logging

ROOT = Path(__file__).resolve().parents[1]


def _out_path(out_dir: Path, started: datetime) -> Path:
    base = out_dir / f"results_{started:%Y-%m-%d}.md"
    n = 2
    while base.exists():
        base = out_dir / f"results_{started:%Y-%m-%d}_{n}.md"
        n += 1
    return base


def _progress(i: int, n: int, p: Prediction) -> None:
    if not p.ok:
        print(f"[{i:>2}/{n}] {p.ref} FAILED {p.error}")
        return
    marks = "".join("✓" if x else "✗" for x in (p.category_correct, p.priority_correct,
                                                 p.team_correct))  # fmt: skip
    print(f"[{i:>2}/{n}] {p.ref} {marks}  {p.category}/{p.priority}/{p.team}  "
          f"{p.tokens} tok  {(p.wall_ms or 0) / 1000:.1f}s")  # fmt: skip


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--file", type=Path, default=EVAL_FILE)
    parser.add_argument("--limit", type=int, help="only the first N items")
    parser.add_argument("--thresholds", default="0.6,0.7,0.8,0.9")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "eval")
    parser.add_argument("--database-url", help="defaults to DATABASE_URL")
    parser.add_argument("--price-in", type=float, help="USD per 1M input tokens")
    parser.add_argument("--price-out", type=float, help="USD per 1M output tokens")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging("WARNING", settings.log_format)  # retries/failures; progress is printed
    thresholds = tuple(float(t) for t in args.thresholds.split(","))
    items = read_items(args.file)[: args.limit]
    known = price_for(settings.llm_model)
    price_in = args.price_in if args.price_in is not None else (known[0] if known else None)
    price_out = args.price_out if args.price_out is not None else (known[1] if known else None)
    source = "command line" if args.price_in is not None else PRICE_SOURCE

    started = datetime.now().astimezone()
    print(f"evaluating {len(items)} items with {settings.llm_provider}/{settings.llm_model}…")
    cfg = EvalConfig(settings.llm_model, settings.prompt_version, settings.confidence_threshold)
    with connect(args.database_url) as conn:
        preds = evaluate(conn, items, get_llm(settings), cfg, progress=_progress)

    info = RunInfo(
        started=started,
        dataset=str(args.file.relative_to(ROOT) if args.file.is_relative_to(ROOT) else args.file),
        provider=settings.llm_provider,
        model=settings.llm_model,
        prompt_version=settings.prompt_version,
        configured_threshold=settings.confidence_threshold,
        thresholds=thresholds,
        price_in=price_in,
        price_out=price_out,
        price_source=source,
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    report = _out_path(args.out_dir, started)
    report.write_text(render(preds, info), encoding="utf-8")
    with report.with_suffix(".jsonl").open("w", encoding="utf-8") as f:
        for p in preds:
            record = {**asdict(p), "truth": p.truth.model_dump()}
            f.write(json.dumps(record, default=str, ensure_ascii=False) + "\n")

    print()
    print("\n".join(summary_lines(preds, info)))
    print(f"\nreport: {report.relative_to(ROOT) if report.is_relative_to(ROOT) else report}")


if __name__ == "__main__":
    main()
