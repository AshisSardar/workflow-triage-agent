"""Submit: paste a work item, run the agent, and show each node's decision as it lands."""

import components as ui
import streamlit as st

from triage.config import get_settings
from triage.db import repository as repo
from triage.models.records import AgentRun, NewWorkItem
from triage.run import run_item

SOURCES = ["portal", "email", "chat", "phone", "monitoring"]

ui.page_header("Submit a work item", "Paste a ticket and watch each agent step decide.")

with st.form("submit-form"):
    title = st.text_input("Title", key="submit-title", placeholder="e.g. VPN keeps dropping")
    body = st.text_area("Description", key="submit-body", height=150)
    c1, c2 = st.columns(2)
    source = c1.selectbox("Source", SOURCES, key="submit-source")
    reporter = c2.text_input("Reporter", key="submit-reporter", placeholder="name@corp.example")
    submitted = st.form_submit_button("Run triage", type="primary", key="submit-run")

if submitted:
    if not title.strip():
        st.error("A title is required.")
        st.stop()

    settings = get_settings()
    with ui.db() as conn, ui.checkpointer() as checkpointer:
        item = repo.create_work_item(
            conn,
            NewWorkItem(source=source, title=title, body=body, reporter=reporter.strip() or None),
        )
        status = st.status(f"Triaging item {item.id}…", expanded=True)

        def show_node(node_name: str, run: AgentRun) -> None:
            latest = [d for d in repo.list_decisions(conn, run.run_id) if d.node_name == node_name]
            status.update(label=f"{ui.NODE_LABELS.get(node_name, node_name)} done…")
            with status:
                st.html(ui.decision_card(latest[-1]))

        try:
            outcome = run_item(
                conn,
                item.id,
                llm=ui.llm(),
                model_name=settings.llm_model,
                prompt_version=settings.prompt_version,
                checkpointer=checkpointer,
                confidence_threshold=settings.confidence_threshold,
                on_node=show_node,
            )
        except Exception as e:  # shown to the user; the audit trail has the details
            status.update(label=f"Item {item.id}: agent failed", state="error")
            st.error(f"{type(e).__name__}: {e}")
            st.stop()

    s, run = outcome.state, outcome.run
    if outcome.paused:
        status.update(label=f"Item {item.id}: waiting for human review", state="complete")
        st.warning("Sent to the review queue.")
        st.page_link("review_queue.py", label="Open review queue", icon=":material/rule:")
    else:
        status.update(label=f"Item {item.id}: assigned", state="complete")
        st.success(
            f"Assigned to {s['team']} as {s['category']} / {s['priority']} "
            f"({run.total_tokens} tokens, {run.total_latency_ms} ms)."
        )
    st.caption(f"Work item id {item.id} · run {run.run_id} — look it up on the Audit page.")
