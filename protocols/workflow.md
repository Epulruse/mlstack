# Experiment Tree Workflow — Operating Protocol

This is the **entry doc**. A fresh driving session runs the whole workflow from the plain
instruction **"read `protocols/workflow.md` and follow it"**. Follow the steps below; pull
store, contract, viewer, and packaging detail from the sibling docs as referenced. The
workflow is a harness-neutral **Protocol Substrate**: any **Harness** that reads files and
runs commands can drive it. No skill machinery and no harness-specific feature is on the
critical path.

Use [GLOSSARY.md](../GLOSSARY.md) to resolve domain terms. Keep field names and record IDs exact; write prose naturally.

## Protocol docs

| Doc | Pull from it |
|---|---|
| `workflow.md` (this doc) | The loop; **Roles**; **Branch Decision Point** placement + checklist; **Run Allowance**; **Gate** mechanical binding; technical recovery; commit-at-BDP; stop triggers; optional **Conclusion** ledger |
| [store.md](store.md) | Store layout; record kinds + schemas + id sequences; canonical `config_hash`/`fingerprint` formulas; git anchor mechanics; write-time validator checklist |
| [contract.md](contract.md) | **Execution Contract** invocation + config fields; metrics rules; hypothesis/derivation and analysis/verdict writing norms; evidence floor |
| [viewer.md](viewer.md) | Read-only **Viewer**: launch/scan, derived renderings, conspicuous markers, **Finding** display |
| [packaging.md](packaging.md) | Command conventions + repo environment; optional **Packaging** wrappers |

## Quickstart: repo environment & commands

- **Fresh project? Initialize it first.** Front door:
  `uvx --from git+https://github.com/Epulruse/mlstack mlstack init` (public repo — no git
  credentials required; local checkout:
  `uvx --from <path-to-mlstack> mlstack init`). In-agent alternative: install the mlstack
  plugin and run `/mlstack-init`. Init is idempotent (adopt-existing or create-new) and never
  touches existing user code; detail in [packaging.md](packaging.md). An already-initialized
  repo skips straight to the steps below. **Non-git target?** Init warns and prints the
  bootstrap commands (non-destructive default); `mlstack init --git-init` opts into
  `git init -b main` + an initial commit of the existing tree honoring `.gitignore`
  (corpora/features/runs stay untracked; nothing is ever pushed). Existing git repos are
  kept untouched.
- Run **every command with cwd = repo root**. Use **repo-relative paths** everywhere. Keep
  **all state in repo files**.
- The repo ships a `.venv`. On Windows, run helpers from repo root as:

  ```
  .venv\Scripts\python.exe scripts\<name>.py
  ```

  The protocol docs write helper invocations as `python scripts/<name>.py`; that convention
  **assumes the repo environment is active**. Environment and command detail:
  [packaging.md](packaging.md).
- Read every structured record as YAML with `safe_load` semantics: use **`CSafeLoader` when
  available, falling back to `SafeLoader`; never the full Loader**.
- You (the agent) are the sole **YAML text-writer** of the store. The execution helper seals
  machine-generated receipt JSON separately and never edits YAML. The Viewer and validator only read.
- Work on a **single `main` branch, linear history**. The **node store is the topology
  authority**; git is only the code-snapshot mechanism, never a second authority.
- **Precondition:** the repo must have **at least one commit before the first execution**, or
  there is no HEAD to anchor a **Code Snapshot**.

## Roles

Four named **Roles** — **proposer**, **executor**, **analyst**, **recorder** — are
**outsourceable units of work**, each defined by a plain-text briefing contract below. They
are *not* hats one agent marches through in sequence.

Delegate independent work when the Harness supports it. Otherwise the driving agent follows
the same role contracts. In both cases keep one recorder at a time and bring authorization
and changes of direction to the human at a Branch Decision Point.

