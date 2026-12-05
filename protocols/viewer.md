# Viewer protocol

The **Viewer** is the read-only CLI/TUI lens onto the **Experiment Tree**: it renders topology, node detail, and cross-node comparisons. This doc codifies what the Viewer must render and how it behaves. Vocabulary authority: [GLOSSARY.md](../GLOSSARY.md) at repo root — terms are used exactly as defined there.

Sibling protocols: `workflow.md` (loop, Roles, Branch Decision Points, repair semantics), `store.md` (layout, record kinds, validator checklist), `contract.md` (Execution Contract, metric and writing norms), `packaging.md` (command convention, repo environment).

Fidelity reference, not production code: a throwaway prototype (internal reference, not shipped) validated the behaviors below on an 18-node fixture; where this doc leaves a layout choice open, the prototype is a reference, not a rule.

## 1. Role: lens, not pen

- **Viewer = lens, agent = pen.** The agent is the **sole writer** of the store; the Viewer **never writes**. It only reads the file authority and renders derived views.
- **Branch Decision Points happen in the agent conversation, never in the Viewer.** Branch decisions (extend / prune / merge / stop) are made there; the Viewer supplies evidence, not a control surface.
- Every node displays its **short human-typeable `nNNN-slug` id** — the immutable identity — for direct use in the agent conversation.
- The **interactive decision surface is rejected**: a second writer would need a viewer→agent decision-return protocol — complexity the harness-neutral file substrate avoids.
- The **copyable-command hybrid** (Viewer emits commands the human pastes into the conversation) stays available as a cheap later upgrade; it is **not locked now**.
- Rendering **Decision** / **Run Allowance** state is optional and off the critical path; BDPs stay in the conversation (`workflow.md`).

## 2. Launch and refresh

- **On-demand launch + a manual refresh key. No daemon, no file watching, no auto-refresh.** Auto-refresh while a run is active was conditional on the prototype showing the need; it was not adopted.
- Launch from repo root (cwd = repo root for every command; repo environment per `packaging.md`):

  ```
  python scripts/viewer.py
  ```

  Windows repo-venv form:

  ```
  .venv\Scripts\python.exe scripts\viewer.py
  ```

- Python-first helper under `scripts/`, harness-neutral, no sh-specific syntax (`packaging.md`).
- The refresh key **re-scans the file store in the background and reports elapsed ms**. The previous tree stays usable while the scan runs. Apply only the newest requested tree, then run full validation in the background and report its time separately. Hide previous Findings until validation for the new snapshot completes; never publish stale results. The validator CLI remains synchronous.

### Language / 语言

- **Launch accepts optional flags** (repo environment per `packaging.md`):

  ```
  python scripts/viewer.py [--root PATH] [--lang {en,zh}]
  ```

  Windows repo-venv form: `.venv\Scripts\python.exe scripts\viewer.py --lang zh`.

- **Default language is auto:** the system locale starts with `zh` → Chinese, else English. An explicit `--lang` overrides the locale. Only `en` / `zh` are supported currently; the string catalog (`scripts/viewer_i18n.py`) is the extension point for future languages.
- **Localized — all Viewer chrome:** panel headers, conspicuous markers (§9), the current-best line and gate marker (§8), range-test notes (§8), fold summaries (§6), binding help (§4), empty states, and the Findings banner header + grade labels (§3).
- **Not localized:**
  - **Store content** — hypothesis, analysis, verdict, and title render **verbatim** in whatever language the agent wrote them; Chinese content is fully supported (store files read as UTF-8).
  - **Finding `rule` / `detail` diagnostics** stay English — agent-facing (§3).
  - **Machine enums** — status, derived kind, metric keys, ids — stay as-is.
- **zh convention:** GLOSSARY domain terms keep the English term in parentheses — 当前最佳（current best）, 可比集（Comparable Set）, 阻断（blocking）.
- **Display-only, never stored.** Language changes no behavior: the read-only lens (§1) and every rendering / display-suppression rule in this doc apply identically in both languages. The language choice is never written to the store — no UI preferences in experiment records.

