"""Step 3: Subject Allocation page (Stage 1 — strictly separate from Timetable Generation)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from modules.subject_allocation import run_subject_allocation
from database.db import Database
from models import FacultyRole
from modules.reports import build_allocation_rows


def render(db: Database) -> None:
    st.markdown('<span class="step-badge">STEP 3 OF 7 · STAGE 1 ENGINE</span>', unsafe_allow_html=True)
    st.title("Subject Allocation")
    st.write(
        "Assigns every division's subjects to **Main Faculty** and (when required) distinct **Co-Faculty** "
        "based on preference, qualification, expertise, experience, availability capacity, and workload limits. "
        "This process is completely separate from timetable generation."
    )

    lecturers = db.list_lecturers()
    subjects = db.list_subjects()
    requirements = db.list_requirements()
    if not lecturers or not subjects or not requirements:
        st.warning("Please upload and save Lecturers, Subjects, and Division Requirements in Step 2 (or load sample data from the Dashboard).")
        return

    c1, c2, c3 = st.columns(3)
    respect_locks = c1.checkbox("Preserve manually locked rows", value=True)
    enforce_min = c2.checkbox("Enforce strict workload bounds", value=True)
    time_limit = c3.number_input("Solver Time Limit (sec)", 5, 120, 20)

    if st.button("⚙️ Run Stage 1: Subject Allocation Engine", type="primary"):
        with st.spinner("Optimizing subject-to-lecturer allocation with OR-Tools CP-SAT..."):
            existing = db.list_allocations() if respect_locks else []
            result = run_subject_allocation(
                lecturers=lecturers,
                subjects=subjects,
                requirements=requirements,
                preferences=db.list_preferences(),
                availability=db.list_availability(),
                config=db.get_config(),
                breaks=db.list_breaks(),
                locked_allocations=existing,
                enforce_min_workload=enforce_min,
                time_limit_sec=float(time_limit),
            )
            if result.allocations:
                db.save_allocation_result(result)
                st.success(f"Allocation complete! Status: **{result.status}** · Time: {result.solve_time_sec}s · Score: {result.objective_score}")
            else:
                st.error(f"Allocation failed ({result.status}).")
            for m in result.messages:
                st.info(m)

    allocs = db.list_allocations()
    if not allocs:
        st.info("No allocations saved yet. Click **Run Stage 1: Subject Allocation Engine** above.")
        return

    st.divider()
    st.subheader(f"Approved / Current Allocations ({len(allocs)} assignments)")
    rows = build_allocation_rows(allocs, subjects, lecturers)
    df = pd.DataFrame(rows)

    f1, f2, f3 = st.columns(3)
    div_filter = f1.multiselect("Filter by Division", sorted(df["Division"].unique()))
    fac_filter = f2.multiselect("Filter by Assigned Faculty", sorted(df["Assigned Faculty Code"].unique()))
    role_filter = f3.multiselect("Filter by Role", sorted(df["Role"].unique()))
    view = df.copy()
    if div_filter:
        view = view[view["Division"].isin(div_filter)]
    if fac_filter:
        view = view[view["Assigned Faculty Code"].isin(fac_filter)]
    if role_filter:
        view = view[view["Role"].isin(role_filter)]
    st.dataframe(view, use_container_width=True, hide_index=True)

    with st.expander("Manual Override / Lock an Assignment Before Timetable Generation"):
        lec_codes = [l.code for l in lecturers]
        pair_labels = [f"{a.division_code} | {a.subject_code}" for a in allocs]
        selected_label = st.selectbox("Select Division-Subject Pair", pair_labels)
        div_code, sub_code = [x.strip() for x in selected_label.split("|")]
        cur = next(a for a in allocs if a.division_code == div_code and a.subject_code == sub_code)

        c1, c2, c3, c4 = st.columns(4)
        new_main = c1.selectbox("Assigned Faculty", lec_codes, index=lec_codes.index(cur.main_lecturer_code) if cur.main_lecturer_code in lec_codes else 0)
        new_role = c2.selectbox(
            "Role",
            [FacultyRole.MAIN.value, FacultyRole.CO_FACULTY.value],
            index=0 if cur.role == FacultyRole.MAIN else 1,
        )
        co_options = ["None"] + [lc for lc in lec_codes if lc != new_main]
        cur_co_idx = co_options.index(cur.co_lecturer_code) if cur.co_lecturer_code in co_options else 0
        new_co = c3.selectbox("Joint Lab Co-Faculty", co_options, index=cur_co_idx)
        new_lock = c4.checkbox("Lock this assignment", value=cur.is_locked)

        if st.button("Save Manual Override"):
            cur.main_lecturer_code = new_main
            cur.role = FacultyRole(new_role)
            cur.co_lecturer_code = None if new_co == "None" else new_co
            cur.is_locked = new_lock
            db.upsert_allocation(cur)
            st.success(f"Updated {div_code} / {sub_code}. Re-run Stage 2 (Timetable Generation) to reflect changes.")
            st.rerun()
