# NULLS

Artifact catalog for designing comparisons. Entries are named by
**readout** — scan the titles to locate one.

The null shares the readout's caliber: same input support, same split, same readout budget,
same grouping.

## The five comparison forms

Pick the form first, then compute. With the wrong form, no amount of numerical precision
makes the result valid.

| Form | Used for | Shape |
|---|---|---|
| **Difference** | Quantities on an additive scale: bias, MSE components, log ratios | readout − null, with interval |
| **Ratio** | Scale-type quantities: MSE, variance, relative improvement | readout / null, with interval |
| **Bound** | The null is a relation or a threshold | Solve the criterion quantity from the relation first, then compare against the threshold |
| **Position** | The null is a null distribution | The readout's position within the null distribution |
| **Increment** | The null is a matched control | candidate − control, paired under the same caliber |

Subtracting one RMSE from another does not yield an error component. Decompose on MSE,
report on RMSE.

Protection gates are **Bound**-form thresholds: state each gate's **direction** explicitly —
which side of the threshold passes — and calibrate it before freezing (`PROTOCOL.md`,
"Protection gates: calibrate before freezing").

Each entry gives: artifact, null, comparison form, assumptions, boundaries. The formulas in
entries are generic; this project's numeric instances go in `PROJECT.md`.

---

The entries below are starters, not an exhaustive catalog.

## Aggregate RMSE improves or worsens

**artifact** MSE = bias² + centered MSE. The aggregate mixes mean offset with residual spread.

**null** Use zero global mean bias as the reference for the offset component. A zero mean
residual can hide systematic errors in different prediction ranges; assess conditional
calibration separately. Centered MSE is the error left after removing the mean offset, not
a measure of discrimination. Report rank correlation separately.

**comparison form** Difference, decomposed on MSE; report converted back to RMSE. Report
rank correlation alongside.

**assumptions** Same subset, same support.

**boundaries** When the improvement lands on centering or rank, even if the aggregate
worsens, switch to a read-only recheck and preregister it: freeze the predictions, run a
calibration decomposition, and see whether the gain survives. The aggregate caliber and the
deployment gate are declared separately in the preregistration.

## High-dimensional stage probe gets worse

**artifact** Small-sample high-dimensional readouts manufacture a fake bottleneck:
regularization hits its upper bound; after dimensionality compression, readability and
estimation difficulty change.

**null** A probe with the same support, same capacity, and an extended regularization grid;
or synthetic features with a known information content injected.

**comparison form** Increment.

**assumptions** The extended grid covers the optimum; the probe family is expressive enough.

**boundaries** When λ sits at the grid's upper bound, extend the grid first. A finite probe
quantifies the information extractable under the current budget — not mutual information,
not all nonlinear methods, not the Bayes ceiling.

## Low correlation or accuracy

**artifact** Label noise depresses the attainable ρ.

**null** Split-half rater reliability stratified by time or difficulty scale; √R is the
attainable correlation ceiling.

**comparison form** Ratio. The model's share is the attenuation-corrected ρ_obs/√R —
account for the reliability ceiling by division, not subtraction.

**assumptions** Split halves are exchangeable; the reliability estimate and the model
evaluation share the same granularity.

**boundaries** The noise explanation must also be closed by this readout. If one stratum is
low and another high after stratification, that points at supervision granularity, not the
model. Reliability precedes calibration attribution.

Match the reliability estimate to the estimand's centering. For a **within-unit-centered
estimand**, centering has already removed rater main effects, so across-rater variance is
not the right noise term: an analytic variance-subtraction reliability built on it
over-subtracts and can collapse to R = 0. Prefer the **constructive split-half null** —
split the raters into two halves, correlate the half-aggregate readouts under the same
centered caliber, and apply the **Spearman–Brown correction** to recover full-rater
reliability. The analytic variance-subtraction form applies to **uncentered / aggregate
estimands**, where rater main effects remain part of the quantity being estimated.

---

## When it is not in the catalog

Derive one on the spot; three construction methods:

1. **Analytic**: derive the expected readout under an ideal predictor and a distributional
   assumption. Give the formula, with assumptions.
2. **Constructive**: build a baseline that keeps only the artifact source and none of the
   capability under test, and run it under the same caliber. Drops the normality assumption
   but still carries baseline-design assumptions.
3. **Resampling**: permute or cluster-resample under the no-effect null hypothesis to obtain
   a null distribution. Give an interval.

Pick the comparison form first, then build the null. The null must separate the candidates;
otherwise replace it. Once derived, write it back into this file with all five fields
filled; this project's numeric instances go into `PROJECT.md`.
