"""Shared UI pieces: theme, connections, and small HTML render helpers.

No business logic here: pages call triage.db.repository, triage.run and triage.review.
All user-supplied text is HTML-escaped before it is rendered.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from html import escape
from typing import Any

import streamlit as st
from langgraph.checkpoint.postgres import PostgresSaver

from triage.config import get_settings
from triage.db.checkpointer import open_checkpointer
from triage.db.connection import connect
from triage.db.repository import Conn
from triage.llm.structured import StructuredOutputModel
from triage.models.records import Decision

NODE_LABELS = {
    "ingest": "Ingest",
    "classify": "Classify",
    "prioritize": "Prioritize",
    "route": "Route",
    "confidence_gate": "Confidence gate",
    "human_review": "Human review",
    "finalize": "Finalize",
}

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
:root {
  --bg: #f6f7f9; --card: #ffffff; --border: #e4e7ec; --text: #101828; --muted: #667085;
  --accent: #2563eb; --ok: #039855; --warn: #dc6803; --bad: #d92d20; --soft: #f9fafb;
}
html, body, .stApp, [data-testid="stSidebar"] { font-family: 'Inter', system-ui, sans-serif; }
.stApp { background: var(--bg); }
.block-container { max-width: 1120px; padding-top: 2.2rem; padding-bottom: 4rem; }
#MainMenu, footer, [data-testid="stDecoration"] { display: none; }
[data-testid="stSidebar"] { background: var(--card); border-right: 1px solid var(--border); }

.tri-header h1 { font-size: 1.55rem; font-weight: 650; letter-spacing: -0.015em;
  color: var(--text); margin: 0; padding: 0; }
.tri-header p { color: var(--muted); margin: .3rem 0 1.4rem; font-size: .95rem; }
.tri-brand { font-weight: 700; font-size: 1rem; letter-spacing: -0.01em; color: var(--text); }
.tri-brand span { color: var(--accent); }
.tri-sub { color: var(--muted); font-size: .8rem; }

.tri-card { background: var(--card); border: 1px solid var(--border); border-radius: 10px;
  padding: 14px 16px; margin: 0 0 10px; box-shadow: 0 1px 2px rgba(16,24,40,.04); }
.tri-node { display: grid; grid-template-columns: 150px 1fr auto; gap: 14px; align-items: start; }
.tri-node .name { font-weight: 600; font-size: .72rem; text-transform: uppercase;
  letter-spacing: .06em; color: var(--muted); padding-top: 3px; }
.tri-node .summary { font-weight: 560; color: var(--text); font-size: .93rem; }
.tri-node .reason { color: var(--muted); font-size: .85rem; margin-top: 3px; line-height: 1.45; }
.tri-node.error { border-color: #fecdca; background: #fffbfa; }
.tri-meta { color: var(--muted); font-size: .75rem; white-space: nowrap; text-align: right;
  font-variant-numeric: tabular-nums; line-height: 1.6; }

.pill { display: inline-block; padding: 1px 9px; border-radius: 999px; font-size: .72rem;
  font-weight: 600; border: 1px solid transparent; vertical-align: 1px; }
.pill.p1 { background: #fef3f2; color: #b42318; border-color: #fecdca; }
.pill.p2 { background: #fffaeb; color: #b54708; border-color: #fedf89; }
.pill.p3 { background: #eff8ff; color: #175cd3; border-color: #b2ddff; }
.pill.p4, .pill.neutral { background: #f2f4f7; color: #344054; border-color: #e4e7ec; }
.pill.ok { background: #ecfdf3; color: #027a48; border-color: #abefc6; }
.pill.warn { background: #fffaeb; color: #b54708; border-color: #fedf89; }
.pill.bad { background: #fef3f2; color: #b42318; border-color: #fecdca; }

.tri-ticket-title { font-weight: 650; font-size: 1.05rem; color: var(--text); }
.tri-ticket-meta { color: var(--muted); font-size: .8rem; margin: 2px 0 10px; }
.tri-ticket { white-space: pre-wrap; background: var(--soft); border: 1px solid var(--border);
  border-radius: 8px; padding: 10px 12px; font-size: .9rem; color: #344054; line-height: 1.5; }

.tri-fields { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 14px 0 6px; }
.tri-field { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px;
  background: var(--card); }
.tri-field .label { font-size: .7rem; color: var(--muted); text-transform: uppercase;
  letter-spacing: .06em; font-weight: 600; }
.tri-field .value { font-weight: 620; font-size: .98rem; margin: 3px 0 8px; color: var(--text); }
.conf-row { display: flex; align-items: center; gap: 8px; font-size: .75rem; color: var(--muted);
  font-variant-numeric: tabular-nums; }
.conf-track { flex: 1; height: 6px; background: #eef0f3; border-radius: 4px; overflow: hidden; }
.conf-fill { height: 100%; border-radius: 4px; }

.tri-reasons { margin: 8px 0 4px; padding: 0; list-style: none; }
.tri-reasons li { font-size: .85rem; color: #93370d; background: #fffaeb;
  border: 1px solid #fedf89; border-radius: 6px; padding: 4px 9px; margin: 4px 0; }
.tri-kv { display: flex; flex-wrap: wrap; gap: 18px; font-size: .82rem; color: var(--muted); }
.tri-kv b { color: var(--text); font-weight: 600; }

div[data-testid="stMetric"] { background: var(--card); border: 1px solid var(--border);
  border-radius: 10px; padding: 12px 14px; }
div[data-testid="stMetricLabel"] p { font-size: .75rem; text-transform: uppercase;
  letter-spacing: .05em; color: var(--muted); font-weight: 600; }
div[data-testid="stForm"] { border: 1px solid var(--border); border-radius: 10px;
  background: var(--soft); padding: 14px 16px; }
.stButton > button, .stFormSubmitButton > button { border-radius: 8px; font-weight: 560; }
[data-testid="stVerticalBlockBorderWrapper"] { border-radius: 12px; }
"""


