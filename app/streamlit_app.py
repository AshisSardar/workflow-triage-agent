"""Workflow Triage reviewer UI.

python -m uv run streamlit run app/streamlit_app.py
"""

import components as ui
import streamlit as st

from triage.logs import configure_from_settings

configure_from_settings()

st.set_page_config(page_title="Workflow Triage", page_icon=":material/fact_check:", layout="wide")
ui.apply_theme()

page = st.navigation(
    [
        st.Page("submit.py", title="Submit", icon=":material/edit_note:", default=True),
        st.Page("review_queue.py", title="Review queue", icon=":material/rule:"),
        st.Page("audit.py", title="Audit", icon=":material/history:"),
    ]
)
ui.sidebar()
page.run()
