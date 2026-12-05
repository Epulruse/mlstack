---
name: mlstack-init
description: User-invoked setup — initialize the mlstack Experiment Tree workflow in this repo (adopt an existing project or start a new one). Use when the user asks to set up mlstack or the experiment-tree workflow, or runs /mlstack-init, in a repo that does not have it yet.
---

# mlstack init

Set up the **Experiment Tree** workflow substrate in the current repo: `AGENTS.md`, `protocols/`, `GLOSSARY.md`, helper `scripts/`, the experiment store layout, and thin skill copies. Run once per repo. This is a prompt-driven setup: explore, recommend, confirm, then write.

## 1. Explore

Detect, without writing anything:

- `AGENTS.md` / `CLAUDE.md` — existing agent instructions (adopt, never clobber).
- `protocols/workflow.md` — workflow already present? Then there is nothing to initialize; report and stop.
- `experiments/`, `decisions/`, `comparisons/`, `datasets/` — an existing store (adopt in place).
- `.venv`, `pyproject.toml` / dependency files — repo environment state.
- `git rev-parse HEAD` — the workflow needs at least one commit before the first execution (code-snapshot anchor).

## 2. Recommend, then confirm

Present what you found and a recommended plan (adopt existing files vs create missing ones), recommendation first. **Confirm with the user before writing anything.**

## 3. Initialize

Run from the repo root:

```
uvx --from git+https://github.com/Epulruse/mlstack mlstack init
```

- **Public repo:** the git fetch needs no credentials.
- **Local-checkout fallback:** `uvx --from <local mlstack path> mlstack init`.
- **Last resort (no uv / no network):** copy manually from the bundled `experiment-tree-workflow` skill — its `protocols/` and `scripts/` are the canonical, self-contained init source.

`mlstack init` is **idempotent**: it writes only missing files and never touches existing user code or records.

## 4. Verify

With the repo env active (uv-managed `.venv`; see `protocols/packaging.md` for recreation):

```
python scripts/validate.py
```

(Windows cmd: `.venv\Scripts\python.exe scripts\validate.py`.) Exit 0 = clean or advisory-only; repair blocking findings before proceeding.

## 5. Report

- List files **written** vs **skipped (already present)**.
- After initialization succeeds, briefly ask (in the user's language) whether they want a plain-language walkthrough of how the workflow works before starting their first experiment. If they agree, invoke `workflow-orientation`; do not dump the explanation without asking.
- Offer the optional per-harness plugin installs — the scaffolded repo works without any of them; the plugin is discoverability sugar, and the plain instruction "read `protocols/workflow.md` and follow it" always drives the workflow:
  - Claude Code: `claude plugin marketplace add Epulruse/mlstack` then `claude plugin install mlstack@mlstack`
  - Codex: `codex plugin marketplace add Epulruse/mlstack`, then install/enable `mlstack` in `/plugins`
  - Qwen Code: `qwen extensions install Epulruse/mlstack:mlstack`
  - Gemini CLI: `gemini extensions install https://github.com/Epulruse/mlstack`
  - Antigravity: `agy plugin install https://github.com/Epulruse/mlstack`
  - Grok Build: `grok plugin marketplace add Epulruse/mlstack` then `grok plugin install mlstack@mlstack --trust`

  (Public repo: no git credentials needed.)

**Keep all state project-local.** Never write to the user home directory; everything the workflow needs lives in repo files.
