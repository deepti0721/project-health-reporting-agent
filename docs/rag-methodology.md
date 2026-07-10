# RAG Methodology

## Purpose
Define, in advance of any coding, how project status is classified as Red, Amber, or Green,
so the classification is reproducible, auditable, and explainable to a non-technical
executive audience -- rather than an ad hoc judgment call made fresh each week.

## Signals used

| Signal | What it measures | Data source |
|---|---|---|
| **Schedule slippage** | % of critical-path tasks whose actual finish has slipped past baseline, and the size of the worst slip | `Variance`, `Baseline Finish`, `Critical?` columns on the task sheet |
| **Milestone health** | Proportion of tasks/milestones already tagged Red/Amber, plus tasks that are overdue and not yet started | `Schedule Health`, `Status`, `End Date` columns |
| **Blockers / stakeholder sentiment** | Frequency of blocker/delay/concern language in PM commentary | `Comments` sheet (free text) |
| **Budget burn** | Cost consumed vs. % complete | **Not available** in the current project plan format -- see Assumptions |

These four map to the assignment's suggested factors; budget is retained in the framework
so it activates automatically the moment cost data is added to a plan, without a redesign.

## Scoring rule: worst-of, with one-level override

1. Score each available signal independently as Red / Amber / Green using the thresholds below.
2. **Base status = the worst of the available signal scores.** This is chosen over a
   weighted-average score because it is easier to explain to a VP ("the project is Red
   because the critical path has slipped, full stop") and because averaging can mask a single
   severe problem behind several healthy-looking ones -- which is exactly the failure mode a
   status report is meant to prevent.
3. **Override:** the base status may be softened by exactly one level (Red→Amber or
   Amber→Green -- never Red→Green in one step) if there is explicit mitigating evidence in the
   PM comments (positive/resolution language outweighing blocker language). This keeps the
   system from being purely mechanical while bounding how much a single upbeat comment can move
   the needle.
4. A signal with **no usable data** does not contribute a color and does not default to Green.
   It is excluded from scoring and surfaced as a **data caveat** in the report instead, so
   missing data is visible to the reader rather than silently hidden inside a "healthy" status.

### Thresholds
- **Schedule:** >40% of critical tasks slipped → Red; 15-40% → Amber; <15% → Green
- **Milestones:** >15% of tasks Red-tagged, or >10 overdue-not-started → Red; >5% Red-tagged or any Amber/overdue → Amber; otherwise Green
- **Blockers:** ≥4 flagged comments → Red; 1-3 → Amber; 0 → Green

Thresholds are intentionally simple round numbers, documented here so they can be
recalibrated against real outcomes over time rather than treated as fixed truth.

## Assumptions
- **Budget/cost data is absent** from the sample project plan format, so budget burn is
  excluded from every assessment this cycle rather than estimated or defaulted to a color.
- **`#UNPARSEABLE` cells and blank fields** are treated as missing data, never as zero or
  worst-case.
- **The `Comments` sheet may be entirely empty** for a given project (observed in the sample
  data) -- this is treated as "stakeholder sentiment unavailable," not "no concerns raised."
- **A pre-existing `Schedule Health` / `At Risk?` value in the source file is informational,
  not authoritative** -- the agent computes its own status from underlying task data and will
  report when it disagrees with the file's self-reported status, since that disagreement is
  itself useful signal for leadership.
- **"Critical path" is defined by the plan's own `Critical?`/`Total Float` flags**, not
  independently recalculated from the dependency graph.
