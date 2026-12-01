---
name: experiment-tree-workflow
description: Drive the Experiment Tree ML research workflow — an experiment lineage DAG recorded in repo files, steered by the human at Branch Decision Points. Use when proposing, running, recording, comparing, or reviewing experiments, or when resuming a research session.
---

The **Experiment Tree** is an experiment lineage DAG in repo files; the human steers direction at **Branch Decision Points**. This skill is a thin entry point:

1. **Project has `protocols/workflow.md`?** Read it and follow it. That is the whole workflow — pull store, contract, viewer, and packaging detail from the sibling `protocols/` docs as referenced; the vocabulary authority is `GLOSSARY.md`.
2. **Not initialized yet?** Initialize first: run `uvx --from git+https://github.com/Epulruse/mlstack mlstack init` from the repo root (or invoke the `mlstack-init` skill), then follow step 1.

The `protocols/` and `scripts/` directories bundled next to this SKILL.md are the canonical reference and the init source — the bundle is self-contained.

**Substrate rule:** this plugin is optional sugar. The workflow is always drivable by the plain instruction "read `protocols/workflow.md` and follow it" — no skill machinery or harness-specific feature on the critical path.
