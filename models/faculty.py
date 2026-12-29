"""Faculty, preference, availability, and workload domain models."""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from models.division import format_hhmm, normalize_day, parse_hhmm


class FacultyRole(str, Enum):
    MAIN = "MAIN"
    CO_FACULTY = "CO_FACULTY"


class Lecturer(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=120)
    department_code: str = Field(min_length=1, max_length=20)
    qualification: str = Field(min_length=1, max_length=60)
    experience_years: float = Field(ge=0, le=50)
    expertise_tags: list[str] = Field(default_factory=list)
    min_workload_hours: float = Field(default=16.0, ge=0, le=60)
    max_workload_hours: float = Field(default=24.0, ge=1, le=60)
    email: Optional[str] = None

    @model_validator(mode="after")
    def check_limits(self) -> "Lecturer":
        if self.max_workload_hours < self.min_workload_hours:
            raise ValueError(f"Lecturer '{self.code}': max_workload_hours < min_workload_hours.")
        return self


class FacultyPreference(BaseModel):
    lecturer_code: str = Field(min_length=1, max_length=30)
    subject_code: str = Field(min_length=1, max_length=30)
    preference_score: int = Field(ge=1, le=5)
    expertise_level: int = Field(default=3, ge=1, le=5)


class FacultyAvailability(BaseModel):
    lecturer_code: str = Field(min_length=1, max_length=30)
    day: str
    start_time: str
    end_time: str
    is_available: bool = True

    @field_validator("day")
    @classmethod
    def check_day(cls, v: str) -> str:
        return normalize_day(v)

    @model_validator(mode="after")
    def check_times(self) -> "FacultyAvailability":
        s = parse_hhmm(self.start_time)
        e = parse_hhmm(self.end_time)
        if e <= s:
            raise ValueError("Availability end_time must be after start_time.")
        self.start_time = format_hhmm(s)
        self.end_time = format_hhmm(e)
        return self


class LecturerWorkload(BaseModel):
    lecturer_code: str
    lecturer_name: str
    department_code: str
    main_hours: float
    co_faculty_hours: float
    total_hours: float
    min_limit: float
    max_limit: float
    status: str  # WITHIN_LIMIT, UNDERLOAD, OVERLOAD
    assigned_count: int
    divisions_covered: int
