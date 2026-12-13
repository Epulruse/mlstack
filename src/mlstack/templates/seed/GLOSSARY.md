# Experiment Tree Workflow

A personal ML research workflow in which an agent explores an experiment space and every experiment is recorded as a node in a lineage tree, with the human steering exploration direction at branch decision points.

## Language

**Experiment Node**:
One concrete experiment, comprising its **Frozen Config**, **Code Snapshot**, and results. It exists from the moment it is proposed, so a **Branch Decision Point** can point at it before any compute is spent. The unit of the **Experiment Tree**.
_Avoid_: run, trial

**Frozen Config**:
The immutable configuration an **Experiment Node** actually executed, fixed once the node starts running. Distinct from a proposal's still-editable configuration.
_Avoid_: params, settings

**Code Snapshot**:
The exact code state an **Experiment Node** executed, including deviations that were never committed. A snapshot that omits uncommitted work is not a snapshot of what ran.
_Avoid_: source copy, checkout

**Derivation Edge**:
A parent-to-child link asserting that the parents genuinely influenced the child **Experiment Node**: its configuration or code builds on them, or it consumes their outputs. It records influence, not configuration inheritance; a node may have several parents when branches are combined.
_Avoid_: dependency edge, pipeline edge

**Experiment Tree**:
The directed acyclic graph of **Experiment Nodes** joined by **Derivation Edges**, recording the exploration history of an experiment space. "Tree" is the guiding metaphor; the structure is a DAG because a node may combine several parent branches.
_Avoid_: pipeline

**Hypothesis**:
An annotation on an **Experiment Node** stating what question that experiment tests; not a separate layer of the tree.
_Avoid_: research question node

**Replication**:
An **Experiment Node** that repeats a parent's configuration to measure run-to-run variance rather than to test a new **Hypothesis**. Changing only the seed is still a replication — but only when the seed varies the run's initialization; a seed that selects a different data subset or split yields a variant, not an independent replicate. It is a genuine derivation, but carries no new claim.
_Avoid_: repeat, duplicate run

**Primary Metric**:
The one metric an **Experiment Node** declares as its ranking axis, together with the direction in which better lies. Every other metric it records is a **Diagnostic Metric**. The declaration is part of the **Frozen Config**, so it cannot be chosen after seeing the results.
_Avoid_: score, objective, target metric

**Diagnostic Metric**:
A recorded metric that is not the **Primary Metric**: it explains a result rather than ranking it. A signed quantity whose best value is zero, or a count of samples, is a diagnostic; it becomes rankable only once the experiment restates it as a quantity with one direction of better.
_Avoid_: secondary metric, auxiliary metric

**Uncertainty Axis**:
What a reported spread or interval actually varies: the test items sampled, the training initialization, or the data subset selected. An interval speaks only for its own axis — a sampling interval is not evidence about seed variance, and a seed spread is not evidence about the population.
_Avoid_: error bar, confidence

**Estimand**:
What an experiment's conclusion is actually about: the target population, the target unit, the target effect, and how it is conditioned. Declared before any result is seen; a conclusion speaks only for its Estimand. Clustering below the target unit narrows the claim to the level the clustering supports.
_Avoid_: metric, outcome measure

**Isolation Level**:
The declared strength of an experiment's controls, fixed before running: strict isolation (single factor, capacity and budget matched) licenses attribution to that factor; partial isolation (known co-changes, listed) licenses only a combined-intervention claim; exploratory (mechanism not isolable) licenses only a worth-continuing judgement. It bounds the claim, never whether the run may happen, and is never upgraded after seeing results — an upgrade is a new preregistration.
_Avoid_: control group, ablation

**Comparison Form**:
How a main readout is compared against its **Null**: difference, ratio, bound, position in a null distribution, or increment over a matched control — one form per readout, declared with its direction before running. Difference is used only when the difference itself has a clear statistical meaning.
_Avoid_: metric delta, improvement

**Null**:
The diagnostic reference readout: what an ideal model or a no-effect model reads under the same caliber — a number, a relation, a distribution, or a matched control. Every main readout is interpreted against one; a Null every candidate beats is correct and useless. A Null's assumptions are stated, and it must discriminate between candidates.
_Avoid_: baseline, zero

**Protection Surface**:
A dimension a candidate is most likely to damage, declared alongside the dimension set before running and reported with every claim. Improvement on one dimension is never evidence that another has not degraded; an unreported protection surface is unevaluated, not un-degraded.
_Avoid_: side effect, regression

**Data Identity**:
The machine-comparable declaration of what an **Experiment Node** scored and how: corpus/feature content, rating files, split/holdout assignments, and evaluation protocol, named by a **Dataset Version**. Two nodes share a **Comparable Set** only if their Data Identities match; a mismatch is declared, never refused. Support/roster is enforced by the experiment, not stored as identity.
_Avoid_: data hash, dataset path

