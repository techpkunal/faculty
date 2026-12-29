"""Step 6: Conflict Detection & Verification page."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from modules.conflict_detection import detect_conflicts
from database.db import Database
from models import ConflictSeverity
from modules.reports import build_conflict_rows


def render(db: Database) -> None:
    st.markdown('<span class="step-badge">STEP 6 OF 7</span>', unsafe_allow_html=True)
    st.title("Conflict Detection & Verification")
    st.write(
        "Independently verifies the generated timetable against all 6 conflict categories: "
        "lecturer double-booking, division double-booking, room double-booking, "
        "break/out-of-hours violations, missing required sessions, and workload violations "
        "(plus room-type mismatch and faculty unavailability)."
    )

    entries = db.list_timetable_entries()
    allocations = db.list_allocations()
    if not entries:
        st.warning("Generate a timetable in Step 5 first.")
        return

    conflicts = detect_conflicts(
        entries=entries,
        allocations=allocations,
        requirements=db.list_requirements(),
        lecturers=db.list_lecturers(),
        subjects=db.list_subjects(),
        rooms=db.list_rooms(),
        availability=db.list_availability(),
        config=db.get_config(),
        breaks=db.list_breaks(),
    )

    critical = sum(1 for c in conflicts if c.severity == ConflictSeverity.CRITICAL)
    warnings = sum(1 for c in conflicts if c.severity == ConflictSeverity.WARNING)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Sessions Audited", len(entries))
    c2.metric("Total Conflicts", len(conflicts))
    c3.metric("Critical", critical)
    c4.metric("Warnings", warnings)

    if not conflicts:
        st.success("✅ **0 conflicts detected!** Every hard constraint, break window, room type, availability rule, required session, and faculty workload limit is satisfied.")
    else:
        st.error(f"Found {len(conflicts)} conflict(s) ({critical} critical, {warnings} warnings).")
        st.dataframe(pd.DataFrame(build_conflict_rows(conflicts)), use_container_width=True, hide_index=True)
