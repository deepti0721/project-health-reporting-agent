"""
agent.py
--------
The reasoning layer. Takes the deterministic ProjectSignals computed by
signals.py and produces a RAG status with a plain-English explanation.

Design choice: the RAG status itself is assigned by a deterministic
worst-of-with-override rule (see `assign_rag_rule_based`), NOT by asking the
LLM to invent a color. This keeps the status auditable and reproducible --
the same signals always produce the same status. The LLM's job is narrower
and better suited to it: turning a handful of numbers and quotes into a
clear, human-readable explanation of *why*, and calling out anything the
rule-based layer couldn't evaluate due to missing data.

If ANTHROPIC_API_KEY is not set, the module falls back to a deterministic
template-based explanation so the pipeline still runs end-to-end (useful for
CI, offline demos, or grading without needing to hand out an API key).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict
from typing import Optional

from signals import ProjectSignals

RAG = str  # "Red" | "Amber" | "Green"

MODEL = "claude-sonnet-4-6"

SYSTEM_PROMPT = """You are a Professional Services project health reporting assistant.
You are given pre-computed, deterministic signals about a project (schedule variance,
milestone health, blockers extracted from PM comments) and a RAG status that was already
assigned by a rule-based methodology. Your job is NOT to re-decide the RAG status --
it is fixed. Your job is to explain it clearly in plain English for a non-technical
executive audience.

Rules:
- Reference specific numbers and, where available, specific flagged comments.
- Keep it to 3-5 sentences.
- If a signal is marked as unavailable/insufficient data, say so explicitly rather
  than ignoring it or assuming a best/worst case.
- Do not invent facts that are not present in the provided signals.
- Do not change or second-guess the RAG status you are given.
- Write for someone who will not open the underlying spreadsheet.

