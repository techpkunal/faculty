# Smart Academic Scheduler

A single-operator, desktop-friendly Python web application for college subject allocation and conflict-free weekly timetable generation.

## Tech Stack
- **Python 3.12+**
- **Streamlit** (single unified app with sidebar navigation; no login/auth/roles)
- **Pandas** & **OpenPyXL** (Excel templates, uploads, styled multi-sheet reports)
- **SQLite** (configurable academic structure, rooms, timings, allocations, timetables)
- **Pydantic v2** (strict validation before saving to DB)
- **Google OR-Tools CP-SAT** (two strictly separate optimization engines)
- **ReportLab** (PDF exports)

## Project Architecture

```text
Smart Academic Scheduler/
├── app.py                              # Unified Streamlit entry point (sidebar navigation)
├── run_pipeline_demo.py                # End-to-end 7-step CLI pipeline runner
├── requirements.txt
├── README.md
│
├── database/
│   ├── schema.py                       # SQLite DDL schema & forward migrations
│   ├── db.py                           # Database repository & full CRUD
│   └── scheduler.db                    # Local SQLite database (auto-created)
│
├── models/
│   ├── faculty.py                      # Lecturer, preferences, availability, role, workload
│   ├── subject.py                      # Subject & division requirement models
│   ├── division.py                     # Dept, year, semester, division, config, breaks
│   ├── room.py                         # Classroom & computer lab models
│   └── timetable.py                    # Allocation, time slot, timetable, conflict, validation models
│
├── modules/
│   ├── configuration.py                # Time-grid builder & sample college dataset generator
│   ├── excel_upload.py                 # Excel template builder, reader & writer
│   ├── data_validation.py              # Pydantic + cross-sheet referential validator
│   ├── subject_allocation.py           # STAGE 1: CP-SAT subject allocator (Main / Co-Faculty + locks)
│   ├── workload_calculation.py         # Weekly workload calculator (default 16–24 hrs/wk)
│   ├── timetable_generator.py          # STAGE 2: CP-SAT timetable generator (separate from Stage 1)
│   ├── conflict_detection.py           # Independent verifier for all 6 conflict types
│   └── reports.py                      # OpenPyXL (Excel) & ReportLab (PDF) report exporters
│
├── ui/                                 # Streamlit views (one file per workflow step)
│   ├── page_dashboard.py
│   ├── page_config.py
│   ├── page_upload.py
│   ├── page_allocation.py
│   ├── page_workload.py
│   ├── page_timetable.py
│   ├── page_conflicts.py
│   └── page_reports.py
│
├── templates/                          # Blank Excel template & sample populated workbook
├── exports/                            # Generated Excel & PDF reports
└── tests/
    ├── conftest.py
    └── test_scheduler.py
```

## Quick Start

```powershell
# 1. Install dependencies
python -m pip install -r requirements.txt

# 2. Launch the Streamlit application
streamlit run app.py

# 3. (Optional) Run the full 7-step pipeline from CLI to generate templates & exports
python run_pipeline_demo.py

# 4. Run automated tests
pytest -v
```
