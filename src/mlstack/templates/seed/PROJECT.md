# PROJECT.md — Project Facts

Project-local facts for this experiment space. Read this file at **orient**
(session start / resume) alongside the store scan. It holds only facts specific
to this project; the generic methodology lives in [`protocols/methodology/`](protocols/methodology/)
(`SKILL.md`, `PRIORS.md`, `NULLS.md`, `PROTOCOL.md`, scaffolded by init). The append-only
knowledge ledger stays in `conclusions.md` — do not record conclusions here.

This is an empty template. Fill each section as the project establishes facts;
leave a section empty until there is something to record. Every entry should
link its evidence (Experiment Nodes, Comparisons, Decisions) and carry a date.
Do not invent numbers: record only what has actually been measured or decided.

<!-- Instruction: one row per prior that has been empirically tested. A prior is
     an assumption carried into the work; record what was tested, the verdict,
     and — when it held only partially — the narrowed boundary inside which it
     still holds. Never erase a falsified prior; mark it and keep the history. -->

## Tested priors

| Prior | Claim (assumption tested) | Evidence (nodes / comparisons) | Verdict (held / narrowed / falsified) | Narrowed boundary (scope where it still holds) | Recorded |
| ----- | ------------------------- | ------------------------------ | ------------------------------------- | ---------------------------------------------- | -------- |
|       |                           |                                |                                       |                                                |          |

<!-- Instruction: list the evaluation dimensions this project actually ranks on
     and, for each, the protection surface that must not regress. State why the
     dimension was chosen, its primary readout (the quantity reported), and the
     comparison form used to judge "better" (e.g. paired delta on a Comparable
     Set, interval on a declared Uncertainty Axis). One row per dimension. -->

## Evaluation dimensions & protection surfaces

| Dimension | Why chosen | Protection surface (must not regress) | Primary readout | Comparison form |
| --------- | ---------- | ------------------------------------- | --------------- | --------------- |
|           |            |                                       |                 |                 |

<!-- Instruction: define the independent unit at each level of the design — what
     varies independently and therefore what a replicate actually repeats.
     Record the nesting hierarchy (which level is contained in which) so spreads
     and intervals are attributed to the correct Uncertainty Axis. -->

## Unit levels

| Level | Independent unit (what varies independently) | Nested under | Nesting hierarchy / notes |
| ----- | -------------------------------------------- | ------------ | ------------------------- |
|       |                                              |              |                           |

<!-- Instruction: declare the deployment gates a result must meet before it may
     ship or unlock a pre-registered continuation. Give the threshold, the
     direction of better, and the priority order when gates conflict. Thresholds
     are frozen before the run and never relaxed afterwards to keep a result. -->

## Deployment gates

| Gate | Metric / readout | Threshold | Direction of better | Priority | Unlocks (continuation) |
| ---- | ---------------- | --------- | ------------------- | -------- | ---------------------- |
|      |                  |           |                     |          |                        |

<!-- Instruction: keep the ladder of effect-size claims this project has
     established, newest rung building on older ones. Record which entry a rung
     supersedes, its frontier state (active / superseded / expired), and the
     expiry or review trigger that would retire it. Append new rungs; never
     rewrite a historical one. -->

## Effect-size history

| Rung | Effect-size claim | Evidence (nodes / comparisons) | Supersedes (entry / rung) | Frontier state (active / superseded / expired) | Expiry / review trigger |
| ---- | ----------------- | ------------------------------ | ------------------------- | ---------------------------------------------- | ----------------------- |
|      |                   |                                |                           |                                                |                         |
