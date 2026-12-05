"""Read-only Experiment Tree Viewer — spec §9 (variant A: split inspector).

The Viewer is a lens, the agent is the pen (§9.1): this app only READS the file
authority (experiments/*/node.yaml + config.yaml, comparisons/, datasets/) and
renders derived views. It never writes to the store, never refuses to render
(even with blocking Findings), and keeps no persistent index.

Run from repo root:
    python scripts/viewer.py [--root PATH] [--lang {en,zh}]
    # --root defaults to cwd; --lang defaults to auto (system locale: zh if the
    # locale is Chinese, else en). Only the UI chrome is localized — store
    # content, validator diagnostics and machine enums always render verbatim.

Bindings: p lineage focus · r refresh (re-scan, reports ms) · f fold/unfold ·
c comparison screen · enter select · q quit.

Technology (§9.9): Textual, built-in Tree + multi-parent cross-reference labels,
DataTable for tables, opaque screens only (no translucent modals, textual#6738).
Dependency envelope: stdlib + PyYAML + Textual.
"""

from __future__ import annotations

import argparse
import dataclasses
import fnmatch
import json
import os
import sys
import time
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Input, Static, Tree

# Fixed interface of scripts/validate.py (§9.8: import the same validator module,
# never shell out). Both scripts live in scripts/, so this import works when the
# viewer is invoked as `python scripts/viewer.py` from repo root.
from validate import (scan, external_temp, FileSnapshot, Finding, BLOCKING, ADVISORY,
                      finite_readout, init_replicate_key)
from run_receipts import ReceiptError
from viewer_graph import graph_html

# UI localization (chrome only). make_t(lang) -> t(key, **kw); resolve_lang(None)
# auto-detects the system locale. Store content / validator diagnostics / machine
# enums are never translated.
from viewer_i18n import SUPPORTED, detect_lang, make_t, resolve_lang

# Default English translator for helpers called without an explicit one.
EN = make_t("en")

# action -> catalog key for the app's own footer/binding descriptions.
_APP_BINDING_KEYS = {
    "focus_lineage": "bind.lineage",
    "refresh": "bind.refresh",
    "fold": "bind.fold",
    "comparisons": "bind.comparisons",
    "graph": "bind.graph",
    "find_node": "bind.find_node",
    "findings": "bind.findings",
    "quit": "bind.quit",
}


def _localize_bindings(node, tr, mapping: dict[str, str]) -> None:
    """Rewrite the instance binding descriptions in the resolved language.

    Textual builds self._bindings (a BindingsMap) in DOMNode.__init__; the Footer
    reads descriptions from it. Binding is frozen, so replace each matched entry.
    Framework/system bindings not in mapping are left untouched.
    """
    for key, bindings in node._bindings.key_to_bindings.items():
        node._bindings.key_to_bindings[key] = [
            dataclasses.replace(b, description=tr(mapping[b.action]))
            if b.action in mapping else b
            for b in bindings
        ]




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
    files: FileSnapshot = field(default_factory=FileSnapshot)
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
        def config_for(nid):
            return self.nodes[nid].config if nid in self.nodes else {}

        representatives = {}
        for nid in ids:
            node = self.nodes.get(nid)
            if node is not None and node.status in {"done", "pruned"} and finite_readout(node.primary_value):
                key = init_replicate_key(nid, self.kind, config_for)
                if key is not None:
                    representatives.setdefault(key, nid)
        return list(representatives.values())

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


def _read_yaml(files: FileSnapshot, path: Path, errors: list, label: str):
    data, _, error = files.yaml(path)
    if error:
        errors.append((label, error))
    elif not isinstance(data, dict):
        errors.append((label, f"{path.name}: expected mapping"))
    return data if isinstance(data, dict) else None


