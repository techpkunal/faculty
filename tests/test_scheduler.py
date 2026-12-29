"""Tests for Smart Academic Scheduler backend engines and validation."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from modules.subject_allocation import run_subject_allocation
from modules.conflict_detection import detect_conflicts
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
from models import (
    BreakPeriod,
    CollegeConfig,
    ConflictSeverity,
    ConflictType,
    Division,
    DivisionSubjectRequirement,
    FacultyPreference,
    FacultyRole,
    Lecturer,
    Room,
    RoomType,
    SemesterType,
    Subject,
    SubjectAllocation,
    SubjectType,
    TimetableEntry,
)
from modules.reports import export_master_excel_bytes, export_timetable_pdf_bytes
from modules.configuration import build_sample_data_sheets
from modules.timetable_generator import generate_timetable
from modules.workload_calculation import calculate_workload


def _load_sample_into_temp_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "test.db")
    db.seed_default_college_structure()
    sheets = build_sample_data_sheets()
    dfs = {k: pd.DataFrame(v) for k, v in sheets.items()}
    parsed, errors = validate_sheet_dataframes(
        dfs,
        existing_divisions=db.list_divisions(),
        existing_department_codes={d.code for d in db.list_departments()},
    )
    assert not errors, f"Unexpected sample validation errors: {errors}"
    db.replace_lecturers(parsed[SHEET_LECTURERS])
    db.replace_subjects(parsed[SHEET_SUBJECTS])
    db.replace_rooms(parsed[SHEET_ROOMS])
    db.replace_preferences(parsed[SHEET_PREFERENCES])
    db.replace_availability(parsed[SHEET_AVAILABILITY])
    db.replace_requirements(parsed[SHEET_REQUIREMENTS])
    return db


def test_excel_validation_catches_errors(tmp_path: Path) -> None:
    db = Database(tmp_path / "val.db")
    db.seed_default_college_structure()
    bad_lecturers = pd.DataFrame([
        {
            "code": "L01", "name": "Bad MinMax", "department_code": "BCA",
            "qualification": "MCA", "experience_years": 2, "expertise_tags": "Python",
            "min_workload_hours": 25, "max_workload_hours": 16, "email": "",
        },
        {
            "code": "L02", "name": "Bad Dept", "department_code": "UNKNOWN",
            "qualification": "MCA", "experience_years": 2, "expertise_tags": "Python",
            "min_workload_hours": 16, "max_workload_hours": 24, "email": "",
        },
    ])
    _, errors = validate_sheet_dataframes(
        {SHEET_LECTURERS: bad_lecturers},
        existing_department_codes={d.code for d in db.list_departments()},
    )
    assert len(errors) >= 2


def test_decoupled_pipeline_produces_zero_conflicts(tmp_path: Path) -> None:
    db = _load_sample_into_temp_db(tmp_path)
    cfg = db.get_config()
    breaks = db.list_breaks()

    # Stage 1: Allocation only
    alloc_res = run_subject_allocation(
        lecturers=db.list_lecturers(),
        subjects=db.list_subjects(),
        requirements=db.list_requirements(),
        preferences=db.list_preferences(),
        availability=db.list_availability(),
        config=cfg,
        breaks=breaks,
    )
    assert alloc_res.status in {"OPTIMAL", "FEASIBLE"}
    assert len(alloc_res.allocations) == len(db.list_requirements())
    for a in alloc_res.allocations:
        if a.requires_co_faculty:
            assert a.co_lecturer_code is not None
            assert a.co_lecturer_code != a.main_lecturer_code

    db.save_allocation_result(alloc_res)

    # Workload verification
    workloads = calculate_workload(db.list_lecturers(), db.list_allocations(), cfg)
    assert all(w.status == "WITHIN_LIMIT" for w in workloads), [w for w in workloads if w.status != "WITHIN_LIMIT"]

    # Stage 2: Timetable generation consumes saved allocations without changing them
    saved_alloc_map = {(a.division_code, a.subject_code): (a.main_lecturer_code, a.co_lecturer_code) for a in db.list_allocations()}
    tt_res = generate_timetable(
        allocations=db.list_allocations(),
        subjects=db.list_subjects(),
        divisions=db.list_divisions(),
        rooms=db.list_rooms(),
        availability=db.list_availability(),
        config=cfg,
        breaks=breaks,
        allocation_run_id=alloc_res.run_id,
    )
    assert tt_res.status in {"OPTIMAL", "FEASIBLE"}
    db.save_timetable_result(tt_res)

    # Ensure Stage 2 respected every Stage 1 lecturer assignment
    for e in tt_res.entries:
        assert saved_alloc_map[(e.division_code, e.subject_code)] == (e.main_lecturer_code, e.co_lecturer_code)

    # Step 6: Conflict detector finds 0 conflicts
    conflicts = detect_conflicts(
        entries=db.list_timetable_entries(),
        allocations=db.list_allocations(),
        requirements=db.list_requirements(),
        lecturers=db.list_lecturers(),
        subjects=db.list_subjects(),
        rooms=db.list_rooms(),
        availability=db.list_availability(),
        config=cfg,
        breaks=breaks,
    )
    assert conflicts == [], f"Expected 0 conflicts, got: {conflicts}"

    # Step 7: Excel & PDF bytes generated cleanly
    xlsx_bytes = export_master_excel_bytes(
        cfg, breaks, tt_res.entries, alloc_res.allocations, workloads,
        db.list_rooms(), db.list_subjects(), db.list_lecturers(), conflicts,
    )
    assert xlsx_bytes[:2] == b"PK"
    pdf_bytes = export_timetable_pdf_bytes(
        "Division Timetable", "division", ["BCA-FY-A"], tt_res.entries,
        cfg, breaks, db.list_subjects(), db.list_lecturers(),
    )
    assert pdf_bytes[:4] == b"%PDF"


def test_locked_allocation_is_respected(tmp_path: Path) -> None:
    db = _load_sample_into_temp_db(tmp_path)
    lock = SubjectAllocation(
        division_code="BCA-FY-A",
        subject_code="BCA101",
        main_lecturer_code="L02",
        weekly_hours=3,
        session_duration_slots=1,
        is_locked=True,
    )
    res = run_subject_allocation(
        lecturers=db.list_lecturers(),
        subjects=db.list_subjects(),
        requirements=db.list_requirements(),
        preferences=db.list_preferences(),
        availability=db.list_availability(),
        config=db.get_config(),
        breaks=db.list_breaks(),
        locked_allocations=[lock],
    )
    match = next(a for a in res.allocations if a.division_code == "BCA-FY-A" and a.subject_code == "BCA101")
    assert match.main_lecturer_code == "L02"
    assert match.is_locked is True


def test_conflict_detector_flags_injected_conflicts(tmp_path: Path) -> None:
    db = _load_sample_into_temp_db(tmp_path)
    cfg = db.get_config()
    breaks = db.list_breaks()
    # Inject double-booked lecturer, division, room, and break overlap
    bad_entries = [
        TimetableEntry(
            division_code="BCA-FY-A", subject_code="BCA101", main_lecturer_code="L01",
            room_code="CR-101", day="Mon", day_index=0, period_index=0,
            start_time="08:30", end_time="09:30", duration_slots=1,
        ),
        TimetableEntry(
            division_code="BCA-FY-A", subject_code="BCA102", main_lecturer_code="L01",
            room_code="CR-101", day="Mon", day_index=0, period_index=0,
            start_time="08:30", end_time="09:30", duration_slots=1,
        ),
        TimetableEntry(
            division_code="BCA-FY-B", subject_code="BCA101", main_lecturer_code="L02",
            room_code="CR-102", day="Mon", day_index=0, period_index=2,
            start_time="12:50", end_time="13:50", duration_slots=1,
        ),
    ]
    conflicts = detect_conflicts(
        entries=bad_entries,
        allocations=[],
        requirements=db.list_requirements()[:2],
        lecturers=db.list_lecturers(),
        subjects=db.list_subjects(),
        rooms=db.list_rooms(),
        availability=[],
        config=cfg,
        breaks=breaks,
    )
    types = {c.conflict_type for c in conflicts}
    assert ConflictType.LECTURER_DOUBLE_BOOKED in types
    assert ConflictType.DIVISION_DOUBLE_BOOKED in types
    assert ConflictType.ROOM_DOUBLE_BOOKED in types
    assert ConflictType.OUTSIDE_HOURS_OR_BREAK in types
    assert ConflictType.MISSING_REQUIRED_SESSION in types
    assert ConflictType.WORKLOAD_VIOLATION in types


def test_section5_python_six_divisions_two_faculty() -> None:
    """Reproduce the exact Section 5 scenario dynamically (zero hardcoding):
    BCA First Year (1A..1F), Python Programming, Faculty A & Faculty B.
    """
    cfg = CollegeConfig(
        college_name="Demo College",
        academic_session="2026-27",
        active_semester_type=SemesterType.ODD,
        working_days=["Mon", "Tue", "Wed", "Thu", "Fri"],
        start_time="09:30",
        end_time="15:30",
        lecture_duration_min=60,
        lab_duration_min=120,
        default_min_workload_hours=6.0,
        default_max_workload_hours=18.0,
        co_faculty_credit_ratio=0.5,  # Ensures split Co-Faculty still gets FULL 1.0x credit
    )
    breaks = [BreakPeriod(name="Lunch", start_time="12:30", end_time="13:30")]
    divisions = [
        Division(code=d, department_code="BCA", year_code="BCA-FY", name=d, student_count=60)
        for d in ["1A", "1B", "1C", "1D", "1E", "1F"]
    ]
    lecturers = [
        Lecturer(
            code="FAC-A", name="Faculty A", department_code="BCA",
            qualification="MCA", experience_years=8,
            expertise_tags=["Python Programming"], min_workload_hours=6, max_workload_hours=18,
        ),
        Lecturer(
            code="FAC-B", name="Faculty B", department_code="BCA",
            qualification="MCA", experience_years=6,
            expertise_tags=["Python Programming"], min_workload_hours=6, max_workload_hours=18,
        ),
    ]
    subjects = [
        Subject(
            code="PY101", name="Python Programming", department_code="BCA", year_code="BCA-FY",
            semester_number=1, semester_type=SemesterType.ODD, subject_type=SubjectType.THEORY,
            weekly_hours=3, session_duration_slots=1, required_qualification="MCA",
            expertise_tag="Python Programming", requires_co_faculty=False,
            required_room_type=RoomType.CLASSROOM,
        )
    ]
    preferences = [
        FacultyPreference(lecturer_code="FAC-A", subject_code="PY101", preference_score=5, expertise_level=5),
        FacultyPreference(lecturer_code="FAC-B", subject_code="PY101", preference_score=5, expertise_level=5),
    ]
    requirements = [
        DivisionSubjectRequirement(division_code=d.code, subject_code="PY101", weekly_hours=3, session_duration_slots=1)
        for d in divisions
    ]
    rooms = [
        Room(code="CR-1", name="Room 1", room_type=RoomType.CLASSROOM, capacity=65, department_code="BCA"),
        Room(code="CR-2", name="Room 2", room_type=RoomType.CLASSROOM, capacity=65, department_code="BCA"),
    ]

    # Stage 1: Subject Allocation
    alloc_res = run_subject_allocation(
        lecturers=lecturers,
        subjects=subjects,
        requirements=requirements,
        preferences=preferences,
        availability=[],
        config=cfg,
        breaks=breaks,
    )
    assert alloc_res.status in {"OPTIMAL", "FEASIBLE"}
    assert len(alloc_res.allocations) == 6

    counts = {
        lc: sum(1 for a in alloc_res.allocations if a.main_lecturer_code == lc)
        for lc in ["FAC-A", "FAC-B"]
    }
    assert counts["FAC-A"] == 3 and counts["FAC-B"] == 3, f"Expected balanced 3/3 split, got {counts}"

    roles_by_lec = {
        lc: {a.role for a in alloc_res.allocations if a.main_lecturer_code == lc}
        for lc in ["FAC-A", "FAC-B"]
    }
    # Higher-experience Faculty A leads as MAIN; Faculty B shares as CO_FACULTY
    assert roles_by_lec["FAC-A"] == {FacultyRole.MAIN}
    assert roles_by_lec["FAC-B"] == {FacultyRole.CO_FACULTY}

    # Workload credits BOTH lecturers full 9.0h (3 divs * 3 hrs) despite co_faculty_credit_ratio=0.5
    wl = {w.lecturer_code: w for w in calculate_workload(lecturers, alloc_res.allocations, cfg)}
    assert wl["FAC-A"].main_hours == 9.0 and wl["FAC-A"].total_hours == 9.0
    assert wl["FAC-B"].co_faculty_hours == 9.0 and wl["FAC-B"].total_hours == 9.0

    # Stage 2: Timetable Generation (preserves exact allocation & role)
    tt_res = generate_timetable(
        allocations=alloc_res.allocations,
        subjects=subjects,
        divisions=divisions,
        rooms=rooms,
        availability=[],
        config=cfg,
        breaks=breaks,
        allocation_run_id=alloc_res.run_id,
    )
    assert tt_res.status in {"OPTIMAL", "FEASIBLE"}
    assert len(tt_res.entries) == 18  # 6 divisions * 3 sessions each

    alloc_map = {a.division_code: (a.main_lecturer_code, a.role) for a in alloc_res.allocations}
    for e in tt_res.entries:
        assert (e.main_lecturer_code, e.role) == alloc_map[e.division_code]

    # Conflict detection: 0 conflicts (neither Faculty A nor Faculty B double-booked)
    conflicts = detect_conflicts(
        entries=tt_res.entries,
        allocations=alloc_res.allocations,
        requirements=requirements,
        lecturers=lecturers,
        subjects=subjects,
        rooms=rooms,
        availability=[],
        config=cfg,
        breaks=breaks,
    )
    assert [c for c in conflicts if c.severity == ConflictSeverity.CRITICAL] == []
    assert conflicts == []


def test_infeasible_timetable_explains_why() -> None:
    """When a valid timetable is impossible, the engine must explain exact root causes."""
    cfg = CollegeConfig(
        college_name="Tiny College",
        academic_session="2026-27",
        active_semester_type=SemesterType.ODD,
        working_days=["Mon"],
        start_time="09:00",
        end_time="11:00",  # Only 2 slots total in the whole week!
        lecture_duration_min=60,
        lab_duration_min=120,
        max_lectures_per_day_lecturer=2,
    )
    divisions = [Division(code="1A", department_code="BCA", year_code="BCA-FY", name="1A", student_count=60)]
    subjects = [
        Subject(
            code="PY101", name="Python", department_code="BCA", year_code="BCA-FY",
            semester_number=1, semester_type=SemesterType.ODD, subject_type=SubjectType.THEORY,
            weekly_hours=4, session_duration_slots=1, required_room_type=RoomType.CLASSROOM,
        )
    ]
    allocs = [
        SubjectAllocation(
            division_code="1A", subject_code="PY101", main_lecturer_code="FAC-A",
            weekly_hours=4, session_duration_slots=1,
        )
    ]
    rooms = [Room(code="CR-1", name="Room 1", room_type=RoomType.CLASSROOM, capacity=65)]

    res = generate_timetable(
        allocations=allocs,
        subjects=subjects,
        divisions=divisions,
        rooms=rooms,
        availability=[],
        config=cfg,
        breaks=[],
    )
    assert res.status == "INFEASIBLE"
    joined = " ".join(res.messages)
    assert "1A" in joined
    assert "CLASSROOM" in joined
    assert "FAC-A" in joined
