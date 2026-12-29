"""Excel template generation, reading, and writing utilities."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

SHEET_LECTURERS = "Lecturers"
SHEET_SUBJECTS = "Subjects"
SHEET_PREFERENCES = "FacultyPreferences"
SHEET_AVAILABILITY = "FacultyAvailability"
SHEET_ROOMS = "Rooms"
SHEET_REQUIREMENTS = "DivisionRequirements"

TEMPLATE_COLUMNS: dict[str, list[str]] = {
    SHEET_LECTURERS: [
        "code", "name", "department_code", "qualification", "experience_years",
        "expertise_tags", "min_workload_hours", "max_workload_hours", "email",
    ],
    SHEET_SUBJECTS: [
        "code", "name", "department_code", "year_code", "semester_number",
        "semester_type", "subject_type", "weekly_hours", "session_duration_slots",
        "required_qualification", "expertise_tag", "requires_co_faculty", "required_room_type",
    ],
    SHEET_PREFERENCES: ["lecturer_code", "subject_code", "preference_score", "expertise_level"],
    SHEET_AVAILABILITY: ["lecturer_code", "day", "start_time", "end_time", "is_available"],
    SHEET_ROOMS: ["code", "name", "room_type", "capacity", "department_code", "is_available"],
    SHEET_REQUIREMENTS: [
        "division_code", "subject_code", "weekly_hours", "session_duration_slots", "requires_co_faculty",
    ],
}


def _style_header(ws) -> None:
    fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    font = Font(color="FFFFFF", bold=True, size=10)
    for cell in ws[1]:
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 24
    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=12)
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 4, 14), 34)


def build_template_workbook_bytes() -> bytes:
    """Create a downloadable multi-sheet Excel template with headers and one example row each."""
    wb = Workbook()
    wb.remove(wb.active)

    examples: dict[str, list[Any]] = {
        SHEET_LECTURERS: ["L01", "Dr. Asha Sharma", "BCA", "PhD", 10, "Python;DS;AI", 16, 24, "asha@college.edu"],
        SHEET_SUBJECTS: [
            "BCA101", "Programming in C", "BCA", "BCA-FY", 1, "ODD", "THEORY", 3, 1, "MCA", "Programming", False, "CLASSROOM"
        ],
        SHEET_PREFERENCES: ["L01", "BCA101", 5, 5],
        SHEET_AVAILABILITY: ["L01", "Mon", "08:30", "15:30", True],
        SHEET_ROOMS: ["CR-101", "Classroom 101", "CLASSROOM", 65, "BCA", True],
        SHEET_REQUIREMENTS: ["BCA-FY-A", "BCA101", 3, 1, False],
    }

    for sheet_name, cols in TEMPLATE_COLUMNS.items():
        ws = wb.create_sheet(title=sheet_name)
        ws.append(cols)
        ws.append(examples[sheet_name])
        _style_header(ws)

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def save_template_file(
    output_path: str | Path = Path("templates") / "Smart_Academic_Scheduler_Template.xlsx",
) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(build_template_workbook_bytes())
    return path


def read_excel_sheets(source: str | Path | BytesIO) -> dict[str, pd.DataFrame]:
    """Read all recognized sheets from a multi-sheet Excel workbook."""
    excel = pd.ExcelFile(source, engine="openpyxl")
    return {name: excel.parse(name) for name in excel.sheet_names if name in TEMPLATE_COLUMNS}


def write_sheets_to_excel(sheets: dict[str, list[dict[str, Any]]], output_path: str | Path) -> Path:
    """Write structured row dicts into a styled multi-sheet Excel file."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    for sheet_name, rows in sheets.items():
        ws = wb.create_sheet(title=sheet_name[:31])
        cols = TEMPLATE_COLUMNS.get(sheet_name) or (list(rows[0].keys()) if rows else [])
        if cols:
            ws.append(cols)
        for r in rows:
            ws.append([r.get(c, "") for c in cols])
        if cols:
            _style_header(ws)
    wb.save(path)
    return path