## 3. Launch scan

- Scan the authority: `experiments/*/node.yaml` plus each `config.yaml` (`parents` / `hypothesis` live only in the **Frozen Config**), and `comparisons/*.yaml` for the Comparison records. Build the graph **in memory**. **No persistent index.**
- **Loader: `CSafeLoader` when available, falling back to `SafeLoader`; never the full `Loader`.** The `safe_load` rule is about the injection surface, not the Python implementation — both loaders are safe.
- Measured launch scan (Windows, Python 3.14.3, median of 5):

  | Nodes | `SafeLoader` (pure Python) | `CSafeLoader` (libyaml C) |
  |---|---|---|
  | 300 | 901 ms | 209 ms |
  | 1000 | 3013 ms | 735 ms |

  The sub-second assumption **holds only with the C loader**. With it, no persistent index is needed even at 1000 nodes. The pure-Python fallback path is the **only** case where an index would ever be reconsidered.
- **Lazy loading:** logs and artifacts under gitignored `runs/<id>/` (`run.log`, `run.err.log`, `artifacts/`, `metrics.json`) are **lazy-loaded on node detail, never part of the launch scan**. Comparison uses the sealed receipt beside the node (or inline metrics for a legacy record). Invalid receipts show a Finding rather than silently using another metric source.

### Findings at launch

- The Viewer **runs the validator checks by importing the same validator module** (`scripts/validate.py`) — one implementation, no separate validator subprocess. Within a refresh they share in-memory bytes, parsed records, and computed digests. Git checks batch commit lookups and check each distinct patch at each resolved commit once per scan, with an isolated temporary Git index, not a checkout.
- Render **Findings** conspicuously, **grouped by severity** (blocking / advisory), each carrying record id + rule name + detail.
- **The Viewer never refuses to render.** It renders everything it can parse; a record that fails to parse or cannot be read is surfaced as a blocking Finding while the rest of the store still renders.
- Findings are **derived, never persisted** — re-derived each scan, no second authority.
- Blocking/advisory grades, the checklist, and lifecycle staging live in `store.md`; run-after-write, blocking-halts-the-loop, and repair/escalation semantics live in `workflow.md`. The Viewer only displays — it never repairs.
- Display suppression (§7) and the conspicuous markers (§8) are **Viewer rendering rules, not validator checks**.

## 4. Structure: the split inspector (variant A)

**Ship variant A, the split inspector** — tree left, deep node detail right (hierarchy-first).

Rejected alternatives, recorded so they are not re-proposed:

- **B — metric-table-first comparison ledger** (topology demoted to a `parents` column): rejected.
- **C — git-graph branch lanes** (time-first): rejected.
- **Rich-only**: rejected — the refresh/selection/pane event loop would be hand-rolled, rebuilding what Textual provides.

The prototype's variant switching (`1`/`2`/`3`, `←`/`→`) was its reaction mechanism only; it is not part of the shipped app.

### Minimum display set (all four views)

1. **Topology** — the Experiment Tree as a DAG with multi-parent nodes, **status coloring**, and **Hypothesis labels** on nodes.
2. **Node detail** — Hypothesis, Frozen Config, metrics, the **Code Snapshot** anchor (`code_ref`: git commit anchor + dirty flag + patch reference), and the single `analysis` field — no separate notes field.
3. **Comparison table** — side-by-side metrics of selected nodes (rendering rules: §7).
4. **Hypothesis annotations** — visible in **both** topology and detail.

Run logs and the parent–child config diff were validated by the prototype and are rendered: the config diff with the omission rule (§6), logs/artifacts lazy-loaded on node detail (§3, §5).

### Bindings (all read-only)