Respond ONLY with a JSON object, no markdown fences, no preamble:
{"reasoning": "...", "key_risks": ["...", "..."], "data_caveats": ["...", "..."]}
"""


@dataclass
class RagAssessment:
    project_name: str
    rag_status: RAG
    rule_trace: list[str]
    reasoning: str
    key_risks: list[str]
    data_caveats: list[str]
    used_llm: bool


def assign_rag_rule_based(signals: ProjectSignals) -> tuple[RAG, list[str]]:
    """
    Worst-of-with-override methodology (see docs/rag-methodology.md).

    1. Compute a candidate status per factor.
    2. Base status = worst factor.
    3. Allow ONE level of upward override if there is clear mitigating
       evidence (e.g. a documented recovery/mitigation comment) -- this is
       intentionally conservative: override never applies from Red to Green
       in one step, only Red->Amber or Amber->Green.
    4. Any factor with insufficient data does not contribute a color; it is
       surfaced as a caveat instead of being defaulted to Green.
    """
    trace = []
    candidates = []

    # --- Schedule factor ---
    sched = signals.schedule
    if sched.insufficient_data:
        trace.append("Schedule: insufficient data (critical-path variance not available) -- excluded from scoring")
    else:
        pct = sched.pct_critical_slipped or 0
        if pct > 40:
            candidates.append("Red")
            trace.append(f"Schedule: RED -- {pct:.0f}% of critical-path tasks with variance data have slipped "
                          f"(worst: {sched.worst_variance_days}d)")
        elif pct > 15:
            candidates.append("Amber")
            trace.append(f"Schedule: AMBER -- {pct:.0f}% of critical-path tasks slipped")
        else:
            candidates.append("Green")
            trace.append(f"Schedule: GREEN -- {pct:.0f}% of critical-path tasks slipped")

    # --- Milestone factor ---
    ms = signals.milestones
    if ms.insufficient_data:
        trace.append("Milestones: insufficient data -- excluded from scoring")
    else:
        red_pct = (ms.red_milestones / ms.total_milestones * 100) if ms.total_milestones else 0
        if red_pct > 15 or ms.not_started_overdue > 10:
            candidates.append("Red")
            trace.append(f"Milestones: RED -- {ms.red_milestones}/{ms.total_milestones} tasks flagged Red "
                          f"({red_pct:.0f}%), {ms.not_started_overdue} overdue tasks not yet started")
        elif red_pct > 5 or ms.amber_milestones > 0 or ms.not_started_overdue > 0:
            candidates.append("Amber")
            trace.append(f"Milestones: AMBER -- {ms.red_milestones} Red / {ms.amber_milestones} Amber tasks, "
                          f"{ms.not_started_overdue} overdue-not-started")
        else:
            candidates.append("Green")
            trace.append("Milestones: GREEN -- no Red/Amber tagged tasks, nothing overdue")

    # --- Blocker / sentiment factor ---
    bl = signals.blockers
    if bl.insufficient_data:
        trace.append("Blockers/sentiment: insufficient data (no Comments sheet content) -- excluded from scoring")
    else:
        if bl.blocker_count >= 4:
            candidates.append("Red")
            trace.append(f"Blockers: RED -- {bl.blocker_count} comments flag blockers/delays/concerns")
        elif bl.blocker_count >= 1:
            candidates.append("Amber")
            trace.append(f"Blockers: AMBER -- {bl.blocker_count} comment(s) flag blockers/delays/concerns")
        else:
            candidates.append("Green")
            trace.append("Blockers: GREEN -- no blocker language detected in PM comments")

    # --- Budget factor (not in current data schema) ---
    if not signals.budget_available:
        trace.append("Budget: no cost/budget columns present in source data -- excluded from scoring "
                      "(see Assumptions in RAG methodology doc)")

    if not candidates:
        trace.append("No usable signals at all -- defaulting to Amber to force human review "
                      "rather than silently reporting Green.")
        return "Amber", trace

    order = {"Green": 0, "Amber": 1, "Red": 2}
    worst = max(candidates, key=lambda c: order[c])
    trace.append(f"Base status = worst factor = {worst}")

    # Override check: only applies going FROM Red or Amber, one level up,
    # and only when there's explicit positive/mitigating comment evidence.
    final = worst
    if worst in ("Red", "Amber") and bl.positive_count > 0 and bl.blocker_count <= bl.positive_count:
        levels = ["Red", "Amber", "Green"]
        final = levels[levels.index(worst) + 1]
        trace.append(f"Override: mitigating positive comments outweigh blocker comments -- "
                      f"softened {worst} to {final}")

    trace.append(f"Final status: {final}")
    return final, trace


def _fallback_explanation(signals: ProjectSignals, rag: RAG, trace: list[str]) -> RagAssessment:
    """Deterministic explanation used when no API key is available."""
    parts = [f"This project is currently {rag}."]
    if not signals.schedule.insufficient_data:
        parts.append(
            f"{signals.schedule.pct_critical_slipped:.0f}% of critical-path tasks with variance data "
            f"have slipped, with the worst task running {abs(signals.schedule.worst_variance_days or 0)} "
            f"days behind its baseline."
        )
    else:
        parts.append("Critical-path variance data was not available for this project, so schedule slippage "
                      "could not be independently verified.")

    ms = signals.milestones
    if not ms.insufficient_data:
        parts.append(f"{ms.red_milestones} of {ms.total_milestones} tracked tasks are flagged Red and "
                      f"{ms.not_started_overdue} tasks are overdue and not yet started.")

    if signals.blockers.blocker_count:
        sample = signals.blockers.flagged_comments[0]["text"]
        parts.append(f"PM comments flag {signals.blockers.blocker_count} open concern(s), for example: "
                      f"\"{sample}\".")
    elif signals.blockers.insufficient_data:
        parts.append("No PM comment log was available, so stakeholder sentiment could not be assessed.")

    caveats = []
    if not signals.budget_available:
        caveats.append("Budget/cost data is not present in the source file; budget burn was excluded from scoring.")
    if signals.schedule.insufficient_data:
        caveats.append("Critical-path variance figures were blank for this project's critical tasks.")
    if signals.blockers.insufficient_data:
        caveats.append("No Comments sheet content was available for stakeholder sentiment analysis.")

    return RagAssessment(
        project_name=signals.project_name,
        rag_status=rag,
        rule_trace=trace,
        reasoning=" ".join(parts),
        key_risks=[c["text"] for c in signals.blockers.flagged_comments[:3]] or ["No specific blockers flagged in available data."],
        data_caveats=caveats,
        used_llm=False,
    )


def _call_claude(signals: ProjectSignals, rag: RAG, trace: list[str]) -> Optional[dict]:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    try:
        import anthropic
    except ImportError:
        return None

    client = anthropic.Anthropic(api_key=api_key)
    payload = {
        "project_name": signals.project_name,
        "assigned_rag_status": rag,
        "rule_trace": trace,
        "schedule_signal": asdict(signals.schedule),
        "milestone_signal": asdict(signals.milestones),
        "blocker_signal": {
            "blocker_count": signals.blockers.blocker_count,
            "positive_count": signals.blockers.positive_count,
            "insufficient_data": signals.blockers.insufficient_data,
            "flagged_comments": signals.blockers.flagged_comments[:5],
        },
        "budget_available": signals.budget_available,
        "reported_at_risk_level": signals.reported_at_risk_level,
        "reported_schedule_health": signals.reported_schedule_health,
        "pct_complete": signals.pct_complete,
    }

    message = client.messages.create(
        model=MODEL,
        max_tokens=1000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": json.dumps(payload, default=str)}],
    )
    text = "".join(block.text for block in message.content if block.type == "text")
    text = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return json.loads(text)


def assess_project(signals: ProjectSignals) -> RagAssessment:
    rag, trace = assign_rag_rule_based(signals)

    llm_result = _call_claude(signals, rag, trace)
    if llm_result is not None:
        return RagAssessment(
            project_name=signals.project_name,
            rag_status=rag,
            rule_trace=trace,
            reasoning=llm_result.get("reasoning", ""),
            key_risks=llm_result.get("key_risks", []),
            data_caveats=llm_result.get("data_caveats", []),
            used_llm=True,
        )

    return _fallback_explanation(signals, rag, trace)


if __name__ == "__main__":
    import sys
    from parser import parse_project_plan
    from signals import compute_signals

    for path in sys.argv[1:]:
        project = parse_project_plan(path)
        sig = compute_signals(project)
        assessment = assess_project(sig)
        print(f"\n=== {assessment.project_name} ===")
        print(f"RAG Status: {assessment.rag_status}  (LLM used: {assessment.used_llm})")
        print("\nRule trace:")
        for t in assessment.rule_trace:
            print(" -", t)
        print("\nReasoning:")
        print(" ", assessment.reasoning)
        print("\nKey risks:")
        for r in assessment.key_risks:
            print(" -", r)
        print("\nData caveats:")
        for c in assessment.data_caveats:
            print(" -", c)