| Role | Output (the work unit) | Binding constraints |
|---|---|---|
| **proposer** | planned nodes + hypothesis/derivation | Consumes **current best together with its Comparable Set definition**; drafts candidate child nodes as `planned` with a config draft + hypothesis/derivation per the [contract.md](contract.md) writing norms; surfaces fingerprint collisions. |
| **executor** | contract subprocess runs | Per approved node + pre-registered continuations within allowance: freeze config, capture `code_ref`, run the contract subprocess; the entrypoint evaluates the **Gate**. Reproduction via detached worktree, never in-place under a running experiment. |
| **analyst** | node `analysis` + Comparison verdict | Writes the node's mutable `analysis`; authors cross-branch **Comparisons** carrying `sample` + `claim` against the evidence floor; flags anomalies. |
| **recorder** | node / Decision / Comparison text | **Hand-written agent text** (driving agent or delegated subagent), **never program load→dump**; single writer at a time. Writes the **Decision** at the BDP and the node record after a run. |

**Delegation hygiene** (constraints on outsourcing, *not* a fallback):

- Keep the store **single-writer-at-a-time**.
- Keep the **Branch Decision Point** with the **human + driving-agent conversation**. **Never
  outsource it.**

## Node rules the loop relies on

Schemas and layout: [store.md](store.md). Config fields and writing norms:
[contract.md](contract.md).

**Lifecycle — six statuses.** A node is created at proposal time, so a Branch Decision Point
can authorize it before compute begins.

| Status | Meaning |
|---|---|
| `planned` | Proposed, not yet authorized for execution. Config/hypothesis/title may be edited in place. |
| `running` | An authorized scientific result is in progress. Its identity, config and parents are frozen; this node reserves one allowance slot. |
| `done` | A valid `metrics.json` records the scientific outcome, including a negative result or failed Gate. |
| `failed` | A legacy terminal record for an unsuccessful execution. Technical errors leave the authorized target recoverable in `running`. |
| `abandoned` | Work stopped without a valid scientific result, whether or not technical execution had started. |
| `pruned` | Terminal: an executed branch judged dead. |

- While `planned`, edit config/hypothesis/title **in place**; revise a proposal instead of
  chaining proposals.
- On entering `running`, **freeze identity + config + parents**. Any later config change = **a
  new node with the old one as parent**. The config becomes the **Frozen Config**. `code_ref`
  records the code snapshot used for the valid result.
- A failed preflight, process error, invalid metrics file, or store-format Finding leaves the
  target recoverable: repair the cause and continue the same node. The runner records no
  terminal failure receipt for a technical error.
- **Prune and abandon are statuses, never deletions.** No node is ever removed; pruned history
  stays inspectable. Abandon only when work is stopped without a valid result; it releases the
  reserved allowance slot and cannot serve as an executed parent.
- `title`, `status`, and `analysis` stay mutable after execution; git is the audit trail.
- A new scientific run, replication, or changed research question is a new node. For a technical
  problem, keep the approved target and its output directory, fix the cause, and run it again. Do not create a child node or a new Decision for technical recovery.
- **Parents must have executed** (`done`/`failed`/`pruned`) **by the time the child runs**:
  the parent-executed check fires when the child is `running` or executed. At proposal time a
  `planned` child of a `planned` parent is a legal **pending edge** (created-at-proposal); the
  edge is enforced when the child executes. Parent **existence** is checked at every stage. A
  parent's sequence must be lower than the child's. `parents` asserts **influence provenance,
  not configuration inheritance** — write the full self-contained config. A prose `derivation`
  is **mandatory when `parents` is non-empty**.

**Derived node kind — computed, never stored.** `debug` is retained for historical failed-node
lineage; technical retries now stay on their original node. Fixed priority chain (first match wins):

1. `draft` — no parents.
2. `merge` — multiple parents, **always**.
3. `debug` — a historical parent has status `failed`.
4. `replication` — single parent whose **execution-relevant config subtree** differs from the
   parent's **only in `seed`** (or not at all). The subtree is `entrypoint`, `seed`, `data`,
   `hyperparams`, `primary_metric`, `env` — **excluding `hypothesis` and `parents`**.
   Fingerprint equality is the special case where the seed is unchanged.
5. `improve` — otherwise.

Multi-parent wins over replication (**a multi-parent node is never folded**); `debug` outranks
`replication`. Only `hyperparams.seed_semantics: init` yields independent replicates.

**Fingerprint — advisory dedup key.** `fingerprint` = hash(**frozen config + git commit anchor
+ dirty patch content**); the patch must be included. It is **not a uniqueness constraint**: on
collision, neither refuse nor stay silent — **surface the collision at the Branch Decision
Point** and let the human decide. An executed node's fingerprint must recompute to the stored
value (blocking validator check). Canonical `config_hash`/`fingerprint` formulas:
[store.md](store.md).

