"""Audit: triage metrics, and the full decision timeline for one work item."""

from html import escape

import components as ui
import pandas as pd
import streamlit as st

from triage.db import repository as repo


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.0%}"


ui.page_header("Audit", "How the agent is doing, and exactly what it decided for any item.")

with ui.db() as conn:
    summary = repo.get_metrics_summary(conn)
    metrics = repo.list_triage_metrics(conn)

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Items triaged", summary.items)
m2.metric("Auto-approval", _pct(summary.auto_approval_rate), help="Gate passed without review")
m3.metric("Override rate", _pct(summary.override_rate), help="Edited or rejected / reviewed")
avg_ms = summary.avg_latency_ms
m4.metric("Avg latency", "—" if avg_ms is None else f"{avg_ms / 1000:.1f} s")
m5.metric("Pending review", summary.pending_reviews)

if metrics:
    with st.expander("By category", expanded=False):
        st.dataframe(
            pd.DataFrame([m.model_dump() for m in metrics]),
            hide_index=True,
            column_config={
                "auto_approval_rate": st.column_config.NumberColumn(
                    "auto-approval", format="percent"
                ),
                "override_rate": st.column_config.NumberColumn("override", format="percent"),
                "avg_latency_ms": st.column_config.NumberColumn("avg ms"),
            },
        )

st.divider()
default_key = st.query_params.get("item", "")
key = st.text_input("Work item", value=default_key, key="audit-key", placeholder="42 or WI-0042")
if not key.strip():
    st.caption("Enter a work item id or external reference to see its decision timeline.")
    st.stop()

with ui.db() as conn:
    item = repo.find_work_item(conn, key)
    audit = repo.get_decision_audit(conn, item.id) if item else None

if item is None or audit is None:
    st.warning(f"No work item {key!r}.")
    st.stop()

with st.container(border=True):
    st.html(
        ui.ticket_html(
            item.title,
            item.body,
            [
                item.external_ref or f"#{item.id}",
                item.source,
                item.reporter or "no reporter",
                item.created_at.strftime("%d %b %Y %H:%M"),
            ],
        )
    )
    final = (
        f"{escape(audit.final_category or '—')} / {ui.priority_pill(audit.final_priority)} / "
        f"{escape(audit.final_team)}"
        if audit.final_team
        else "—"
    )
    st.html(
        '<div class="tri-kv" style="margin-top:12px">'
        f"<div>Status {ui.status_pill(audit.status)}</div>"
        f"<div>Final <b>{final}</b></div>"
        f"<div>Model <b>{escape(audit.model or '—')}</b></div>"
        f"<div>Prompts <b>{escape(audit.prompt_version or '—')}</b></div>"
        f"<div>Tokens <b>{audit.total_tokens or 0}</b></div>"
        f"<div>Latency <b>{audit.total_latency_ms or 0} ms</b></div>"
        "</div>"
    )

if audit.run_id is None:
    st.info("This item has not been triaged yet.")
    st.stop()

st.subheader("Decision timeline")
st.caption(f"Run {audit.run_id} · status {audit.run_status} · thread {audit.thread_id}")
for node, d in audit.timeline():
    st.html(
        ui.node_card(
            node,
            d.get("output") or {},
            confidence=d.get("confidence"),
            reasoning=d.get("reasoning"),
            latency_ms=d.get("latency_ms"),
            tokens=d.get("tokens"),
            at=d.get("at"),
        )
    )
if audit.review_action:
    st.caption(
        f"Human review: {audit.review_action} by {audit.reviewer}"
        + (f" — “{audit.review_comment}”" if audit.review_comment else "")
    )