def scan_store(root: Path, tr=None) -> Store:
    """Read the topology and capture file bytes for validator reuse; never read runs/."""
    t0 = time.perf_counter()
    root = Path(root).resolve()
    store = Store(root=root)
    files = store.files
    for d in files.paths(root / "experiments", "*", directories=True):
        cfg = _read_yaml(files, d / "config.yaml", store.errors, d.name)
        rec = _read_yaml(files, d / "node.yaml", store.errors, d.name)
        if cfg is None and rec is None:
            continue
        cfg, rec = cfg or {}, rec or {}
        nid = rec.get("id")
        if not isinstance(nid, str) or not nid:
            nid = d.name
        try:
            rec = files.node_view(d, rec)
        except (ReceiptError, OSError) as exc:
            store.errors.append((nid, str(exc)))
            rec = {key: rec[key] for key in ("id", "title", "analysis") if key in rec}
            rec["status"] = "receipt-error"
        title, status = rec.get("title"), rec.get("status")
        store.nodes[nid] = Node(id=nid, title=title if isinstance(title, str) else nid,
                                status=status if isinstance(status, str) else "planned",
                                config=cfg, record=rec, dir=d)
    for p in files.paths(root / "comparisons", "*.yaml"):
        c = _read_yaml(files, p, store.errors, p.stem)
        if c is not None:
            store.comparisons.append(c)
    for p in files.paths(root / "datasets", "*.yaml"):
        r = _read_yaml(files, p, store.errors, p.stem)
        if r is not None:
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


def folded_view(store: Store, fold: bool, tr=None):
    """Topology rows (§9.5): abandoned + replication chains (incl. seed families)
    fold by default; multi-parent nodes are NEVER folded away."""
    tr = tr or EN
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
                warn = "" if axes == {"init"} else tr(
                    "fold.axis_warn", axes=",".join(sorted(axes - {"init"})))
                extra = (tr("fold.rep_summary", n=len(reps),
                            lo=f"{agg['lo']:.4f}", hi=f"{agg['hi']:.4f}", warn=warn)
                         if agg else tr("fold.rep_count", n=len(reps)))
                if len(init) != len(reps):
                    extra += tr("fold.independent", n=len(init))
        rows.append((n, extra))
    return rows, skipped


def run_validate(root: Path, files: FileSnapshot) -> tuple[list[Finding], str | None]:
    """§9.8: Findings at launch via the imported validator. A validator failure
    is surfaced, never fatal — the Viewer never refuses to render."""
    try:
        findings = scan(root, files=files)
        return list(findings or []), None
    except Exception as exc:
        return [], f"{type(exc).__name__}: {exc}"


# --- derived renderings ---------------------------------------------------------

def banner_text(store: Store, findings: list[Finding], validator_error: str | None,
                fold: bool, refresh_ms: float | None = None, tr=None, *,
                pending: str | None = None, validation_ms: float | None = None,
                refresh_error: str | None = None) -> Text:
    tr = tr or EN
    t = Text()
    head = (tr("banner.refresh", ms=f"{refresh_ms:.0f}") if refresh_ms is not None
            else tr("banner.launch", ms=f"{store.scan_ms:.0f}"))
    t.append(tr("banner.summary", head=head, nodes=len(store.nodes),
                comparisons=len(store.comparisons),
                fold=tr("fold_on") if fold else tr("fold_off")), style="bold")
    if pending:
        t.append(pending, style="cyan bold")
    elif validation_ms is not None:
        t.append(tr("banner.checked", ms=f"{validation_ms:.0f}"), style="dim")
    if validator_error:
        t.append(tr("banner.validator_failed", error=validator_error), style="red bold")
    if refresh_error:
        t.append(tr("banner.refresh_failed", error=refresh_error), style="red bold")
    blocking = [f for f in findings if f.severity == BLOCKING]
    advisory = [f for f in findings if f.severity == ADVISORY]
    other = [f for f in findings if f.severity not in (BLOCKING, ADVISORY)]
    # Finding.rule / Finding.detail / record_id / severity are agent-facing
    # diagnostics and machine enums — rendered verbatim, never translated.
    if blocking:
        t.append(tr("banner.blocking", n=len(blocking)), style="red bold")
        for f in blocking[:6]:
            t.append(f"  {f.record_id}: {f.rule} — {f.detail}\n", style="red")
        if len(blocking) > 6:
            t.append(tr("banner.more_findings", n=len(blocking) - 6), style="red")
    if advisory:
        t.append(tr("banner.advisory", n=len(advisory)), style="yellow bold")
        for f in advisory[:6]:
            t.append(f"  {f.record_id}: {f.rule} — {f.detail}\n", style="yellow")
        if len(advisory) > 6:
            t.append(tr("banner.more_findings", n=len(advisory) - 6), style="yellow")
    for f in other[:4]:
        t.append(f"  {f.record_id}: {f.rule} ({f.severity}) — {f.detail}\n", style="yellow")
    if not (findings or validator_error or refresh_error or pending):
        t.append(tr("banner.none"), style="dim")
    for label, err in store.errors[:4]:
        t.append(tr("banner.unreadable", label=label, error=err), style="red bold")
    if len(store.errors) > 4:
        t.append(tr("banner.more_unreadable", n=len(store.errors) - 4), style="red")
    return t


