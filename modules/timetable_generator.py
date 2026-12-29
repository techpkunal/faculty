"""STAGE 2: Timetable Generation Engine (strictly separate from Subject Allocation).

Uses Google OR-Tools CP-SAT to schedule approved `SubjectAllocation` records onto
the weekly discrete time grid and available rooms/labs.

NOTE: This engine NEVER modifies lecturer-to-subject assignments. It treats the
Stage 1 allocation set as immutable input.
"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict
from dataclasses import dataclass

from ortools.sat.python import cp_model

from models import (
    BreakPeriod,
    CollegeConfig,
    Division,
    FacultyAvailability,
    FacultyRole,
    Room,
    RoomType,
    Subject,
    SubjectAllocation,
    TimeSlot,
    TimetableEntry,
    TimetableResult,
    parse_hhmm,
)
from modules.configuration import build_time_grid, valid_block_starts


@dataclass(frozen=True)
class _SessionTask:
    task_id: int
    division_code: str
    subject_code: str
    main_lecturer_code: str
    role: FacultyRole
    co_lecturer_code: str | None
    duration_slots: int
    session_number: int
    required_room_type: RoomType
    required_capacity: int
    department_code: str


def _is_lecturer_available_for_slot(
    lecturer_code: str,
    slot: TimeSlot,
    rules_by_lec: dict[str, list[FacultyAvailability]],
) -> bool:
    rules = rules_by_lec.get(lecturer_code)
    if not rules:
        return True
    has_positive = any(r.is_available for r in rules)
    available = not has_positive
    for r in rules:
        if r.day != slot.day:
            continue
        r_start = parse_hhmm(r.start_time)
        r_end = parse_hhmm(r.end_time)
        if r.is_available and slot.start_min >= r_start and slot.end_min <= r_end:
            available = True
        if not r.is_available and slot.start_min < r_end and slot.end_min > r_start:
            return False
    return available


def _assign_rooms_exact(
    scheduled_tasks: list[tuple[_SessionTask, list[TimeSlot]]],
    rooms: list[Room],
) -> tuple[dict[int, str] | None, str]:
    """Phase 2B: Assign a specific room to every scheduled session with zero room conflicts.

    Given fixed time blocks from Phase 2A, uses CP-SAT (per room_type independently) to
    assign one available room of matching type and sufficient capacity to each session.
    """
    assignments: dict[int, str] = {}
    rooms_by_type: dict[RoomType, list[Room]] = defaultdict(list)
    for rm in rooms:
        if rm.is_available:
            rooms_by_type[rm.room_type].append(rm)

    tasks_by_type: dict[RoomType, list[tuple[_SessionTask, list[TimeSlot]]]] = defaultdict(list)
    for item in scheduled_tasks:
        tasks_by_type[item[0].required_room_type].append(item)

    for r_type, items in tasks_by_type.items():
        pool = rooms_by_type.get(r_type, [])
        if not pool:
            return None, f"No available rooms of type {r_type.value}."

        model = cp_model.CpModel()
        y: dict[tuple[int, int], cp_model.BoolVar] = {}
        # Map slot_id -> list of (item_idx) occupying that slot
        slot_items: dict[int, list[int]] = defaultdict(list)

        for i_idx, (task, block) in enumerate(items):
            eligible = [
                rm_idx
                for rm_idx, rm in enumerate(pool)
                if rm.capacity >= task.required_capacity
            ]
            if not eligible:
                return None, (
                    f"No {r_type.value} with capacity >= {task.required_capacity} "
                    f"for division {task.division_code}."
                )
            for rm_idx in eligible:
                y[(i_idx, rm_idx)] = model.NewBoolVar(f"room_{r_type.value}_i{i_idx}_r{rm_idx}")
            model.Add(sum(y[(i_idx, rm_idx)] for rm_idx in eligible) == 1)
            for sl in block:
                slot_items[sl.slot_id].append(i_idx)

        # No two sessions in the same room during the same slot
        for sl_id, i_indices in slot_items.items():
            if len(i_indices) <= 1:
                continue
            for rm_idx in range(len(pool)):
                vars_here = [y[(i_idx, rm_idx)] for i_idx in i_indices if (i_idx, rm_idx) in y]
                if len(vars_here) > 1:
                    model.Add(sum(vars_here) <= 1)

        # Soft preference: match room department + balance usage
        obj = []
        for i_idx, (task, _) in enumerate(items):
            for rm_idx, rm in enumerate(pool):
                if (i_idx, rm_idx) in y:
                    if rm.department_code == task.department_code:
                        obj.append(y[(i_idx, rm_idx)] * 10)
                    elif rm.department_code is None:
                        obj.append(y[(i_idx, rm_idx)] * 5)
        model.Maximize(sum(obj))

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 15.0
        status = solver.Solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return None, f"Room assignment infeasible for {r_type.value} ({solver.StatusName(status)})."

        for i_idx, (task, _) in enumerate(items):
            chosen_rm = next(
                pool[rm_idx].code
                for rm_idx in range(len(pool))
                if (i_idx, rm_idx) in y and solver.Value(y[(i_idx, rm_idx)]) == 1
            )
            assignments[task.task_id] = chosen_rm

    return assignments, "OK"


def _diagnose_timetable_infeasibility(
    tasks: list[_SessionTask],
    all_slots: list[TimeSlot],
    avail_rooms_by_type: dict[RoomType, list[Room]],
    rules_by_lec: dict[str, list[FacultyAvailability]],
    config: CollegeConfig,
) -> list[str]:
    """Identify specific, plain-English root causes why a conflict-free timetable is impossible."""
    reasons: list[str] = []
    total_week_slots = len(all_slots)

    # 1. Division load vs weekly teaching slots
    div_hours: dict[str, int] = defaultdict(int)
    for t in tasks:
        div_hours[t.division_code] += t.duration_slots
    for div_code, hrs in sorted(div_hours.items()):
        if hrs > total_week_slots:
            reasons.append(
                f"Division '{div_code}' requires {hrs} hrs/week, exceeding {total_week_slots} available teaching slots/week."
            )

    # 2. Room-type capacity vs demand
    demand_by_type: dict[RoomType, int] = defaultdict(int)
    for t in tasks:
        demand_by_type[t.required_room_type] += t.duration_slots
    for r_type, needed in demand_by_type.items():
        rm_count = len(avail_rooms_by_type.get(r_type, []))
        cap = rm_count * total_week_slots
        if needed > cap:
            reasons.append(
                f"Insufficient {r_type.value} capacity: need {needed} slot-hours/week, "
                f"but {rm_count} available room(s) only provide {cap} slot-hours/week."
            )

    # 3. Lecturer total hours vs available slots & daily cap
    lec_hours: dict[str, int] = defaultdict(int)
    for t in tasks:
        lec_hours[t.main_lecturer_code] += t.duration_slots
        if t.co_lecturer_code:
            lec_hours[t.co_lecturer_code] += t.duration_slots

    max_weekly_by_daily_cap = config.max_lectures_per_day_lecturer * len(config.working_days)
    for lec_code, hrs in sorted(lec_hours.items()):
        avail_count = sum(1 for sl in all_slots if _is_lecturer_available_for_slot(lec_code, sl, rules_by_lec))
        if hrs > avail_count:
            reasons.append(
                f"Lecturer '{lec_code}' is assigned {hrs} hrs/week, but is only available for {avail_count} teaching slots/week."
            )
        if hrs > max_weekly_by_daily_cap:
            reasons.append(
                f"Lecturer '{lec_code}' is assigned {hrs} hrs/week, exceeding max_lectures_per_day ({config.max_lectures_per_day_lecturer}) "
                f"× {len(config.working_days)} working days = {max_weekly_by_daily_cap} hrs/week."
            )

    return reasons


def generate_timetable(
    allocations: list[SubjectAllocation],
    subjects: list[Subject],
    divisions: list[Division],
    rooms: list[Room],
    availability: list[FacultyAvailability],
    config: CollegeConfig,
    breaks: list[BreakPeriod],
    allocation_run_id: str | None = None,
    time_limit_sec: float = 45.0,
) -> TimetableResult:
    """Run Stage 2 optimization: generate a conflict-free weekly timetable from approved allocations."""
    t0 = time.perf_counter()
    run_id = f"TT-{uuid.uuid4().hex[:8].upper()}"
    messages: list[str] = []

    if not allocations:
        return TimetableResult(
            run_id=run_id,
            allocation_run_id=allocation_run_id,
            status="INFEASIBLE",
            messages=["No approved subject allocations found. Run Stage 1 (Subject Allocation) first."],
        )

    subject_map = {s.code: s for s in subjects}
    division_map = {d.code: d for d in divisions}
    all_slots = build_time_grid(config, breaks)
    if not all_slots:
        return TimetableResult(
            run_id=run_id,
            allocation_run_id=allocation_run_id,
            status="INFEASIBLE",
            messages=["No valid teaching slots found for configured college timings and breaks."],
        )

    # Precompute valid contiguous blocks per duration
    durations = sorted({a.session_duration_slots for a in allocations})
    blocks_by_dur: dict[int, list[list[TimeSlot]]] = {
        dur: valid_block_starts(all_slots, dur, breaks) for dur in durations
    }
    for dur, blks in blocks_by_dur.items():
        if not blks:
            return TimetableResult(
                run_id=run_id,
                allocation_run_id=allocation_run_id,
                status="INFEASIBLE",
                messages=[
                    f"No contiguous {dur}-slot teaching block fits between breaks/lunch and college hours."
                ],
            )

    # Expand allocations into individual weekly session tasks
    tasks: list[_SessionTask] = []
    tid = 0
    for alloc in allocations:
        sub = subject_map.get(alloc.subject_code)
        div = division_map.get(alloc.division_code)
        if sub is None:
            return TimetableResult(
                run_id=run_id,
                allocation_run_id=allocation_run_id,
                status="INFEASIBLE",
                messages=[f"Subject '{alloc.subject_code}' not found in database."],
            )
        num_sessions = alloc.weekly_hours // alloc.session_duration_slots
        req_cap = div.student_count if div else 60
        for s_num in range(1, num_sessions + 1):
            tasks.append(
                _SessionTask(
                    task_id=tid,
                    division_code=alloc.division_code,
                    subject_code=alloc.subject_code,
                    main_lecturer_code=alloc.main_lecturer_code,
                    role=alloc.role,
                    co_lecturer_code=alloc.co_lecturer_code,
                    duration_slots=alloc.session_duration_slots,
                    session_number=s_num,
                    required_room_type=sub.required_room_type,
                    required_capacity=req_cap,
                    department_code=sub.department_code,
                )
            )
            tid += 1

    # Room availability capacity per type
    avail_rooms_by_type: dict[RoomType, list[Room]] = defaultdict(list)
    for rm in rooms:
        if rm.is_available:
            avail_rooms_by_type[rm.room_type].append(rm)

    for t in tasks:
        if not any(rm.capacity >= t.required_capacity for rm in avail_rooms_by_type.get(t.required_room_type, [])):
            return TimetableResult(
                run_id=run_id,
                allocation_run_id=allocation_run_id,
                status="INFEASIBLE",
                messages=[
                    f"No available {t.required_room_type.value} with capacity >= {t.required_capacity} "
                    f"for {t.division_code} / {t.subject_code}."
                ],
            )

    rules_by_lec: dict[str, list[FacultyAvailability]] = defaultdict(list)
    for a in availability:
        rules_by_lec[a.lecturer_code].append(a)

    # Phase 2A: CP-SAT assign each session to a valid contiguous time block
    model = cp_model.CpModel()
    x: dict[tuple[int, int], cp_model.BoolVar] = {}
    task_valid_blocks: dict[int, list[int]] = {}

    # Indexers for constraint building
    div_slot_vars: dict[tuple[str, int], list[cp_model.BoolVar]] = defaultdict(list)
    lec_slot_vars: dict[tuple[str, int], list[cp_model.BoolVar]] = defaultdict(list)
    lec_day_vars: dict[tuple[str, int], list[tuple[cp_model.BoolVar, int]]] = defaultdict(list)
    div_sub_day_vars: dict[tuple[str, str, int], list[cp_model.BoolVar]] = defaultdict(list)
    room_type_slot_vars: dict[tuple[RoomType, int], list[cp_model.BoolVar]] = defaultdict(list)
    div_day_vars: dict[tuple[str, int], list[tuple[cp_model.BoolVar, int]]] = defaultdict(list)

    for t in tasks:
        candidate_blocks = blocks_by_dur[t.duration_slots]
        valid_ids: list[int] = []
        for b_idx, block in enumerate(candidate_blocks):
            # Both main and co-faculty must be available across every slot in the block
            if not all(_is_lecturer_available_for_slot(t.main_lecturer_code, sl, rules_by_lec) for sl in block):
                continue
            if t.co_lecturer_code and not all(
                _is_lecturer_available_for_slot(t.co_lecturer_code, sl, rules_by_lec) for sl in block
            ):
                continue

            v = model.NewBoolVar(f"t{t.task_id}_b{b_idx}")
            x[(t.task_id, b_idx)] = v
            valid_ids.append(b_idx)

            day_idx = block[0].day_index
            for sl in block:
                div_slot_vars[(t.division_code, sl.slot_id)].append(v)
                lec_slot_vars[(t.main_lecturer_code, sl.slot_id)].append(v)
                if t.co_lecturer_code:
                    lec_slot_vars[(t.co_lecturer_code, sl.slot_id)].append(v)
                room_type_slot_vars[(t.required_room_type, sl.slot_id)].append(v)

            lec_day_vars[(t.main_lecturer_code, day_idx)].append((v, t.duration_slots))
            if t.co_lecturer_code:
                lec_day_vars[(t.co_lecturer_code, day_idx)].append((v, t.duration_slots))
            div_sub_day_vars[(t.division_code, t.subject_code, day_idx)].append(v)
            div_day_vars[(t.division_code, day_idx)].append((v, t.duration_slots))

        if not valid_ids:
            return TimetableResult(
                run_id=run_id,
                allocation_run_id=allocation_run_id,
                status="INFEASIBLE",
                messages=[
                    f"No available time block for {t.division_code} - {t.subject_code} "
                    f"(Main: {t.main_lecturer_code}, Co: {t.co_lecturer_code}). Check faculty availability."
                ],
            )
        task_valid_blocks[t.task_id] = valid_ids
        model.Add(sum(x[(t.task_id, b_idx)] for b_idx in valid_ids) == 1)

    # Hard: no division double-booking
    for vlist in div_slot_vars.values():
        if len(vlist) > 1:
            model.Add(sum(vlist) <= 1)

    # Hard: no lecturer double-booking (main + co)
    for vlist in lec_slot_vars.values():
        if len(vlist) > 1:
            model.Add(sum(vlist) <= 1)

    # Hard: aggregate room capacity per room_type at every slot
    for (r_type, _sl_id), vlist in room_type_slot_vars.items():
        cap = len(avail_rooms_by_type[r_type])
        if len(vlist) > cap:
            model.Add(sum(vlist) <= cap)

    # Hard: daily cap per lecturer (max_lectures_per_day_lecturer)
    max_per_day = config.max_lectures_per_day_lecturer
    for vpairs in lec_day_vars.values():
        total_possible = sum(d for _, d in vpairs)
        if total_possible > max_per_day:
            model.Add(sum(v * d for v, d in vpairs) <= max_per_day)

    # Soft penalties for balanced, human-friendly timetables
    obj_terms = []

    # 1. Avoid repeating the same subject for a division twice on the same day
    for vlist in div_sub_day_vars.values():
        if len(vlist) > 1:
            dup = model.NewIntVar(0, len(vlist) - 1, "dup_sub")
            model.Add(dup >= sum(vlist) - 1)
            obj_terms.append(dup * -120)

    # 2. Avoid exceeding max consecutive slots for any lecturer
    max_consec = config.max_consecutive_slots_lecturer
    slots_by_day: dict[int, list[TimeSlot]] = defaultdict(list)
    for sl in all_slots:
        slots_by_day[sl.day_index].append(sl)
    all_lecturers = sorted(
        {t.main_lecturer_code for t in tasks} | {t.co_lecturer_code for t in tasks if t.co_lecturer_code}
    )
    for lec_code in all_lecturers:
        for d_idx, day_slots in slots_by_day.items():
            ordered = sorted(day_slots, key=lambda s: s.period_index)
            win = max_consec + 1
            for i in range(len(ordered) - win + 1):
                window_vars = []
                for sl in ordered[i : i + win]:
                    window_vars.extend(lec_slot_vars.get((lec_code, sl.slot_id), []))
                if len(window_vars) > max_consec:
                    excess = model.NewIntVar(0, len(window_vars), "consec_exc")
                    model.Add(excess >= sum(window_vars) - max_consec)
                    obj_terms.append(excess * -40)

    # 3. Spread each division's load evenly across working days (penalize days > 4 hrs softly)
    for vpairs in div_day_vars.values():
        if len(vpairs) > 4:
            day_load = sum(v * d for v, d in vpairs)
            over4 = model.NewIntVar(0, 12, "div_day_over4")
            model.Add(over4 >= day_load - 4)
            obj_terms.append(over4 * -15)

    # 4. Slight preference for morning/midday slots for labs and avoiding late last period if possible
    for t in tasks:
        blks = blocks_by_dur[t.duration_slots]
        for b_idx in task_valid_blocks[t.task_id]:
            p_idx = blks[b_idx][0].period_index
            if t.required_room_type == RoomType.COMPUTER_LAB:
                # Encourage labs evenly, slight nudge away from very first/last if choices exist
                obj_terms.append(x[(t.task_id, b_idx)] * (-p_idx))
            else:
                obj_terms.append(x[(t.task_id, b_idx)] * (-p_idx // 2))

    if obj_terms:
        model.Maximize(sum(obj_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_sec
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)
    status_name = solver.StatusName(status)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        elapsed = round(time.perf_counter() - t0, 3)
        reasons = _diagnose_timetable_infeasibility(tasks, all_slots, avail_rooms_by_type, rules_by_lec, config)
        messages.append(
            f"CP-SAT could not generate a conflict-free timetable ({status_name})."
        )
        if reasons:
            messages.extend(reasons)
        else:
            messages.append(
                "No single capacity limit was exceeded, which usually indicates tight combined constraints "
                "(e.g., overlapping faculty availability windows, limited computer lab blocks between breaks, "
                "or insufficient solver time limit). Try increasing the time limit or reviewing availability/rooms."
            )
        return TimetableResult(
            run_id=run_id,
            allocation_run_id=allocation_run_id,
            status=status_name,
            solve_time_sec=elapsed,
            messages=messages,
        )

    scheduled_tasks: list[tuple[_SessionTask, list[TimeSlot]]] = []
    for t in tasks:
        blks = blocks_by_dur[t.duration_slots]
        chosen_b = next(b_idx for b_idx in task_valid_blocks[t.task_id] if solver.Value(x[(t.task_id, b_idx)]) == 1)
        scheduled_tasks.append((t, blks[chosen_b]))

    # Phase 2B: Exact room assignment
    room_map, room_msg = _assign_rooms_exact(scheduled_tasks, rooms)
    elapsed = round(time.perf_counter() - t0, 3)
    if room_map is None:
        messages.append(f"Time slots solved, but exact room assignment failed: {room_msg}")
        return TimetableResult(
            run_id=run_id,
            allocation_run_id=allocation_run_id,
            status="INFEASIBLE",
            solve_time_sec=elapsed,
            messages=messages,
        )

    entries: list[TimetableEntry] = []
    for t, block in scheduled_tasks:
        entries.append(
            TimetableEntry(
                division_code=t.division_code,
                subject_code=t.subject_code,
                main_lecturer_code=t.main_lecturer_code,
                role=t.role,
                co_lecturer_code=t.co_lecturer_code,
                room_code=room_map[t.task_id],
                day=block[0].day,
                day_index=block[0].day_index,
                period_index=block[0].period_index,
                start_time=block[0].start_time,
                end_time=block[-1].end_time,
                duration_slots=t.duration_slots,
                session_number=t.session_number,
                run_id=run_id,
            )
        )

    entries.sort(key=lambda e: (e.division_code, e.day_index, e.period_index))
    messages.append(
        f"Scheduled {len(entries)} weekly sessions across {len({e.division_code for e in entries})} divisions "
        f"and {len({e.room_code for e in entries})} rooms in {elapsed:.2f}s ({status_name})."
    )
    return TimetableResult(
        run_id=run_id,
        allocation_run_id=allocation_run_id,
        status=status_name,
        solve_time_sec=elapsed,
        entries=entries,
        messages=messages,
    )