| Key | Action |
|---|---|
| `p` | lineage focus (locked) — toggle collapse to the selected node's ancestors + descendants |
| `r` | refresh — re-scan the store, report elapsed ms |
| `f` | fold / unfold |
| `c` | comparisons — open the Comparison records screen |
| `/` | search all nodes by ID, title, or status, including folded and out-of-focus nodes; Enter reveals and selects |
| `v` | browse and search all Findings; Enter jumps to a matching node, when available |
| `Ctrl+Y` | copy the selected node ID or exact Finding from its lookup screen |
| `g` | open the complete Experiment Graph in the default browser |
| `enter` | select node |
| `q` | quit |

### Browser graph canvas

`g` opens a self-contained, offline HTML snapshot of the current store in the default browser. The graph includes **all** stored nodes (including abandoned and folded nodes) and all known parent edges, with a detail panel. Drag the background to pan, scroll to zoom, and drag cards to rearrange the visual layout. Search jumps to a node; **Fit** frames all nodes; **Reset layout** discards manual positioning. Refresh in the TUI and press `g` again for an updated snapshot. The graph neither edits edges nor stores node positions. The Viewer writes only a temporary HTML file **outside the project**, removed when it exits; no server, network access, or export artifact is required.

## 5. Node detail

Render for the selected node:

- Id, title, status (status-colored), derived kind (§6), seed + `seed_semantics`, **Data Identity** (the **Dataset Version** id, or the `identity undeclared` marker — §8), and the **Primary Metric** declaration (`name` + `direction`) with its value.
- **Hypothesis** (from the Frozen Config).
- Show the recorded Decision reference and, for an `abandoned` node, its `abandoned_reason` when present.
- **`derivation` prose** — mandatory when `parents` is non-empty; on merge nodes it doubles as the merge-resolution record.
- The **Frozen Config** in full.
- The **parent–child config diff**, derived by comparing Frozen Config files, **omitting `hypothesis` and `parents`** (§6).
- **Metrics** — the flat map copied into the node record: mark the primary; color `gate.*` outcomes (a breach is conspicuous, the run is still `done`); label spread/interval keys with their **Uncertainty Axis** or the `axis undeclared` marker (§8).
- **`code_ref`** — git commit anchor sha + dirty flag + patch reference (`patch.diff` present only when the tree was dirty; `store.md`).
- The single **`analysis`** field — the agent's mutable prose; there is no separate notes field.
- Advisory Findings touching the node (e.g. a fingerprint twin, missing primary key) render conspicuously.
- **Lazy:** `runs/<id>/` logs and artifacts load only here (§3).

## 6. Topology rendering

### Status and multi-parent

- **Status coloring across the six lifecycle statuses:** `planned` / `running` / `done` / `failed` / `abandoned` / `pruned` — each visually distinct (exact palette is an implementation detail). Hypothesis labels on nodes.
- **Multi-parent nodes render via the built-in Tree widget + multi-parent cross-reference labels.** Textual has **no arbitrary-DAG widget**; **no third-party graph dependency** at personal scale. The prototype confirmed Tree + labels sufficient. A merge node's `derivation` prose is shown in detail (§5).

### Derived node kind (computed, never stored)

Fixed priority chain, first match wins:

1. `draft` — no parents.
2. `merge` — multiple parents, **always**.
3. `debug` — parent failed.
4. `replication` — test below.
5. `improve` — otherwise.

**Replication test:** a node is a **Replication** when it has a **single parent** and its **execution-relevant config subtree** differs from that parent's **only in `seed`** (or not at all). The execution-relevant subtree is `entrypoint`, `seed`, `data`, `hyperparams`, `primary_metric`, `env` — **excluding `hypothesis` and `parents`**, which are required config fields and necessarily differ between parent and child. **Fingerprint equality is the special case** where the seed is unchanged. The validator uses this same corrected test (`store.md`).

