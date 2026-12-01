# Packaging — Protocol Substrate, environment & command conventions

> Source: spec §2 (Protocol substrate & packaging), resolved tickets [09 — Protocol substrate & packaging format](../.scratch/experiment-tree-workflow/issues/09-protocol-substrate.md) + [01 — Cross-harness agent workflow portability](../.scratch/experiment-tree-workflow/issues/01-cross-harness-portability.md). Vocabulary authority: [GLOSSARY.md](../GLOSSARY.md) — terms are used exactly as defined there. Sibling docs: [workflow.md](workflow.md), [store.md](store.md), [contract.md](contract.md), [viewer.md](viewer.md).

This doc owns the **Protocol Substrate** rule, the repo environment note (other docs point here for env), the `scripts/` command convention, and the optional **Packaging** shipped with the repo. It carries no workflow-loop rules (those live in [workflow.md](workflow.md)) and no store layout (that lives in [store.md](store.md)).

## 1. The substrate rule

The **Protocol Substrate** is the harness-neutral foundation of plain protocol documents and file conventions that makes the workflow drivable by any **Harness** through file reads and command execution alone. **Anything a harness must install before the workflow works is not substrate.**

**Packaging** is optional discoverability wrappers — skill copies and instruction bridges — that make the substrate easier to invoke in a particular Harness, never required to drive the workflow.

The core guarantee, stated as an instruction to any driving session:

> **The workflow must be drivable by the plain instruction "read `protocols/workflow.md` and follow it"** — no skill machinery, no auto-triggering, no harness-specific feature on the critical path.

The substrate assumption is verified (ticket 01): all five harnesses in scope — Qoder CLI, Claude Code, Cursor/Grok Build, Gemini CLI, Codex CLI — can read repo files, write files, and run shell commands; `AGENTS.md` is the converging repo-instruction convention; and the file conventions survived every recent harness rebrand (Gemini CLI → Antigravity CLI, Cursor → Grok Build). No harness in scope lacks the read-files + write-files + run-commands trio.

## 2. Entry point: thin root AGENTS.md

Root [AGENTS.md](../AGENTS.md) is a **thin entry only**. It carries exactly:

1. What the repo is.
2. The single instruction: **"read `protocols/workflow.md` and follow it"**.
3. Pointers to the protocol docs and to [GLOSSARY.md](../GLOSSARY.md) — the vocabulary authority.

It carries **no workflow rules**. All invariant content lives in the five plain-markdown docs under `protocols/`, split by source-of-truth ticket (§3).

Rejected alternatives, with the rationale that constrains the choice:

- **A monolith protocol doc** — rejected: mixed sources of truth, whole-file churn, harness context budgets.
- **AGENTS.md-as-protocol** — rejected: Codex's 32 KiB combined cap (`project_doc_max_bytes` default) and nested-override semantics (the nearest file in the directory tree takes precedence).

**Progressive disclosure**: a driving session loads only what it needs. Start at [workflow.md](workflow.md); load [store.md](store.md), [contract.md](contract.md), [viewer.md](viewer.md), or this doc when the step at hand touches their content.

## 3. The five protocol docs (inventory & ticket homing)

Each doc is written from its resolved source ticket — codified, not re-decided.

| Doc | Source ticket | Carries | Spec section |
|---|---|---|---|
| [workflow.md](workflow.md) | 10 | Loop sequence (orient → propose → BDP → execute → record → analyze → continue-or-return); **Roles** as outsourceable briefing contracts; **Branch Decision Point** placement + checklist; failure/retry (≤3 debug cap); commit-at-BDP + commit-message anchoring; current-best + **Comparable Set** at every BDP; graded evidence per decision action; fingerprint-collision surfacing; **Gate** mechanical binding; allowance accounting + orient; optional **Conclusion** ledger | §8 |
| [store.md](store.md) | 06 | Layout tree; six record kinds + nNNN/cNNN/dNNN sequences + per-dataset version counter; YAML `safe_load` + agent-sole-text-writer; HEAD+patch anchor; single `main`; commit at BDP; worktree reproduction; ≥1-commit precondition; `runs/` gitignored; validator + checklist + lifecycle staging (§10 homing) | §3, §10 |
| [contract.md](contract.md) | 04 + 07 | **Execution Contract** invocation + isolated subprocess; config field list; done/failed; `metrics.json` rules; artifacts + split logs; repro mandatory vs best-effort; all 07 writing norms; hypothesis/derivation writing norms; `data`-ref semantics + identity comparability + entrypoint `require()` norms (§7 homing) | §5, §6, §7 |
| [viewer.md](viewer.md) | 03 + 08 | Read-only **Viewer**; split inspector; ancestry breadcrumb; depth badge + ★ longest path; lineage focus; comparison table; `CSafeLoader`-first scan; lazy logs/artifacts; axis labels + conspicuous markers; Findings rendering + display suppression (§10 homing) | §9, §10 |
| [packaging.md](packaging.md) (this doc) | 09 + 01 | Substrate rule; repo environment; `scripts/` command convention; two SKILL.md copies; CLAUDE.md bridge; Gemini snippet documented; pre-approval/trusted-workspace pointers; no plugin / no subagent packaging | §2 |