def topo_title(store: Store, fold: bool, tr=None, *, skipped=(), filtered=0) -> Text:
    tr = tr or EN
    t = Text(tr("topo.header"), style="bold")
    abandoned = sum(store.nodes[nid].status == "abandoned" for nid in skipped)
    if skipped:
        t.append(tr("topo.hidden", total=len(skipped), abandoned=abandoned), style="yellow")
    if filtered:
        t.append(tr("topo.focus_hidden", n=filtered), style="dim")
    t.append(tr("topo.fold", fold=tr("fold_on") if fold else tr("fold_off")), style="dim")
    lp = store.longest_path()
    t.append("\n")
    if lp:
        t.append(tr("topo.longest", n=len(lp)).lstrip(" ·")
                 + " → ".join(i.split("-")[0] for i in lp), style="cyan")
    else:
        t.append(tr("topo.no_nodes"), style="dim")
    return t


def breadcrumb_text(store: Store, nid: str, tr=None) -> Text:
    """§9.4: every root→selected derivation path, each step's primary value;
    a merge node shows all its paths."""
    tr = tr or EN
    t = Text(tr("crumb.header"), style="bold")
    t.append(tr("crumb.depth", d=store.depths.get(nid, 0)), style="blue")
    if nid in set(store.longest_path()):
        t.append(tr("crumb.on_longest"), style="yellow")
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
        t.append(tr("crumb.merge_paths", n=len(paths)), style="yellow")
    return t


def log_tail(path: Path, *, line_count=6, byte_limit=64 * 1024) -> list[str]:
    with path.open("rb") as f:
        end = f.seek(0, os.SEEK_END)
        start = max(0, end - byte_limit)
        f.seek(start)
        chunk = f.read(byte_limit)
    lines = chunk.decode("utf-8", errors="replace").splitlines()[-line_count:]
    if start and len(chunk.splitlines()) <= line_count and lines:
        lines[0] = "…" + lines[0]
    return lines


