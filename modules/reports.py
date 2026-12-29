"""Step 7: Styled Excel (OpenPyXL) and PDF (ReportLab) report generators.

Covers all 6 required reports:
1. Division-wise timetable
2. Faculty-wise timetable
3. Subject allocation report
4. Faculty workload report
5. Room utilization report
6. Conflict report
"""

from __future__ import annotations

from collections import defaultdict
from io import BytesIO
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from models import (
    BreakPeriod,
    CollegeConfig,
    ConflictItem,
    Lecturer,
    LecturerWorkload,
    Room,
    Subject,
    SubjectAllocation,
    TimetableEntry,
)
from modules.configuration import build_daily_periods, build_time_grid
from models import format_hhmm, parse_hhmm

NAVY = "1F4E78"
SLATE = "2C5F8A"
LIGHT_BLUE = "EBF2F7"
BREAK_GRAY = "F1F5F9"
GREEN_BG = "DCFCE7"
AMBER_BG = "FEF3C7"
RED_BG = "FEE2E2"

_THIN = Side(border_style="thin", color="CBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _build_display_rows(
    config: CollegeConfig,
    breaks: list[BreakPeriod],
) -> list[dict[str, Any]]:
    """Build ordered day schedule rows including both teaching periods and break rows."""
    periods = build_daily_periods(config, breaks)
    rows: list[dict[str, Any]] = []
    for p_idx, (s_min, e_min) in enumerate(periods):
        rows.append({
            "kind": "PERIOD",
            "period_index": p_idx,
            "start_min": s_min,
            "end_min": e_min,
            "label": f"{format_hhmm(s_min)} - {format_hhmm(e_min)}",
        })
    for b in breaks:
        bs, be = parse_hhmm(b.start_time), parse_hhmm(b.end_time)
        rows.append({
            "kind": "BREAK",
            "period_index": -1,
            "start_min": bs,
            "end_min": be,
            "label": f"{b.start_time} - {b.end_time}",
            "name": b.name,
        })
    rows.sort(key=lambda r: (r["start_min"], 0 if r["kind"] == "PERIOD" else 1))
    return rows


def _entry_lookup_for_entity(
    entries: list[TimetableEntry],
    mode: str,
    entity_code: str,
) -> dict[tuple[str, int], TimetableEntry]:
    lookup: dict[tuple[str, int], TimetableEntry] = {}
    for e in entries:
        match = (
            (mode == "division" and e.division_code == entity_code)
            or (mode == "faculty" and (e.main_lecturer_code == entity_code or e.co_lecturer_code == entity_code))
            or (mode == "room" and e.room_code == entity_code)
        )
        if not match:
            continue
        for off in range(e.duration_slots):
            lookup[(e.day, e.period_index + off)] = e
    return lookup


def _format_cell_text(
    e: TimetableEntry | None,
    mode: str,
    subject_map: dict[str, Subject],
    lecturer_map: dict[str, Lecturer],
) -> str:
    if e is None:
        return ""
    sub_name = subject_map[e.subject_code].name if e.subject_code in subject_map else e.subject_code
    tag = " [LAB]" if e.duration_slots >= 2 else ""
    role_label = "Co-Faculty" if e.role.value == "CO_FACULTY" else "Main"
    if mode == "division":
        fac = f"{e.main_lecturer_code} ({role_label})"
        if e.co_lecturer_code:
            fac += f" + {e.co_lecturer_code} (Lab Co)"
        return f"{e.subject_code} ({sub_name}){tag}\n{fac} | {e.room_code}"
    if mode == "faculty":
        return f"{e.subject_code}{tag} [{role_label}]\nDiv: {e.division_code} | {e.room_code}"
    # room
    fac = f"{e.main_lecturer_code} [{role_label}]" + (f"+{e.co_lecturer_code}" if e.co_lecturer_code else "")
    return f"{e.division_code} | {e.subject_code}{tag}\n{fac}"