Priority rationale: **multi-parent wins over replication** — folding replication chains would otherwise make merge nodes disappear; **`debug` outranks `replication`** — re-seeding after a failure is debugging, not variance measurement.

### Folding

- **Default folding:** `abandoned` nodes fold by default; **replication chains fold by default, including seed families**. Show the hidden count (and how many are abandoned) next to the `f` shortcut. `f` toggles fold/unfold.
- **Multi-parent nodes are NEVER folded away.**
- Folding groups seed-only variants regardless of `seed_semantics` — **independence is not a folding rule**. Only `seed_semantics: init` yields **independent replicates** for the evidence floor and display suppression (§7; `contract.md`).
- The family head row carries a **fold summary** of the folded family (replicate count + primary-value range; prototype fidelity also annotates the independent count and warns when the family mixes non-`init` axes).

### Row content

Each tree row: **id + depth badge + kind + primary value + fold summary + title**. Tree-pane width and title-truncation behaviour are **implementation layout details**, not protocol rules.

## 7. Derived lineage renderings

All derived, never stored:

- **Ancestry breadcrumb** — pinned above the detail pane: **every derivation path** from a root to the selected node, each step carrying its **Primary Metric value**, so the metric trajectory down a lineage reads in one line. A merge node shows **all** its paths.
- **Depth badge + ★ longest path** — a depth badge on every tree row (`d0`, `d1`, …) and a **★** on the longest path, with the path named in the topology header. **"Furthest" = depth** (the longest derivation chain) — not the largest Primary-Metric improvement.
- **Lineage focus (`p`)** — the tree collapses to the selected node's **ancestors + descendants**; everything else is hidden.
- **Config diff omission** — the parent–child config diff must **omit `hypothesis` and `parents`**: they always differ between parent and child and are pure noise.

## 8. Comparison rendering

### Comparison table

- **Exact-key alignment** — only exactly-equal metric keys share a column. A node missing a key shows **`—`** — **never silently dropped, never substituted** from another split/panel. Omitted keys (the null→omit rule, `contract.md`) are explained by **support-count diagnostics** (`*.n`, `*.groups`), so the `—` is not mysterious.
- **Data Identity mismatch is conspicuous, never refused** — a warning in the **table header and the comparison header**. Identity is compared by the **Dataset Version id string** (`<slug>-v<N>`) — **string equality, no hash recomputation at read time**. Cross-library comparison can itself be the research question: make incomparability conspicuous, not forbidden.
- **Differing Primary Metric declarations** — the table still aligns equal keys, but the view **must not present a single "better" verdict** for that pair; it presents them side by side and says so.
- A node missing its declared primary key stays `done`, is **excluded from ranking**, and shows `—` (advisory Finding).
- Use **DataTable** for the table (§10).

### Derived aggregates (never stored)

- Per-sample **values listed + mean + range(min–max)** — the mandatory evidence floor. No arithmetic is stored in Comparison records; mean, range, delta, and primary values are **derived by the Viewer from the sample's node records**.
- `std` / CI keys may appear as optional **Diagnostic Metrics**; when shown, their **Uncertainty Axis label must travel with them** (§9).

### Display suppression (Viewer-only derived rendering)