def detail_text(store: Store, n: Node, tr=None) -> Text:
    tr = tr or EN
    t = Text()
    t.append(f"{n.id}\n", style="bold cyan")
    t.append(f"{n.title}\n", style="bold")
    t.append(tr("detail.status"))
    t.append(f"{n.status}", style=STATUS_COLOR.get(n.status, "white"))
    t.append(tr("detail.kind_seed", kind=store.kind.get(n.id, "?"),
                seed=n.seed, sem=n.seed_semantics))
    if isinstance(decision := n.record.get("decision"), str):
        t.append(tr("detail.decision", id=decision), style="dim")
    if n.status == "abandoned" and isinstance(reason := n.record.get("abandoned_reason"), str):
        t.append(tr("detail.abandoned_reason") + reason.strip() + "\n", style="yellow")
    if n.identity is None:
        t.append(tr("detail.identity_undeclared"), style="yellow bold")
    else:
        t.append(tr("detail.data_identity", id=n.identity), style="cyan")
        latest = store.latest_identity(n.identity)
        if latest != n.identity:
            t.append(tr("detail.superseded", latest=latest), style="yellow")
    name, direction = n.primary
    t.append(tr("detail.primary", name=name, direction=direction), style="bold")
    if n.primary_value is None and n.status == "done":
        t.append(tr("detail.missing_primary"), style="yellow bold")
    else:
        t.append(f"{fmt(n.primary_value)}\n", style="green bold")
    cr = n.record.get("code_ref") or {}
    t.append(f"code_ref {cr.get('sha', '?')}")
    if n.dirty:
        patch = cr.get("patch", "patch.diff")
        present = (n.dir / patch).exists() if isinstance(patch, str) else False
        t.append(tr("detail.dirty", patch=patch,
                    missing="" if present else tr("detail.patch_missing")),
                 style="yellow bold")
    else:
        t.append(tr("detail.clean"))
    for fp, group in store.collisions.items():
        if n.id in group:
            others = [g for g in group if g != n.id]
            t.append(tr("detail.fingerprint_twin", others=", ".join(others)),
                     style="yellow")

    t.append(tr("detail.hypothesis_header"), style="bold underline")
    t.append(n.hypothesis.strip() + "\n")
    if n.derivation:
        t.append(tr("detail.derivation_header"), style="bold underline")
        t.append(n.derivation.strip() + "\n")

    t.append(tr("detail.frozen_config_header"), style="bold underline")
    try:
        t.append(store.files.read_bytes(n.dir / "config.yaml").decode("utf-8"), style="dim")
    except Exception:
        for k, v in _flat(n.config).items():
            t.append(f"  {k}: {v}\n", style="dim")

    if n.parents:
        for p in n.parents:
            if p not in store.nodes:
                continue
            t.append(tr("detail.config_diff_header", parent=p), style="bold underline")
            t.append(tr("detail.diff_omitted"), style="dim")
            rows = [(k, a, b) for k, a, b in store.config_diff(n.id, p)
                    if k.split(".")[0] not in ("hypothesis", "parents")]
            if not rows:
                t.append(tr("detail.diff_identical"), style="dim")
            for k, a, b in rows:
                t.append(f"  {k}: {a} → {b}\n")
        if len(n.parents) > 1:
            t.append(tr("detail.multi_parent"), style="dim")

    t.append(tr("detail.metrics_header"), style="bold underline")
    if not n.metrics:
        t.append(tr("detail.no_metrics"), style="dim")
    for k, v in n.metrics.items():
        mark = tr("detail.primary_mark") if k == name else ""
        style = "green bold" if k == name else ""
        if k.startswith("gate."):
            style = "green" if v else "red bold"
        t.append(f"  {k}: {fmt(v)}{mark}\n", style=style)
        if is_spread_key(k):
            ax = axis_for(n.config, k)
            if ax:
                t.append(tr("detail.axis_declared", axis=ax), style="cyan")
            else:
                t.append(tr("detail.axis_undeclared"), style="yellow bold")
        elif k.endswith((".n", ".groups")):
            t.append(tr("detail.support_count"), style="dim")
    if n.gate_breached:
        t.append(tr("detail.gate_breach"), style="red bold")

    if n.analysis:
        t.append(tr("detail.analysis_header"), style="bold underline")
        t.append(n.analysis.strip() + "\n")

    # Lazy loading (§9.8): runs/ is read ONLY here, never in the launch scan.
    out = store.root / (n.record.get("out_dir") or f"runs/{n.id}")
    t.append(tr("detail.run_output_header"), style="bold underline")
    log = out / "run.log"
    if log.exists():
        try:
            tail = log_tail(log)
            for ln in tail:
                t.append(f"  {ln}\n", style="dim")
        except Exception as exc:
            t.append(tr("detail.runlog_unreadable", error=exc), style="red")
    else:
        t.append(tr("detail.runlog_absent"), style="dim")
    err = out / "run.err.log"
    if err.exists():
        try:
            with err.open("rb") as f:
                body = f.read(4096).decode("utf-8", errors="replace").strip()
            if body:
                t.append(tr("detail.stderr") + body[:200] + "\n", style="red")
        except Exception:
            pass
    art = out / "artifacts"
    if art.is_dir():
        names = sorted(p.name for p in art.iterdir())
        t.append(tr("detail.artifacts",
                    names=", ".join(names) if names else tr("detail.artifacts_empty")))
    else:
        t.append(tr("detail.artifacts_absent"), style="dim")
    mj = out / "metrics.json"
    if mj.exists():
        try:
            data = json.loads(mj.read_text(encoding="utf-8"))
            m = data.get("metrics", {}) if isinstance(data, dict) else {}
            t.append(tr("detail.metrics_json", n=len(m)), style="dim")
            drift = [k for k in set(m) | set(n.metrics) if m.get(k) != n.metrics.get(k)]
            if drift:
                t.append(tr("detail.metrics_drift", keys=", ".join(sorted(drift))),
                         style="yellow")
        except Exception as exc:
            t.append(tr("detail.metrics_unreadable", error=exc), style="yellow bold")
    else:
        t.append(tr("detail.metrics_absent"), style="dim")
    return t


def best_lines(store: Store, tr=None) -> list[Text]:
    """§6.8/§9.6: current best derived, shown WITH its Comparable Set definition;
    a gate-breached best carries a conspicuous derived ⚠ marker."""
    tr = tr or EN
    out = []
    sets = store.comparable_sets()
    if not sets:
        t = Text(tr("best.none"), style="bold")
        t.append(tr("best.none_hint"), style="dim")
        out.append(t)
        return out
    for (name, identity), grp in sorted(sets.items()):
        best, _ = store.current_best(name, identity)
        direction = best.primary[1]
        t = Text()
        t.append(tr("best.label"), style="bold")
        t.append(f"{best.id}", style="green bold")
        t.append(tr("best.set", value=fmt(best.primary_value)))
        t.append(f"{name}", style="bold")
        t.append(tr("best.direction", direction=direction))
        t.append(f"{identity}", style="bold")
        t.append(tr("best.status", n=len(grp)))
        if best.gate_breached:
            t.append(tr("best.gate_breached"), style="red bold")
        out.append(t)
    return out


