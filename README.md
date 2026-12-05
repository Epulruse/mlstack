# mlstack

[中文](README.zh.md) / English

A personal ML research workflow, packaged as a harness-native plugin with one-command init. An agent explores an experiment space recorded as an **Experiment Tree** — a lineage DAG of experiment nodes — while the human steers direction at **Branch Decision Points**. The workflow itself is a harness-neutral **Protocol Substrate**: plain protocol documents and file conventions, drivable by any agent harness through the single instruction *"read `protocols/workflow.md` and follow it"*. The plugin is optional discoverability sugar, never a prerequisite.

- Domain terms: [GLOSSARY.md](GLOSSARY.md).
- Operating protocol: [protocols/workflow.md](protocols/workflow.md) (entry doc) and its siblings under [`protocols/`](protocols/).
- Design rationale: the [`protocols/`](protocols/) docs are the operational authority; planning provenance is internal (not shipped).
- Packaging & init rules: [protocols/packaging.md](protocols/packaging.md).

Designed for one researcher on one machine, with multiple agents if needed. mlstack does not host run artifacts or coordinate a team across machines.

This repo ships the CLI, canonical templates, and an empty example project layout. To browse a populated, synthetic tree, run `.venv\Scripts\python.exe scripts\viewer.py --root tests/fixtures/viewer`. The fixture illustrates Viewer behavior, including validation findings; it is not a template for new records.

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
- The plugin ships four skills: `experiment-tree-workflow` (workflow bundle), `workflow-orientation` (plain-language onboarding), `mlstack-init` (in-agent initializer), and `multi-model-consult` (gated multi-model advisory consult). Installing the plugin is **never required** — see the substrate guarantee below.

**`multi-model-consult`** queries several models in parallel for diverse perspectives — experiment-result interpretation, experiment-code audit, or next-experiment suggestions. It is **strictly gated**: it runs only on an explicit request, or when the workflow is observably stuck (debug cap reached, repeated hypothesis failures with no viable continuation, or allowance exhausted with no viable continuation). Never always-on, never routine per node; its read-only delegates produce **advisory** input only — the human still decides at the Branch Decision Point. It ships with the **plugin install**, not with `mlstack init`, and the workflow is fully drivable without it. On first use it initializes a persisted, editable roster config — **`.mlstack/consult.json`** (committed, no secrets): the agent detects available harness CLIs, asks which harnesses and which models to consult (one harness may run several models in parallel), validates availability, and writes the config; reconfiguring later is a conversational edit of that JSON. Models are selected **per invocation only** — the consult never modifies a called harness's own configuration, and a missing or silently substituted model fails loud rather than being replaced.

## Daily use

- **Drive the workflow:** read [`protocols/workflow.md`](protocols/workflow.md) and follow it. The loop includes how to choose a gap, preregister a comparison, and interpret results. Consult the linked references as the steps call for them; keep project-specific facts in `PROJECT.md`.
- **Execute and recover:** `mlstack doctor --preflight <config.yaml>` checks setup without fitting; an opted-in `mlstack run <node-id>` uses the same launcher and checks before training. `mlstack seal <node-id>` publishes a durable receipt, and `mlstack resume --json` reports what to link. These also work as `python scripts/run_workflow.py …`. See the [runner and smoke mode](protocols/contract.md#optional-local-runner).
- **Viewer** (read-only TUI lens onto the Experiment Tree), from the repo root:

  ```
  .venv\Scripts\python.exe scripts\viewer.py
  ```

  POSIX: `.venv/bin/python scripts/viewer.py`. Lineage, List, Detail, Compare, and Findings share one terminal window (`1`–`5`). Drag to pan the graph, use the arrows to move by position, or press `/` to find a node and `?` for shortcuts. Override the system language with `--lang {en,zh}`. Branch decisions stay in the agent conversation.
- **Validator:** `python scripts/validate.py` with the repo env active — run after every store write. Exit 0 = no blocking Findings; exit 1 = blocking (repair before continuing).

## Repo layout

```
mlstack/
├── src/mlstack/              # Python CLI (init, build) — hand-written
│   └── templates/            # CANONICAL source: protocols/, scripts/, seed/, skills/
├── skills/                   # GENERATED plugin bundles: experiment-tree-workflow/, workflow-orientation/, mlstack-init/, multi-model-consult/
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
- **Pre-push check:** run `git config --local core.hooksPath .githooks` once in this clone (merge with any existing hooks first). Pushes to `main` and `v<version>` tags require a matching tracked checkout and up-to-date generated files; release tags must match `pyproject.toml`. This local check does not replace tests or CI.
- **Dependency envelope: stdlib + PyYAML + Textual — nothing else.** The validator uses stdlib + PyYAML only; Textual is for the Viewer.
- **Do not pip-install into the system Python** — it is uv-managed and PEP-668 externally managed. All installs go through `uv` into `.venv`.
