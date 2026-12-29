"""Configuration helpers: weekly time-grid builder and realistic sample dataset generator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from models.division import BreakPeriod, CollegeConfig, format_hhmm, parse_hhmm
from models.timetable import TimeSlot
from modules.excel_upload import (
    SHEET_AVAILABILITY,
    SHEET_LECTURERS,
    SHEET_PREFERENCES,
    SHEET_REQUIREMENTS,
    SHEET_ROOMS,
    SHEET_SUBJECTS,
    write_sheets_to_excel,
)


def build_daily_periods(config: CollegeConfig, breaks: list[BreakPeriod]) -> list[tuple[int, int]]:
    """Build ordered (start_min, end_min) teaching periods for a single day, skipping breaks."""
    day_start = parse_hhmm(config.start_time)
    day_end = parse_hhmm(config.end_time)
    dur = config.lecture_duration_min

    sorted_breaks = sorted(
        [(parse_hhmm(b.start_time), parse_hhmm(b.end_time)) for b in breaks],
        key=lambda x: x[0],
    )

    periods: list[tuple[int, int]] = []
    cursor = day_start
    while cursor + dur <= day_end:
        slot_end = cursor + dur
        overlapping_break = None
        for b_start, b_end in sorted_breaks:
            if cursor < b_end and slot_end > b_start:
                overlapping_break = (b_start, b_end)
                break
        if overlapping_break is not None:
            cursor = max(cursor + 1, overlapping_break[1])
            continue
        periods.append((cursor, slot_end))
        cursor = slot_end
    return periods


def build_time_grid(config: CollegeConfig, breaks: list[BreakPeriod]) -> list[TimeSlot]:
    """Build the full weekly discrete TimeSlot grid."""
    daily_periods = build_daily_periods(config, breaks)
    slots: list[TimeSlot] = []
    slot_id = 0
    for d_idx, day in enumerate(config.working_days):
        for p_idx, (s_min, e_min) in enumerate(daily_periods):
            slots.append(
                TimeSlot(
                    slot_id=slot_id,
                    day=day,
                    day_index=d_idx,
                    period_index=p_idx,
                    start_time=format_hhmm(s_min),
                    end_time=format_hhmm(e_min),
                    start_min=s_min,
                    end_min=e_min,
                )
            )
            slot_id += 1
    return slots


def valid_block_starts(
    slots: list[TimeSlot],
    duration_slots: int,
    breaks: list[BreakPeriod],
) -> list[list[TimeSlot]]:
    """Return all contiguous same-day teaching slot blocks not crossing breaks or lunch."""
    break_ranges = [(parse_hhmm(b.start_time), parse_hhmm(b.end_time)) for b in breaks]
    by_day: dict[int, list[TimeSlot]] = {}
    for s in slots:
        by_day.setdefault(s.day_index, []).append(s)

    blocks: list[list[TimeSlot]] = []
    for day_idx in sorted(by_day):
        day_slots = sorted(by_day[day_idx], key=lambda x: x.period_index)
        for i in range(len(day_slots) - duration_slots + 1):
            window = day_slots[i : i + duration_slots]
            contiguous = True
            for j in range(len(window) - 1):
                cur_end = window[j].end_min
                nxt_start = window[j + 1].start_min
                if nxt_start != cur_end:
                    contiguous = False
                    break
                for b_start, b_end in break_ranges:
                    if b_start < nxt_start and b_end > cur_end:
                        contiguous = False
                        break
                if not contiguous:
                    break
            if contiguous:
                blocks.append(window)
    return blocks


def overlaps_break_or_outside(
    start_min: int,
    end_min: int,
    config: CollegeConfig,
    breaks: list[BreakPeriod],
) -> str | None:
    """Return reason string if [start_min, end_min) is outside college hours or overlaps a break."""
    c_start = parse_hhmm(config.start_time)
    c_end = parse_hhmm(config.end_time)
    if start_min < c_start or end_min > c_end:
        return f"Outside college hours ({config.start_time}-{config.end_time})."
    for b in breaks:
        b_start = parse_hhmm(b.start_time)
        b_end = parse_hhmm(b.end_time)
        if start_min < b_end and end_min > b_start:
            return f"Overlaps break '{b.name}' ({b.start_time}-{b.end_time})."
    return None


def build_sample_data_sheets() -> dict[str, list[dict[str, Any]]]:
    """Return all 6 input sheets as lists of row dicts."""
    lecturers = [
        # BCA Lecturers (16)
        {"code": "L01", "name": "Dr. Asha Sharma", "department_code": "BCA", "qualification": "PhD", "experience_years": 14, "expertise_tags": "Programming;Algorithms;DS", "min_workload_hours": 16, "max_workload_hours": 24, "email": "asha.sharma@college.edu"},
        {"code": "L02", "name": "Prof. Rohan Kulkarni", "department_code": "BCA", "qualification": "MTech", "experience_years": 9, "expertise_tags": "Programming;C;Python", "min_workload_hours": 16, "max_workload_hours": 24, "email": "rohan.k@college.edu"},
        {"code": "L03", "name": "Prof. Sneha Patil", "department_code": "BCA", "qualification": "MCA", "experience_years": 7, "expertise_tags": "Web;HTML;JavaScript", "min_workload_hours": 16, "max_workload_hours": 24, "email": "sneha.p@college.edu"},
        {"code": "L04", "name": "Prof. Vikram Deshmukh", "department_code": "BCA", "qualification": "MSc", "experience_years": 11, "expertise_tags": "Maths;Statistics;Discrete", "min_workload_hours": 16, "max_workload_hours": 24, "email": "vikram.d@college.edu"},
        {"code": "L05", "name": "Prof. Meera Joshi", "department_code": "BCA", "qualification": "MCA", "experience_years": 6, "expertise_tags": "Communication;Management;Ethics", "min_workload_hours": 16, "max_workload_hours": 24, "email": "meera.j@college.edu"},
        {"code": "L06", "name": "Dr. Amit Verma", "department_code": "BCA", "qualification": "PhD", "experience_years": 12, "expertise_tags": "DBMS;SQL;DataMining", "min_workload_hours": 16, "max_workload_hours": 24, "email": "amit.v@college.edu"},
        {"code": "L07", "name": "Prof. Kavita Nair", "department_code": "BCA", "qualification": "MTech", "experience_years": 8, "expertise_tags": "Java;OOP;SoftwareEng", "min_workload_hours": 16, "max_workload_hours": 24, "email": "kavita.n@college.edu"},
        {"code": "L08", "name": "Prof. Siddharth Rao", "department_code": "BCA", "qualification": "MCA", "experience_years": 5, "expertise_tags": "OS;Networks;Linux", "min_workload_hours": 16, "max_workload_hours": 24, "email": "siddharth.r@college.edu"},
        {"code": "L09", "name": "Prof. Priya Iyer", "department_code": "BCA", "qualification": "MSc", "experience_years": 10, "expertise_tags": "Python;DataScience;AI", "min_workload_hours": 16, "max_workload_hours": 24, "email": "priya.i@college.edu"},
        {"code": "L10", "name": "Prof. Nikhil Mehta", "department_code": "BCA", "qualification": "MCA", "experience_years": 4, "expertise_tags": "Web;Programming;Lab", "min_workload_hours": 16, "max_workload_hours": 24, "email": "nikhil.m@college.edu"},
        {"code": "L11", "name": "Prof. Ananya Banerjee", "department_code": "BCA", "qualification": "MTech", "experience_years": 9, "expertise_tags": "Cloud;Networks;Security", "min_workload_hours": 16, "max_workload_hours": 24, "email": "ananya.b@college.edu"},
        {"code": "L12", "name": "Dr. Rajesh Gupta", "department_code": "BCA", "qualification": "PhD", "experience_years": 16, "expertise_tags": "AI;ML;DataScience", "min_workload_hours": 16, "max_workload_hours": 24, "email": "rajesh.g@college.edu"},
        {"code": "L13", "name": "Prof. Pooja Chavan", "department_code": "BCA", "qualification": "MCA", "experience_years": 6, "expertise_tags": "DBMS;Java;Programming", "min_workload_hours": 16, "max_workload_hours": 24, "email": "pooja.c@college.edu"},
        {"code": "L14", "name": "Prof. Karan Malhotra", "department_code": "BCA", "qualification": "MTech", "experience_years": 7, "expertise_tags": "SoftwareEng;Testing;Agile", "min_workload_hours": 16, "max_workload_hours": 24, "email": "karan.m@college.edu"},
        {"code": "L15", "name": "Prof. Divya Menon", "department_code": "BCA", "qualification": "MSc", "experience_years": 5, "expertise_tags": "Maths;OS;Algorithms", "min_workload_hours": 16, "max_workload_hours": 24, "email": "divya.m@college.edu"},
        {"code": "L16", "name": "Prof. Tarun Kapoor", "department_code": "BCA", "qualification": "MCA", "experience_years": 8, "expertise_tags": "Web;Cloud;Python", "min_workload_hours": 16, "max_workload_hours": 24, "email": "tarun.k@college.edu"},
        # MCA Lecturers (4)
        {"code": "L17", "name": "Dr. Sunita Kulkarni", "department_code": "MCA", "qualification": "PhD", "experience_years": 15, "expertise_tags": "Algorithms;AI;ML", "min_workload_hours": 16, "max_workload_hours": 24, "email": "sunita.k@college.edu"},
        {"code": "L18", "name": "Dr. Mahesh Joshi", "department_code": "MCA", "qualification": "PhD", "experience_years": 13, "expertise_tags": "DBMS;Cloud;Distributed", "min_workload_hours": 16, "max_workload_hours": 24, "email": "mahesh.j@college.edu"},
        {"code": "L19", "name": "Prof. Neha Saxena", "department_code": "MCA", "qualification": "MTech", "experience_years": 8, "expertise_tags": "Python;Web;Security", "min_workload_hours": 16, "max_workload_hours": 24, "email": "neha.s@college.edu"},
        {"code": "L20", "name": "Prof. Arjun Shetty", "department_code": "MCA", "qualification": "MTech", "experience_years": 6, "expertise_tags": "Java;SoftwareEng;OS", "min_workload_hours": 16, "max_workload_hours": 24, "email": "arjun.s@college.edu"},
    ]

    subjects = [
        # BCA FY - Sem 1 (ODD) -> 18 hrs/div
        {"code": "BCA101", "name": "Programming in C", "department_code": "BCA", "year_code": "BCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MCA", "expertise_tag": "Programming", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA102", "name": "Discrete Mathematics", "department_code": "BCA", "year_code": "BCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MSc", "expertise_tag": "Maths", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA103", "name": "Web Fundamentals", "department_code": "BCA", "year_code": "BCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MCA", "expertise_tag": "Web", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA104", "name": "Business Communication", "department_code": "BCA", "year_code": "BCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MCA", "expertise_tag": "Communication", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA105", "name": "IT Foundations", "department_code": "BCA", "year_code": "BCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "TUTORIAL", "weekly_hours": 2, "session_duration_slots": 1, "required_qualification": "MCA", "expertise_tag": "OS", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA106L", "name": "C Programming Lab", "department_code": "BCA", "year_code": "BCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "LAB", "weekly_hours": 2, "session_duration_slots": 2, "required_qualification": "MCA", "expertise_tag": "Programming", "requires_co_faculty": True, "required_room_type": "COMPUTER_LAB"},
        {"code": "BCA107L", "name": "Web Design Lab", "department_code": "BCA", "year_code": "BCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "LAB", "weekly_hours": 2, "session_duration_slots": 2, "required_qualification": "MCA", "expertise_tag": "Web", "requires_co_faculty": False, "required_room_type": "COMPUTER_LAB"},
        # BCA SY - Sem 3 (ODD) -> 18 hrs/div
        {"code": "BCA301", "name": "Data Structures", "department_code": "BCA", "year_code": "BCA-SY", "semester_number": 3, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MCA", "expertise_tag": "Algorithms", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA302", "name": "Database Management Systems", "department_code": "BCA", "year_code": "BCA-SY", "semester_number": 3, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MCA", "expertise_tag": "DBMS", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA303", "name": "Core Java & OOP", "department_code": "BCA", "year_code": "BCA-SY", "semester_number": 3, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MCA", "expertise_tag": "Java", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA304", "name": "Operating Systems", "department_code": "BCA", "year_code": "BCA-SY", "semester_number": 3, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MCA", "expertise_tag": "OS", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA305", "name": "Software Engineering", "department_code": "BCA", "year_code": "BCA-SY", "semester_number": 3, "semester_type": "ODD", "subject_type": "TUTORIAL", "weekly_hours": 2, "session_duration_slots": 1, "required_qualification": "MCA", "expertise_tag": "SoftwareEng", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA306L", "name": "DBMS & SQL Lab", "department_code": "BCA", "year_code": "BCA-SY", "semester_number": 3, "semester_type": "ODD", "subject_type": "LAB", "weekly_hours": 2, "session_duration_slots": 2, "required_qualification": "MCA", "expertise_tag": "DBMS", "requires_co_faculty": True, "required_room_type": "COMPUTER_LAB"},
        {"code": "BCA307L", "name": "Java Programming Lab", "department_code": "BCA", "year_code": "BCA-SY", "semester_number": 3, "semester_type": "ODD", "subject_type": "LAB", "weekly_hours": 2, "session_duration_slots": 2, "required_qualification": "MCA", "expertise_tag": "Java", "requires_co_faculty": False, "required_room_type": "COMPUTER_LAB"},
        # BCA TY - Sem 5 (ODD) -> 18 hrs/div
        {"code": "BCA501", "name": "Python & Data Science", "department_code": "BCA", "year_code": "BCA-TY", "semester_number": 5, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MSc", "expertise_tag": "Python", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA502", "name": "Computer Networks", "department_code": "BCA", "year_code": "BCA-TY", "semester_number": 5, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MTech", "expertise_tag": "Networks", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA503", "name": "Artificial Intelligence", "department_code": "BCA", "year_code": "BCA-TY", "semester_number": 5, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MTech", "expertise_tag": "AI", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA504", "name": "Cloud Computing", "department_code": "BCA", "year_code": "BCA-TY", "semester_number": 5, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MTech", "expertise_tag": "Cloud", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA505", "name": "Cyber Security Basics", "department_code": "BCA", "year_code": "BCA-TY", "semester_number": 5, "semester_type": "ODD", "subject_type": "TUTORIAL", "weekly_hours": 2, "session_duration_slots": 1, "required_qualification": "MCA", "expertise_tag": "Security", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "BCA506L", "name": "Python & AI Lab", "department_code": "BCA", "year_code": "BCA-TY", "semester_number": 5, "semester_type": "ODD", "subject_type": "LAB", "weekly_hours": 2, "session_duration_slots": 2, "required_qualification": "MTech", "expertise_tag": "Python", "requires_co_faculty": True, "required_room_type": "COMPUTER_LAB"},
        {"code": "BCA507L", "name": "Cloud & Networks Lab", "department_code": "BCA", "year_code": "BCA-TY", "semester_number": 5, "semester_type": "ODD", "subject_type": "LAB", "weekly_hours": 2, "session_duration_slots": 2, "required_qualification": "MCA", "expertise_tag": "Cloud", "requires_co_faculty": False, "required_room_type": "COMPUTER_LAB"},
        # MCA FY - Sem 1 (ODD) -> 18 hrs/div
        {"code": "MCA101", "name": "Advanced Algorithms", "department_code": "MCA", "year_code": "MCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "PhD", "expertise_tag": "Algorithms", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "MCA102", "name": "Advanced DBMS", "department_code": "MCA", "year_code": "MCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "PhD", "expertise_tag": "DBMS", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "MCA103", "name": "Machine Learning", "department_code": "MCA", "year_code": "MCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MTech", "expertise_tag": "ML", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "MCA104", "name": "Distributed Systems", "department_code": "MCA", "year_code": "MCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "THEORY", "weekly_hours": 3, "session_duration_slots": 1, "required_qualification": "MTech", "expertise_tag": "Distributed", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "MCA105", "name": "Research Methodology", "department_code": "MCA", "year_code": "MCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "TUTORIAL", "weekly_hours": 2, "session_duration_slots": 1, "required_qualification": "MTech", "expertise_tag": "AI", "requires_co_faculty": False, "required_room_type": "CLASSROOM"},
        {"code": "MCA106L", "name": "ML & Python Lab", "department_code": "MCA", "year_code": "MCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "LAB", "weekly_hours": 2, "session_duration_slots": 2, "required_qualification": "MTech", "expertise_tag": "ML", "requires_co_faculty": True, "required_room_type": "COMPUTER_LAB"},
        {"code": "MCA107L", "name": "Distributed DBMS Lab", "department_code": "MCA", "year_code": "MCA-FY", "semester_number": 1, "semester_type": "ODD", "subject_type": "LAB", "weekly_hours": 2, "session_duration_slots": 2, "required_qualification": "MTech", "expertise_tag": "DBMS", "requires_co_faculty": True, "required_room_type": "COMPUTER_LAB"},
    ]

    # Rooms: 12 Classrooms + 6 Computer Labs
    rooms: list[dict[str, Any]] = []
    for i in range(1, 11):
        rooms.append({
            "code": f"CR-{100 + i}",
            "name": f"Classroom {100 + i}",
            "room_type": "CLASSROOM",
            "capacity": 65,
            "department_code": "BCA",
            "is_available": True,
        })
    for i in range(1, 3):
        rooms.append({
            "code": f"MCR-{200 + i}",
            "name": f"MCA Classroom {200 + i}",
            "room_type": "CLASSROOM",
            "capacity": 65,
            "department_code": "MCA",
            "is_available": True,
        })
    for i in range(1, 5):
        rooms.append({
            "code": f"LAB-{i}",
            "name": f"Computer Lab {i}",
            "room_type": "COMPUTER_LAB",
            "capacity": 65,
            "department_code": "BCA",
            "is_available": True,
        })
    for i in range(5, 7):
        rooms.append({
            "code": f"MLAB-{i - 4}",
            "name": f"MCA Advanced Lab {i - 4}",
            "room_type": "COMPUTER_LAB",
            "capacity": 65,
            "department_code": "MCA",
            "is_available": True,
        })

    # Preferences: align each lecturer's expertise tags with subjects (5/5 strong, 4/4 secondary)
    preferences: list[dict[str, Any]] = []
    for lec in lecturers:
        tags = {t.strip().lower() for t in lec["expertise_tags"].split(";")}
        for sub in subjects:
            same_dept = lec["department_code"] == sub["department_code"]
            if sub["expertise_tag"].lower() in tags:
                preferences.append({
                    "lecturer_code": lec["code"],
                    "subject_code": sub["code"],
                    "preference_score": 5 if same_dept else 4,
                    "expertise_level": 5 if same_dept else 4,
                })
            elif same_dept and lec["qualification"] == "PhD":
                preferences.append({
                    "lecturer_code": lec["code"],
                    "subject_code": sub["code"],
                    "preference_score": 3,
                    "expertise_level": 4,
                })

    # Availability: realistic partial unavailabilities (rest defaults to available)
    availability: list[dict[str, Any]] = [
        {"lecturer_code": "L01", "day": "Sat", "start_time": "13:30", "end_time": "15:30", "is_available": False},
        {"lecturer_code": "L04", "day": "Mon", "start_time": "08:30", "end_time": "09:30", "is_available": False},
        {"lecturer_code": "L06", "day": "Fri", "start_time": "14:30", "end_time": "15:30", "is_available": False},
        {"lecturer_code": "L12", "day": "Sat", "start_time": "13:30", "end_time": "15:30", "is_available": False},
        {"lecturer_code": "L17", "day": "Mon", "start_time": "08:30", "end_time": "09:30", "is_available": False},
    ]

    # Division Subject Requirements
    requirements: list[dict[str, Any]] = []
    year_to_divs = {
        "BCA-FY": [f"BCA-FY-{d}" for d in ["A", "B", "C", "D", "E", "F"]],
        "BCA-SY": [f"BCA-SY-{d}" for d in ["A", "B", "C", "D", "E", "F"]],
        "BCA-TY": [f"BCA-TY-{d}" for d in ["A", "B", "C", "D", "E", "F"]],
        "MCA-FY": ["MCA-FY-A", "MCA-FY-B"],
    }
    for sub in subjects:
        for div_code in year_to_divs[sub["year_code"]]:
            requirements.append({
                "division_code": div_code,
                "subject_code": sub["code"],
                "weekly_hours": sub["weekly_hours"],
                "session_duration_slots": sub["session_duration_slots"],
                "requires_co_faculty": sub["requires_co_faculty"],
            })

    return {
        SHEET_LECTURERS: lecturers,
        SHEET_SUBJECTS: subjects,
        SHEET_PREFERENCES: preferences,
        SHEET_AVAILABILITY: availability,
        SHEET_ROOMS: rooms,
        SHEET_REQUIREMENTS: requirements,
    }


def generate_sample_excel_file(
    output_path: str | Path = Path("templates") / "sample_college_data.xlsx",
) -> Path:
    return write_sheets_to_excel(build_sample_data_sheets(), output_path)
