"""Allocation, timetable, conflict, and validation domain models."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

from models.faculty import FacultyRole


class ConflictSeverity(str, Enum):
    CRITICAL = "CRITICAL"
    WARNING = "WARNING"


class ConflictType(str, Enum):
    LECTURER_DOUBLE_BOOKED = "LECTURER_DOUBLE_BOOKED"
    DIVISION_DOUBLE_BOOKED = "DIVISION_DOUBLE_BOOKED"
    ROOM_DOUBLE_BOOKED = "ROOM_DOUBLE_BOOKED"
    OUTSIDE_HOURS_OR_BREAK = "OUTSIDE_HOURS_OR_BREAK"
    MISSING_REQUIRED_SESSION = "MISSING_REQUIRED_SESSION"
    WORKLOAD_VIOLATION = "WORKLOAD_VIOLATION"
    FACULTY_UNAVAILABLE = "FACULTY_UNAVAILABLE"
    ROOM_TYPE_MISMATCH = "ROOM_TYPE_MISMATCH"


class SubjectAllocation(BaseModel):
    division_code: str
    subject_code: str
    main_lecturer_code: str
    role: FacultyRole = FacultyRole.MAIN  # Role of primary teacher (MAIN vs split CO_FACULTY)
    co_lecturer_code: Optional[str] = None  # Optional simultaneous joint/lab co-faculty
    weekly_hours: int
    session_duration_slots: int = 1
    requires_co_faculty: bool = False
    score: float = 0.0
    is_locked: bool = False
    run_id: Optional[str] = None


class AllocationResult(BaseModel):
    run_id: str
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    status: str  # OPTIMAL, FEASIBLE, INFEASIBLE
    objective_score: float = 0.0
    solve_time_sec: float = 0.0
    allocations: list[SubjectAllocation] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)


class TimeSlot(BaseModel):
    slot_id: int
    day: str
    day_index: int
    period_index: int
    start_time: str
    end_time: str
    start_min: int
    end_min: int


class TimetableEntry(BaseModel):
    division_code: str
    subject_code: str
    main_lecturer_code: str
    role: FacultyRole = FacultyRole.MAIN
    co_lecturer_code: Optional[str] = None
    room_code: str
    day: str
    day_index: int
    period_index: int
    start_time: str
    end_time: str
    duration_slots: int = 1
    session_number: int = 1
    run_id: Optional[str] = None


class TimetableResult(BaseModel):
    run_id: str
    allocation_run_id: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    status: str
    solve_time_sec: float = 0.0
    entries: list[TimetableEntry] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)


class ConflictItem(BaseModel):
    conflict_type: ConflictType
    severity: ConflictSeverity
    description: str
    day: Optional[str] = None
    time_range: Optional[str] = None
    entity: Optional[str] = None


class ValidationErrorItem(BaseModel):
    sheet: str
    row: int
    field: str
    error: str
