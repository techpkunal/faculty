"""College structure, calendar, division, and configuration models."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, field_validator, model_validator

VALID_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DAY_ALIASES = {
    "monday": "Mon", "mon": "Mon",
    "tuesday": "Tue", "tue": "Tue",
    "wednesday": "Wed", "wed": "Wed",
    "thursday": "Thu", "thu": "Thu",
    "friday": "Fri", "fri": "Fri",
    "saturday": "Sat", "sat": "Sat",
    "sunday": "Sun", "sun": "Sun",
}


def normalize_day(value: str) -> str:
    key = str(value).strip().lower()
    if key in DAY_ALIASES:
        return DAY_ALIASES[key]
    raise ValueError(f"Invalid day '{value}'. Expected one of {VALID_DAYS}.")


def parse_hhmm(value: str) -> int:
    """Convert HH:MM (24-hour) string to minutes since midnight."""
    text = str(value).strip()
    parts = text.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time '{value}'. Use HH:MM (24-hour format).")
    try:
        hh, mm = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(f"Invalid time '{value}'. Hours and minutes must be integers.") from exc
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"Time '{value}' out of range (00:00-23:59).")
    return hh * 60 + mm


def format_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


class SemesterType(str, Enum):
    ODD = "ODD"
    EVEN = "EVEN"


class Department(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)


class AcademicYear(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    department_code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    year_number: int = Field(ge=1, le=6)


class Semester(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    year_code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    semester_number: int = Field(ge=1, le=12)
    semester_type: SemesterType
    is_active: bool = True


class Division(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    department_code: str = Field(min_length=1, max_length=20)
    year_code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=20)
    student_count: int = Field(default=60, ge=1, le=300)


class BreakPeriod(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    start_time: str
    end_time: str

    @model_validator(mode="after")
    def validate_times(self) -> "BreakPeriod":
        s = parse_hhmm(self.start_time)
        e = parse_hhmm(self.end_time)
        if e <= s:
            raise ValueError(f"Break '{self.name}' end_time must be after start_time.")
        self.start_time = format_hhmm(s)
        self.end_time = format_hhmm(e)
        return self


class CollegeConfig(BaseModel):
    college_name: str = Field(default="Smart Academic College", min_length=1)
    academic_session: str = Field(default="2026-27", min_length=1)
    active_semester_type: SemesterType = SemesterType.ODD
    working_days: list[str] = Field(default_factory=lambda: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"])
    start_time: str = "08:30"
    end_time: str = "15:30"
    lecture_duration_min: int = Field(default=60, ge=30, le=120)
    lab_duration_min: int = Field(default=120, ge=60, le=240)
    default_min_workload_hours: float = Field(default=16.0, ge=0, le=60)
    default_max_workload_hours: float = Field(default=24.0, ge=1, le=60)
    co_faculty_credit_ratio: float = Field(default=1.0, gt=0.0, le=1.0)
    max_lectures_per_day_lecturer: int = Field(default=5, ge=1, le=12)
    max_consecutive_slots_lecturer: int = Field(default=3, ge=1, le=8)

    @field_validator("working_days")
    @classmethod
    def check_days(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("At least one working day is required.")
        normalized = [normalize_day(d) for d in v]
        if len(set(normalized)) != len(normalized):
            raise ValueError("Duplicate working days provided.")
        return normalized

    @model_validator(mode="after")
    def validate_config(self) -> "CollegeConfig":
        s = parse_hhmm(self.start_time)
        e = parse_hhmm(self.end_time)
        if e <= s:
            raise ValueError("College end_time must be after start_time.")
        self.start_time = format_hhmm(s)
        self.end_time = format_hhmm(e)
        if self.default_max_workload_hours < self.default_min_workload_hours:
            raise ValueError("default_max_workload_hours cannot be less than default_min_workload_hours.")
        if self.lab_duration_min % self.lecture_duration_min != 0:
            raise ValueError("lab_duration_min must be an exact multiple of lecture_duration_min.")
        return self
