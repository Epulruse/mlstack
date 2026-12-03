---
name: experiment-methodology
description: Experiment methodology for the Experiment Tree workflow - gap-finding, comparison design, isolation controls, preregistration, execution hygiene, attribution, and conclusion write-back. Use when proposing experiments, designing controls, preregistering readouts, interpreting metrics, attributing improvements or failures, or deciding branch continuation or closure. Applicable every experiment cycle - always-on discipline, not gated; adds no store schema fields and never replaces the Branch Decision Point or the human's Decision authority.
---

# Experiment Methodology

The value of an experiment cycle is decided by two things: picking the right **gap** at
proposal time, and accounting for the **artifact** before reading any number. Everything
else is mechanical.

This skill is generic. The project's effect-size history, evaluation dimensions, deployment
thresholds, and unit hierarchy live in the project-local `PROJECT.md`; read it at session
start and never treat its conclusions as universal laws.

## Phase 0: Find the gap, fix the dimensions

Read `PRIORS.md`. Write down this task's structural facts along the seven axes; turn each
into a prior and mark it against the current pipeline: **satisfied / partial / gap**.

Candidates are proposed only on gaps. A prior being true does not mean it is the bottleneck.

**Derive this task's evaluation dimension set** from the structural axes and write it down.
Dimensions do not substitute for one another: an improvement on one dimension is not
evidence that another has not degraded. At the same time declare the **protection surface**
— the dimensions this candidate is most likely to harm and that must therefore be reported
alongside.

For budgeting, consult the project's effect-size history in `PROJECT.md`. It carries an
expiry: once the frontier moves (e.g. the representation changed), re-estimate — do not
carry over the old ordering.

**Completion criteria**: the candidate points at a named gap; the dimension set and
protection surface are written down.

## Phase 1: Fix the comparison form

**This is the core of the skill.** Every later phase consumes its output.

A diagnostic quantity is not yet a diagnostic until you know **what an ideal model or a
no-effect model would read under the same caliber**. `NULLS.md` catalogs common artifacts
and their nulls.

Every primary readout declares four things:

- **null**: a number, a relation, a distribution, or a matched control
- **comparison form**: difference / ratio / bound / position / increment — pick one of five
  (definitions in `NULLS.md`)
- **direction**: which side is better
- **uncertainty**: an interval clustered at the estimand's unit

Use **difference** only when the difference has a clear statistical meaning. Otherwise use
a ratio, a threshold, a position in a null distribution, or an increment over a matched
control. Subtracting one RMSE from another does not yield an error component: decompose on
MSE, report on RMSE.

The null must discriminate for the decision. A null that every candidate beats is correct
and useless — replace it.

Write out the assumptions each null depends on. A reduced-assumption version is a
"fewer assumptions" or "different assumptions" variant — list its remaining assumptions too.

**Completion criteria**:
- [ ] Every primary readout has a null, comparison form, direction, and interval
- [ ] Every null's assumptions are stated, and the null separates the candidates
- [ ] Explanations like "noise / not learned" also carry a quantitative readout that can
      close the case

Readouts enter Phase 5 only with their comparison form attached.

## Phase 2: Isolation controls and isolation level

Pair every injected prior with a control and **declare the isolation level before the run
starts**:

| Level | Condition | Permitted claim |
|---|---|---|
| Strict isolation | Single factor; capacity and budget matched | Attribute to that prior |
| Partial isolation | Known co-changes present | The combined intervention works; list the co-changes |
| Exploratory | Mechanism cannot be isolated | Whether it is worth continued study |

The isolation level bounds the scope of the claim; it does not decide whether the run may
happen. When a perfect control cannot be constructed, declare "partial isolation", list the
co-changes, and proceed as usual.

Never re-label the isolation level after seeing results. To upgrade it, preregister again.

**Completion criteria**: every prior has a control and an isolation level; partial-isolation
co-changes are listed.

## Phase 3: Preregistration

`PROTOCOL.md` has the template. Before seeing any result, freeze: the **estimand**, caliber,
primary readouts and comparison forms, dimensions and protection surface, unit isolation,
power, support matching, gate priorities, and stopping conditions.

