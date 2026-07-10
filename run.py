#!/usr/bin/env python3
"""
run.py
------
CLI entry point for the Project Health Reporting Agent.

Usage:
    python run.py --project data/sample_project_plans/Project_Plan_B.xlsx
    python run.py --all                       # run every plan in data/sample_project_plans/
    python run.py --all --out outputs/weekly_reports/2026-07-09

Loads ANTHROPIC_API_KEY from a .env file if present (via python-dotenv),
falling back to a deterministic rule-based explanation if no key is set.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from parser import parse_project_plan          # noqa: E402
from signals import compute_signals             # noqa: E402
from agent import assess_project                 # noqa: E402
from report import write_report                  # noqa: E402

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def run_one(path: Path, out_dir: Path, as_of: date) -> None:
    print(f"Processing {path.name} ...")
    project = parse_project_plan(path)
    sig = compute_signals(project)
    assessment = assess_project(sig)
    out_path = write_report(assessment, out_dir, as_of=as_of)
    print(f"  -> {assessment.rag_status} "
          f"({'LLM-assisted' if assessment.used_llm else 'rule-based fallback'}) "
          f"-> {out_path}")


def main():
    parser_ = argparse.ArgumentParser(description="Project Health Reporting Agent")
    parser_.add_argument("--project", type=str, help="Path to a single project plan .xlsx file")
    parser_.add_argument("--all", action="store_true",
                          help="Run every .xlsx file in data/sample_project_plans/")
    parser_.add_argument("--data-dir", type=str, default="data/sample_project_plans",
                          help="Directory of project plans to use with --all")
    parser_.add_argument("--out", type=str, default=None,
                          help="Output directory for the report (default: outputs/weekly_reports/<today>)")
    args = parser_.parse_args()

    as_of = date.today()
    out_dir = Path(args.out) if args.out else Path("outputs/weekly_reports") / as_of.isoformat()

    if args.all:
        data_dir = Path(args.data_dir)
        plans = sorted(data_dir.glob("*.xlsx"))
        if not plans:
            print(f"No .xlsx files found in {data_dir}")
            sys.exit(1)
        for p in plans:
            run_one(p, out_dir, as_of)
    elif args.project:
        run_one(Path(args.project), out_dir, as_of)
    else:
        parser_.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
