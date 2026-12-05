# Null specification template

Fill in one entry per main readout before running. Record the completed entry in the
preregistration, not in this reference.

```text
Readout:         <metric, evaluation units, and conditioning>
Artifact:        <what could move the readout without the effect under test>
Null:            <reference value, relation, distribution, or matched control>
Construction:    <analytic derivation, matched baseline, or resampling design>
Comparison form: <difference | ratio | bound | position | increment>
Direction:       <which result favors the candidate>
Assumptions:     <what makes the null valid at the same support and budget>
Uncertainty:     <interval method and the unit used for inference>
Boundaries:      <what the comparison can and cannot establish>
```

Choose the form to match the null:

| Form | Report |
|---|---|
| Difference | Readout minus reference on an additive scale |
| Ratio | Readout divided by a meaningful, nonzero reference |
| Bound | Whether the readout crosses the declared threshold |
| Position | Where the readout falls in the reference distribution |
| Increment | Paired change relative to a matched control |

A null must distinguish outcomes that would lead to different decisions. For a blocking
threshold, follow [gate calibration](PROTOCOL.md#protection-gates-calibrate-before-freezing).