# ---------- Data Builders (used by UI tables + Excel + PDF) ----------

def build_allocation_rows(
    allocations: list[SubjectAllocation],
    subjects: list[Subject],
    lecturers: list[Lecturer],
) -> list[dict[str, Any]]:
    smap = {s.code: s for s in subjects}
    lmap = {l.code: l for l in lecturers}
    rows = []
    for a in sorted(allocations, key=lambda x: (x.division_code, x.subject_code)):
        sub = smap.get(a.subject_code)
        main_l = lmap.get(a.main_lecturer_code)
        co_l = lmap.get(a.co_lecturer_code) if a.co_lecturer_code else None
        rows.append({
            "Division": a.division_code,
            "Subject Code": a.subject_code,
            "Subject Name": sub.name if sub else a.subject_code,
            "Type": sub.subject_type.value if sub else "",
            "Assigned Faculty Code": a.main_lecturer_code,
            "Assigned Faculty": main_l.name if main_l else a.main_lecturer_code,
            "Role": "Co-Faculty" if a.role.value == "CO_FACULTY" else "Main",
            "Joint Lab Co-Faculty": f"{a.co_lecturer_code} ({co_l.name})" if co_l else "-",
            "Weekly Hours": a.weekly_hours,
            "Session Slots": a.session_duration_slots,
            "Fit Score": a.score,
            "Locked": "Yes" if a.is_locked else "No",
        })
    return rows


def build_workload_rows(workloads: list[LecturerWorkload]) -> list[dict[str, Any]]:
    return [
        {
            "Lecturer Code": w.lecturer_code,
            "Lecturer Name": w.lecturer_name,
            "Department": w.department_code,
            "Main Hours": w.main_hours,
            "Co-Faculty Hours": w.co_faculty_hours,
            "Total Hours": w.total_hours,
            "Min Limit": w.min_limit,
            "Max Limit": w.max_limit,
            "Subjects Assigned": w.assigned_count,
            "Divisions Covered": w.divisions_covered,
            "Status": w.status,
        }
        for w in workloads
    ]


def build_room_utilization_rows(
    rooms: list[Room],
    entries: list[TimetableEntry],
    config: CollegeConfig,
    breaks: list[BreakPeriod],
) -> list[dict[str, Any]]:
    total_slots = max(len(build_time_grid(config, breaks)), 1)
    used_hours: dict[str, int] = defaultdict(int)
    session_count: dict[str, int] = defaultdict(int)
    divs_by_room: dict[str, set[str]] = defaultdict(set)

    for e in entries:
        used_hours[e.room_code] += e.duration_slots
        session_count[e.room_code] += 1
        divs_by_room[e.room_code].add(e.division_code)

    rows = []
    for rm in sorted(rooms, key=lambda r: (r.room_type.value, r.code)):
        used = used_hours[rm.code]
        pct = round((used / total_slots) * 100, 1)
        rows.append({
            "Room Code": rm.code,
            "Room Name": rm.name,
            "Room Type": rm.room_type.value,
            "Department": rm.department_code or "Shared",
            "Capacity": rm.capacity,
            "Used Slots / Week": used,
            "Total Slots / Week": total_slots,
            "Utilization %": pct,
            "Sessions Scheduled": session_count[rm.code],
            "Divisions Served": len(divs_by_room[rm.code]),
        })
    return rows


def build_conflict_rows(conflicts: list[ConflictItem]) -> list[dict[str, Any]]:
    return [
        {
            "Type": c.conflict_type.value,
            "Severity": c.severity.value,
            "Day": c.day or "-",
            "Time": c.time_range or "-",
            "Entity": c.entity or "-",
            "Description": c.description,
        }
        for c in conflicts
    ]


# ---------- Excel Styling Helpers ----------

