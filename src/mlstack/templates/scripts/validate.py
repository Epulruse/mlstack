"""Read-only store validator — spec §10 (Experiment Tree Workflow).

Public interface (shared with the Viewer, which imports this module):
    BLOCKING / ADVISORY                     severity constants
    Finding(record_id, rule, severity, detail)
    scan(root: Path) -> list[Finding]       full-store, read-only
    main(argv=None) -> int                  stdout report; exit 0 clean/advisory-only, 1 blocking

Implements the full §10.7 checklist (blocking + advisory) and none of the
excluded checks. Reads use safe_load semantics (CSafeLoader when available,
else SafeLoader — never the full Loader) with duplicate-key detection.
The validator never writes store records; ephemeral git mechanics (sha
existence, isolated temporary index + ``git apply --cached --check``) do not write the repo.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

if __package__:
    from .run_receipts import ReceiptError, artifact_path, node_view, read_input_receipt
    from .run_receipts import fingerprint as _fingerprint
else:
    from run_receipts import ReceiptError, artifact_path, node_view, read_input_receipt
    from run_receipts import fingerprint as _fingerprint

BLOCKING = "blocking"
ADVISORY = "advisory"

_EXECUTED = frozenset({"done", "failed", "pruned"})
_STATES = frozenset({"planned", "running", "done", "failed", "abandoned", "pruned"})
_SEED_SEMANTICS = frozenset({"init", "subset", "split", "deterministic"})
_DIRECTIONS = frozenset({"maximize", "minimize"})
_ACTIONS = frozenset({"extend", "prune", "merge", "stop"})
_CLAIMS = frozenset({"confirmed", "unconfirmed"})
_COMPONENT_KINDS = frozenset({"corpus", "features", "ratings", "split", "holdout", "roster"})
_IDENTITY_KINDS = frozenset({"ratings", "split", "holdout", "roster"})
# Execution-relevant config subtree for the replication test (§4.7, 08's
# correction): hypothesis/parents are excluded — they necessarily differ.
_EXEC_KEYS = ("entrypoint", "seed", "data", "hyperparams", "primary_metric", "env")
# Diagnostic-count name heuristic (§6.1 names samples/groups/n_support; the
# contract emits support counts as *.n / *.groups). Last dot-segment match.
_COUNT_NAMES = frozenset({"n", "samples", "groups", "n_support", "support", "count", "counts"})
_ARITHMETIC_TOKENS = frozenset({"mean", "range", "delta"})
_NODE_ID_RE = re.compile(r"n\d+-[A-Za-z0-9][A-Za-z0-9._-]*")
_SHA_RE = re.compile(r"[0-9a-fA-F]{4,64}")
_SEQ_RE = re.compile(r"^n(\d+)")
_LEDGER_ENTRY_RE = re.compile(r"^\s*(?:#{1,6}\s+|[-*+]\s+)?(?:\*\*)?([Cc]\d{1,4})(?:\*\*)?(?=[\s:.：—–-])")
_LEDGER_REF_RE = re.compile(r"\b([ncd]\d{3}(?:-[A-Za-z0-9][A-Za-z0-9._-]*)?)\b")


@dataclass(frozen=True)
class Finding:
    record_id: str
    rule: str
    severity: str
    detail: str


# --------------------------------------------------------------------------
# Safe YAML loading with duplicate-key detection
# --------------------------------------------------------------------------
try:
    from yaml import CSafeLoader as _BaseLoader
except ImportError:  # pragma: no cover - fallback path
    from yaml import SafeLoader as _BaseLoader


class _StoreLoader(_BaseLoader):
    """Safe loader that records duplicate mapping keys (PyYAML is last-wins).

    Still safe semantics: only safe constructors are used. Merge keys (``<<``)
    are exempt — overriding a merged key is legitimate YAML, not a duplicate.
    """

    def __init__(self, stream):
        super().__init__(stream)
        self.duplicate_keys: list[tuple[object, object]] = []

    def construct_mapping(self, node, deep=False):
        if isinstance(node, yaml.MappingNode):
            seen = set()
            for key_node, _value_node in node.value:
                if key_node.tag == "tag:yaml.org,2002:merge":
                    continue
                key = self.construct_object(key_node, deep=deep)
                try:
                    if key in seen:
                        self.duplicate_keys.append((key, key_node.start_mark))
                    else:
                        seen.add(key)
                except TypeError:
                    pass  # unhashable key: super() raises -> scan-level failure
        return super().construct_mapping(node, deep=deep)


class FileSnapshot:
    """One in-memory view of file bytes and listings, shared by a Viewer refresh and scan."""

    def __init__(self):
        self._bytes = {}
        self._yaml = {}
        self._paths = {}
        self._digests = {}
        self._fingerprints = {}
        self._node_views = {}

    def paths(self, directory: Path, pattern: str, *, directories=False):
        key = (directory, pattern, directories)
        if key not in self._paths:
            self._paths[key] = tuple(sorted(
                p for p in directory.glob(pattern) if not directories or p.is_dir()))
        return self._paths[key]

    def read_bytes(self, path: Path) -> bytes:
        if path not in self._bytes:
            try:
                self._bytes[path] = path.read_bytes()
            except OSError as exc:
                self._bytes[path] = exc
        value = self._bytes[path]
        if isinstance(value, OSError):
            raise value
        return value

    def yaml(self, path: Path):
        if path not in self._yaml:
            self._yaml[path] = self._parse(path)
        return self._yaml[path]

    def sha256(self, path: Path) -> str:
        if path not in self._digests:
            self._digests[path] = _config_hash(self.read_bytes(path))
        return self._digests[path]

    def fingerprint(self, config: Path, anchor: str, patch: Path | None) -> str:
        key = (config, anchor, patch)
        if key not in self._fingerprints:
            self._fingerprints[key] = _fingerprint(
                self.read_bytes(config), anchor, self.read_bytes(patch) if patch is not None else b"")
        return self._fingerprints[key]

    def node_view(self, directory: Path, record: dict) -> dict:
        if "receipt" not in record:
            return record
        if directory not in self._node_views:
            self._node_views[directory] = node_view(directory.parent.parent, directory.name, record, self)
        return self._node_views[directory]

    def _parse(self, path):
        """Return (data, duplicate_keys, error_string)."""
        try:
            text = self.read_bytes(path).decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return None, [], f"cannot read {path.name}: {exc}"
        loader = _StoreLoader(text)
        try:
            data = loader.get_single_data()
        except (yaml.YAMLError, TypeError, ValueError, RecursionError) as exc:
            return None, [], f"YAML parse error in {path.name}: {exc}"
        finally:
            loader.dispose()
        return data, loader.duplicate_keys, None


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _nonempty_str(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _hexstr(value) -> str | None:
    """Normalize a stored hash/sha value (YAML may parse all-digit hex as int)."""
    if isinstance(value, str) and value.strip():
        return value.strip()
    if _is_int(value):
        return str(value)
    return None


def _seq(node_id: str) -> int | None:
    match = _SEQ_RE.match(node_id)
    return int(match.group(1)) if match else None


def _parse_ts(value) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day)
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _config_hash(config_bytes: bytes) -> str:
    """Canonical config_hash: sha256 hex of the exact config.yaml bytes."""
    return hashlib.sha256(config_bytes).hexdigest()


def _is_diagnostic_name(name: str) -> bool:
    if name == "gate" or name.startswith("gate."):
        return True
    last = name.rsplit(".", 1)[-1]
    return last in _COUNT_NAMES or name in _COUNT_NAMES


def _is_replication(child_cfg: dict, parent_cfg: dict) -> bool:
    """Execution-relevant subtree differs only in seed (or not at all)."""
    for key in _EXEC_KEYS:
        if key == "seed":
            continue
        if child_cfg.get(key) != parent_cfg.get(key):
            return False
    return True


def _arithmetic_keys(data, prefix="") -> list[str]:
    """Keys anywhere in a Comparison whose name carries mean/range/delta."""
    found = []
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(key, str):
                tokens = re.split(r"[^A-Za-z0-9]+", key.lower())
                if _ARITHMETIC_TOKENS.intersection(tokens):
                    found.append(f"{prefix}{key}")
                found.extend(_arithmetic_keys(value, f"{prefix}{key}."))
            else:
                found.extend(_arithmetic_keys(value, prefix))
    elif isinstance(data, list):
        for item in data:
            found.extend(_arithmetic_keys(item, prefix))
    return found


def _evidence_ids(evidence) -> tuple[list[str], int]:
    """Extract Comparison ids from a Decision's evidence field.

    Accepts a list of ids, a list of {id|comparison: ...} mappings, a single
    id string, or a mapping of id -> claim. An entry may also be a
    {kind: human-instruction, text: ...} mapping (an inaugural BDP resting on
    a human instruction, no Comparison yet): well-formedness only — exact
    kind + non-empty text — no resolution, no id extracted, never counts as
    confirmed evidence. Returns (ids, malformed_count).
    """
    ids: list[str] = []
    bad = 0

    def mapping_entry(entry: dict) -> None:
        nonlocal bad
        if "kind" in entry:
            if (entry.get("kind") != "human-instruction"
                    or not _nonempty_str(entry.get("text"))):
                bad += 1
            return
        ref = entry.get("id")
        if not isinstance(ref, str):
            ref = entry.get("comparison")
        if isinstance(ref, str):
            ids.append(ref)
        else:
            bad += 1

    if isinstance(evidence, str):
        ids.append(evidence)
    elif isinstance(evidence, list):
        for entry in evidence:
            if isinstance(entry, str):
                ids.append(entry)
            elif isinstance(entry, dict):
                mapping_entry(entry)
            else:
                bad += 1
    elif isinstance(evidence, dict):
        if "kind" in evidence:
            mapping_entry(evidence)
        else:
            for key in evidence:
                if isinstance(key, str):
                    ids.append(key)
                else:
                    bad += 1
    else:
        bad += 1
    return ids, bad


# --------------------------------------------------------------------------
# Git checks (read-only against the repo and the store)
# --------------------------------------------------------------------------
def _anchor_sha(code_ref) -> str | None:
    return _hexstr(code_ref.get("sha") if isinstance(code_ref, dict) else code_ref)


def external_temp(root: Path, prefix: str):
    parent = Path(tempfile.gettempdir()).resolve()
    if parent.is_relative_to(root.resolve()):
        raise OSError("configure a temporary directory outside the project")
    return tempfile.TemporaryDirectory(prefix=prefix, dir=parent)


class _Git:
    def __init__(self, root: Path):
        self.root = root
        self.anchors: dict[str, str] = {}
        self.error: str | None = None
        self._temp = None
        self._indexes: set[str] = set()
        self._patch_checks: dict[tuple[str, bytes], tuple[bool, str]] = {}

    def _run(self, args, *, input=None, index=None):
        env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1"}
        git = ["git"]
        if index is not None:
            env["GIT_INDEX_FILE"] = str(index)
            git += ["-c", f"core.hooksPath={index.parent / 'no-hooks'}",
                    "-c", "core.splitIndex=false", "-c", "core.fsmonitor=false",
                    "-c", "core.sparseCheckout=false"]
        return subprocess.run([*git, *args], cwd=self.root, env=env,
                              input=input, capture_output=True, timeout=120)

    def load_anchors(self, shas):
        ordered = sorted({s for s in shas if s is not None and _SHA_RE.fullmatch(s)})
        if not ordered:
            return
        query = "".join(f"{sha}^{{commit}}\n" for sha in ordered).encode("ascii")
        try:
            proc = self._run(["cat-file", "--batch-check=%(objectname) %(objecttype)"],
                             input=query)
            lines = proc.stdout.decode("ascii", errors="replace").splitlines()
            if proc.returncode or len(lines) != len(ordered):
                self.error = proc.stderr.decode(errors="replace").strip() or "invalid Git batch response"
                return
            for sha, line in zip(ordered, lines):
                oid, _, kind = line.partition(" ")
                if kind == "commit" and _SHA_RE.fullmatch(oid):
                    self.anchors[sha] = oid
        except (OSError, subprocess.SubprocessError) as exc:
            self.error = str(exc)

    def patch_applies(self, sha: str, patch_bytes: bytes) -> tuple[bool, str]:
        oid = self.anchors[sha]
        key = (oid, patch_bytes)
        if key in self._patch_checks:
            return self._patch_checks[key]
        try:
            if self._temp is None:
                self._temp = external_temp(self.root, "mlstack-index-")
            index = Path(self._temp.name).resolve() / oid
            if oid not in self._indexes:
                proc = self._run(["read-tree", oid], index=index)
                if proc.returncode:
                    return False, "could not read anchor tree: " + proc.stderr.decode(errors="replace").strip()
                self._indexes.add(oid)
            proc = self._run(["apply", "--cached", "--check", "-"], input=patch_bytes, index=index)
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"Git patch check failed to run: {exc}"
        result = (proc.returncode == 0, proc.stderr.decode(errors="replace").strip())
        self._patch_checks[key] = result
        return result

    def close(self):
        if self._temp is not None:
            self._temp.cleanup()


# --------------------------------------------------------------------------
# Record containers
# --------------------------------------------------------------------------
class _NodeRec:
    __slots__ = ("dir_name", "path", "node", "config", "node_ok", "config_ok", "id", "status")

    def __init__(self, path: Path):
        self.dir_name = path.name
        self.path = path
        self.node: dict = {}
        self.config: dict = {}
        self.node_ok = False
        self.config_ok = False
        self.id = path.name
        self.status: str | None = None


# --------------------------------------------------------------------------
# The scan
# --------------------------------------------------------------------------
def scan(root: Path, *, files: FileSnapshot | None = None) -> list[Finding]:
    """Full-store read-only scan. root = repo root containing experiments/ etc."""
    root = Path(root).resolve()
    files = files if files is not None else FileSnapshot()
    findings: list[Finding] = []

    def add(record_id: str, rule: str, severity: str, detail: str):
        findings.append(Finding(record_id, rule, severity, detail))

    if not root.is_dir():
        add("(store)", "record-read", BLOCKING, f"store root does not exist: {root}")
        return findings

    nodes: dict[str, _NodeRec] = {}          # dir name -> record
    nodes_by_id: dict[str, _NodeRec] = {}    # declared id -> record
    comparisons: dict[str, dict] = {}        # file stem -> data
    decisions: dict[str, dict] = {}          # file stem -> data
    registry: dict[str, dict] = {}           # file stem -> data

    # ---- load experiment nodes -------------------------------------------
    exp_dir = root / "experiments"
    for sub in files.paths(exp_dir, "*", directories=True):
        rec = _NodeRec(sub)
        nodes[rec.dir_name] = rec
        for fname, attr in (("node.yaml", "node"), ("config.yaml", "config")):
            fpath = sub / fname
            try:
                files.read_bytes(fpath)
            except FileNotFoundError:
                add(rec.dir_name, "record-read", BLOCKING, f"missing {fname}")
                continue
            except OSError:
                pass  # the cached error is reported by the loader below
            data, dups, err = files.yaml(fpath)
            if err is not None:
                add(rec.dir_name, "yaml-parse", BLOCKING, err)
                continue
            for key, mark in dups:
                line = getattr(mark, "line", None)
                where = f" (line {line + 1})" if line is not None else ""
                add(rec.dir_name, "duplicate-keys", BLOCKING,
                    f"duplicate key {key!r} in {fname}{where}; PyYAML keeps the last")
            if not isinstance(data, dict):
                add(rec.dir_name, "required-fields", BLOCKING,
                    f"{fname} must be a mapping")
                continue
            setattr(rec, attr, data)
            if attr == "node":
                rec.node_ok = True
            else:
                rec.config_ok = True
        if rec.node_ok:
            declared = rec.node.get("id")
            if isinstance(declared, str) and declared:
                rec.id = declared
            try:
                rec.node = files.node_view(rec.path, rec.node)
            except (ReceiptError, OSError) as exc:
                add(rec.id, "execution-receipt", BLOCKING, str(exc))
                rec.node_ok = False
            status = rec.node.get("status")
            rec.status = status if isinstance(status, str) else None
        nodes_by_id.setdefault(rec.id, rec)

    # ---- load comparisons / decisions / registry --------------------------
    for dirname, target in (("comparisons", comparisons), ("decisions", decisions),
                            ("datasets", registry)):
        directory = root / dirname
        for fpath in files.paths(directory, "*.yaml"):
            stem = fpath.stem
            data, dups, err = files.yaml(fpath)
            if err is not None:
                add(stem, "yaml-parse", BLOCKING, err)
                continue
            for key, mark in dups:
                line = getattr(mark, "line", None)
                where = f" (line {line + 1})" if line is not None else ""
                add(stem, "duplicate-keys", BLOCKING,
                    f"duplicate key {key!r} in {fpath.name}{where}; PyYAML keeps the last")
            if not isinstance(data, dict):
                rule = "registry-required" if dirname == "datasets" else (
                    "decision-required" if dirname == "decisions" else "comparison-structure")
                add(stem, rule, BLOCKING, f"{fpath.name} must be a mapping")
                continue
            target[stem] = data

    kinds = {rec.id: _derive_kind(rec, nodes_by_id) for rec in nodes.values()}

    git = _Git(root)
    try:
        git.load_anchors(_anchor_sha(rec.node.get("code_ref")) for rec in nodes.values()
                         if rec.status in _EXECUTED and rec.node_ok and rec.config_ok)
        _check_nodes(root, nodes, nodes_by_id, kinds, decisions, registry, git, files, add)
        invalid_nodes = {finding.record_id for finding in findings if finding.severity == BLOCKING}
        _check_comparisons(nodes_by_id, kinds, comparisons, invalid_nodes, add)
        blocked = {finding.record_id for finding in findings if finding.severity == BLOCKING}
        _check_decisions(nodes, nodes_by_id, comparisons, decisions, blocked, add)
        _check_registry(root, registry, add)
        _check_collisions(nodes, files, add)
        _check_ledger(root, nodes_by_id, comparisons, decisions, add)
    finally:
        git.close()
    return findings


# --------------------------------------------------------------------------
# Node checks
# --------------------------------------------------------------------------
def _check_nodes(root, nodes, nodes_by_id, kinds, decisions, registry, git, files, add):
    for rec in nodes.values():
        rid = rec.id
        node, cfg = rec.node, rec.config

        # -- id <-> directory <-> out dir agreement (all nodes) --
        if not _NODE_ID_RE.fullmatch(rid):
            add(rid, "id-agreement", BLOCKING,
                f"node id {rid!r} is not an nNNN-slug sequence id")
        if rid != rec.dir_name:
            add(rid, "id-agreement", BLOCKING,
                f"node id {rid!r} does not match directory name {rec.dir_name!r}")
        out_dir = node.get("out_dir")
        if out_dir is not None:
            if not isinstance(out_dir, str) or Path(out_dir).name != rid:
                add(rid, "id-agreement", BLOCKING,
                    f"out_dir {out_dir!r} name does not match node id {rid!r}")

        if not rec.node_ok or not rec.config_ok:
            continue  # parse-level finding already emitted; skip derived checks

        # -- required fields (schema, all nodes) --
        if rec.status not in _STATES:
            add(rid, "required-fields", BLOCKING,
                f"status {rec.status!r} is not one of {sorted(_STATES)}")
        parents = cfg.get("parents")
        if not isinstance(parents, list):
            add(rid, "required-fields", BLOCKING, "config.parents must be a list of node ids")
            parents = []
        primary = cfg.get("primary_metric")
        primary_name = None
        if not isinstance(primary, dict):
            add(rid, "required-fields", BLOCKING, "config.primary_metric must declare name and direction")
        else:
            primary_name = primary.get("name")
            if not _nonempty_str(primary_name):
                add(rid, "required-fields", BLOCKING, "primary_metric.name missing or empty")
                primary_name = None
            if primary.get("direction") not in _DIRECTIONS:
                add(rid, "required-fields", BLOCKING,
                    f"primary_metric.direction {primary.get('direction')!r} not in maximize|minimize")
        if parents and not _nonempty_str(node.get("derivation")):
            add(rid, "required-fields", BLOCKING,
                "derivation is mandatory when parents is non-empty")

        # -- primary may not name a diagnostic count or gate.* --
        if primary_name is not None and _is_diagnostic_name(primary_name):
            add(rid, "primary-not-diagnostic", BLOCKING,
                f"primary_metric {primary_name!r} names a diagnostic count or gate key")

        # -- hyperparams.seed_semantics --
        hyperparams = cfg.get("hyperparams")
        semantics = hyperparams.get("seed_semantics") if isinstance(hyperparams, dict) else None
        if semantics not in _SEED_SEMANTICS:
            add(rid, "seed-semantics", BLOCKING,
                f"hyperparams.seed_semantics {semantics!r} missing or not in "
                "init|subset|split|deterministic")

        # -- uncertainty_axes well-formedness only (no key/glob matching) --
        axes = cfg.get("uncertainty_axes")
        if axes is not None:
            problems = []
            if not isinstance(axes, dict):
                problems.append("must be a mapping of metric key/glob to axis label")
            else:
                for key, label in axes.items():
                    if not _nonempty_str(key):
                        problems.append(f"key {key!r} is not a non-empty string")
                    if not _nonempty_str(label):
                        problems.append(f"label for {key!r} is not a non-empty string")
            if problems:
                add(rid, "uncertainty-axes", BLOCKING, "; ".join(problems[:5]))

        # -- metrics flat / numeric / NaN-free / no null --
        metrics = node.get("metrics")
        if metrics is not None:
            problems = []
            if not isinstance(metrics, dict):
                problems.append("metrics must be a flat mapping")
            else:
                for key, value in metrics.items():
                    if not isinstance(key, str):
                        problems.append(f"non-string metric key {key!r}")
                    elif value is None:
                        problems.append(f"null value for {key!r} (omit instead)")
                    elif isinstance(value, bool):
                        problems.append(f"non-numeric (bool) value for {key!r}")
                    elif isinstance(value, (int, float)):
                        if isinstance(value, float) and not math.isfinite(value):
                            problems.append(f"non-finite value for {key!r}")
                    else:
                        problems.append(f"non-numeric/nested value for {key!r}")
            if problems:
                add(rid, "metrics-valid", BLOCKING, "; ".join(problems[:5]))

        # -- graph: parents exist, executed, sequence ordered --
        child_seq = _seq(rid)
        for parent_id in parents:
            if not isinstance(parent_id, str):
                add(rid, "dangling-ref", BLOCKING, f"parent {parent_id!r} is not a node id string")
                continue
            parent = nodes_by_id.get(parent_id)
            if parent is None:
                add(rid, "dangling-ref", BLOCKING, f"parent {parent_id!r} does not exist")
                continue
            parent_seq = _seq(parent_id)
            if child_seq is not None and parent_seq is not None and parent_seq >= child_seq:
                add(rid, "parent-sequence", BLOCKING,
                    f"parent {parent_id!r} sequence must be lower than child {rid!r}")
            # Staged by the CHILD: a planned/abandoned child may carry a
            # pending edge to a planned parent (created-at-proposal); the
            # edge is enforced once the child runs or has executed.
            if ((rec.status in _EXECUTED or rec.status == "running")
                    and parent.node_ok and parent.status in _STATES
                    and parent.status not in _EXECUTED):
                add(rid, "parent-executed", BLOCKING,
                    f"parent {parent_id!r} has status {parent.status!r}; parents must have "
                    "executed before the child runs (pending edges are legal only while "
                    "the child is planned/abandoned)")

        # -- decision ref (present refs must resolve; executed nodes need one) --
        decision_ref = node.get("decision")
        if decision_ref is not None:
            if not isinstance(decision_ref, str) or decision_ref not in decisions:
                add(rid, "dangling-ref", BLOCKING,
                    f"decision ref {decision_ref!r} does not resolve")
        elif rec.status in _EXECUTED:
            add(rid, "dangling-ref", BLOCKING,
                "executed node must carry a resolving decision ref")

        # -- dataset ref resolves --
        data = cfg.get("data")
        inputs = data.get("receipts", {}) if isinstance(data, dict) else {}
        artifacts = cfg.get("receipt_artifacts", [])
        if "preflight" in cfg and type(cfg["preflight"]) is not bool:
            add(rid, "preflight-config", BLOCKING, "preflight must be a boolean")
        try:
            if not isinstance(artifacts, list):
                raise ReceiptError("receipt_artifacts must be a list")
            for path in artifacts:
                artifact_path(path)
            if len(set(artifacts)) != len(artifacts):
                raise ReceiptError("duplicate receipt artifact path")
            if not isinstance(inputs, dict):
                raise ReceiptError("data.receipts must be a mapping of named inputs")
            for label, ref in inputs.items():
                parent = ref.get("node") if isinstance(ref, dict) else None
                if not _nonempty_str(label) or not isinstance(parent, str) or not _seq(parent) or not child_seq or _seq(parent) >= child_seq:
                    raise ReceiptError("data.receipts must name a strictly earlier producer node")
                read_input_receipt(root, ref, files)
        except (ReceiptError, OSError) as exc:
            add(rid, "receipt-input", BLOCKING, str(exc))
        dataset_ref = data.get("dataset") if isinstance(data, dict) else None
        if dataset_ref is not None:
            if not isinstance(dataset_ref, str) or not _registry_lookup(registry, dataset_ref):
                add(rid, "dangling-ref", BLOCKING,
                    f"data.dataset ref {dataset_ref!r} does not resolve to a registry record")

        # -- execution checks: executed nodes only (done/failed/pruned) --
        if rec.status in _EXECUTED:
            _check_execution(rec, git, files, add)
            if rec.status in {"done", "pruned"}:
                has_primary = (
                    isinstance(metrics, dict)
                    and primary_name is not None
                    and primary_name in metrics
                )
                if not has_primary:
                    add(rid, "primary-missing", ADVISORY,
                        f"primary key {primary_name!r} missing in metrics; node stays executed, unranked")
            if dataset_ref is None:
                add(rid, "identity-undeclared", ADVISORY,
                    "no data.dataset ref; Data Identity undeclared, node unranked")

    # -- debug cap: 4th consecutive debug node without intervening Decision --
    memo: dict[str, int] = {}
    for rec in nodes.values():
        if kinds.get(rec.id) == "debug":
            depth = _debug_depth(rec, kinds, nodes_by_id, decisions, memo)
            if depth >= 4:
                add(rec.id, "debug-cap", BLOCKING,
                    f"consecutive debug node #{depth} in failure lineage with no intervening "
                    "Decision (cap is 3); return to a Branch Decision Point")


def _derive_kind(rec: _NodeRec, nodes_by_id: dict) -> str:
    """Fixed priority: draft -> merge -> debug -> replication -> improve."""
    if not rec.config_ok:
        return "improve"
    parents = rec.config.get("parents")
    if not isinstance(parents, list) or not parents:
        return "draft"
    if len(parents) > 1:
        return "merge"
    parent_id = parents[0]
    parent = nodes_by_id.get(parent_id) if isinstance(parent_id, str) else None
    if parent is None:
        return "improve"
    if parent.node_ok and parent.status == "failed":
        return "debug"
    if parent.config_ok and _is_replication(rec.config, parent.config):
        return "replication"
    return "improve"


def _intervening_decision(parent: _NodeRec, child: _NodeRec, decisions: dict) -> bool:
    """A new Decision re-authorizes the lineage and restarts the debug count."""
    p_ref = parent.node.get("decision")
    c_ref = child.node.get("decision")
    if (isinstance(p_ref, str) and isinstance(c_ref, str) and p_ref != c_ref
            and p_ref in decisions and c_ref in decisions):
        return True
    p_ts = _parse_ts(parent.node.get("created_at"))
    c_ts = _parse_ts(child.node.get("created_at"))
    if p_ts is not None and c_ts is not None:
        for decision in decisions.values():
            d_ts = _parse_ts(decision.get("created_at"))
            if d_ts is not None and p_ts < d_ts < c_ts:
                return True
    return False


def _debug_depth(rec, kinds, nodes_by_id, decisions, memo) -> int:
    if rec.id in memo:
        return memo[rec.id]
    memo[rec.id] = 1  # cycle guard; sequence rule makes cycles impossible
    parents = rec.config.get("parents") if rec.config_ok else None
    parent = None
    if isinstance(parents, list) and len(parents) == 1 and isinstance(parents[0], str):
        parent = nodes_by_id.get(parents[0])
    if parent is not None and kinds.get(parent.id) == "debug":
        if not _intervening_decision(parent, rec, decisions):
            memo[rec.id] = 1 + _debug_depth(parent, kinds, nodes_by_id, decisions, memo)
    return memo[rec.id]


def _check_execution(rec: _NodeRec, git: _Git, files: FileSnapshot, add):
    """Full execution checklist for done/failed/pruned nodes."""
    rid = rec.id
    node = rec.node
    code_ref = node.get("code_ref")
    sha = None
    dirty = False
    patch_name = "patch.diff"
    if isinstance(code_ref, dict):
        sha = _hexstr(code_ref.get("sha"))
        dirty = bool(code_ref.get("dirty"))
        if isinstance(code_ref.get("patch"), str) and code_ref["patch"]:
            patch_name = code_ref["patch"]
    elif isinstance(code_ref, str):
        sha = _hexstr(code_ref)
    if sha is None:
        add(rid, "code-ref-sha", BLOCKING, "executed node has no usable code_ref.sha")
        return
    if not _SHA_RE.fullmatch(sha):
        add(rid, "code-ref-sha", BLOCKING, f"code_ref.sha {sha!r} is not a hex commit sha")
        return
    if sha not in git.anchors:
        detail = (f"cannot verify code_ref.sha {sha}: {git.error}" if git.error else
                  f"code_ref.sha {sha} does not exist in the repo as a commit")
        add(rid, "code-ref-sha", BLOCKING, detail)
        return

    patch_path = rec.path / patch_name
    try:
        patch_bytes = files.read_bytes(patch_path)
    except FileNotFoundError:
        patch_path = None
        if dirty:
            add(rid, "patch-applies", BLOCKING,
                f"code_ref.dirty is true but {patch_name} is missing; the patch is mandatory")
    except OSError as exc:
        add(rid, "patch-applies", BLOCKING, f"cannot read {patch_name}: {exc}")
        return
    else:
        applies, detail = git.patch_applies(sha, patch_bytes)
        if not applies:
            add(rid, "patch-applies", BLOCKING,
                f"{patch_name} does not apply cleanly at {sha}: {detail or 'git apply --cached --check failed'}")

    # Canonical hashes (fixed): config_hash = sha256(config bytes);
    # fingerprint = sha256(config + NUL + anchor sha + NUL + patch bytes).
    config = rec.path / "config.yaml"
    stored_hash = _hexstr(node.get("config_hash"))
    expected_hash = files.sha256(config)
    if stored_hash is None:
        add(rid, "fingerprint-recompute", BLOCKING, "executed node is missing config_hash")
    elif stored_hash.lower() != expected_hash:
        add(rid, "fingerprint-recompute", BLOCKING,
            f"config_hash {stored_hash} != recomputed {expected_hash} (config bytes drifted)")
    stored_fp = _hexstr(node.get("fingerprint"))
    expected_fp = files.fingerprint(config, sha, patch_path)
    if stored_fp is None:
        add(rid, "fingerprint-recompute", BLOCKING, "executed node is missing fingerprint")
    elif stored_fp.lower() != expected_fp:
        add(rid, "fingerprint-recompute", BLOCKING,
            f"fingerprint {stored_fp} != recomputed {expected_fp}")


# --------------------------------------------------------------------------
# Comparison checks
# --------------------------------------------------------------------------
def _check_comparisons(nodes_by_id, kinds, comparisons, invalid_nodes, add):
    def config_for(nid):
        rec = nodes_by_id.get(nid)
        return rec.config if rec is not None and rec.config_ok else {}

    for cid, data in comparisons.items():
        node_set = data.get("nodes")
        if not isinstance(node_set, list):
            add(cid, "comparison-structure", BLOCKING, "Comparison must carry a nodes list")
            node_set = []
        sample = data.get("sample")
        if not isinstance(sample, dict):
            add(cid, "comparison-structure", BLOCKING, "Comparison must carry a sample mapping")
            sample = {}
        claim = data.get("claim")
        if claim not in _CLAIMS:
            add(cid, "comparison-structure", BLOCKING,
                f"claim {claim!r} missing or not in confirmed|unconfirmed")

        arithmetic = _arithmetic_keys(data)
        if arithmetic:
            add(cid, "comparison-arithmetic", BLOCKING,
                f"stored arithmetic keys {arithmetic[:5]}; mean/range/delta stay derived")

        compared = set()
        for nid in node_set:
            if not isinstance(nid, str) or nid not in nodes_by_id:
                add(cid, "dangling-ref", BLOCKING, f"compared node {nid!r} does not exist")
            else:
                compared.add(nid)

        seen: set[str] = set()
        replicate_keys: set[tuple[str, int]] = set()
        populated_groups = 0

        for key, ids in sample.items():
            if not isinstance(key, str) or key not in compared:
                add(cid, "sample-membership", BLOCKING,
                    f"sample key {key!r} is not a compared node")
            if not isinstance(ids, list):
                add(cid, "sample-membership", BLOCKING,
                    f"sample[{key!r}] must be a list of node ids")
                continue
            usable_group = False
            for nid in ids:
                if not isinstance(nid, str) or nid not in nodes_by_id:
                    add(cid, "dangling-ref", BLOCKING, f"sample id {nid!r} does not exist")
                    continue
                if nid not in compared:
                    add(cid, "sample-membership", BLOCKING,
                        f"sample id {nid!r} does not belong to the compared node set")
                    continue
                if nid in seen:
                    add(cid, "sample-membership", BLOCKING, f"sample id {nid!r} is counted more than once")
                    continue
                seen.add(nid)
                if claim != "confirmed":
                    continue
                rec = nodes_by_id[nid]
                primary = rec.config.get("primary_metric")
                metrics = rec.node.get("metrics")
                name = primary.get("name") if isinstance(primary, dict) else None
                value = metrics.get(name) if isinstance(metrics, dict) and isinstance(name, str) else None
                if (nid in invalid_nodes or rec.status not in {"done", "pruned"}
                        or not finite_readout(value)):
                    add(cid, "confirmed-sample", BLOCKING,
                        f"sample id {nid!r} needs a valid successful execution and a finite Primary Metric")
                    continue
                usable_group = True
                replicate = init_replicate_key(nid, kinds, config_for)
                if replicate is not None:
                    replicate_keys.add(replicate)
            populated_groups += usable_group

        if claim == "confirmed":
            if populated_groups < 2:
                add(cid, "confirmed-sample", BLOCKING, "claim confirmed needs at least two populated sample groups")
            if len(replicate_keys) < 2:
                add(cid, "confirmed-replicates", BLOCKING,
                    f"claim confirmed needs >=2 independent init replicates in sample; found {len(replicate_keys)}")


def finite_readout(value) -> bool:
    return type(value) is int or type(value) is float and math.isfinite(value)


def init_replicate_key(nid: str, kinds: dict, config_for) -> tuple[str, int] | None:
    """Independent initialization identity within a replication family."""
    if kinds.get(nid) != "replication":
        return None
    config = config_for(nid)
    hyperparams, seed = config.get("hyperparams"), config.get("seed")
    if not isinstance(hyperparams, dict) or hyperparams.get("seed_semantics") != "init" or not _is_int(seed):
        return None
    family = nid
    visited = set()
    while kinds.get(family) == "replication":
        if family in visited:
            return None
        visited.add(family)
        parents = config_for(family).get("parents")
        if not isinstance(parents, list) or len(parents) != 1 or not isinstance(parents[0], str):
            return None
        family = parents[0]
        if config_for(family).get("seed") == seed:
            return None
    return family, seed


# --------------------------------------------------------------------------
# Decision checks
# --------------------------------------------------------------------------
def _check_decisions(nodes, nodes_by_id, comparisons, decisions, blocked, add):
    executed_refs: dict[str, int] = {}
    for rec in nodes.values():
        if rec.node_ok and rec.status in _EXECUTED:
            ref = rec.node.get("decision")
            if isinstance(ref, str):
                executed_refs[ref] = executed_refs.get(ref, 0) + 1

    for did, data in decisions.items():
        action = data.get("action")
        if action not in _ACTIONS:
            add(did, "decision-required", BLOCKING,
                f"action {action!r} missing or not in extend|prune|merge|stop")
        targets = data.get("targets")
        if not isinstance(targets, list):
            add(did, "decision-required", BLOCKING, "targets must be a list of node ids")
            targets = []
        for nid in targets:
            if not isinstance(nid, str) or nid not in nodes_by_id:
                add(did, "dangling-ref", BLOCKING, f"target {nid!r} does not exist")
        allowance = data.get("allowance")
        if not _is_int(allowance) or allowance < 1:
            add(did, "decision-required", BLOCKING,
                f"allowance {allowance!r} must be a positive integer")
        evidence = data.get("evidence")
        if evidence is None:
            add(did, "decision-required", BLOCKING, "evidence field is required")
            evidence = []
        refs, bad = _evidence_ids(evidence)
        if bad:
            add(did, "decision-required", BLOCKING,
                f"{bad} evidence entry/entries malformed (need Comparison ids or "
                "{kind: human-instruction, text: <non-empty string>})")
        confirmed = False
        for ref in refs:
            comparison = comparisons.get(ref)
            if comparison is None:
                add(did, "dangling-ref", BLOCKING, f"evidence ref {ref!r} does not resolve")
            elif comparison.get("claim") == "confirmed" and ref not in blocked:
                confirmed = True
        if action in {"prune", "merge"}:
            override = data.get("override")
            if not confirmed and not _nonempty_str(override):
                add(did, "graded-evidence", BLOCKING,
                    f"action {action!r} needs confirmed evidence or an explicit override statement")
        if _is_int(allowance) and allowance >= 1:
            used = executed_refs.get(did, 0)
            if used > allowance:
                add(did, "allowance-accounting", BLOCKING,
                    f"{used} executed nodes reference this Decision; allowance is {allowance}")


# --------------------------------------------------------------------------
# Registry checks
# --------------------------------------------------------------------------
def _registry_id(stem: str, data: dict) -> str | None:
    name = data.get("name")
    version = data.get("version")
    if _nonempty_str(name) and _is_int(version) and version >= 1:
        return f"{name}-v{version}"
    return None


def _registry_lookup(registry: dict, ref: str) -> bool:
    if ref in registry:
        return True
    return any(_registry_id(stem, data) == ref for stem, data in registry.items())


def _check_registry(root, registry, add):
    canonical: dict[str, list[str]] = {}
    for stem, data in registry.items():
        cid = _registry_id(stem, data)
        if cid is None:
            continue
        canonical.setdefault(cid, []).append(stem)
        if cid != stem:
            add(stem, "registry-id-unique", BLOCKING,
                f"filename id {stem!r} differs from declared name/version id {cid!r}")
    for cid, stems in canonical.items():
        if len(stems) > 1:
            for stem in stems:
                add(stem, "registry-id-unique", BLOCKING,
                    f"identity key {cid!r} shared by files {sorted(stems)}")

    for stem, data in registry.items():
        for field in ("name", "version", "components", "protocol"):
            if field not in data or data[field] is None:
                add(stem, "registry-required", BLOCKING, f"missing required field {field!r}")
        name = data.get("name")
        if not _nonempty_str(name):
            add(stem, "registry-required", BLOCKING, "name must be a non-empty slug string")
        version = data.get("version")
        if not _is_int(version) or version < 1:
            add(stem, "registry-required", BLOCKING, "version must be a positive integer")
        components = data.get("components")
        if not isinstance(components, list):
            add(stem, "registry-required", BLOCKING, "components must be a list")
            components = []
        for index, component in enumerate(components):
            if not isinstance(component, dict):
                add(stem, "registry-required", BLOCKING, f"component[{index}] must be a mapping")
                continue
            path = component.get("path")
            sha = _hexstr(component.get("sha256"))
            kind = component.get("kind")
            if not _nonempty_str(path):
                add(stem, "registry-required", BLOCKING, f"component[{index}] missing path")
            if sha is None:
                add(stem, "registry-required", BLOCKING, f"component[{index}] missing sha256")
            if kind not in _COMPONENT_KINDS:
                add(stem, "registry-required", BLOCKING,
                    f"component[{index}] kind {kind!r} not in {sorted(_COMPONENT_KINDS)}")
            if _nonempty_str(path) and kind in _COMPONENT_KINDS:
                if not (root / path).exists():
                    if kind in _IDENTITY_KINDS:
                        add(stem, "component-path", BLOCKING,
                            f"identity-bearing component ({kind}) path {path!r} does not exist")
                    else:
                        add(stem, "component-path", ADVISORY,
                            f"{kind} component path {path!r} absent (gitignored; hash-pinned)")
        supersedes = data.get("supersedes")
        if supersedes is not None:
            if not isinstance(supersedes, str) or not _registry_lookup(registry, supersedes):
                add(stem, "dangling-ref", BLOCKING,
                    f"supersedes ref {supersedes!r} does not resolve")

    # Advisory: component-hash equality across versions (surfaced, not refused).
    lineages: dict[str, list[tuple[int, str, dict]]] = {}
    for stem, data in registry.items():
        name = data.get("name")
        version = data.get("version")
        if _nonempty_str(name) and _is_int(version) and version >= 1:
            lineages.setdefault(name, []).append((version, stem, data))
    for name, versions in lineages.items():
        versions.sort(key=lambda item: item[0])
        for index, (version, stem, data) in enumerate(versions):
            components = data.get("components")
            if not isinstance(components, list):
                continue
            for component in components:
                if not isinstance(component, dict):
                    continue
                path = component.get("path")
                sha = _hexstr(component.get("sha256"))
                if not _nonempty_str(path) or sha is None:
                    continue
                for prior_version, prior_stem, prior_data in reversed(versions[:index]):
                    prior_components = prior_data.get("components")
                    if not isinstance(prior_components, list):
                        continue
                    match = next(
                        (c for c in prior_components
                         if isinstance(c, dict) and c.get("path") == path
                         and _hexstr(c.get("sha256")) == sha),
                        None,
                    )
                    if match is not None:
                        add(stem, "component-hash-equality", ADVISORY,
                            f"component {path!r} sha256 identical to {prior_stem} "
                            f"(v{prior_version}); surfaced, not refused")
                        break


# --------------------------------------------------------------------------
# Cross-node advisory: fingerprint collisions
# --------------------------------------------------------------------------
def _check_collisions(nodes, files, add):
    groups: dict[str, list[_NodeRec]] = {}
    for rec in nodes.values():
        if rec.status not in _EXECUTED or not rec.node_ok or not rec.config_ok:
            continue
        code_ref = rec.node.get("code_ref")
        sha = None
        if isinstance(code_ref, dict):
            sha = _hexstr(code_ref.get("sha"))
        elif isinstance(code_ref, str):
            sha = _hexstr(code_ref)
        if sha is None or not _SHA_RE.fullmatch(sha):
            continue
        patch_name = "patch.diff"
        if isinstance(code_ref, dict) and isinstance(code_ref.get("patch"), str) and code_ref["patch"]:
            patch_name = code_ref["patch"]
        patch_path = rec.path / patch_name
        try:
            files.read_bytes(patch_path)
        except FileNotFoundError:
            patch_path = None
        except OSError:
            continue
        fp = files.fingerprint(rec.path / "config.yaml", sha, patch_path)
        groups.setdefault(fp, []).append(rec)
    for fp, group in groups.items():
        if len(group) < 2:
            continue
        group.sort(key=lambda rec: (_seq(rec.id) or 0, rec.id))
        first = group[0]
        for rec in group[1:]:
            add(rec.id, "fingerprint-collision", ADVISORY,
                f"fingerprint identical to {first.id} (config+code); surface at BDP, not refused")


# --------------------------------------------------------------------------
# Optional Conclusion ledger (advisory only)
# --------------------------------------------------------------------------
def _check_ledger(root, nodes_by_id, comparisons, decisions, add):
    ledger = root / "conclusions.md"
    if not ledger.is_file():
        return
    try:
        text = ledger.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        add("conclusions.md", "conclusion-ledger", ADVISORY, f"cannot read ledger: {exc}")
        return

    entries: list[tuple[str, int, list[str]]] = []  # (id, number, body lines)
    current: tuple[str, int] | None = None
    body: list[str] = []
    for line in text.splitlines():
        match = _LEDGER_ENTRY_RE.match(line)
        if match:
            if current is not None:
                entries.append((current[0], current[1], body))
            raw = match.group(1)
            current = (raw.upper(), int(raw[1:]))
            body = [line]
        elif current is not None:
            body.append(line)
    if current is not None:
        entries.append((current[0], current[1], body))

    seen: dict[str, str] = {}
    previous: int | None = None
    for entry_id, number, lines in entries:
        if entry_id in seen:
            add(entry_id, "conclusion-ledger", ADVISORY,
                f"conclusion id {entry_id} is not unique in the ledger")
        seen[entry_id] = entry_id
        if previous is not None and number < previous:
            add(entry_id, "conclusion-ledger", ADVISORY,
                f"conclusion id {entry_id} breaks monotonic order (after C{previous:02d})")
        previous = number
        for ref in set(_LEDGER_REF_RE.findall("\n".join(lines))):
            if not _ledger_ref_resolves(ref, nodes_by_id, comparisons, decisions):
                add(entry_id, "conclusion-ledger", ADVISORY,
                    f"evidence ref {ref!r} does not resolve to a node/Comparison/Decision")


def _ledger_ref_resolves(ref, nodes_by_id, comparisons, decisions) -> bool:
    prefix = ref[0]
    index = {"n": nodes_by_id, "c": comparisons, "d": decisions}[prefix]
    if ref in index:
        return True
    if "-" not in ref:  # bare sequence prefix, e.g. n001
        matches = [key for key in index if key == ref or key.startswith(ref + "-")]
        return len(matches) == 1
    return False


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(args[0]) if args else Path.cwd()
    findings = scan(root)
    blocking = sorted((f for f in findings if f.severity == BLOCKING),
                      key=lambda f: (f.record_id, f.rule, f.detail))
    advisory = sorted((f for f in findings if f.severity == ADVISORY),
                      key=lambda f: (f.record_id, f.rule, f.detail))
    for label, group in (("BLOCKING", blocking), ("ADVISORY", advisory)):
        if group:
            print(f"{label} ({len(group)}):")
            for finding in group:
                print(f"  {finding.record_id}: {finding.rule} — {finding.detail}")
    if not findings:
        print("validate: no findings (store clean)")
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
