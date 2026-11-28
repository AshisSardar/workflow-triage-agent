"""Assemble the triage graph:

START -> ingest -> classify -> prioritize -> route -> confidence_gate
            confidence_gate --(needs_review)--> human_review --> finalize -> END
            confidence_gate --(otherwise)-----------------------> finalize -> END
"""

from typing import Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from triage.graph.audit import NodeFn, audited_node
from triage.graph.deps import TriageDeps
from triage.graph.state import TriageState
from triage.models.records import NodeName
from triage.nodes.classify import classify
from triage.nodes.confidence_gate import confidence_gate
from triage.nodes.finalize import finalize
from triage.nodes.human_review import human_review
from triage.nodes.ingest import ingest
from triage.nodes.prioritize import prioritize
from triage.nodes.route import route

NODES: dict[NodeName, NodeFn] = {
    "ingest": ingest,
    "classify": classify,
    "prioritize": prioritize,
    "route": route,
    "confidence_gate": confidence_gate,
    "human_review": human_review,
    "finalize": finalize,
}
LINEAR: list[NodeName] = ["ingest", "classify", "prioritize", "route", "confidence_gate"]
AUTO_PATH: list[NodeName] = [*LINEAR, "finalize"]
REVIEW_PATH: list[NodeName] = [*LINEAR, "human_review", "finalize"]


def after_gate(state: TriageState) -> Literal["human_review", "finalize"]:
    return "human_review" if state["needs_review"] else "finalize"


def build_graph(
    deps: TriageDeps, checkpointer: BaseCheckpointSaver | None = None
) -> CompiledStateGraph:
    """A checkpointer is required for human review (interrupt) to pause and resume."""
    graph = StateGraph(TriageState)
    for name, fn in NODES.items():
        graph.add_node(name, audited_node(name, fn, deps))
    graph.add_edge(START, LINEAR[0])
    for a, b in zip(LINEAR, LINEAR[1:], strict=False):
        graph.add_edge(a, b)
    graph.add_conditional_edges("confidence_gate", after_gate, ["human_review", "finalize"])
    graph.add_edge("human_review", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)
