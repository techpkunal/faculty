"""Step 4: Faculty Workload Calculation page."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database.db import Database
from modules.reports import build_workload_rows
from modules.workload_calculation import calculate_workload


def render(db: Database) -> None:
    st.markdown('<span class="step-badge">STEP 4 OF 7</span>', unsafe_allow_html=True)
    st.title("Faculty Workload Calculation")
    cfg = db.get_config()
    st.write(
        f"Calculates weekly teaching hours across all assigned subjects and divisions. "
        f"Default limits: **{cfg.default_min_workload_hours}h min – {cfg.default_max_workload_hours}h max/week** "
        f"(co-faculty credit ratio: **{cfg.co_faculty_credit_ratio}**)."
    )

    lecturers = db.list_lecturers()
    allocations = db.list_allocations()
    if not lecturers or not allocations:
        st.warning("Complete Step 3 (Subject Allocation) first to calculate faculty workload.")
        return

    workloads = calculate_workload(lecturers, allocations, cfg)
    within = sum(1 for w in workloads if w.status == "WITHIN_LIMIT")
    under = sum(1 for w in workloads if w.status == "UNDERLOAD")
    over = sum(1 for w in workloads if w.status == "OVERLOAD")
    avg_h = sum(w.total_hours for w in workloads) / len(workloads)

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Lecturers", len(workloads))
    c2.metric("Average Load (h/wk)", f"{avg_h:.1f}")
    c3.metric("Within Limit", within)
    c4.metric("Underload", under)
    c5.metric("Overload", over)

    df = pd.DataFrame(build_workload_rows(workloads))
    st.subheader("Weekly Hours per Lecturer")
    chart_df = df.set_index("Lecturer Code")[["Main Hours", "Co-Faculty Hours"]]
    st.bar_chart(chart_df)

    st.subheader("Detailed Workload Breakdown")
    st.dataframe(df, use_container_width=True, hide_index=True)
