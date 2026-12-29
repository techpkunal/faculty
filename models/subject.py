"""Subject and division subject requirement domain models."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, model_validator

from models.division import SemesterType
from models.room import RoomType


class SubjectType(str, Enum):
    THEORY = "THEORY"
    LAB = "LAB"
    TUTORIAL = "TUTORIAL"


class Subject(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=120)
    department_code: str = Field(min_length=1, max_length=20)
    year_code: str = Field(min_length=1, max_length=20)
    semester_number: int = Field(ge=1, le=12)
    semester_type: SemesterType
    subject_type: SubjectType
    weekly_hours: int = Field(ge=1, le=12)
    session_duration_slots: int = Field(default=1, ge=1, le=4)
    required_qualification: str = Field(default="MCA")
    expertise_tag: str = Field(default="Core")
    requires_co_faculty: bool = False
    required_room_type: RoomType = RoomType.CLASSROOM

    @model_validator(mode="after")
    def check_duration(self) -> "Subject":
        if self.weekly_hours % self.session_duration_slots != 0:
            raise ValueError(
                f"Subject '{self.code}': weekly_hours ({self.weekly_hours}) must be divisible by "
                f"session_duration_slots ({self.session_duration_slots})."
            )
        return self


class DivisionSubjectRequirement(BaseModel):
    division_code: str = Field(min_length=1, max_length=40)
    subject_code: str = Field(min_length=1, max_length=30)
    weekly_hours: int = Field(ge=1, le=12)
    session_duration_slots: int = Field(default=1, ge=1, le=4)
    requires_co_faculty: bool = False

    @model_validator(mode="after")
    def check_hours(self) -> "DivisionSubjectRequirement":
        if self.weekly_hours % self.session_duration_slots != 0:
            raise ValueError(
                f"Requirement ({self.division_code}, {self.subject_code}): weekly_hours ({self.weekly_hours}) "
                f"must be divisible by session_duration_slots ({self.session_duration_slots})."
            )
        return self
