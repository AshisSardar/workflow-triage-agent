"""Known list prices (USD per 1M tokens) for cost estimates. Override on the command line.

Source: console.groq.com/docs/models, "Production Models" table, checked 2026-11-28.
Prices change; re-check before quoting a cost.
"""

PRICES_PER_1M: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-120b": (0.15, 0.60),
    "openai/gpt-oss-20b": (0.075, 0.30),
}
PRICE_SOURCE = "console.groq.com/docs/models (checked 2026-11-28)"


def price_for(model: str | None) -> tuple[float, float] | None:
    return PRICES_PER_1M.get(model or "")