Root [AGENTS.md](../AGENTS.md) (ticket 09) is the thin entry above, not a sixth protocol doc.

## 4. File conventions

These are the substrate-wide conventions (codified from resolved sources; [store.md](store.md) and [contract.md](contract.md) state them from their own tickets):

- **cwd = repo root for every command.** Run every command — git, python helpers, the contract entrypoint — from the repo root.
- **All paths repo-relative.** No absolute paths in records, configs, or protocol instructions.
- **All state in repo files.** The store is plain files any Harness can read; there is no out-of-band state.
- **Records are YAML, read with `safe_load`.** Every structured record is YAML read with PyYAML `safe_load` (the dirty-state `patch.diff` is a git diff, not YAML; `metrics.json` is the one fixed JSON surface — see [contract.md](contract.md)).
- **The agent is the sole text-writer.** Records are authored/edited as text by the agent; no program ever does load→dump. The Viewer, the contract template, and the validator only read.

## 5. Repo environment (canonical note)

**Implementation fact — this is the canonical environment note; other protocol docs point here.**

The repo ships a **uv-managed `.venv`** with:

- **Python 3.14.3**
- **PyYAML 6.0.4**
- **Textual 8.2.8** (the Viewer's TUI framework)

**The decided dependency surface is stdlib + PyYAML + Textual — nothing else.** The validator uses stdlib + PyYAML only; Textual is for the Viewer. Do not add dependencies outside this envelope.

### Recreate the environment

From the repo root:

```
uv venv .venv --python 3.14.3
uv pip install --python .venv\Scripts\python.exe pyyaml==6.0.4 textual==8.2.8
```

(POSIX: use `--python .venv/bin/python` in the install command.)

### Run helpers with the repo env

- **Windows** (daily shell is cmd): `.venv\Scripts\python.exe scripts\<name>.py` from the repo root — or activate `.venv` first so that `python scripts/<name>.py` resolves to it.
- **POSIX**: `.venv/bin/python scripts/<name>.py` from the repo root.

The canonical invocation written in the protocol docs is `python scripts/<name>.py` **with the repo env active** (see §6).

### Do not touch the system Python

The system Python is **uv-managed and PEP-668 externally managed** (an `EXTERNALLY-MANAGED` marker is present). **Do not pip-install into it.** The `.venv` is the project-defined environment; all installs go through `uv` into `.venv`.

### Environment is recorded, never mandated

Per spec §5, the **Execution Contract** does not mandate an interpreter or venv — it records the actual environment (best-effort `env_snapshot`: Python version + pip freeze per run). The `.venv` above is *this repo's* project-defined environment, not a contract requirement. The optional `env` field in the **Frozen Config** is a project-defined hint (e.g. `.venv`); see [contract.md](contract.md). There is **no per-node venv/lockfile** — that is productization burden beyond personal-use scope.

## 6. Command flavor: Python-first helpers in `scripts/`

- **Python-first.** All non-trivial helpers live in **`scripts/`**, invoked **`python scripts/<name>.py …` from the repo root** (with the repo env active, §5).
- **The protocol docs contain only bare `git` commands (cross-platform) and `python` invocations — no sh-specific syntax.** Rationale: the daily shell is Windows cmd; Git Bash ships with git but is **not depended on**. `python scripts/x.py` is Bash-runnable in every harness, sidestepping the shell-flavor caveat entirely.
- **Helper home is `scripts/`, Python-first.** The helper inventory is owned per ticket (Viewer: 03/08 → [viewer.md](viewer.md); validator: 13 → [store.md](store.md)); this doc fixes only the convention and home.

Decided helpers referenced by the substrate:

- **`python scripts/validate.py`** — the mandated write-time validator (stdlib + PyYAML only, read-only, `CSafeLoader`-when-available). Its contract, checklist, and severities live in [store.md](store.md); run it after every store write per [workflow.md](workflow.md).
- **`python scripts/sync_skills.py`** — keeps the two SKILL.md copies identical (§8). Copies `.agents/skills/experiment-tree-workflow/SKILL.md` → `.claude/skills/experiment-tree-workflow/SKILL.md`.
- The **Viewer** launch command is owned by [viewer.md](viewer.md) (Textual read-only app, on-demand launch, no daemon).

## 7. Skills are strictly off the critical path

Skills are **strictly optional sugar**. The workflow is drivable by the plain instruction "read `protocols/workflow.md` and follow it" — **no reliance on auto-triggering, no skill machinery required**.

Rationale that constrains this:

- **Auto-triggering is not guaranteed anywhere.** Every harness matches on `description` heuristically; **Codex may drop skills from its catalog under budget pressure**; **Gemini gates skill activation behind a permission prompt**.
- **The plugin-channel finding** (Qoder skill delivery research): Qoder delivered its wayfinder skill through the **plugin channel**, not a skills directory — user-level marketplace → cached bytes → registry entry with `scope: "project"` + `projectPath` → enabled in project `.qoder/settings.json` → discovered via `.claude-plugin/plugin.json`'s explicit `skills` array. **A plugin cannot be delivered by repo files alone** — it needs a user-level install step, so a fresh clone would not acquire it.
- The empirical reload test (whether this Qoder installation discovers a project-level `.qoder/skills/` or `.agents/skills/` directory) was **declined by the user**. **The substrate relies on no undocumented channel.**

## 8. Packaging shipped with the repo

`SKILL.md` is a de-facto cross-harness standard (the [agentskills.io](https://agentskills.io) open standard); the vendor-neutral `.agents/skills/` directory is natively read by Codex, Gemini CLI, and Cursor. The optional packaging shipped:

### One spec-core SKILL.md, two real copies

- **One spec-core SKILL.md**, name **`experiment-tree-workflow`**, frontmatter **`name` + `description` only** — the portable core. Qoder tolerates Claude-only frontmatter (e.g. `disable-model-invocation: true`), but **tolerance ≠ portability**; the shared core stays `name` + `description`.
- The **body is a pointer** to `protocols/workflow.md`, so copies cannot drift in substance. The skill is a discoverability wrapper, never a second source of truth.
- The skill **`name` matches its parent directory name** per the agentskills.io spec.
- **Real directory copies in exactly two places:**
  - `.agents/skills/experiment-tree-workflow/SKILL.md` (native to Codex/Gemini/Cursor)
  - `.claude/skills/experiment-tree-workflow/SKILL.md` (Claude Code)

### No Qoder-specific treatment

**No `.qoder/skills/` copy and no Qoder-specific treatment** — standing user ruling (2026-12-01): **Qoder and Qwen Code intentionally stay Claude-Code-format-compatible and ride on the `.claude/` copy.** Verified compatibility evidence: Qoder consumes the `.claude-plugin/plugin.json` manifest and tolerates Claude-only frontmatter. Directory-level `.claude/skills/` discovery is **unverified but moot** — skills are off the critical path (§7) and `AGENTS.md` is Qoder's native default context file.

### Copies, not symlinks

**Copies, not symlinks** — Windows symlink behaviour is a known caveat. Keep the copies identical with the sync helper:

```
python scripts/sync_skills.py
```

It copies `.agents/skills/experiment-tree-workflow/SKILL.md` → `.claude/skills/experiment-tree-workflow/SKILL.md`. **Edit the `.agents/` copy, then run the sync** — never edit the two copies independently.

### CLAUDE.md bridge (shipped)

A **one-line root [CLAUDE.md](../CLAUDE.md) containing `@AGENTS.md` is shipped**. It covers:

- Claude Code **< v2.1.277** (no native `AGENTS.md` fallback), and
- the case where a `CLAUDE.md` upstream **disables the native `AGENTS.md` fallback** (Claude Code reads `AGENTS.md` directly only when no `CLAUDE.md`/`CLAUDE.local.md` exists in cwd or above).

### AGENTS.md discovery facts

| Harness | Discovery |
|---|---|
| Codex CLI | Native default; walks project root → cwd, nearest file overrides; 32 KiB combined cap (`project_doc_max_bytes`). |
| Qoder CLI | **Native default context file**; upward search from cwd stopping at `.git`. |
| Cursor / Grok Build | Native **root + nested**; both surfaces (Agents Window and Terminal UI) read `AGENTS.md`; more specific wins. |
| Claude Code | Native fallback **≥ v2.1.277**, read directly only when no `CLAUDE.md`/`CLAUDE.local.md` exists in cwd or above (hence the shipped bridge). |
| Gemini CLI | **One settings line** (`context.fileName`, below). |

### Gemini snippet — documented, not shipped

The Gemini `context.fileName` snippet is **documented here, not shipped** as `.gemini/` config. Gemini CLI's `settings.json` `context.fileName` accepts a list:

```json
{
  "context.fileName": ["AGENTS.md", "CONTEXT.md", "GEMINI.md"]
}
```

A user who drives the workflow with Gemini CLI adds this one line to their settings; the repo ships no `.gemini/` directory.

## 9. What is NOT packaged

### No plugin packaging

**No plugin packaging** — a plugin needs a **user-level install step** and is **not clone-deliverable** (the Qoder plugin-channel finding, §7). A fresh clone must acquire the whole workflow from repo files alone.

### No subagent packaging — packaging ≠ runtime delegation

**No subagent packaging** — subagent mechanisms have **zero cross-harness portability** (vendor-specific discovery paths, markdown-vs-TOML formats, local-vs-cloud semantics).

**Packaging ≠ runtime delegation.** The four **Roles** (proposer, executor, analyst, recorder) are **plain-text briefing contracts**, not shipped agent definitions. Every harness has subagents and the briefing is portable text, so the driving agent **delegates to runtime subagents in its own Harness at will** — **delegation-first**, with **no privileged single-agent-sequential fallback**. "Do it all yourself" is merely the zero-outsourcing degenerate case, never a recommended default. The loop, role briefings, and delegation hygiene live in [workflow.md](workflow.md).

Per-harness subagent wrappers (`.claude/agents/`, `.qoder/agents/`, `.gemini/agents/`, `.codex/agents/`) remain **user-optional sugar** — never shipped, never a substrate dependency.

## 10. Per-harness pre-approval / trusted workspace

**Assume permission prompts exist.** Unattended workflow steps need pre-approval / permission modes configured per harness — a **packaging concern, not a substrate concern**. This doc gives **pointers to each harness's permission docs, never baked config**: the repo ships no permission allowlists, sandbox settings, or trust configuration. Configure these in your own harness/user settings if you want unattended runs.

| Harness | Permission / pre-approval docs | Trust notes |
|---|---|---|
| Claude Code | [Configure permissions](https://code.claude.com/docs/en/permissions) — permission modes, Allow/Ask/Deny rules, `permissions.allow` | Workspace trust gates project allow rules. |
| Codex CLI | [Config reference](https://learn.chatgpt.com/docs/config-file/config-reference.md) — `sandbox_mode` (`read-only` / `workspace-write` / `danger-full-access`) + approval policy | Writes/commands gated by sandbox + approval policy. |
| Gemini CLI | [Tools reference](https://geminicli.com/docs/reference/tools.md) — mutators require confirmation by default | [Trusted folders](https://geminicli.com/docs/cli/trusted-folders/) — repo config refused in untrusted dirs. |
| Qoder CLI | [Overview](https://docs.qoder.com/cli/overview) — asks before side-effecting operations per permission settings | [Memory](https://docs.qoder.com/cli/memory.md) — project memory loads only in a **Trusted Workspace**. |
| Cursor / Grok Build | [Agents Window permissions](https://docs.grok.com/build/agents-window/reference/permissions) (`permissions.json` terminal/MCP allowlists); [Terminal UI permissions](https://docs.x.ai/build/features/permissions) (Ask / Auto / Always-approve modes) | Two surfaces, two config systems. |

These pointers are discoverability aids only. The substrate works with permission prompts present; pre-approval is the user's optional convenience, never a requirement baked into the repo.
