"""route: pick the owning team from the teams table (LLM, structured output)."""

from triage.db import repository as repo
from triage.graph.audit import NodeResult
from triage.graph.deps import TriageDeps
from triage.graph.state import TriageState
from triage.llm.structured import build_messages, invoke_structured
from triage.models.outputs import RouteOutput
from triage.models.records import Team
from triage.prompts import load_prompt


class UnknownTeam(LookupError):
    """The model chose a team that is not in triage.teams."""


def format_teams(teams: list[Team]) -> str:
    return "\n".join(
        f"- {t.name}: {t.description} (keywords: {', '.join(t.keywords)})" for t in teams
    )


def route(state: TriageState, deps: TriageDeps) -> NodeResult:
    item = state["work_item"]
    teams = repo.list_teams(deps.conn)
    system, user = load_prompt("route", deps.prompt_version).render(
        teams=format_teams(teams),
        category=state["category"],
        priority=state["priority"],
        source=item.source,
        title=item.title,
        body=item.body,
    )
    result = invoke_structured(
        deps.require_llm(), RouteOutput, build_messages(system, user), retry=deps.retry
    )
    out = result.parsed
    by_name = {t.name: t for t in teams}
    if out.team not in by_name:
        raise UnknownTeam(f"model chose {out.team!r}, not one of {sorted(by_name)}")
    team = by_name[out.team]
    return NodeResult(
        update={"team": out.team, "team_id": team.id, "route_confidence": out.confidence},
        output={"team_id": team.id, "team": team.name, "confidence": out.confidence},
        confidence=out.confidence,
        reasoning=out.reasoning,
        tokens=result.tokens,
        uses_llm=True,
        extra_input={"teams_offered": [t.name for t in teams]},
    )
