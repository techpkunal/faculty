"""End-to-end pipeline runner for Smart Academic Scheduler.

Executes all 7 steps cleanly using the exact same decoupled engines used by the
Streamlit app, populates `data/scheduler.db`, and writes Excel + PDF reports to `output/`.
"""

from __future__ import annotations

from pathlib import Path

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
    read_excel_sheets,
    )
from modules.reports import write_all_reports_to_disk
from modules.configuration import generate_sample_excel_file
from modules.excel_upload import save_template_file
from modules.timetable_generator import generate_timetable
from modules.workload_calculation import calculate_workload


def main() -> None:
    print("=" * 68)
    print("  SMART ACADEMIC SCHEDULER — FULL 7-STEP PIPELINE RUN")
    print("=" * 68)

    # Step 1: College Configuration (SQLite, zero hardcoded values in engine)
    db_path = Path("database") / "scheduler.db"
    if db_path.exists():
        db_path.unlink()
    db = Database(db_path)
    db.seed_default_college_structure()
    cfg = db.get_config()
    breaks = db.list_breaks()
    print(f"[Step 1] Configured {len(db.list_departments())} depts, {len(db.list_academic_years())} years, "
          f"{len(db.list_divisions())} divisions, {len(breaks)} breaks ({cfg.start_time}-{cfg.end_time}).")

    # Step 2: Generate & validate realistic Excel input workbook
    save_template_file(Path("templates") / "Smart_Academic_Scheduler_Template.xlsx")
    excel_path = generate_sample_excel_file(Path("templates") / "sample_college_data.xlsx")
    sheets = read_excel_sheets(excel_path)
    parsed, errors = validate_sheet_dataframes(
        sheets,
        existing_divisions=db.list_divisions(),
        existing_department_codes={d.code for d in db.list_departments()},
    )
    if errors:
        raise RuntimeError(f"Excel validation failed with {len(errors)} errors: {errors[:5]}")
    db.replace_lecturers(parsed[SHEET_LECTURERS])
    db.replace_subjects(parsed[SHEET_SUBJECTS])
    db.replace_rooms(parsed[SHEET_ROOMS])
    db.replace_preferences(parsed[SHEET_PREFERENCES])
    db.replace_availability(parsed[SHEET_AVAILABILITY])
    db.replace_requirements(parsed[SHEET_REQUIREMENTS])
    print(f"[Step 2] Validated & saved Excel data ({excel_path}): "
          f"{len(parsed[SHEET_LECTURERS])} lecturers, {len(parsed[SHEET_SUBJECTS])} subjects, "
          f"{len(parsed[SHEET_ROOMS])} rooms, {len(parsed[SHEET_REQUIREMENTS])} division requirements.")

    # Step 3: STAGE 1 — Subject Allocation (strictly separate engine)
    alloc_result = run_subject_allocation(
        lecturers=db.list_lecturers(),
        subjects=db.list_subjects(),
        requirements=db.list_requirements(),
        preferences=db.list_preferences(),
        availability=db.list_availability(),
        config=cfg,
        breaks=breaks,
        enforce_min_workload=True,
        time_limit_sec=20.0,
    )
    if not alloc_result.allocations:
        raise RuntimeError(f"Stage 1 failed: {alloc_result.messages}")
    db.save_allocation_result(alloc_result)
    print(f"[Step 3] Stage 1 Allocation ({alloc_result.status}, {alloc_result.solve_time_sec}s): "
          f"{alloc_result.messages[0]}")

    # Step 4: Workload Calculation
    workloads = calculate_workload(db.list_lecturers(), db.list_allocations(), cfg)
    within = sum(1 for w in workloads if w.status == "WITHIN_LIMIT")
    min_h = min(w.total_hours for w in workloads)
    max_h = max(w.total_hours for w in workloads)
    avg_h = sum(w.total_hours for w in workloads) / len(workloads)
    print(f"[Step 4] Workload calculated: {within}/{len(workloads)} within "
          f"[{cfg.default_min_workload_hours}-{cfg.default_max_workload_hours}h] "
          f"(min={min_h}h, avg={avg_h:.1f}h, max={max_h}h).")

    # Step 5: STAGE 2 — Timetable Generation (strictly separate OR-Tools CP-SAT engine)
    tt_result = generate_timetable(
        allocations=db.list_allocations(),
        subjects=db.list_subjects(),
        divisions=db.list_divisions(),
        rooms=db.list_rooms(),
        availability=db.list_availability(),
        config=cfg,
        breaks=breaks,
        allocation_run_id=alloc_result.run_id,
        time_limit_sec=45.0,
    )
    if not tt_result.entries:
        raise RuntimeError(f"Stage 2 failed: {tt_result.messages}")
    db.save_timetable_result(tt_result)
    print(f"[Step 5] Stage 2 Timetable ({tt_result.status}, {tt_result.solve_time_sec}s): "
          f"{tt_result.messages[0]}")

    # Step 6: Independent Conflict Detection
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
    print(f"[Step 6] Conflict Detection complete: {len(conflicts)} conflict(s) detected.")
    for c in conflicts[:10]:
        print(f"   - [{c.severity.value}] {c.conflict_type.value}: {c.description}")

    # Step 7: Export Excel & PDF Reports
    saved = write_all_reports_to_disk(
        output_dir=Path("exports"),
        config=cfg,
        breaks=breaks,
        entries=db.list_timetable_entries(),
        allocations=db.list_allocations(),
        workloads=workloads,
        rooms=db.list_rooms(),
        subjects=db.list_subjects(),
        lecturers=db.list_lecturers(),
        conflicts=conflicts,
    )
    print(f"[Step 7] Exported {len(saved)} report files:")
    for key, p in saved.items():
        print(f"   - {key}: {p} ({p.stat().st_size:,} bytes)")

    print("=" * 68)
    print("  SAMPLE TIMETABLE PREVIEW: BCA-FY-A")
    print("=" * 68)
    for e in sorted([x for x in tt_result.entries if x.division_code == "BCA-FY-A"], key=lambda x: (x.day_index, x.period_index)):
        fac = e.main_lecturer_code + (f" + {e.co_lecturer_code}" if e.co_lecturer_code else "")
        tag = " [LAB]" if e.duration_slots >= 2 else ""
        print(f"  {e.day} {e.start_time}-{e.end_time} | {e.subject_code:7s}{tag:6s} | {fac:10s} | {e.room_code}")


if __name__ == "__main__":
    main()
