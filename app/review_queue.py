"""Review queue: items paused for human review; approve, edit or reject each one."""

from html import escape

import components as ui
import streamlit as st

from triage.config import get_settings
from triage.db import repository as repo
from triage.models.records import PendingReview
from triage.models.taxonomy import CATEGORIES, TEAM_NAMES
from triage.review import ReviewError, diff_corrections, resume_run

PRIORITIES = ["P1", "P2", "P3", "P4"]
threshold = get_settings().confidence_threshold

with ui.db() as conn:
    pending = repo.list_pending_reviews(conn)

ui.page_header(
    "Review queue",
    f"{len(pending)} item{'s' if len(pending) != 1 else ''} waiting for a decision.",
)
ui.show_flash()
if not pending:
    st.info("Nothing to review. Items appear here when the confidence gate sends them.")
    st.stop()


def _index(options: list[str] | tuple[str, ...], value: str | None) -> int:
    return list(options).index(value) if value in options else 0


def _decide(p: PendingReview, action: str, chosen: dict[str, str], comment: str) -> None:
    reviewer = ui.reviewer_name()
    if not reviewer:
        st.error("Enter your name in the sidebar (Reviewer) first.")
        return
    proposed = {
        "category": p.proposed_category,
        "priority": p.proposed_priority,
        "team": p.proposed_team,
    }
    corrected = diff_corrections(proposed, chosen) if action == "edit" else None
    if action == "edit" and not corrected:
        st.error("Nothing changed: adjust a dropdown, or use Approve.")
        return
    if action == "reject" and not comment.strip():
        st.error("A comment is required to reject.")
        return
    try:
        with ui.db() as conn, ui.checkpointer() as checkpointer:
            outcome = resume_run(
                p.thread_id,
                action,  # type: ignore[arg-type]
                corrected,
                reviewer,
                comment.strip() or None,
                conn=conn,
                checkpointer=checkpointer,
            )
    except ReviewError as e:
        st.error(str(e))
        return
    s = outcome.state
    done = (
        "rejected → manual queue"
        if action == "reject"
        else f"assigned to {s['team']} ({s['category']} / {s['priority']})"
    )
    ui.flash(f"Item {p.work_item_id}: {action} by {reviewer} — {done}.")
    st.rerun()


for p in pending:
    tid = p.thread_id
    with st.container(border=True, key=f"card-{tid}"):
        waiting = p.waiting_since.strftime("%d %b %H:%M") if p.waiting_since else ""
        st.html(
            ui.ticket_html(
                p.title,
                p.body,
                [
                    p.external_ref or f"#{p.work_item_id}",
                    p.source,
                    p.reporter or "no reporter",
                    f"waiting since {waiting}" if waiting else "",
                ],
            )
        )
        check = (
            f" <span class='tri-sub'>(2nd pass: {escape(p.category_check)})</span>"
            if p.category_check and p.category_check != p.proposed_category
            else ""
        )
        sla = (
            f" <span class='tri-sub'>LLM {escape(p.llm_priority)} · "
            f"SLA {escape(p.sla_floor or '—')}</span>"
            if p.llm_priority and p.llm_priority != p.proposed_priority
            else ""
        )
        st.html(
            '<div class="tri-fields">'
            + ui.field_card(
                "Category",
                f"{escape(p.proposed_category or '—')}{check}",
                p.category_confidence,
                threshold,
            )
            + ui.field_card(
                "Priority",
                ui.priority_pill(p.proposed_priority) + sla,
                p.priority_confidence,
                threshold,
            )
            + ui.field_card("Team", escape(p.proposed_team or "—"), p.route_confidence, threshold)
            + "</div>"
            + ui.reasons_list(p.review_reasons)
        )
        with st.expander("Agent reasoning"):
            st.html(
                ui.reasoning_html(
                    {
                        "Category": p.category_reason,
                        "Priority": p.priority_reason,
                        "Team": p.route_reason,
                    }
                )
            )

        with st.form(f"review-{tid}", border=False):
            c1, c2, c3 = st.columns(3)
            category = c1.selectbox(
                "Category",
                CATEGORIES,
                index=_index(CATEGORIES, p.proposed_category),
                key=f"category-{tid}",
            )
            priority = c2.selectbox(
                "Priority",
                PRIORITIES,
                index=_index(PRIORITIES, p.proposed_priority),
                key=f"priority-{tid}",
            )
            team = c3.selectbox(
                "Team", TEAM_NAMES, index=_index(TEAM_NAMES, p.proposed_team), key=f"team-{tid}"
            )
            comment = st.text_input(
                "Comment", key=f"comment-{tid}", placeholder="Required when rejecting"
            )
            b1, b2, b3, _ = st.columns([1, 1, 1, 4])
            approve = b1.form_submit_button("Approve", type="primary", key=f"approve-{tid}")
            edit = b2.form_submit_button("Save edit", key=f"edit-{tid}")
            reject = b3.form_submit_button("Reject", key=f"reject-{tid}")

        chosen = {"category": category, "priority": priority, "team": team}
        if approve:
            _decide(p, "approve", chosen, comment)
        elif edit:
            _decide(p, "edit", chosen, comment)
        elif reject:
            _decide(p, "reject", chosen, comment)
