"""Step 4: Weekly faculty workload calculation module."""

from __future__ import annotations

from models.division import CollegeConfig
from models.faculty import FacultyRole, Lecturer, LecturerWorkload
from models.timetable import SubjectAllocation


def calculate_workload(
    lecturers: list[Lecturer],
    allocations: list[SubjectAllocation],
    config: CollegeConfig,
) -> list[LecturerWorkload]:
    """Calculate weekly teaching hours for every lecturer across assigned subjects and divisions.

    - Division-split Main or Co-Faculty (sole teacher) always receives full 1.0x contact hours.
    - Joint/lab second teacher (`co_lecturer_code`) uses `config.co_faculty_credit_ratio`.
    """
    ratio = config.co_faculty_credit_ratio
    stats: dict[str, dict] = {
        l.code: {"main_hours": 0.0, "co_hours": 0.0, "assigned_count": 0, "divisions": set()}
        for l in lecturers
    }

    for alloc in allocations:
        if alloc.main_lecturer_code in stats:
            st = stats[alloc.main_lecturer_code]
            if alloc.role == FacultyRole.CO_FACULTY:
                st["co_hours"] += alloc.weekly_hours
            else:
                st["main_hours"] += alloc.weekly_hours
            st["assigned_count"] += 1
            st["divisions"].add(alloc.division_code)

        if alloc.co_lecturer_code and alloc.co_lecturer_code in stats:
            st = stats[alloc.co_lecturer_code]
            st["co_hours"] += alloc.weekly_hours * ratio
            st["assigned_count"] += 1
            st["divisions"].add(alloc.division_code)

    rows: list[LecturerWorkload] = []
    for l in lecturers:
        st = stats[l.code]
        main_h = round(st["main_hours"], 2)
        co_h = round(st["co_hours"], 2)
        total_h = round(main_h + co_h, 2)
        if total_h < l.min_workload_hours:
            status = "UNDERLOAD"
        elif total_h > l.max_workload_hours:
            status = "OVERLOAD"
        else:
            status = "WITHIN_LIMIT"
        rows.append(
            LecturerWorkload(
                lecturer_code=l.code,
                lecturer_name=l.name,
                department_code=l.department_code,
                main_hours=main_h,
                co_faculty_hours=co_h,
                total_hours=total_h,
                min_limit=l.min_workload_hours,
                max_limit=l.max_workload_hours,
                status=status,
                assigned_count=st["assigned_count"],
                divisions_covered=len(st["divisions"]),
            )
        )
    return rows
