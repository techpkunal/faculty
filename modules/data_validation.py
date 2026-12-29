"""Strict Pydantic v2 + cross-sheet referential data validation (pre-save)."""

from __future__ import annotations

from typing import Any

import pandas as pd
from pydantic import ValidationError

from models.division import Division, SemesterType
from models.faculty import FacultyAvailability, FacultyPreference, Lecturer
from models.room import Room, RoomType
from models.subject import DivisionSubjectRequirement, Subject, SubjectType
from models.timetable import ValidationErrorItem
from modules.excel_upload import (
    SHEET_AVAILABILITY,
    SHEET_LECTURERS,
    SHEET_PREFERENCES,
    SHEET_REQUIREMENTS,
    SHEET_ROOMS,
    SHEET_SUBJECTS,
    TEMPLATE_COLUMNS,
)


def _clean_str(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    text = str(val).strip()
    if text.endswith(".0") and text[:-2].isdigit():
        return text[:-2]
    return text


def _clean_bool(val: Any, default: bool = False) -> bool:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    if isinstance(val, bool):
        return val
    text = str(val).strip().lower()
    if text in {"true", "yes", "y", "1"}:
        return True
    if text in {"false", "no", "n", "0"}:
        return False
    raise ValueError(f"Invalid boolean value '{val}'. Use TRUE/FALSE or YES/NO.")


def _clean_optional_str(val: Any) -> str | None:
    s = _clean_str(val)
    return s if s else None


def _check_required_columns(sheet: str, df: pd.DataFrame) -> list[ValidationErrorItem]:
    required = set(TEMPLATE_COLUMNS[sheet])
    if sheet == SHEET_ROOMS:
        required.discard("department_code")
    if sheet == SHEET_LECTURERS:
        required.discard("email")
    missing = sorted(required - {str(c).strip() for c in df.columns})
    return [
        ValidationErrorItem(sheet=sheet, row=1, field=col, error=f"Missing required column '{col}'.")
        for col in missing
    ]


def validate_sheet_dataframes(
    sheets: dict[str, pd.DataFrame],
    existing_divisions: list[Division] | None = None,
    existing_department_codes: set[str] | None = None,
    existing_lecturer_codes: set[str] | None = None,
    existing_subject_codes: set[str] | None = None,
) -> tuple[dict[str, list[Any]], list[ValidationErrorItem]]:
    """Validate uploaded DataFrames before saving to SQLite.

    Returns `(parsed_entities, errors)`. Never persist if `errors` is non-empty.
    """
    parsed: dict[str, list[Any]] = {
        SHEET_LECTURERS: [],
        SHEET_SUBJECTS: [],
        SHEET_PREFERENCES: [],
        SHEET_AVAILABILITY: [],
        SHEET_ROOMS: [],
        SHEET_REQUIREMENTS: [],
    }
    errors: list[ValidationErrorItem] = []

    def _add_pydantic_errors(sheet: str, row_num: int, exc: ValidationError) -> None:
        for err in exc.errors():
            field = ".".join(str(x) for x in err.get("loc", [])) or "row"
            errors.append(ValidationErrorItem(sheet=sheet, row=row_num, field=field, error=err["msg"]))

    # 1. Lecturers
    if SHEET_LECTURERS in sheets:
        df = sheets[SHEET_LECTURERS].copy()
        df.columns = [str(c).strip() for c in df.columns]
        errors.extend(_check_required_columns(SHEET_LECTURERS, df))
        if not any(e.sheet == SHEET_LECTURERS and e.row == 1 for e in errors):
            seen: set[str] = set()
            for idx, r in df.iterrows():
                row_num = int(idx) + 2
                try:
                    tags_raw = _clean_str(r.get("expertise_tags"))
                    tags = [t.strip() for t in tags_raw.replace(",", ";").split(";") if t.strip()]
                    model = Lecturer(
                        code=_clean_str(r.get("code")),
                        name=_clean_str(r.get("name")),
                        department_code=_clean_str(r.get("department_code")),
                        qualification=_clean_str(r.get("qualification")),
                        experience_years=float(r.get("experience_years")),
                        expertise_tags=tags,
                        min_workload_hours=float(r.get("min_workload_hours")),
                        max_workload_hours=float(r.get("max_workload_hours")),
                        email=_clean_optional_str(r.get("email")),
                    )
                    if model.code in seen:
                        errors.append(ValidationErrorItem(sheet=SHEET_LECTURERS, row=row_num, field="code", error=f"Duplicate lecturer code '{model.code}'."))
                    elif existing_department_codes and model.department_code not in existing_department_codes:
                        errors.append(ValidationErrorItem(sheet=SHEET_LECTURERS, row=row_num, field="department_code", error=f"Unknown department '{model.department_code}'. Configure it in Step 1 first."))
                    else:
                        seen.add(model.code)
                        parsed[SHEET_LECTURERS].append(model)
                except ValidationError as exc:
                    _add_pydantic_errors(SHEET_LECTURERS, row_num, exc)
                except Exception as exc:
                    errors.append(ValidationErrorItem(sheet=SHEET_LECTURERS, row=row_num, field="row", error=str(exc)))

    # 2. Subjects
    if SHEET_SUBJECTS in sheets:
        df = sheets[SHEET_SUBJECTS].copy()
        df.columns = [str(c).strip() for c in df.columns]
        errors.extend(_check_required_columns(SHEET_SUBJECTS, df))
        if not any(e.sheet == SHEET_SUBJECTS and e.row == 1 for e in errors):
            seen_sub: set[str] = set()
            for idx, r in df.iterrows():
                row_num = int(idx) + 2
                try:
                    model = Subject(
                        code=_clean_str(r.get("code")),
                        name=_clean_str(r.get("name")),
                        department_code=_clean_str(r.get("department_code")),
                        year_code=_clean_str(r.get("year_code")),
                        semester_number=int(float(r.get("semester_number"))),
                        semester_type=SemesterType(_clean_str(r.get("semester_type")).upper()),
                        subject_type=SubjectType(_clean_str(r.get("subject_type")).upper()),
                        weekly_hours=int(float(r.get("weekly_hours"))),
                        session_duration_slots=int(float(r.get("session_duration_slots"))),
                        required_qualification=_clean_str(r.get("required_qualification")),
                        expertise_tag=_clean_str(r.get("expertise_tag")),
                        requires_co_faculty=_clean_bool(r.get("requires_co_faculty"), False),
                        required_room_type=RoomType(_clean_str(r.get("required_room_type")).upper()),
                    )
                    if model.code in seen_sub:
                        errors.append(ValidationErrorItem(sheet=SHEET_SUBJECTS, row=row_num, field="code", error=f"Duplicate subject code '{model.code}'."))
                    elif existing_department_codes and model.department_code not in existing_department_codes:
                        errors.append(ValidationErrorItem(sheet=SHEET_SUBJECTS, row=row_num, field="department_code", error=f"Unknown department '{model.department_code}'."))
                    else:
                        seen_sub.add(model.code)
                        parsed[SHEET_SUBJECTS].append(model)
                except ValidationError as exc:
                    _add_pydantic_errors(SHEET_SUBJECTS, row_num, exc)
                except Exception as exc:
                    errors.append(ValidationErrorItem(sheet=SHEET_SUBJECTS, row=row_num, field="row", error=str(exc)))

    # 3. Rooms
    if SHEET_ROOMS in sheets:
        df = sheets[SHEET_ROOMS].copy()
        df.columns = [str(c).strip() for c in df.columns]
        errors.extend(_check_required_columns(SHEET_ROOMS, df))
        if not any(e.sheet == SHEET_ROOMS and e.row == 1 for e in errors):
            seen_rooms: set[str] = set()
            for idx, r in df.iterrows():
                row_num = int(idx) + 2
                try:
                    model = Room(
                        code=_clean_str(r.get("code")),
                        name=_clean_str(r.get("name")),
                        room_type=RoomType(_clean_str(r.get("room_type")).upper()),
                        capacity=int(float(r.get("capacity"))),
                        department_code=_clean_optional_str(r.get("department_code")),
                        is_available=_clean_bool(r.get("is_available"), True),
                    )
                    if model.code in seen_rooms:
                        errors.append(ValidationErrorItem(sheet=SHEET_ROOMS, row=row_num, field="code", error=f"Duplicate room code '{model.code}'."))
                    else:
                        seen_rooms.add(model.code)
                        parsed[SHEET_ROOMS].append(model)
                except ValidationError as exc:
                    _add_pydantic_errors(SHEET_ROOMS, row_num, exc)
                except Exception as exc:
                    errors.append(ValidationErrorItem(sheet=SHEET_ROOMS, row=row_num, field="row", error=str(exc)))

    known_lecturers = {l.code for l in parsed[SHEET_LECTURERS]} or (existing_lecturer_codes or set())
    known_subjects = {s.code for s in parsed[SHEET_SUBJECTS]} or (existing_subject_codes or set())
    known_divisions = {d.code for d in (existing_divisions or [])}

    # 4. Faculty Preferences
    if SHEET_PREFERENCES in sheets:
        df = sheets[SHEET_PREFERENCES].copy()
        df.columns = [str(c).strip() for c in df.columns]
        errors.extend(_check_required_columns(SHEET_PREFERENCES, df))
        if not any(e.sheet == SHEET_PREFERENCES and e.row == 1 for e in errors):
            seen_pref: set[tuple[str, str]] = set()
            for idx, r in df.iterrows():
                row_num = int(idx) + 2
                try:
                    model = FacultyPreference(
                        lecturer_code=_clean_str(r.get("lecturer_code")),
                        subject_code=_clean_str(r.get("subject_code")),
                        preference_score=int(float(r.get("preference_score"))),
                        expertise_level=int(float(r.get("expertise_level"))),
                    )
                    key = (model.lecturer_code, model.subject_code)
                    if key in seen_pref:
                        errors.append(ValidationErrorItem(sheet=SHEET_PREFERENCES, row=row_num, field="lecturer_code,subject_code", error=f"Duplicate preference {key}."))
                    elif known_lecturers and model.lecturer_code not in known_lecturers:
                        errors.append(ValidationErrorItem(sheet=SHEET_PREFERENCES, row=row_num, field="lecturer_code", error=f"Unknown lecturer '{model.lecturer_code}'."))
                    elif known_subjects and model.subject_code not in known_subjects:
                        errors.append(ValidationErrorItem(sheet=SHEET_PREFERENCES, row=row_num, field="subject_code", error=f"Unknown subject '{model.subject_code}'."))
                    else:
                        seen_pref.add(key)
                        parsed[SHEET_PREFERENCES].append(model)
                except ValidationError as exc:
                    _add_pydantic_errors(SHEET_PREFERENCES, row_num, exc)
                except Exception as exc:
                    errors.append(ValidationErrorItem(sheet=SHEET_PREFERENCES, row=row_num, field="row", error=str(exc)))

    # 5. Faculty Availability
    if SHEET_AVAILABILITY in sheets:
        df = sheets[SHEET_AVAILABILITY].copy()
        df.columns = [str(c).strip() for c in df.columns]
        errors.extend(_check_required_columns(SHEET_AVAILABILITY, df))
        if not any(e.sheet == SHEET_AVAILABILITY and e.row == 1 for e in errors):
            for idx, r in df.iterrows():
                row_num = int(idx) + 2
                try:
                    model = FacultyAvailability(
                        lecturer_code=_clean_str(r.get("lecturer_code")),
                        day=_clean_str(r.get("day")),
                        start_time=_clean_str(r.get("start_time")),
                        end_time=_clean_str(r.get("end_time")),
                        is_available=_clean_bool(r.get("is_available"), True),
                    )
                    if known_lecturers and model.lecturer_code not in known_lecturers:
                        errors.append(ValidationErrorItem(sheet=SHEET_AVAILABILITY, row=row_num, field="lecturer_code", error=f"Unknown lecturer '{model.lecturer_code}'."))
                    else:
                        parsed[SHEET_AVAILABILITY].append(model)
                except ValidationError as exc:
                    _add_pydantic_errors(SHEET_AVAILABILITY, row_num, exc)
                except Exception as exc:
                    errors.append(ValidationErrorItem(sheet=SHEET_AVAILABILITY, row=row_num, field="row", error=str(exc)))

    # 6. Division Subject Requirements
    if SHEET_REQUIREMENTS in sheets:
        df = sheets[SHEET_REQUIREMENTS].copy()
        df.columns = [str(c).strip() for c in df.columns]
        errors.extend(_check_required_columns(SHEET_REQUIREMENTS, df))
        if not any(e.sheet == SHEET_REQUIREMENTS and e.row == 1 for e in errors):
            seen_req: set[tuple[str, str]] = set()
            for idx, r in df.iterrows():
                row_num = int(idx) + 2
                try:
                    model = DivisionSubjectRequirement(
                        division_code=_clean_str(r.get("division_code")),
                        subject_code=_clean_str(r.get("subject_code")),
                        weekly_hours=int(float(r.get("weekly_hours"))),
                        session_duration_slots=int(float(r.get("session_duration_slots"))),
                        requires_co_faculty=_clean_bool(r.get("requires_co_faculty"), False),
                    )
                    key = (model.division_code, model.subject_code)
                    if key in seen_req:
                        errors.append(ValidationErrorItem(sheet=SHEET_REQUIREMENTS, row=row_num, field="division_code,subject_code", error=f"Duplicate requirement {key}."))
                    elif known_divisions and model.division_code not in known_divisions:
                        errors.append(ValidationErrorItem(sheet=SHEET_REQUIREMENTS, row=row_num, field="division_code", error=f"Unknown division '{model.division_code}'. Configure it in Step 1 first."))
                    elif known_subjects and model.subject_code not in known_subjects:
                        errors.append(ValidationErrorItem(sheet=SHEET_REQUIREMENTS, row=row_num, field="subject_code", error=f"Unknown subject '{model.subject_code}'."))
                    else:
                        seen_req.add(key)
                        parsed[SHEET_REQUIREMENTS].append(model)
                except ValidationError as exc:
                    _add_pydantic_errors(SHEET_REQUIREMENTS, row_num, exc)
                except Exception as exc:
                    errors.append(ValidationErrorItem(sheet=SHEET_REQUIREMENTS, row=row_num, field="row", error=str(exc)))

    return parsed, errors
