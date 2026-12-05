# PROTOCOL

Reference for preregistration, numerical hygiene, attribution, and write-back.
Follow the order of work in [the workflow](../workflow.md#the-loop).

Readout-side artifacts and comparison forms live in `NULLS.md`; priors and controls in
`PRIORS.md`. This file is generic; the project's threshold values and unit hierarchy live in
`PROJECT.md`.

---

## Estimand

State clearly what is being estimated before talking about numbers. Four questions:

- **Target population**: which new units the inference must cover (new individuals / new
  groups / new sites / new time periods / within the known library)
- **Target unit**: over which unit the effect is averaged
- **Target effect**: mean difference / MSE difference / ranking increment / calibration
  error / coverage
- **Conditioning**: unconditional, or conditioned on some subset

Rules:

- The clustering level must not be below the target-unit level. Clustering by individual
  does not authorize inference about new groups outside the observed ones.
- When the clustering level is below the target unit, narrow the inference scope to the
  level the clustering supports and write it into the conclusion's boundaries.
- Data often has several nesting levels (individual, group, site, time, annotator). The
  target unit determines the clustering level, not the reverse.
- Conditioning on the outcome variable (grouping by ground truth, grouping by error)
  introduces a selection artifact; take the corresponding entry from `NULLS.md`.
- The same candidate can have effects of different signs under different estimands. Reports
  bind to the estimand; never write them detached from it.

## Caliber: existence vs deployment

The two question types get separate proposals and their own criteria.

**Existence**: "Does this information or this increment exist?"
Criteria = isolated-control increment + comparison-form result + clustered interval.
Aggregate worsening is allowed.

**Deployment**: "Can this candidate go live safely?"
Criteria = the preregistered protection gates, held jointly for the population, subgroups,
and other tasks.

When existence holds but deployment has not passed, switch to a read-only recheck: freeze
both predictions, run a calibration decomposition, and see whether the centering and ranking
gains survive calibration. Zero training cost.

This path is especially worth taking when the improvement lands on the side calibration
cannot create.

## Declare the deployment target first

The deployment target decides which dimension you are allowed to trade off:

- **Point estimation**: MSE/RMSE; accept conditional-mean shrinkage.
- **Retrieval or ranking**: monotone rescaling is completely inert; only order matters.
- **External-scale annotation**: define the scale first and validate calibration and
  interpretability; variance matching is only one possible target.

Report rank correlation alongside: monotone calibration does not change order, and
ranking-type metrics are a cleaner readout of discrimination information.

## Unit isolation

An admission gate, in force before any new latent vector is extracted.

Effective sample size = number of independent units. Intervals cluster by independent unit.
Repeated observations, multiple windows of the same individual, and multiple records of the
same group are not independent replicate confirmations.

Under the same material, same model, same seed, the difference between a random split and a
target-unit-isolated split is the leakage share. The two splits differ only in the isolation
method; everything else is aligned item by item.

## Clustered power

Ranking waits for the interval to speak. Compute the half-width first, then decide whether a
ranking claim is allowed.

Assumption grid: pairs per unit, disagreement rate, ICC. The grid must cover the realistic
range; reporting only the favorable cell is post-hoc selection.

When the interval crosses zero, report direction only. Small-sample results serve as
directional corroboration; do not treat them as equal to large-sample controls.

## Support and budget matching

Align item by item before subtracting: input support, layers and structure, readout capacity,
regularization grid, split, target caliber, numerical settings.

Cross-model comparisons with different input supports do not support single-factor causality.
Stage comparisons within the same frozen model are the clean localization. Stages of
different dimensionality sharing one regularization grid does not mean equal capacity.

**Head-family changes require a calibration probe.** When the readout head family changes
(e.g. analytic Ridge → stochastic MLP), "capacity/budget matched" is not operationalizable by
inspection: an MLP's effective capacity under weight decay + early stopping is not comparable
to a Ridge penalty coefficient by reading the config. Before freezing such a change, run a
cheap **validation-only** regularization/trajectory calibration probe (never the test set) and
record the chosen setting and its validation evidence in the preregistration. The probe must
also evaluate **protection-surface** behavior (e.g. validation spread and within-unit ratios)
against the gate thresholds about to be frozen, so the preregistration does not freeze a gate
the calibrated design predictably trips. The probe is calibration diagnostics, not an
experiment node.

## Numerical hygiene

These are pitfalls the environment will not volunteer.

**Batch-size determinism**
The same input can produce non-zero coordinate differences under different batch sizes, even
after disabling low-precision matrix multiplication. For formal extraction, fix the batch
size and record it; never mix batch sizes. Multiple batch sizes are only for quantifying
sensitivity — a relaxed tolerance is not value-by-value identity.

**Short inputs and boundary padding**
Frameworks may repeat or pad inputs shorter than the required length. Verify this behavior
independently. A padded input is not an independent short context; do not claim short-window
conclusions from it.

**Weight loading**
Load all required keys strictly, explicitly exclude irrelevant keys, and let a missing load
fail loudly. Key renames across versions get an explicit name mapping, and verify the tensors
are unchanged.

**Hashes and replay**
Source revision, weight hashes, checksum recomputation after download, cache and array
hashes, replay of the original inputs under deterministic settings. Freeze all of it before
evaluation.

**Independent verification**
Independently refit the readout, reconstruct selected parameters and predictions,
independently recompute interval coordinates, cross-check stratified intervals with an
independent counting method. Write conclusions only after verification passes.

**Smoke-test scope**
A reduced-budget smoke test validates the contract surface only — I/O, output shapes, gate
plumbing. It does not reveal full-training dynamics: early-stopping and overfitting behavior
at the real budget are invisible in it. Before freezing a training design, check a validation
trajectory (or a cheap full-budget dry run); a smoke pass is not dynamics evidence.

## Exposure and post-hoc

Historical validation and test sets exposed multiple times do not count as fresh external
confirmation.

Mark post-hoc add-on tests explicitly as post-hoc and preregister them for the next cycle.
External results serve as directional reports only; never back-select candidates, layers,
thresholds, or checkpoints from them. An add-on test registered after seeing the main
analysis must say plainly that it is an add-on.

Isolation levels likewise are never upgraded post-hoc. To upgrade, preregister again.

## Protection gates: calibrate before freezing

Before freezing protection thresholds, run a **zero-training readout probe** on the baseline
under the same caliber (or derive an analytic expectation) and calibrate the thresholds
against it. A threshold frozen without a probe may be one the baseline itself violates; the
resulting gate block is a calibration artifact, not evidence against the candidate.

**Choose the gate's role before its form.** Protection surfaces exist to be **reported
alongside** for human judgement; freezing one as a blocking gate is the exception, not the
default. A protection gate should guard **degeneracy** — an absolute collapse floor (e.g. a
spread ratio below a sanity bound), calibrated so the baseline itself clears it — or the
readout should stay a **reported diagnostic**, with the human judging the trade-off at the
**Branch Decision Point**.

**Relative-to-control "must not worsen" gates need a trade-off rationale.** A
relative-to-control protection gate is legitimate only when the preregistration explicitly
states the intervention's known trade-off direction and why that dimension must not move.
The bias-variance trade-off means an improvement may legitimately worsen a protection
dimension: a mechanism that gains accuracy through additional shrinkage moves spread
readouts by design. Freezing "must not worsen vs the control" on a dimension the intervention
is expected to move traps the mechanism that produces the gain — that is a human judgement
call at the BDP (override path), not an automatic block. For dimensions the intervention
moves, prefer a degeneracy floor plus the reported protection surface. The relative-form
preference below concerns calibration (like with like), not what a protection gate should
block.

**Prefer relative-to-control protections**: the candidate's ratio against the control's
ratio on the same protection readout, with the direction stated — e.g. candidate / control
≤ 1 when lower is better, ≥ 1 when higher is better. A relative gate compares like with
like; an absolute level the control itself violates cannot manufacture a block.

**Absolute thresholds require justification**: the probe readout or the analytic expectation
must be recorded in the preregistration. An absolute protection gate without it is
uncalibrated.

Every protection gate states its **direction** explicitly — which side of the threshold
passes. A threshold without a direction cannot be evaluated.

This is design-time guidance only: whatever **is** frozen as a gate still mechanically blocks
the branch's pre-registered continuations until a human override at a BDP — seed-only
replicates are not exempt — and a frozen gate is never relaxed in place (`workflow.md`).

## Preregistration template

Freeze the applicable design choices before seeing the candidate's results. Start with the
full template for a new design. For a follow-up, cite the frozen design by node ID (and the
relevant section if needed), then record changes. Revisit any affected readouts, controls,
support and Gates; an unchanged choice need not be copied into another prose checklist.

```
Candidate:           <name>
Estimand:
  Target population: <new individuals | new groups | new sites | new time periods | within the known library>
  Target unit:       <...>
  Target effect:     <mean difference | MSE difference | ranking increment | calibration error>
  Conditioning:      <unconditional | outcome subset (take the selection entry from NULLS.md)>
  Inference scope:   <which level the clustering supports>
Gap:                 <prior | evidence: tested / untested | pipeline fit: satisfied / partial / gap>
Channel/strength:    <soft → hard | rationale>
Implicit audit:      <which invariances the current architecture asserts that I never chose>
Isolation control:   <design>
Isolation level:     <strict | partial | exploratory>
Co-changes:          <list item by item when partial isolation>
Dimensions/protection surface: <this task's dimension set | dimensions that must be reported alongside>
Primary readouts/comparison forms: <each readout → null, difference/ratio/bound/position/increment, direction | delta sign: MINIMIZE → reference − candidate, MAXIMIZE → candidate − reference (positive = improvement)>
Caliber:             <existence | deployment>   Deployment target: <point estimation | ranking | scale>
Split:               <independent-unit definition, level ≥ target unit>
Power:               <assumption grid → half-width | can ranking be claimed>
Support matching:    <input/layers/readout/regularization/split/numerics, item by item | head-family change → val-only calibration probe: chosen setting + val evidence + protection-surface check vs gate thresholds>
Gates and priority:  <each gate → threshold, direction, calibration basis (probe / analytic / relative-to-control), role (degeneracy floor | relative-to-control + stated trade-off direction) | frozen>
Extension/stopping:  <frozen>
Post-hoc slot:       <leave empty, mark post-hoc>
```

**Delta sign convention.** For a MINIMIZE primary (lower is better), the improvement delta =
reference − candidate; for MAXIMIZE, candidate − reference — positive always means
improvement. The convention is frozen with the preregistration, and every comparison verdict
must use it consistently: a delta signed against the declared direction is a reporting
error, not a result. Raw arithmetic forms (e.g. candidate − control) are signed quantities;
re-sign them per the declared direction when reporting improvement deltas or verdicts.

## Attribution report format

```
Estimand:          <population | unit | effect | conditioning>
Dimension:         <which dimension it lands on>
Readout:           <value> [interval]
Null:              <value/relation/distribution/control | assumptions it depends on>
Comparison form:   <difference | ratio | bound | position | increment>
Result:            <quantity computed by that form> [interval]
Control increment: <delta vs control, signed per the preregistered direction convention> [interval]
Isolation level:   <strict | partial | exploratory>
Claim:             <the part jointly supported by all four>
Boundaries:        <post-hoc? power? support mismatch? exposure? inference scope?>
```

Result and control-increment signs follow the delta sign convention frozen in the
preregistration (MINIMIZE: reference − candidate; MAXIMIZE: candidate − reference;
positive = improvement).

The claim's scope is the intersection of the four: comparison-form result, control increment,
isolation level, dimension. When any of them crosses zero or is downgraded, write direction
and conditions — do not write a fix.

Report the protection surface alongside; an absent protection surface counts as not
evaluated, not as not degraded.

Separate three claims about information. Capacity-matched probes, cross-validation and
regularization sensitivity test whether the representation contains incremental signal.
Swapping the readout on the same representation tests whether the readout exploits it.
Evaluation on independent, out-of-group units tests whether an increment transfers. A
better readout alone does not establish new information in the representation.

## Conclusion ledger entry format

```
<number> | <one-sentence conclusion>
Confidence: high | medium | low | undetermined
Estimand:   <population | unit | effect | conditioning>
Evidence:   <numbers + intervals + links>
Boundaries: <narrowed to where | non-single-factor? | what is not guaranteed>
Direction:  <this cycle strengthened X | weakened Y>
```

Confidence attaches only to that statement and its boundaries, not to universal validity.
High = sufficient direct verification; medium = local evidence supports it, generalization
limited; low = preliminary signal; undetermined = cause not identified.

When revising an entry, write strengthening and weakening separately. New conclusions keep
historical counter-examples; they constrain the new conclusion's scope of applicability.

**Effect-size history entries** add two fields:

```
Supersedes:     <identifier of the previous ladder version>
Frontier state: <representation/data scale/target caliber changed? | re-estimate needed?>
```

## Branch continuation

- Same-type search for 2–3 consecutive cycles with effect size ≤ noise and mostly crossing
  zero → downgrade to read-only; stop the same-type search.
- Existence holds, deployment not passed → read-only revival; preregister, then run the
  calibration decomposition.
- Insufficient power → report direction only; wait for the interval.
- Readout already at its analytic optimum → take the analytic solution directly; give the
  compute to channels with bigger gaps.
- Clustering level below the target unit → narrow the inference scope, or add a holdout at
  that level.
