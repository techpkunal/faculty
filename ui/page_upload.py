"""Step 2: Excel upload, Pydantic validation, error reporting, and DB persistence."""

from __future__ import annotations

from io import BytesIO

import pandas as pd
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
    TEMPLATE_COLUMNS,
    build_template_workbook_bytes,
    read_excel_sheets,
    )
from modules.configuration import build_sample_data_sheets
from modules.excel_upload import write_sheets_to_excel
import tempfile
from pathlib import Path


def render(db: Database) -> None:
    st.markdown('<span class="step-badge">STEP 2 OF 7</span>', unsafe_allow_html=True)
    st.title("Upload Excel Files & Validate Data")
    st.write(
        "Upload a multi-sheet Excel workbook (or individual Excel files per entity). "
        "Every row is validated with Pydantic and cross-sheet referential checks **before** anything is saved."
    )

    c1, c2 = st.columns(2)
    c1.download_button(
        "📥 Download Blank Excel Template",
        data=build_template_workbook_bytes(),
        file_name="Smart_Academic_Scheduler_Template.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
    )
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    write_sheets_to_excel(build_sample_data_sheets(), tmp_path)
    sample_bytes = tmp_path.read_bytes()
    tmp_path.unlink(missing_ok=True)
    c2.download_button(
        "📥 Download Sample Populated Excel Workbook",
        data=sample_bytes,
        file_name="sample_college_data.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
    )

    st.divider()
    mode = st.radio(
        "Upload Mode",
        ["Single Multi-Sheet Workbook (.xlsx)", "Individual Sheet Excel Files (.xlsx)"],
        horizontal=True,
    )

    uploaded_sheets: dict[str, pd.DataFrame] = {}

    if mode.startswith("Single"):
        file = st.file_uploader("Upload master Excel workbook", type=["xlsx"])
        if file is not None:
            try:
                uploaded_sheets = read_excel_sheets(BytesIO(file.getvalue()))
                if not uploaded_sheets:
                    st.error(f"No recognized sheets found. Expected sheet names: {list(TEMPLATE_COLUMNS.keys())}")
                else:
                    st.info(f"Detected sheets: {', '.join(uploaded_sheets.keys())}")
            except Exception as exc:
                st.error(f"Failed to read Excel file: {exc}")
    else:
        cols = st.columns(2)
        for idx, sheet_name in enumerate(TEMPLATE_COLUMNS.keys()):
            uf = cols[idx % 2].file_uploader(f"{sheet_name}.xlsx", type=["xlsx"], key=f"uf_{sheet_name}")
            if uf is not None:
                try:
                    uploaded_sheets[sheet_name] = pd.read_excel(BytesIO(uf.getvalue()), engine="openpyxl")
                except Exception as exc:
                    st.error(f"Error reading {sheet_name}: {exc}")

    if uploaded_sheets:
        parsed, errors = validate_sheet_dataframes(
            uploaded_sheets,
            existing_divisions=db.list_divisions(),
            existing_department_codes={d.code for d in db.list_departments()},
            existing_lecturer_codes={l.code for l in db.list_lecturers()},
            existing_subject_codes={s.code for s in db.list_subjects()},
        )

        if errors:
            st.error(f"❌ Validation failed with {len(errors)} error(s). Nothing was saved to the database.")
            st.dataframe(pd.DataFrame([e.model_dump() for e in errors]), use_container_width=True, hide_index=True)
        else:
            st.success("✅ All uploaded sheets passed strict validation with 0 errors!")
            for sname, df in uploaded_sheets.items():
                with st.expander(f"Preview: {sname} ({len(df)} rows)"):
                    st.dataframe(df, use_container_width=True, hide_index=True)

            if st.button("💾 Save Validated Data to SQLite Database", type="primary"):
                if parsed[SHEET_LECTURERS]:
                    db.replace_lecturers(parsed[SHEET_LECTURERS])
                if parsed[SHEET_SUBJECTS]:
                    db.replace_subjects(parsed[SHEET_SUBJECTS])
                if parsed[SHEET_ROOMS]:
                    db.replace_rooms(parsed[SHEET_ROOMS])
                if parsed[SHEET_PREFERENCES]:
                    db.replace_preferences(parsed[SHEET_PREFERENCES])
                if parsed[SHEET_AVAILABILITY]:
                    db.replace_availability(parsed[SHEET_AVAILABILITY])
                if parsed[SHEET_REQUIREMENTS]:
                    db.replace_requirements(parsed[SHEET_REQUIREMENTS])
                st.success("Validated data saved to SQLite! Proceed to Step 3 (Subject Allocation).")
                st.rerun()

    st.divider()
    st.subheader("Currently Saved Database Tables")
    counts = db.get_counts()
    t1, t2, t3, t4, t5, t6 = st.tabs([
        f"Lecturers ({counts['lecturers']})",
        f"Subjects ({counts['subjects']})",
        f"Preferences ({counts['faculty_preferences']})",
        f"Availability ({counts['faculty_availability']})",
        f"Rooms ({counts['rooms']})",
        f"Requirements ({counts['division_subject_requirements']})",
    ])
    with t1:
        data = db.list_lecturers()
        st.dataframe(pd.DataFrame([x.model_dump() for x in data]) if data else pd.DataFrame(), use_container_width=True, hide_index=True)
    with t2:
        data = db.list_subjects()
        st.dataframe(pd.DataFrame([x.model_dump() for x in data]) if data else pd.DataFrame(), use_container_width=True, hide_index=True)
    with t3:
        data = db.list_preferences()
        st.dataframe(pd.DataFrame([x.model_dump() for x in data]) if data else pd.DataFrame(), use_container_width=True, hide_index=True)
    with t4:
        data = db.list_availability()
        st.dataframe(pd.DataFrame([x.model_dump() for x in data]) if data else pd.DataFrame(), use_container_width=True, hide_index=True)
    with t5:
        data = db.list_rooms()
        st.dataframe(pd.DataFrame([x.model_dump() for x in data]) if data else pd.DataFrame(), use_container_width=True, hide_index=True)
    with t6:
        data = db.list_requirements()
        st.dataframe(pd.DataFrame([x.model_dump() for x in data]) if data else pd.DataFrame(), use_container_width=True, hide_index=True)