## The loop

Sequence: **orient → propose → BDP (decide + commit) → execute → record → analyze →
continue-or-return**.

### 1. Orient (session start / resume)

This is how an interrupted session resumes.

1. Scan the store with `CSafeLoader` (fall back to `SafeLoader`): `experiments/*/node.yaml`
   plus each `config.yaml`.
2. Read `decisions/` → take the **latest Decision**. Read the root **`PROJECT.md`** if
   present → the project facts (effect-size history with expiry, dimensions and protection
   surfaces, unit hierarchy, deployment thresholds, tested priors). Reuse those facts while
   their scope still holds; re-estimate expired effect sizes when the frontier moves.
3. **Derive** remaining **Run Allowance** + **current best** + its **Comparable Set**. These
   are derived, never stored.
4. Present them, then **continue within allowance** or **return to a BDP**.

If no Decision exists yet, there is nothing to resume — proceed to **Propose**.

When using the optional receipt runner, start with `python scripts/run_workflow.py resume --json`.
It reports the latest Decision's completed, reserved and available result slots, node state,
failed Gates, and reviewable record fields. Then complete Orient normally (including the Comparable
Set and project facts). It never executes anything. See [contract.md](contract.md#optional-local-runner).

### 2. Propose (proposer)

- Read **current best together with its Comparable Set definition**. The set bounds the
  ranking, not what you can propose.
- Draft candidate child nodes as `planned`: a config draft + hypothesis/derivation per the
  [contract.md](contract.md) writing norms (a child's `hypothesis` states the expected effect
  and its direction; its `derivation` says which parent reading it builds on).
- **Target a named gap.** For a new task or changed setup, use the seven structural axes in
  [PRIORS.md](methodology/PRIORS.md) to update the facts in `PROJECT.md`. For each relevant
  prior, distinguish **evidence** (`tested` / `untested`) from **pipeline fit** (`satisfied` /
  `partial` / `gap`). Declare which dimensions the intervention should move and which it
  might damage (**Protection Surfaces**). Use the still-applicable effect-size history to
  decide whether the run is worth its budget.
- **Justify a follow-up after a negative result by what it can answer.** Name the open
  question and explain how its answer would change the next decision. The follow-up can be
  worth its budget even if none of the previous readouts improved. If it keeps a shared
  assumption that existing evidence calls into question, also present an option that
  changes that assumption. That option may be outside the current Comparable Set.
- **Design the comparison.** Before running, name the **Estimand** (population, unit, effect,
  conditioning) and caliber (existence or deployment). For each main readout, specify a
  discriminating **Null** and its assumptions, the **Comparison Form**, direction, and
  uncertainty clustered at or above the target unit. Record these choices with the
  [null template](methodology/NULLS.md).
- **Pair the intervention with a control and declare an Isolation Level.** Strict isolation
  permits a single-factor claim; partial isolation requires listing co-changes and limits the
  claim to the combined intervention; exploratory supports only a worth-continuing judgement.
  Use [PRIORS.md](methodology/PRIORS.md#channels-strength-isolation-level-cap-and-matched-controls)
  to find matched controls.
  The level bounds the claim, not whether a run may happen. Never upgrade it after seeing results.
- **Preregister the run before seeing its results.** Use the
  [preregistration guide](methodology/PROTOCOL.md#preregistration-template) to check power,
  support matching, gate calibration and priority, and stopping conditions. For a follow-up,
  cite the specific Frozen Config whose unchanged design applies and record what changes;
  do not recopy unchanged project facts or use a mutable note as the only record of frozen
  choices. Freeze thresholds in `hyperparams` and Gates, and the rationale in
  `hypothesis` / `derivation`. The Frozen Config stays self-contained for execution; no new
  schema fields. Changing a frozen design requires a new node, not a retroactive edit.
- **Pending edges are legal at proposal:** a `planned` child may name a `planned` parent
  (both created at proposal time); the parent-executed check applies when the child enters
  `running` / executes, not before.
- State the direction's **pre-registered continuations** in the proposal/config prose —
  **name exactly which Gate(s) unlock which follow-on runs** (gate-passed seed expansion,
  external-evaluation unlock), so the BDP approval covers them and a mixed gate outcome
  ("shape passed, protection failed") is unambiguous (Gate mechanical binding below).
- **Surface fingerprint collisions** (advisory — surfaced at the BDP, never refused).

### 3. Branch Decision Point (human + driving agent; never outsourceable)

A BDP approves a **direction** — pointing at concrete planned nodes — and grants a **Run
Allowance** of N scientific-result slots. Each target can produce at most one result for that
Decision. It happens **in the conversation, never in the Viewer** (the Viewer is a
read-only evidence lens; see [viewer.md](viewer.md)).

**Present this checklist:**

- **Current best + its Comparable Set definition** (same **Primary Metric** key + same **Data
  Identity** + `done`; identity compares by **Dataset Version** id string). A gate-breached
  best carries the **derived ⚠ gate marker** — ranking unchanged, nothing stored.
- **Proposals** (the planned nodes).
- **Gate outcomes** (`gate.*` diagnostics).
- **Graded evidence** (the Comparisons' `claim`s).
- **Fingerprint collisions**.
- **Advisory Findings** surfaced since the last BDP.
- **Consult perspectives**, if a gated `multi-model-consult` ran before or at this BDP (explicit
  human request or an observable stuck criterion — see Technical recovery and research failure): the
  driving agent's integrated perspectives, agreements/disagreements, and recommended actions.
  **Advisory only** — the human still picks action + targets and grants allowance.

**Graded evidence per action** (the evidence bar, not a prohibition):

- `extend` may rest on `unconfirmed` evidence.
- `prune` and `merge` require `confirmed` evidence **or** an explicit recorded `override`
  statement that the human is deciding against the data — **human judgement, not data**.
- The human may always cross the bar, provided it is recorded.
- `confirmed` grades [training reproducibility](contract.md#evidence-floor--uncertainty-axes),
  not population inference. Use the recorded `override` path when a `prune` or `merge`
  rests only on evidence from deterministic fits.

**The human picks action + targets and grants allowance**, or explicitly delegates those choices
to the driving agent for a specified study. Under delegation the driving agent names the nodes,
sets a bounded allowance before compute, and records the original scope of human authorization;
an executor never grants itself more budget. Then:

1. The **recorder writes the Decision** `decisions/dNNN-slug.yaml` (own monotonic sequence, one
   per BDP) with fields: `action` (`extend`/`prune`/`merge`/`stop`), `targets` (node ids),
   `allowance` (granted scientific-result slots, positive integer), `evidence`, `override` (statement when
   deciding against the data), `created_at`. **No self-referential sha.**
   - **`evidence` entries** are either a **Comparison id** (with claim refs; must resolve), or
     a mapping **`{kind: human-instruction, text: <the instruction>}`** when the Decision
     rests on a human instruction rather than a Comparison — the **inaugural BDP pattern**
     (the first direction comes from the human's instruction; no Comparison exists yet).
     Human-instruction entries are well-formedness-checked (exact `kind`, non-empty `text`),
     need no resolution, and never count as `confirmed` evidence. Free prose (basis /
     direction reasoning) still belongs in the proposal prose and `override`, not in
     `evidence`.
2. When authorized to commit, **git commit** the store state (Decision + new planned nodes +
   Comparisons + analysis) with the shared execution code and tests for the batch.
   **The commit message references `dNNN`**, so `git log --grep dNNN` anchors Decision→commit.

When authorized, commit **once per Branch Decision Point, not per node**. If the Decision is already
committed before implementation is ready, make one authorized, focused code checkpoint referencing
that Decision before the batch starts. No per-node tags. The human's choice lives **only in the Decision**;
the Comparison stays the evidence record.

### 4. Execute (executor)

Per approved node + pre-registered continuations **within allowance**:

The optional `python scripts/run_workflow.py run <node-id>` executes one authorized target.
The agent records the Decision, lists the node in its `targets`, and writes it as `running`.
A technical error leaves that target `running`; fix the cause and run the same node again. The
node keeps one result slot and one canonical output directory; its current logs are written to
`runs/<id>/run.log` and `runs/<id>/run.err.log`. A valid scientific result produces the sealed
receipt. The helper never edits YAML. The underlying manual contract remains supported, including
cases not covered by the helper's stricter checks.

For a parallel batch, the recorder marks the independently authorized nodes `running` before
dispatch and remains the sole YAML writer. Give each executor its exact node ID, immutable
inputs and resource limits; it writes only its own `--out` contents. Do not edit shared code,
configs or caches while workers are live. Stage dependent children only after the producer's
receipt is linked and its applicable Gates permit continuation. Parallel execution changes
neither the Run Allowance nor the Decision boundary.

Before setting a target to `running`, validate its records, verify the declared data pins, and
run `doctor --preflight <config.yaml>` when the entrypoint supports it. This catches editable
config and setup errors before the target reserves a slot. Set `preflight: true` in the Frozen
Config to repeat the zero-fit check before fitting. A setup failure produces no result.

**Verify declared Data Identity before fitting.** The runner checks registered ratings, splits,
holdouts, and rosters automatically. For manual execution, run `doctor --verify-data <config.yaml>`
when the Frozen Config declares `data.dataset`. Add `--all-data` to verify large components too.
On drift, restore the original input or register a new Dataset Version; keep old pins intact.

1. **Freeze the config** as the node enters `running` (identity + config + parents freeze).
2. **Run or resume the contract subprocess** per [contract.md](contract.md):

   ```
   python scripts/run_workflow.py run <id>
   ```

   The canonical output directory is `runs/<id>`. Logs and `metrics.json` use this directory;
   new runs replace those files while other outputs remain available for checkpoint recovery.
   The agent may correct execution code and run this same node again. A new scientific question
   or a change to the frozen data/config requires a new proposal and a BDP.
3. The **entrypoint evaluates the Gate** and atomically writes a valid `metrics.json` after the
   registered measurements and Gate values are complete. That file marks the scientific result;
   report rendering, export, replay, and other downstream delivery work cannot turn it into a
   failed node. The runner captures the Code Snapshot used for the result and seals it.
4. A valid result is `done` even when its metrics are negative or a Gate is 0. If no valid
   `metrics.json` was produced, keep the node `running`, diagnose and repair the cause, then
   run that same node again. If work is stopped without a result, record `abandoned`.

**Finish zero-training diagnostics before spending training budget.** Follow the
[numerical hygiene checks](methodology/PROTOCOL.md#numerical-hygiene). A reduced-budget
smoke test checks setup, not full-training dynamics. If the control itself fails an
uncalibrated gate, take the probe readout to the BDP; never relax a frozen gate in place.

**Reproduction:** use a [detached worktree](store.md#safe-reproduction) with the recorded code,
Frozen Config and pinned inputs. **Never in-place `git checkout`** under a running experiment.

**Entrypoint evolution across nodes.** Prefer a **per-node entrypoint** so later code changes
never disturb an earlier node's reproduction. A **shared entrypoint must keep
backward-compatible branches**: every earlier node's anchor sha + `patch.diff` must still
reproduce its run. Evolving a shared entrypoint in place without
preserving the old path breaks safe reproduction ([store.md](store.md)); when in doubt, fork
the entrypoint for the new node.

### 5. Record (recorder; hand-written text, no load→dump)

1. With the runner, review the dirty patch for private material, then use `seal <node-id>`
   (`--include-patch` if dirty) and record only the returned `receipt.sha256` alongside the
   node's decision, title and analysis. Remove the transient `running` state. The reader
   derives the terminal outcome and metrics; do not copy execution facts into node YAML.
   Existing legacy nodes remain supported; the manual fallback uses their inline format.
2. **Run the validator after every store write** (all record kinds — Experiment Node /
   Decision / Comparison / Dataset Version):

   ```
   .venv\Scripts\python.exe scripts/validate.py
   ```

   (environment per [packaging.md](packaging.md); `python scripts/validate.py` when the repo
   env is active). The validator is read-only; it reports to stdout, **exit 0 = clean or
   advisory-only, exit 1 = blocking**.

**Blocking is a protocol rule, not a physical gate.** The loop is **write → validate → repair**:

- A **blocking Finding** must be **repaired and re-validated before the loop proceeds**.
  **Mechanical repairs** (missing field, dangling ref, stored arithmetic) are your own job — no
  human needed. **Escalate to the human only when the repair itself requires a decision.**
- An **advisory Finding** never blocks; **surface it at the next BDP**.
- **Findings are derived, never persisted as records.**

The full checklist and lifecycle staging live in [store.md](store.md). The validator also runs
on Viewer launch and on demand.

### 6. Analyze (analyst)

- Write the node's mutable `analysis`: conclusion against its **Hypothesis** (supported /
  refuted / uncertain), anomalies and suspicions, next step. Writing norms:
  [contract.md](contract.md).
- Keep incidental observations in `analysis`. Record a **Comparison** when a cross-node
  result is reused as evidence, including an `unconfirmed` finding that guides an `extend`
  Decision. Store Comparisons in `comparisons/cNNN-slug.yaml` (own sequence, ≥2 nodes),
  carrying `question`, `verdict`, `sample` (the node-id list actually counted per compared
  node), and `claim` (`confirmed`/`unconfirmed`), against the **evidence floor**
  ([contract.md](contract.md)): every sample value listed + mean + range(min–max); `confirmed`
  requires delta greater than the range across **≥2 independent replicates** (`init` semantics
  only). **No arithmetic is stored** in a Comparison; sample membership is a judgement that
  leaves a trace.
- **Bound the claim to what the run tested.** Name its dimension, Comparison Form result,
  control increment, and Isolation Level. Report the declared Protection Surfaces alongside;
  absent readings mean **unevaluated**, not undamaged. Distinguish representation signal,
  readout quality, and transfer to independent units; use the
  [attribution report](methodology/PROTOCOL.md#attribution-report-format) for details. These
  diagnostics neither replace the Primary Metric nor lower the `claim: confirmed` floor.
- **Flag anomalies** — they route to the next BDP.
- **Write back lasting conclusions** after analysis if the project keeps a
  [Conclusion ledger](#conclusion-ledger-optional-convention). The recorder appends the
  evidence, confidence, Estimand and boundaries; do not rewrite previous conclusions.

### 7. Continue or return

| Condition | Route |
|---|---|
| An authorized target is running or a pre-registered continuation has an available result slot | back to **4** (execute or repair the same target) |
| A Gate blocks a continuation / no result slot is available for new work / hypothesis result needs a direction choice / unresolved design or evidence issue | back to **2–3** (next BDP) |
| Stop / all branches pruned | **end** |

**Return to the human at a BDP** for any of these unresolved design or evidence issues:

- A **gate conflict** with no preregistered priority.
- **Selection on an exposed test** — choosing using a test set already seen.
- Introducing a **low-confidence hard constraint**.
- **Non-reproducible numbers**.
- **Clustering below the target unit** — the claim narrows to the level the clustering
  supports.

## Run Allowance

A Decision's `allowance` is the number of scientific results it authorizes. A target reserves
one slot when it enters `running`; valid metrics complete that result as `done` (or it may later
be marked `pruned`). A negative metric or failed Gate is still a result.

A technical error leaves the same target `running` while the cause is fixed. Once valid metrics
are sealed, that result completes its reserved slot. Abandoning the target before a valid result
releases the reservation. A change to the scientific question, frozen data, estimand, or Gate
is research work and returns to a BDP.

Derive the current Decision's slot state from its target nodes:

- **Completed:** receipt-backed `done` or executed `pruned` nodes.
- **Reserved:** `running` nodes, including targets that still need technical work or receipt
  recording.
- **Available:** `allowance` − completed − reserved.
- Legacy `failed` nodes and `abandoned` nodes have no valid result and consume no slot.

Allowance is attached **per Decision**; there is no global budget. A superseded Decision's
unused slots stay in its history and do not transfer to a later Decision. A new Decision is
needed to authorize a new scientific target or a change of direction. The validator blocks when
completed + reserved slots exceed `allowance`.

## Gate mechanical binding

- The entrypoint evaluates the **Gate** and records `gate.*`; the loop reads `gate.*`.
- **Name the unlock gates explicitly.** The pre-registration must state, **per continuation,
  exactly which gate(s) unlock it** (e.g. "seed expansion unlocks iff `gate.shape` = 1 **and**
  `gate.protection` = 1"), so a mixed outcome ("shape passed but protection failed") is
  unambiguous. Protection gates are pre-registered **with a direction**; where the control
  itself may violate an absolute threshold, state the gate **relative to the control**
  (recipe: [`contract.md`](contract.md) §8; methodology-side guidance:
  `protocols/methodology/PROTOCOL.md`).
- A **failed gate mechanically blocks the branch's pre-registered continuation** (further seeds
  / external-evaluation unlock) and **forces a BDP** — **any** failed gate blocks, regardless
  of which gates the continuation named. You **may not pass it autonomously**.
- **Seed-only replicate continuations are not exempt from gate binding** — a failed gate on
  the base node blocks its pre-registered **Replication** continuations too, and proceeding
  requires a human override **Decision** at a **Branch Decision Point** (the strict rule is
  deliberately upheld over a proposed seed-only exemption).
- **Override** = a human decision recorded in the Decision.
- **Continuing past a failed gate means a new node + a new pre-registered gate — never a relaxed
  one.** A threshold is never relaxed afterwards to keep a result.
- This binding is a **protocol norm in this doc, not a machine check** (which gate governs which
  continuation is config prose).

## Technical recovery and research failure

**Technical problems stay inside the approved node.** A preflight error, process crash, invalid
metrics file, or record-format Finding is not a scientific result. Keep the node `running`; fix
the cause and continue the same target. The node's ignored `runs/<id>/` directory holds its
current logs and outputs; running it again replaces the logs and metrics file. The Code Snapshot
and scientific receipt are created from the execution that yields valid metrics. Do not create
a `debug` child or request another Decision for a technical problem. Repair and validation are
the agent's work; involve the human only if the fix changes the research question or needs a
human-only resource or choice.

Write-time Findings follow **write → validate → repair → revalidate**. A malformed node,
Decision, Comparison, or Dataset Version is repaired in place before the workflow continues.
After a successful run, repairing its record does not rerun it or change its allowance slot.

**Research failure is an observed result.** A valid `metrics.json` with a negative result or a
failed Gate is `done`; analyze it and return to a BDP when the next direction requires a human
choice. Historical `debug` nodes remain readable; technical problems in an authorized target
are handled on that node.

**Gated escalation — `multi-model-consult` (optional Packaging).** When a stuck criterion is
observable — **≥2 consecutive hypothesis failures** leave no viable continuation, or **no
available result slot remains and no authorized target is reserved** — or the human
explicitly asks, you MAY invoke the plugin-level `multi-model-consult` skill for parallel
advisory perspectives before or at the BDP. It **never auto-runs** and is **never routine per
node**; its delegates are **read-only**. The perspectives are advisory input to the **Branch
Decision Point** — they never replace it, and the human's **Decision** authority is unchanged.
The skill is optional sugar; the loop runs identically without it. Inventory + transport:
[packaging.md](packaging.md).

## Stop triggers & branch death

Stop on any of:

- The **human stops at a BDP**.
- No result slot is available for new work, no authorized target remains in progress,
  and no viable pre-registered continuation exists.
- **All live branches are pruned**.

**Branch death = a `prune` Decision at a BDP** (status + evidence bar), **never automatic**.

## Conclusion ledger (optional convention)

An **optional, append-only, project-level knowledge-ledger convention** — the **Conclusion** —
kept at an optional root `conclusions.md`. It is **not a required record kind**; the **DAG +
Decision remain the authority**, and the workflow stays domain-neutral.

- Each entry is a **numbered statement + confidence grade + evidence links** to Experiment
  Nodes, Comparisons, and Decisions (+ status).
- Each conclusion also carries its **boundaries** and its **Estimand**; a correction states
  separately which earlier conclusions this round **strengthened** and which it **weakened**.
  **Effect-size history** entries note which version they **supersede** and whether the
  **frontier has moved** — a moved frontier expires the old effect-size ranking (re-estimate,
  never carry it over). Use the [ledger entry format](methodology/PROTOCOL.md#conclusion-ledger-entry-format).
- **New conclusions may not erase historical counter-examples.**
- **Re-grading an old conclusion is recorded as a new entry, never an edit.**
- If present, the ledger gets at most **advisory** write-time checks (id uniqueness/monotonic +
  evidence-ref resolution).
