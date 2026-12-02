---
name: multi-model-consult
description: Gated multi-model advisory consultation for the Experiment Tree workflow. Invoke ONLY when (a) the user explicitly asks for multi-model perspectives/consultation, or (b) an observable stuck criterion holds - debug cap reached (4th consecutive debug node / forced BDP), >=2 consecutive hypothesis failures on a branch with no viable continuation, or Run Allowance exhausted with no viable continuation. Never always-on, never routine per node. Parallel read-only delegates, one per provider, via harness-native cross-model subagents (primary) or the bundled scripts/consult.py CLI fallback; the driving agent synthesizes. Advisory only - BDP and human Decision authority unchanged.
---

# Multi-model consult (gated, advisory)

One parallel round of **read-only** perspectives from several providers' models on an
experiment question; the **driving agent** integrates them. Plugin-level optional sugar —
ships with the plugin install, **never** init-scaffolded; the workflow runs identically
without it (substrate guarantee). Vocabulary authority: the project's `GLOSSARY.md`; loop
rules: the project's `protocols/workflow.md` (failure kinds / debug cap, BDP checklist).

## 1. Gate — check before anything else

Invoke **ONLY** when one of these holds:

- **(a) Explicit human request** for multi-model perspectives / consultation.
- **(b) Observable stuck criterion** in the experiment loop (cite the evidence):
  - **Debug cap reached** — a failure lineage is at ≤3 consecutive debug nodes and a 4th
    would force a BDP (`workflow.md`, "Failure kinds & the debug cap").
  - **≥2 consecutive hypothesis failures** on a branch with **no viable continuation**.
  - **Run Allowance exhausted** with **no viable continuation**.

**Never** default/always-on, **never** routine per node, never to rubber-stamp a healthy
loop. If you cannot point to the evidence for a criterion, it does not hold — continue the
loop or ask the human. State which gate fired (and its evidence) before launching delegates.

## 2. Roster discipline

- **One delegate per provider.** Default: each provider's **latest flagship**, resolved at
  call time. **Never hardcode model IDs** — not here, not in briefs, not in scripts.
- **User-named members override** the default roster. Personal roster preferences live in
  `AGENTS.md`/`CLAUDE.md`, not in this skill.
- A missing or unreachable member → **fail loud**: report the blocker to the human.
  **Never silently substitute** another model or provider.

## 3. Transport routes

**Primary — prompt-only, harness-native cross-model delegation.** If the harness can run
other providers' models as subagents, launch one **read-only** delegate per roster member
**in parallel** through that machinery (Qwen Code: Agent tool with `codex` / `claude-code`
subagent types; Claude Code: model-specific subagents where configured; elsewhere: the
harness's subagent tools). Give every delegate the same brief (§4) plus the read-only
instruction. Do not edit the checkout while delegates review it. Verify each result against
the evidence as it arrives instead of idling.

**Fallback — bundled stdlib helper** (harnesses without cross-model subagents). Invoke
`scripts/consult.py` next to this SKILL.md **by absolute path**:

```
python <this-skill-dir>/scripts/consult.py --brief <brief-file> [--models auto|claude,codex,gemini,qwen] [--timeout 300] [--cwd <repo-root>]
```

- Runs the detected model CLIs as parallel subprocesses with per-model timeouts:
  `claude -p` (read-only toolset), `codex exec` (read-only sandbox), `gemini -p` / `qwen`
  (plan approval mode). Auth rides on each CLI's existing sign-in — **no API keys**.
- **Writes nothing.** Prints a markdown report: per-member `ok|timeout|error|unavailable`
  status + response, ending in a `## Synthesis (driving agent fills)` placeholder.
  Exit 0 only if **every** requested member answered; non-zero otherwise.
- Write the brief to a scratch file **outside the store** (e.g. the OS temp dir), pass its
  path, delete it afterwards. The consult itself persists no state.

If neither route can reach a roster member: report the blocker; do not substitute.

## 4. Briefs — three use cases

Every delegate gets the **same brief**, prefixed: *"Analysis only, read-only: do not
edit/create/delete files or run state-changing commands. Read the referenced repo-relative
paths. Answer in markdown: findings, confidence, and what evidence would change your mind."*
(`consult.py` adds this preamble automatically.) Fill the placeholders; paths are
repo-relative to the project store.

### A. Experiment-result interpretation

- Node record `experiments/<nNNN-slug>/node.yaml` (metrics copied in) + Frozen Config
  `experiments/<nNNN-slug>/config.yaml` (hypothesis, parents, gate).
- Comparison `comparisons/<cNNN-slug>.yaml` — the sample and the `claim`s under test.
- Ask: does the evidence support the claim? Alternative explanations? Metric/seed/variance
  caveats? Which follow-up would discriminate between readings?

### B. Experiment-code audit

- Frozen Config `experiments/<nNNN-slug>/config.yaml` + `patch.diff` (only when the tree
  was dirty) + the entrypoint source paths named in the config.
- Ask: does the code actually test the hypothesis? Data leakage / evaluation bugs, metric
  computation errors, config–code mismatches, reproducibility gaps? Tag findings
  blocker / should / nit.

### C. Next-experiment suggestions

- Current best node + its **Comparable Set** definition; gate outcomes (`gate.*`
  diagnostics); pruned branches and their `prune` Decisions (`decisions/`); remaining
  allowance, if any.
- Ask: 2–4 concrete next proposals (hypothesis + minimal config delta + pre-registered
  gate), ranked; which pruned directions deserve a revisit and why; what **not** to run.

## 5. Synthesis — driving agent, not a model

- **Default ONE round.** No converge-until-agreement loop; a second round only on explicit
  human request.
- Verify each delegate's claims against the store/code before adopting; discard unsupported
  ones. **Timeout, error, or no reply is not approval** — report failures as failures,
  never as consensus.
- Present: the perspectives, **agreements/disagreements**, and **recommended actions**.
- **Advisory only.** Perspectives feed the BDP checklist item "Consult perspectives"; the
  human still picks action + targets and grants allowance. **Decision authority unchanged.**
- **Zero persistence, no new record kinds.** Adopted conclusions are cited into node
  `analysis` / Decision `evidence` prose as usual, with attribution (e.g. "per multi-model
  consult, <provider> perspective").
