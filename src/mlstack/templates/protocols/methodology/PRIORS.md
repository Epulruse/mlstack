# PRIORS

Use when [proposing a run](../workflow.md#2-propose-proposer) to find a gap, choose
evaluation dimensions, and pair the intervention with a control.

This file is generic. This project's effect-size history, chosen dimensions, unit hierarchy,
and tested-prior records live in `PROJECT.md`; read it at session start. A prior being true
does not mean it is the bottleneck — a candidate should point at a **gap**.

---

## The seven structural axes

For a new or changed setup, state a structural fact for each axis and turn it into a prior.
Record two labels: **evidence** (`tested` / `untested`) and **pipeline fit**
(`satisfied` / `partial` / `gap`). An untested prior is not by itself a gap.

**Output geometry and regularity**
Smooth? Bounded? Simplex? Periodic? Kinks? Non-negative counts? Discrete or ordinal?
Prior shapes: smooth → derivative penalty or smooth readout; bounded → bounded likelihood or
clipping; periodic → phase parameterization.

**Symmetry and equivariance of the mapping**
Which input transformations leave the output invariant, and which change it predictably.
Invariant → augmentation or invariant layers; equivariant → transform the target accordingly
— this is stronger supervision.
Examples: image translation equivariance; point-cloud permutation invariance; time warping
resamples the target curve.

**Dynamics and causality**
Autonomous evolution or input-driven? Inertia, delays, sampling rules, censoring.
Prior shapes: driven → input-conditioned state space; inertia → the prefix predicts the
continuation; irregular sampling → time-aware parameterization.

**Observation and annotation process**
Noise model, heteroscedasticity, temporal misalignment, supervision granularity, reliability
ceiling, exposure mechanism.
Prior shapes: heavy noise → probabilistic targets with down-weighting; misalignment →
alignment loss or latent time shift; biased exposure → model the observation process.

**Measurement invariance**
Which label transformations are nuisances — and therefore what is actually reliable.
Prior shapes: rater scale drift → trust only relative order; multiple annotators →
distributional targets rather than point targets.
This prior varies greatly across tasks; check this task's tested records first.

**Data regime and independence structure**
Effective sample size = number of independent units, not row count. Nesting hierarchy;
transferable pretrained priors.
Prior shapes: hierarchical structure → grouped splits and partial pooling; independent
coverage is itself an injectable prior.

**Known mechanisms and forward operators**
Which operators are known and can be hard-wired into the representation.
Examples: filtering and perceptual front ends, rendering, kinematics, conservation laws,
differentiable simulation.

---

## Gap determination

Answer three questions in order:

1. **Has this task tested this prior?** Untested → spend zero-training readouts to test it
   first; do not inject directly.
2. **Does the current pipeline already satisfy it?** Approximately satisfied → injecting it
   again yields near-zero gain.
3. **Does it point at extractable information, or does it only move a trade-off?**
   Trade-off-only priors get their own proposal under the deployment target.

A prior that holds elsewhere may already be refuted or narrowed in this task. Read the
tested records in `PROJECT.md` before deciding whether it is a gap.

---

## Evaluation dimensions

**Derive** this task's evaluation dimension set from the structural axes and write it down.
The menu below is a starting point; derive the actual list on the spot:

| Dimension | Forced by which axis |
|---|---|
| Bias (mean shift) | Output geometry, observation process |
| Centered error | Output geometry |
| Rank and discrimination | Measurement invariance |
| Calibration (conditional calibration, probability calibration) | Bounded output, or an external scale is required |
| Information availability | Known mechanisms, representation choice |
| Reliability and uncertainty | Observation process |
| Out-of-distribution stability | Hierarchical structure of the data regime |
| Cost | Deployment constraints |

Write down which dimensions this task selects and why, plus each dimension's primary readout
and comparison form (take them from `NULLS.md`).

**Dimensions do not substitute for one another.** An improvement on one dimension is not
evidence that another has not degraded.

Also declare the **protection surface**: the dimensions this candidate is most likely to
harm and that must therefore be reported alongside. Reason backwards from "which axis does
this intervention move" — e.g. for a candidate that changes loss weights, the protection
surface typically includes another subgroup's centered error and calibration.

---

## Channels, strength, isolation-level cap, and matched controls

Pair every injection with a control and declare the isolation level before the run starts
(definitions in [Propose](../workflow.md#2-propose-proposer)). The table gives the **highest isolation level each
channel can usually reach**, and the shape of its matched control.

| Channel | What it changes | Strength | Isolation-level cap | Matched control |
|---|---|---|---|---|
| Data / augmentation | Training distribution | Softest | Strict | Random transforms of the same magnitude; random offset |
| Loss / objective | Within-class selection | Soft | Strict | An invariant baseline with the same supervision density |
| Readout / activation | Function class | Medium | Strict | Another readout on the same representation and budget; if an analytic optimum exists, take the analytic solution directly |
| Representation / front end | Available information and invariances | Medium → hard | Partial | Another representation with the same input support, same layers and structure, same readout budget; a random projection of the same capacity |
| Coverage / data volume | Effective sample and distribution | Soft → medium | Partial | Duplicated samples with the same effective weight; an alternative source with matched marginal distributions |
| Parameterization / constraints | Representable set | Hard | Strict | A same-capacity version with the constraint removed |

When declaring **partial isolation**, list the known co-changes. Common ones: effective data
volume, optimization difficulty, parameter utilization, gradient statistics, receptive field,
projection dimensionality, pretraining-corpus overlap.

Forcing the claim "only one prior changed" manufactures false causal certainty. List the
co-changes, claim the combined intervention works, and proceed as usual.

---

## Strength selection

**Prior strength: the degree to which the prior constrains the model's learning process.**
How a prior should enter the model is decided by two separate factors: our confidence that
it holds, and whether the current data can independently recover the information.

- High confidence, and the data cannot easily recover it → hard channel (hardcode).
- High confidence, but the data can recover it → soft constraint or inductive bias.
- Low confidence → never an inviolable structural constraint; pilot in a soft channel
  first. A wrong hard prior is a long-term dead end.
- A soft prior can be overridden by data — that is its advantage, suited to priors that hold
  only approximately.

Falsifiability is a testing property of a hypothesis; constraint strength is a model-design
decision. Do not define one in terms of the other.

**The highest use of a hard constraint is to make the failure mode unrepresentable.**
Shape: decompose the output into a base branch and a residual branch; force the residual to
zero mean and stop-gradient the base branch. The residual branch mathematically cannot change
the base value, so it cannot manufacture a two-sided trade-off. This is cleaner than a loss
penalty because it removes the trade-off from the representable set.

---

## Implicit hard-prior audit

The architecture asserts invariances you never actively chose. Before adding a new prior,
list the existing ones.

Ask: **which invariances does the current architecture assert that I never chose?**

Four common places:

- Temporal or spatial mean pooling = hard permutation invariance. Zero information about
  order and position.
- A fixed absolute window = a hard "position carries stage information" assumption. Position
  reference and order effects cannot be separated.
- Fixing one layer = a choice, not an exhaustion. A difference cannot be written as an
  advantage over all uses of that model.
- Same effective weight = one caliber, not a single factor. It may change source and
  distribution at the same time.

---

## Effect-size history

Read `PROJECT.md`. It carries expiry conditions: after the frontier moves (representation
changed, data scale changed, target caliber changed), re-estimate — do not carry over the
old ordering.

The historical ladder is a cross-experiment, non-single-factor observation with medium
confidence. It is this project's budget prior — not a universal ordering and not proven
causality.
