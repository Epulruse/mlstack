# Store & Validation Protocol

How the **Experiment Tree** and its **Code Snapshots** are stored and checked. Resolve domain terms in [`GLOSSARY.md`](../GLOSSARY.md).

Sibling protocols: [`workflow.md`](workflow.md) (the loop, **Roles**, **Branch Decision Point** placement, commit-at-BDP step, allowance and recovery rules), [`contract.md`](contract.md) (the **Execution Contract**, **Frozen Config** field list, writing norms), [`viewer.md`](viewer.md) (the read-only **Viewer**, Findings rendering, conspicuous markers, display suppression), [`packaging.md`](packaging.md) (the `scripts/` command convention and the repo environment).

Operate under these standing conventions:

- **cwd = repo root for every command.** All paths are repo-relative. All state lives in repo files.
- **The agent is the sole writer of the store.** The **Viewer**, the contract template, and the validator only read.
- Records are YAML, read with `safe_load`. The agent authors and edits them as text (see [Serialization](#serialization)).

---

## 1. Layout

Use **one directory per Experiment Node**. The freeze boundary is per-node, and co-location keeps git diffs node-scoped and lets the **Viewer** glob a single pattern. Do not split one experiment across directories by record kind, and do not keep a single graph file (every result write would rewrite the whole file).

```
/                          repo root = cwd for every run
├── GLOSSARY.md            vocabulary authority
├── conclusions.md         optional root knowledge ledger (append-only; NOT a record kind)
├── src/                   experiment code, structure free
├── data/                  thin-referenced datasets: small identity files committed, large corpora gitignored
├── experiments/           the node store — topology authority (committed)
│   └── <node-id>/         one directory per Experiment Node
│       ├── config.yaml    Frozen Config, fixed at running
│       ├── node.yaml      node record
│       └── patch.diff     only when the tree was dirty
├── comparisons/           cNNN-slug.yaml (committed)
├── decisions/             dNNN-slug.yaml (committed)
├── datasets/              Dataset Version registry (committed)
│   └── <slug>-v<N>.yaml
└── runs/                  gitignored execution outputs
    └── <node-id>/         metrics.json, artifacts/, logs, receipt.json
```

Rules:

- **`runs/` is gitignored wholesale.** Seal execution facts next to the node so readers do not require local run outputs (see [Node record](#3-node-record)).
- **Out dir ↔ node id is 1:1.** Technical problems are fixed in the same authorized target and workspace; a new scientific run is a new node.
- **No source copies inside node dirs.** Git is the snapshot mechanism; do not adopt a `source_snapshot/` practice of verbatim `.py` copies.
- The optional root **`conclusions.md`** is an append-only **Conclusion** ledger convention, **not a record kind** (rules in [`workflow.md`](workflow.md)).
- **Packaging** artifacts (skill copies, instruction bridges) are deliberately absent from this layout — they belong to [`packaging.md`](packaging.md), not the store.

### The six record kinds

| # | Record kind | Path | Notes |
|---|---|---|---|
| 1 | **Frozen Config** | `experiments/nNNN-slug/config.yaml` | Fixed once the node starts running. Field list in [`contract.md`](contract.md). |
| 2 | Node record | `experiments/nNNN-slug/node.yaml` | See [Node record](#3-node-record). |
| 3 | Dirty-state patch | `experiments/nNNN-slug/patch.diff` | Present **only when the tree was dirty**. A git diff, **not YAML**. |
| 4 | **Comparison** | `comparisons/cNNN-slug.yaml` | Evidence record; structure and writing norms in [`contract.md`](contract.md). |
| 5 | **Decision** | `decisions/dNNN-slug.yaml` | The human's act at a **Branch Decision Point**; schema in [`workflow.md`](workflow.md). |
| 6 | **Dataset Version** | `datasets/<slug>-v<N>.yaml` | Registry; see [Dataset Version registry](#4-dataset-version-registry). |

### Id sequences

- **Experiment Node** id = `nNNN-slug`: a monotonic sequence + a neutral slug fixed at creation, **immutable once assigned**, usable directly as the file/directory name. Carry human labels in the mutable `title`, never in the id (an id assigned at proposal time cannot know the outcome).
- **Comparison** id = `cNNN-slug`, its **own monotonic sequence** — a separate sequence space, so inserting a Comparison never skips node numbers.
- **Decision** id = `dNNN-slug`, its **own monotonic sequence**, like `comparisons/`.
- **Dataset Version** files use a **per-dataset version counter**, `datasets/<slug>-v<N>.yaml` — each dataset line versions independently, not a global sequence.

The monotonic node sequence gives a topological order for free: a parent's sequence must be lower than its child's, so the DAG is acyclic by construction (no cycle detection needed).

---

## 2. Commit boundary & data pinning

**Commit** `experiments/`, `comparisons/`, `decisions/`, `datasets/`, and `src/`.

**`data/` is split by kind:**

- **Small identity-bearing files** — ratings, split/holdout assignments, rosters — are **committed**.
- **Large corpora/audio/features** are **gitignored** and **hash-pinned in the registry**, with hashes computed **once at registration** (see [Dataset Version registry](#4-dataset-version-registry)).

**Adding ignores does not unstage already-indexed files.** If large data files were indexed before the ignore patterns existed, they stay tracked until the index is rebuilt (working-tree files stay on disk):

```
git rm -r --cached .
git add -A
git commit -m "rebuild index honoring .gitignore"
```

`mlstack init` appends only the missing ignore lines and **warns** when already-indexed `data/` files match them; it never unstages anything itself.

**Run-artifact consumption:** a node consuming another run's artifacts pins them via its **committed config `data` path + `data.hashes` entry** (`data.hashes` is a map of repo-relative path → sha256 hex). The hash lives in a committed record, so the pin **survives the `runs/` gitignore boundary**. There is **no artifact copying into the store**. Reproducing a consuming node requires the artifact to still exist locally (personal single-machine, best-effort).

`data/` semantics, the `data` ref shape, and identity comparability rules live in [`contract.md`](contract.md) and [Dataset Version registry](#4-dataset-version-registry) below.

---

## 3. Node record

The node record (`experiments/nNNN-slug/node.yaml`) carries these fields:

| Field | Notes |
|---|---|
| `id` | Immutable `nNNN-slug`. |
| `title` | Mutable human label. |
| `status` | One of `planned` / `running` / `done` / `failed` / `abandoned` / `pruned`. |
| `config_ref` | Reference to the **Frozen Config** (`config.yaml` in the node dir). |
| `config_hash` | Hash of the **Frozen Config** (canonical formula below). |
| `code_ref` | Git anchor + dirty flag + patch reference (shape below). |
| `fingerprint` | Advisory dedup key (canonical formula below). |
| `created_at` / `started_at` / `finished_at` | Timestamps. |
| `metrics` | Flat map **copied in** from `metrics.json` — not just pointed at. |
| `out_dir` | Reference to the node's ignored execution workspace, `runs/<node-id>/`; reused only for the same authorized target. |
| `env_snapshot` | Reference; best-effort environment snapshot. |
| `derivation` | Prose; **mandatory when `parents` is non-empty**. |
| `decision` | `dNNN` ref to the authorizing **Decision**; set when the node is approved/executed under a Decision. |
| `analysis` | Agent prose, **mutable**. Exactly one `analysis` field — no separate notes. |

The execution fields above describe the legacy inline form. For a new receipt-backed result,
the agent records `receipt: {sha256: <digest>}` beside `node.yaml`. A sealed successful receipt
is the authority for metrics, Gate results, timestamps, outcome, hashes and the Code Snapshot.
The node keeps its ID, title, Decision, analysis and other authored fields. Do not keep inline
copies of execution facts or a terminal status; readers derive `done` (an explicit human
`pruned` override remains allowed). A technical problem that produces no valid metrics leaves the node `running`; it can be fixed
in the same target without creating a terminal receipt or DAG node. Legacy
failed receipts remain readable. Keep the successful receipt, Frozen Config and any reviewed
`patch.diff` together in Git. Preserve their bytes across checkouts (`experiments/.gitattributes`:
mark these three file names `-text`). Local predictions, checkpoints, logs and raw `metrics.json`
remain in ignored `runs/` and may be removed without erasing the sealed result. Old inline
records do not need migration.

**`parents` and `hypothesis` live only in the Frozen Config** — single source of truth. Read DAG edges from config; the node record does not duplicate them.

### `code_ref` shape

```yaml
code_ref:
  sha: <HEAD sha at execution start>   # 40-char commit sha
  dirty: true                          # false when the execution scope was clean
  patch: patch.diff                    # present only when dirty
```

The anchor is the HEAD sha at execution start; there are **no per-node tags**. Uncommitted
execution files are allowed, but the patch must capture those changes, including non-ignored
untracked files. Changes to the ledger alone do not make a snapshot dirty.

### Lifecycle & mutation

- A node is **created at proposal time** (`planned`), so a **Branch Decision Point** can point at it before compute is spent.
- While `planned`, config/hypothesis/title may be **edited in place**. Revise a proposal in place instead of chaining proposals.
- Once `running`, **identity + config + parents freeze**. Any later config change = a new node with the old one as parent. The Code Snapshot is taken from the execution that produces valid metrics.
- `title`, `status`, and `analysis` stay mutable after execution; git is the audit trail.
- **Prune and abandon are statuses, never deletions.** No node is ever removed. Abandon may close a target that was started but stopped before producing a valid result.
- A new scientific run or seed-only variant is a new node (`parents: [original]`). A technical problem is fixed in the same target: keep it `running`, preserve its workspace, and invoke the runner again. Current logs are written directly under `runs/<node-id>/`; the valid result seals the Code Snapshot used for that execution. No debug child or new Decision is created for a technical problem.

The runner produces `running → done` only after valid metrics are available. A technical failure leaves the target `running` and its allowance slot reserved; it does not create a terminal `failed` receipt. The agent may abandon the target if it stops without a valid result. Historical failed receipts remain readable.

### Derived node kind (never stored)

Compute node kind from parents and config; never store it. Fixed priority chain (first match wins):

1. `draft` — no parents.
2. `merge` — multiple parents, **always**.
3. `debug` — a historical parent has status `failed`.
4. `replication` — single parent whose **execution-relevant config subtree** differs from that parent's **only in `seed`** (or not at all).
5. `improve` — otherwise.

The **execution-relevant subtree** is `entrypoint`, `seed`, `data`, `hyperparams`, `primary_metric`, `env` — **excluding `hypothesis` and `parents`**, which are required config fields that necessarily differ between a parent and its child. Fingerprint equality is the special case where the seed is unchanged. Multi-parent wins over replication, and **multi-parent nodes never fold**; `debug` outranks `replication`. This kind remains for historical failed-node lineages; new technical retries stay on their original node. The validator and the **Viewer** use this same corrected test — do not use the original fingerprint-equality replication test.

---

## 4. Dataset Version registry

A **Dataset Version** is a registered, hash-pinned, versioned declaration of a dataset — its components, evaluation protocol, and version lineage. It is the unit of **Data Identity**.

- **File:** `datasets/<slug>-v<N>.yaml`, committed.
- **Identity key:** the `<slug>-v<N>` id string itself is the canonical key. The **Comparable Set** derives identity by **string equality** — no hash recomputation at read time.
- **Uniqueness:** no two files may share `<slug>-v<N>` (an identity-key collision corrupts the Comparable Set — blocking check).
- **Authorship:** agent-authored text, read with `safe_load`; no program ever does load→dump.

Registry record fields:

| Field | Content |
|---|---|
| `name` | dataset slug |
| `version` | N — the per-dataset version counter |
| `components` | list of `{path, sha256, kind}`; `kind` ∈ `corpus` \| `features` \| `ratings` \| `split` \| `holdout` \| `roster` |
| `protocol` | split-kind label + split source + panel/mask list |
| `supersedes` | prior version id (`<slug>-v<N>`), optional — the version lineage edge |
| `created_at` | registration timestamp |
| `notes` | provenance prose |

The validator's required-field set is `name` / `version` / `components` / `protocol`, and each component must carry `path` + `sha256` + `kind`. `created_at` / `notes` are provenance fields outside that required set; `supersedes` is explicitly optional.

**Component kinds and the commit boundary:**

| Kind | Git treatment | Missing-path check |
|---|---|---|
| `ratings`, `split`, `holdout`, `roster` (identity-bearing) | committed | blocking |
| `corpus`, `features` (large) | gitignored, hash-pinned in the registry | advisory |

**Hashes** pin the bytes registered under that Dataset Version. The runner checks identity-bearing components before fit; opt in to checking all components with `--all-data`. The store validator and Viewer do not re-hash components. Component-hash equality across versions is advisory.

**Config reference:** the **Frozen Config**'s `data` subtree carries an **optional `dataset: <slug>-v<N>` ref** to a registry record. `paths` remain the thin references the entrypoint reads; `dataset` is store/comparability metadata, **not consumed by the contract**. A node without `dataset` has no declared **Data Identity** → excluded from the Comparable Set and ranking, shown with a conspicuous **"identity undeclared"** marker (advisory, never a write refusal). Identity lives in the Frozen Config; the node record does not copy it.

**Mutation & staleness:** old nodes are never rewritten — they keep their original identity and remain valid records of what ran. Corrected ratings or a re-audited identity create a **new registry version that `supersedes` the old**, never a rewrite. **Staleness is derived** from `supersedes`, never a stored flag. A re-run on corrected data is a new node. Principle: **mark, don't rewrite; staleness derived, not stored.**

Support/roster is **not** a stored identity component — it is enforced entrypoint-side via structural `require()` checks (a [`contract.md`](contract.md) writing norm), emitted as diagnostics.

---

## 5. Git model

**Single `main` branch, linear history.** The **node store is the topology authority**; git's job is narrow — an **immutable code anchor per execution** — and git history is a convenience, not a second authority. The DAG is **not** a git branch structure: pruned-but-preserved branches, never-executed `planned`/`abandoned` nodes, and same-config **Replications** are not expressible as git branches without noise, and sequence ids already encode the topology. Personal single-user scope needs no isolation branches.

### Code Snapshot anchor: HEAD sha + patch

`code_ref` = **HEAD sha at execution start + `patch.diff` if needed**. A batch checkpoint
lets many nodes share one anchor. The patch captures deviations in execution files from that
anchor, not changes to the Experiment Tree ledger.

**Snapshot scope.** Start with all tracked and non-ignored untracked files. Exclude the
four reserved files inside each Experiment Node directory (`node.yaml`, `config.yaml`,
`receipt.json`, `patch.diff`), top-level YAML records in `comparisons/`, `decisions/` and
`datasets/`, and root `PROJECT.md` and `conclusions.md`. Keep code, non-ignored inputs and
other files, including extra execution files next to a node. The Frozen Config and sealed
receipts are stored and hash-checked separately. Do not consume mutable ledger text as an
implicit execution input; pin any required input bytes or producer receipt in the Frozen Config.

Capture procedure at execution start:

1. Record the anchor: HEAD sha (`git rev-parse HEAD`).
2. Use the same include/exclude paths for `git status --porcelain=v1 -z --untracked-files=all`,
   collecting untracked files, and generating the binary diff against the anchor.
   The runner uses a temporary index and object directory so the live Git index stays untouched.
   For manual capture, remember that a plain `git diff HEAD --binary` cannot see untracked
   sources: mark only in-scope untracked paths with `git add -N` before the scoped diff.
3. Store a nonempty patch as `patch.diff` and set `code_ref.dirty: true`; otherwise omit
   the patch and set `code_ref.dirty: false`. Keep legacy snapshots unchanged.

**No per-node tags.** The anchor commit is "whatever HEAD was", shared by many nodes, and half the snapshot lives in the patch — tagging it `nNNN-slug` would falsely claim "this commit is this node's code". Tags are reserved for **human milestones, outside the protocol**.

### Commit cadence: at Branch Decision Points

Commit **at Branch Decision Points**, not per node. When authorized, put shared execution code
and its tests in the BDP commit before the first node starts. If the Decision is already
committed and the code is not ready yet, use one focused code checkpoint before running the
batch, with the same Decision ID in its message. Review and stage explicit paths; do not
blindly stage caches, private files, or another worker's changes. A later intentional
execution edit can still be captured in a dirty patch without another per-node commit.

**The commit message at each Branch Decision Point references the Decision id (`dNNN`)**, so **`git log --grep dNNN`** anchors Decision→commit. The Decision record itself carries **no self-referential sha**. The commit-at-BDP step lives in [`workflow.md`](workflow.md).

### Safe reproduction

Reproduce in a detached checkout:

```
git worktree add --detach <temp dir> <sha>
```

In the new worktree, apply the recorded patch if `dirty: true`. Then supply the exact Frozen
Config at the original relative path and check its recorded hash. Restore any declared inputs
from their pinned sources. For a producer referenced through `data.receipts`, supply its node
record, Frozen Config, sealed receipt and patch (if dirty) at their original relative paths,
plus any consumed artifacts. Verify the pins rather than using whatever records were present
at the code anchor. Use a fresh output path. This also works for legacy patches that already
carry ledger files; verify or restore the authoritative input bytes after applying the patch.

**Never in-place `git checkout`** — on a single trunk it moves the working tree and interrupts a running experiment.

**Precondition:** the repo must have **at least one commit before the first execution**, or there is no HEAD to anchor.

---

## 6. Serialization

**Agent-authored structured records are YAML**, read with PyYAML `safe_load`. `patch.diff` is a Git diff. `metrics.json` and the machine-generated sealed `receipt.json` are JSON.

**HARD RULE — the agent authors and edits records as text; no program ever does load→dump.** PyYAML's two defects (comments dropped, `sort_keys=True` by default) only bite on programmatic rewrite. The agent is the **sole writer**, using file tools; the **Viewer**, the contract template, and the validator all **only read**. The recorder **Role** is agent text-writing (the driving agent or a delegated subagent), never program load→dump.

Security and integrity:

- **`safe_load` is mandatory everywhere.** `yaml.load` is as powerful as `pickle.load`; configs are read from files, so this is an injection surface. Use **`CSafeLoader` when available, falling back to `SafeLoader`; never the full Loader.** Both safe loaders are safe — the C-loader preference is about the Python implementation, not about relaxing the rule.
- **PyYAML silently accepts duplicate keys (last wins)** — a real integrity risk for agent-authored YAML. The duplicate-key check belongs to the validator (below).

---

## 7. Canonical hashes

These formulas are **fixed at implementation — the recorder and the validator must agree on them exactly.** Both hashes are **sha256 hex** strings.

- **`config_hash`** = sha256 hex of the **exact bytes of `config.yaml`**.
- **`fingerprint`** = sha256 hex of:

  ```
  config_bytes + b'\x00' + anchor_sha.encode('ascii') + b'\x00' + patch_bytes
  ```

  where `config_bytes` = exact bytes of `config.yaml`, `anchor_sha` = the HEAD sha string (`code_ref.sha`), and `patch_bytes` = exact bytes of `patch.diff`, or `b''` when absent.

Compute `config_hash` when the node enters `running` (the config is frozen and hashed then). Compute `fingerprint` from the frozen config + git commit anchor + dirty patch content; the patch must be included, or two runs at the same commit with different dirty code would collide.

**`fingerprint` is an advisory dedup key, not a uniqueness constraint.** On collision the agent neither refuses nor stays silent: **surface the collision at the Branch Decision Point** (e.g. "identical config+code to n007, which scored X; re-running only for stability") and let the human decide. The executed-node fingerprint recomputes to the stored value as a blocking write-time check.

---

## 8. Viewer access to the store

The **Viewer** scans the authority at launch — `experiments/*/node.yaml` plus each `config.yaml` (since `parents`/`hypothesis` live only in the config) — builds the graph **in memory**, and offers a **manual refresh key**. **No persistent index.** Logs and artifacts under gitignored `runs/` are **lazy-loaded on node detail**, never part of the launch scan.

The scan must use **`CSafeLoader` when available, falling back to `SafeLoader`**. Measured launch scan (Windows, Python 3.14.3, median of 5):

| Nodes | pure-Python `SafeLoader` | `CSafeLoader` |
|---|---|---|
| 300 | 901 ms | 209 ms |
| 1000 | 3013 ms | 735 ms |

The sub-second assumption holds only with the C loader; with it, **no persistent index is needed even at 1000 nodes**. The fallback path is the only case where an index would ever be reconsidered. Rendering rules, markers, and Findings display live in [`viewer.md`](viewer.md).

---

## 9. Validation protocol

The store invariants are a checkable net, not prose-only honor-system conventions. A **Finding** is a reported breach of a store invariant, in two grades:

- A **blocking** Finding halts the workflow loop until the agent repairs it.
- An **advisory** Finding is surfaced to the human at the next **Branch Decision Point** and never blocks.

**Findings are derived, never stored as records** — re-derived each scan, no second authority. A Finding is distinct from a **Gate**, which is an experiment-layer threshold on a result rather than a store-integrity rule.

### 9.1 The validator

- **Home and language:** `scripts/validate.py`, Python, **stdlib + PyYAML only**, invoked `python scripts/validate.py` from repo root (harness-neutral, no sh-specific syntax). The `scripts/` command convention is documented in [`packaging.md`](packaging.md).
- **Reads use `safe_load` semantics** — **`CSafeLoader` when available, never the full Loader.**
- **Read-only check net: the validator never writes.** The agent remains sole writer.

### 9.2 Blocking is a protocol rule, not a physical gate

The validator is a script and cannot physically refuse the agent's write. **Blocking is therefore a protocol rule:** after a store write the agent runs the validator and **must repair any blocking Finding and re-run before the loop proceeds** (the loop's record step, [`workflow.md`](workflow.md)).

- **Mechanical repairs** (missing field, dangling ref, stored arithmetic) **are the agent's own job** — no human needed. **Escalate to the human only when the repair itself requires a decision.**
- **Advisory Findings never block**; they are surfaced at the next Branch Decision Point (conspicuous, not forbidden).
- **Findings are derived, never persisted as records.**

### 9.3 Triggers

1. **After every store write**, all record kinds — Experiment Node / Decision / Comparison / Dataset Version. Mandatory in the loop's record step. "After a run completes" is covered by the node write.
2. **On Viewer launch** — the launch scan runs the checks and renders Findings conspicuously, but the Viewer **never refuses to render** (read-only lens).
3. **On demand**, any time.

**Not "before write":** the validator reads files, so **write-then-validate-then-repair** is the loop.

### 9.4 Interface

- Human-readable report to **stdout**, Findings **grouped by severity**, each carrying **record id + rule name + detail**.
- **Exit 0 = no blocking Finding** (clean or advisory-only); **exit 1 = blocking present**. Advisory does not affect the exit code.
- **No JSON report, no persisted report file.**
- The **Viewer imports the same module** to reuse the check logic rather than shelling out — one implementation, no launch subprocess overhead.

### 9.5 Scan scope and lifecycle staging

**Always a full-store scan; no incremental/targeted mode.** Cross-record rules (allowance accounting, fingerprint collisions, registry-id uniqueness, ref resolution) need the whole store anyway, and personal scale is sub-second.

Checks stage by **whether the node has executed**:

- **Executed nodes — `done` / `failed` / `pruned`** (pruned = executed, branch judged dead) — get the **full checklist**.
- **Never-executed / mid-execution nodes — `planned` / `running` / `abandoned`** — get **schema + reference checks only**. A `planned` config is not yet frozen; a `running` node has a frozen config but no metrics/`code_ref` results yet — execution checks would false-warn.
- **The parent-executed check is staged by the child:** it fires only when the child is `running` or executed (`done`/`failed`/`pruned`). A `planned`/`abandoned` child may carry a **pending edge** to a `planned` parent — nodes are created at proposal time, so a proposal may point at another proposal. Parent **existence** (dangling-ref) is checked at every stage.
- The optional **Conclusion ledger**, if present, gets **advisory** id-uniqueness/monotonic + evidence-ref resolution (at most advisory). The ledger is a convention, not a record kind.

**Scan-level failures:** a record that fails to parse (YAML syntax error) or cannot be read is a **blocking Finding** — rule name + record id + detail, **exit 1**. The store cannot be trusted, so the loop must not proceed; repair is mechanical (the agent fixes the file). The Viewer renders everything it can parse and shows the Finding conspicuously — it never refuses to render.

**Scope note:** the `code_ref` sha-exists check applies to Experiment Nodes, **not Decisions** — a Decision carries no self-sha (it is anchored by the Branch Decision Point commit message).

### 9.6 The four severity/homing calls

- **Allowance accounting — BLOCKING.** Count completed scientific results (`done`/executed `pruned`) plus `running` targets that reserve a slot. Legacy `failed` and `abandoned` records do not consume a result slot. The rule is defined in [`workflow.md`](workflow.md).
- **Display-suppression — VIEWER-ONLY.** The derived "beats range" annotation (suppressed unless both compared sides have ≥2 independent replicates; range used = the larger of the two) is a derived rendering rule — derived, never stored, never checked at write. The validator keeps only the machine floor: `claim: confirmed` requires ≥2 independent replicates in `sample` (blocking). The agent's recorded `claim` stays the authority. The rule homes in [`viewer.md`](viewer.md).
- **`uncertainty_axes` — WELL-FORMEDNESS ONLY, if present.** If present, it must be a **mapping with non-empty string labels** (blocking, required-fields family). **No key/glob-matching check**: a declared glob may legitimately match nothing when a small-support subgroup is omitted under null→omit, so a naive presence check would false-warn. The enforcement surface for undeclared spread keys stays the Viewer's conspicuous **"axis undeclared"** marker; no suffix heuristic. Axis-label truthfulness remains a writing norm, out of scope.
- **Roster overlap check — DECLINED.** No canonical id-list form is defined in the domain-neutral substrate; the optional declared-train/test-overlap check is dropped. Mandating an id-list shape would drag domain structure into the validator. The entrypoint-side structural `require()` is the primary and stronger mechanism (it checks runtime support, not just declared files). The validator stays **zero-domain-knowledge**; holdout enforcement stays entrypoint-side.

### 9.7 Validator checklist

#### Blocking

- **Lineage:** parents exist and precede the child in sequence. When a child runs or is executed, its parents must have executed. Planned and abandoned children can have pending edges (§9.5).
- **Records:** required fields and valid enums, unique YAML keys, and consistent node ID, directory and output path. References resolve to their records. Metrics are flat, numeric, finite and non-null. The Primary Metric is not a diagnostic count or Gate. Optional `uncertainty_axes` entries have non-empty labels.
- **Execution:** the Code Snapshot anchor exists, its patch applies, and the config hash and fingerprint recompute. Published receipts must match their recorded checksums and their inputs.
- **Comparisons:** `sample` and `claim` are required; stored arithmetic is not allowed. Every sampled node belongs to the comparison and is counted once. `confirmed` requires two populated sample groups, successful executions with finite Primary Metric values, and at least two independent `init` replicates. Count each seed once per replication family; a repeat of an ancestor's seed is not independent.
- **Decisions:** validate targets, action, allowance and evidence references. An explicit human instruction can justify a Decision but is not confirmed evidence. `prune` or `merge` requires a valid `confirmed` Comparison or an explicit override. Completed results plus reserved `running` targets stay within allowance; technical repair stays within the target's existing reservation.
- **Data Identity:** the Dataset Version resolves. Registry IDs are unique, required fields are present, `supersedes` resolves, and identity-bearing paths (ratings, splits, holdouts, rosters) exist.

#### Advisory

- Fingerprint collisions, missing Primary Metric values, and undeclared Data Identity.
- Missing local corpus or features and matching component hashes across Dataset Versions.
- Duplicate, out-of-order, or unresolved Conclusion references in an optional ledger.

#### Checked elsewhere

- The analyst and human evaluate the verdict, comparison design, delta versus replicate range, and declared Uncertainty Axes at the Branch Decision Point. The Viewer derives numbers and its display annotations.
- The workflow binds Gates to continuations; the entrypoint checks runtime support and roster overlap. `run` and `doctor --verify-data` check dataset bytes; the store validator and Viewer do not re-hash them.

The replication kind depends on the execution-relevant config (`entrypoint`, `seed`, `data`, `hyperparams`, `primary_metric`, `env`), not the hypothesis or declared lineage. Resolve kinds in this order: draft (root), merge (multiple parents), debug (failed parent), replication (only the seed may differ), improve (other changes). Only `seed_semantics: init` can supply independent initialization evidence.

---

## 10. Environment

Run helpers with the **repo environment** (see [`packaging.md`](packaging.md)). The repo ships a `.venv`; on Windows, invoke the validator from repo root as:

```
.venv\Scripts\python.exe scripts\validate.py
```

The generic, harness-neutral invocation is `python scripts/validate.py` from repo root; use the `.venv` interpreter when the active environment is not already the repo environment.
