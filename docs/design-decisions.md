# Design Decisions

## Why deterministic signals are separated from LLM reasoning
Schedule variance and blocker counts are exact numbers a PM can independently verify against
the spreadsheet. Computing them in plain pandas code (`signals.py`) rather than asking an LLM
to eyeball the rows means the same input always produces the same numbers, and a reviewer can
audit the arithmetic without needing to trust a model's math. The LLM (`agent.py`) is only
asked to do what it's genuinely better at than code: turning those numbers into a clear,
well-written explanation for a non-technical reader, in the same way a human analyst would
write up findings that a calculator produced.

## Why RAG status is rule-based, not LLM-decided
The status itself (`assign_rag_rule_based` in `agent.py`) is computed by a fixed, documented
formula (see `docs/rag-methodology.md`), not asked of the LLM. This means the RAG color is
reproducible and stable across reruns, and the LLM's role stays firmly explanatory rather than
decisional -- important for something feeding executive/client-facing reporting, where a
different color on a rerun with no data change would undermine trust in the whole system.

## Why "worst-of-with-override" instead of weighted scoring
A weighted average of five factors can quietly average away one severe problem. Worst-of
means one badly slipping critical task can't be diluted into an overall "fine" status by four
healthy-looking factors -- which matches how a PM would actually describe project risk in
conversation. The single-level override exists so one strong piece of mitigating evidence
(e.g., a documented recovery plan) can move the status without letting any one positive
comment swing a project from Red straight to Green.

## Why missing data is surfaced, not defaulted
Both sample project plans have real gaps: `Project_Plan_B` has an entirely empty `Comments`
sheet and blank variance figures on its critical tasks; both plans are missing budget/cost
columns entirely. The pipeline treats every one of these as "insufficient data," reported
explicitly as a caveat in the output, rather than silently treating a blank as zero-risk. In
an early build this distinction genuinely changed the schedule score for `Project_Plan_B`
(critical tasks existed, but their variance field was blank) -- see the caveat text in that
project's report.

## Why the agent's computed status can disagree with the file's self-reported status
Both sample files already contain a human-entered `Schedule Health` / `At Risk?` field. The
agent does not defer to it. In this cycle's data, the Titan project's file self-reports
**Green**, but the agent computes **Red**, because 100% of its critical-path tasks with
variance data have slipped (worst: 63 days). Surfacing that disagreement -- rather than
matching the file's stated status -- is the entire point of an independent reporting agent:
catching drift between what's reported and what the underlying plan actually shows.

## Why Phase 3 uses a portfolio-level LLM pass instead of one-slide-per-project
Concatenating five per-project summaries onto slides is not synthesis -- it's the same manual
report leadership was already getting, just auto-typed. The synthesizer (`synthesizer.py`)
is prompted specifically to find themes that recur *across* projects, distinguish genuinely
shared root causes from coincidence, and flag risks that are trending but not yet Red. When
there's no real shared theme (a real risk with only two sample projects), the prompt
instructs it to say so rather than manufacture a pattern.

## Why there's a rule-based fallback path with no API key
The pipeline runs end-to-end and produces real, useful output even with
`ANTHROPIC_API_KEY` unset (see `_fallback_explanation` in `agent.py` and
`_rule_based_synthesis` in `synthesizer.py`). This was a deliberate choice so the system
is gradeable/demoable without requiring a shared API key, and so CI (see
`.github/workflows/weekly_report.yml`) doesn't silently fail if a key isn't configured as a
repo secret.

## Known limitations
- **Budget burn is not implemented** because no sample project plan contains cost data; the
  scoring framework has a slot for it (`budget_available` flag) so it activates automatically
  once cost columns exist.
- **Trend-over-time** in the executive deck is illustrative rather than backed by multiple
  real weekly snapshots, since only one snapshot per project was provided. In production this
  would compare each week's `outputs/weekly_reports/<date>/` against prior weeks.
- **Blocker/sentiment detection is keyword-based**, not a trained classifier -- chosen for
  transparency (a reviewer can read `BLOCKER_KEYWORDS` in `signals.py` and know exactly why a
  comment was flagged) over marginal accuracy gains from a black-box model.
