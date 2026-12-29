"""SQLite database repository for Smart Academic Scheduler."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Optional

from database.schema import init_schema
from models.division import (
    AcademicYear,
    BreakPeriod,
    CollegeConfig,
    Department,
    Division,
    Semester,
    SemesterType,
)
from models.faculty import (
    FacultyAvailability,
    FacultyPreference,
    FacultyRole,
    Lecturer,
)
from models.room import Room
from models.subject import DivisionSubjectRequirement, Subject
from models.timetable import (
    AllocationResult,
    SubjectAllocation,
    TimetableEntry,
    TimetableResult,
)

DEFAULT_DB_PATH = Path("database") / "scheduler.db"


class Database:
    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            init_schema(conn)
        self._ensure_default_config()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _ensure_default_config(self) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT id FROM college_config WHERE id = 1").fetchone()
            if row is None:
                self._write_config(conn, CollegeConfig())
                conn.executemany(
                    "INSERT OR IGNORE INTO breaks (name, start_time, end_time) VALUES (?, ?, ?)",
                    [
                        ("Short Break", "10:30", "10:45"),
                        ("Lunch Break", "12:45", "13:30"),
                    ],
                )

    def _write_config(self, conn: sqlite3.Connection, cfg: CollegeConfig) -> None:
        conn.execute(
            """
            INSERT INTO college_config (
                id, college_name, academic_session, active_semester_type,
                working_days_json, start_time, end_time, lecture_duration_min,
                lab_duration_min, default_min_workload_hours, default_max_workload_hours,
                co_faculty_credit_ratio, max_lectures_per_day_lecturer,
                max_consecutive_slots_lecturer
            ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                college_name=excluded.college_name,
                academic_session=excluded.academic_session,
                active_semester_type=excluded.active_semester_type,
                working_days_json=excluded.working_days_json,
                start_time=excluded.start_time,
                end_time=excluded.end_time,
                lecture_duration_min=excluded.lecture_duration_min,
                lab_duration_min=excluded.lab_duration_min,
                default_min_workload_hours=excluded.default_min_workload_hours,
                default_max_workload_hours=excluded.default_max_workload_hours,
                co_faculty_credit_ratio=excluded.co_faculty_credit_ratio,
                max_lectures_per_day_lecturer=excluded.max_lectures_per_day_lecturer,
                max_consecutive_slots_lecturer=excluded.max_consecutive_slots_lecturer
            """,
            (
                cfg.college_name,
                cfg.academic_session,
                cfg.active_semester_type.value,
                json.dumps(cfg.working_days),
                cfg.start_time,
                cfg.end_time,
                cfg.lecture_duration_min,
                cfg.lab_duration_min,
                cfg.default_min_workload_hours,
                cfg.default_max_workload_hours,
                cfg.co_faculty_credit_ratio,
                cfg.max_lectures_per_day_lecturer,
                cfg.max_consecutive_slots_lecturer,
            ),
        )

    def seed_default_college_structure(self) -> None:
        """Seed editable initial college structure: BCA (FY/SY/TY, A-F) + MCA (FY, A-B)."""
        if self.list_departments():
            return
        self.upsert_department(Department(code="BCA", name="Bachelor of Computer Applications"))
        self.upsert_department(Department(code="MCA", name="Master of Computer Applications"))

        for yr_num, yr_code, yr_name, odd_sem, even_sem in [
            (1, "BCA-FY", "First Year", 1, 2),
            (2, "BCA-SY", "Second Year", 3, 4),
            (3, "BCA-TY", "Third Year", 5, 6),
        ]:
            self.upsert_academic_year(
                AcademicYear(code=yr_code, department_code="BCA", name=yr_name, year_number=yr_num)
            )
            self.upsert_semester(
                Semester(
                    code=f"{yr_code}-S{odd_sem}",
                    year_code=yr_code,
                    name=f"Semester {odd_sem}",
                    semester_number=odd_sem,
                    semester_type=SemesterType.ODD,
                    is_active=True,
                )
            )
            self.upsert_semester(
                Semester(
                    code=f"{yr_code}-S{even_sem}",
                    year_code=yr_code,
                    name=f"Semester {even_sem}",
                    semester_number=even_sem,
                    semester_type=SemesterType.EVEN,
                    is_active=False,
                )
            )
            for div in ["A", "B", "C", "D", "E", "F"]:
                self.upsert_division(
                    Division(
                        code=f"{yr_code}-{div}",
                        department_code="BCA",
                        year_code=yr_code,
                        name=div,
                        student_count=60,
                    )
                )

        self.upsert_academic_year(
            AcademicYear(code="MCA-FY", department_code="MCA", name="First Year", year_number=1)
        )
        self.upsert_semester(
            Semester(
                code="MCA-FY-S1",
                year_code="MCA-FY",
                name="Semester 1",
                semester_number=1,
                semester_type=SemesterType.ODD,
                is_active=True,
            )
        )
        self.upsert_semester(
            Semester(
                code="MCA-FY-S2",
                year_code="MCA-FY",
                name="Semester 2",
                semester_number=2,
                semester_type=SemesterType.EVEN,
                is_active=False,
            )
        )
        for div in ["A", "B"]:
            self.upsert_division(
                Division(
                    code=f"MCA-FY-{div}",
                    department_code="MCA",
                    year_code="MCA-FY",
                    name=div,
                    student_count=60,
                )
            )

    # ---------- College Config & Breaks ----------

    def get_config(self) -> CollegeConfig:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM college_config WHERE id = 1").fetchone()
            return CollegeConfig(
                college_name=row["college_name"],
                academic_session=row["academic_session"],
                active_semester_type=SemesterType(row["active_semester_type"]),
                working_days=json.loads(row["working_days_json"]),
                start_time=row["start_time"],
                end_time=row["end_time"],
                lecture_duration_min=row["lecture_duration_min"],
                lab_duration_min=row["lab_duration_min"],
                default_min_workload_hours=row["default_min_workload_hours"],
                default_max_workload_hours=row["default_max_workload_hours"],
                co_faculty_credit_ratio=row["co_faculty_credit_ratio"],
                max_lectures_per_day_lecturer=row["max_lectures_per_day_lecturer"],
                max_consecutive_slots_lecturer=row["max_consecutive_slots_lecturer"],
            )

    def save_config(self, cfg: CollegeConfig) -> None:
        with self._connect() as conn:
            self._write_config(conn, cfg)

    def list_breaks(self) -> list[BreakPeriod]:
        with self._connect() as conn:
            rows = conn.execute("SELECT name, start_time, end_time FROM breaks ORDER BY start_time").fetchall()
            return [BreakPeriod(**dict(r)) for r in rows]

    def replace_breaks(self, breaks: list[BreakPeriod]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM breaks")
            conn.executemany(
                "INSERT INTO breaks (name, start_time, end_time) VALUES (?, ?, ?)",
                [(b.name, b.start_time, b.end_time) for b in breaks],
            )

    def upsert_break(self, br: BreakPeriod) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO breaks (name, start_time, end_time) VALUES (?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET start_time=excluded.start_time, end_time=excluded.end_time",
                (br.name, br.start_time, br.end_time),
            )

    def delete_break(self, name: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM breaks WHERE name = ?", (name,))

    # ---------- Departments / Years / Semesters / Divisions ----------

    def list_departments(self) -> list[Department]:
        with self._connect() as conn:
            rows = conn.execute("SELECT code, name FROM departments ORDER BY code").fetchall()
            return [Department(**dict(r)) for r in rows]

    def upsert_department(self, dept: Department) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO departments (code, name) VALUES (?, ?) "
                "ON CONFLICT(code) DO UPDATE SET name=excluded.name",
                (dept.code, dept.name),
            )

    def delete_department(self, code: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM departments WHERE code = ?", (code,))

    def list_academic_years(self, department_code: Optional[str] = None) -> list[AcademicYear]:
        with self._connect() as conn:
            if department_code:
                rows = conn.execute(
                    "SELECT * FROM academic_years WHERE department_code = ? ORDER BY year_number, code",
                    (department_code,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM academic_years ORDER BY department_code, year_number").fetchall()
            return [AcademicYear(**dict(r)) for r in rows]

    def upsert_academic_year(self, yr: AcademicYear) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO academic_years (code, department_code, name, year_number) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(code) DO UPDATE SET department_code=excluded.department_code, "
                "name=excluded.name, year_number=excluded.year_number",
                (yr.code, yr.department_code, yr.name, yr.year_number),
            )

    def delete_academic_year(self, code: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM academic_years WHERE code = ?", (code,))

    def list_semesters(self, year_code: Optional[str] = None) -> list[Semester]:
        with self._connect() as conn:
            if year_code:
                rows = conn.execute(
                    "SELECT * FROM semesters WHERE year_code = ? ORDER BY semester_number",
                    (year_code,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM semesters ORDER BY year_code, semester_number").fetchall()
            return [
                Semester(
                    code=r["code"],
                    year_code=r["year_code"],
                    name=r["name"],
                    semester_number=r["semester_number"],
                    semester_type=SemesterType(r["semester_type"]),
                    is_active=bool(r["is_active"]),
                )
                for r in rows
            ]

    def upsert_semester(self, sem: Semester) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO semesters (code, year_code, name, semester_number, semester_type, is_active) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(code) DO UPDATE SET year_code=excluded.year_code, "
                "name=excluded.name, semester_number=excluded.semester_number, "
                "semester_type=excluded.semester_type, is_active=excluded.is_active",
                (sem.code, sem.year_code, sem.name, sem.semester_number, sem.semester_type.value, int(sem.is_active)),
            )

    def delete_semester(self, code: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM semesters WHERE code = ?", (code,))

    def list_divisions(self, department_code: Optional[str] = None, year_code: Optional[str] = None) -> list[Division]:
        with self._connect() as conn:
            query = "SELECT * FROM divisions WHERE 1=1"
            params: list[str] = []
            if department_code:
                query += " AND department_code = ?"
                params.append(department_code)
            if year_code:
                query += " AND year_code = ?"
                params.append(year_code)
            query += " ORDER BY department_code, year_code, name"
            rows = conn.execute(query, params).fetchall()
            return [Division(**dict(r)) for r in rows]

    def upsert_division(self, div: Division) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO divisions (code, department_code, year_code, name, student_count) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(code) DO UPDATE SET department_code=excluded.department_code, "
                "year_code=excluded.year_code, name=excluded.name, student_count=excluded.student_count",
                (div.code, div.department_code, div.year_code, div.name, div.student_count),
            )

    def delete_division(self, code: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM divisions WHERE code = ?", (code,))

    # ---------- Rooms ----------

    def list_rooms(self) -> list[Room]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM rooms ORDER BY room_type, code").fetchall()
            return [
                Room(
                    code=r["code"],
                    name=r["name"],
                    room_type=r["room_type"],
                    capacity=r["capacity"],
                    department_code=r["department_code"],
                    is_available=bool(r["is_available"]),
                )
                for r in rows
            ]

    def upsert_room(self, room: Room) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO rooms (code, name, room_type, capacity, department_code, is_available) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(code) DO UPDATE SET name=excluded.name, "
                "room_type=excluded.room_type, capacity=excluded.capacity, "
                "department_code=excluded.department_code, is_available=excluded.is_available",
                (room.code, room.name, room.room_type.value, room.capacity, room.department_code, int(room.is_available)),
            )

    def replace_rooms(self, rooms: list[Room]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM rooms")
            conn.executemany(
                "INSERT INTO rooms (code, name, room_type, capacity, department_code, is_available) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(r.code, r.name, r.room_type.value, r.capacity, r.department_code, int(r.is_available)) for r in rooms],
            )

    def delete_room(self, code: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM rooms WHERE code = ?", (code,))

    # ---------- Lecturers, Subjects, Preferences, Availability, Requirements ----------

    def list_lecturers(self) -> list[Lecturer]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM lecturers ORDER BY department_code, code").fetchall()
            return [
                Lecturer(
                    code=r["code"],
                    name=r["name"],
                    department_code=r["department_code"],
                    qualification=r["qualification"],
                    experience_years=r["experience_years"],
                    expertise_tags=json.loads(r["expertise_tags_json"]),
                    min_workload_hours=r["min_workload_hours"],
                    max_workload_hours=r["max_workload_hours"],
                    email=r["email"],
                )
                for r in rows
            ]

    def replace_lecturers(self, lecturers: list[Lecturer]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM lecturers")
            conn.executemany(
                "INSERT INTO lecturers (code, name, department_code, qualification, experience_years, "
                "expertise_tags_json, min_workload_hours, max_workload_hours, email) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        l.code, l.name, l.department_code, l.qualification, l.experience_years,
                        json.dumps(l.expertise_tags), l.min_workload_hours, l.max_workload_hours, l.email,
                    )
                    for l in lecturers
                ],
            )

    def list_subjects(self) -> list[Subject]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM subjects ORDER BY department_code, semester_number, code").fetchall()
            return [
                Subject(
                    code=r["code"],
                    name=r["name"],
                    department_code=r["department_code"],
                    year_code=r["year_code"],
                    semester_number=r["semester_number"],
                    semester_type=r["semester_type"],
                    subject_type=r["subject_type"],
                    weekly_hours=r["weekly_hours"],
                    session_duration_slots=r["session_duration_slots"],
                    required_qualification=r["required_qualification"],
                    expertise_tag=r["expertise_tag"],
                    requires_co_faculty=bool(r["requires_co_faculty"]),
                    required_room_type=r["required_room_type"],
                )
                for r in rows
            ]

    def replace_subjects(self, subjects: list[Subject]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM subjects")
            conn.executemany(
                "INSERT INTO subjects (code, name, department_code, year_code, semester_number, "
                "semester_type, subject_type, weekly_hours, session_duration_slots, "
                "required_qualification, expertise_tag, requires_co_faculty, required_room_type) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        s.code, s.name, s.department_code, s.year_code, s.semester_number,
                        s.semester_type.value, s.subject_type.value, s.weekly_hours,
                        s.session_duration_slots, s.required_qualification, s.expertise_tag,
                        int(s.requires_co_faculty), s.required_room_type.value,
                    )
                    for s in subjects
                ],
            )

    def list_preferences(self) -> list[FacultyPreference]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM faculty_preferences ORDER BY lecturer_code, subject_code").fetchall()
            return [FacultyPreference(**dict(r)) for r in rows]

    def replace_preferences(self, prefs: list[FacultyPreference]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM faculty_preferences")
            conn.executemany(
                "INSERT INTO faculty_preferences (lecturer_code, subject_code, preference_score, expertise_level) "
                "VALUES (?, ?, ?, ?)",
                [(p.lecturer_code, p.subject_code, p.preference_score, p.expertise_level) for p in prefs],
            )

    def list_availability(self) -> list[FacultyAvailability]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT lecturer_code, day, start_time, end_time, is_available FROM faculty_availability "
                "ORDER BY lecturer_code, day, start_time"
            ).fetchall()
            return [
                FacultyAvailability(
                    lecturer_code=r["lecturer_code"],
                    day=r["day"],
                    start_time=r["start_time"],
                    end_time=r["end_time"],
                    is_available=bool(r["is_available"]),
                )
                for r in rows
            ]

    def replace_availability(self, items: list[FacultyAvailability]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM faculty_availability")
            conn.executemany(
                "INSERT INTO faculty_availability (lecturer_code, day, start_time, end_time, is_available) "
                "VALUES (?, ?, ?, ?, ?)",
                [(a.lecturer_code, a.day, a.start_time, a.end_time, int(a.is_available)) for a in items],
            )

    def list_requirements(self) -> list[DivisionSubjectRequirement]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM division_subject_requirements ORDER BY division_code, subject_code"
            ).fetchall()
            return [
                DivisionSubjectRequirement(
                    division_code=r["division_code"],
                    subject_code=r["subject_code"],
                    weekly_hours=r["weekly_hours"],
                    session_duration_slots=r["session_duration_slots"],
                    requires_co_faculty=bool(r["requires_co_faculty"]),
                )
                for r in rows
            ]

    def replace_requirements(self, reqs: list[DivisionSubjectRequirement]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM division_subject_requirements")
            conn.executemany(
                "INSERT INTO division_subject_requirements "
                "(division_code, subject_code, weekly_hours, session_duration_slots, requires_co_faculty) "
                "VALUES (?, ?, ?, ?, ?)",
                [(r.division_code, r.subject_code, r.weekly_hours, r.session_duration_slots, int(r.requires_co_faculty)) for r in reqs],
            )

    # ---------- Stage 1: Allocations ----------

    def save_allocation_result(self, result: AllocationResult) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO allocation_runs (run_id, created_at, status, objective_score, solve_time_sec, messages_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (result.run_id, result.created_at, result.status, result.objective_score, result.solve_time_sec, json.dumps(result.messages)),
            )
            conn.execute("DELETE FROM allocations")
            conn.executemany(
                "INSERT INTO allocations (division_code, subject_code, main_lecturer_code, role, co_lecturer_code, "
                "weekly_hours, session_duration_slots, requires_co_faculty, score, is_locked, run_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        a.division_code, a.subject_code, a.main_lecturer_code, a.role.value,
                        a.co_lecturer_code, a.weekly_hours, a.session_duration_slots,
                        int(a.requires_co_faculty), a.score, int(a.is_locked), result.run_id,
                    )
                    for a in result.allocations
                ],
            )

    def upsert_allocation(self, alloc: SubjectAllocation) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO allocations (division_code, subject_code, main_lecturer_code, role, co_lecturer_code, "
                "weekly_hours, session_duration_slots, requires_co_faculty, score, is_locked, run_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(division_code, subject_code) DO UPDATE SET main_lecturer_code=excluded.main_lecturer_code, "
                "role=excluded.role, co_lecturer_code=excluded.co_lecturer_code, weekly_hours=excluded.weekly_hours, "
                "session_duration_slots=excluded.session_duration_slots, requires_co_faculty=excluded.requires_co_faculty, "
                "score=excluded.score, is_locked=excluded.is_locked, run_id=excluded.run_id",
                (
                    alloc.division_code, alloc.subject_code, alloc.main_lecturer_code, alloc.role.value,
                    alloc.co_lecturer_code, alloc.weekly_hours, alloc.session_duration_slots,
                    int(alloc.requires_co_faculty), alloc.score, int(alloc.is_locked), alloc.run_id,
                ),
            )

    def list_allocations(self) -> list[SubjectAllocation]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM allocations ORDER BY division_code, subject_code").fetchall()
            return [
                SubjectAllocation(
                    division_code=r["division_code"],
                    subject_code=r["subject_code"],
                    main_lecturer_code=r["main_lecturer_code"],
                    role=FacultyRole(r["role"]) if r["role"] else FacultyRole.MAIN,
                    co_lecturer_code=r["co_lecturer_code"],
                    weekly_hours=r["weekly_hours"],
                    session_duration_slots=r["session_duration_slots"],
                    requires_co_faculty=bool(r["requires_co_faculty"]),
                    score=r["score"],
                    is_locked=bool(r["is_locked"]),
                    run_id=r["run_id"],
                )
                for r in rows
            ]

    def get_latest_allocation_run(self) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM allocation_runs ORDER BY created_at DESC LIMIT 1").fetchone()
            if row is None:
                return None
            return {
                "run_id": row["run_id"],
                "created_at": row["created_at"],
                "status": row["status"],
                "objective_score": row["objective_score"],
                "solve_time_sec": row["solve_time_sec"],
                "messages": json.loads(row["messages_json"]),
            }

    # ---------- Stage 2: Timetables ----------

    def save_timetable_result(self, result: TimetableResult) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO timetable_runs (run_id, allocation_run_id, created_at, status, solve_time_sec, messages_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (result.run_id, result.allocation_run_id, result.created_at, result.status, result.solve_time_sec, json.dumps(result.messages)),
            )
            conn.execute("DELETE FROM timetable_entries")
            conn.executemany(
                "INSERT INTO timetable_entries (run_id, division_code, subject_code, main_lecturer_code, role, "
                "co_lecturer_code, room_code, day, day_index, period_index, start_time, end_time, "
                "duration_slots, session_number) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        result.run_id, e.division_code, e.subject_code, e.main_lecturer_code, e.role.value,
                        e.co_lecturer_code, e.room_code, e.day, e.day_index, e.period_index,
                        e.start_time, e.end_time, e.duration_slots, e.session_number,
                    )
                    for e in result.entries
                ],
            )

    def list_timetable_entries(self) -> list[TimetableEntry]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM timetable_entries ORDER BY division_code, day_index, period_index"
            ).fetchall()
            return [
                TimetableEntry(
                    division_code=r["division_code"],
                    subject_code=r["subject_code"],
                    main_lecturer_code=r["main_lecturer_code"],
                    role=FacultyRole(r["role"]) if r["role"] else FacultyRole.MAIN,
                    co_lecturer_code=r["co_lecturer_code"],
                    room_code=r["room_code"],
                    day=r["day"],
                    day_index=r["day_index"],
                    period_index=r["period_index"],
                    start_time=r["start_time"],
                    end_time=r["end_time"],
                    duration_slots=r["duration_slots"],
                    session_number=r["session_number"],
                    run_id=r["run_id"],
                )
                for r in rows
            ]

    def get_latest_timetable_run(self) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM timetable_runs ORDER BY created_at DESC LIMIT 1").fetchone()
            if row is None:
                return None
            return {
                "run_id": row["run_id"],
                "allocation_run_id": row["allocation_run_id"],
                "created_at": row["created_at"],
                "status": row["status"],
                "solve_time_sec": row["solve_time_sec"],
                "messages": json.loads(row["messages_json"]),
            }

    def get_counts(self) -> dict[str, int]:
        tables = [
            "departments", "academic_years", "semesters", "divisions", "rooms",
            "lecturers", "subjects", "faculty_preferences", "faculty_availability",
            "division_subject_requirements", "allocations", "timetable_entries",
        ]
        with self._connect() as conn:
            return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
