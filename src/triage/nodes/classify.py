"""classify: category + confidence from two independent, differently-framed LLM passes.

Self-reported LLM confidence is poorly calibrated, so the primary answer is checked by a
second pass with a different prompt (`classify_check`). The adjusted confidence is the
lower of the two when they agree, and is cut by DISAGREEMENT_PENALTY when they don't.
The primary pass's category is kept either way; disagreement mostly drives human review.
"""

from triage.graph.audit import NodeResult
from triage.graph.deps import TriageDeps
from triage.graph.state import TriageState
from triage.llm.structured import build_messages, invoke_structured
from triage.models.outputs import ClassifyOutput
from triage.prompts import load_prompt

DISAGREEMENT_PENALTY = 0.5


def combined_confidence(primary: ClassifyOutput, check: ClassifyOutput) -> float:
    lowest = min(primary.confidence, check.confidence)
    return lowest if primary.category == check.category else lowest * DISAGREEMENT_PENALTY


def _ask(deps: TriageDeps, prompt_name: str, **values: str) -> tuple[ClassifyOutput, int | None]:
    system, user = load_prompt(prompt_name, deps.prompt_version).render(**values)
    result = invoke_structured(
        deps.require_llm(), ClassifyOutput, build_messages(system, user), retry=deps.retry
    )
    return result.parsed, result.tokens


def classify(state: TriageState, deps: TriageDeps) -> NodeResult:
    item = state["work_item"]
    primary, t1 = _ask(deps, "classify", source=item.source, title=item.title, body=item.body)
    check, t2 = _ask(deps, "classify_check", title=item.title, body=item.body)

    agree = primary.category == check.category
    confidence = combined_confidence(primary, check)
    reasoning = primary.reasoning
    if not agree:
        reasoning += f" Second pass chose {check.category}: {check.reasoning}"
    tokens = None if t1 is None and t2 is None else (t1 or 0) + (t2 or 0)
    return NodeResult(
        update={
            "category": primary.category,
            "category_confidence": confidence,
            "category_check": check.category,
            "classify_agreement": agree,
        },
        output={
            "category": primary.category,
            "confidence": confidence,
            "llm_confidence": primary.confidence,
            "check_category": check.category,
            "check_confidence": check.confidence,
            "agreement": agree,
        },
        confidence=confidence,
        reasoning=reasoning,
        tokens=tokens,
        uses_llm=True,
    )
