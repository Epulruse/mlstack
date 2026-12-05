"""Read-only store snapshot and evidence renderers shared by the Viewer views."""
from __future__ import annotations

import fnmatch
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from rich.text import Text

from run_receipts import ReceiptError
from validate import FileSnapshot, Finding, finite_readout, init_replicate_key, scan
from viewer_i18n import make_t

EN = make_t("en")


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


def run_validate(root: Path, files: FileSnapshot) -> tuple[list[Finding], str | None]:
    """§9.8: Findings at launch via the imported validator. A validator failure
    is surfaced, never fatal — the Viewer never refuses to render."""
    try:
        findings = scan(root, files=files)
        return list(findings or []), None
    except Exception as exc:
        return [], f"{type(exc).__name__}: {exc}"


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


def recorded_comparisons(store: Store, tr) -> Text:
    text = Text()
    if not store.comparisons:
        text.append(tr("cmp.empty"), style="dim")
    for record in store.comparisons:
        nodes = [store.nodes[i] for i in (record.get("nodes") or [])
                 if i in store.nodes]
        text.append(f"\n{record.get('id', '?')}  {record.get('title', '')}\n", style="bold cyan")
        claim = record.get("claim", "?")
        text.append(tr("cmp.claim", claim=claim),
                 style="green bold" if claim == "confirmed" else "yellow")
        text.append(tr("cmp.claim_authority"), style="dim")
        sample = record.get("sample") or {}
        text.append(tr("cmp.sample_sizes",
                    sizes=", ".join(f"{k.split('-')[0]}={len(v)}"
                                    for k, v in sample.items())))
        declared = {n.identity for n in nodes if n.identity is not None}
        undeclared = [n.id for n in nodes if n.identity is None]
        if len(declared) > 1:
            text.append(tr("cmp.body_mismatch", ids=" vs ".join(sorted(declared))),
                     style="yellow bold")
        if undeclared:
            text.append(tr("cmp.body_undeclared", ids=", ".join(undeclared)),
                     style="yellow bold")
        primaries = {n.primary[0] for n in nodes if n.primary[0]}
        if len(primaries) > 1:
            text.append(tr("cmp.body_primaries", keys=" vs ".join(sorted(primaries))),
                     style="yellow bold")
        text.append(tr("cmp.question") + str(record.get("question", "")).strip() + "\n",
                 style="dim")

        common_key = next(iter(primaries)) if len(primaries) == 1 else None
        text.append(tr("cmp.evidence_header"), style="bold")
        aggs = {}
        for nid, members in sample.items():
            key = common_key or (store.nodes[nid].primary[0]
                                 if nid in store.nodes else None)
            agg = store.aggregates(members, key)
            if not agg:
                text.append(f"  {nid:<24} —\n")
                continue
            aggs[nid] = agg
            ind = store.independent_replicates(members)
            vals = " ".join(fmt(v) for _, v in agg["values"])
            text.append(tr("cmp.agg_line", nid=nid, vals=vals,
                        mean=f"{agg['mean']:.4f}", lo=f"{agg['lo']:.4f}",
                        hi=f"{agg['hi']:.4f}", range=f"{agg['range']:.4f}",
                        n=agg["n"], ind=len(ind)))
            excluded = [s for s in members if s not in ind]
            if excluded:
                text.append(tr("cmp.excluded", ids=", ".join(excluded)), style="yellow")

        # Pairwise deltas vs the first compared node, with the display
        # suppression rule (§6.4/§9.6): 'beats range' only when BOTH sides
        # have ≥2 independent replicates; range = larger of the two.
        ref = (record.get("nodes") or [None])[0]
        if common_key and len(aggs) > 1 and ref in aggs:
            text.append(tr("cmp.delta_header", ref=ref), style="bold")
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
                n_ref = len(store.independent_replicates(sample.get(ref, [])))
                n_oth = len(store.independent_replicates(sample.get(k, [])))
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
                text.append(f"  {k:<24} {d:+.4f}  {''.join(bar)}  {note}\n", style=style)
        text.append(tr("cmp.verdict") + str(record.get("verdict", "")).strip() + "\n")
        if record.get("decisions"):
            text.append(tr("cmp.decisions") + ", ".join(record["decisions"]) + "\n", style="dim")
    return text
