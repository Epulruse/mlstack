# Packaging — Protocol Substrate, plugin distribution, environment & command conventions

> Source: spec §2 (Protocol substrate & packaging), resolved tickets [09 — Protocol substrate & packaging format](../.scratch/experiment-tree-workflow/issues/09-protocol-substrate.md) + [01 — Cross-harness agent workflow portability](../.scratch/experiment-tree-workflow/issues/01-cross-harness-portability.md). **Plugin direction: user decision 2026-12-02** ([decision record](../.scratch/plugin-packaging-research/decision.md)) — supersedes ticket 09's "no plugin packaging" ruling only; everything else 09 settled stands. Research assets: [harness-plugin-formats.md](../.scratch/plugin-packaging-research/harness-plugin-formats.md), [mattpocock-skills.md](../.scratch/plugin-packaging-research/mattpocock-skills.md), [pstack.md](../.scratch/plugin-packaging-research/pstack.md). Vocabulary authority: [GLOSSARY.md](../GLOSSARY.md) — terms are used exactly as defined there. Sibling docs: [workflow.md](workflow.md), [store.md](store.md), [contract.md](contract.md), [viewer.md](viewer.md).

This doc owns the **Protocol Substrate** rule, the plugin distribution architecture, the repo environment note (other docs point here for env), the `scripts/` command convention, and the init semantics. It carries no workflow-loop rules (those live in [workflow.md](workflow.md)) and no store layout (that lives in [store.md](store.md)).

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
3. Pointers to the protocol docs and to [GLOSSARY.md](../GLOSSARY.md) — the vocabulary authority — plus one line naming the mlstack plugin/init front doors (§9).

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
| [packaging.md](packaging.md) (this doc) | 09 + 01 (+ 2026-12-02 plugin decision) | Substrate rule; repo environment; `scripts/` command convention; plugin distribution (canonical templates, manifest families, build + drift gate, version sync); init CLI + `/mlstack-init` semantics; CLAUDE.md bridge; pre-approval/trusted-workspace pointers; no subagent packaging | §2 |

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
- The **Viewer** launch command is owned by [viewer.md](viewer.md) (Textual read-only app, on-demand launch, no daemon).
- The **`mlstack` CLI** (`init`, `build`) is a Python package entry point run via `uvx` or the repo env (§8–§9) — not a `scripts/` helper. The old `scripts/sync_skills.py` two-copy sync helper is **retired**, replaced by `mlstack build` (§8).

## 7. Skills are strictly off the critical path

Skills are **strictly optional sugar**. The workflow is drivable by the plain instruction "read `protocols/workflow.md` and follow it" — **no reliance on auto-triggering, no skill machinery required**.

Rationale that constrains this:

- **Auto-triggering is not guaranteed anywhere.** Every harness matches on `description` heuristically; **Codex may drop skills from its catalog under budget pressure**; **Gemini gates skill activation behind a permission prompt**.
- **The plugin-channel finding** (Qoder skill delivery research): Qoder delivered its wayfinder skill through the **plugin channel**, not a skills directory — user-level marketplace → cached bytes → registry entry with `scope: "project"` + `projectPath` → enabled in project `.qoder/settings.json` → discovered via `.claude-plugin/plugin.json`'s explicit `skills` array. **A plugin cannot be delivered by repo files alone** — it needs a user-level install step, so a fresh clone would not acquire it. The 2026-12-02 direction ships plugins anyway (§8) — and this finding is exactly why the substrate stays the critical path and every plugin artifact stays optional sugar.
- The empirical reload test (whether this Qoder installation discovers a project-level `.qoder/skills/` or `.agents/skills/` directory) was **declined by the user**. **The substrate relies on no undocumented channel.**

## 8. Plugin distribution architecture (shipped Packaging)

User direction 2026-12-02: mlstack ships as a **harness-native plugin** installable from its own GitHub repo (`Epulruse/mlstack`, private), plus a one-command init (§9). The chosen architecture is **Option A** of [harness-plugin-formats.md](../.scratch/plugin-packaging-research/harness-plugin-formats.md) §5: one git repo, dual manifest families, `uvx … init` front door, in-agent init skill.

### Canonical templates, generated everything else

