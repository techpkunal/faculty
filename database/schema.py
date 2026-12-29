"""SQLite DDL schema and lightweight migration helpers."""

from __future__ import annotations

import sqlite3

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS college_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    college_name TEXT NOT NULL,
    academic_session TEXT NOT NULL,
    active_semester_type TEXT NOT NULL,
    working_days_json TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    lecture_duration_min INTEGER NOT NULL,
    lab_duration_min INTEGER NOT NULL,
    default_min_workload_hours REAL NOT NULL,
    default_max_workload_hours REAL NOT NULL,
    co_faculty_credit_ratio REAL NOT NULL DEFAULT 1.0,
    max_lectures_per_day_lecturer INTEGER NOT NULL DEFAULT 5,
    max_consecutive_slots_lecturer INTEGER NOT NULL DEFAULT 3
);

CREATE TABLE IF NOT EXISTS breaks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS departments (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS academic_years (
    code TEXT PRIMARY KEY,
    department_code TEXT NOT NULL,
    name TEXT NOT NULL,
    year_number INTEGER NOT NULL,
    FOREIGN KEY (department_code) REFERENCES departments(code) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS semesters (
    code TEXT PRIMARY KEY,
    year_code TEXT NOT NULL,
    name TEXT NOT NULL,
    semester_number INTEGER NOT NULL,
    semester_type TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (year_code) REFERENCES academic_years(code) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS divisions (
    code TEXT PRIMARY KEY,
    department_code TEXT NOT NULL,
    year_code TEXT NOT NULL,
    name TEXT NOT NULL,
    student_count INTEGER NOT NULL DEFAULT 60,
    FOREIGN KEY (department_code) REFERENCES departments(code) ON DELETE CASCADE,
    FOREIGN KEY (year_code) REFERENCES academic_years(code) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS rooms (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    room_type TEXT NOT NULL,
    capacity INTEGER NOT NULL,
    department_code TEXT,
    is_available INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS lecturers (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    department_code TEXT NOT NULL,
    qualification TEXT NOT NULL,
    experience_years REAL NOT NULL,
    expertise_tags_json TEXT NOT NULL,
    min_workload_hours REAL NOT NULL,
    max_workload_hours REAL NOT NULL,
    email TEXT
);

CREATE TABLE IF NOT EXISTS subjects (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    department_code TEXT NOT NULL,
    year_code TEXT NOT NULL,
    semester_number INTEGER NOT NULL,
    semester_type TEXT NOT NULL,
    subject_type TEXT NOT NULL,
    weekly_hours INTEGER NOT NULL,
    session_duration_slots INTEGER NOT NULL,
    required_qualification TEXT NOT NULL,
    expertise_tag TEXT NOT NULL,
    requires_co_faculty INTEGER NOT NULL DEFAULT 0,
    required_room_type TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS faculty_preferences (
    lecturer_code TEXT NOT NULL,
    subject_code TEXT NOT NULL,
    preference_score INTEGER NOT NULL,
    expertise_level INTEGER NOT NULL,
    PRIMARY KEY (lecturer_code, subject_code)
);

CREATE TABLE IF NOT EXISTS faculty_availability (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lecturer_code TEXT NOT NULL,
    day TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    is_available INTEGER NOT NULL DEFAULT 1,
    UNIQUE (lecturer_code, day, start_time, end_time)
);

CREATE TABLE IF NOT EXISTS division_subject_requirements (
    division_code TEXT NOT NULL,
    subject_code TEXT NOT NULL,
    weekly_hours INTEGER NOT NULL,
    session_duration_slots INTEGER NOT NULL,
    requires_co_faculty INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (division_code, subject_code)
);

CREATE TABLE IF NOT EXISTS allocation_runs (
    run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    objective_score REAL NOT NULL,
    solve_time_sec REAL NOT NULL,
    messages_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS allocations (
    division_code TEXT NOT NULL,
    subject_code TEXT NOT NULL,
    main_lecturer_code TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'MAIN',
    co_lecturer_code TEXT,
    weekly_hours INTEGER NOT NULL,
    session_duration_slots INTEGER NOT NULL,
    requires_co_faculty INTEGER NOT NULL DEFAULT 0,
    score REAL NOT NULL DEFAULT 0,
    is_locked INTEGER NOT NULL DEFAULT 0,
    run_id TEXT,
    PRIMARY KEY (division_code, subject_code)
);

CREATE TABLE IF NOT EXISTS timetable_runs (
    run_id TEXT PRIMARY KEY,
    allocation_run_id TEXT,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    solve_time_sec REAL NOT NULL,
    messages_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS timetable_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    division_code TEXT NOT NULL,
    subject_code TEXT NOT NULL,
    main_lecturer_code TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'MAIN',
    co_lecturer_code TEXT,
    room_code TEXT NOT NULL,
    day TEXT NOT NULL,
    day_index INTEGER NOT NULL,
    period_index INTEGER NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    duration_slots INTEGER NOT NULL,
    session_number INTEGER NOT NULL
);
"""


def init_schema(conn: sqlite3.Connection) -> None:
    """Create all tables if missing and apply safe forward column migrations."""
    conn.executescript(SCHEMA_SQL)
    for tbl in ("allocations", "timetable_entries"):
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
        if "role" not in cols:
            conn.execute(f"ALTER TABLE {tbl} ADD COLUMN role TEXT NOT NULL DEFAULT 'MAIN'")
