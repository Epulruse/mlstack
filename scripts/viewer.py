"""Read-only Experiment Tree Viewer — spec §9 (variant A: split inspector).

The Viewer is a lens, the agent is the pen (§9.1): this app only READS the file
authority (experiments/*/node.yaml + config.yaml, comparisons/, datasets/) and
renders derived views. It never writes to the store, never refuses to render
(even with blocking Findings), and keeps no persistent index.

Run from repo root:
    python scripts/viewer.py [--root PATH]      # --root defaults to cwd

Bindings: p lineage focus · r refresh (re-scan, reports ms) · f fold/unfold ·
c comparison screen · enter select · q quit.

Technology (§9.9): Textual, built-in Tree + multi-parent cross-reference labels,
DataTable for tables, opaque screens only (no translucent modals, textual#6738).
Dependency envelope: stdlib + PyYAML + Textual.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Static, Tree

# Fixed interface of scripts/validate.py (§9.8: import the same validator module,
# never shell out). Both scripts live in scripts/, so this import works when the
# viewer is invoked as `python scripts/viewer.py` from repo root.
from validate import scan, Finding, BLOCKING, ADVISORY

# §3/§9.8: CSafeLoader when available, falling back to SafeLoader; never the
# full Loader. Both are safe loaders — the rule is about the injection surface.
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

STATUS_COLOR = {
    "planned": "bright_black",
    "running": "yellow",
    "done": "green",
    "failed": "red",
    "abandoned": "bright_black",
    "pruned": "magenta",
}

# §4.7: the execution-relevant config subtree for the replication test.
# hypothesis/parents are required fields that necessarily differ — excluded.
EXEC_RELEVANT = ("entrypoint", "seed", "data", "hyperparams", "primary_metric", "env")

# §9.7: spread/interval diagnostic keys are DETECTED by these shapes; their
# Uncertainty Axis label comes ONLY from the uncertainty_axes declaration —
# never a suffix guess.
SPREAD_SUFFIXES = (".sd", ".std", ".ci95_low", ".ci95_high", ".ci_low", ".ci_high")


def fmt(v) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.4f}"
    return str(v)


def _flat(d, prefix=""):
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(_flat(v, f"{prefix}{k}."))
    else:
        out[prefix[:-1]] = d
    return out


def is_spread_key(key: str) -> bool:
    return key.endswith(SPREAD_SUFFIXES)


def axis_for(config: dict, key: str) -> str | None:
    """Uncertainty Axis label from the declaration (§2/§5/§9.7).

    Exact-or-* glob (fnmatch), most-specific match wins: an exact key beats any
    glob; among globs, more literal characters win. Returns None when nothing
    matches — the caller renders the conspicuous 'axis undeclared' marker.
    """
    axes = config.get("uncertainty_axes")
    if not isinstance(axes, dict):
        return None
    exact = axes.get(key)
    if isinstance(exact, str) and exact:
        return exact
    globs = [
        (pat, label)
        for pat, label in axes.items()
        if isinstance(pat, str) and isinstance(label, str) and label
        and "*" in pat and fnmatch.fnmatchcase(key, pat)
    ]
    if not globs:
        return None
    globs.sort(key=lambda pl: (-len(pl[0].replace("*", "")), pl[0]))
    return globs[0][1]


@dataclass
class Node:
    id: str
    title: str
    status: str
    config: dict
    record: dict
    dir: Path

    @property
    def parents(self) -> list:
        return self.config.get("parents") or []

    @property
    def hypothesis(self) -> str:
        return self.config.get("hypothesis", "") or ""

    @property
    def metrics(self) -> dict:
        return self.record.get("metrics") or {}

    @property
    def primary(self) -> tuple:
        pm = self.config.get("primary_metric") or {}
        return pm.get("name"), pm.get("direction")

    @property
    def primary_value(self):
        name, _ = self.primary
        return self.metrics.get(name)

    @property
    def identity(self) -> str | None:
        # §7 (spec-final): Data Identity = the data.dataset Dataset Version id
        # string, compared by string equality. None = 'identity undeclared'.
        return (self.config.get("data") or {}).get("dataset")

    @property
    def seed_semantics(self) -> str:
        return (self.config.get("hyperparams") or {}).get("seed_semantics", "?")

    @property
    def seed(self):
        return self.config.get("seed")

    @property
    def dirty(self) -> bool:
        return bool((self.record.get("code_ref") or {}).get("dirty"))

    @property
    def derivation(self) -> str:
        return self.record.get("derivation", "") or ""

    @property
    def analysis(self) -> str:
        return self.record.get("analysis", "") or ""

    @property
    def fingerprint(self) -> str:
        return self.record.get("fingerprint", "") or ""

    @property
    def gates(self) -> dict:
        return {k: v for k, v in self.metrics.items() if k.startswith("gate.")}

    @property
    def gate_breached(self) -> bool:
        return any(v == 0 for v in self.gates.values())


@dataclass
class Store:
    root: Path
    nodes: dict[str, Node] = field(default_factory=dict)
    comparisons: list[dict] = field(default_factory=list)
    datasets: dict[str, dict] = field(default_factory=dict)
    errors: list[tuple[str, str]] = field(default_factory=list)
    scan_ms: float = 0.0
    children: dict[str, list[str]] = field(default_factory=dict)
    kind: dict[str, str] = field(default_factory=dict)
    collisions: dict[str, list[str]] = field(default_factory=dict)
    depths: dict[str, int] = field(default_factory=dict)
    superseded_by: dict[str, str] = field(default_factory=dict)

    def ordered(self) -> list[Node]:
        return [self.nodes[k] for k in sorted(self.nodes)]

    def config_diff(self, nid: str, parent: str) -> list[tuple]:
        a, b = _flat(self.nodes[parent].config), _flat(self.nodes[nid].config)
        keys = sorted(set(a) | set(b))
        return [(k, a.get(k, "—"), b.get(k, "—")) for k in keys if a.get(k) != b.get(k)]

    def family(self, nid: str) -> tuple[str, list[str]]:
        """Replication family: walk up while kind==replication, then collect
        replication descendants (seed families fold together, §9.5)."""
        head = nid
        while True:
            n = self.nodes[head]
            if self.kind.get(head) == "replication" and len(n.parents) == 1:
                head = n.parents[0]
            else:
                break
        members = [head]
        stack = [head]
        while stack:
            cur = stack.pop()
            for c in self.children.get(cur, []):
                if self.kind.get(c) == "replication" and len(self.nodes[c].parents) == 1:
                    members.append(c)
                    stack.append(c)
        return head, sorted(members)

    def comparable_sets(self) -> dict:
        """§6.8: same Primary Metric key + same Data Identity + done, with the
        primary value actually recorded. Identity-undeclared nodes are unranked."""
        sets: dict[tuple, list[Node]] = {}
        for n in self.ordered():
            if n.status != "done":
                continue
            name, _ = n.primary
            if name is None or n.primary_value is None or n.identity is None:
                continue
            sets.setdefault((name, n.identity), []).append(n)
        return sets

    def current_best(self, name: str, identity: str):
        grp = self.comparable_sets().get((name, identity), [])
        if not grp:
            return None, []
        direction = grp[0].primary[1]
        best = (min if direction == "minimize" else max)(grp, key=lambda n: n.primary_value)
        return best, grp

    def independent_replicates(self, ids) -> list[str]:
        # §6.3/§10.7 machine definition (same as validate.py): independent
        # replicate = replication-kind node with seed_semantics init. The
        # family root is not itself a replicate.
        return [i for i in ids
                if i in self.nodes and self.kind.get(i) == "replication"
                and self.nodes[i].seed_semantics == "init"]

    def aggregates(self, ids, key=None):
        vals = []
        for i in ids:
            n = self.nodes.get(i)
            if n is None:
                continue
            k = key or n.primary[0]
            v = n.metrics.get(k)
            if v is not None:
                vals.append((i, v))
        if not vals:
            return None
        nums = [v for _, v in vals]
        return dict(values=vals, mean=sum(nums) / len(nums),
                    lo=min(nums), hi=max(nums), range=max(nums) - min(nums), n=len(nums))

    def ancestry_paths(self, nid: str) -> list[list[str]]:
        n = self.nodes.get(nid)
        ps = [p for p in (n.parents if n else []) if p in self.nodes]
        if not ps:
            return [[nid]]
        return [path + [nid] for p in ps for path in self.ancestry_paths(p)]

    def longest_path(self) -> list[str]:
        if not self.nodes:
            return []
        deepest = max(self.nodes, key=lambda k: (self.depths[k], k))
        return max(self.ancestry_paths(deepest), key=len)

    def latest_identity(self, identity: str) -> str:
        """Follow the registry supersedes chain (§7: staleness derived)."""
        cur, seen = identity, set()
        while cur in self.superseded_by and cur not in seen:
            seen.add(cur)
            cur = self.superseded_by[cur]
        return cur


def _read_yaml(path: Path, errors: list, label: str):
    if not path.exists():
        errors.append((label, f"missing {path.name}"))
        return None
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=LOADER)
    except Exception as exc:  # parse failure: render what we can, show the error
        errors.append((label, f"{path.name}: {exc}"))
        return None


def scan_store(root: Path) -> Store:
    """Launch scan (§9.8): experiments/*/node.yaml + config.yaml (parents and
    hypothesis live only in config), comparisons/, datasets/ registry.
    runs/ is NEVER touched here — logs/artifacts lazy-load on node detail."""
    t0 = time.perf_counter()
    store = Store(root=root)
    exp = root / "experiments"
    if exp.is_dir():
        for d in sorted(exp.iterdir()):
            if not d.is_dir():
                continue
            cfg = _read_yaml(d / "config.yaml", store.errors, d.name)
            rec = _read_yaml(d / "node.yaml", store.errors, d.name)
            if cfg is None and rec is None:
                continue
            cfg = cfg if isinstance(cfg, dict) else {}
            rec = rec if isinstance(rec, dict) else {}
            nid = rec.get("id", d.name)
            store.nodes[nid] = Node(
                id=nid, title=rec.get("title", nid),
                status=rec.get("status", "planned"),
                config=cfg, record=rec, dir=d)
    cmp_dir = root / "comparisons"
    if cmp_dir.is_dir():
        for p in sorted(cmp_dir.glob("*.yaml")):
            c = _read_yaml(p, store.errors, p.stem)
            if isinstance(c, dict):
                store.comparisons.append(c)
    ds_dir = root / "datasets"
    if ds_dir.is_dir():
        for p in sorted(ds_dir.glob("*.yaml")):
            r = _read_yaml(p, store.errors, p.stem)
            if isinstance(r, dict):
                name, ver = r.get("name"), r.get("version")
                rid = f"{name}-v{ver}" if name and ver is not None else p.stem
                store.datasets[rid] = r
    store.scan_ms = (time.perf_counter() - t0) * 1000

    # Everything below is derived, never stored (§4.7).
    for nid, n in store.nodes.items():
        store.children.setdefault(nid, [])
        for p in n.parents:
            store.children.setdefault(p, []).append(nid)
        if n.fingerprint:
            store.collisions.setdefault(n.fingerprint, []).append(nid)
    store.collisions = {f: ids for f, ids in store.collisions.items() if len(ids) > 1}

    for nid, n in store.nodes.items():
        if not n.parents:
            k = "draft"
        elif len(n.parents) > 1:
            k = "merge"  # multi-parent wins over replication; never folded
        elif any(store.nodes[p].status == "failed" for p in n.parents if p in store.nodes):
            k = "debug"
        elif len(n.parents) == 1 and n.parents[0] in store.nodes:
            p = n.parents[0]
            diff = {row[0] for row in store.config_diff(nid, p)
                    if row[0].split(".")[0] in EXEC_RELEVANT}
            same_fp = bool(n.fingerprint) and n.fingerprint == store.nodes[p].fingerprint
            k = "replication" if (diff <= {"seed"} or same_fp) else "improve"
        else:
            k = "improve"
        store.kind[nid] = k

    cache: dict[str, int] = {}

    def depth(nid: str) -> int:
        if nid in cache:
            return cache[nid]
        n = store.nodes.get(nid)
        ps = [p for p in (n.parents if n else []) if p in store.nodes]
        d = 0 if not ps else 1 + max(depth(p) for p in ps)
        cache[nid] = d
        return d

    for nid in store.nodes:
        store.depths[nid] = depth(nid)

    for rid, r in store.datasets.items():
        sup = r.get("supersedes")
        if isinstance(sup, str) and sup:
            store.superseded_by[sup] = rid
    return store


def folded_view(store: Store, fold: bool):
    """Topology rows (§9.5): abandoned + replication chains (incl. seed families)
    fold by default; multi-parent nodes are NEVER folded away."""
    rows = []
    skipped: set[str] = set()
    if fold:
        for nid, n in store.nodes.items():
            if n.status == "abandoned":
                skipped.add(nid)
        for nid, n in store.nodes.items():
            if store.kind.get(nid) == "replication" and len(n.parents) == 1:
                head, members = store.family(nid)
                if len(members) > 1:
                    skipped.update(m for m in members if m != head)
    for n in store.ordered():
        if n.id in skipped:
            continue
        extra = ""
        if fold and store.kind.get(n.id) != "replication":
            fam_head, members = store.family(n.id)
            if fam_head == n.id and len(members) > 1:
                reps = [m for m in members if m != n.id]
                init = store.independent_replicates(reps)
                agg = store.aggregates([n.id] + reps)
                axes = {store.nodes[m].seed_semantics for m in reps}
                warn = "" if axes == {"init"} else f" ⚠axis={','.join(sorted(axes - {'init'}))}"
                extra = (f" +{len(reps)} rep [{agg['lo']:.4f}–{agg['hi']:.4f}]{warn}"
                         if agg else f" +{len(reps)} rep")
                if len(init) != len(reps):
                    extra += f" ({len(init)} independent)"
        rows.append((n, extra))
    return rows, skipped


def run_validate(root: Path) -> tuple[list[Finding], str | None]:
    """§9.8: Findings at launch via the imported validator. A validator failure
    is surfaced, never fatal — the Viewer never refuses to render."""
    try:
        findings = scan(root)
        return list(findings or []), None
    except Exception as exc:
        return [], f"{type(exc).__name__}: {exc}"


# --- derived renderings ---------------------------------------------------------

def banner_text(store: Store, findings: list[Finding], validator_error: str | None,
                fold: bool, refresh_ms: float | None = None) -> Text:
    t = Text()
    head = (f"refresh {refresh_ms:.0f} ms" if refresh_ms is not None
            else f"launch scan {store.scan_ms:.0f} ms")
    t.append(f"{head} · {len(store.nodes)} nodes · {len(store.comparisons)} comparisons"
             f" · fold {'ON' if fold else 'OFF'} · read-only lens\n", style="bold")
    if validator_error:
        t.append(f"⚠ validator scan failed: {validator_error}\n", style="red bold")
    blocking = [f for f in findings if f.severity == BLOCKING]
    advisory = [f for f in findings if f.severity == ADVISORY]
    other = [f for f in findings if f.severity not in (BLOCKING, ADVISORY)]
    if blocking:
        t.append(f"⚠ BLOCKING FINDINGS ({len(blocking)}) — workflow loop halted until "
                 "repaired; the Viewer still renders\n", style="red bold")
        for f in blocking[:6]:
            t.append(f"  {f.record_id}: {f.rule} — {f.detail}\n", style="red")
        if len(blocking) > 6:
            t.append(f"  … +{len(blocking) - 6} more (python scripts/validate.py)\n", style="red")
    if advisory:
        t.append(f"ADVISORY FINDINGS ({len(advisory)}) — surfaced at the next "
                 "Branch Decision Point, never blocking\n", style="yellow bold")
        for f in advisory[:6]:
            t.append(f"  {f.record_id}: {f.rule} — {f.detail}\n", style="yellow")
        if len(advisory) > 6:
            t.append(f"  … +{len(advisory) - 6} more (python scripts/validate.py)\n",
                     style="yellow")
    for f in other[:4]:
        t.append(f"  {f.record_id}: {f.rule} ({f.severity}) — {f.detail}\n", style="yellow")
    if not findings and not validator_error:
        t.append("findings: none reported by the validator\n", style="dim")
    for label, err in store.errors[:4]:
        t.append(f"⚠ unreadable record {label}: {err}\n", style="red bold")
    if len(store.errors) > 4:
        t.append(f"  … +{len(store.errors) - 4} more unreadable records\n", style="red")
    return t


def topo_title(store: Store, fold: bool) -> Text:
    t = Text("TOPOLOGY  ", style="bold")
    lp = store.longest_path()
    if lp:
        t.append(f"longest path ({len(lp)}): "
                 + " → ".join(i.split("-")[0] for i in lp), style="cyan")
    else:
        t.append("no nodes", style="dim")
    t.append(f"  · fold {'ON' if fold else 'OFF'}", style="dim")
    return t


def breadcrumb_text(store: Store, nid: str) -> Text:
    """§9.4: every root→selected derivation path, each step's primary value;
    a merge node shows all its paths."""
    t = Text("ANCESTRY  ", style="bold")
    t.append(f"depth {store.depths.get(nid, 0)}  ", style="blue")
    if nid in set(store.longest_path()):
        t.append("★ on longest path  ", style="yellow")
    paths = store.ancestry_paths(nid)
    for i, p in enumerate(paths):
        if i:
            t.append("\n    ")
        for j, step in enumerate(p):
            if j:
                t.append(" → ", style="dim")
            style = "bold reverse" if step == nid else ""
            t.append(step.split("-")[0], style=style)
            t.append(f" {fmt(store.nodes[step].primary_value)}", style="green")
    if len(paths) > 1:
        t.append(f"\n({len(paths)} derivation paths — merge)", style="yellow")
    return t


def detail_text(store: Store, n: Node) -> Text:
    t = Text()
    t.append(f"{n.id}\n", style="bold cyan")
    t.append(f"{n.title}\n", style="bold")
    t.append("status ")
    t.append(f"{n.status}", style=STATUS_COLOR.get(n.status, "white"))
    t.append(f"   kind {store.kind.get(n.id, '?')} (derived)"
             f"   seed {n.seed} [{n.seed_semantics}]\n")
    if n.identity is None:
        t.append("⚠ identity undeclared — no data.dataset ref; unranked, "
                 "outside every Comparable Set\n", style="yellow bold")
    else:
        t.append(f"data identity {n.identity}\n", style="cyan")
        latest = store.latest_identity(n.identity)
        if latest != n.identity:
            t.append(f"⚠ identity superseded by {latest} (derived from registry "
                     "supersedes) — stale, never rewritten\n", style="yellow")
    name, direction = n.primary
    t.append(f"primary {name} ({direction}) = ", style="bold")
    if n.primary_value is None and n.status == "done":
        t.append("— (missing primary key: done, unranked, advisory)\n", style="yellow bold")
    else:
        t.append(f"{fmt(n.primary_value)}\n", style="green bold")
    cr = n.record.get("code_ref") or {}
    t.append(f"code_ref {cr.get('sha', '?')}")
    if n.dirty:
        patch = cr.get("patch", "patch.diff")
        present = (n.dir / patch).exists() if isinstance(patch, str) else False
        t.append(f"  DIRTY + {patch}"
                 + ("" if present else " (MISSING)") + "\n", style="yellow bold")
    else:
        t.append("  clean\n")
    for fp, group in store.collisions.items():
        if n.id in group:
            others = [g for g in group if g != n.id]
            t.append(f"⚠ fingerprint twin of {', '.join(others)} — advisory, "
                     "surfaced not refused\n", style="yellow")

    t.append("\nHYPOTHESIS\n", style="bold underline")
    t.append(n.hypothesis.strip() + "\n")
    if n.derivation:
        t.append("\nDERIVATION\n", style="bold underline")
        t.append(n.derivation.strip() + "\n")

    t.append("\nFROZEN CONFIG (as authored)\n", style="bold underline")
    try:
        t.append(n.dir.joinpath("config.yaml").read_text(encoding="utf-8"), style="dim")
    except Exception:
        for k, v in _flat(n.config).items():
            t.append(f"  {k}: {v}\n", style="dim")

    if n.parents:
        for p in n.parents:
            if p not in store.nodes:
                continue
            t.append(f"\nCONFIG DIFF vs {p}", style="bold underline")
            t.append("  (hypothesis/parents omitted — always differ)\n", style="dim")
            rows = [(k, a, b) for k, a, b in store.config_diff(n.id, p)
                    if k.split(".")[0] not in ("hypothesis", "parents")]
            if not rows:
                t.append("  (execution-relevant config identical)\n", style="dim")
            for k, a, b in rows:
                t.append(f"  {k}: {a} → {b}\n")
        if len(n.parents) > 1:
            t.append("  (multi-parent: influence, not inheritance)\n", style="dim")

    t.append("\nMETRICS\n", style="bold underline")
    if not n.metrics:
        t.append("  (none — no metrics.json was written)\n", style="dim")
    for k, v in n.metrics.items():
        mark = " ◀ primary" if k == name else ""
        style = "green bold" if k == name else ""
        if k.startswith("gate."):
            style = "green" if v else "red bold"
        t.append(f"  {k}: {fmt(v)}{mark}\n", style=style)
        if is_spread_key(k):
            ax = axis_for(n.config, k)
            if ax:
                t.append(f"      Uncertainty Axis: {ax} (declared)\n", style="cyan")
            else:
                t.append("      ⚠ axis undeclared — no matching uncertainty_axes "
                         "entry (never suffix-guessed)\n", style="yellow bold")
        elif k.endswith((".n", ".groups")):
            t.append("      (support count — explains — gaps)\n", style="dim")
    if n.gate_breached:
        t.append("  ⚠ gate breach — run is still done; threshold stays frozen\n",
                 style="red bold")

    if n.analysis:
        t.append("\nANALYSIS\n", style="bold underline")
        t.append(n.analysis.strip() + "\n")

    # Lazy loading (§9.8): runs/ is read ONLY here, never in the launch scan.
    out = store.root / (n.record.get("out_dir") or f"runs/{n.id}")
    t.append("\nRUN OUTPUT (lazy-loaded from gitignored runs/)\n", style="bold underline")
    log = out / "run.log"
    if log.exists():
        try:
            tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-6:]
            for ln in tail:
                t.append(f"  {ln}\n", style="dim")
        except Exception as exc:
            t.append(f"  run.log unreadable: {exc}\n", style="red")
    else:
        t.append("  run.log: (absent)\n", style="dim")
    err = out / "run.err.log"
    if err.exists():
        try:
            body = err.read_text(encoding="utf-8", errors="replace").strip()
            if body:
                t.append("  stderr: " + body[:200] + "\n", style="red")
        except Exception:
            pass
    art = out / "artifacts"
    if art.is_dir():
        names = sorted(p.name for p in art.iterdir())
        t.append("  artifacts/: " + (", ".join(names) if names else "(empty)") + "\n")
    else:
        t.append("  artifacts/: (no directory)\n", style="dim")
    mj = out / "metrics.json"
    if mj.exists():
        try:
            data = json.loads(mj.read_text(encoding="utf-8"))
            m = data.get("metrics", {}) if isinstance(data, dict) else {}
            t.append(f"  metrics.json (authority): {len(m)} keys\n", style="dim")
            drift = [k for k in set(m) | set(n.metrics) if m.get(k) != n.metrics.get(k)]
            if drift:
                t.append(f"  ⚠ differs from node record copy: {', '.join(sorted(drift))}\n",
                         style="yellow")
        except Exception as exc:
            t.append(f"  ⚠ metrics.json unreadable: {exc}\n", style="yellow bold")
    else:
        t.append("  metrics.json: (absent)\n", style="dim")
    return t


def best_lines(store: Store) -> list[Text]:
    """§6.8/§9.6: current best derived, shown WITH its Comparable Set definition;
    a gate-breached best carries a conspicuous derived ⚠ marker."""
    out = []
    sets = store.comparable_sets()
    if not sets:
        t = Text("current best: none — no ranked Comparable Set ", style="bold")
        t.append("(needs data.dataset identity + recorded primary value + status done)",
                 style="dim")
        out.append(t)
        return out
    for (name, identity), grp in sorted(sets.items()):
        best, _ = store.current_best(name, identity)
        direction = best.primary[1]
        t = Text()
        t.append("current best ", style="bold")
        t.append(f"{best.id}", style="green bold")
        t.append(f" {fmt(best.primary_value)} · Comparable Set = ")
        t.append(f"{name}", style="bold")
        t.append(f" ({direction}) on ")
        t.append(f"{identity}", style="bold")
        t.append(f", status done, {len(grp)} nodes")
        if best.gate_breached:
            t.append("  ⚠ gate breached (derived; ranking unchanged)", style="red bold")
        out.append(t)
    return out


# --- comparison screen (§9.6) ---------------------------------------------------

class ComparisonScreen(Screen):
    """Opaque full screen — no translucent modals (textual#6738)."""

    BINDINGS = [("escape", "app.pop_screen", "back"), ("q", "app.pop_screen", "back")]

    def __init__(self, store: Store, selected: str | None = None):
        super().__init__()
        self.store = store
        self.selected = selected

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="cmp-head")
        yield DataTable(id="cmp-table", cursor_type="row", zebra_stripes=True)
        with VerticalScroll(id="cmp-scroll"):
            yield Static(id="cmp-body")
        yield Footer()

    def on_mount(self) -> None:
        self._render_head()
        self._render_table()
        self._render_body()

    def _table_nodes(self) -> list[Node]:
        ids: set[str] = set()
        for c in self.store.comparisons:
            for i in c.get("nodes") or []:
                if i in self.store.nodes:
                    ids.add(i)
        if self.selected in self.store.nodes:
            ids.add(self.selected)
        return [self.store.nodes[i] for i in sorted(ids)]

    def _render_head(self) -> None:
        t = Text()
        t.append("COMPARISONS — agent-authored records; all arithmetic below is "
                 "DERIVED from the sample's node records\n", style="bold")
        for line in best_lines(self.store):
            t.append_text(line)
            t.append("\n")
        nodes = self._table_nodes()
        declared = {n.identity for n in nodes if n.identity is not None}
        undeclared = [n.id for n in nodes if n.identity is None]
        if len(declared) > 1:
            t.append("⚠ DATA IDENTITY MISMATCH in table: " + " vs ".join(sorted(declared))
                     + " — cross-identity numbers are not comparable (never refused)\n",
                     style="yellow bold")
        if undeclared:
            t.append(f"⚠ identity undeclared on {len(undeclared)} node(s): "
                     + ", ".join(undeclared) + " — unranked\n", style="yellow bold")
        primaries = {n.primary[0] for n in nodes if n.primary[0]}
        if len(primaries) > 1:
            t.append("⚠ DIFFERENT PRIMARY DECLARATIONS: " + " vs ".join(sorted(primaries))
                     + " — no single-axis 'better' verdict is issued\n", style="yellow bold")
        t.append("columns = exactly-equal metric keys only; — = key absent (see *.n / "
                 "*.groups support counts), never substituted from another panel\n",
                 style="dim")
        self.query_one("#cmp-head", Static).update(t)

    def _render_table(self) -> None:
        nodes = self._table_nodes()
        keys = sorted({k for n in nodes for k in n.metrics})
        primaries = sorted({n.primary[0] for n in nodes if n.primary[0]})
        ordered = primaries + [k for k in keys if k not in primaries]
        table = self.query_one("#cmp-table", DataTable)
        table.add_column("node", key="node")
        table.add_column("st", key="st")
        table.add_column("kind", key="kind")
        table.add_column("identity", key="identity")
        table.add_column("parents", key="parents")
        for k in ordered:
            table.add_column(k, key=k)
        for n in nodes:
            name, _ = n.primary
            cells = [n.id, n.status, self.store.kind.get(n.id, "?"),
                     n.identity if n.identity is not None else "⚠ undeclared",
                     ",".join(p.split("-")[0] for p in n.parents) or "—"]
            for k in ordered:
                v = n.metrics.get(k)
                cell = fmt(v)
                if k == name and v is not None:
                    cell = f"[b green]{cell}[/]"
                elif k in primaries and v is not None:
                    cell = f"[cyan]{cell}[/]"
                elif k.startswith("gate.") and v == 0:
                    cell = "[b red]0[/]"
                cells.append(cell)
            table.add_row(*cells, key=n.id)

    def _render_body(self) -> None:
        t = Text()
        if not self.store.comparisons:
            t.append("no comparison records under comparisons/\n", style="dim")
        for c in self.store.comparisons:
            nodes = [self.store.nodes[i] for i in (c.get("nodes") or [])
                     if i in self.store.nodes]
            t.append(f"\n{c.get('id', '?')}  {c.get('title', '')}\n", style="bold cyan")
            claim = c.get("claim", "?")
            t.append(f"claim: {claim}", style="green bold" if claim == "confirmed" else "yellow")
            t.append("  (recorded claim — the authority)\n", style="dim")
            sample = c.get("sample") or {}
            t.append("sample sizes: "
                     + ", ".join(f"{k.split('-')[0]}={len(v)}" for k, v in sample.items())
                     + "\n")
            declared = {n.identity for n in nodes if n.identity is not None}
            undeclared = [n.id for n in nodes if n.identity is None]
            if len(declared) > 1:
                t.append("⚠ DATA IDENTITY MISMATCH: " + " vs ".join(sorted(declared))
                         + " — not ranked against each other\n", style="yellow bold")
            if undeclared:
                t.append("⚠ identity undeclared: " + ", ".join(undeclared)
                         + " — comparability not established\n", style="yellow bold")
            primaries = {n.primary[0] for n in nodes if n.primary[0]}
            if len(primaries) > 1:
                t.append("⚠ DIFFERENT PRIMARY DECLARATIONS: " + " vs ".join(sorted(primaries))
                         + " — side by side only, no single-axis verdict\n", style="yellow bold")
            t.append("question: " + str(c.get("question", "")).strip() + "\n", style="dim")

            common_key = next(iter(primaries)) if len(primaries) == 1 else None
            t.append("\n  per-sample evidence (every value + mean + range — derived)\n",
                     style="bold")
            aggs = {}
            for nid, members in sample.items():
                key = common_key or (self.store.nodes[nid].primary[0]
                                     if nid in self.store.nodes else None)
                agg = self.store.aggregates(members, key)
                if not agg:
                    t.append(f"  {nid:<24} —\n")
                    continue
                aggs[nid] = agg
                ind = self.store.independent_replicates(members)
                vals = " ".join(fmt(v) for _, v in agg["values"])
                t.append(f"  {nid:<24} {vals}   mean {agg['mean']:.4f}  "
                         f"range {agg['lo']:.4f}–{agg['hi']:.4f} ({agg['range']:.4f})  "
                         f"n={agg['n']} ({len(ind)} independent init)\n")
                excluded = [s for s in members if s not in ind]
                if excluded:
                    t.append(f"      excluded from variance: {', '.join(excluded)} "
                             "(seed_semantics != init)\n", style="yellow")

            # Pairwise deltas vs the first compared node, with the display
            # suppression rule (§6.4/§9.6): 'beats range' only when BOTH sides
            # have ≥2 independent replicates; range = larger of the two.
            ref = (c.get("nodes") or [None])[0]
            if common_key and len(aggs) > 1 and ref in aggs:
                t.append(f"\n  Δ vs {ref} — forest-plot analogue, | = zero\n", style="bold")
                deltas = {k: a["mean"] - aggs[ref]["mean"]
                          for k, a in aggs.items() if k != ref}
                scale = max([abs(d) for d in deltas.values()] + [1e-6])
                W = 24
                for k, d in deltas.items():
                    pos = int(round((d / scale) * (W // 2))) + W // 2
                    bar = [" "] * (W + 1)
                    bar[W // 2] = "|"
                    for i in range(min(pos, W // 2), max(pos, W // 2) + 1):
                        if bar[i] == " ":
                            bar[i] = "─"
                    bar[pos] = "●"
                    n_ref = len(self.store.independent_replicates(sample.get(ref, [])))
                    n_oth = len(self.store.independent_replicates(sample.get(k, [])))
                    if n_ref < 2 or n_oth < 2:
                        note = f"range test n/a (init n={n_ref} vs {n_oth})"
                        style = "yellow"
                    else:
                        rng = max(aggs[k]["range"], aggs[ref]["range"])
                        note = ("beats range" if abs(d) > rng else "inside range") \
                            + f" ({rng:.4f})"
                        if claim != "confirmed":
                            note += " [derived — recorded claim stays authority]"
                        style = "green" if abs(d) > rng else "yellow"
                    t.append(f"  {k:<24} {d:+.4f}  {''.join(bar)}  {note}\n", style=style)
            t.append("\nverdict: " + str(c.get("verdict", "")).strip() + "\n")
            if c.get("decisions"):
                t.append("decisions: " + ", ".join(c["decisions"]) + "\n", style="dim")
        self.query_one("#cmp-body", Static).update(t)


# --- the app: variant A split inspector -----------------------------------------

class ViewerApp(App):
    """Tree left, deep node detail right (§9.3). Read-only; no daemon, no watch."""

    CSS = """
    #findings { height: auto; padding: 0 1; background: $boost; }
    #body { height: 1fr; }
    #left { width: 78; border-right: solid $accent; }
    #topo-title { height: 2; background: $boost; padding: 0 1; }
    #tree { height: 1fr; }
    #right { width: 1fr; }
    #breadcrumb { height: auto; min-height: 2; padding: 0 1; background: $boost;
                  border-bottom: solid $accent; }
    #detail-scroll { height: 1fr; padding: 0 1; }
    #cmp-head { height: auto; padding: 0 1; background: $boost; }
    #cmp-table { height: auto; max-height: 16; }
    #cmp-scroll { height: 1fr; }
    #cmp-body { padding: 0 1; }
    """

    BINDINGS = [
        ("p", "focus_lineage", "lineage focus"),
        ("r", "refresh", "refresh"),
        ("f", "fold", "fold/unfold"),
        ("c", "comparisons", "comparisons"),
        ("q", "quit", "quit"),
    ]

    def __init__(self, root: Path):
        super().__init__()
        self.root = root
        self.store = scan_store(root)
        self.findings, self.validator_error = run_validate(root)
        self.fold = True
        self.focus = False
        self.selected: str | None = None
        self.by_id: dict[str, tuple[Node, str]] = {}
        self._tree_nodes: dict[str, object] = {}
        self.longest: set[str] = set()

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        yield Static(id="findings")
        with Horizontal(id="body"):
            with Vertical(id="left"):
                yield Static(id="topo-title")
                yield Tree("Experiment Tree", id="tree")
            with Vertical(id="right"):
                yield Static(id="breadcrumb")
                with VerticalScroll(id="detail-scroll"):
                    yield Static(id="detail")
        yield Footer()

    def on_mount(self) -> None:
        self.title = "Experiment Tree Viewer — read-only lens"
        self.sub_title = str(self.root)
        self._render_all()

    def _render_all(self, refresh_ms: float | None = None) -> None:
        self.query_one("#findings", Static).update(
            banner_text(self.store, self.findings, self.validator_error,
                        self.fold, refresh_ms))
        self.query_one("#topo-title", Static).update(topo_title(self.store, self.fold))
        self.longest = set(self.store.longest_path())
        self._build_tree()
        if self.selected not in self.by_id:
            self.selected = next(iter(self.by_id), None)
        if self.selected:
            self._select(self.selected)
        else:
            self.query_one("#breadcrumb", Static).update(Text(""))
            self.query_one("#detail", Static).update(
                Text(f"No experiment nodes under {self.root / 'experiments'}\n", style="dim"))

    def _build_tree(self) -> None:
        tree = self.query_one("#tree", Tree)
        tree.clear()
        tree.show_root = False
        tree.root.expand()
        rows, _ = folded_view(self.store, self.fold)
        self.by_id = {n.id: (n, extra) for n, extra in rows}
        keep = set(self.by_id)
        if self.focus and self.selected and self.selected in self.store.nodes:
            anc = {i for p in self.store.ancestry_paths(self.selected) for i in p}
            desc: set[str] = set()
            stack = [self.selected]
            while stack:
                cur = stack.pop()
                for ch in self.store.children.get(cur, []):
                    if ch not in desc:
                        desc.add(ch)
                        stack.append(ch)
            keep &= anc | desc
        added: dict[str, object] = {}

        def nearest_visible_ancestor(nid: str) -> str | None:
            for p in self.store.nodes[nid].parents:
                cur = p
                while cur in self.store.nodes:
                    if cur in keep:
                        return cur
                    pp = self.store.nodes[cur].parents
                    cur = pp[0] if pp else None
                if cur is None:
                    continue
            return None

        for nid in sorted(keep):
            n, extra = self.by_id[nid]
            target = nearest_visible_ancestor(nid)
            parent_node = added[target] if target else tree.root
            label = Text()
            label.append("★ " if nid in self.longest else "  ", style="yellow")
            label.append("● ", style=STATUS_COLOR.get(n.status, "white"))
            label.append(f"{nid.split('-')[0]} ", style="bold cyan")
            label.append(f"d{self.store.depths.get(nid, 0)} ", style="blue")
            label.append(f"{self.store.kind.get(nid, '?')[:4]}", style="magenta")
            label.append(f" {fmt(n.primary_value)}")
            if len(n.parents) > 1:
                label.append(" ↖" + ",".join(p.split("-")[0] for p in n.parents),
                             style="yellow")
            if extra:
                label.append(extra, style="cyan")
            if n.identity is None:
                label.append(" ⚠id", style="yellow bold")
            if n.dirty:
                label.append(" ✎", style="yellow")
            if n.gate_breached:
                label.append(" ⚠gate", style="red bold")
            label.append(f" {n.title[:24]}")
            hyp = " ".join(n.hypothesis.split())
            if hyp:
                label.append(f"  {hyp[:30]}", style="dim")
            node = parent_node.add(label, data=nid)
            added[nid] = node
            node.expand()
        self._tree_nodes = added

    def _select(self, nid: str) -> None:
        if nid not in self.store.nodes:
            return
        self.selected = nid
        self.query_one("#breadcrumb", Static).update(breadcrumb_text(self.store, nid))
        self.query_one("#detail", Static).update(detail_text(self.store, self.store.nodes[nid]))

    def select_node(self, nid: str) -> None:
        """Select a node by id (also moves the tree cursor when visible)."""
        if nid not in self.store.nodes:
            return
        self._select(nid)
        tnode = self._tree_nodes.get(nid)
        if tnode is not None:
            self.query_one("#tree", Tree).select_node(tnode)

    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        if event.node.data:
            self._select(event.node.data)

    def action_focus_lineage(self) -> None:
        self.focus = not self.focus
        self._build_tree()
        if self.selected and self.selected in self._tree_nodes:
            self.query_one("#tree", Tree).move_cursor(self._tree_nodes[self.selected])

    def action_fold(self) -> None:
        self.fold = not self.fold
        self._render_all()

    def action_refresh(self) -> None:
        t0 = time.perf_counter()
        self.store = scan_store(self.root)
        self.findings, self.validator_error = run_validate(self.root)
        ms = (time.perf_counter() - t0) * 1000
        self._render_all(refresh_ms=ms)

    def action_comparisons(self) -> None:
        self.push_screen(ComparisonScreen(self.store, self.selected))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Read-only Experiment Tree Viewer (spec §9, split inspector).")
    ap.add_argument("--root", default=".", help="store root (default: cwd)")
    args = ap.parse_args(argv)
    ViewerApp(Path(args.root).resolve()).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
