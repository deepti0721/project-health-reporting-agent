"""
parser.py
---------
Reads a project plan workbook (MS Project-style export) and normalizes it
into a clean, structured form the rest of the pipeline can rely on.

Real-world project exports are messy: broken formula cells show up as the
literal string "#UNPARSEABLE", optional columns are blank, and column names
vary slightly between projects (e.g. some plans have a "RAG" column on every
task, others don't). This module's job is to absorb that mess so downstream
code never has to special-case a raw spreadsheet again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

UNPARSEABLE_TOKEN = "#UNPARSEABLE"

# Columns we look for on the task sheet. Not every project plan has every
# column, so each entry is a list of acceptable aliases -- the first match
# found in the sheet is used.
TASK_COLUMN_ALIASES = {
    "task_name": ["Task Name"],
    "status": ["Status"],
    "pct_complete": ["% Complete"],
    "start_date": ["Start Date"],
    "end_date": ["End Date"],
    "baseline_start": ["Baseline Start"],
    "baseline_finish": ["Baseline Finish"],
    "variance": ["Variance"],
    "schedule_health": ["Schedule Health"],
    "at_risk": ["At Risk?"],
    "total_float": ["Total Float"],
    "is_critical": ["Critical ?", "Critical?"],
    "owner": ["Owner"],
    "assigned_to": ["Assigned To"],
    "predecessors": ["Predecessors"],
    "phase_milestone": ["Phase/Milestone"],
    "on_hold": ["On Hold?"],
    "rag": ["RAG"],
}

SUMMARY_FIELD_ALIASES = {
    "project_manager": ["Project Manager"],
    "project_start_date": ["Project Start Date"],
    "project_end_date": ["Project End Date"],
    "not_started_count": ["Not Started"],
    "in_progress_count": ["In Progress"],
    "completed_count": ["Completed"],
    "on_hold_count": ["On Hold"],
    "at_risk_level": ["At Risk?", "At Risk"],
    "project_stage": ["Project Stage"],
    "pct_complete": ["% Complete"],
    "schedule_health": ["Schedule Health"],
    "as_of_date": ["Today's Date", "Todays Date"],
}


@dataclass
class DataQualityIssue:
    field: str
    issue: str
    row: Optional[int] = None


@dataclass
class ParsedComment:
    row_ref: Optional[str]
    text: str
    author: Optional[str]
    timestamp: Optional[str]


@dataclass
class ParsedProject:
    source_file: str
    project_name: str
    tasks: pd.DataFrame
    summary: dict
    comments: list[ParsedComment]
    data_quality_issues: list[DataQualityIssue] = field(default_factory=list)

    def has_column(self, col: str) -> bool:
        return col in self.tasks.columns and self.tasks[col].notna().any()


def _clean_cell(value):
    """Turn #UNPARSEABLE and blank strings into a real missing value."""
    if isinstance(value, str):
        stripped = value.strip()
        if stripped == UNPARSEABLE_TOKEN or stripped == "":
            return None
    return value


def _find_task_sheet_name(sheet_names: list[str]) -> str:
    """The task sheet is whichever sheet isn't 'Comments' or 'Summary'."""
    for name in sheet_names:
        if name.strip().lower() not in ("comments", "summary"):
            return name
    raise ValueError(f"Could not identify a task sheet among: {sheet_names}")


def _map_columns(raw_columns: list[str], alias_map: dict) -> dict:
    """Return {standard_name: actual_column_name_in_sheet}."""
    resolved = {}
    for standard_name, aliases in alias_map.items():
        for alias in aliases:
            if alias in raw_columns:
                resolved[standard_name] = alias
                break
    return resolved


def _parse_summary_sheet(xl: pd.ExcelFile, issues: list[DataQualityIssue]) -> dict:
    if "Summary" not in xl.sheet_names:
        issues.append(DataQualityIssue("summary", "No Summary sheet found"))
        return {}

    raw = xl.parse("Summary", header=None)
    # Summary sheet is laid out as two columns: label, value.
    kv = {}
    for _, row in raw.iterrows():
        if len(row) < 2:
            continue
        label, val = row[0], row[1]
        if pd.isna(label):
            continue
        kv[str(label).strip()] = _clean_cell(val)

    resolved = {}
    for standard_name, aliases in SUMMARY_FIELD_ALIASES.items():
        value = None
        for alias in aliases:
            if alias in kv:
                value = kv[alias]
                break
        if value is None:
            issues.append(DataQualityIssue(standard_name, "Missing from Summary sheet"))
        resolved[standard_name] = value

    resolved["project_name"] = kv.get("Project Name")
    return resolved


