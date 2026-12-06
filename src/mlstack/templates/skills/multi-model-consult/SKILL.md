---
name: multi-model-consult
description: Gated multi-model advisory consultation for the Experiment Tree workflow. Invoke ONLY when (a) the user explicitly asks for multi-model perspectives/consultation, or (b) an observable stuck criterion holds - debug cap reached (4th consecutive debug node / forced BDP), >=2 consecutive hypothesis failures on a branch with no viable continuation, or Run Allowance exhausted with no viable continuation. Never always-on, never routine per node. Delegate read-only work in parallel through the active control plane's native agent delegation where available; scripts/consult.py is the fallback when no native route exists. The driving agent synthesizes. Advisory only - BDP and human Decision authority unchanged.
---

# Multi-model consult (gated, advisory)

One parallel round of **read-only** perspectives from several models on an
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

## 2. Choose the delegation route

Use the user's active **control plane** if it supports native agent-to-agent delegation
(for example, Herdr). Follow its local instructions to discover agents and verify their
identities, availability, and access to the project. Use the agents or models the user
named; if unspecified, show the available choices and ask whom to consult. Use the plane's
native delegation to send the same read-only brief (§4) in parallel. This route needs
neither `.mlstack/consult.json` nor a headless CLI.

Without a delegating control plane, use harness-native subagents if the harness can honor
the user's requested model for each delegate. Use `scripts/consult.py` (§3) only when
neither native route is available. If the user is using a delegating control plane but
this session cannot access it, report that blocker rather than taking the CLI route.
Do the same for an unavailable or unverifiable delegate; do not substitute a model.

Keep the reviewed checkout unchanged while delegates work. Select models through native
routing or per-invocation flags; never edit a called harness's own configuration.

## 3. CLI fallback — roster and invocation

The roster lives in the project's **`.mlstack/consult.json`** — committed, editable,
**no secrets** (auth rides on each CLI's existing sign-in):

```json
{
  "version": 1,
  "roster": [
    {"harness": "claude", "models": ["sonnet", "opus"]},
    {"harness": "codex", "models": ["<full-model-id>"]}
  ],
  "timeout_seconds": 300
}
```

- Legal combos: **ONE harness with MULTIPLE models** (e.g. claude sonnet+opus → two
  parallel delegates) and/or **multiple harnesses**. One delegate per (harness, model) pair.
- **Never hardcode model IDs** — not here, not in briefs, not in scripts. The user names
  every model; the config persists their choices.
- A missing or unreachable member → **fail loud**: report the blocker to the human.
  **Never silently substitute** another model or provider.

### First-use init (conversational, agent-driven)

If `.mlstack/consult.json` is absent, `consult.py` exits 2 with
"first-use init required (see SKILL.md)". Then:

1. **Detect** available harness CLIs: `consult.py --list-adapters` (detection only, no queries).
2. **Ask the user** which harnesses to consult, then which models per harness. The user
   names them; you may mention known alias families (e.g. claude sonnet/opus) but never
   pick IDs for them. Suggest the harness's list-models method where one exists
   (claude/codex/qwen: interactive `/model` picker; agy: `agy models`).
3. **Write the config as text** — you author it; the script never writes it. Then
   **validate**: `consult.py --check-config` (schema + CLI availability, no queries).
4. **Confirm** the roster with the user before the first consult run.

Reconfigure later: the user asks → you edit the JSON (persisted, editable). Cost caveat:
some models bill usage credits without consent in headless mode (e.g. claude `fable`) —
surface that when the user names them. The config is **setup, not run state**: consult
runs themselves persist nothing (§5).

### Invoke the fallback

Invoke the script next to this SKILL.md **by absolute path**:

```
python <this-skill-dir>/scripts/consult.py --brief <brief-file> [--config PATH] [--timeout 300] [--cwd <repo-root>]
```

- One parallel subprocess per (harness, model) pair, each with its own model flag:
  `claude -p --model <m> --output-format json` (read-only toolset; **asserts the response's
  modelUsage/model matches** — silent substitution fails loud), `codex exec -m <m>`
  (read-only sandbox), `qwen -m <m>` (plan approval mode), `gemini -m <m>` / `agy --model <slug>`
  (unverified locally — fail loud on drift). Prompt via stdin; auth rides on existing sign-ins.
- **Writes nothing.** Prints a markdown report: per-delegate
  `## <harness>:<model> (status: ok|timeout|error|unavailable)` + response, ending in a
  `## Synthesis (driving agent fills)` placeholder. Exit 0 only if **every** delegate
  answered; non-zero otherwise. Missing/invalid config → exit 2, first-use init (§2).
- Write the brief to a scratch file **outside the store** (e.g. the OS temp dir), pass its
  path, delete it afterwards. The consult itself persists no state.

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
- **No consult state in the store, no new record kinds.** Cite adopted conclusions in node
  `analysis` / Decision `evidence` prose as usual, with attribution (e.g. "per multi-model
  consult, claude:sonnet perspective").