# --- setup ------------------------------------------------------------------------------------


def apply_theme() -> None:
    st.html(f"<style>{CSS}</style>")


def page_header(title: str, subtitle: str = "") -> None:
    st.html(
        f'<div class="tri-header"><h1>{escape(title)}</h1>'
        f"{f'<p>{escape(subtitle)}</p>' if subtitle else ''}</div>"
    )


def sidebar() -> None:
    settings = get_settings()
    with st.sidebar:
        st.html(
            '<div class="tri-brand">Workflow <span>Triage</span></div>'
            f'<div class="tri-sub">{escape(settings.llm_provider)} · '
            f"{escape(settings.llm_model or 'no model set')} · prompts "
            f"{escape(settings.prompt_version)}</div>"
        )
        st.text_input("Reviewer", key="reviewer", placeholder="your name")


def reviewer_name() -> str:
    return str(st.session_state.get("reviewer") or "").strip()


@contextmanager
def db() -> Iterator[Conn]:
    """Short-lived autocommit connection (app role) for one page action."""
    with connect(autocommit=True) as conn:
        yield conn


@contextmanager
def checkpointer() -> Iterator[PostgresSaver]:
    with open_checkpointer() as saver:
        yield saver


@st.cache_resource(show_spinner=False)
def _configured_llm() -> StructuredOutputModel:
    from triage.llm import get_llm

    return get_llm(get_settings())


def llm() -> StructuredOutputModel:
    """The configured model; tests put a fake in st.session_state['llm_override']."""
    return st.session_state.get("llm_override") or _configured_llm()


def flash(message: str) -> None:
    """Show a message after the next rerun."""
    st.session_state["_flash"] = message


def show_flash() -> None:
    if msg := st.session_state.pop("_flash", None):
        st.success(msg)


# --- small HTML pieces --------------------------------------------------------------------------


def pill(text: str, kind: str = "neutral") -> str:
    return f'<span class="pill {kind}">{escape(text)}</span>'


def priority_pill(priority: str | None) -> str:
    if not priority:
        return pill("—")
    return pill(priority, priority.lower())


def status_pill(status: str | None) -> str:
    kind = {"assigned": "ok", "pending_review": "warn", "rejected": "bad"}.get(status or "", "")
    return pill((status or "—").replace("_", " "), kind or "neutral")


def confidence_bar(value: float | None, threshold: float) -> str:
    if value is None:
        return '<div class="conf-row">no confidence</div>'
    color = "var(--ok)" if value >= threshold else "var(--warn)" if value >= 0.5 else "var(--bad)"
    pct = max(0.0, min(1.0, value)) * 100
    return (
        f'<div class="conf-row"><div class="conf-track"><div class="conf-fill" '
        f'style="width:{pct:.0f}%;background:{color}"></div></div>{value:.2f}</div>'
    )


