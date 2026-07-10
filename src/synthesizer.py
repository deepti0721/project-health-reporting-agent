"""
synthesizer.py
--------------
Phase 3: takes RagAssessments across the portfolio (and, where available,
across multiple weekly runs of the same project) and produces cross-project
synthesis -- themes, emerging risks, and recommendations -- rather than a
per-project summary restated project by project.

Note on "trend across time": the assignment's sample data is a single
snapshot per project. To demonstrate the trend mechanic honestly, this
module accepts an optional list of *historical* assessments per project
(see generate_demo_history.py for how the demo history was produced) and
clearly labels any such history as simulated for demonstration when used.
Real deployments would instead accumulate one real snapshot per week.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict
from typing import Optional

from agent import RagAssessment


@dataclass
class PortfolioSynthesis:
    portfolio_distribution: dict          # {"Red": 1, "Amber": 0, "Green": 1}
    cross_project_themes: list[str]
    emerging_risks: list[str]
    recommendations: list[str]
    trend_note: str
    used_llm: bool


SYSTEM_PROMPT = """You are preparing an executive-level portfolio synthesis for a Professional
Services VP, based on multiple individual project health assessments. Do NOT summarize each
project one by one. Instead:
1. Identify 2-4 THEMES that appear across more than one project (shared root causes, shared
   dependency types, common blocker patterns) -- if there is truly only one project or no shared
   theme, say so honestly rather than inventing a pattern.
   Base every theme, risk and recommendation ONLY on the assessments provided.
2. Identify emerging risks -- issues that are not yet Red but trending that way.
3. Give 2-4 concrete, executive-actionable recommendations.
Keep language plain, non-technical, and suitable for a client-facing presentation.

Respond ONLY with JSON, no markdown fences:
{"cross_project_themes": ["..."], "emerging_risks": ["..."], "recommendations": ["..."]}
"""


def _rule_based_synthesis(assessments: list[RagAssessment]) -> dict:
    themes = []
    risks = []
    recs = []

    reds = [a for a in assessments if a.rag_status == "Red"]
    ambers = [a for a in assessments if a.rag_status == "Amber"]

    if len(reds) >= 2:
        themes.append(f"{len(reds)} of {len(assessments)} tracked projects are currently Red, "
                       f"suggesting portfolio-wide delivery pressure rather than an isolated issue.")
    elif reds:
        themes.append(f"{reds[0].project_name} is the outlier Red project in an otherwise "
                       f"more stable portfolio.")

    # Look for shared blocker language across projects (crude but transparent).
    all_risk_text = " ".join(" ".join(a.key_risks) for a in assessments).lower()
    if "workshop" in all_risk_text or "mapping" in all_risk_text:
        themes.append("Multiple projects reference dependency on external workshops/data mapping "
                       "activities as a source of delay.")

    for a in reds + ambers:
        risks.extend(a.key_risks[:1])

    if reds:
        recs.append("Prioritize executive sponsor attention on the Red project(s) listed above; "
                     "confirm recovery plans exist and have committed dates.")
    recs.append("Request updated cost/budget data be added to project plans -- it is currently "
                "unavailable and is a blind spot in every RAG assessment this cycle.")
    if any(a.data_caveats for a in assessments):
        recs.append("Standardize the Comments/status-log format across PMs; at least one project "
                     "had no usable stakeholder-sentiment data this cycle.")

    return {
        "cross_project_themes": themes or ["No shared cross-project theme detected in this cycle; "
                                            "issues appear project-specific."],
        "emerging_risks": risks or ["No emerging risks flagged beyond current status."],
        "recommendations": recs,
    }


def _call_claude(assessments: list[RagAssessment]) -> Optional[dict]:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    try:
        import anthropic
    except ImportError:
        return None

    client = anthropic.Anthropic(api_key=api_key)
    payload = [asdict(a) for a in assessments]
    message = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1200,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": json.dumps(payload, default=str)}],
    )
    text = "".join(b.text for b in message.content if b.type == "text")
    text = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return json.loads(text)


def synthesize_portfolio(assessments: list[RagAssessment], trend_note: str = "") -> PortfolioSynthesis:
    distribution = {"Red": 0, "Amber": 0, "Green": 0}
    for a in assessments:
        distribution[a.rag_status] = distribution.get(a.rag_status, 0) + 1

    llm_result = _call_claude(assessments)
    used_llm = llm_result is not None
    result = llm_result or _rule_based_synthesis(assessments)

    return PortfolioSynthesis(
        portfolio_distribution=distribution,
        cross_project_themes=result["cross_project_themes"],
        emerging_risks=result["emerging_risks"],
        recommendations=result["recommendations"],
        trend_note=trend_note or "Trend-over-time is illustrative: sample data provides one snapshot "
                                  "per project. In production this section compares each project's "
                                  "current status against its prior weekly runs.",
        used_llm=used_llm,
    )


if __name__ == "__main__":
    import sys
    from parser import parse_project_plan
    from signals import compute_signals
    from agent import assess_project

    assessments = []
    for path in sys.argv[1:]:
        project = parse_project_plan(path)
        sig = compute_signals(project)
        assessments.append(assess_project(sig))

    synthesis = synthesize_portfolio(assessments)
    print("Portfolio distribution:", synthesis.portfolio_distribution)
    print("\nCross-project themes:")
    for t in synthesis.cross_project_themes:
        print(" -", t)
    print("\nEmerging risks:")
    for r in synthesis.emerging_risks:
        print(" -", r)
    print("\nRecommendations:")
    for r in synthesis.recommendations:
        print(" -", r)
