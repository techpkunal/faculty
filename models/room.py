"""Room and laboratory domain models."""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class RoomType(str, Enum):
    CLASSROOM = "CLASSROOM"
    COMPUTER_LAB = "COMPUTER_LAB"


class Room(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=100)
    room_type: RoomType
    capacity: int = Field(ge=1, le=500)
    department_code: Optional[str] = None
    is_available: bool = True
