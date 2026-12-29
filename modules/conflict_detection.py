"""Step 6: Independent conflict detection & timetable verifier.

Checks ALL required conflict categories:
1. A lecturer assigned to two classes simultaneously (main or co-faculty).
2. A division assigned to two subjects simultaneously.
3. A room assigned to multiple classes simultaneously.
4. Classes scheduled during breaks or outside college timings.
5. Missing required subject sessions (compared against division requirements).
6. Workload violations (underload or overload vs configured limits).
Plus: faculty unavailability and room type mismatch checks.
"""

from __future__ import annotations

from collections import defaultdict

from models import (
    BreakPeriod,
    CollegeConfig,
    ConflictItem,
    ConflictSeverity,
    ConflictType,
    DivisionSubjectRequirement,
    FacultyAvailability,
    Lecturer,
    Room,
    Subject,
    SubjectAllocation,
    TimetableEntry,
    parse_hhmm,
)
from modules.configuration import build_time_grid, overlaps_break_or_outside
from modules.workload_calculation import calculate_workload


def _covered_periods(entry: TimetableEntry) -> list[int]:
    return [entry.period_index + offset for offset in range(entry.duration_slots)]


def detect_conflicts(
    entries: list[TimetableEntry],
    allocations: list[SubjectAllocation],
    requirements: list[DivisionSubjectRequirement],
    lecturers: list[Lecturer],
    subjects: list[Subject],
    rooms: list[Room],
    availability: list[FacultyAvailability],
    config: CollegeConfig,
    breaks: list[BreakPeriod],
) -> list[ConflictItem]:
    """Run all independent validation checks and return a list of detected `ConflictItem`s."""
    conflicts: list[ConflictItem] = []
    subject_map = {s.code: s for s in subjects}
    room_map = {r.code: r for r in rooms}
    slots = build_time_grid(config, breaks)
    slot_lookup = {(s.day, s.period_index): s for s in slots}
    rules_by_lec: dict[str, list[FacultyAvailability]] = defaultdict(list)
    for a in availability:
        rules_by_lec[a.lecturer_code].append(a)

    lec_occ: dict[tuple[str, str, int], list[TimetableEntry]] = defaultdict(list)
    div_occ: dict[tuple[str, str, int], list[TimetableEntry]] = defaultdict(list)
    room_occ: dict[tuple[str, str, int], list[TimetableEntry]] = defaultdict(list)
    scheduled_hours: dict[tuple[str, str], int] = defaultdict(int)

    for e in entries:
        # 4. Outside college timings or overlapping breaks
        reason = overlaps_break_or_outside(parse_hhmm(e.start_time), parse_hhmm(e.end_time), config, breaks)
        if reason:
            conflicts.append(
                ConflictItem(
                    conflict_type=ConflictType.OUTSIDE_HOURS_OR_BREAK,
                    severity=ConflictSeverity.CRITICAL,
                    description=f"{e.division_code} - {e.subject_code}: {reason}",
                    day=e.day,
                    time_range=f"{e.start_time}-{e.end_time}",
                    entity=e.division_code,
                )
            )

        # Room type check
        sub = subject_map.get(e.subject_code)
        rm = room_map.get(e.room_code)
        if sub and rm and rm.room_type != sub.required_room_type:
            conflicts.append(
                ConflictItem(
                    conflict_type=ConflictType.ROOM_TYPE_MISMATCH,
                    severity=ConflictSeverity.CRITICAL,
                    description=(
                        f"{e.division_code} - {e.subject_code} requires {sub.required_room_type.value}, "
                        f"but assigned room {rm.code} is {rm.room_type.value}."
                    ),
                    day=e.day,
                    time_range=f"{e.start_time}-{e.end_time}",
                    entity=rm.code,
                )
            )

        # Occupancy tracking & availability check
        for p_idx in _covered_periods(e):
            lec_occ[(e.main_lecturer_code, e.day, p_idx)].append(e)
            if e.co_lecturer_code:
                lec_occ[(e.co_lecturer_code, e.day, p_idx)].append(e)
            div_occ[(e.division_code, e.day, p_idx)].append(e)
            room_occ[(e.room_code, e.day, p_idx)].append(e)

            sl = slot_lookup.get((e.day, p_idx))
            if sl:
                for lc in filter(None, [e.main_lecturer_code, e.co_lecturer_code]):
                    rules = rules_by_lec.get(lc)
                    if rules:
                        has_pos = any(r.is_available for r in rules)
                        avail = not has_pos
                        for r in rules:
                            if r.day != sl.day:
                                continue
                            rs, re = parse_hhmm(r.start_time), parse_hhmm(r.end_time)
                            if r.is_available and sl.start_min >= rs and sl.end_min <= re:
                                avail = True
                            if not r.is_available and sl.start_min < re and sl.end_min > rs:
                                avail = False
                                break
                        if not avail:
                            conflicts.append(
                                ConflictItem(
                                    conflict_type=ConflictType.FACULTY_UNAVAILABLE,
                                    severity=ConflictSeverity.CRITICAL,
                                    description=f"Lecturer {lc} scheduled while unavailable ({e.division_code} - {e.subject_code}).",
                                    day=e.day,
                                    time_range=f"{sl.start_time}-{sl.end_time}",
                                    entity=lc,
                                )
                            )

        scheduled_hours[(e.division_code, e.subject_code)] += e.duration_slots

    # 1. Lecturer double-booked
    for (lec_code, day, p_idx), hits in lec_occ.items():
        if len(hits) > 1:
            detail = ", ".join(f"{h.division_code}/{h.subject_code}" for h in hits)
            sl = slot_lookup.get((day, p_idx))
            t_range = f"{sl.start_time}-{sl.end_time}" if sl else f"Period {p_idx + 1}"
            conflicts.append(
                ConflictItem(
                    conflict_type=ConflictType.LECTURER_DOUBLE_BOOKED,
                    severity=ConflictSeverity.CRITICAL,
                    description=f"Lecturer {lec_code} double-booked across: {detail}.",
                    day=day,
                    time_range=t_range,
                    entity=lec_code,
                )
            )

    # 2. Division double-booked
    for (div_code, day, p_idx), hits in div_occ.items():
        if len(hits) > 1:
            detail = ", ".join(f"{h.subject_code} ({h.room_code})" for h in hits)
            sl = slot_lookup.get((day, p_idx))
            t_range = f"{sl.start_time}-{sl.end_time}" if sl else f"Period {p_idx + 1}"
            conflicts.append(
                ConflictItem(
                    conflict_type=ConflictType.DIVISION_DOUBLE_BOOKED,
                    severity=ConflictSeverity.CRITICAL,
                    description=f"Division {div_code} double-booked across: {detail}.",
                    day=day,
                    time_range=t_range,
                    entity=div_code,
                )
            )

    # 3. Room double-booked
    for (rm_code, day, p_idx), hits in room_occ.items():
        if len(hits) > 1:
            detail = ", ".join(f"{h.division_code}/{h.subject_code}" for h in hits)
            sl = slot_lookup.get((day, p_idx))
            t_range = f"{sl.start_time}-{sl.end_time}" if sl else f"Period {p_idx + 1}"
            conflicts.append(
                ConflictItem(
                    conflict_type=ConflictType.ROOM_DOUBLE_BOOKED,
                    severity=ConflictSeverity.CRITICAL,
                    description=f"Room {rm_code} double-booked across: {detail}.",
                    day=day,
                    time_range=t_range,
                    entity=rm_code,
                )
            )

    # 5. Missing required subject sessions
    for req in requirements:
        got = scheduled_hours.get((req.division_code, req.subject_code), 0)
        if got < req.weekly_hours:
            conflicts.append(
                ConflictItem(
                    conflict_type=ConflictType.MISSING_REQUIRED_SESSION,
                    severity=ConflictSeverity.CRITICAL,
                    description=(
                        f"{req.division_code} - {req.subject_code}: scheduled {got}h of required "
                        f"{req.weekly_hours}h/week."
                    ),
                    entity=f"{req.division_code}/{req.subject_code}",
                )
            )

    # 6. Workload violations
    workloads = calculate_workload(lecturers, allocations, config)
    for w in workloads:
        if w.status == "OVERLOAD":
            conflicts.append(
                ConflictItem(
                    conflict_type=ConflictType.WORKLOAD_VIOLATION,
                    severity=ConflictSeverity.CRITICAL,
                    description=(
                        f"{w.lecturer_code} ({w.lecturer_name}) overloaded: "
                        f"{w.total_hours}h/week exceeds max {w.max_limit}h/week."
                    ),
                    entity=w.lecturer_code,
                )
            )
        elif w.status == "UNDERLOAD":
            conflicts.append(
                ConflictItem(
                    conflict_type=ConflictType.WORKLOAD_VIOLATION,
                    severity=ConflictSeverity.WARNING,
                    description=(
                        f"{w.lecturer_code} ({w.lecturer_name}) underloaded: "
                        f"{w.total_hours}h/week below min {w.min_limit}h/week."
                    ),
                    entity=w.lecturer_code,
                )
            )

    return conflicts