def _style_table_sheet(ws, title: str, headers: list[str], rows: list[list[Any]], status_col_idx: int | None = None) -> None:
    ncols = max(len(headers), 1)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    tcell = ws.cell(row=1, column=1, value=title)
    tcell.font = Font(bold=True, size=14, color="FFFFFF")
    tcell.fill = PatternFill(start_color=NAVY, end_color=NAVY, fill_type="solid")
    tcell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 28

    header_fill = PatternFill(start_color=SLATE, end_color=SLATE, fill_type="solid")
    for c_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=2, column=c_idx, value=h)
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _BORDER
    ws.row_dimensions[2].height = 24

    for r_idx, rdata in enumerate(rows, start=3):
        for c_idx, val in enumerate(rdata, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.alignment = Alignment(horizontal="center" if c_idx > 2 else "left", vertical="center", wrap_text=True)
            cell.border = _BORDER
            cell.font = Font(size=9)
            if r_idx % 2 == 0:
                cell.fill = PatternFill(start_color=LIGHT_BLUE, end_color=LIGHT_BLUE, fill_type="solid")
            if status_col_idx is not None and c_idx == status_col_idx:
                sv = str(val).upper()
                if sv in {"WITHIN_LIMIT", "OK"}:
                    cell.fill = PatternFill(start_color=GREEN_BG, end_color=GREEN_BG, fill_type="solid")
                elif sv in {"UNDERLOAD", "WARNING"}:
                    cell.fill = PatternFill(start_color=AMBER_BG, end_color=AMBER_BG, fill_type="solid")
                elif sv in {"OVERLOAD", "CRITICAL"}:
                    cell.fill = PatternFill(start_color=RED_BG, end_color=RED_BG, fill_type="solid")
        ws.row_dimensions[r_idx].height = 20

    for c_idx in range(1, ncols + 1):
        letter = get_column_letter(c_idx)
        max_len = max((len(str(ws.cell(row=r, column=c_idx).value or "")) for r in range(2, len(rows) + 3)), default=12)
        ws.column_dimensions[letter].width = min(max(max_len + 4, 12), 42)


def _add_timetable_grid_to_sheet(
    ws,
    start_row: int,
    title: str,
    mode: str,
    entity_code: str,
    entries: list[TimetableEntry],
    config: CollegeConfig,
    breaks: list[BreakPeriod],
    subject_map: dict[str, Subject],
    lecturer_map: dict[str, Lecturer],
) -> int:
    days = config.working_days
    ncols = 1 + len(days)
    ws.merge_cells(start_row=start_row, start_column=1, end_row=start_row, end_column=ncols)
    tc = ws.cell(row=start_row, column=1, value=title)
    tc.font = Font(bold=True, size=12, color="FFFFFF")
    tc.fill = PatternFill(start_color=NAVY, end_color=NAVY, fill_type="solid")
    tc.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[start_row].height = 24

    hr = start_row + 1
    header_fill = PatternFill(start_color=SLATE, end_color=SLATE, fill_type="solid")
    for c_idx, h in enumerate(["Time"] + days, start=1):
        cell = ws.cell(row=hr, column=c_idx, value=h)
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = _BORDER
    ws.row_dimensions[hr].height = 22

    display_rows = _build_display_rows(config, breaks)
    lookup = _entry_lookup_for_entity(entries, mode, entity_code)

    cur_r = hr + 1
    for dr in display_rows:
        time_cell = ws.cell(row=cur_r, column=1, value=dr["label"])
        time_cell.font = Font(bold=True, size=9)
        time_cell.alignment = Alignment(horizontal="center", vertical="center")
        time_cell.border = _BORDER

        if dr["kind"] == "BREAK":
            ws.merge_cells(start_row=cur_r, start_column=2, end_row=cur_r, end_column=ncols)
            bc = ws.cell(row=cur_r, column=2, value=f"— {dr['name'].upper()} —")
            bc.font = Font(italic=True, bold=True, size=9, color="475569")
            bc.fill = PatternFill(start_color=BREAK_GRAY, end_color=BREAK_GRAY, fill_type="solid")
            bc.alignment = Alignment(horizontal="center", vertical="center")
            for cc in range(1, ncols + 1):
                ws.cell(row=cur_r, column=cc).border = _BORDER
                ws.cell(row=cur_r, column=cc).fill = PatternFill(start_color=BREAK_GRAY, end_color=BREAK_GRAY, fill_type="solid")
            ws.row_dimensions[cur_r].height = 20
        else:
            time_cell.fill = PatternFill(start_color=LIGHT_BLUE, end_color=LIGHT_BLUE, fill_type="solid")
            for d_idx, day in enumerate(days, start=2):
                e = lookup.get((day, dr["period_index"]))
                cell = ws.cell(
                    row=cur_r,
                    column=d_idx,
                    value=_format_cell_text(e, mode, subject_map, lecturer_map),
                )
                cell.font = Font(size=8.5, bold=bool(e and e.duration_slots >= 2))
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.border = _BORDER
                if e and e.duration_slots >= 2:
                    cell.fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
            ws.row_dimensions[cur_r].height = 38
        cur_r += 1

    ws.column_dimensions["A"].width = 16
    for c_idx in range(2, ncols + 1):
        ws.column_dimensions[get_column_letter(c_idx)].width = 24
    return cur_r + 2


# ---------- Excel Export Functions ----------

def export_master_excel_bytes(
    config: CollegeConfig,
    breaks: list[BreakPeriod],
    entries: list[TimetableEntry],
    allocations: list[SubjectAllocation],
    workloads: list[LecturerWorkload],
    rooms: list[Room],
    subjects: list[Subject],
    lecturers: list[Lecturer],
    conflicts: list[ConflictItem],
) -> bytes:
    """Export all 6 reports into a single styled master Excel workbook."""
    wb = Workbook()
    wb.remove(wb.active)
    smap = {s.code: s for s in subjects}
    lmap = {l.code: l for l in lecturers}

    # 1. Division-wise Timetable
    ws_div = wb.create_sheet("Division Timetables")
    r = 1
    for div_code in sorted({e.division_code for e in entries}):
        r = _add_timetable_grid_to_sheet(
            ws_div, r, f"{config.college_name} — Division Timetable: {div_code} ({config.active_semester_type.value} {config.academic_session})",
            "division", div_code, entries, config, breaks, smap, lmap,
        )

    # 2. Faculty-wise Timetable
    ws_fac = wb.create_sheet("Faculty Timetables")
    r = 1
    for lec in sorted(lecturers, key=lambda l: l.code):
        r = _add_timetable_grid_to_sheet(
            ws_fac, r, f"Faculty Timetable: {lec.code} — {lec.name} ({lec.department_code})",
            "faculty", lec.code, entries, config, breaks, smap, lmap,
        )

    # 3. Subject Allocation
    alloc_rows = build_allocation_rows(allocations, subjects, lecturers)
    if alloc_rows:
        headers = list(alloc_rows[0].keys())
        ws_a = wb.create_sheet("Subject Allocation")
        _style_table_sheet(ws_a, "Subject Allocation Report (Stage 1 Output)", headers, [[row[h] for h in headers] for row in alloc_rows])

    # 4. Faculty Workload
    wl_rows = build_workload_rows(workloads)
    if wl_rows:
        headers = list(wl_rows[0].keys())
        ws_w = wb.create_sheet("Faculty Workload")
        _style_table_sheet(
            ws_w,
            f"Faculty Workload Report (Default Limits: {config.default_min_workload_hours}-{config.default_max_workload_hours} hrs/wk)",
            headers,
            [[row[h] for h in headers] for row in wl_rows],
            status_col_idx=len(headers),
        )

    # 5. Room Utilization
    rm_rows = build_room_utilization_rows(rooms, entries, config, breaks)
    if rm_rows:
        headers = list(rm_rows[0].keys())
        ws_r = wb.create_sheet("Room Utilization")
        _style_table_sheet(ws_r, "Room & Lab Utilization Report", headers, [[row[h] for h in headers] for row in rm_rows])

    # 6. Conflict Report
    cf_rows = build_conflict_rows(conflicts)
    ws_c = wb.create_sheet("Conflict Report")
    if cf_rows:
        headers = list(cf_rows[0].keys())
        _style_table_sheet(
            ws_c, "Conflict Detection Report", headers, [[row[h] for h in headers] for row in cf_rows], status_col_idx=2
        )
    else:
        _style_table_sheet(
            ws_c,
            "Conflict Detection Report",
            ["Status", "Summary"],
            [["OK", "0 conflicts detected! Timetable is 100% conflict-free and all requirements are met."]],
            status_col_idx=1,
        )

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_single_table_excel_bytes(title: str, rows: list[dict[str, Any]], status_col_name: str | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    if rows:
        headers = list(rows[0].keys())
        s_idx = (headers.index(status_col_name) + 1) if status_col_name and status_col_name in headers else None
        _style_table_sheet(ws, title, headers, [[r[h] for h in headers] for r in rows], status_col_idx=s_idx)
    else:
        _style_table_sheet(ws, title, ["Status", "Message"], [["OK", "No records to display."]], status_col_idx=1)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_timetable_excel_bytes(
    title_prefix: str,
    mode: str,
    entity_codes: list[str],
    entries: list[TimetableEntry],
    config: CollegeConfig,
    breaks: list[BreakPeriod],
    subjects: list[Subject],
    lecturers: list[Lecturer],
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = f"{mode.title()} Timetables"[:31]
    smap = {s.code: s for s in subjects}
    lmap = {l.code: l for l in lecturers}
    r = 1
    for code in entity_codes:
        label = f"{title_prefix}: {code}"
        if mode == "faculty" and code in lmap:
            label += f" — {lmap[code].name}"
        r = _add_timetable_grid_to_sheet(ws, r, label, mode, code, entries, config, breaks, smap, lmap)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------- PDF Export Functions (ReportLab) ----------

def _pdf_styles():
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "TitleCustom",
        parent=styles["Heading1"],
        fontSize=14,
        textColor=colors.HexColor(f"#{NAVY}"),
        spaceAfter=6,
    )
    sub_style = ParagraphStyle(
        "SubCustom",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    cell_style = ParagraphStyle(
        "CellCustom",
        parent=styles["Normal"],
        fontSize=6.8,
        leading=8.2,
        alignment=1,
    )
    hdr_style = ParagraphStyle(
        "HdrCustom",
        parent=styles["Normal"],
        fontSize=8,
        leading=9.5,
        textColor=colors.white,
        alignment=1,
        fontName="Helvetica-Bold",
    )
    return title_style, sub_style, cell_style, hdr_style


def export_timetable_pdf_bytes(
    title_prefix: str,
    mode: str,
    entity_codes: list[str],
    entries: list[TimetableEntry],
    config: CollegeConfig,
    breaks: list[BreakPeriod],
    subjects: list[Subject],
    lecturers: list[Lecturer],
) -> bytes:
    """Export Division-wise, Faculty-wise, or Room-wise timetables as landscape A4 PDF."""
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm
    )
    title_style, sub_style, cell_style, hdr_style = _pdf_styles()
    smap = {s.code: s for s in subjects}
    lmap = {l.code: l for l in lecturers}
    days = config.working_days
    display_rows = _build_display_rows(config, breaks)

    story = []
    avail_w = landscape(A4)[0] - 24 * mm
    time_w = 26 * mm
    day_w = (avail_w - time_w) / max(len(days), 1)
    col_widths = [time_w] + [day_w] * len(days)

    for idx, code in enumerate(entity_codes):
        if idx > 0:
            story.append(PageBreak())
        heading = f"{config.college_name} — {title_prefix}: {code}"
        if mode == "faculty" and code in lmap:
            heading += f" ({lmap[code].name})"
        story.append(Paragraph(heading, title_style))
        story.append(
            Paragraph(
                f"Academic Session: {config.academic_session} | Semester: {config.active_semester_type.value} | "
                f"Hours: {config.start_time}–{config.end_time}",
                sub_style,
            )
        )

        lookup = _entry_lookup_for_entity(entries, mode, code)
        data: list[list[Any]] = [[Paragraph("Time", hdr_style)] + [Paragraph(d, hdr_style) for d in days]]
        ts_cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{NAVY}")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]

        for r_idx, dr in enumerate(display_rows, start=1):
            if dr["kind"] == "BREAK":
                data.append([Paragraph(f"<b>{dr['label']}</b>", cell_style)] + [Paragraph(f"<i>{dr['name'].upper()}</i>", cell_style)] + [""] * (len(days) - 1))
                ts_cmds.append(("SPAN", (1, r_idx), (-1, r_idx)))
                ts_cmds.append(("BACKGROUND", (0, r_idx), (-1, r_idx), colors.HexColor(f"#{BREAK_GRAY}")))
            else:
                row = [Paragraph(f"<b>{dr['label']}</b>", cell_style)]
                for d_idx, day in enumerate(days, start=1):
                    e = lookup.get((day, dr["period_index"]))
                    txt = _format_cell_text(e, mode, smap, lmap).replace("\n", "<br/>")
                    row.append(Paragraph(txt, cell_style))
                    if e and e.duration_slots >= 2:
                        ts_cmds.append(("BACKGROUND", (d_idx, r_idx), (d_idx, r_idx), colors.HexColor("#DBEAFE")))
                data.append(row)
                ts_cmds.append(("BACKGROUND", (0, r_idx), (0, r_idx), colors.HexColor(f"#{LIGHT_BLUE}")))

        tbl = Table(data, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(TableStyle(ts_cmds))
        story.append(tbl)

    if not story:
        story.append(Paragraph("No timetable entries available.", title_style))
    doc.build(story)
    return buf.getvalue()


def export_table_pdf_bytes(
    title: str,
    subtitle: str,
    rows: list[dict[str, Any]],
    landscape_mode: bool = True,
) -> bytes:
    """Export any tabular report (Allocation, Workload, Room Utilization, Conflict) as a formatted PDF."""
    buf = BytesIO()
    pagesize = landscape(A4) if landscape_mode else A4
    doc = SimpleDocTemplate(
        buf, pagesize=pagesize, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=12 * mm, bottomMargin=12 * mm
    )
    title_style, sub_style, cell_style, hdr_style = _pdf_styles()
    story = [Paragraph(title, title_style), Paragraph(subtitle, sub_style)]

    if not rows:
        story.append(Paragraph("No issues or records found.", sub_style))
    else:
        headers = list(rows[0].keys())
        data = [[Paragraph(str(h), hdr_style) for h in headers]]
        ts_cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{NAVY}")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(f"#{LIGHT_BLUE}")]),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
        for r_idx, row in enumerate(rows, start=1):
            data.append([Paragraph(str(row[h]), cell_style) for h in headers])
            for c_idx, h in enumerate(headers):
                val = str(row[h]).upper()
                if h in {"Status", "Severity"}:
                    if val in {"WITHIN_LIMIT", "OK"}:
                        ts_cmds.append(("BACKGROUND", (c_idx, r_idx), (c_idx, r_idx), colors.HexColor(f"#{GREEN_BG}")))
                    elif val in {"UNDERLOAD", "WARNING"}:
                        ts_cmds.append(("BACKGROUND", (c_idx, r_idx), (c_idx, r_idx), colors.HexColor(f"#{AMBER_BG}")))
                    elif val in {"OVERLOAD", "CRITICAL"}:
                        ts_cmds.append(("BACKGROUND", (c_idx, r_idx), (c_idx, r_idx), colors.HexColor(f"#{RED_BG}")))

        avail_w = pagesize[0] - 20 * mm
        col_w = avail_w / len(headers)
        tbl = Table(data, colWidths=[col_w] * len(headers), repeatRows=1)
        tbl.setStyle(TableStyle(ts_cmds))
        story.append(tbl)

    doc.build(story)
    return buf.getvalue()


def write_all_reports_to_disk(
    output_dir: str | Path,
    config: CollegeConfig,
    breaks: list[BreakPeriod],
    entries: list[TimetableEntry],
    allocations: list[SubjectAllocation],
    workloads: list[LecturerWorkload],
    rooms: list[Room],
    subjects: list[Subject],
    lecturers: list[Lecturer],
    conflicts: list[ConflictItem],
) -> dict[str, Path]:
    """Generate and save all Excel and PDF report files into `output_dir`."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    saved: dict[str, Path] = {}

    div_codes = sorted({e.division_code for e in entries})
    fac_codes = sorted([l.code for l in lecturers])

    master_xlsx = out / "Smart_Academic_Scheduler_Master_Report.xlsx"
    master_xlsx.write_bytes(
        export_master_excel_bytes(config, breaks, entries, allocations, workloads, rooms, subjects, lecturers, conflicts)
    )
    saved["master_excel"] = master_xlsx

    div_pdf = out / "Division_Timetables.pdf"
    div_pdf.write_bytes(
        export_timetable_pdf_bytes("Division Timetable", "division", div_codes, entries, config, breaks, subjects, lecturers)
    )
    saved["division_timetables_pdf"] = div_pdf

    fac_pdf = out / "Faculty_Timetables.pdf"
    fac_pdf.write_bytes(
        export_timetable_pdf_bytes("Faculty Timetable", "faculty", fac_codes, entries, config, breaks, subjects, lecturers)
    )
    saved["faculty_timetables_pdf"] = fac_pdf

    alloc_pdf = out / "Subject_Allocation_Report.pdf"
    alloc_pdf.write_bytes(
        export_table_pdf_bytes(
            f"{config.college_name} — Subject Allocation Report",
            f"Stage 1 Output | Session {config.academic_session} ({config.active_semester_type.value})",
            build_allocation_rows(allocations, subjects, lecturers),
        )
    )
    saved["allocation_pdf"] = alloc_pdf

    wl_pdf = out / "Faculty_Workload_Report.pdf"
    wl_pdf.write_bytes(
        export_table_pdf_bytes(
            f"{config.college_name} — Faculty Workload Report",
            f"Limits: {config.default_min_workload_hours}-{config.default_max_workload_hours} hrs/week",
            build_workload_rows(workloads),
        )
    )
    saved["workload_pdf"] = wl_pdf

    rm_pdf = out / "Room_Utilization_Report.pdf"
    rm_pdf.write_bytes(
        export_table_pdf_bytes(
            f"{config.college_name} — Room Utilization Report",
            f"Weekly Utilization across {len(rooms)} rooms/labs",
            build_room_utilization_rows(rooms, entries, config, breaks),
        )
    )
    saved["room_utilization_pdf"] = rm_pdf

    cf_pdf = out / "Conflict_Report.pdf"
    cf_rows = build_conflict_rows(conflicts) or [
        {"Status": "OK", "Summary": "0 conflicts detected. Timetable satisfies all hard constraints and workload limits."}
    ]
    cf_pdf.write_bytes(
        export_table_pdf_bytes(
            f"{config.college_name} — Conflict Report",
            f"Total Conflicts Detected: {len(conflicts)}",
            cf_rows,
        )
    )
    saved["conflict_pdf"] = cf_pdf

    return saved