- A derived **"beats range"** annotation is **suppressed unless BOTH compared sides have ≥2 independent replicates**; show `range test n/a (init n=1 vs 3)` instead. At n=1 the range is 0, so `delta > range` would pass vacuously.
- When both sides qualify, the range used is the **larger of the two** (conservative).
- The agent's recorded **`claim` remains the authority** — a derived annotation can never contradict a recorded `unconfirmed`.
- The range annotation is **Viewer-only**. The validator checks sample eligibility and independent replicate counts, not delta versus range (see [store.md](store.md#97-validator-checklist)).

### Current best

- **"Current best" is derived, never stored, and shown WITH its Comparable Set definition** — same **Primary Metric** key + same **Data Identity** + `done` — not as a bare node id. The agent computes it for the BDP (`workflow.md`); the Viewer renders the same derivation.
- A current-best node that **breached a Gate** (`gate.*` = 0) carries a **conspicuous derived ⚠ gate marker** here and in the BDP presentation: **ranking is unchanged** (gate failure does not affect `done`), the marker is derived, **never stored**.

### Comparison records

- The cross-branch relation is the **Comparison** — a persisted, agent-authored, **non-edge** record `cNNN-slug` carrying `question`, `verdict`, `sample` (the node-id list actually counted per compared node), and `claim` (`confirmed` / `unconfirmed`), with optional `decisions` refs. The human's choice lives only in the **Decision** record (`workflow.md`).
- The Viewer renders these records (`c` opens the comparison screen): question, verdict, sample sizes, claim, the derived aggregates above, and the identity/primary warnings. A Comparison serves a Branch Decision Point and is **not** a Derivation Edge.
- **Forest-plot TUI analogue** (diff point + range bar + zero marker, one panel per reference) — validated by the prototype and **worth keeping**; it is a **fidelity reference, not a mandate**.

## 9. Conspicuous markers

Both follow the philosophy *conspicuous, not forbidden*; the Viewer never refuses to render (§3).

- **`axis undeclared`** — a spread/interval diagnostic key (e.g. `*.sd`, `*.ci95_low/high`) with **no matching `uncertainty_axes` declaration** gets a conspicuous **"axis undeclared"** marker; **never a suffix guess**. The carrier is the optional top-level `uncertainty_axes` field in the Frozen Config (`contract.md`): a map of metric key → free short lowercase axis label; keys may be **exact or simple `*` globs** (fnmatch), **most-specific match wins**. Common axes (`item` / `init` / `subset` / `fold`) are guidance, not a closed enum. The validator checks only the field's well-formedness, not key matching (a declared glob may legitimately match nothing under null→omit); **the Viewer's marker is the enforcement surface** for undeclared spread keys.
- **`identity undeclared`** — a node without a `data.dataset` ref has no declared **Data Identity**: it is **excluded from the Comparable Set / ranking (unranked)** and shown with a conspicuous **"identity undeclared"** marker. This is an advisory Finding, **never a write refusal**.
- **Staleness is derived, never a stored flag:** a node whose Dataset Version has been superseded (the registry's `supersedes` lineage, `store.md`) is shown as stale. Mark, don't rewrite — old nodes keep their original identity.

## 10. Technology constraints

- **Textual read-only app.** Verified: **textual 8.2.8** supports **Python 3.14 + Windows** (rich 15.0.0 likewise). **Dependency surface: stdlib + PyYAML + Textual** — nothing else.
- **Avoid translucent modals** — open Python 3.14 memory-growth bug under incremental GC (textual#6738, reported on 8.2.8).
- **Windows Terminal + a Cascadia font** — legacy Consolas lacks box glyphs (textual#3110). Cascadia lacks CJK glyphs too: Windows Terminal's font fallback displays Chinese, but alignment may vary; **Sarasa Gothic / Sarasa Term SC** is recommended for aligned CJK + box glyphs. Terminal environment, not code.
- **Topology via the built-in Tree widget + cross-reference labels** (§6); no arbitrary-DAG widget exists, no third-party graph dependency.
- **DataTable** (fixed rows/columns, cursors) fits the comparison table; detail pane via Static / RichLog / Markdown; split panels via horizontal/vertical/grid layouts (`fr` units, dock). **No built-in resizable splitter.**
- The Viewer **imports the validator module** (§3) — the validator itself stays stdlib + PyYAML (`store.md`).

## 11. Out of scope

- **Viewer export / sharing** — no export demand surfaced; the authority is already plain-text and diff-able; personal single-user scope carries no sharing requirement.
- **Interactive branch decisions in the Viewer** (§1).
- **A persistent derived index** (§3).
- **A daemon / file watching / auto-refresh** (§2).
