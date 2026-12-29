"""Overview dashboard page."""

from __future__ import annotations

import streamlit as st

from database.db import Database
from modules.data_validation import validate_sheet_dataframes
from modules.excel_upload import (
    SHEET_AVAILABILITY,
    SHEET_LECTURERS,
    SHEET_PREFERENCES,
    SHEET_REQUIREMENTS,
    SHEET_ROOMS,
    SHEET_SUBJECTS,
    )
from modules.configuration import build_sample_data_sheets, generate_sample_excel_file
import pandas as pd


def render(db: Database) -> None:
    st.markdown('<span class="step-badge">OVERVIEW</span>', unsafe_allow_html=True)
    st.title("Smart Academic Scheduler")
    st.write(
        "Automated two-stage academic scheduling pipeline: **Stage 1** allocates subjects "
        "to lecturers (main + co-faculty), and **Stage 2** separately generates a conflict-free "
        "weekly timetable using Google OR-Tools CP-SAT."
    )

    counts = db.get_counts()
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Departments", counts["departments"])
    c2.metric("Divisions", counts["divisions"])
    c3.metric("Lecturers", counts["lecturers"])
    c4.metric("Subjects", counts["subjects"])
    c5.metric("Rooms & Labs", counts["rooms"])

    c6, c7, c8, c9 = st.columns(4)
    c6.metric("Division Reqs", counts["division_subject_requirements"])
    c7.metric("Stage 1 Allocations", counts["allocations"])
    c8.metric("Stage 2 Sessions", counts["timetable_entries"])
    latest_alloc = db.get_latest_allocation_run()
    latest_tt = db.get_latest_timetable_run()
    c9.metric("Last Solver Status", latest_tt["status"] if latest_tt else (latest_alloc["status"] if latest_alloc else "Not Run"))

    st.divider()
    st.subheader("7-Step Workflow Status")
    steps = [
        ("Step 1 – College Configuration", counts["divisions"] > 0 and counts["departments"] > 0),
        ("Step 2 – Upload Excel Files", counts["lecturers"] > 0 and counts["subjects"] > 0 and counts["division_subject_requirements"] > 0),
        ("Step 3 – Subject Allocation (Stage 1)", counts["allocations"] > 0),
        ("Step 4 – Workload Calculation", counts["allocations"] > 0),
        ("Step 5 – Timetable Generation (Stage 2)", counts["timetable_entries"] > 0),
        ("Step 6 – Conflict Detection", counts["timetable_entries"] > 0),
        ("Step 7 – Reports (Excel & PDF)", counts["timetable_entries"] > 0),
    ]
    for label, done in steps:
        st.write(f"{'✅' if done else '⬜'} {label}")

    st.divider()
    st.subheader("Quick Demo Setup")
    st.caption(
        "Load the built-in realistic dataset (BCA FY/SY/TY × Divisions A–F + MCA FY × Divisions A–B, "
        "20 lecturers, 28 odd-semester subjects, 12 classrooms, 6 computer labs)."
    )
    if st.button("Load Sample College Dataset into Database", type="primary"):
        db.seed_default_college_structure()
        sheets = build_sample_data_sheets()
        generate_sample_excel_file()
        dfs = {k: pd.DataFrame(v) for k, v in sheets.items()}
        parsed, errors = validate_sheet_dataframes(
            dfs,
            existing_divisions=db.list_divisions(),
            existing_department_codes={d.code for d in db.list_departments()},
        )
        if errors:
            st.error(f"Sample validation failed with {len(errors)} error(s).")
            st.dataframe([e.model_dump() for e in errors], use_container_width=True)
        else:
            db.replace_lecturers(parsed[SHEET_LECTURERS])
            db.replace_subjects(parsed[SHEET_SUBJECTS])
            db.replace_rooms(parsed[SHEET_ROOMS])
            db.replace_preferences(parsed[SHEET_PREFERENCES])
            db.replace_availability(parsed[SHEET_AVAILABILITY])
            db.replace_requirements(parsed[SHEET_REQUIREMENTS])
            st.success("Loaded sample college data! Proceed to Step 3 (Subject Allocation).")
            st.rerun()

    if latest_alloc:
        with st.expander("Latest Stage 1 Allocation Run"):
            st.json(latest_alloc)
    if latest_tt:
        with st.expander("Latest Stage 2 Timetable Run"):
            st.json(latest_tt)
