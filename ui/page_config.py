"""Step 1: College Configuration page (fully dynamic CRUD, zero hardcoding)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database.db import Database
from models import (
    AcademicYear,
    BreakPeriod,
    CollegeConfig,
    Department,
    Division,
    Room,
    RoomType,
    Semester,
    SemesterType,
    VALID_DAYS,
)
from modules.configuration import build_daily_periods
from models import format_hhmm


def render(db: Database) -> None:
    st.markdown('<span class="step-badge">STEP 1 OF 7</span>', unsafe_allow_html=True)
    st.title("College Configuration")
    st.write("Add, edit, or remove departments, academic years, semesters, divisions, timings, breaks, rooms, and workload limits.")

    tab_cfg, tab_struct, tab_breaks, tab_rooms = st.tabs(
        ["Timings & Workload Limits", "Departments / Years / Semesters / Divisions", "Breaks & Lunch", "Rooms & Labs"]
    )

    # ---- Timings & Workload ----
    with tab_cfg:
        cfg = db.get_config()
        with st.form("college_cfg_form"):
            c1, c2, c3 = st.columns(3)
            college_name = c1.text_input("College Name", cfg.college_name)
            academic_session = c2.text_input("Academic Session", cfg.academic_session)
            sem_type = c3.selectbox(
                "Active Semester Cycle",
                [SemesterType.ODD.value, SemesterType.EVEN.value],
                index=0 if cfg.active_semester_type == SemesterType.ODD else 1,
            )

            working_days = st.multiselect("Working Days", VALID_DAYS, default=cfg.working_days)

            c4, c5, c6, c7 = st.columns(4)
            start_time = c4.text_input("College Start Time (HH:MM)", cfg.start_time)
            end_time = c5.text_input("College End Time (HH:MM)", cfg.end_time)
            lec_dur = c6.number_input("Lecture Duration (min)", 30, 120, cfg.lecture_duration_min, step=15)
            lab_dur = c7.number_input("Lab Duration (min)", 60, 240, cfg.lab_duration_min, step=30)

            c8, c9, c10 = st.columns(3)
            min_wl = c8.number_input("Default Min Workload (hrs/wk)", 0.0, 60.0, float(cfg.default_min_workload_hours), step=1.0)
            max_wl = c9.number_input("Default Max Workload (hrs/wk)", 1.0, 60.0, float(cfg.default_max_workload_hours), step=1.0)
            co_ratio = c10.number_input("Co-Faculty Credit Ratio", 0.25, 1.0, float(cfg.co_faculty_credit_ratio), step=0.25)

            c11, c12 = st.columns(2)
            max_day = c11.number_input("Max Lectures/Day per Lecturer", 1, 12, int(cfg.max_lectures_per_day_lecturer))
            max_consec = c12.number_input("Max Consecutive Slots per Lecturer", 1, 8, int(cfg.max_consecutive_slots_lecturer))

            if st.form_submit_button("Save Timings & Workload Configuration", type="primary"):
                try:
                    new_cfg = CollegeConfig(
                        college_name=college_name,
                        academic_session=academic_session,
                        active_semester_type=SemesterType(sem_type),
                        working_days=working_days,
                        start_time=start_time,
                        end_time=end_time,
                        lecture_duration_min=int(lec_dur),
                        lab_duration_min=int(lab_dur),
                        default_min_workload_hours=float(min_wl),
                        default_max_workload_hours=float(max_wl),
                        co_faculty_credit_ratio=float(co_ratio),
                        max_lectures_per_day_lecturer=int(max_day),
                        max_consecutive_slots_lecturer=int(max_consec),
                    )
                    db.save_config(new_cfg)
                    st.success("Configuration saved!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Invalid configuration: {exc}")

        # Show preview of generated daily periods
        periods = build_daily_periods(db.get_config(), db.list_breaks())
        if periods:
            st.caption(
                "**Daily Teaching Periods Preview:** "
                + " | ".join(f"P{i+1}: {format_hhmm(s)}–{format_hhmm(e)}" for i, (s, e) in enumerate(periods))
            )

    # ---- Academic Structure CRUD ----
    with tab_struct:
        st.subheader("Departments")
        depts = db.list_departments()
        if depts:
            st.dataframe(pd.DataFrame([d.model_dump() for d in depts]), use_container_width=True, hide_index=True)
        with st.expander("Add / Edit / Delete Department"):
            c1, c2 = st.columns(2)
            with c1.form("add_dept"):
                dc = st.text_input("Department Code", placeholder="e.g. BCA")
                dn = st.text_input("Department Name", placeholder="e.g. Bachelor of Computer Applications")
                if st.form_submit_button("Save Department"):
                    try:
                        db.upsert_department(Department(code=dc.strip().upper(), name=dn.strip()))
                        st.success("Department saved.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
            with c2:
                if depts:
                    del_d = st.selectbox("Delete Department", [d.code for d in depts], key="del_dept_sel")
                    if st.button("Remove Department"):
                        db.delete_department(del_d)
                        st.warning(f"Removed department {del_d}.")
                        st.rerun()

        st.subheader("Academic Years")
        years = db.list_academic_years()
        if years:
            st.dataframe(pd.DataFrame([y.model_dump() for y in years]), use_container_width=True, hide_index=True)
        with st.expander("Add / Edit / Delete Academic Year"):
            dept_codes = [d.code for d in depts]
            c1, c2 = st.columns(2)
            with c1.form("add_year"):
                yd = st.selectbox("Department", dept_codes) if dept_codes else st.text_input("Department")
                yc = st.text_input("Year Code", placeholder="e.g. MCA-SY")
                yn = st.text_input("Year Name", placeholder="e.g. Second Year")
                ynum = st.number_input("Year Number", 1, 6, 1)
                if st.form_submit_button("Save Academic Year"):
                    try:
                        db.upsert_academic_year(AcademicYear(code=yc.strip().upper(), department_code=yd, name=yn.strip(), year_number=int(ynum)))
                        st.success("Academic year saved.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
            with c2:
                if years:
                    del_y = st.selectbox("Delete Year", [y.code for y in years], key="del_yr_sel")
                    if st.button("Remove Academic Year"):
                        db.delete_academic_year(del_y)
                        st.warning(f"Removed {del_y}.")
                        st.rerun()

        st.subheader("Semesters (Odd / Even)")
        sems = db.list_semesters()
        if sems:
            st.dataframe(pd.DataFrame([s.model_dump() for s in sems]), use_container_width=True, hide_index=True)
        with st.expander("Add / Edit / Delete Semester"):
            yr_codes = [y.code for y in years]
            c1, c2 = st.columns(2)
            with c1.form("add_sem"):
                sy = st.selectbox("Year Code", yr_codes) if yr_codes else st.text_input("Year Code")
                sc = st.text_input("Semester Code", placeholder="e.g. MCA-SY-S3")
                sn = st.text_input("Semester Name", placeholder="e.g. Semester 3")
                snum = st.number_input("Semester Number", 1, 12, 1)
                styp = st.selectbox("Type", ["ODD", "EVEN"])
                sact = st.checkbox("Active", True)
                if st.form_submit_button("Save Semester"):
                    try:
                        db.upsert_semester(Semester(code=sc.strip().upper(), year_code=sy, name=sn.strip(), semester_number=int(snum), semester_type=SemesterType(styp), is_active=sact))
                        st.success("Semester saved.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
            with c2:
                if sems:
                    del_s = st.selectbox("Delete Semester", [s.code for s in sems], key="del_sem_sel")
                    if st.button("Remove Semester"):
                        db.delete_semester(del_s)
                        st.warning(f"Removed {del_s}.")
                        st.rerun()

        st.subheader("Divisions")
        divs = db.list_divisions()
        if divs:
            st.dataframe(pd.DataFrame([d.model_dump() for d in divs]), use_container_width=True, hide_index=True)
        with st.expander("Add / Edit / Delete Division"):
            c1, c2 = st.columns(2)
            with c1.form("add_div"):
                dy_sel = st.selectbox("Academic Year", [y.code for y in years]) if years else None
                d_name = st.text_input("Division Name", placeholder="e.g. A or G")
                d_cap = st.number_input("Student Count", 1, 300, 60)
                if st.form_submit_button("Save Division") and dy_sel:
                    yr_obj = next(y for y in years if y.code == dy_sel)
                    d_code = f"{dy_sel}-{d_name.strip().upper()}"
                    try:
                        db.upsert_division(Division(code=d_code, department_code=yr_obj.department_code, year_code=dy_sel, name=d_name.strip().upper(), student_count=int(d_cap)))
                        st.success(f"Division {d_code} saved.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
            with c2:
                if divs:
                    del_dv = st.selectbox("Delete Division", [d.code for d in divs], key="del_div_sel")
                    if st.button("Remove Division"):
                        db.delete_division(del_dv)
                        st.warning(f"Removed {del_dv}.")
                        st.rerun()

    # ---- Breaks & Lunch ----
    with tab_breaks:
        breaks = db.list_breaks()
        if breaks:
            st.dataframe(pd.DataFrame([b.model_dump() for b in breaks]), use_container_width=True, hide_index=True)
        c1, c2 = st.columns(2)
        with c1.form("add_break"):
            bn = st.text_input("Break Name", placeholder="e.g. Lunch Break")
            bs = st.text_input("Start Time (HH:MM)", placeholder="12:45")
            be = st.text_input("End Time (HH:MM)", placeholder="13:30")
            if st.form_submit_button("Save Break"):
                try:
                    db.upsert_break(BreakPeriod(name=bn.strip(), start_time=bs.strip(), end_time=be.strip()))
                    st.success("Break saved.")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        with c2:
            if breaks:
                del_b = st.selectbox("Delete Break", [b.name for b in breaks])
                if st.button("Remove Break"):
                    db.delete_break(del_b)
                    st.rerun()

    # ---- Rooms & Labs ----
    with tab_rooms:
        rooms = db.list_rooms()
        if rooms:
            st.dataframe(pd.DataFrame([r.model_dump() for r in rooms]), use_container_width=True, hide_index=True)
        c1, c2 = st.columns(2)
        with c1.form("add_room"):
            rc = st.text_input("Room Code", placeholder="e.g. LAB-5")
            rn = st.text_input("Room Name", placeholder="e.g. Computer Lab 5")
            rt = st.selectbox("Room Type", [RoomType.CLASSROOM.value, RoomType.COMPUTER_LAB.value])
            rcap = st.number_input("Capacity", 1, 500, 65)
            rdept = st.text_input("Department Code (blank = Shared)", "")
            ravail = st.checkbox("Available", True)
            if st.form_submit_button("Save Room"):
                try:
                    db.upsert_room(
                        Room(
                            code=rc.strip().upper(),
                            name=rn.strip(),
                            room_type=RoomType(rt),
                            capacity=int(rcap),
                            department_code=rdept.strip().upper() or None,
                            is_available=ravail,
                        )
                    )
                    st.success("Room saved.")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        with c2:
            if rooms:
                del_rm = st.selectbox("Delete Room", [r.code for r in rooms])
                if st.button("Remove Room"):
                    db.delete_room(del_rm)
                    st.rerun()