Write the estimand first: target population, target unit, target effect, conditioning. The
clustering level must not be below the target-unit level; otherwise narrow the inference
scope to the level the clustering supports.

Calibrate protection gates before freezing them: run a zero-training readout probe on the
baseline (or derive an analytic expectation) so no threshold is frozen that the control
itself violates. Prefer relative-to-control protections over absolute thresholds; an
absolute threshold requires its probe or analytic justification recorded in the
preregistration. Every gate states its direction explicitly (`PROTOCOL.md`).

Choose each gate's **role** before its form — the preference above is about calibration, not
about what a gate should block. Protection gates should guard **degeneracy** (an absolute
collapse floor the baseline clears) or stay **reported diagnostics** on the protection
surface, judged by the human at the BDP. A relative-to-control "must not worsen" gate is
legitimate only when the preregistration states the intervention's known trade-off direction
and why that dimension must not move: the bias-variance trade-off means an improvement may
legitimately worsen a protection dimension, and an automatic block on a dimension the
mechanism moves traps the gain itself (`PROTOCOL.md`).

When the head family changes (e.g. analytic Ridge → stochastic MLP), capacity/budget matching
is not operationalizable by inspection — effective capacity under weight decay + early
stopping is not comparable to an analytic penalty by reading the config. Before freezing the
change, run a cheap validation-only regularization/trajectory calibration probe (never the
test set) and record the chosen setting and its validation evidence in the preregistration
(`PROTOCOL.md`). The probe must also check the protection surface (e.g. validation spread and
within-unit ratios) against the gate thresholds about to be frozen, so the preregistration
does not freeze a gate the calibrated design predictably trips. The probe is calibration
diagnostics, not an experiment node.

**Completion criteria**: the template is filled and frozen; protection gates carry a
calibration basis, a stated direction, and a role (degeneracy floor, or relative-to-control
with the stated trade-off direction); a head-family change carries its validation-only
calibration probe (chosen setting + val evidence + protection-surface check against the
frozen gate thresholds); the slot for post-hoc add-on tests is left empty and marked
post-hoc.

## Phase 4: Run

Finish zero-training diagnostics before spending any training budget. Numerical hygiene:
see `PROTOCOL.md`. A reduced-budget smoke test validates the contract surface only (I/O,
shapes, gate plumbing) — not full-training dynamics; a smoke pass is not dynamics evidence.

Protection-gate thresholds were calibrated in Phase 3. A block on an uncalibrated threshold
the baseline itself violates is a calibration artifact: surface it at the next Branch
Decision Point with the probe readout — the frozen gate is never relaxed in place.

## Phase 5: Attribution

Every claim names the **dimension** it lands on and gives that dimension's comparison-form
result and control increment. Report the protection surface declared in Phase 0 alongside.

"Information" splits into three questions with different evidence types and different
wording:

1. **Incremental information exists in the representation**: capacity-matched probes,
   cross-validation, regularization sensitivity.
2. **The current readout exploits it**: swap the readout method on the same representation.
3. **The new representation brings a transferable increment**: out-of-group evaluation on
   independent units.

With only question-2 evidence, the claim must be worded "the readout improved" — not "the
representation gained information"; the latter requires question-1 evidence.

**Completion criteria**: every claim has all four — dimension, comparison-form result,
control increment, isolation level.

## Phase 6: Write back to the conclusion ledger

Every conclusion carries confidence, boundaries, evidence, and estimand. When revising,
write separately what this cycle **strengthened** and what it **weakened**. Keep historical
counter-examples.

After updating the effect-size history, note which version it supersedes and whether the
frontier has moved.

## Hand back to the human

State the situation and ask when any of these holds:

- Gates conflict and no preregistered priority exists.
- A choice would require touching an already-exposed test set.
- A low-confidence hard constraint would be introduced.
- Numbers are not reproducible.
- The clustering level is below the target unit.

## Integration with the Experiment Tree workflow

This skill is the methodology layer of the Experiment Tree workflow
(`protocols/workflow.md`); vocabulary authority is `GLOSSARY.md`. It applies **every
experiment cycle** — it is not gated like `multi-model-consult`. It makes **zero
store-schema changes**: everything below lands in existing prose fields, the free
`hyperparams` subtree, and frozen **Gates**.

