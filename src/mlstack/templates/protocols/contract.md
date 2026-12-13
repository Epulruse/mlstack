# Execution Contract & Writing Norms

The **Execution Contract** is the thin, harness-neutral convention that makes an **Experiment Node** executable: a self-contained configuration in, a declared entrypoint invoked as an isolated subprocess, structured metrics and status out. This doc codifies the contract surface (§5), the metrics & comparison writing norms (§6), and the data-ref / identity semantics (§7). It is written as direct instructions: follow them when authoring a **Frozen Config**, adapting experiment code, and writing `analysis` / **Comparison** prose.

- Resolve domain terms in [`GLOSSARY.md`](../GLOSSARY.md). Use exact field names and IDs in records.
- Sibling protocols: [`store.md`](store.md) (layout, record kinds, git anchor, validator, registry schema), [`workflow.md`](workflow.md) (loop, **Roles**, **Branch Decision Point**, gate continuation binding), [`viewer.md`](viewer.md) (rendering, markers, derived aggregates), [`packaging.md`](packaging.md) (command convention, repo environment).
- The agent adapts experiment code to this contract. The contract mandates **no SDK, no imports, no language or framework lock-in, and no code structure**.

## 1. Contract shape

- Keep the contract **domain-neutral / general-purpose**. It is a pure file/CLI convention plus the reference template below. The calibration project (music emotion recognition) is context only — never narrow the contract to it.
- Do not require an SDK or a runner API. A shared runner + per-node configs, or per-node scripts, are both fine; code structure is free.
- Read YAML records with `safe_load` semantics (see `store.md`); execution output and sealed receipts are JSON. The agent is the sole YAML writer — no program does load→dump. The entrypoint only **reads** its config and **writes** `metrics.json` / artifacts.

## 2. Input: the self-contained Frozen Config

Write a **full, self-contained YAML config per node** — never a parent-diff. Diff is a display concern derived by comparing parent/child files (`viewer.md`). The file the entrypoint executes is the node's **Frozen Config**, fixed once the node starts running; freezing mechanics, identity, and lifecycle belong to `store.md` / `workflow.md`.

### Required fields

| Field | Shape / rule |
|---|---|
| `hypothesis` | Text — the node's **Hypothesis**: what question this experiment tests. Lives only in the Frozen Config. |
| `parents` | Node-id list, multi-parent allowed. **Derivation Edge** provenance (influence), not configuration inheritance. DAG edges are read from here. |
| `entrypoint` | Repo-relative path of the script invoked per §3. |
| `seed` | The run seed; mandatory reproducibility input (§5). |
| `data` | **Thin reference**: repo-relative `paths` + optional `hashes` map + optional `dataset` ref (below). The contract is data-agnostic. |
| `hyperparams` | Free subtree; **must contain `seed_semantics`** (below). Otherwise project-defined; gate thresholds live here (§6). |
| `primary_metric` | `{name, direction}`; `direction` ∈ `maximize` \| `minimize`. The single ranking axis (**Primary Metric**), declared before results and frozen. |

### Optional fields

