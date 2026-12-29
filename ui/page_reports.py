"""Step 7: Reports & Excel/PDF Exports page."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from modules.conflict_detection import detect_conflicts
from database.db import Database
from modules.reports import (
    build_allocation_rows,
    build_conflict_rows,
    build_room_utilization_rows,
    build_workload_rows,
    export_master_excel_bytes,
    export_single_table_excel_bytes,
    export_table_pdf_bytes,
    export_timetable_excel_bytes,
    export_timetable_pdf_bytes,
)
from modules.workload_calculation import calculate_workload


def render(db: Database) -> None:
    st.markdown('<span class="step-badge">STEP 7 OF 7</span>', unsafe_allow_html=True)
    st.title("Reports & Downloads (Excel & PDF)")
    st.write("Preview and export all 6 required college reports as styled **Excel (.xlsx)** and **PDF (.pdf)** files.")

    cfg = db.get_config()
    breaks = db.list_breaks()
    entries = db.list_timetable_entries()
    allocs = db.list_allocations()
    lecturers = db.list_lecturers()
    subjects = db.list_subjects()
    rooms = db.list_rooms()
    reqs = db.list_requirements()
    avail = db.list_availability()

    if not allocs or not entries:
        st.warning("Complete Steps 3 and 5 before generating full reports.")
        return

    workloads = calculate_workload(lecturers, allocs, cfg)
    conflicts = detect_conflicts(entries, allocs, reqs, lecturers, subjects, rooms, avail, cfg, breaks)

    div_codes = sorted({e.division_code for e in entries})
    fac_codes = sorted([l.code for l in lecturers])

    master_bytes = export_master_excel_bytes(cfg, breaks, entries, allocs, workloads, rooms, subjects, lecturers, conflicts)
    st.download_button(
        "📊 Download Complete Master Excel Report (All 6 Sheets)",
        data=master_bytes,
        file_name="Smart_Academic_Scheduler_Master_Report.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
        use_container_width=True,
    )

    st.divider()
    tabs = st.tabs([
        "1. Division Timetable",
        "2. Faculty Timetable",
        "3. Subject Allocation",
        "4. Faculty Workload",
        "5. Room Utilization",
        "6. Conflict Report",
    ])

    with tabs[0]:
        st.write(f"Exports timetables for all **{len(div_codes)} divisions**.")
        c1, c2 = st.columns(2)
        c1.download_button(
            "Download Division Timetables (Excel)",
            data=export_timetable_excel_bytes("Division Timetable", "division", div_codes, entries, cfg, breaks, subjects, lecturers),
            file_name="Division_Timetables.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        c2.download_button(
            "Download Division Timetables (PDF)",
            data=export_timetable_pdf_bytes("Division Timetable", "division", div_codes, entries, cfg, breaks, subjects, lecturers),
            file_name="Division_Timetables.pdf",
            mime="application/pdf",
        )

    with tabs[1]:
        st.write(f"Exports timetables for all **{len(fac_codes)} lecturers**.")
        c1, c2 = st.columns(2)
        c1.download_button(
            "Download Faculty Timetables (Excel)",
            data=export_timetable_excel_bytes("Faculty Timetable", "faculty", fac_codes, entries, cfg, breaks, subjects, lecturers),
            file_name="Faculty_Timetables.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        c2.download_button(
            "Download Faculty Timetables (PDF)",
            data=export_timetable_pdf_bytes("Faculty Timetable", "faculty", fac_codes, entries, cfg, breaks, subjects, lecturers),
            file_name="Faculty_Timetables.pdf",
            mime="application/pdf",
        )

    with tabs[2]:
        rows = build_allocation_rows(allocs, subjects, lecturers)
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        c1, c2 = st.columns(2)
        c1.download_button(
            "Download Subject Allocation (Excel)",
            data=export_single_table_excel_bytes("Subject Allocation Report", rows),
            file_name="Subject_Allocation_Report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        c2.download_button(
            "Download Subject Allocation (PDF)",
            data=export_table_pdf_bytes(f"{cfg.college_name} — Subject Allocation Report", f"Session {cfg.academic_session}", rows),
            file_name="Subject_Allocation_Report.pdf",
            mime="application/pdf",
        )

    with tabs[3]:
        rows = build_workload_rows(workloads)
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        c1, c2 = st.columns(2)
        c1.download_button(
            "Download Faculty Workload (Excel)",
            data=export_single_table_excel_bytes("Faculty Workload Report", rows, status_col_name="Status"),
            file_name="Faculty_Workload_Report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        c2.download_button(
            "Download Faculty Workload (PDF)",
            data=export_table_pdf_bytes(f"{cfg.college_name} — Faculty Workload Report", f"Limits: {cfg.default_min_workload_hours}-{cfg.default_max_workload_hours} hrs/week", rows),
            file_name="Faculty_Workload_Report.pdf",
            mime="application/pdf",
        )

    with tabs[4]:
        rows = build_room_utilization_rows(rooms, entries, cfg, breaks)
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        c1, c2 = st.columns(2)
        c1.download_button(
            "Download Room Utilization (Excel)",
            data=export_single_table_excel_bytes("Room Utilization Report", rows),
            file_name="Room_Utilization_Report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        c2.download_button(
            "Download Room Utilization (PDF)",
            data=export_table_pdf_bytes(f"{cfg.college_name} — Room Utilization Report", f"{len(rooms)} Rooms & Labs", rows),
            file_name="Room_Utilization_Report.pdf",
            mime="application/pdf",
        )

    with tabs[5]:
        rows = build_conflict_rows(conflicts)
        if rows:
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        else:
            st.success("0 conflicts detected!")
        pdf_rows = rows or [{"Status": "OK", "Summary": "0 conflicts detected. Timetable is conflict-free."}]
        c1, c2 = st.columns(2)
        c1.download_button(
            "Download Conflict Report (Excel)",
            data=export_single_table_excel_bytes("Conflict Report", rows, status_col_name="Severity"),
            file_name="Conflict_Report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        c2.download_button(
            "Download Conflict Report (PDF)",
            data=export_table_pdf_bytes(f"{cfg.college_name} — Conflict Report", f"Total Conflicts: {len(conflicts)}", pdf_rows),
            file_name="Conflict_Report.pdf",
            mime="application/pdf",
        )