def field_card(label: str, value_html: str, confidence: float | None, threshold: float) -> str:
    return (
        f'<div class="tri-field"><div class="label">{escape(label)}</div>'
        f'<div class="value">{value_html}</div>{confidence_bar(confidence, threshold)}</div>'
    )


def reasoning_html(parts: dict[str, str | None]) -> str:
    rows = "".join(
        f'<div style="margin:4px 0"><b>{escape(k)}</b> — '
        f'<span class="tri-sub" style="font-size:.88rem">{escape(v or "—")}</span></div>'
        for k, v in parts.items()
    )
    return f"<div>{rows}</div>"


def reasons_list(reasons: list[str]) -> str:
    items = "".join(f"<li>{escape(r)}</li>" for r in reasons)
    return f'<ul class="tri-reasons">{items}</ul>' if items else ""


def ticket_html(title: str, body: str, meta: list[str]) -> str:
    meta_text = " · ".join(escape(m) for m in meta if m)
    return (
        f'<div class="tri-ticket-title">{escape(title)}</div>'
        f'<div class="tri-ticket-meta">{meta_text}</div>'
        f'<div class="tri-ticket">{escape(body)}</div>'
    )


def summarize(node: str, output: dict[str, Any]) -> str:
    """One-line, human-readable summary of a node's audit output (returns HTML)."""
    if "error" in output:
        return f"Failed: {escape(str(output['error']))} — {escape(str(output.get('message')))}"
    match node:
        case "ingest":
            flags = output.get("flags") or []
            return "Normalised" + (f" · flags: {escape(', '.join(flags))}" if flags else "")
        case "classify":
            agree = output.get("agreement", True)
            check = "" if agree else f" · second pass said {escape(str(output['check_category']))}"
            return f"{escape(str(output.get('category')))}{check}"
        case "prioritize":
            text = priority_pill(output.get("priority"))
            if output.get("sla_override"):
                text += (
                    f" &nbsp;LLM {escape(str(output['llm_priority']))}, raised by SLA rule to "
                    f"{escape(str(output['sla_floor']))}"
                )
            return text
        case "route":
            return escape(str(output.get("team")))
        case "confidence_gate":
            if output.get("decision") == "human_review":
                return pill("sent to human review", "warn")
            return pill("auto-approved", "ok")
        case "human_review":
            action = str(output.get("action"))
            kind = {"approve": "ok", "edit": "warn", "reject": "bad"}.get(action, "neutral")
            text = f"{pill(action, kind)} by {escape(str(output.get('reviewer')))}"
            if corrected := output.get("corrected"):
                changes = ", ".join(f"{k} → {v}" for k, v in corrected.items())
                text += f" &nbsp;{escape(changes)}"
            return text
        case "finalize":
            return status_pill(output.get("status"))
    return escape(str(output))


def node_card(
    node: str,
    output: dict[str, Any],
    *,
    confidence: float | None,
    reasoning: str | None,
    latency_ms: int | None,
    tokens: int | None,
    at: datetime | str | None = None,
) -> str:
    meta = []
    if confidence is not None:
        meta.append(f"conf {float(confidence):.2f}")
    if latency_ms is not None:
        meta.append(f"{latency_ms} ms")
    if tokens:
        meta.append(f"{tokens} tok")
    if at:
        stamp = at if isinstance(at, str) else at.isoformat()
        meta.append(escape(stamp[11:19]))
    reason = f'<div class="reason">{escape(reasoning)}</div>' if reasoning else ""
    gate_reasons = reasons_list(output.get("reasons") or []) if node == "confidence_gate" else ""
    css = "tri-card tri-node error" if "error" in output else "tri-card tri-node"
    return (
        f'<div class="{css}"><div class="name">{escape(NODE_LABELS.get(node, node))}</div>'
        f'<div><div class="summary">{summarize(node, output)}</div>{reason}{gate_reasons}</div>'
        f'<div class="tri-meta">{"<br>".join(meta)}</div></div>'
    )


def decision_card(d: Decision) -> str:
    return node_card(
        d.node_name,
        d.output,
        confidence=d.confidence,
        reasoning=d.reasoning,
        latency_ms=d.latency_ms,
        tokens=d.tokens,
        at=d.created_at,
    )