# --- comparison screen (§9.6) ---------------------------------------------------

class ComparisonScreen(Screen):
    """Opaque full screen — no translucent modals (textual#6738)."""

    BINDINGS = [("escape", "app.pop_screen", "back"), ("q", "app.pop_screen", "back")]

    def __init__(self, store: Store, selected: str | None = None, tr=None):
        super().__init__()
        self.store = store
        self.selected = selected
        self.tr = tr or EN
        _localize_bindings(self, self.tr, {"app.pop_screen": "bind.back"})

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
        tr = self.tr
        t = Text()
        t.append(tr("cmp.header"), style="bold")
        for line in best_lines(self.store, tr):
            t.append_text(line)
            t.append("\n")
        nodes = self._table_nodes()
        declared = {n.identity for n in nodes if n.identity is not None}
        undeclared = [n.id for n in nodes if n.identity is None]
        if len(declared) > 1:
            t.append(tr("cmp.head_mismatch", ids=" vs ".join(sorted(declared))),
                     style="yellow bold")
        if undeclared:
            t.append(tr("cmp.head_undeclared", n=len(undeclared), ids=", ".join(undeclared)),
                     style="yellow bold")
        primaries = {n.primary[0] for n in nodes if n.primary[0]}
        if len(primaries) > 1:
            t.append(tr("cmp.head_primaries", keys=" vs ".join(sorted(primaries))),
                     style="yellow bold")
        t.append(tr("cmp.columns_note"), style="dim")
        self.query_one("#cmp-head", Static).update(t)

    def _render_table(self) -> None:
        nodes = self._table_nodes()
        keys = sorted({k for n in nodes for k in n.metrics})
        primaries = sorted({n.primary[0] for n in nodes if n.primary[0]})
        ordered = primaries + [k for k in keys if k not in primaries]
        table = self.query_one("#cmp-table", DataTable)
        tr = self.tr
        table.add_column(tr("cmp.col_node"), key="node")
        table.add_column(tr("cmp.col_st"), key="st")
        table.add_column(tr("cmp.col_kind"), key="kind")
        table.add_column(tr("cmp.col_identity"), key="identity")
        table.add_column(tr("cmp.col_parents"), key="parents")
        for k in ordered:
            table.add_column(k, key=k)
        for n in nodes:
            name, _ = n.primary
            cells = [n.id, n.status, self.store.kind.get(n.id, "?"),
                     n.identity if n.identity is not None else tr("cmp.cell_undeclared"),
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
        tr = self.tr
        t = Text()
        if not self.store.comparisons:
            t.append(tr("cmp.empty"), style="dim")
        for c in self.store.comparisons:
            nodes = [self.store.nodes[i] for i in (c.get("nodes") or [])
                     if i in self.store.nodes]
            t.append(f"\n{c.get('id', '?')}  {c.get('title', '')}\n", style="bold cyan")
            claim = c.get("claim", "?")
            t.append(tr("cmp.claim", claim=claim),
                     style="green bold" if claim == "confirmed" else "yellow")
            t.append(tr("cmp.claim_authority"), style="dim")
            sample = c.get("sample") or {}
            t.append(tr("cmp.sample_sizes",
                        sizes=", ".join(f"{k.split('-')[0]}={len(v)}"
                                        for k, v in sample.items())))
            declared = {n.identity for n in nodes if n.identity is not None}
            undeclared = [n.id for n in nodes if n.identity is None]
            if len(declared) > 1:
                t.append(tr("cmp.body_mismatch", ids=" vs ".join(sorted(declared))),
                         style="yellow bold")
            if undeclared:
                t.append(tr("cmp.body_undeclared", ids=", ".join(undeclared)),
                         style="yellow bold")
            primaries = {n.primary[0] for n in nodes if n.primary[0]}
            if len(primaries) > 1:
                t.append(tr("cmp.body_primaries", keys=" vs ".join(sorted(primaries))),
                         style="yellow bold")
            t.append(tr("cmp.question") + str(c.get("question", "")).strip() + "\n",
                     style="dim")

            common_key = next(iter(primaries)) if len(primaries) == 1 else None
            t.append(tr("cmp.evidence_header"), style="bold")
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
                t.append(tr("cmp.agg_line", nid=nid, vals=vals,
                            mean=f"{agg['mean']:.4f}", lo=f"{agg['lo']:.4f}",
                            hi=f"{agg['hi']:.4f}", range=f"{agg['range']:.4f}",
                            n=agg["n"], ind=len(ind)))
                excluded = [s for s in members if s not in ind]
                if excluded:
                    t.append(tr("cmp.excluded", ids=", ".join(excluded)), style="yellow")

            # Pairwise deltas vs the first compared node, with the display
            # suppression rule (§6.4/§9.6): 'beats range' only when BOTH sides
            # have ≥2 independent replicates; range = larger of the two.
            ref = (c.get("nodes") or [None])[0]
            if common_key and len(aggs) > 1 and ref in aggs:
                t.append(tr("cmp.delta_header", ref=ref), style="bold")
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
                        note = tr("cmp.range_na", a=n_ref, b=n_oth)
                        style = "yellow"
                    else:
                        rng = max(aggs[k]["range"], aggs[ref]["range"])
                        note = (tr("cmp.beats_range") if abs(d) > rng
                                else tr("cmp.inside_range")) + f" ({rng:.4f})"
                        if claim != "confirmed":
                            note += tr("cmp.derived_authority")
                        style = "green" if abs(d) > rng else "yellow"
                    t.append(f"  {k:<24} {d:+.4f}  {''.join(bar)}  {note}\n", style=style)
            t.append(tr("cmp.verdict") + str(c.get("verdict", "")).strip() + "\n")
            if c.get("decisions"):
                t.append(tr("cmp.decisions") + ", ".join(c["decisions"]) + "\n", style="dim")
        self.query_one("#cmp-body", Static).update(t)


class LookupScreen(Screen):
    """Search the complete topology or inspect Findings without truncation."""

    BINDINGS = [("escape", "app.pop_screen", "back"), ("ctrl+y", "copy_row", "copy")]

    def __init__(self, title, rows, tr, *, pending=None):
        super().__init__()
        self.lookup_title, self.rows, self.tr = title, rows, tr
        self.pending, self.matches = pending, []
        _localize_bindings(self, tr, {"app.pop_screen": "bind.back", "copy_row": "bind.copy"})

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self.lookup_title, id="lookup-title")
        yield Input(placeholder=self.tr("lookup.query"), id="lookup-query")
        yield DataTable(cursor_type="row", id="lookup-table")
        yield Static(id="lookup-detail")
        yield Footer()

    def on_mount(self):
        table = self.query_one(DataTable)
        table.add_columns(self.tr("lookup.record"), self.tr("lookup.summary"))
        self._filter("")
        self.query_one(Input).focus()

    def update_rows(self, rows, *, pending):
        self.rows, self.pending = rows, pending
        self._filter(self.query_one(Input).value)

    def _filter(self, query):
        tokens = query.casefold().split()
        self.matches = [row for row in self.rows
                        if all(token in " ".join(row[:3]).casefold() for token in tokens)]
        table = self.query_one(DataTable)
        table.clear()
        for key, summary, _, _ in self.matches:
            table.add_row(Text(key), Text(summary))
        self._set_detail(0)

    def _set_detail(self, row):
        text = (self.matches[row][2] if 0 <= row < len(self.matches) else
                self.pending.strip() if self.pending else self.tr("lookup.empty"))
        self.query_one("#lookup-detail", Static).update(Text(text))

    def on_input_changed(self, event: Input.Changed):
        self._filter(event.value)

    def on_input_submitted(self):
        self._jump(self.query_one(DataTable).cursor_row)

    def on_data_table_row_selected(self, event: DataTable.RowSelected):
        self._jump(event.cursor_row)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted):
        self._set_detail(event.cursor_row)

    def _jump(self, row):
        if 0 <= row < len(self.matches) and self.matches[row][3] is not None:
            nid = self.matches[row][3]
            self.dismiss(nid)

    def action_copy_row(self):
        row = self.query_one(DataTable).cursor_row
        if 0 <= row < len(self.matches):
            self.app.copy_to_clipboard(self.matches[row][2])
            self.notify(self.tr("lookup.copied"))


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
    #lookup-title, #lookup-detail { height: auto; padding: 0 1; }
    #lookup-detail { max-height: 6; overflow-y: auto; }
    #lookup-table { height: 1fr; }
    """

    BINDINGS = [
        ("p", "focus_lineage", "lineage focus"),
        ("r", "refresh", "refresh"),
        ("f", "fold", "fold/unfold"),
        ("c", "comparisons", "comparisons"),
        ("g", "graph", "graph"),
        ("slash", "find_node", "find node"),
        ("v", "findings", "findings"),
        ("q", "quit", "quit"),
    ]

    def __init__(self, root: Path, lang: str | None = None):
        super().__init__()
        # lang=None -> auto-detect; an unsupported explicit lang raises ValueError
        # before any scanning. Only chrome is localized; the store reads identically.
        self.lang = resolve_lang(lang)
        self.tr = make_t(self.lang)
        _localize_bindings(self, self.tr, _APP_BINDING_KEYS)
        self.root = root
        self.store = scan_store(root, self.tr)
        self.findings: list[Finding] = []
        self.validator_error = None
        self.refresh_ms = self.validation_ms = None
        self.checking = True
        self.refreshing = False
        self.refresh_error = None
        self._validation_running = False
        self._generation = 0
        self._findings_screen: LookupScreen | None = None
        self._graph_temp = None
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
                yield Tree(self.tr("app.tree_root"), id="tree")
            with Vertical(id="right"):
                yield Static(id="breadcrumb")
                with VerticalScroll(id="detail-scroll"):
                    yield Static(id="detail")
        yield Footer()

    def on_mount(self) -> None:
        self.title = self.tr("app.title")
        self.sub_title = str(self.root)
        self._render_all()
        self._queue_validation()

    def on_unmount(self):
        self._close_graph()

    def _close_graph(self):
        if self._graph_temp is not None:
            self._graph_temp.cleanup()
            self._graph_temp = None

    def _render_banner(self):
        pending = self._store_activity()
        self.screen_stack[0].query_one("#findings", Static).update(
            banner_text(self.store, self.findings, self.validator_error, self.fold,
                        self.refresh_ms, self.tr, pending=pending, validation_ms=self.validation_ms,
                        refresh_error=self.refresh_error))
        if self._findings_screen is not None and self._findings_screen.is_mounted:
            self._findings_screen.update_rows(self._finding_rows(), pending=pending)

    def _store_activity(self):
        if self.refreshing:
            return self.tr("banner.refreshing")
        if self.checking:
            return self.tr("banner.checking")
        return None

    def _queue_validation(self):
        if self.refreshing or not self.checking or self._validation_running:
            return  # Coalesce checks; the worker will pick up only the newest snapshot.
        self._validation_running = True
        generation, store = self._generation, self.store

        def check():
            start = time.perf_counter()
            result = run_validate(store.root, store.files)
            ms = (time.perf_counter() - start) * 1000
            try:
                self.call_from_thread(self._validation_finished, generation, result, ms)
            except RuntimeError:
                pass  # The app was closed while Git was running.

        self.run_worker(check, thread=True, group="store-validation", exit_on_error=False)

    def _validation_finished(self, generation, result, ms):
        self._validation_running = False
        if generation != self._generation:
            self._queue_validation()
            return
        self.findings, self.validator_error = result
        self.checking, self.validation_ms = False, ms
        self._render_banner()

    def _render_all(self) -> None:
        self._render_banner()
        self.longest = set(self.store.longest_path())
        self._build_tree()
        if self.selected not in self.by_id:
            self.selected = next(iter(self.by_id), None)
        if self.selected:
            self._select(self.selected)
        else:
            self.screen_stack[0].query_one("#breadcrumb", Static).update(Text(""))
            self.screen_stack[0].query_one("#detail", Static).update(
                Text(self.tr("app.no_nodes", path=str(self.root / "experiments")),
                     style="dim"))

    def _build_tree(self) -> None:
        screen = self.screen_stack[0]
        tree = screen.query_one("#tree", Tree)
        tree.clear()
        tree.show_root = False
        tree.root.expand()
        rows, skipped = folded_view(self.store, self.fold, self.tr)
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
        screen.query_one("#topo-title", Static).update(topo_title(
            self.store, self.fold, self.tr, skipped=skipped, filtered=len(self.by_id) - len(keep)))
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

        for nid in sorted(keep, key=lambda nid: (self.store.depths[nid], nid)):
            n, extra = self.by_id[nid]
            target = nearest_visible_ancestor(nid)
            parent_node = added.get(target, tree.root)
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
                label.append(self.tr("tree.marker_id"), style="yellow bold")
            if n.dirty:
                label.append(" ✎", style="yellow")
            if n.gate_breached:
                label.append(self.tr("tree.marker_gate"), style="red bold")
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
        screen = self.screen_stack[0]
        screen.query_one("#breadcrumb", Static).update(
            breadcrumb_text(self.store, nid, self.tr))
        screen.query_one("#detail", Static).update(
            detail_text(self.store, self.store.nodes[nid], self.tr))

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
        start_refresh = not self.refreshing
        self.refresh_error = None
        self.findings, self.validator_error, self.validation_ms = [], None, None
        self.checking = self.refreshing = True
        self._generation += 1
        self._render_banner()
        if start_refresh:
            self._queue_refresh()

    def _queue_refresh(self):
        generation = self._generation

        def refresh():
            start = time.perf_counter()
            try:
                store, error = scan_store(self.root, self.tr), None
            except Exception as exc:
                store, error = None, f"{type(exc).__name__}: {exc}"
            try:
                self.call_from_thread(self._refresh_finished, generation, store, error,
                                      (time.perf_counter() - start) * 1000)
            except RuntimeError:
                pass

        self.run_worker(refresh, thread=True, group="store-refresh", exit_on_error=False)

    def _refresh_finished(self, generation, store, error, ms):
        if generation != self._generation:
            self._queue_refresh()
            return
        self.refreshing = False
        if error is not None:
            self.refresh_error, self.checking = error, False
            self._render_banner()
            return
        self.store, self.refresh_ms = store, ms
        self._render_all()
        self._queue_validation()

    def _jump_to(self, nid: str | None) -> None:
        if nid is None or nid not in self.store.nodes:
            return
        if nid not in self._tree_nodes:
            if nid not in self.by_id:
                self.fold = False
            self.focus = False
            self.selected = nid
            self._render_all()
        self.select_node(nid)

    def action_find_node(self) -> None:
        rows = [(n.id, f"{n.status} · {n.title}", n.id, n.id) for n in self.store.ordered()]
        self.push_screen(LookupScreen(self.tr("lookup.nodes"), rows, self.tr), self._jump_to)

    def _finding_rows(self):
        rows = [(f.record_id, f"{f.severity} · {f.rule}",
                 f"{f.record_id}: {f.rule} ({f.severity}) — {f.detail}",
                 f.record_id if f.record_id in self.store.nodes else None) for f in self.findings]
        if self.validator_error:
            rows.append(("(store)", "validator", self.validator_error, None))
        if self.refresh_error:
            rows.append(("(store)", self.tr("bind.refresh"),
                         self.tr("banner.refresh_failed", error=self.refresh_error).strip(), None))
        return rows

    def action_findings(self) -> None:
        screen = LookupScreen(self.tr("lookup.findings"), self._finding_rows(),
                              self.tr, pending=self._store_activity())
        self._findings_screen = screen

        def closed(nid):
            self._findings_screen = None
            self._jump_to(nid)

        self.push_screen(screen, closed)

    def action_graph(self) -> None:
        try:
            if self._graph_temp is None:
                self._graph_temp = external_temp(self.root, "mlstack-graph-")
            path = Path(self._graph_temp.name).resolve() / "experiment-graph.html"
            path.write_text(graph_html(self.store, self.selected, self.lang, self.tr, fmt), encoding="utf-8")
            if not webbrowser.open(path.as_uri()):
                self.notify(self.tr("graph.open_manually", path=path), severity="warning", timeout=12)
        except (OSError, webbrowser.Error) as exc:
            self.notify(self.tr("graph.error", error=exc), severity="error")

    def action_comparisons(self) -> None:
        self.push_screen(ComparisonScreen(self.store, self.selected, self.tr))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Read-only Experiment Tree Viewer (spec §9, split inspector).")
    ap.add_argument("--root", default=".", help="store root (default: cwd)")
    ap.add_argument("--lang", choices=SUPPORTED, default=None,
                    help="UI chrome language (default: auto from system locale; "
                         "zh if Chinese, else en)")
    args = ap.parse_args(argv)
    app = ViewerApp(Path(args.root).resolve(), lang=args.lang)
    try:
        app.run()
    finally:
        app._close_graph()
    return 0


if __name__ == "__main__":
    sys.exit(main())