- **Canonical source: `src/mlstack/templates/`** (protocols/, scripts/, seed/, skills/). **Edit templates only.**
- **`mlstack build` regenerates every shipped artifact** from the templates:
  - **`skills/experiment-tree-workflow/`** — the self-contained plugin bundle: `SKILL.md` + the protocol docs + helper scripts it references. Self-contained because installed plugins live in **harness caches, not the user's repo** — cross-folder `../` references break there ([mattpocock-skills.md](../.scratch/plugin-packaging-research/mattpocock-skills.md) §3.1, §6).
  - **`skills/mlstack-init/`** — the in-agent init skill (§9).
  - **`skills/multi-model-consult/`** — the gated multi-model consult skill (plugin-level; **not** init-scaffolded): `SKILL.md` + its bundled stdlib `scripts/consult.py` CLI helper (one delegate per configured (harness, model) pair from the project's `.mlstack/consult.json`).
  - **`skills/experiment-methodology/`** — the governing experiment-methodology skill bundle (the **distribution source**): self-contained `SKILL.md` + `PRIORS.md` + `NULLS.md` + `PROTOCOL.md`. Init scaffolds the same four references project-local into **`protocols/methodology/`** (§9); the build regenerates the dogfood root's copy alongside the bundle.
  - **The root dogfood instance** — this repo's own `AGENTS.md`/`CLAUDE.md`/`GLOSSARY.md`, `protocols/` (including the project-local `protocols/methodology/` references), `scripts/`, store skeleton, and the `.agents/skills/` + `.claude/skills/` discoverability copies, so mlstack drives itself with the same substrate it ships.
  - **All manifests** (below).
- **Version sync**: every manifest's `version` is synced from **`pyproject.toml`** by the build. Managed harness routes deliver updates **only when the manifest version changes** ([mattpocock-skills.md](../.scratch/plugin-packaging-research/mattpocock-skills.md) §2.7, §5) — a stale version silently strands installed users.
- **Drift gate**: **`mlstack build --check`** regenerates and compares; it **fails on any difference** between committed generated output and template-derived output (the generate-and-commit + CI-gate pattern, [pstack.md](../.scratch/plugin-packaging-research/pstack.md) §3.2, §8). Run it before committing template edits and in CI. **Never hand-edit generated files.**
- **Copies, not symlinks** — Windows symlink behaviour is a known caveat, and Codex drops symlinks when copying a plugin into its cache. This replaces the old "two SKILL.md copies + `scripts/sync_skills.py`" model: one canonical template set, one build, real copies everywhere.

### Manifest families — who reads what

Two manifest families are converging across the harnesses in scope; one git repo carrying both is installable by all of them ([harness-plugin-formats.md](../.scratch/plugin-packaging-research/harness-plugin-formats.md) §1–§3, primary docs fetched 2026-12-01):

| Manifest (generated) | Family | Native readers | Compat / convert readers |
|---|---|---|---|
| `plugin.json` (root) | **Agent Plugins v1.0.0** ([agent-plugins.org](https://agent-plugins.org/)) | Codex, Grok Build, Qwen Code | — |
| `.claude-plugin/plugin.json` + `.claude-plugin/marketplace.json` | **Claude plugin + marketplace** | Claude Code | Codex (legacy-compatible marketplace), Grok (`.claude-plugin/` indexes), Qwen (install-with-conversion), Antigravity (`agy plugin import claude`) |
| `gemini-extension.json` | Gemini extension | Gemini CLI | — |
| `.antigravity-plugin/plugin.json` | Antigravity plugin | `agy` (takes precedence over root `plugin.json`) | — |

Agent Plugins v1 scope is exactly **skills + MCP**; commands, hooks, agents, rules, LSP are out of scope and vendor-specific — **ship skills only** (§10).

### Self-marketplace

The repo **is its own marketplace**: `.claude-plugin/marketplace.json` names marketplace **`mlstack`** with one plugin entry, `source: "./"`. No central-registry acceptance is needed ([mattpocock-skills.md](../.scratch/plugin-packaging-research/mattpocock-skills.md) §1–§2; [pstack.md](../.scratch/plugin-packaging-research/pstack.md) §8). Per-harness install commands:

| Harness | Install |
|---|---|
| Claude Code | `claude plugin marketplace add Epulruse/mlstack` then `claude plugin install mlstack@mlstack` |
| Codex CLI | `codex plugin marketplace add Epulruse/mlstack` then install/enable in the `/plugins` TUI (no non-interactive install subcommand) |
| Qwen Code | `qwen extensions install Epulruse/mlstack` |
| Gemini CLI | `gemini extensions install https://github.com/Epulruse/mlstack` |
| Antigravity CLI (`agy`) | `agy plugin install https://github.com/Epulruse/mlstack` |
| Grok Build (Cursor) | `grok plugin install Epulruse/mlstack --trust` (without `--trust` the install warns and stops) |
| Broad fallback | `npx skills add Epulruse/mlstack` (editable skill copies; Node ≥ 22.20; manual updates) |

**Pick one route per harness** — plugin install and `npx skills add` are exclusive; installing both leaves every skill twice. The repo is **private**: every git-based route uses the user's existing git credentials (`gh auth login`), never prompts.

### Skill content rules

- **`experiment-tree-workflow`**: frontmatter **`name` + `description` only** — the portable core (Qoder tolerates Claude-only frontmatter, but **tolerance ≠ portability**). The skill **`name` matches its parent directory name** per the [agentskills.io](https://agentskills.io) spec. The bundle is self-contained for cache-resident reading, but **the working authority is always the project's own `protocols/` + store** — the skill is a discoverability wrapper, never a second source of truth.
- **`mlstack-init`**: user-invoked init skill (§9).
- **`multi-model-consult`**: gated, plugin-level advisory skill — query several models in parallel for diverse perspectives on **experiment-result interpretation**, **experiment-code audit**, or **next-experiment suggestions**. **Strictly gated**: it runs ONLY on (a) an explicit human request or (b) an observable stuck criterion — the **debug cap** forces a BDP, **≥2 consecutive hypothesis failures** leave no viable continuation, or **allowance is exhausted with no viable continuation**. **Never always-on, never routine per node.** It is **not scaffolded into projects by init** (§9) — it ships with the plugin install only, and the substrate guarantee stands: the workflow is fully drivable without it. Loop placement: [workflow.md](workflow.md) (failure kinds / debug cap + BDP checklist).
  - **Transport routes.** Configured explicit roster → the bundled stdlib helper `scripts/consult.py` is **primary**: one parallel subprocess per (harness, model) pair with per-invocation model flags and timeouts — the only pure per-invocation path from Qwen Code (its native delegates carry no model selection; research-verified). Harness-native cross-model subagents are an alternative **only** when the harness supports per-delegate model selection matching the roster (e.g. Claude Code's Agent-tool `model` parameter — aliases only). No API keys, no new paid service — auth rides on the user's existing harness sign-ins.
  - **Roster config + first-use init.** The roster persists in the project's **`.mlstack/consult.json`** (committed, editable, no secrets): `version: 1`, a `roster` of `{harness, models[]}` entries — ONE harness with MULTIPLE models is legal (e.g. claude sonnet+opus), as are multiple harnesses — and a positive-int `timeout_seconds`. On first use the skill drives a **conversational init**: detect CLIs (`consult.py --list-adapters`), ask the user which harnesses and which models (user-named; the agent may mention alias families but **never hardcodes model IDs**), validate (`--check-config`), then the **agent** writes the config as text — the script never writes it. Reconfigure later = the user asks, the agent edits the JSON. Missing/invalid config → exit 2 with a first-use-init message; a missing or unreachable member → **fail loud, never substitute**. The config is setup, not run state: consult runs themselves persist nothing.
  - **Per-invocation model flags — never touch a called harness's config.** `claude -p --model <m> --output-format json` (asserts the response's `modelUsage`/`model` matches the request — silent substitution fails loud), `codex exec -m <full-id>`, `qwen -m <id>`, `gemini -m <name>` (unverified locally), `agy -p --model <slug>` (Antigravity successor; docs-verified, locally unverified). Read-only flags preserved everywhere (claude read-only toolset, codex read-only sandbox, qwen/gemini plan approval mode). Editing `~/.claude` settings, `~/.codex/config.toml`, `~/.qwen/settings.json`, or any called-harness configuration is a **hard-rule violation** — encoded in the skill, the script docstring, and the tests.
  - **Synthesis + budget.** The driving agent integrates the perspectives, agreements/disagreements, and recommended actions. **Advisory only** — the **Branch Decision Point** and the human's **Decision** authority are unchanged. Default **one round** (timeout ≠ approval). **Zero persistence, no new record kinds**; adopted conclusions are cited into node `analysis` / Decision `evidence` prose as usual.
- **`experiment-methodology`**: the **governing methodology** for every experiment cycle — **not gated** (unlike `multi-model-consult`). A self-contained bundle: `SKILL.md` + `PRIORS.md` (general structural priors) + `NULLS.md` (common artifacts and their nulls; comparison-form definitions) + `PROTOCOL.md` (preregistration template + numerical hygiene). Phases 0–6 map onto the loop **Roles** (0–3 proposer, 4 executor, 5 analyst, 6 recorder); its hand-back list joins the BDP return triggers. Loop placement: [workflow.md](workflow.md); writing-norm pointer: [contract.md](contract.md). **Zero-schema rule**: the preregistration (**Estimand**, **Isolation Level**, dimensions / **Protection Surfaces**, **Comparison Forms**) lives in hypothesis/derivation prose + free `hyperparams` + frozen **Gates** — no new schema fields, validator unchanged. **Project-local references**: init scaffolds the four reference files into **`protocols/methodology/`** (§9) — project-local, searchable, and drivable offline; the plugin bundle `skills/experiment-methodology/` remains the **distribution source** (init copies it project-local; the build regenerates the dogfood root's copy). **Project facts** (effect-size history, dimensions and protection surfaces, unit hierarchy, deployment thresholds, tested priors) live in the project-local root **`PROJECT.md`**, scaffolded by init (§9) and read at orient — never mixed into the references. The **substrate guarantee is strengthened**: the references are plain project files, so the methodology discipline needs no plugin install; without the references the loop runs on the [contract.md](contract.md) writing norms.
- The dogfood instance's `.agents/skills/` (native to Codex/Gemini/Cursor) and `.claude/skills/` (Claude Code) copies are generated from the same canonical skill templates — real copies, never hand-edited.

### No Qoder-specific treatment

**No `.qoder/skills/` copy, no `.qoder-plugin/` manifest, and no Qoder-specific treatment** — standing user ruling (2026-12-01): **Qoder and Qwen Code intentionally stay Claude-Code-format-compatible** and ride the Claude-format surface. Verified compatibility evidence: Qoder consumes the `.claude-plugin/plugin.json` manifest and tolerates Claude-only frontmatter; Qwen loads Agent Plugins v1 natively and converts Claude plugins at install time. Directory-level `.claude/skills/` discovery is **unverified but moot** — skills are off the critical path (§7) and `AGENTS.md` is Qoder's native default context file.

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
| Gemini CLI | Extension install ships `gemini-extension.json`; without it, **one settings line** (`context.fileName`, below). |

### Gemini settings snippet — documented alternative

For Gemini CLI users who do not install the extension, the `context.fileName` snippet is **documented here, not shipped** as `.gemini/` config. Gemini CLI's `settings.json` `context.fileName` accepts a list:

```json
{
  "context.fileName": ["AGENTS.md", "CONTEXT.md", "GEMINI.md"]
}
```

A user who drives the workflow with Gemini CLI adds this one line to their settings; the repo ships no `.gemini/` directory.

## 9. Init: one command, two front doors

Init scaffolds an **experiment project** (substrate + store skeleton); plugin install targets the **harness**. They are separate steps, and init works without any plugin installed.

**Shared semantics (both front doors):**

- **Idempotent adopt-or-create.** An existing mlstack project is **adopted** (missing substrate files added, existing ones left intact); a fresh directory is **created new**. Re-runs converge, never duplicate.
- **Never touch existing user code.** Init writes only mlstack-owned substrate files (`AGENTS.md`, `CLAUDE.md`, `GLOSSARY.md`, `PROJECT.md`, `protocols/` — including the methodology references at `protocols/methodology/` — `scripts/`, store skeleton). Existing user files are preserved. The root **`PROJECT.md`** is the project-facts scaffold (effect-size history, dimensions and protection surfaces, unit hierarchy, deployment thresholds, tested priors) read at orient — project-local, never part of the plugin bundle.
- **All state project-local** (§4). Init writes **no user-global config** — pstack's `~/.claude/rules/…` pattern is explicitly rejected ([pstack.md](../.scratch/plugin-packaging-research/pstack.md) §9).
- Creates an **optional uv `.venv`** (`--no-venv` skips it), **runs the validator** on the resulting store, and **prints the per-harness install commands** (§8).
- **Git initialization is opt-in (`--git-init`).** On a **non-git target**, init without the flag prints a **warning plus the exact commands** to initialize git manually — it never initializes git on its own. With `--git-init`, init runs **`git init -b main`**, writes **kind-aware ignores**, and makes an **initial commit honoring those ignores**. It **never pushes**.
- **`data/` is split by kind at the git boundary** ([store.md](store.md) §2): small identity-bearing files (ratings, split/holdout assignments, rosters) are **committed**; large corpora/audio/features are **gitignored and hash-pinned** in the **Dataset Version** registry. **Adding ignore rules does not unstage files already indexed** — rebuild the index with `git rm -r --cached .` and re-commit.

### Front door 1 — CLI via uvx

```
uvx --from git+https://github.com/Epulruse/mlstack mlstack init
```

- `uvx` runs the CLI in a **temporary isolated env** — zero-install, no PyPI ([uv tools guide](https://docs.astral.sh/uv/guides/tools/); [harness-plugin-formats.md](../.scratch/plugin-packaging-research/harness-plugin-formats.md) §4).
- **The repo is private → git credentials required** (`gh auth login` or a credential manager). **Local-checkout fallback**: `uvx --from <path-to-mlstack> mlstack init`.
- Full form: **`mlstack init [TARGET] [--force] [--no-venv] [--git-init] [--repo OWNER/REPO]`**. `TARGET` defaults to the current directory. `--no-venv` skips `.venv` creation. `--force` re-applies mlstack-owned files over an existing adoption (user code still never touched). `--git-init` opts into git initialization on a non-git target (`git init -b main` + kind-aware ignores + initial commit honoring ignores, never push); without it, init warns and prints the exact commands (shared semantics above). `--repo OWNER/REPO` supplies the GitHub repo identity used in the printed install commands.
- Persistent CLI optional: `uv tool install git+https://github.com/Epulruse/mlstack`.

### Front door 2 — in-agent `/mlstack-init` skill

A **user-invoked skill** shipped in the plugin (`skills/mlstack-init/`): **explore → confirm → init → verify → report**.

1. **Explore** the target repo: existing substrate? git remote? store already present?
2. **Confirm** the plan with the human (recommend-first, never write unconfirmed).
3. **Init** — run the same adopt-or-create semantics as the CLI.
4. **Verify** — run the validator.
5. **Report** what was written + the per-harness install commands.

Anatomy borrowed from `setup-matt-pocock-skills` ([mattpocock-skills.md](../.scratch/plugin-packaging-research/mattpocock-skills.md) §4) and `/setup-pstack` ([pstack.md](../.scratch/plugin-packaging-research/pstack.md) §6): prompt-driven, idempotent, preserves user edits. The skill is sugar — the CLI front door works with no plugin installed.

## 10. What is NOT packaged

### No subagent packaging — packaging ≠ runtime delegation

**No subagent packaging** — subagent mechanisms have **zero cross-harness portability** (vendor-specific discovery paths, markdown-vs-TOML formats, local-vs-cloud semantics). The plugin ships **skills only**: no `agents/`, hooks, commands, rules, or MCP servers.

**Packaging ≠ runtime delegation.** The four **Roles** (proposer, executor, analyst, recorder) are **plain-text briefing contracts**, not shipped agent definitions. Every harness has subagents and the briefing is portable text, so the driving agent **delegates to runtime subagents in its own Harness at will** — **delegation-first**, with **no privileged single-agent-sequential fallback**. "Do it all yourself" is merely the zero-outsourcing degenerate case, never a recommended default. The loop, role briefings, and delegation hygiene live in [workflow.md](workflow.md).

Per-harness subagent wrappers (`.claude/agents/`, `.qoder/agents/`, `.gemini/agents/`, `.codex/agents/`) remain **user-optional sugar** — never shipped, never a substrate dependency.

### No user-global workflow state

Plugin installs live in the harness's own cache — that is the harness's business, never workflow state. The workflow and init write **only project files** (§4, §9).

## 11. Per-harness pre-approval / trusted workspace

**Assume permission prompts exist.** Unattended workflow steps need pre-approval / permission modes configured per harness — a **packaging concern, not a substrate concern**. This doc gives **pointers to each harness's permission docs, never baked config**: the repo ships no permission allowlists, sandbox settings, or trust configuration. Configure these in your own harness/user settings if you want unattended runs.

| Harness | Permission / pre-approval docs | Trust notes |
|---|---|---|
| Claude Code | [Configure permissions](https://code.claude.com/docs/en/permissions) — permission modes, Allow/Ask/Deny rules, `permissions.allow` | Workspace trust gates project allow rules. |
| Codex CLI | [Config reference](https://learn.chatgpt.com/docs/config-file/config-reference.md) — `sandbox_mode` (`read-only` / `workspace-write` / `danger-full-access`) + approval policy | Writes/commands gated by sandbox + approval policy. |
| Gemini CLI | [Tools reference](https://geminicli.com/docs/reference/tools.md) — mutators require confirmation by default | [Trusted folders](https://geminicli.com/docs/cli/trusted-folders/) — repo config refused in untrusted dirs. |
| Qoder CLI | [Overview](https://docs.qoder.com/cli/overview) — asks before side-effecting operations per permission settings | [Memory](https://docs.qoder.com/cli/memory.md) — project memory loads only in a **Trusted Workspace**. |
| Cursor / Grok Build | [Agents Window permissions](https://docs.grok.com/build/agents-window/reference/permissions) (`permissions.json` terminal/MCP allowlists); [Terminal UI permissions](https://docs.x.ai/build/features/permissions) (Ask / Auto / Always-approve modes) | Two surfaces, two config systems. |

These pointers are discoverability aids only. The substrate works with permission prompts present; pre-approval is the user's optional convenience, never a requirement baked into the repo.