**Dataset Version**:
A registered, hash-pinned, versioned declaration of a dataset — its components, evaluation protocol, and version lineage. The unit of **Data Identity**. Correcting ratings or re-auditing identity creates a new version that supersedes the old, never a rewrite; old nodes keep their original identity and become stale by derivation.
_Avoid_: dataset, data snapshot

**Comparable Set**:
The **Experiment Nodes** among which a "better" judgement means anything: they share the same **Primary Metric** key, the same **Data Identity**, and have executed. Ranking and "current best" exist only inside one; a node outside it is not worse, it is unranked.
_Avoid_: leaderboard, pool

**Gate**:
A numeric threshold declared before a run and frozen with its **Frozen Config**, which a result must meet to justify continuing a branch. The experiment evaluates it and records the outcome as a **Diagnostic Metric**. Failing a gate does not make the run a failure, and the threshold is never relaxed afterwards to keep a result. A failed gate mechanically blocks the branch's pre-registered continuation (further seeds, external evaluation) until the human overrides at a **Branch Decision Point**; continuing past it means a new pre-registered gate, never a relaxed one.
_Avoid_: validation rule, acceptance criterion

**Finding**:
A reported breach of a store invariant, in two grades: a **blocking** Finding halts the workflow loop until the agent repairs it; an **advisory** Finding is surfaced to the human at the next **Branch Decision Point** and never blocks. Findings are derived, never stored as records. Distinct from a **Gate**, which is an experiment-layer threshold on a result rather than a store-integrity rule.
_Avoid_: validation rule, error, warning

**Branch Decision Point**:
A checkpoint where the human chooses the next exploration direction (extend, prune, merge, or stop); the agent proposes, the human decides, and the choice is recorded as a **Decision** granting a **Run Allowance**.
_Avoid_: approval gate

**Comparison**:
An agent-authored record placing two or more **Experiment Nodes** from different branches side by side, with the question it answers and the verdict reached. The verdict states how strong the evidence is; the human's decision may go against it, and is recorded as a **Decision** either way. It serves a **Branch Decision Point** and is not a **Derivation Edge**.
_Avoid_: diff, leaderboard

**Decision**:
The human's act at a **Branch Decision Point**, recorded as a first-class record: the direction chosen (extend, prune, merge, or stop), the **Experiment Nodes** it targets, the **Run Allowance** it grants, and the evidence it rests on. A Decision may go against the evidence and must say so. It is the human's choice, distinct from the **Comparison** that supplies the evidence.
_Avoid_: verdict, approval, conclusion

**Run Allowance**:
The number of scientific results a **Decision** authorizes. A `running` target reserves one slot; valid metrics complete it. Technical problems are handled in the same target. Negative results and failed Gates still count.
_Avoid_: budget, quota

**Role**:
A named unit of work in the workflow loop — proposer, executor, analyst, recorder — defined by a plain-text briefing contract. The driving agent outsources a role to a runtime subagent in its own **Harness** or does the work itself; how much to outsource is a runtime choice, not a fixed enactment mode. Because every harness has subagents and the briefing is portable text, roles need no cross-harness subagent standard.
_Avoid_: hat, mode

**Conclusion**:
An optional entry in a project-level knowledge ledger: a numbered statement carrying a confidence grade, its boundaries, its **Estimand**, and evidence links to **Experiment Nodes**, **Comparisons**, and **Decisions**. A correction states separately which earlier conclusions it strengthens and which it weakens. Append-only — a new conclusion may not erase a historical counter-example, and re-grading an old conclusion is recorded as a new entry, never an edit. It accumulates domain knowledge, distinct from a **Decision** (the human's branch choice) and a **Comparison** (the evidence).
_Avoid_: decision, verdict

**Viewer**:
The read-only CLI/TUI lens onto the **Experiment Tree**: renders topology, node detail, and cross-node comparisons. **Branch Decision Points** happen in the agent conversation, never in the Viewer; the agent is the sole writer of the tree.
_Avoid_: dashboard, control panel

**Execution Contract**:
The thin, harness-neutral convention that makes an **Experiment Node** executable: a self-contained configuration in, a declared entrypoint invoked as an isolated subprocess, structured metrics and status out. The agent adapts experiment code to the contract; the contract mandates no SDK or code structure.
_Avoid_: framework, runner API, SDK

**Harness**:
The agent runtime that drives the workflow (e.g. Qoder CLI, Claude Code). The workflow must not depend on any specific one.
_Avoid_: platform, IDE

**Protocol Substrate**:
The harness-neutral foundation of plain protocol documents and file conventions that makes the workflow drivable by any **Harness** through file reads and command execution alone. Anything a harness must install before the workflow works is not substrate.
_Avoid_: framework, runtime, SDK

**Packaging**:
Optional discoverability and distribution wrappers — skill bundles, plugin manifests, marketplaces, and instruction bridges — that make the **Protocol Substrate** easier to install and invoke in a particular **Harness**, never required to drive the workflow.
_Avoid_: substrate, required dependency