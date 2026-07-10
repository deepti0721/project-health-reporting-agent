# Project Health Reporting Agent

Automated RAG (Red/Amber/Green) status reporting for Professional Services projects --
built so leadership gets a clear, explained status every week without chasing PMs, and a
synthesized executive presentation every month without anyone manually stitching slides
together.

**Tech stack:** Python · pandas · Claude API (Sonnet) · python-pptx / pptxgenjs · GitHub Actions

---

## What it does

1. **Reads** a real, messy project plan export (MS Project-style `.xlsx`, with blank cells,
   `#UNPARSEABLE` formula errors, and inconsistent columns) and normalizes it.
2. **Computes** deterministic health signals -- critical-path schedule slippage, milestone
   health, and blocker/sentiment signals extracted from PM commentary.
3. **Assigns** a RAG status using a fixed, documented rule (see
   [`docs/rag-methodology.md`](docs/rag-methodology.md)) -- not an LLM guess -- and uses an LLM
   only to explain that status in plain English for a non-technical reader.
4. **Synthesizes** RAG assessments across the whole project portfolio into cross-project
   themes, emerging risks, and recommendations -- not a project-by-project recap.
5. **Generates** a 7-slide, client-ready executive presentation from that synthesis.

Every step degrades gracefully: missing data is surfaced as an explicit caveat, never
silently defaulted to "healthy."

## Architecture

```
project plan (.xlsx)
        |
        v
  parser.py        --  normalizes messy Excel into a clean structure
        |
        v
  signals.py        --  deterministic, auditable metrics (variance %, blocker counts, ...)
        |
        v
  agent.py          --  rule-based RAG assignment + LLM plain-English explanation
        |
        v
  report.py         --  per-project weekly markdown report
        |
        v
  synthesizer.py     --  cross-project themes / risks / recommendations (Claude API)
        |
        v
  build_deck.js      --  7-slide executive .pptx (pptxgenjs)
```

## Quickstart

```bash
git clone <this-repo>
cd project-health-reporting-agent
pip install -r requirements.txt

cp .env.example .env
# edit .env and add your ANTHROPIC_API_KEY (get one at console.anthropic.com)
# -- or leave it blank; the agent still runs end-to-end using a rule-based
#    fallback explanation instead of the LLM reasoning layer.

# Run against one project plan:
python run.py --project data/sample_project_plans/Project_Plan_B.xlsx

# Run against every sample project plan:
python run.py --all
```

Reports land in `outputs/weekly_reports/<date>/`.

To regenerate the executive deck from the latest assessments:

```bash
cd src
python3 -c "
import json
from dataclasses import asdict
from parser import parse_project_plan
from signals import compute_signals
from agent import assess_project
from synthesizer import synthesize_portfolio
import glob

assessments = [assess_project(compute_signals(parse_project_plan(p)))
               for p in glob.glob('../data/sample_project_plans/*.xlsx')]
synthesis = synthesize_portfolio(assessments)
json.dump(
    {'as_of': '2026-07-09', 'assessments': [asdict(a) for a in assessments], 'synthesis': asdict(synthesis)},
    open('../outputs/monthly_deck/deck_payload.json', 'w'), indent=2, default=str,
)
"
node build_deck.js ../outputs/monthly_deck/deck_payload.json ../outputs/monthly_deck/executive_presentation.pptx
```

## RAG methodology (summary)

Status = the **worst** of: critical-path schedule slippage, milestone health, and
blocker/sentiment signals extracted from PM comments -- softened by at most one level when
there's clear mitigating evidence in the comments. A signal with no usable data is excluded
and surfaced as a caveat, never defaulted to Green. Budget burn is defined in the framework
but currently unused, since no sample project plan contains cost data.

Full framework and thresholds: [`docs/rag-methodology.md`](docs/rag-methodology.md)

## Sample output

Running against the two sample project plans in this repo:

| Project | Self-reported status | Agent-computed status | Why the agent disagreed |
|---|---|---|---|
| UniSan S2P Implementation | Red | **Red** | 42/383 tasks Red-flagged, 28 overdue-not-started; no Comments data available |
| Titan S2P Implementation | **Green** | **Red** | 100% of critical-path tasks with variance data have slipped, worst by 63 days |

The Titan disagreement is the interesting case: the source file's own `Schedule Health`
field says Green, but the underlying critical-path data says otherwise. Surfacing that gap is
the actual point of an independent reporting agent. Full reports:
[`outputs/weekly_reports/2026-07-09/`](outputs/weekly_reports/2026-07-09/).

## Design decisions & tradeoffs

See [`docs/design-decisions.md`](docs/design-decisions.md) for the reasoning behind:
why RAG status is rule-based rather than LLM-decided, why "worst-of" was chosen over a
weighted score, why missing data is surfaced rather than defaulted, and known limitations
(no budget signal, illustrative trend-over-time, keyword-based sentiment).

## Limitations / what I'd do with more time

- Budget/cost data isn't present in the sample project plans, so budget burn is defined in
  the methodology but not exercised. It would activate automatically once cost columns exist.
- Trend-over-time in the deck is illustrative -- the sample data is one snapshot per project.
  In production, `outputs/weekly_reports/<date>/` accumulates real history week over week.
- Sentiment/blocker detection is a transparent keyword scan, not a trained classifier --
  a deliberate accuracy/explainability tradeoff (see design decisions doc).

## Repository structure

```
├── src/                  # parser, signals, agent, report, synthesizer, deck builder
├── data/sample_project_plans/   # the two sample .xlsx files
├── outputs/
│   ├── weekly_reports/   # per-project markdown reports, one folder per run date
│   └── monthly_deck/     # the executive presentation + its JSON payload
├── docs/
│   ├── rag-methodology.md    # Phase 1 deliverable
│   └── design-decisions.md   # design rationale
├── tests/                # pytest suite run against the real sample files
├── .github/workflows/    # weekly scheduled run via GitHub Actions
└── run.py                # CLI entry point
```
