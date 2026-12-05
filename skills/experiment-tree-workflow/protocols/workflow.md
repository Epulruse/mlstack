# Experiment Tree Workflow — Operating Protocol

This is the **entry doc**. A fresh driving session runs the whole workflow from the plain
instruction **"read `protocols/workflow.md` and follow it"**. Follow the steps below; pull
store, contract, viewer, and packaging detail from the sibling docs as referenced. The
workflow is a harness-neutral **Protocol Substrate**: any **Harness** that reads files and
runs commands can drive it. No skill machinery and no harness-specific feature is on the
critical path.

Vocabulary authority: [GLOSSARY.md](../GLOSSARY.md). Use its terms exactly.

## Protocol docs

| Doc | Pull from it |
|---|---|
| `workflow.md` (this doc) | The loop; **Roles**; **Branch Decision Point** placement + checklist; **Run Allowance**; **Gate** mechanical binding; failure/retry + debug cap; commit-at-BDP; stop triggers; optional **Conclusion** ledger |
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

## Roles — delegation-first

Four named **Roles** — **proposer**, **executor**, **analyst**, **recorder** — are
**outsourceable units of work**, each defined by a plain-text briefing contract below. They
are *not* hats one agent marches through in sequence.

**Standing ruling — delegation-first, no privileged sequential fallback.** Outsource whatever
you choose to runtime subagents of your own Harness at will. "Do it all yourself" is merely
the **zero-outsourcing degenerate case** — never a recommended default. **Never present
sequential enactment as a mode choice.** How much to outsource is a **runtime dial, not a spec
mode**. Roles need no shipped subagent definitions and no cross-harness subagent standard: the
briefing is portable text and every Harness has subagents. Every role maps to plain protocol
steps any file-reading, command-running Harness can enact — never to harness machinery.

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
can point at it before any compute is spent.

| Status | Meaning |
|---|---|
| `planned` | Proposed, not yet executed. Config/hypothesis/title still editable in place. |
| `running` | Executing. Identity + config + parents are frozen. |
| `done` | Executed successfully (exit 0 + valid `metrics.json`). |
| `failed` | Executed unsuccessfully (anything else). |
| `abandoned` | Terminal: proposed, never executed. |
| `pruned` | Terminal: executed, branch judged dead. |

- While `planned`, edit config/hypothesis/title **in place**; revise a proposal instead of
  chaining proposals.
- On entering `running`, **freeze identity + config + parents**. Any later config change = **a
  new node with the old one as parent**. The config becomes the **Frozen Config**.
- The contract produces only `running → done | failed`. **You write all other transitions.**
- **Prune and abandon are statuses, never deletions.** No node is ever removed; pruned history
  stays inspectable.
- `title`, `status`, and `analysis` stay mutable after execution; git is the audit trail.
- **Same-config re-runs and seed-only variants are always new nodes** (`parents: [original]`),
  never overwrites. Retrying a failed run is a `debug` child, not a second attempt at the same
  node.
- **Parents must have executed** (`done`/`failed`/`pruned`) **by the time the child runs**:
  the parent-executed check fires when the child is `running` or executed. At proposal time a
  `planned` child of a `planned` parent is a legal **pending edge** (created-at-proposal); the
  edge is enforced when the child executes. Parent **existence** is checked at every stage. A
  parent's sequence must be lower than the child's. `parents` asserts **influence provenance,
  not configuration inheritance** — write the full self-contained config. A prose `derivation`
  is **mandatory when `parents` is non-empty**.

**Derived node kind — computed, never stored.** Fixed priority chain (first match wins):

1. `draft` — no parents.
2. `merge` — multiple parents, **always**.
3. `debug` — parent failed.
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

**Governing methodology — `experiment-methodology` (project-local references).** Its
references live in **`protocols/methodology/`** (`SKILL.md`, `PRIORS.md`, `NULLS.md`,
`PROTOCOL.md`), scaffolded there by init; the plugin bundle is the distribution source.
Its Phases 0–6 govern **every experiment cycle** — it is **not gated** like
`multi-model-consult`. Phase→role mapping: 0–3 **proposer**, 4 **executor**, 5 **analyst**,
6 **recorder**; the step pointers below bind each phase into the loop. The references are
plain project files — searchable and drivable offline, no plugin install needed (substrate
guarantee). Without them the loop still runs on the [contract.md](contract.md) writing
norms. Inventory: [packaging.md](packaging.md).

### 1. Orient (session start / resume)

This is how an interrupted session resumes.

1. Scan the store with `CSafeLoader` (fall back to `SafeLoader`): `experiments/*/node.yaml`
   plus each `config.yaml`.