**Project-local references.** `mlstack init` scaffolds this bundle's four files into the
project's **`protocols/methodology/`** — the working copy is project-local, searchable,
and drivable offline (no plugin install needed). The plugin bundle
(`skills/experiment-methodology/`) is the distribution source; init copies it
project-local. The relative reference links (`PRIORS.md`, `NULLS.md`, `PROTOCOL.md`)
resolve alongside this file in either location.

### Phases ↔ Roles

The phases are work content for the workflow's four **Roles** — outsourceable units of work
under the delegation-first ruling, not a sequential enactment mode:

| Phases | Role | Work unit |
|---|---|---|
| 0–3 (gap, comparison form, isolation, preregistration) | **proposer** | planned nodes + hypothesis/derivation |
| 4 (run, numerical hygiene) | **executor** | contract subprocess runs |
| 5 (attribution) | **analyst** | node `analysis` + Comparison verdict |
| 6 (conclusion write-back) | **recorder** | node / Decision / Comparison / ledger text |

The **hand-back-to-the-human** triggers above join the loop's BDP return triggers (gate
block, allowance exhausted, debug cap, anomaly, hypothesis failure): surface them at the
next **Branch Decision Point**. The BDP itself stays with the human + driving agent — never
outsourced — and the human's **Decision** authority is unchanged.

### Records ↔ methodology

- **Preregistration (Phase 3)** → the **Frozen Config**: estimand, caliber, comparison
  forms, dimensions/protection surface, isolation level, and gate priorities go into
  `hypothesis` / `derivation` prose; thresholds and power/support settings into the free
  `hyperparams` subtree; thresholds the entrypoint evaluates become frozen **Gates**
  emitting `gate.*` diagnostics. No new schema fields. The config freeze on entering
  `running` is the preregistration freeze; a changed preregistration is a new node with the
  old one as parent, never an edit.
- **Attribution (Phase 5)** → the node's mutable `analysis` (conclusion against its
  **Hypothesis**: supported / refuted / uncertain) and the **Comparison** `verdict` prose,
  written in the attribution report format of `PROTOCOL.md`.
- **Write-back (Phase 6)** → the optional root `conclusions.md` **Conclusion** ledger, using
  the extended entry format in `PROTOCOL.md` (adds estimand, boundaries, and direction to
  the numbered statement + confidence grade + evidence links). The append-only rules are
  identical: no erasing historical counter-examples; re-grading an old conclusion is a new
  entry, never an edit.
- **Project facts** → the project-local root `PROJECT.md` (effect-size history, chosen
  dimensions, unit hierarchy, deployment thresholds, tested-prior records). Read it at
  **orient**; it is project-local and never bundled with this skill.

### Boundaries that stay unchanged

- **Single ranking axis.** The node's **Primary Metric** remains the one ranking axis inside
  a **Comparable Set**. The skill's dimension set and protection surface are
  **Diagnostic Metric**-layer reporting in prose — never a second ranking axis, never a
  re-declared primary.
- **Evidence floor.** The store's machine floor for `claim: confirmed` — delta greater than
  the range across **≥2 independent replicates** (`seed_semantics: init` only) — is
  unchanged. The skill's richer attribution discipline (nulls, comparison forms, isolation
  levels, clustered intervals) governs the **prose claims**; it never lowers or replaces the
  machine floor. Clustered intervals are reported as labelled diagnostics with their
  **Uncertainty Axis** declared; an interval speaks only for its own axis.
- **Gates.** A failed gate still mechanically blocks the branch's pre-registered
  continuations until a human override at a BDP; continuing past it means a new
  pre-registered gate, never a relaxed one. The skill's "never re-label isolation, never
  upgrade post-hoc" rules ride on the same freeze.

References: `PRIORS.md` (structural axes, gap determination, channels and matched
controls), `NULLS.md` (artifact catalog and comparison forms), `PROTOCOL.md` (estimand,
preregistration template, hygiene, report formats, branch continuation). They sit
alongside this file — project-local at `protocols/methodology/` after init (the plugin
bundle is the distribution source; init copies it project-local). Project facts:
`PROJECT.md`.