def _parse_comments_sheet(xl: pd.ExcelFile) -> list[ParsedComment]:
    if "Comments" not in xl.sheet_names:
        return []
    raw = xl.parse("Comments", header=None)
    if raw.empty:
        return []

    comments = []
    for _, row in raw.iterrows():
        vals = list(row)
        if len(vals) < 2:
            continue
        row_ref, text = vals[0], vals[1]
        author = vals[2] if len(vals) > 2 else None
        timestamp = vals[3] if len(vals) > 3 else None
        if pd.isna(text) or str(text).strip() == "":
            continue
        comments.append(
            ParsedComment(
                row_ref=None if pd.isna(row_ref) else str(row_ref),
                text=str(text).strip(),
                author=None if pd.isna(author) else str(author),
                timestamp=None if pd.isna(timestamp) else str(timestamp),
            )
        )
    return comments


def parse_project_plan(filepath: str | Path) -> ParsedProject:
    """
    Parse a project plan workbook into a ParsedProject.

    Raises FileNotFoundError if the path doesn't exist. Never raises on
    messy/missing data inside the file -- issues are collected and returned
    on `.data_quality_issues` instead, so a single bad cell can't crash a
    weekly reporting run across the whole portfolio.
    """
    filepath = Path(filepath)
    if not filepath.exists():
        raise FileNotFoundError(f"Project plan not found: {filepath}")

    issues: list[DataQualityIssue] = []
    xl = pd.ExcelFile(filepath)

    task_sheet_name = _find_task_sheet_name(xl.sheet_names)
    raw_tasks = xl.parse(task_sheet_name)
    raw_tasks.columns = [str(c).strip() for c in raw_tasks.columns]

    col_map = _map_columns(list(raw_tasks.columns), TASK_COLUMN_ALIASES)
    missing_expected = set(TASK_COLUMN_ALIASES) - set(col_map)
    for m in missing_expected:
        issues.append(DataQualityIssue(m, "Column not present in task sheet"))

    tasks = pd.DataFrame()
    for standard_name, actual_col in col_map.items():
        tasks[standard_name] = raw_tasks[actual_col].map(_clean_cell)

    # Track cell-level unparseable hits for transparency (not just column-level).
    unparseable_count = 0
    for actual_col in col_map.values():
        unparseable_count += (raw_tasks[actual_col].astype(str) == UNPARSEABLE_TOKEN).sum()
    if unparseable_count:
        issues.append(
            DataQualityIssue(
                "task_sheet", f"{unparseable_count} cell(s) contained #UNPARSEABLE and were treated as missing"
            )
        )

    # Normalize dtypes we rely on downstream.
    for date_col in ("start_date", "end_date", "baseline_start", "baseline_finish"):
        if date_col in tasks.columns:
            tasks[date_col] = pd.to_datetime(tasks[date_col], errors="coerce")

    if "pct_complete" in tasks.columns:
        tasks["pct_complete"] = pd.to_numeric(tasks["pct_complete"], errors="coerce")

    if "is_critical" in tasks.columns:
        def _to_bool(v):
            if v is None:
                return False
            if isinstance(v, bool):
                return v
            if isinstance(v, (int, float)):
                return float(v) == 1.0
            return str(v).strip().lower() in ("true", "1", "1.0", "yes")

        tasks["is_critical"] = tasks["is_critical"].apply(_to_bool)

    summary = _parse_summary_sheet(xl, issues)
    comments = _parse_comments_sheet(xl)

    project_name = summary.get("project_name")
    if project_name is None or (isinstance(project_name, float) and pd.isna(project_name)):
        # Fall back to the top-level task name (row 0 is usually the project itself).
        if "task_name" in tasks.columns and len(tasks) > 0:
            project_name = tasks.iloc[0]["task_name"]
        else:
            project_name = filepath.stem

    return ParsedProject(
        source_file=str(filepath),
        project_name=str(project_name),
        tasks=tasks,
        summary=summary,
        comments=comments,
        data_quality_issues=issues,
    )


if __name__ == "__main__":
    import sys

    for path in sys.argv[1:]:
        project = parse_project_plan(path)
        print(f"\n=== {project.project_name} ({path}) ===")
        print(f"Tasks parsed: {len(project.tasks)}")
        print(f"Comments parsed: {len(project.comments)}")
        print(f"Summary: {project.summary}")
        print(f"Data quality issues ({len(project.data_quality_issues)}):")
        for issue in project.data_quality_issues:
            print(f"  - [{issue.field}] {issue.issue}")
