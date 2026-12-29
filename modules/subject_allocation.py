"""STAGE 1: Subject Allocation Engine (strictly separate from Timetable Generation).

Uses Google OR-Tools CP-SAT to assign every division's subject requirements to
suitable MAIN faculty (and distinct CO_FACULTY when required), considering:
- Subject preference scores (1-5)
- Expertise level and tag match
- Qualification compatibility
- Teaching experience
- Weekly availability capacity (hours available, without assigning time slots)
- Min/max workload limits (default 16-24 hrs/week, configurable)
- Manual locks from previous operator edits

NOTE: This module intentionally has NO knowledge of rooms or specific timetable slots.
"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict

from ortools.sat.python import cp_model

from models import (
    AllocationResult,
    BreakPeriod,
    CollegeConfig,
    DivisionSubjectRequirement,
    FacultyAvailability,
    FacultyPreference,
    FacultyRole,
    Lecturer,
    Subject,
    SubjectAllocation,
    parse_hhmm,
)
from modules.configuration import build_time_grid

QUALIFICATION_RANK = {
    "BCA": 1,
    "BSC": 1,
    "BSCIT": 1,
    "MCA": 2,
    "MSC": 2,
    "MSCIT": 2,
    "MTECH": 3,
    "ME": 3,
    "NET": 3,
    "SET": 3,
    "PHD": 4,
}


def _qual_rank(q: str) -> int:
    key = "".join(ch for ch in str(q).upper() if ch.isalnum())
    for k, rank in QUALIFICATION_RANK.items():
        if k in key:
            return rank
    return 2


def compute_lecturer_available_hours(
    lecturer_code: str,
    availability: list[FacultyAvailability],
    config: CollegeConfig,
    breaks: list[BreakPeriod],
) -> float:
    """Estimate maximum weekly teaching hours available for a lecturer from time-window availability."""
    slots = build_time_grid(config, breaks)
    rules = [a for a in availability if a.lecturer_code == lecturer_code]
    if not rules:
        # No restriction specified => available for all teaching slots
        return len(slots) * (config.lecture_duration_min / 60.0)

    has_positive_rule = any(r.is_available for r in rules)
    available_count = 0
    for slot in slots:
        slot_avail = not has_positive_rule
        for r in rules:
            if r.day != slot.day:
                continue
            r_start = parse_hhmm(r.start_time)
            r_end = parse_hhmm(r.end_time)
            if r.is_available and slot.start_min >= r_start and slot.end_min <= r_end:
                slot_avail = True
            if not r.is_available and slot.start_min < r_end and slot.end_min > r_start:
                slot_avail = False
                break
        if slot_avail:
            available_count += 1
    return available_count * (config.lecture_duration_min / 60.0)


def score_lecturer_subject_fit(
    lecturer: Lecturer,
    subject: Subject,
    pref_map: dict[tuple[str, str], FacultyPreference],
) -> int:
    """Compute integer suitability score (higher is better) for CP-SAT objective."""
    score = 0
    pref = pref_map.get((lecturer.code, subject.code))
    if pref is not None:
        score += pref.preference_score * 20       # 20..100
        score += pref.expertise_level * 15        # 15..75
    else:
        score += 20  # neutral baseline

    # Expertise tag match
    sub_tag = subject.expertise_tag.strip().lower()
    lec_tags = {t.strip().lower() for t in lecturer.expertise_tags}
    if sub_tag and sub_tag in lec_tags:
        score += 45

    # Qualification match
    l_rank = _qual_rank(lecturer.qualification)
    r_rank = _qual_rank(subject.required_qualification)
    if l_rank >= r_rank:
        score += 25 + (l_rank - r_rank) * 5
    else:
        score -= 40  # under-qualified penalty

    # Experience bonus (capped)
    score += int(min(lecturer.experience_years, 20) * 1.5)

    # Department affinity
    if lecturer.department_code == subject.department_code:
        score += 25

    return max(score, 1)


def run_subject_allocation(
    lecturers: list[Lecturer],
    subjects: list[Subject],
    requirements: list[DivisionSubjectRequirement],
    preferences: list[FacultyPreference],
    availability: list[FacultyAvailability],
    config: CollegeConfig,
    breaks: list[BreakPeriod],
    locked_allocations: list[SubjectAllocation] | None = None,
    enforce_min_workload: bool = True,
    time_limit_sec: float = 20.0,
) -> AllocationResult:
    """Run Stage 1 optimization: allocate subjects (main + optional co-faculty) to lecturers.

    Returns an `AllocationResult` containing validated `SubjectAllocation` objects.
    """
    t0 = time.perf_counter()
    run_id = f"ALLOC-{uuid.uuid4().hex[:8].upper()}"
    messages: list[str] = []

    if not lecturers or not subjects or not requirements:
        return AllocationResult(
            run_id=run_id,
            status="INFEASIBLE",
            messages=["Lecturers, subjects, and division requirements must all be non-empty before allocation."],
        )

    subject_map = {s.code: s for s in subjects}
    lecturer_map = {l.code: l for l in lecturers}
    pref_map = {(p.lecturer_code, p.subject_code): p for p in preferences}
    locked_map = {
        (a.division_code, a.subject_code): a
        for a in (locked_allocations or [])
        if a.is_locked
    }

    # Check if requirements reference missing subjects
    missing_subs = sorted({r.subject_code for r in requirements if r.subject_code not in subject_map})
    if missing_subs:
        return AllocationResult(
            run_id=run_id,
            status="INFEASIBLE",
            messages=[f"Missing subject definitions for codes: {missing_subs}"],
        )

    # Compute available hours ceiling for each lecturer
    avail_hours = {
        l.code: compute_lecturer_available_hours(l.code, availability, config, breaks)
        for l in lecturers
    }

    # Scale hours by 10 to support fractional co-faculty ratios cleanly in integer CP-SAT
    SCALE = 10
    co_ratio = config.co_faculty_credit_ratio

    model = cp_model.CpModel()
    x_main: dict[tuple[int, int], cp_model.IntVar] = {}
    x_co: dict[tuple[int, int], cp_model.IntVar] = {}
    fit_scores: dict[tuple[int, int], int] = {}

    for r_idx, req in enumerate(requirements):
        sub = subject_map[req.subject_code]
        lock = locked_map.get((req.division_code, req.subject_code))
        for l_idx, lec in enumerate(lecturers):
            fit_scores[(r_idx, l_idx)] = score_lecturer_subject_fit(lec, sub, pref_map)
            vm = model.NewBoolVar(f"main_r{r_idx}_l{l_idx}")
            x_main[(r_idx, l_idx)] = vm
            if lock and lock.main_lecturer_code in lecturer_map:
                model.Add(vm == (1 if lec.code == lock.main_lecturer_code else 0))

            if req.requires_co_faculty:
                vc = model.NewBoolVar(f"co_r{r_idx}_l{l_idx}")
                x_co[(r_idx, l_idx)] = vc
                # Main and Co-Faculty must be distinct people
                model.Add(vm + vc <= 1)
                if lock and lock.co_lecturer_code and lock.co_lecturer_code in lecturer_map:
                    model.Add(vc == (1 if lec.code == lock.co_lecturer_code else 0))

        # Exactly 1 main faculty per requirement
        model.Add(sum(x_main[(r_idx, l_idx)] for l_idx in range(len(lecturers))) == 1)
        # Exactly 1 co-faculty when required
        if req.requires_co_faculty:
            if len(lecturers) < 2:
                return AllocationResult(
                    run_id=run_id,
                    status="INFEASIBLE",
                    messages=[f"Requirement ({req.division_code}, {req.subject_code}) needs co-faculty, but fewer than 2 lecturers exist."],
                )
            model.Add(sum(x_co[(r_idx, l_idx)] for l_idx in range(len(lecturers))) == 1)

    # Lecturer workload constraints
    load_vars: list[cp_model.IntVar] = []
    underload_penalties: list[cp_model.IntVar] = []
    overload_penalties: list[cp_model.IntVar] = []

    for l_idx, lec in enumerate(lecturers):
        terms = []
        for r_idx, req in enumerate(requirements):
            main_w = int(round(req.weekly_hours * SCALE))
            terms.append(x_main[(r_idx, l_idx)] * main_w)
            if req.requires_co_faculty:
                co_w = int(round(req.weekly_hours * co_ratio * SCALE))
                terms.append(x_co[(r_idx, l_idx)] * co_w)

        max_cap_hours = min(lec.max_workload_hours, avail_hours[lec.code])
        max_cap = int(round(max_cap_hours * SCALE))
        min_req = int(round(lec.min_workload_hours * SCALE))
        # Ensure upper bound isn't below sum of all possible assignments
        possible_upper = sum(
            int(round(req.weekly_hours * (1 + (co_ratio if req.requires_co_faculty else 0)) * SCALE))
            for req in requirements
        )
        load_var = model.NewIntVar(0, possible_upper, f"load_l{l_idx}")
        model.Add(load_var == sum(terms))
        load_vars.append(load_var)

        # Hard cap at available hours so Stage 2 never receives impossible faculty assignments
        avail_cap = int(round(avail_hours[lec.code] * SCALE))
        model.Add(load_var <= avail_cap)

        # Soft-or-hard workload max/min
        over_var = model.NewIntVar(0, possible_upper, f"over_l{l_idx}")
        model.Add(over_var >= load_var - max_cap)
        overload_penalties.append(over_var)

        under_var = model.NewIntVar(0, max(min_req, 1), f"under_l{l_idx}")
        model.Add(under_var >= min_req - load_var)
        underload_penalties.append(under_var)

        if enforce_min_workload:
            model.Add(load_var <= max_cap)

    # Encourage even workload spread (minimize max - min)
    max_load = model.NewIntVar(0, 1000, "max_load")
    min_load = model.NewIntVar(0, 1000, "min_load")
    for lv in load_vars:
        model.Add(max_load >= lv)
        model.Add(min_load <= lv)
    spread = model.NewIntVar(0, 1000, "spread")
    model.Add(spread == max_load - min_load)

    # Limit excessive fragmentation: encourage same lecturer teaching multiple divs of same subject mildly?
    # Keep soft cap of max 3 distinct subjects per lecturer? No, track via slight bonus on same-subject reuse
    subject_to_reqs: dict[str, list[int]] = defaultdict(list)
    for r_idx, req in enumerate(requirements):
        subject_to_reqs[req.subject_code].append(r_idx)

    distinct_sub_penalties: list[cp_model.BoolVar] = []
    for l_idx in range(len(lecturers)):
        for sub_code, r_indices in subject_to_reqs.items():
            teaches_sub = model.NewBoolVar(f"teach_l{l_idx}_{sub_code}")
            # teaches_sub == 1 if lecturer teaches any requirement of this subject as main
            model.AddMaxEquality(teaches_sub, [x_main[(ri, l_idx)] for ri in r_indices])
            distinct_sub_penalties.append(teaches_sub)

    # Build objective
    obj_terms = []
    for (r_idx, l_idx), f_score in fit_scores.items():
        obj_terms.append(x_main[(r_idx, l_idx)] * (f_score * 10))
        if (r_idx, l_idx) in x_co:
            obj_terms.append(x_co[(r_idx, l_idx)] * (f_score * 6))

    # Penalize workload violations heavily
    for ov in overload_penalties:
        obj_terms.append(ov * -500)
    for uv in underload_penalties:
        obj_terms.append(uv * (-120 if enforce_min_workload else -25))

    # Penalize workload imbalance and excessive subject switching
    obj_terms.append(spread * -15)
    for ts in distinct_sub_penalties:
        obj_terms.append(ts * -30)

    model.Maximize(sum(obj_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_sec
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)
    elapsed = round(time.perf_counter() - t0, 3)

    # If hard max_workload made it infeasible, retry once with soft bounds and preserve explanation
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE) and enforce_min_workload:
        total_req_h = sum(
            r.weekly_hours * (1 + (co_ratio if r.requires_co_faculty else 0))
            for r in requirements
        )
        total_min_h = sum(l.min_workload_hours for l in lecturers)
        total_max_h = sum(min(l.max_workload_hours, avail_hours[l.code]) for l in lecturers)
        fallback = run_subject_allocation(
            lecturers=lecturers,
            subjects=subjects,
            requirements=requirements,
            preferences=preferences,
            availability=availability,
            config=config,
            breaks=breaks,
            locked_allocations=locked_allocations,
            enforce_min_workload=False,
            time_limit_sec=time_limit_sec,
        )
        note = (
            f"Strict workload limits could not be satisfied (required teaching load: {total_req_h:.1f}h; "
            f"faculty capacity range: {total_min_h:.1f}h–{total_max_h:.1f}h). "
            "No extra subjects or hours were invented. Showing best-effort allocation with workload flags."
        )
        fallback.messages.insert(0, note)
        return fallback

    status_name = solver.StatusName(status)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        total_req_h = sum(
            r.weekly_hours * (1 + (co_ratio if r.requires_co_faculty else 0))
            for r in requirements
        )
        total_avail_h = sum(avail_hours.values())
        messages.append(
            f"CP-SAT could not find a feasible subject allocation ({status_name}). "
            f"Total required teaching hours: {total_req_h:.1f}h; total available faculty hours: {total_avail_h:.1f}h. "
            "No additional subjects or hours were invented. Check faculty count, availability windows, and locked assignments."
        )
        return AllocationResult(
            run_id=run_id,
            status=status_name,
            solve_time_sec=elapsed,
            messages=messages,
        )

    allocations: list[SubjectAllocation] = []
    for r_idx, req in enumerate(requirements):
        main_idx = next(l_idx for l_idx in range(len(lecturers)) if solver.Value(x_main[(r_idx, l_idx)]) == 1)
        co_idx = None
        if req.requires_co_faculty:
            co_idx = next(l_idx for l_idx in range(len(lecturers)) if solver.Value(x_co[(r_idx, l_idx)]) == 1)
        lock = locked_map.get((req.division_code, req.subject_code))
        alloc_score = float(fit_scores[(r_idx, main_idx)])
        if co_idx is not None:
            alloc_score += 0.5 * fit_scores[(r_idx, co_idx)]
        allocations.append(
            SubjectAllocation(
                division_code=req.division_code,
                subject_code=req.subject_code,
                main_lecturer_code=lecturers[main_idx].code,
                role=lock.role if (lock and lock.is_locked) else FacultyRole.MAIN,
                co_lecturer_code=lecturers[co_idx].code if co_idx is not None else None,
                weekly_hours=req.weekly_hours,
                session_duration_slots=req.session_duration_slots,
                requires_co_faculty=req.requires_co_faculty,
                score=round(alloc_score, 1),
                is_locked=bool(lock and lock.is_locked),
                run_id=run_id,
            )
        )

    # Dynamically assign division-split roles (MAIN vs CO_FACULTY) per subject:
    # When multiple lecturers share the divisions of the same subject (e.g., Faculty A teaches 1A-1C
    # and Faculty B teaches 1D-1F), the lead lecturer is marked MAIN and the additional lecturer(s)
    # are marked CO_FACULTY — never hardcoded, computed purely from the solved allocation.
    allocs_by_subject: dict[str, list[SubjectAllocation]] = defaultdict(list)
    for a in allocations:
        allocs_by_subject[a.subject_code].append(a)

    for sub_code, sub_allocs in allocs_by_subject.items():
        distinct_lecs = sorted({a.main_lecturer_code for a in sub_allocs})
        if len(distinct_lecs) <= 1:
            for a in sub_allocs:
                if not a.is_locked:
                    a.role = FacultyRole.MAIN
            continue

        # Honor explicit locked MAIN if one exists; otherwise pick lead dynamically
        locked_mains = {a.main_lecturer_code for a in sub_allocs if a.is_locked and a.role == FacultyRole.MAIN}
        if len(locked_mains) == 1:
            lead_code = next(iter(locked_mains))
        else:
            div_counts: dict[str, int] = defaultdict(int)
            score_sums: dict[str, float] = defaultdict(float)
            for a in sub_allocs:
                div_counts[a.main_lecturer_code] += 1
                score_sums[a.main_lecturer_code] += a.score
            sub_obj = subject_map[sub_code]
            lead_code = min(
                distinct_lecs,
                key=lambda lc: (
                    -div_counts[lc],
                    -round(score_sums[lc] / max(div_counts[lc], 1), 3),
                    -lecturer_map[lc].experience_years,
                    -_qual_rank(lecturer_map[lc].qualification),
                    lc,
                ),
            )
            _ = sub_obj  # retained for clarity

        for a in sub_allocs:
            if not a.is_locked:
                a.role = FacultyRole.MAIN if a.main_lecturer_code == lead_code else FacultyRole.CO_FACULTY

    # Summarize workload adherence
    loads_h = [solver.Value(lv) / SCALE for lv in load_vars]
    in_bounds = sum(
        1 for lec, lh in zip(lecturers, loads_h) if lec.min_workload_hours <= lh <= lec.max_workload_hours
    )
    messages.append(
        f"Allocated {len(allocations)} division-subject requirements across {len(lecturers)} lecturers "
        f"in {elapsed:.2f}s. {in_bounds}/{len(lecturers)} lecturers within configured workload limits "
        f"(range: {min(loads_h):.1f}h - {max(loads_h):.1f}h)."
    )

    return AllocationResult(
        run_id=run_id,
        status=status_name,
        objective_score=round(float(solver.ObjectiveValue()), 2),
        solve_time_sec=elapsed,
        allocations=allocations,
        messages=messages,
    )
