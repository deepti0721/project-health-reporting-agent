"""
signals.py
----------
Computes deterministic, auditable signals from a ParsedProject. These are
plain arithmetic/aggregation -- no LLM involved -- because schedule variance
and blocker counts should be exact numbers a PM can double check, not an
LLM's best guess.

The LLM (see agent.py) only ever reasons ON TOP of these pre-computed
signals; it never re-derives them from raw rows itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import pandas as pd

from parser import ParsedProject

# Keywords used for lightweight blocker/sentiment extraction from free-text
# comments. This is intentionally simple and transparent (a reviewer can
# read this list and know exactly why a comment was flagged) rather than a
# black-box classifier.
BLOCKER_KEYWORDS = [
    "pending", "delay", "delayed", "blocked", "blocker", "impacted",
    "waiting on", "remain to", "remains to", "on hold", "escalate",
    "risk", "concern", "issue", "gap", "missing",
]

POSITIVE_KEYWORDS = [
    "completed", "covered", "on track", "signed off", "approved", "resolved",
]


@dataclass
class ScheduleSignal:
    critical_task_count: int
    critical_tasks_slipped: int
    pct_critical_slipped: Optional[float]
    worst_variance_days: Optional[int]
    total_variance_flagged_tasks: int
    insufficient_data: bool


@dataclass
class MilestoneSignal:
    total_milestones: int
    red_milestones: int
    amber_milestones: int
    green_milestones: int
    not_started_overdue: int
    insufficient_data: bool


@dataclass
class BlockerSignal:
    flagged_comments: list[dict]
    blocker_count: int
    positive_count: int
    insufficient_data: bool


@dataclass
class ProjectSignals:
    project_name: str
    schedule: ScheduleSignal
    milestones: MilestoneSignal
    blockers: BlockerSignal
    budget_available: bool = False  # not present in current sample data schema
    reported_at_risk_level: Optional[str] = None
    reported_schedule_health: Optional[str] = None
    pct_complete: Optional[float] = None
    data_quality_notes: list[str] = field(default_factory=list)


def _parse_variance_days(value) -> Optional[int]:
    """Variance is stored as strings like '-2d', '6d', '0'. Extract signed days."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        if pd.isna(value):
            return None
        return int(value)
    s = str(value).strip().lower().replace("d", "")
    try:
        return int(s)
    except ValueError:
        return None


def compute_schedule_signal(project: ParsedProject) -> ScheduleSignal:
    tasks = project.tasks
    if "is_critical" not in tasks.columns or "variance" not in tasks.columns:
        return ScheduleSignal(0, 0, None, None, 0, insufficient_data=True)

    critical = tasks[tasks["is_critical"] == True]  # noqa: E712
    variances = critical["variance"].map(_parse_variance_days).dropna()

    slipped = variances[variances < 0]
    worst = int(variances.min()) if not variances.empty else None

    # Even when critical tasks exist, the variance figures themselves may be
    # entirely blank in the source file (seen in real UniSan data) -- that's
    # still "insufficient data" for this signal, not a clean 0% slippage.
    insufficient = len(critical) == 0 or len(variances) == 0

    return ScheduleSignal(
        critical_task_count=len(critical),
        critical_tasks_slipped=len(slipped),
        pct_critical_slipped=(len(slipped) / len(variances) * 100) if len(variances) else None,
        worst_variance_days=worst,
        total_variance_flagged_tasks=len(variances),
        insufficient_data=insufficient,
    )


def compute_milestone_signal(project: ParsedProject) -> MilestoneSignal:
    tasks = project.tasks
    if "schedule_health" not in tasks.columns:
        return MilestoneSignal(0, 0, 0, 0, 0, insufficient_data=True)

    health = tasks["schedule_health"].dropna().str.strip().str.lower()
    red = (health == "red").sum()
    amber = health.isin(["amber", "yellow"]).sum()
    green = (health == "green").sum()

    not_started_overdue = 0
    if "status" in tasks.columns and "end_date" in tasks.columns:
        today = pd.Timestamp.now().normalize()
        mask = (
            (tasks["status"].fillna("").str.strip().str.lower() == "not started")
            & (tasks["end_date"].notna())
            & (tasks["end_date"] < today)
        )
        not_started_overdue = int(mask.sum())

    return MilestoneSignal(
        total_milestones=int(red + amber + green),
        red_milestones=int(red),
        amber_milestones=int(amber),
        green_milestones=int(green),
        not_started_overdue=not_started_overdue,
        insufficient_data=(red + amber + green) == 0,
    )


def compute_blocker_signal(project: ParsedProject) -> BlockerSignal:
    if not project.comments:
        return BlockerSignal(flagged_comments=[], blocker_count=0, positive_count=0, insufficient_data=True)

    flagged = []
    blocker_count = 0
    positive_count = 0
    for c in project.comments:
        text_lower = c.text.lower()
        hit_blockers = [kw for kw in BLOCKER_KEYWORDS if kw in text_lower]
        hit_positive = [kw for kw in POSITIVE_KEYWORDS if kw in text_lower]
        if hit_blockers:
            blocker_count += 1
            flagged.append({
                "text": c.text,
                "matched_keywords": hit_blockers,
                "author": c.author,
                "timestamp": c.timestamp,
                "row_ref": c.row_ref,
            })
        if hit_positive:
            positive_count += 1

    return BlockerSignal(
        flagged_comments=flagged,
        blocker_count=blocker_count,
        positive_count=positive_count,
        insufficient_data=False,
    )


def compute_signals(project: ParsedProject) -> ProjectSignals:
    notes = [f"[{i.field}] {i.issue}" for i in project.data_quality_issues]

    schedule = compute_schedule_signal(project)
    milestones = compute_milestone_signal(project)
    blockers = compute_blocker_signal(project)

    if not blockers.flagged_comments and not project.comments:
        notes.append("No Comments sheet data available -- stakeholder sentiment signal is unavailable.")

    return ProjectSignals(
        project_name=project.project_name,
        schedule=schedule,
        milestones=milestones,
        blockers=blockers,
        budget_available=False,
        reported_at_risk_level=project.summary.get("at_risk_level"),
        reported_schedule_health=project.summary.get("schedule_health"),
        pct_complete=project.summary.get("pct_complete"),
        data_quality_notes=notes,
    )


if __name__ == "__main__":
    import sys
    from parser import parse_project_plan

    for path in sys.argv[1:]:
        project = parse_project_plan(path)
        signals = compute_signals(project)
        print(f"\n=== {signals.project_name} ===")
        print("Schedule:", signals.schedule)
        print("Milestones:", signals.milestones)
        print(f"Blockers: {signals.blockers.blocker_count} flagged, "
              f"{signals.blockers.positive_count} positive, "
              f"insufficient_data={signals.blockers.insufficient_data}")
        print("Reported (from Summary sheet) at_risk:", signals.reported_at_risk_level,
              "| schedule_health:", signals.reported_schedule_health,
              "| pct_complete:", signals.pct_complete)
        print("Data quality notes:")
        for n in signals.data_quality_notes:
            print("  -", n)