2. Read `decisions/` → take the **latest Decision**. Read the root **`PROJECT.md`** if
   present → the project facts (effect-size history with expiry, dimensions and protection
   surfaces, unit hierarchy, deployment thresholds, tested priors). They are project-local
   facts, never general laws; the methodology's general references live project-local in
   `protocols/methodology/`.
3. **Derive** remaining **Run Allowance** + **current best** + its **Comparable Set**. These
   are derived, never stored.
4. Present them, then **continue within allowance** or **return to a BDP**.

If no Decision exists yet, there is nothing to resume — proceed to **Propose**.

When using the optional receipt runner, start with `python scripts/run_workflow.py resume --json`.
It reports the latest Decision's used and reserved Run Allowance, node/receipt status, failed
Gates, and reviewable record fields. Then complete Orient normally (including the Comparable
Set and project facts). It never executes anything. See [contract.md](contract.md#optional-local-runner).

### 2. Propose (proposer)

- Consume **current best together with its Comparable Set definition**.
- Draft candidate child nodes as `planned`: a config draft + hypothesis/derivation per the
  [contract.md](contract.md) writing norms (a child's `hypothesis` states the expected effect
  and its direction; its `derivation` says which parent reading it builds on).
- **Follow `experiment-methodology` Phases 0–3** (project-local `protocols/methodology/` —
  governing, every cycle):
  - **Phase 0 — gap & dimensions:** read `protocols/methodology/PRIORS.md`; write the
    task's structural facts along its seven axes, each as a prior marked satisfied /
    partial / gap. Propose candidates **only on named gaps**. Derive and write down the
    task's dimension set (dimensions never substitute for one another) and declare its
    **Protection Surfaces** — the dimensions the candidate is most likely to damage.
    Budget against `PROJECT.md`'s effect-size history, respecting its expiry.
  - **Phase 1 — comparison forms:** every main readout declares a **Null** (what an ideal or
    no-effect model reads under the same caliber), a **Comparison Form** (difference / ratio /
    bound / position / increment), a direction, and uncertainty clustered at the estimand's
    unit. State each Null's assumptions; a Null every candidate beats is correct and useless —
    replace it.
  - **Phase 2 — isolation controls:** every injected prior gets a control, and an **Isolation
    Level** is declared **before running** — strict / partial / exploratory. Partial isolation
    lists its co-changes. The level bounds the claim, never whether the run may happen, and is
    **never upgraded after seeing results** — an upgrade is a new preregistration.
  - **Phase 3 — preregistration:** fill the `protocols/methodology/PROTOCOL.md` template
    and freeze it **before any result is seen**: **Estimand** (target population, unit,
    effect, conditioning) and its caliber (existence vs deployment), main readouts +
    comparison forms, dimensions + protection surfaces, unit isolation, power, support
    matching, gate priority, stopping conditions. Clustering must not sit below the
    target unit.
  - **Zero schema change:** all of the above lives in the **hypothesis/derivation prose + free
    `hyperparams` + frozen Gates** — no new config fields, validator unchanged
    ([contract.md](contract.md)).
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
Allowance** of N runs. It happens **in the conversation, never in the Viewer** (the Viewer is a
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
  human request or an observable stuck criterion — see Failure kinds & the debug cap): the
  driving agent's integrated perspectives, agreements/disagreements, and recommended actions.
  **Advisory only** — the human still picks action + targets and grants allowance.

**Graded evidence per action** (the evidence bar, not a prohibition):

- `extend` may rest on `unconfirmed` evidence.
- `prune` and `merge` require `confirmed` evidence **or** an explicit recorded `override`
  statement that the human is deciding against the data — **human judgement, not data**.
- The human may always cross the bar, provided it is recorded.
- **Deterministic heads are directional-only by design** (`seed_semantics: deterministic`,
  e.g. an analytic fit): they can never reach `claim: confirmed` — the ≥2 independent `init`
  replicates + delta>range floor is unreachable by design. Clustered sampling-axis intervals
  are labelled diagnostics, **not a confirmation route**; such nodes report directional
  evidence, and confirmation requires genuinely stochastic `init` replicates
  ([contract.md](contract.md) §2). A `prune`/`merge` resting on deterministic evidence
  therefore uses the recorded `override` path (human judgement), as the bar already requires.

**The human picks action + targets and grants allowance**, or explicitly delegates those choices
to the driving agent for a specified study. Under delegation the driving agent names the nodes,
sets a bounded allowance before compute, and records the original scope of human authorization;
an executor never grants itself more budget. Then:

1. The **recorder writes the Decision** `decisions/dNNN-slug.yaml` (own monotonic sequence, one
   per BDP) with fields: `action` (`extend`/`prune`/`merge`/`stop`), `targets` (node ids),
   `allowance` (granted runs, positive integer), `evidence`, `override` (statement when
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

Commit **at Branch Decision Points, not per node**. If the Decision is already committed before
implementation is ready, make one authorized, focused code checkpoint referencing that Decision
before the batch starts. No per-node tags. The human's choice lives **only in the Decision**;
the Comparison stays the evidence record.

### 4. Execute (executor)

Per approved node + pre-registered continuations **within allowance**:

The optional `python scripts/run_workflow.py run <node-id>` wraps execution steps 2–4 below.
The agent must record the human's Decision, list the node in its `targets`, and write the
node as `running` first. The helper executes exactly that node, not its continuations, and
leaves a local receipt instead of editing the store. The underlying manual contract remains
supported, including cases not covered by the helper's stricter checks.

For a parallel batch, the recorder marks the independently authorized nodes `running` before
dispatch and remains the sole YAML writer. Give each executor its exact node ID, immutable
inputs and resource limits; it writes only its own `--out` contents. Do not edit shared code,
configs or caches while workers are live. Stage dependent children only after the producer's
receipt is linked and its applicable Gates permit continuation. Parallel execution changes
neither the Run Allowance nor the Decision boundary.

For entrypoints that support the [standard zero-fit preflight](contract.md#standard-zero-fit-preflight),
use `doctor --preflight <config.yaml>` during preparation and set `preflight: true` in the Frozen
Config to require the same check before fitting. A setup failure is not an executed node.

1. **Freeze the config** as the node enters `running` (identity + config + parents freeze).
2. **Capture `code_ref`** = HEAD sha at execution start + scoped patch if needed. Use the
   [Code Snapshot scope](store.md#code-snapshot-anchor-head-sha--patch) for dirty detection and
   capture. Include uncommitted execution files, even untracked ones; exclude the ledger and
   old patches. The runner handles this in a temporary index. A nonempty scoped diff requires
   `patch.diff`; node status changes and other ledger writes alone do not make a run dirty.
3. **Run the contract subprocess** per [contract.md](contract.md):

   ```
   python <entrypoint> --config experiments/<id>/config.yaml --out runs/<id>
   ```

   cwd = repo root; one isolated subprocess; capture stdout → `runs/<id>/run.log`, stderr →
   `runs/<id>/run.err.log`. The **entrypoint evaluates the Gate** and emits `gate.<name>` = 0/1
   diagnostics. The out dir is 1:1 with the node id and never reused.
4. Set status: **exit 0 + valid `metrics.json` = `done`; anything else = `failed`**. **Gate
   failure does not change `done`.**

**Phase 4 hygiene (`experiment-methodology`, `protocols/methodology/`):** run the
**zero-training diagnostics to completion before spending training budget**, and follow
`protocols/methodology/PROTOCOL.md` numerical hygiene.

**Reproduction:** use a [detached worktree](store.md#safe-reproduction) with the recorded code,
Frozen Config and pinned inputs. **Never in-place `git checkout`** under a running experiment.

**Entrypoint evolution across nodes.** Prefer a **per-node entrypoint** so later code changes
never disturb an earlier node's reproduction. A **shared entrypoint must keep
backward-compatible branches**: every earlier node's anchor sha + `patch.diff` must still
reproduce its run — e.g. adding a relative-gate branch while preserving the earlier node's
absolute-gate path (the dogfood precedent). Evolving a shared entrypoint in place without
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
3. **Phase 6 — conclusion write-back** (`experiment-methodology`,
   `protocols/methodology/`): append the round's conclusions to the optional root
   `conclusions.md` in the extended entry format (Conclusion ledger below) — confidence +
   boundaries + evidence + **Estimand**; corrections split **strengthened / weakened**;
   effect-size history entries carry supersedes + frontier state. Append-only; advisory
   checks only.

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
- Author cross-branch **Comparisons** (`comparisons/cNNN-slug.yaml`, own sequence, ≥2 nodes)
  carrying `question`, `verdict`, `sample` (the node-id list actually counted per compared
  node), and `claim` (`confirmed`/`unconfirmed`), against the **evidence floor**
  ([contract.md](contract.md)): every sample value listed + mean + range(min–max); `confirmed`
  requires delta greater than the range across **≥2 independent replicates** (`init` semantics
  only). **No arithmetic is stored** in a Comparison; sample membership is a judgement that
  leaves a trace.
- **Phase 5 attribution** (`experiment-methodology`, `protocols/methodology/`): every
  claim names its **dimension** and gives that dimension's **Comparison Form result +
  control increment + Isolation Level** — all four together. The Phase 0 **Protection
  Surfaces** are reported alongside; an absent protection surface is **unevaluated, not
  un-degraded**. Dimensions and protection surfaces are diagnostic-layer reporting in the
  verdict — **never a second ranking axis** (the single **Primary Metric** and the
  `claim: confirmed` floor stand).
- **Flag anomalies** — they route to the next BDP.

### 7. Continue or return

| Condition | Route |
|---|---|
| Allowance remains **and** next is a pre-registered continuation (gate-passed seed expansion / ≤3 debug) | back to **4** (auto-execute) |
| Gate blocks / allowance exhausted / debug cap / anomaly / hypothesis failure / methodology hand-back trigger (below) | back to **2–3** (next BDP) |
| Stop / all branches pruned | **end** |

**Hand-back triggers (`experiment-methodology`, `protocols/methodology/`).** Any of
these returns to the human at a BDP — explain the situation and ask; never resolve them
autonomously:

- A **gate conflict** with no preregistered priority.
- **Selection on an exposed test** — choosing using a test set already seen.
- Introducing a **low-confidence hard constraint**.
- **Non-reproducible numbers**.
- **Clustering below the target unit** — the claim narrows to the level the clustering
  supports.

## Run Allowance

- The budget unit is the **executed node count** — runs, not GPU-hours or wall-clock. Every
  executed node (`done`/`failed`, **including debug and replication**) consumes **1** allowance.
- Allowance is attached **per Decision**; there is **no global budget**.
- **Remaining allowance is derived, never stored**: granted `allowance` − executed nodes
  referencing that Decision (the node's `decision` ref).
- **Per-Decision accounting, not a round-level pool.** "Remaining allowance" always refers to
  the **current authorization** (the latest Decision). A superseded Decision's unused
  remainder **stays history** — it is not re-authorizable and never carries over; spending it
  again takes a **new BDP and a new Decision** granting fresh allowance. A round-level picture
  (total runs spent this session) is presentation only, never a second budget authority.
- **Allowance accounting (executed ≤ granted) is a blocking write-time check.**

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

## Failure kinds & the debug cap

Two failure kinds, handled differently:

- **Implementation failure** (crash / contract breach) → a **`debug` child** (a new node). An
  implementation-fix debug child **auto-executes within allowance, no new BDP** (hypothesis
  unchanged, direction already approved). Its **derivation names the failure fixed** and its
  **hypothesis is inherited**. A "debug" that **changes the hypothesis/direction is a new
  proposal → BDP**, not an auto-continuation.
- **Hypothesis failure** (the run executed but the gate failed / the result is negative) → a
  **`prune`/`extend` Decision at a BDP**. Hypothesis failure is **never auto-handled**.

**Debug cap:** **≤3 consecutive debug nodes per failure lineage**, then a **forced BDP**.
Writing a **4th consecutive debug node in a failure lineage with no intervening Decision is a
blocking Finding** — return to a BDP. A **new Decision** after the forced BDP re-authorizes and
**restarts the count**. The cap is blocking so you cannot grind past an unbounded debug chain.

**Gated escalation — `multi-model-consult` (optional Packaging).** When a stuck criterion is
observable — the **debug cap** forces a BDP, **≥2 consecutive hypothesis failures** leave no
viable continuation, or **allowance is exhausted with no viable continuation** — or the human
explicitly asks, you MAY invoke the plugin-level `multi-model-consult` skill for parallel
advisory perspectives before or at the BDP. It **never auto-runs** and is **never routine per
node**; its delegates are **read-only**. The perspectives are advisory input to the **Branch
Decision Point** — they never replace it, and the human's **Decision** authority is unchanged.
The skill is optional sugar; the loop runs identically without it. Inventory + transport:
[packaging.md](packaging.md).

## Stop triggers & branch death

Stop on any of:

- The **human stops at a BDP**.
- **Allowance is exhausted with no viable continuation**.
- **All live branches are pruned**.

**Branch death = a `prune` Decision at a BDP** (status + evidence bar), **never automatic**.

## Conclusion ledger (optional convention)

An **optional, append-only, project-level knowledge-ledger convention** — the **Conclusion** —
kept at an optional root `conclusions.md`. It is **not a required record kind**; the **DAG +
Decision remain the authority**, and the workflow stays domain-neutral.

- Each entry is a **numbered statement + confidence grade + evidence links** to Experiment
  Nodes, Comparisons, and Decisions (+ status).
- **Extended entry format (`experiment-methodology` Phase 6, `protocols/methodology/`):** each
  conclusion also carries its **boundaries** and its **Estimand**; a correction states
  separately which earlier conclusions this round **strengthened** and which it **weakened**.
  **Effect-size history** entries note which version they **supersede** and whether the
  **frontier has moved** — a moved frontier expires the old effect-size ranking (re-estimate,
  never carry it over).
- **New conclusions may not erase historical counter-examples.**
- **Re-grading an old conclusion is recorded as a new entry, never an edit.**
- If present, the ledger gets at most **advisory** write-time checks (id uniqueness/monotonic +
  evidence-ref resolution).
