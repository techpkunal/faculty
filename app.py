"""Smart Academic Scheduler — Unified single-operator Streamlit application.

No login, registration, roles, or authentication — designed for one college operator
running locally on a desktop computer.
"""

from __future__ import annotations

import streamlit as st

from database.db import Database
from ui import (
    page_allocation,
    page_config,
    page_conflicts,
    page_dashboard,
    page_reports,
    page_timetable,
    page_upload,
    page_workload,
)

st.set_page_config(
    page_title="Smart Academic Scheduler",
    page_icon="📅",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Subtle clean desktop-friendly styling
st.markdown(
    """
    <style>
        .block-container { padding-top: 1.4rem; padding-bottom: 2rem; }
        div[data-testid="stMetric"] {
            background-color: #f8fafc;
            border: 1px solid #e2e8f0;
            border-radius: 8px;
            padding: 10px 14px;
        }
        .step-badge {
            display: inline-block;
            background: #1f4e78;
            color: white;
            padding: 2px 10px;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 600;
            margin-bottom: 0.35rem;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def get_db() -> Database:
    db = Database()
    db.seed_default_college_structure()
    return db


def main() -> None:
    db = get_db()
    cfg = db.get_config()

    st.sidebar.title("📅 Smart Academic Scheduler")
    st.sidebar.caption(f"{cfg.college_name} · {cfg.academic_session} ({cfg.active_semester_type.value})")
    st.sidebar.divider()

    pages = {
        "🏠 Overview Dashboard": page_dashboard.render,
        "1️⃣ College Configuration": page_config.render,
        "2️⃣ Upload Excel Files": page_upload.render,
        "3️⃣ Subject Allocation": page_allocation.render,
        "4️⃣ Workload Calculation": page_workload.render,
        "5️⃣ Timetable Generation": page_timetable.render,
        "6️⃣ Conflict Detection": page_conflicts.render,
        "7️⃣ Reports & Exports": page_reports.render,
    }

    choice = st.sidebar.radio("Workflow Navigation", list(pages.keys()))

    st.sidebar.divider()
    counts = db.get_counts()
    st.sidebar.caption(
        f"**Status Snapshot**\n"
        f"- Depts: {counts['departments']} · Divisions: {counts['divisions']}\n"
        f"- Lecturers: {counts['lecturers']} · Subjects: {counts['subjects']}\n"
        f"- Rooms/Labs: {counts['rooms']}\n"
        f"- Allocations: {counts['allocations']}\n"
        f"- Timetable Sessions: {counts['timetable_entries']}"
    )

    pages[choice](db)


if __name__ == "__main__":
    main()