| Field | Shape / rule |
|---|---|
| `env` | Project-defined hint (e.g. venv path). The contract mandates no interpreter or venv (§5). |
| `uncertainty_axes` | Top-level map: metric key (exact or simple `*` glob) → **Uncertainty Axis** label (below). |
| `data.dataset` | `<slug>-v<N>` ref to a **Dataset Version** registry record (`datasets/<slug>-v<N>.yaml`). Store/comparability metadata, **not consumed by the contract** (§7). |
| `data.hashes` | Map of repo-relative path → sha256 hex string, pinning the content of the referenced paths (including other runs' artifacts). Same hash form as the registry's components (`store.md`). |

`data` = thin `paths` + optional `hashes` + optional `dataset`. The two optional additions (`uncertainty_axes`, `data.dataset`) are additive; the required field list is unchanged.

### `hyperparams.seed_semantics` — the one required key

- Set `hyperparams.seed_semantics` ∈ `init` \| `subset` \| `split` \| `deterministic`. It lives inside the free `hyperparams` subtree, so the field list is unchanged.
- **Only `init` yields independent training replicates.** `subset` and `split` seeds select data variants; a `deterministic` rerun repeats the same fit. None counts toward [the confirmation threshold](#evidence-floor--uncertainty-axes).
- Treat this as a hard, machine-decidable field, not a soft convention: a config-diff rule alone cannot catch a seed that *selects a subset*. Existence + enum are checked at write time (`store.md`). With no independent replicates a **Comparison** `claim` cannot reach `confirmed`.

### `primary_metric` rules

- Declare both `name` and `direction`; the declaration is frozen, so the ranking axis cannot be chosen after seeing results.
- **No per-metric direction declarations** — only the primary carries `direction`. Every other recorded key is a **Diagnostic Metric**: it explains a result, never ranks it.
- **Direction folding is the entrypoint's job** (it already computes the quantities): a rankable key must be monotone — emit `v_abs_bias`, not the signed zero-referenced `v_bias`. Signed zero-referenced quantities and counts (`samples`, `groups`, `n_support`) are diagnostics.
- The primary may **not** name a diagnostic count or a `gate.*` key (blocking check, `store.md`). Never guess direction from a key suffix.

### `uncertainty_axes` (optional, top-level)

- Declare a map of metric key → free short lowercase **Uncertainty Axis** label. Keys may be **exact or simple `*` globs** (fnmatch); **most-specific match wins**. One `fold.*: fold` line covers dozens of flattened keys.
- Common axes (`item` / `init` / `subset` / `fold`) are **guidance, not a closed enum** — stay domain-neutral.
- Place it **top-level, not inside `hyperparams`**: an axis is metric metadata, not a knob.
- The **Viewer** labels spread/interval diagnostic keys from this declaration; an undeclared spread key gets a conspicuous "axis undeclared" marker, never a suffix guess (`viewer.md`). Verdict prose must still label its axis (§8). Well-formedness only is checked at write time; a declared glob may legitimately match nothing under null→omit (`store.md`).

### Frozen Config format

```yaml
# experiments/<node-id>/config.yaml
hypothesis: "<intervention, expected effect, comparison, and rationale>"
parents: ["<parent-node-id>"]     # [] for a root node
entrypoint: <repo-relative-entrypoint.py>
seed: <integer>
data:
  paths:
    - <repo-relative-input-path>
  hashes:                        # optional content pins (path -> sha256)
    <repo-relative-input-path>: "<sha256>"
  dataset: <dataset-version-id>  # optional
hyperparams:
  seed_semantics: <init | subset | split | deterministic>
  <setting>: <value>
primary_metric:
  name: <metric-key>
  direction: <minimize | maximize>
uncertainty_axes:                # optional
  <metric-key-or-pattern>: <axis-label>
env: <environment-hint>          # optional
```

## 3. Invocation

Fix only this CLI surface:

```
python <entrypoint> --config experiments/<node-id>/config.yaml --out runs/<node-id>
```

- Run with **working directory = repo root**; keep **all paths repo-relative**.
- Use **one isolated subprocess per execution**; the agent captures stdout/stderr.
- The entrypoint **creates the output directory if missing**.
- The out dir is **1:1 with the node id**. A technical problem is fixed in that target's workspace; a new scientific run gets a new node. The current logs and `metrics.json` live directly in `runs/<node-id>/`. `runs/` is wholly gitignored (`store.md`).

### Optional local runner

From the project root, use the equivalent installed `mlstack` subcommands or invoke the
scaffolded helper with a Python that has PyYAML. The base Execution Contract remains unchanged.

| Command after `python scripts/run_workflow.py` | Behavior |
|---|---|
| `doctor --preflight <config.yaml> [--timeout 30]` | Run the standard zero-fit mode of a trusted entrypoint. Uses the same launcher, config and Python environment as `run`, without an initialized store or a Decision. |
| `doctor --verify-data <config.yaml> [--all-data]` | Check the Dataset Version named by `data.dataset` without executing the entrypoint. Report verified and skipped paths. |
| `doctor --smoke <config.yaml> [--timeout 30]` | Smoke-test a trusted, cheap config without Git, a Decision, or an initialized store. Passes a temporary absolute `--out` outside the project; use entrypoints that accept it. The helper cleans the output; it is **not a sandbox** for the entrypoint and does not undo its side effects. The timeout covers the direct subprocess. |
| `run <node-id> [--timeout SECONDS] [--preflight-timeout SECONDS]` | Execute an authorized `running` target in its canonical, ignored `runs/<node-id>/`. Checks Findings, its reserved Run Allowance slot and direct-parent Gates. If a technical error prevents valid metrics, fix the cause and call `run` on the same node. Independent targets under the same Decision may execute in parallel. If the Frozen Config declares `preflight: true`, check setup before fitting. |
| `seal <node-id> [--include-patch]` | Publish verified bytes to `experiments/<id>/receipt.json` and return a `receipt.sha256` reference for the agent to record. Rechecks the declared local artifact hashes. If dirty, review the local patch and pass `--include-patch` to publish it too. Does not edit YAML or commit. |
| `resume [<node-id>] --json` | Inspect the Decision's completed, reserved and available result slots plus run states: `ready_to_run`, `running`, `ready_to_seal`, `ready_to_record`, or `recorded`. `unknown` means conflicting or unreadable evidence. Legacy receipts remain readable. Never runs work or writes records. |

Execution commands default to the project's `.venv` when present, otherwise the helper's
interpreter (`--python` overrides this). If a run produces no valid metrics, the node stays
`running`; `resume` reports `ready_to_run`, and the current logs remain at
`runs/<node-id>/run.log` and `run.err.log`. Fix the cause and run the same node again. The first
valid `metrics.json` seals the scientific outcome and the code snapshot that produced it.
A nonzero exit after that file was written is retained as a post-metrics warning; it does not
undo the result. After `seal`, use `record_patch` and `remove_fields` from its JSON output:
retain Decision, title and analysis in YAML, but remove `status: running` and any `out_dir`.
The sealed outcome derives `done`. A failed Gate is still `done`. Run the validator after
recording; repair any Finding in place without rerunning the experiment or changing allowance.
If the runner stops before recording an outcome, inspect the process and its output. When it is
no longer active, `resume` reports `ready_to_run`; fix the cause and run the same node again.

The project lock protects admission and code snapshot capture. The per-node lock prevents two
processes from running or sealing the same node at once. Independent peers under one Decision
may fit in parallel and need not seal each other's receipts first. Parent dependencies, unreadable
state and unreconciled runs from another Decision still block admission. The runner does not
assign CPU or GPU resources: executors must agree on resource limits and avoid shared writes.

The helper's [scoped snapshot](store.md#code-snapshot-anchor-head-sha--patch) includes
non-ignored untracked execution files but excludes the ledger and earlier patches. **Review it
before sealing or committing it**, especially in a public repo. Do not edit code or Frozen Config
while running.
Sealed receipts are the sole source of execution facts for receipt-backed nodes; no viewer,
validator, or downstream reader needs the ignored directory to retrieve those facts.

### Standard zero-fit preflight

Accept `--preflight` alongside `--config` and `--out` in the **same entrypoint**. Run shared setup
checks (imports, config, input paths and receipt pins, and required device or runtime capability).
In preflight mode, return before fitting or updating models or caches. On success, write
`{"ok": true}` to `<out>/preflight.json` and exit 0. Do not write `metrics.json`. On failure,
exit nonzero and explain the problem on stderr. Exit 0 alone is not a pass; a missing or invalid
marker fails instead of silently treating an old entrypoint as compatible.

Both modes use the same Python, repo-root working directory, environment and repo-relative
`--config`; preflight adds only its mode flag and receives a temporary absolute `--out`, which
the runner cleans up. It is not a sandbox; use trusted entrypoints. An opted-in `run` preflight
defaults to a 30-second timeout for the direct subprocess. If it fails, the runner reports
`preflight_failed` without creating a run workspace or terminal receipt. The authorized node
keeps its one reserved slot. Repair setup and invoke `run` again on the same node; no fit ran. For legacy entrypoints, omit `preflight: true`
and keep using the existing contract or `doctor --smoke` with a cheap config.

### Pinning an earlier execution

Declare `receipt_artifacts: [artifacts/path/to/output]` in the producer's Frozen Config for
large outputs whose checksums belong in its receipt. They remain in `runs/`, not Git. A consumer
can declare `data.receipts: {control: {node: n001-control, sha256: <receipt SHA-256>}}` and call
`read_input_receipt(project_root, ref)` from `scripts/run_receipts.py`. Read `metrics` and
`artifact_sha256` directly from the result. If consuming artifact bytes, check them against that
map. Do not separately pin or copy the same metric values or artifact hashes into YAML. Add the
exact reference before the consumer enters `running`; outcome-relative decision rules still
need to be preregistered before the control executes.

## 4. Output: the out directory

### `metrics.json`

- Write a **flat numeric namespace**: `{"metrics": {name: number}}`, with a **dot-separated hierarchy** (e.g. `<split>.<segment>.<metric>`).
- Write it **only on success**, **atomically** (temp file + rename), so "metrics.json exists and parses" is a trustworthy success signal.
- Validity rules:
  - **Flat numeric keys, dot hierarchy.** Exact-equality alignment across nodes is a comparison rule (§9).
  - **NaN / Inf forbidden — and so is `null`.** Omit non-finite values and sub-minimum-support subgroups; never write them as null. Record the reason in the node's `analysis`, and **emit support counts as diagnostic keys** (`*.n`, `*.groups`) so the Viewer's `—` is explained rather than mysterious.
  - **Never flatten `seed=mean` aggregate rows** into a node's metrics — they are derived quantities, not samples.

Example:

```json
{"metrics": {"eval.error": 0.25, "eval.n": 16, "gate.error_limit": 1}}
```

### Adapter rules

- The **entrypoint adapter** flattens nested panels and long-format CSV into the flat namespace. The contract never reads CSV and never understands panels.
- `<panel>.<segment>.<metric>` is a **recommended template, not a contract rule**; `segment` is domain-chosen (`split`, `source`, `library`). Some projects have no panels at all.
- The entrypoint emits `metrics.json`; the sealed receipt is the durable source for receipt-backed nodes. Only legacy inline records copy metrics into YAML (`store.md`). CSV and plots stay as artifacts.

### `artifacts/` and logs

- `artifacts/` is **optional** and free-form (checkpoints, plots). Git handling belongs to `store.md`.
- The agent captures **stdout → `run.log`**, **stderr → `run.err.log`** (split logs).

## 5. Scientific completion and technical recovery

- A valid `metrics.json` is the completion marker for the registered measurements and Gates. Write it atomically and only after those values are ready. Keep report rendering, exports, plots and replay checks downstream so they cannot erase an available scientific result.
- A valid metrics file yields `done`, even if the process exits nonzero afterward. The receipt records the actual exit code and a `post_metrics_failure` detail. The runner verifies and seals the metrics as the result.
- If the process exits before valid metrics exist, keep the node `running`, fix the cause, and run the same target again. Do not mark the node `failed` or create a `debug` child for a technical problem.
- "Valid" does **not** require the primary key: a run whose `metrics.json` lacks the primary key is still `done`. It is excluded from ranking, shows `—` in the comparison table, and draws an **advisory** (`store.md`).
- `failed` remains readable for historical records. The runner does not create a terminal failed receipt when no scientific result exists. If work is stopped without a valid result, the agent may mark the target `abandoned`.
- Distinguish a negative scientific result from a technical failure: a negative metric or failed Gate is a completed result; a crash or malformed metrics file is repaired within the same authorized target.

## 6. Reproducibility & environment

- **Mandatory:** seed + git commit anchor + full config. Anchor mechanics (HEAD sha + dirty patch, detached-worktree reproduction) belong to `store.md`.
- **Best-effort:** environment snapshot (Python version + `pip freeze` per run) and data hash. The node record references the snapshot via `env_snapshot` (`store.md`).
- **No per-node venv / lockfile** — that is productization burden beyond personal-use scope.
- The environment is **recorded, never mandated**: the contract mandates no interpreter or venv; it records the actual environment. `env` is only a project-defined hint.
- Repo environment: see [`packaging.md`](packaging.md) — a project `.venv`; on Windows invoke `.venv\Scripts\python.exe`. This calibrates feasibility only; the contract stays interpreter-agnostic.

## 7. Reference template

A complete, working entrypoint template — **stdlib + PyYAML only**. Keep the contract surface and adapt the experiment and its setup checks. With `--preflight` it writes a success marker and skips fitting. Otherwise it runs the experiment and atomically writes `metrics.json` on success.

```python
#!/usr/bin/env python
"""Execution Contract reference template (stdlib + PyYAML only).

Invoke from the repo root:
    python src/run_template.py --config experiments/nNNN-slug/config.yaml --out runs/nNNN-slug

Config in -> flat numeric metrics.json out. Replace ONLY the marked experiment
block with your own code; keep the rest of the contract surface unchanged.
"""
import argparse
import json
import math
import os
import sys
import tempfile

import yaml
try:
    from yaml import CSafeLoader as _Loader   # C loader when available
except ImportError:
    from yaml import SafeLoader as _Loader    # both are *safe* loaders


def load_config(path):
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.load(fh, Loader=_Loader)  # safe_load semantics; never the full Loader


# --- Adapter: nested panels -> flat numeric namespace -----------------------
MIN_SUPPORT = 2  # illustrative; choose the floor for the project's estimand


def flatten_metrics(panels):
    """Flatten nested panels / long-format results into the flat namespace.

    Recommended key template: <panel>.<segment>.<metric>; `segment` is
    domain-chosen (split / source / library). Flattening is the entrypoint
    adapter's job — the contract never reads CSV or understands panels.

      * null / non-numeric / NaN / Inf and sub-minimum-support values are
        OMITTED, never written. Record the reason in the node's `analysis`.
      * Support counts are emitted as diagnostics (*.n, *.groups) so the
        Viewer's `—` gap is explained rather than mysterious.
      * `seed=mean` aggregate rows are NEVER flattened — derived, not samples.
    """
    metrics = {}
    for panel, segments in panels.items():
        for segment, row in segments.items():
            if segment == "seed=mean":            # derived aggregate — skip
                continue
            prefix = f"{panel}.{segment}"
            for support_key in ("n", "groups"):   # support-count diagnostics
                if row.get(support_key) is not None:
                    metrics[f"{prefix}.{support_key}"] = row[support_key]
            n = row.get("n")
            for name, value in row.items():
                if name in ("n", "groups"):
                    continue
                if not isinstance(value, (int, float)) or not math.isfinite(value):
                    continue                      # null / non-finite -> omit
                if n is not None and n < MIN_SUPPORT:
                    continue                      # small support -> omit
                metrics[f"{prefix}.{name}"] = value
    return metrics


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--preflight", action="store_true")
    args = ap.parse_args()

    config = load_config(args.config)
    os.makedirs(args.out, exist_ok=True)          # entrypoint creates the out dir
    for path in config.get("data", {}).get("paths", []):
        if not os.path.exists(path):
            raise FileNotFoundError(f"missing input: {path}")
    if args.preflight:
        with open(os.path.join(args.out, "preflight.json"), "w", encoding="utf-8") as fh:
            json.dump({"ok": True}, fh)
        return 0

    # ===================== EXPERIMENT CODE (PLACEHOLDER) =====================
    # Replace this block with the real experiment. Consume `config` (seed, data
    # paths, hyperparams) and produce a nested panel structure:
    #     {panel: {segment: {metric: value, "n": support_count, ...}}}
    seed = config["seed"]                          # real code MUST use the seed
    panels = {
        "holdout": {
            "all": {"error": 0.25, "n": 16},
            "small": {"error": float("nan"), "n": 1},
        },
    }
    # =========================================================================

    metrics = flatten_metrics(panels)

    # --- Gate: threshold frozen in hyperparams; emit a 0/1 diagnostic --------
    # Gate failure does NOT change `done`; never relax a frozen threshold.
    # Direction folding is the entrypoint's job (monotone, rankable).
    budget = config["hyperparams"].get("error_limit")
    primary = config["primary_metric"]
    if budget is not None and primary["name"] in metrics:
        value = metrics[primary["name"]]
        passed = value <= budget if primary["direction"] == "minimize" else value >= budget
        metrics["gate.error_limit"] = 1 if passed else 0

    # --- Atomic, success-only write: temp file + rename ----------------------
    fd, tmp = tempfile.mkstemp(dir=args.out, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"metrics": metrics}, fh, allow_nan=False)
        os.replace(tmp, os.path.join(args.out, "metrics.json"))
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import traceback
        traceback.print_exc()        # diagnostics -> stderr -> run.err.log
        sys.exit(1)                  # no metrics.json: fix the cause and run this target again
```

The synthetic placeholder emits `holdout.all.error`. Set `primary_metric.name` to that key and set `hyperparams.error_limit` to exercise the Gate. `allow_nan=False` makes a stray non-finite value fail before `metrics.json` is written.

## 8. Gates

Keep acceptance **Gates** in the experiment layer with **zero contract change**:

- Put thresholds in the **frozen config's free `hyperparams` subtree**. The entrypoint evaluates them and emits flat numeric **`gate.<name>` = 0/1** keys as **Diagnostic Metrics** — never the primary. Put prose explanation in `analysis`.
- **Gate failure does not change `done`** (runs complete with gates failed).
- **Never relax a frozen threshold afterwards to keep a result.** Config freezing already enforces this discipline; no new mechanism is needed.
- Independent `verify_*.py` re-computation stays an optional artifact under `runs/`.
- Do not hide gates from the store: gate failure is exactly what the human's branch closures rest on.
- **Stage-gate continuation binding lives in [`workflow.md`](workflow.md):** a failed gate mechanically blocks the branch's pre-registered continuation (further seeds, external evaluation) until the human overrides at a **Branch Decision Point**; continuing past it means a **new pre-registered gate, never a relaxed one**.
- **Name the unlock gates explicitly:** the pre-registration states, **per continuation, exactly which gate(s) unlock it**, so a mixed outcome ("shape passed but protection failed") is unambiguous. The mechanical block rule is unchanged — **any** failed gate blocks until human override at a BDP. Protection gates are pre-registered **with a direction**; where the control itself may violate an absolute threshold, state the gate **relative to the control** (recipe below; methodology-side guidance: `protocols/methodology/PROTOCOL.md`).

### Relative gates (control-relative thresholds)

When the control itself may violate an absolute threshold, an absolute gate misreads a real improvement as a failure. Pre-register the gate **relative to the control** instead — still **zero contract change**: everything lives in the free `hyperparams` subtree + the existing `data.hashes` pin.

1. **Freeze the control's readings** in the candidate's config: `hyperparams.control_values` — a flat map of metric key → the exact value read from the control node's record (the readings the gate is pre-registered against).
2. **Pin the control's `metrics.json`** with a `data.hashes` entry (`runs/<control-id>/metrics.json` → sha256), so the frozen values are traceable to the pinned artifact (run-artifact consumption, §11). Reference the pinned file in `data.paths` when the entrypoint reads it.
3. **Runtime drift check, fail-loud:** the entrypoint compares the pinned control readings against `hyperparams.control_values` and **aborts (non-zero exit, no `metrics.json`) on any drift** — a drifted control invalidates the relative gate. Never silently rebase the gate onto new control values; that is a new pre-registration.
4. **Relative gate = candidate reading divided by the frozen control reading, direction stated.** Use a ratio only when the reference makes division meaningful. For a minimize metric, pass when the ratio is at or below the frozen bound. Emit `gate.<name>` = 0/1.

```yaml
# candidate config format — relative gate against frozen control readings
hyperparams:
  seed_semantics: init
  control_values:              # frozen from the control node's record
    <metric-key>: <control-reading>
  <gate-threshold-key>: <ratio-bound>
data:
  paths:
    - runs/<control-node-id>/metrics.json
  hashes:
    runs/<control-node-id>/metrics.json: "<sha256>"
```

`control_values` is frozen config, not a second metrics authority: it records what the gate was pre-registered against, and the `data.hashes` pin + fail-loud drift check keep it honest. The validator does not check gate semantics (prose + entrypoint-side, §9).

Relative **protection** gates additionally require the preregistration to state the intervention's known trade-off direction and why that dimension must not move; for dimensions the intervention is expected to move, prefer a degeneracy floor plus a reported protection surface (methodology guidance — the mechanical gate-binding rule is unchanged).

## 9. Writing norms (human-enforced at the Branch Decision Point)

These are **writing norms, not schema fields**. Write-time validation (`store.md`) checks the structured block only; **prose quality is enforced by the human at the Branch Decision Point** — earlier and cheaper than a validator. This covers axis-label truthfulness and the hypothesis/derivation norms below.

### Node `analysis`

Write the node's `analysis` as:
1. **Conclusion against its Hypothesis** — `supported` / `refuted` / `uncertain`.
2. **Anomalies and suspicions** — omitted keys, failed folds, leakage.
3. **Next step.**

There is exactly one `analysis` field (no separate notes); it stays mutable after execution (`store.md`).

### Comparison `verdict`

Write a **Comparison** `verdict` as:
1. **Restated `question`.**
2. **Aligned primary readings with sample size and spread.**
3. **Comparability statement** (§10).
4. **Recommended action.**

### Hypothesis & derivation (config-authoring norms)

- A child's `hypothesis` must state the **expected effect and its direction**.
- Its `derivation` (mandatory when `parents` is non-empty, `store.md`) must say **which parent reading it builds on**.
- Both are **prose; no structured `evidence` field** — copying values into the frozen config would create a second authority and validate transcription, not reasoning. The human can reject an unsupported hypothesis before compute is spent.

### Preregistration and attribution

Freeze the experiment design in the existing Frozen Config: use `hypothesis` and
`derivation` for the design and its rationale, and `hyperparams` for execution settings.
For follow-ups, the prose can cite an unchanged design by node ID; the execution config
is still self-contained. Follow [Propose](workflow.md#2-propose-proposer) to freeze the design
and [Analyze](workflow.md#6-analyze-analyst) to bound the verdict. No new schema fields.

### Evidence floor & Uncertainty Axes

- The mandatory floor is **every sample value listed + mean + range(min–max)**.
- **Training reproducibility.** `claim: confirmed` means the effect clears the range across independent randomized training initializations; it is not a general statistical confirmation label. The validator checks successful, distinct sample nodes with finite Primary Metric values and counts **at least two independent `init` replicates**, once per seed per family. The analyst and human judge whether the improvement delta exceeds the replicate range.
- **Population inference.** A labelled sampling interval can support a claim about how a fixed model performs on the target population, within the limits of the evaluation design. This applies to deterministic models too. Report it in the verdict with its target unit and boundaries. A Comparison supported only by deterministic fits and sampling evidence stays `unconfirmed`; a sampling interval does not substitute for training replicates. **No p-values.**
- `std` and CIs are **permitted as optional, labelled diagnostics** (`*.sd`, `*.ci95_low/high`); they are not the floor statistic. The range test is a **floor, not a ceiling** — a labelled CI may be presented alongside it and the human judges.
- A verdict citing an interval **must label its Uncertainty Axis** (test-item sampling / training initialization / subset selection) and **must not pass a sampling CI off as seed variance**. An interval speaks only for its own axis.
- The asymmetric-sample "beats range" display guard (n=1 vacuous range) is **Viewer-only derived rendering** — see [`viewer.md`](viewer.md); the recorded `claim` remains the authority.

### Comparison structure: `sample` + `claim` only

- A Comparison carries a minimal structured block: **`sample`** (the node-id list actually counted per compared node) and **`claim`** (`confirmed` / `unconfirmed`), alongside the prose verdict.
- **Store no arithmetic.** Mean, range, delta, and primary values are **derived by the Viewer** from the sample's node records (`viewer.md`); a stored number is a second authority that can drift.
- **Sample membership is a judgement, not a derived quantity** — the agent may exclude a divergent seed, and that exclusion must leave a trace (hence `sample` is recorded). `sample` ids must exist and belong to the compared set; `claim: confirmed` requires ≥2 independent replicates (blocking checks, `store.md`).
- Graded evidence per decision action (`extend` may rest on `unconfirmed`; `prune`/`merge` require `confirmed` or a recorded override) is enforced in the loop (`workflow.md`). When the bar is not met, the verdict must say explicitly that the decision rests on **human judgement rather than data**.

## 10. Comparability & Data Identity

- **Align only exactly-equal keys.** A node missing a key shows **`—`** — never silently dropped, never substituted from another split/panel. Omitted keys (null→omit) are explained by support-count diagnostics (`*.n`, `*.groups`).
- **Flag a Data Identity mismatch** in the table header and address it in the verdict. **Never hard-refuse**: cross-library comparison can itself be the research question. Make incomparability **conspicuous, not forbidden**.
- **Differing primary declarations:** two nodes whose primaries are different keys may be compared, but the verdict **must not issue a single-axis "X is better"** — present them side by side and say so. Never force a common primary at comparison time (that overwrites a frozen declaration).
- **Identity mechanism:** the **Comparable Set**'s "same data identity" means **same Dataset Version id string** (`<slug>-v<N>`), derived by **string equality** — no hash recomputation at read time. Registry layout and schema live in [`store.md`](store.md).
- **Missing primary key:** the node stays `done`, is excluded from ranking, shows `—`, and raises an advisory (§5).
- **Comparable Set** = nodes sharing the **same Primary Metric key + same Data Identity + `done`**. Ranking and "current best" exist only inside one; a node outside it is not worse, it is **unranked**. "Current best" is derived, never stored, and is presented at every Branch Decision Point with its Comparable Set definition (`workflow.md`). A gate-breached node can legitimately be current best (derived gate marker, `viewer.md`).

## 11. Data-ref semantics & pinning

This protocol sits **above** the thin `data` field, never inside it; the contract stays data-agnostic.

- **`data.dataset` (optional):** a `<slug>-v<N>` ref to a **Dataset Version** registry record. `paths` remain the thin references the entrypoint reads; `dataset` is store/comparability metadata, **not consumed by the contract**.
- **Absence is not a violation:** a node without `dataset` has no declared **Data Identity** → excluded from the Comparable Set / ranking, shown with a conspicuous **"identity undeclared"** marker (`viewer.md`). This is an **advisory**, never a write refusal. Identity lives in the Frozen Config; the node record does not copy it (derivable, single authority).
- **Data Identity** is the machine-comparable bundle of corpus/feature content hashes + rating-file hashes + split/holdout assignments + the evaluation-protocol declaration (panel/mask structure), named by a Dataset Version id. **File identity alone is insufficient**: same files + different split = incomparable (random-row vs family-isolated splits yield fake gains). Protocol difficulty is not identity-by-hashes.
- **Run-artifact consumption:** a node consuming another run's artifacts pins them via its config `data` path + a `data.hashes` entry. The hash lives in a committed record and so **survives the `runs/` gitignore boundary**; there is **no artifact copying into the store**. Reproducing a consuming node requires the artifact to still exist locally (personal single-machine, best-effort).
- **Mutation / staleness:** old nodes are never rewritten; they keep their original identity. Corrected ratings or a re-audited identity create a **new registry version that `supersedes` the old** — never a rewrite. Staleness is **derived, never stored**; a re-run on corrected data is a new node. Registry mechanics live in [`store.md`](store.md). Principle: **mark, don't rewrite; staleness derived, not stored.**
- Before fitting, `run` checks the referenced Dataset Version's ratings, split, holdout, and roster pins. `run --all-data` checks every component, including corpus and features. On missing or changed bytes, the run stops before starting the fit or writing its result receipt. `doctor --verify-data` offers the same check for manual execution. This is a point-in-time check, not an immutable data snapshot; keep inputs unchanged while a run is live. Store validation and Viewer refresh never re-hash data components.
- Use `run --all-data` for decision-critical runs if corpus or features may have been regenerated or overwritten. A matching Dataset Version ID alone does not verify those local bytes.

## 12. Holdout / support norms (entrypoint-side `require()`)

- Enforce support/roster identity **entrypoint-side via structural `require()` checks** — train/test family overlap, roster equality, cross-model ratings-support identity — and **emit the support/overlap diagnostics**.
- Stay **domain-neutral**: a project's calibration guards are examples, not rules imposed by the workflow.
- **Support/roster is not stored as identity** — it is derivable from identity + code; storing it would create a second authority. Because identity includes holdout assignments, a violation is conspicuous at comparison time (§10).
- The validator stays **zero-domain-knowledge**; the entrypoint-side `require()` is the primary, stronger mechanism (it checks runtime support, not just declared files). See `store.md` for the declined declared-overlap check.
