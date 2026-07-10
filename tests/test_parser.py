"""
Basic tests for parser.py and signals.py, run against the real sample data.
Run with: pytest tests/
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import pytest

from parser import parse_project_plan
from signals import compute_signals

DATA_DIR = Path(__file__).parent.parent / "data" / "sample_project_plans"
SAMPLE_FILES = sorted(DATA_DIR.glob("*.xlsx"))


@pytest.mark.parametrize("path", SAMPLE_FILES, ids=lambda p: p.name)
def test_parse_does_not_raise(path):
    project = parse_project_plan(path)
    assert project.project_name
    assert len(project.tasks) > 0


@pytest.mark.parametrize("path", SAMPLE_FILES, ids=lambda p: p.name)
def test_unparseable_cells_become_missing(path):
    project = parse_project_plan(path)
    for col in project.tasks.columns:
        if project.tasks[col].dtype == object:
            assert not (project.tasks[col] == "#UNPARSEABLE").any(), (
                f"#UNPARSEABLE leaked through in column {col}"
            )


def test_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        parse_project_plan("data/sample_project_plans/does_not_exist.xlsx")


@pytest.mark.parametrize("path", SAMPLE_FILES, ids=lambda p: p.name)
def test_signals_never_crash_on_missing_data(path):
    """Signals computation must degrade gracefully, never raise, even when
    a whole category of data (e.g. Comments) is missing."""
    project = parse_project_plan(path)
    signals = compute_signals(project)
    assert signals.project_name
    # insufficient_data flags must be real booleans, not silently skipped
    assert isinstance(signals.schedule.insufficient_data, bool)
    assert isinstance(signals.blockers.insufficient_data, bool)


def test_critical_flag_handles_float_encoding():
    """Regression test: source data encodes Critical? as 1.0/NaN, not True/False.
    A naive str(v) in ('true','1') check misses 1.0 -- this must not regress."""
    project = parse_project_plan(DATA_DIR / "S2P_Project_1.xlsx")
    assert project.tasks["is_critical"].sum() > 0, (
        "Expected at least one critical task to be detected from 1.0-encoded Critical? column"
    )
