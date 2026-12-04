# mlstack

[中文](README.zh.md) / English

A personal ML research workflow, packaged as a harness-native plugin with one-command init. An agent explores an experiment space recorded as an **Experiment Tree** — a lineage DAG of experiment nodes — while the human steers direction at **Branch Decision Points**. The workflow itself is a harness-neutral **Protocol Substrate**: plain protocol documents and file conventions, drivable by any agent harness through the single instruction *"read `protocols/workflow.md` and follow it"*. The plugin is optional discoverability sugar, never a prerequisite.

- Vocabulary authority: [GLOSSARY.md](GLOSSARY.md) — use its terms exactly.
- Operating protocol: [protocols/workflow.md](protocols/workflow.md) (entry doc) and its siblings under [`protocols/`](protocols/).
- Design rationale: the [`protocols/`](protocols/) docs are the operational authority; planning provenance is internal (not shipped).
- Packaging & init rules: [protocols/packaging.md](protocols/packaging.md).

This repo is both the **mlstack tool** (CLI + canonical templates) and its own **dogfood instance** (the root `protocols/`, `scripts/`, and store are generated from the templates and driven by the same workflow).

## Quickstart — initialize a project

One command, straight from the git repo (requires [uv](https://docs.astral.sh/uv/); no PyPI, no install):

```
uvx --from git+https://github.com/Epulruse/mlstack mlstack init
```

- **The repo is public.** No git credentials are needed. Local-checkout alternative: `uvx --from <path-to-mlstack> mlstack init`.
- **Idempotent adopt-or-create**: an existing mlstack project is adopted, a fresh directory is scaffolded new. Init never touches existing user code.
- Creates an optional uv `.venv` with PyYAML (`--no-venv` to skip, `--with-viewer` to include Textual), runs the validator, and prints the per-harness install commands. Existing environments are not modified.
- **Git is opt-in (`--git-init`)**: on a non-git target, init without the flag warns and prints the exact commands; with the flag it runs `git init -b main`, writes kind-aware ignores, and makes an initial commit honoring them — **never pushes**. `data/` is split by kind: identity files (ratings, splits, rosters) are committed, large corpora are ignored and hash-pinned. Adding ignores does not unstage already-indexed files — rebuild with `git rm -r --cached .` and re-commit.
- Full form: `mlstack init [TARGET] [--force] [--no-venv | --with-viewer] [--git-init] [--repo OWNER/REPO]` (`TARGET` defaults to the current directory).

**In-agent alternative:** install the plugin (below), then run `/mlstack-init` — it explores the repo, confirms the plan with you, runs init, verifies, and reports.

## Install the plugin (per harness)

The repo is its own marketplace (`.claude-plugin/marketplace.json`, marketplace `mlstack`, plugin source `./`). The repo is **public** — git-based installs need no credentials.

| Harness | Install |
|---|---|
| Claude Code | `claude plugin marketplace add Epulruse/mlstack` then `claude plugin install mlstack@mlstack` |
| Codex CLI | `codex plugin marketplace add Epulruse/mlstack` then install/enable in the `/plugins` TUI |
| Qwen Code | `qwen extensions install Epulruse/mlstack:mlstack` |
| Gemini CLI | `gemini extensions install https://github.com/Epulruse/mlstack` |
| Antigravity CLI (`agy`) | `agy plugin install https://github.com/Epulruse/mlstack` |
| Grok Build (Cursor) | `grok plugin install Epulruse/mlstack --trust` |
| Broad fallback (editable skill copies) | `npx skills add Epulruse/mlstack` |

Notes:

- **Pick one route per harness.** Plugin install and `npx skills add` are exclusive — installing both leaves you with every skill twice.
- Codex has no non-interactive `plugin install` subcommand; use the `/plugins` browser. Grok requires `--trust` (without it the install warns and stops).
- `npx skills` needs Node ≥ 22.20 and repo access; it copies editable skill files (update manually with `npx skills update`).
- The plugin ships four skills: `experiment-tree-workflow` (self-contained workflow bundle), `mlstack-init` (in-agent initializer), `multi-model-consult` (gated multi-model advisory consult), and `experiment-methodology` (governing experiment methodology). Installing the plugin is **never required** — see the substrate guarantee below.

**`multi-model-consult`** queries several models in parallel for diverse perspectives — experiment-result interpretation, experiment-code audit, or next-experiment suggestions. It is **strictly gated**: it runs only on an explicit request, or when the workflow is observably stuck (debug cap reached, repeated hypothesis failures with no viable continuation, or allowance exhausted with no viable continuation). Never always-on, never routine per node; its read-only delegates produce **advisory** input only — the human still decides at the Branch Decision Point. It ships with the **plugin install**, not with `mlstack init`, and the workflow is fully drivable without it. On first use it initializes a persisted, editable roster config — **`.mlstack/consult.json`** (committed, no secrets): the agent detects available harness CLIs, asks which harnesses and which models to consult (one harness may run several models in parallel), validates availability, and writes the config; reconfiguring later is a conversational edit of that JSON. Models are selected **per invocation only** — the consult never modifies a called harness's own configuration, and a missing or silently substituted model fails loud rather than being replaced.

**`experiment-methodology`** is the governing methodology for every experiment cycle — not gated: gap-finding and dimension/protection-surface declaration, comparison forms against nulls, isolation controls and isolation levels, preregistration frozen before running, execution hygiene, attribution, and conclusion write-back. Its general references live project-local in **`protocols/methodology/`** after `mlstack init` (`SKILL.md`, `PRIORS.md`, `NULLS.md`, `PROTOCOL.md`) — searchable and drivable offline; the plugin bundle remains the distribution source. Project facts (effect-size history, dimensions and protection surfaces, unit hierarchy, deployment thresholds, tested priors) live in a root **`PROJECT.md`** scaffolded by `mlstack init` and read at orient. It adds **zero schema changes** — the preregistration lives in hypothesis/derivation prose, free hyperparams, and frozen gates — and the workflow remains fully drivable without the plugin install: after init the methodology references are plain project files.

## Daily use

- **Drive the workflow:** read [`protocols/workflow.md`](protocols/workflow.md) and follow it. The loop, Roles, Branch Decision Points, and Run Allowances are all there; pull store/contract/viewer/packaging detail from the sibling docs as referenced.
- **Execute and recover:** `mlstack doctor --smoke <config.yaml>` tests a trusted contract outside the tree. `mlstack run <node-id>` captures an approved execution; `mlstack seal <node-id>` publishes its durable receipt next to the node. `mlstack resume --json` reports what to link without retrying or editing YAML. These also work as `python scripts/run_workflow.py …`. See the [optional runner](protocols/contract.md#optional-local-runner).
- **Viewer** (read-only TUI lens onto the Experiment Tree), from the repo root:

  ```
  .venv\Scripts\python.exe scripts\viewer.py
  ```

  POSIX: `.venv/bin/python scripts/viewer.py`. Language defaults to auto (system locale `zh*` → Chinese, else English); override with `--lang {en,zh}`. Press `g` to open the draggable browser graph, `/` to find a node, and `v` to inspect Findings. Branch decisions happen in the agent conversation, never in the Viewer.
- **Validator:** `python scripts/validate.py` with the repo env active — run after every store write. Exit 0 = no blocking Findings; exit 1 = blocking (repair before continuing).

## Repo layout

```
mlstack/
├── src/mlstack/              # Python CLI (init, build) — hand-written
│   └── templates/            # CANONICAL source: protocols/, scripts/, seed/, skills/
├── skills/                   # GENERATED plugin bundles: experiment-tree-workflow/, mlstack-init/, multi-model-consult/, experiment-methodology/
├── plugin.json               # GENERATED — Agent Plugins v1 (Codex / Grok / Qwen native)
├── .claude-plugin/           # GENERATED — plugin.json + marketplace.json (Claude native; Codex/Grok compat; Qwen convert; agy import)
├── gemini-extension.json     # GENERATED — Gemini CLI extension
├── .antigravity-plugin/      # GENERATED — plugin.json (agy native)
├── AGENTS.md CLAUDE.md GLOSSARY.md   # GENERATED root dogfood instance
├── protocols/ scripts/       # GENERATED dogfood substrate
├── experiments/ comparisons/ decisions/ …   # dogfood store (skeleton generated; records agent-written)
└── tests/                    # hand-written stdlib-unittest suite
```

- **Edit canonical templates only** (`src/mlstack/templates/`). `mlstack build` regenerates every generated artifact — plugin bundles, manifests, and the root dogfood instance — with versions synced from `pyproject.toml`.
- **`mlstack build --check` is the drift gate**: it fails if committed generated output differs from what the templates produce. Run it before committing template edits (and in CI). Never hand-edit generated files.

## Substrate guarantee

The plugin is optional. A fresh clone with **nothing installed** still drives the full workflow: `AGENTS.md` → *"read `protocols/workflow.md` and follow it"*. No skill machinery, no auto-triggering, no harness-specific feature on the critical path; all state lives in repo files. Anything a harness must install before the workflow works is not substrate. Details and decided rules: [protocols/packaging.md](protocols/packaging.md).

## Development

From the repo root (Windows cmd; POSIX uses `.venv/bin/python`):

```
uv venv .venv --python 3.14.3
uv pip install --python .venv\Scripts\python.exe -e ".[viewer]"
```

- **Tests** (stdlib unittest): `.venv\Scripts\python.exe -m unittest discover -s tests -v`
- **Rebuild** bundles + manifests + dogfood instance: `.venv\Scripts\mlstack.exe build` (or `mlstack build` with the env active)
- **Drift gate:** `.venv\Scripts\mlstack.exe build --check`
- **Dependency envelope: stdlib + PyYAML + Textual — nothing else.** The validator uses stdlib + PyYAML only; Textual is for the Viewer.
- **Do not pip-install into the system Python** — it is uv-managed and PEP-668 externally managed. All installs go through `uv` into `.venv`.
