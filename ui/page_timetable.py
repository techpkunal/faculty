"""Step 5: Timetable Generation page (Stage 2 — strictly separate CP-SAT engine)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database.db import Database
from models import BreakPeriod, CollegeConfig, Lecturer, Subject, TimetableEntry, format_hhmm, parse_hhmm
from modules.conflict_detection import detect_conflicts
from modules.timetable_generator import generate_timetable
from modules.configuration import build_daily_periods


def _render_grid_df(
    entries: list[TimetableEntry],
    mode: str,
    entity_code: str,
    config: CollegeConfig,
    breaks: list[BreakPeriod],
    smap: dict[str, Subject],
) -> pd.DataFrame:
    periods = build_daily_periods(config, breaks)
    rows_meta = []
    for p_idx, (s_min, e_min) in enumerate(periods):
        rows_meta.append({"kind": "P", "idx": p_idx, "start": s_min, "label": f"{format_hhmm(s_min)}–{format_hhmm(e_min)}"})
    for b in breaks:
        rows_meta.append({"kind": "B", "idx": -1, "start": parse_hhmm(b.start_time), "label": f"{b.start_time}–{b.end_time}", "name": b.name})
    rows_meta.sort(key=lambda r: (r["start"], 0 if r["kind"] == "P" else 1))

    lookup: dict[tuple[str, int], TimetableEntry] = {}
    for e in entries:
        ok = (
            (mode == "division" and e.division_code == entity_code)
            or (mode == "faculty" and (e.main_lecturer_code == entity_code or e.co_lecturer_code == entity_code))
            or (mode == "room" and e.room_code == entity_code)
        )
        if not ok:
            continue
        for off in range(e.duration_slots):
            lookup[(e.day, e.period_index + off)] = e

    data = []
    for rm in rows_meta:
        row = {"Time": rm["label"]}
        if rm["kind"] == "B":
            for day in config.working_days:
                row[day] = f"— {rm['name']} —"
        else:
            for day in config.working_days:
                e = lookup.get((day, rm["idx"]))
                if e is None:
                    row[day] = ""
                else:
                    tag = " [LAB]" if e.duration_slots >= 2 else ""
                    role_lbl = "Co-Faculty" if e.role.value == "CO_FACULTY" else "Main"
                    if mode == "division":
                        fac = f"{e.main_lecturer_code} [{role_lbl}]" + (f"+{e.co_lecturer_code}" if e.co_lecturer_code else "")
                        row[day] = f"{e.subject_code}{tag} ({fac} | {e.room_code})"
                    elif mode == "faculty":
                        row[day] = f"{e.subject_code}{tag} [{role_lbl}] ({e.division_code} | {e.room_code})"
                    else:
                        fac = f"{e.main_lecturer_code} [{role_lbl}]" + (f"+{e.co_lecturer_code}" if e.co_lecturer_code else "")
                        row[day] = f"{e.division_code} {e.subject_code}{tag} ({fac})"
        data.append(row)
    return pd.DataFrame(data)


def render(db: Database) -> None:
    st.markdown('<span class="step-badge">STEP 5 OF 7 · STAGE 2 ENGINE</span>', unsafe_allow_html=True)
    st.title("Timetable Generation (OR-Tools CP-SAT)")
    st.write(
        "Generates a conflict-free weekly timetable from the **approved Stage 1 allocations**, "
        "respecting rooms/labs, lecture & lab durations, breaks, lunch, and faculty availability. "
        "Stage 2 never modifies lecturer-to-subject allocations."
    )

    allocs = db.list_allocations()
    if not allocs:
        st.warning("No Stage 1 allocations found. Complete Step 3 (Subject Allocation) first.")
        return

    time_limit = st.number_input("CP-SAT Time Limit (seconds)", 10, 180, 45)
    if st.button("🚀 Run Stage 2: Generate Conflict-Free Timetable", type="primary"):
        latest_alloc = db.get_latest_allocation_run()
        with st.spinner("Solving weekly timetable with Google OR-Tools CP-SAT..."):
            result = generate_timetable(
                allocations=allocs,
                subjects=db.list_subjects(),
                divisions=db.list_divisions(),
                rooms=db.list_rooms(),
                availability=db.list_availability(),
                config=db.get_config(),
                breaks=db.list_breaks(),
                allocation_run_id=latest_alloc["run_id"] if latest_alloc else None,
                time_limit_sec=float(time_limit),
            )
            if result.entries:
                db.save_timetable_result(result)
                st.success(f"Timetable generated! Status: **{result.status}** · Time: {result.solve_time_sec}s · Sessions: {len(result.entries)}")
                for m in result.messages:
                    st.info(m)
                # Never silently ignore conflicts — automatically audit immediately after generation
                live_conflicts = detect_conflicts(
                    entries=result.entries,
                    allocations=allocs,
                    requirements=db.list_requirements(),
                    lecturers=db.list_lecturers(),
                    subjects=db.list_subjects(),
                    rooms=db.list_rooms(),
                    availability=db.list_availability(),
                    config=db.get_config(),
                    breaks=db.list_breaks(),
                )
                if not live_conflicts:
                    st.success("✅ Automatic Conflict Check: **0 conflicts detected**.")
                else:
                    st.warning(
                        f"⚠️ Automatic Conflict Check detected **{len(live_conflicts)} issue(s)**. "
                        "Open **6️⃣ Conflict Detection** for full details."
                    )
            else:
                st.error(f"❌ Timetable generation failed ({result.status}). Reasons:")
                for m in result.messages:
                    st.markdown(f"- {m}")

    entries = db.list_timetable_entries()
    if not entries:
        st.info("No timetable generated yet. Click the button above to solve.")
        return

    st.divider()
    cfg = db.get_config()
    breaks = db.list_breaks()
    smap = {s.code: s for s in db.list_subjects()}

    view_mode = st.radio("View Timetable By", ["Division", "Faculty", "Room / Lab"], horizontal=True)
    if view_mode == "Division":
        codes = sorted({e.division_code for e in entries})
        chosen = st.selectbox("Select Division", codes)
        st.dataframe(_render_grid_df(entries, "division", chosen, cfg, breaks, smap), use_container_width=True, hide_index=True)
    elif view_mode == "Faculty":
        lecs = {l.code: l.name for l in db.list_lecturers()}
        codes = sorted(lecs.keys())
        chosen = st.selectbox("Select Faculty", codes, format_func=lambda c: f"{c} — {lecs[c]}")
        st.dataframe(_render_grid_df(entries, "faculty", chosen, cfg, breaks, smap), use_container_width=True, hide_index=True)
    else:
        codes = sorted({e.room_code for e in entries})
        chosen = st.selectbox("Select Room / Lab", codes)
        st.dataframe(_render_grid_df(entries, "room", chosen, cfg, breaks, smap), use_container_width=True, hide_index=True)
