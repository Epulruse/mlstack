"""Tests for scripts/validate.py — the spec §10 write-time validation checklist.

Fixtures are temp-dir stores (git-initialized where code_ref checks need it).
Run from repo root:
    .venv\\Scripts\\python.exe -m unittest discover -s tests -p test_validate.py -v
"""
from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import validate  # noqa: E402
import yaml  # noqa: E402

_OMIT = object()  # sentinel: omit the field entirely


def _git(root: Path, *args: str, text: bool = True):
    return subprocess.run(
        ["git", *args], cwd=str(root), capture_output=True, text=text, check=True
    )


def _dump(data) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


class Store:
    """Temp-dir store builder producing spec-conformant records by default."""

    def __init__(self, root: Path):
        self.root = root
        for dirname in ("experiments", "comparisons", "decisions", "datasets", "data", "src"):
            (root / dirname).mkdir(parents=True, exist_ok=True)
        (root / "src" / "run.py").write_text("print('run')\n", encoding="utf-8")
        (root / "data" / "ratings.csv").write_text("id,rating\n1,0.5\n", encoding="utf-8")
        (root / "data" / "features.npz").write_text("features\n", encoding="utf-8")
        _git(root, "init", "-b", "main")
        _git(root, "config", "user.email", "test@example.com")
        _git(root, "config", "user.name", "Test")
        _git(root, "add", "-A")
        _git(root, "commit", "-m", "init")
        self.sha = _git(root, "rev-parse", "HEAD").stdout.strip()

    # -- records -----------------------------------------------------------
    def config_dict(self, nid, parents=(), seed=1, semantics="init",
                    primary="holdout.v_rmse", direction="minimize", dataset="ds-a-v1",
                    hypothesis=None, extra=None):
        cfg = {
            "hypothesis": hypothesis or f"Does {nid} improve the primary?",
            "parents": list(parents),
            "entrypoint": "src/run.py",
            "seed": seed,
            "data": {"paths": ["data/ratings.csv", "data/features.npz"]},
            "hyperparams": {"seed_semantics": semantics, "alpha": 1.0},
            "primary_metric": {"name": primary, "direction": direction},
        }
        if dataset is not None:
            cfg["data"]["dataset"] = dataset
        if extra:
            cfg.update(extra)
        return cfg

    def node(self, nid, status="done", parents=(), seed=1, semantics="init",
             primary="holdout.v_rmse", metrics=None, decision="d001-init",
             dataset="ds-a-v1", sha=None, dirty=False, patch=None, cfg_extra=None,
             node_extra=None, hypothesis=None, derivation=None,
             created_at="2026-11-01T00:00:00Z", fingerprint=None, config_hash=None):
        ndir = self.root / "experiments" / nid
        ndir.mkdir(parents=True, exist_ok=True)
        cfg = self.config_dict(nid, parents, seed, semantics, primary,
                               dataset=dataset, hypothesis=hypothesis, extra=cfg_extra)
        (ndir / "config.yaml").write_text(_dump(cfg), encoding="utf-8")
        cfg_bytes = (ndir / "config.yaml").read_bytes()
        anchor = self.sha if sha is None else sha
        patch_bytes = b""
        if patch is not None:
            (ndir / "patch.diff").write_bytes(patch)
            patch_bytes = patch
        node = {
            "id": nid,
            "title": nid,
            "status": status,
            "config_ref": "config.yaml",
            "config_hash": (validate._config_hash(cfg_bytes)
                            if config_hash is None else config_hash),
            "code_ref": {"sha": anchor, "dirty": dirty, "patch": "patch.diff"},
            "fingerprint": (validate._fingerprint(cfg_bytes, anchor, patch_bytes)
                            if fingerprint is None else fingerprint),
            "created_at": created_at,
            "out_dir": f"runs/{nid}",
        }
        if metrics is not _OMIT:
            node["metrics"] = (
                {primary: 0.5, "holdout.n": 10} if metrics is None else metrics
            )
        if parents:
            node["derivation"] = (
                f"Builds on {', '.join(parents)}." if derivation is None else derivation
            )
        if decision is not None:
            node["decision"] = decision
        if node_extra:
            node.update(node_extra)
        (ndir / "node.yaml").write_text(_dump(node), encoding="utf-8")
        return ndir

    def comparison(self, cid, nodes, sample, claim="unconfirmed", extra=None):
        data = {
            "id": cid, "title": cid, "nodes": list(nodes),
            "question": "Which branch is better?", "sample": sample,
            "claim": claim, "verdict": "Side by side.",
            "created_at": "2026-11-02T00:00:00Z",
        }
        if extra:
            data.update(extra)
        (self.root / "comparisons" / f"{cid}.yaml").write_text(_dump(data), encoding="utf-8")

    def decision(self, did, action="extend", targets=(), allowance=3, evidence=(),
                 override=None, created_at="2026-11-01T12:00:00Z", extra=None):
        data = {
            "id": did, "action": action, "targets": list(targets),
            "allowance": allowance, "evidence": list(evidence),
            "created_at": created_at,
        }
        if override is not None:
            data["override"] = override
        if extra:
            data.update(extra)
        (self.root / "decisions" / f"{did}.yaml").write_text(_dump(data), encoding="utf-8")

    def dataset(self, stem, name=None, version=None, components=None, protocol=None,
                supersedes=None, omit=()):
        if name is None:
            name = stem.rsplit("-v", 1)[0]
        if version is None:
            version = int(stem.rsplit("-v", 1)[1])
        if components is None:
            components = [
                {"path": "data/ratings.csv", "sha256": "a" * 64, "kind": "ratings"},
                {"path": "data/features.npz", "sha256": "b" * 64, "kind": "features"},
            ]
        if protocol is None:
            protocol = {"split_kind": "family-isolated",
                        "source": "data/ratings.csv", "panels": ["holdout"]}
        data = {"name": name, "version": version, "components": components,
                "protocol": protocol}
        if supersedes is not None:
            data["supersedes"] = supersedes
        for field in omit:
            data.pop(field, None)
        (self.root / "datasets" / f"{stem}.yaml").write_text(_dump(data), encoding="utf-8")

    def baseline(self):
        """A clean store: 1 draft + 2 init replications, comparison, decision."""
        self.dataset("ds-a-v1")
        self.node("n001-base", seed=1)
        self.node("n002-rep", parents=["n001-base"], seed=2)
        self.node("n003-rep2", parents=["n001-base"], seed=3)
        self.comparison(
            "c001-cmp",
            nodes=["n001-base", "n002-rep", "n003-rep2"],
            sample={"n001-base": ["n001-base"],
                    "n002-rep": ["n002-rep", "n003-rep2"]},
            claim="confirmed",
        )
        self.decision("d001-init", action="extend",
                      targets=["n001-base", "n002-rep", "n003-rep2"],
                      allowance=5, evidence=["c001-cmp"])

    # -- mutation helpers ----------------------------------------------------
    def rewrite_node(self, nid, fn):
        path = self.root / "experiments" / nid / "node.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        fn(data)
        path.write_text(_dump(data), encoding="utf-8")

    def rewrite_config(self, nid, fn):
        """Mutate config.yaml and refresh the canonical hashes in node.yaml."""
        cpath = self.root / "experiments" / nid / "config.yaml"
        cfg = yaml.safe_load(cpath.read_text(encoding="utf-8"))
        fn(cfg)
        cpath.write_text(_dump(cfg), encoding="utf-8")
        cfg_bytes = cpath.read_bytes()
        ppath = self.root / "experiments" / nid / "patch.diff"
        patch_bytes = ppath.read_bytes() if ppath.is_file() else b""

        def refresh(node):
            sha = node["code_ref"]["sha"]
            node["config_hash"] = validate._config_hash(cfg_bytes)
            node["fingerprint"] = validate._fingerprint(cfg_bytes, sha, patch_bytes)

        self.rewrite_node(nid, refresh)

    def rewrite_decision(self, did, fn):
        path = self.root / "decisions" / f"{did}.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        fn(data)
        path.write_text(_dump(data), encoding="utf-8")

    def write_text(self, relpath, text):
        (self.root / relpath).write_text(text, encoding="utf-8")

    def snapshot(self) -> dict:
        files = {}
        for dirname in ("experiments", "comparisons", "decisions", "datasets"):
            for path in sorted((self.root / dirname).rglob("*")):
                if path.is_file():
                    files[str(path)] = path.read_bytes()
        return files


# --------------------------------------------------------------------------
# assertion helpers
# --------------------------------------------------------------------------
def blocking_rules(findings):
    return {f.rule for f in findings if f.severity == validate.BLOCKING}


def advisory_rules(findings):
    return {f.rule for f in findings if f.severity == validate.ADVISORY}


def run_main(root: Path):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = validate.main([str(root)])
    return code, buf.getvalue()


class _StoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.store = Store(self.root)

    def assert_blocking(self, rule, findings=None):
        findings = validate.scan(self.root) if findings is None else findings
        self.assertIn(rule, blocking_rules(findings),
                      f"expected blocking {rule!r}; got {findings}")
        code, _ = run_main(self.root)
        self.assertEqual(code, 1)

    def assert_advisory_only(self, rule):
        findings = validate.scan(self.root)
        self.assertIn(rule, advisory_rules(findings),
                      f"expected advisory {rule!r}; got {findings}")
        self.assertEqual(blocking_rules(findings), set())
        code, _ = run_main(self.root)
        self.assertEqual(code, 0)


# --------------------------------------------------------------------------
# clean store / interface
# --------------------------------------------------------------------------
class CleanStoreTests(_StoreTest):
    def test_clean_store_no_findings_exit_0(self):
        self.store.baseline()
        self.assertEqual(validate.scan(self.root), [])
        code, out = run_main(self.root)
        self.assertEqual(code, 0)
        self.assertIn("no findings", out)

    def test_empty_store_clean(self):
        self.assertEqual(validate.scan(self.root), [])
        self.assertEqual(run_main(self.root)[0], 0)

    def test_missing_root_is_blocking(self):
        findings = validate.scan(self.root / "does-not-exist")
        self.assertIn("record-read", blocking_rules(findings))

    def test_scan_batches_anchors_and_checks_patches_without_writing_repo(self):
        self.store.baseline()
        run_py = self.root / "src" / "run.py"
        run_py.write_text("print('dirty fix')\n", encoding="utf-8")
        patch = subprocess.run(
            ["git", "diff", "HEAD", "--binary"], cwd=str(self.root),
            capture_output=True, check=True,
        ).stdout
        _git(self.root, "checkout", "--", "src/run.py")
        self.store.node("n004-dirty", dirty=True, patch=patch)
        _git(self.root, "commit", "--allow-empty", "-m", "another anchor")
        second_sha = _git(self.root, "rev-parse", "HEAD").stdout.strip()
        self.store.node("n005-dirty", seed=5, sha=second_sha, dirty=True, patch=patch)
        self.store.node("n006-clean", seed=6, sha=_git(self.root, "rev-parse", "HEAD").stdout.strip())
        self.store.node("n007-duplicate-patch", seed=7, dirty=True, patch=patch)
        self.store.rewrite_decision("d001-init", lambda d: d.update(allowance=7))
        _git(self.root, "config", "core.splitIndex", "true")
        before = self.store.snapshot()
        git_dir = self.root / ".git"
        git_before = {p: p.read_bytes() for p in git_dir.rglob("*") if p.is_file()}
        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        temp = Path(tempdir.name)
        # The scan must not assume a pristine global temp directory.
        real_run = subprocess.run
        with mock.patch.object(tempfile, "tempdir", str(temp)), \
                mock.patch.object(validate.subprocess, "run", wraps=real_run) as proc:
            findings = validate.scan(self.root)
        self.assertEqual(findings, [])
        self.assertEqual(self.store.snapshot(), before)
        self.assertEqual({p: p.read_bytes() for p in git_dir.rglob("*") if p.is_file()}, git_before)
        self.assertEqual(list(temp.iterdir()), [])
        commands = [call.args[0] for call in proc.call_args_list]
        self.assertEqual(sum("cat-file" in args for args in commands), 1)
        self.assertEqual(sum("read-tree" in args for args in commands), 2)
        self.assertEqual(sum("apply" in args for args in commands), 2)
        self.assertFalse(any("worktree" in args for args in commands))

    def test_main_uses_cwd_when_argv_none(self):
        self.store.baseline()
        buf = io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(buf), \
                mock.patch.object(sys, "argv", ["validate.py"]):
            code = validate.main(None)
        self.assertEqual(code, 0)
        self.assertIn("no findings", buf.getvalue())


# --------------------------------------------------------------------------
# blocking rules
# --------------------------------------------------------------------------
class BlockingGraphTests(_StoreTest):
    def test_dangling_parent(self):
        self.store.baseline()
        self.store.node("n004-x", parents=["n099-nope"])
        self.assert_blocking("dangling-ref")

    def test_non_executed_parent(self):
        self.store.baseline()
        self.store.node("n004-plan", status="planned", metrics=_OMIT, decision=None)
        self.store.node("n005-child", parents=["n004-plan"])
        self.assert_blocking("parent-executed")

    def test_parent_sequence_must_be_lower(self):
        self.store.baseline()
        self.store.node("n000-late", parents=["n001-base"])
        self.assert_blocking("parent-sequence")

    def test_duplicate_yaml_keys(self):
        self.store.baseline()
        path = self.root / "experiments" / "n001-base" / "node.yaml"
        path.write_text(path.read_text(encoding="utf-8") + "status: failed\n",
                        encoding="utf-8")
        findings = validate.scan(self.root)
        self.assert_blocking("duplicate-keys", findings)
        dup = [f for f in findings if f.rule == "duplicate-keys"]
        self.assertIn("status", dup[0].detail)

    def test_duplicate_keys_in_config_and_other_records(self):
        self.store.baseline()
        cpath = self.root / "experiments" / "n001-base" / "config.yaml"
        cpath.write_text(cpath.read_text(encoding="utf-8") + "seed: 99\n",
                         encoding="utf-8")
        dpath = self.root / "decisions" / "d001-init.yaml"
        dpath.write_text(dpath.read_text(encoding="utf-8") + "allowance: 9\n",
                         encoding="utf-8")
        findings = validate.scan(self.root)
        self.assert_blocking("duplicate-keys", findings)
        records = {f.record_id for f in findings if f.rule == "duplicate-keys"}
        self.assertEqual(records, {"n001-base", "d001-init"})

    def test_unparseable_yaml_is_blocking(self):
        self.store.baseline()
        self.store.write_text("experiments/n001-base/node.yaml", "id: [unclosed\n")
        self.assert_blocking("yaml-parse")

    def test_missing_record_file_is_blocking(self):
        self.store.baseline()
        (self.root / "experiments" / "n001-base" / "config.yaml").unlink()
        self.assert_blocking("record-read")

    def test_id_directory_out_dir_agreement(self):
        self.store.baseline()
        self.store.node("n004-x")
        self.store.rewrite_node("n004-x", lambda n: n.update(id="n005-other"))
        self.assert_blocking("id-agreement")

    def test_out_dir_name_mismatch(self):
        self.store.baseline()
        self.store.node("n004-x", node_extra={"out_dir": "runs/n999-other"})
        self.assert_blocking("id-agreement")

    def test_debug_cap_fourth_consecutive(self):
        self.store.baseline()
        self.store.rewrite_decision("d001-init", lambda d: d.update(allowance=20))
        self.store.node("n004-fail", status="failed", parents=["n001-base"],
                        cfg_extra={"hyperparams": {"seed_semantics": "init", "alpha": 2.0}})
        self.store.node("n005-d1", status="failed", parents=["n004-fail"])
        self.store.node("n006-d2", status="failed", parents=["n005-d1"])
        self.store.node("n007-d3", status="failed", parents=["n006-d2"])
        self.store.node("n008-d4", status="done", parents=["n007-d3"])
        findings = validate.scan(self.root)
        self.assert_blocking("debug-cap", findings)
        capped = [f for f in findings if f.rule == "debug-cap"]
        self.assertEqual([f.record_id for f in capped], ["n008-d4"])

    def test_debug_cap_three_is_allowed(self):
        self.store.baseline()
        self.store.rewrite_decision("d001-init", lambda d: d.update(allowance=20))
        self.store.node("n004-fail", status="failed", parents=["n001-base"],
                        cfg_extra={"hyperparams": {"seed_semantics": "init", "alpha": 2.0}})
        self.store.node("n005-d1", status="failed", parents=["n004-fail"])
        self.store.node("n006-d2", status="failed", parents=["n005-d1"])
        self.store.node("n007-d3", status="done", parents=["n006-d2"])
        self.assertNotIn("debug-cap", blocking_rules(validate.scan(self.root)))

    def test_debug_cap_resets_with_new_decision_ref(self):
        self.store.baseline()
        self.store.rewrite_decision("d001-init", lambda d: d.update(allowance=20))
        self.store.node("n004-fail", status="failed", parents=["n001-base"],
                        cfg_extra={"hyperparams": {"seed_semantics": "init", "alpha": 2.0}})
        self.store.node("n005-d1", status="failed", parents=["n004-fail"])
        self.store.node("n006-d2", status="failed", parents=["n005-d1"])
        self.store.node("n007-d3", status="failed", parents=["n006-d2"])
        self.store.node("n008-d4", status="done", parents=["n007-d3"], decision="d002-re")
        self.store.decision("d002-re", targets=["n008-d4"], allowance=3,
                            evidence=["c001-cmp"])
        self.assertNotIn("debug-cap", blocking_rules(validate.scan(self.root)))

    def test_debug_cap_resets_with_intervening_decision_timestamp(self):
        self.store.baseline()
        self.store.rewrite_decision(
            "d001-init",
            lambda d: d.update(allowance=20, created_at="2026-10-31T00:00:00Z"))
        self.store.node("n004-fail", status="failed", parents=["n001-base"],
                        created_at="2026-11-01T00:00:00Z",
                        cfg_extra={"hyperparams": {"seed_semantics": "init", "alpha": 2.0}})
        self.store.node("n005-d1", status="failed", parents=["n004-fail"],
                        created_at="2026-11-02T00:00:00Z")
        self.store.node("n006-d2", status="failed", parents=["n005-d1"],
                        created_at="2026-11-03T00:00:00Z")
        self.store.node("n007-d3", status="failed", parents=["n006-d2"],
                        created_at="2026-11-04T00:00:00Z")
        self.store.node("n008-d4", status="done", parents=["n007-d3"],
                        created_at="2026-11-06T00:00:00Z")
        self.store.decision("d002-re", targets=["n008-d4"], allowance=3,
                            evidence=["c001-cmp"], created_at="2026-11-05T00:00:00Z")
        self.assertNotIn("debug-cap", blocking_rules(validate.scan(self.root)))


class BlockingSchemaTests(_StoreTest):
    def test_bad_seed_semantics(self):
        self.store.baseline()
        self.store.node("n004-x", semantics="bogus")
        self.assert_blocking("seed-semantics")

    def test_missing_seed_semantics(self):
        self.store.baseline()
        self.store.node("n004-x", cfg_extra={"hyperparams": {"alpha": 1.0}})
        self.assert_blocking("seed-semantics")

    def test_null_metric(self):
        self.store.baseline()
        self.store.node("n004-x", metrics={"holdout.v_rmse": None, "holdout.n": 5})
        self.assert_blocking("metrics-valid")

    def test_nan_metric(self):
        self.store.baseline()
        self.store.node("n004-x", metrics={"holdout.v_rmse": float("nan")})
        self.assert_blocking("metrics-valid")

    def test_nested_metric_not_flat(self):
        self.store.baseline()
        self.store.node("n004-x", metrics={"holdout": {"v_rmse": 0.5}})
        self.assert_blocking("metrics-valid")

    def test_required_derivation_with_parents(self):
        self.store.baseline()
        self.store.node("n004-x", parents=["n001-base"], derivation="")
        self.assert_blocking("required-fields")

    def test_required_primary_name_and_direction(self):
        self.store.baseline()
        self.store.node("n004-x", cfg_extra={"primary_metric": {"name": "holdout.v_rmse"}})
        self.assert_blocking("required-fields")

    def test_primary_may_not_name_diagnostic_count(self):
        self.store.baseline()
        self.store.node("n004-x", primary="holdout.n")
        self.assert_blocking("primary-not-diagnostic")

    def test_primary_may_not_name_gate_key(self):
        self.store.baseline()
        self.store.node("n004-x", primary="gate.rmse_budget")
        self.assert_blocking("primary-not-diagnostic")

    def test_malformed_uncertainty_axes_label(self):
        self.store.baseline()
        self.store.node("n004-x", cfg_extra={"uncertainty_axes": {"fold.*": ""}})
        self.assert_blocking("uncertainty-axes")

    def test_malformed_uncertainty_axes_not_mapping(self):
        self.store.baseline()
        self.store.node("n004-x", cfg_extra={"uncertainty_axes": ["fold"]})
        self.assert_blocking("uncertainty-axes")

    def test_invalid_status(self):
        self.store.baseline()
        self.store.node("n004-x", status="finished")
        self.assert_blocking("required-fields")


class BlockingExecutionTests(_StoreTest):
    def test_fingerprint_recompute_mismatch(self):
        self.store.baseline()
        self.store.node("n004-x", fingerprint="0" * 64)
        self.assert_blocking("fingerprint-recompute")

    def test_config_hash_mismatch(self):
        self.store.baseline()
        self.store.node("n004-x", config_hash="0" * 64)
        self.assert_blocking("fingerprint-recompute")

    def test_post_freeze_config_drift_detected(self):
        self.store.baseline()
        cpath = self.root / "experiments" / "n001-base" / "config.yaml"
        cfg = yaml.safe_load(cpath.read_text(encoding="utf-8"))
        cfg["seed"] = 999  # drift without refreshing hashes
        cpath.write_text(_dump(cfg), encoding="utf-8")
        self.assert_blocking("fingerprint-recompute")

    def test_code_ref_sha_must_exist(self):
        self.store.baseline()
        self.store.node("n004-x", sha="f" * 40)
        self.assert_blocking("code-ref-sha")

    def test_executed_node_needs_code_ref(self):
        self.store.baseline()
        self.store.node("n004-x")
        self.store.rewrite_node("n004-x", lambda n: n.pop("code_ref"))
        self.assert_blocking("code-ref-sha")

    def test_dirty_patch_applies_cleanly(self):
        self.store.baseline()
        run_py = self.root / "src" / "run.py"
        run_py.write_text("print('dirty fix')\n", encoding="utf-8")
        patch = subprocess.run(
            ["git", "diff", "HEAD", "--binary"], cwd=str(self.root),
            capture_output=True, check=True,
        ).stdout
        _git(self.root, "checkout", "--", "src/run.py")
        self.store.node("n004-dirty", dirty=True, patch=patch)
        self.assertEqual(validate.scan(self.root), [])

    def test_bad_patch_does_not_apply(self):
        self.store.baseline()
        patch = b"this is not a valid patch\n"
        self.store.node("n004-x", dirty=True, patch=patch)
        self.store.node("n005-y", seed=5, dirty=True, patch=patch)
        with mock.patch.object(validate.subprocess, "run", wraps=subprocess.run) as proc:
            findings = validate.scan(self.root)
        self.assertEqual([f.record_id for f in findings if f.rule == "patch-applies"],
                         ["n004-x", "n005-y"])
        self.assertEqual(sum("apply" in call.args[0] for call in proc.call_args_list), 1)

    def test_dirty_without_patch_is_blocking(self):
        self.store.baseline()
        self.store.node("n004-x", dirty=True)
        self.assert_blocking("patch-applies")

    def test_executed_node_decision_ref_must_resolve(self):
        self.store.baseline()
        self.store.node("n004-x", decision="d099-nope")
        self.assert_blocking("dangling-ref")

    def test_executed_node_missing_decision_ref(self):
        self.store.baseline()
        self.store.node("n004-x", decision=None)
        self.assert_blocking("dangling-ref")

    def test_dataset_ref_must_resolve(self):
        self.store.baseline()
        self.store.node("n004-x", dataset="ds-a-v99")
        self.assert_blocking("dangling-ref")


class BlockingComparisonTests(_StoreTest):
    def test_missing_sample_and_claim(self):
        self.store.baseline()
        self.store.comparison("c002-x", nodes=["n001-base", "n002-rep"],
                              sample={"n001-base": ["n001-base"]}, claim="confirmed",
                              extra={"claim": None, "sample": None})
        findings = validate.scan(self.root)
        self.assert_blocking("comparison-structure", findings)
        structure = [f for f in findings if f.rule == "comparison-structure"]
        self.assertTrue(any("sample" in f.detail for f in structure))
        self.assertTrue(any("claim" in f.detail for f in structure))

    def test_stored_arithmetic_mean(self):
        self.store.baseline()
        self.store.comparison("c002-x", nodes=["n001-base", "n002-rep"],
                              sample={"n001-base": ["n001-base"]},
                              extra={"mean_v_rmse": 0.5})
        self.assert_blocking("comparison-arithmetic")

    def test_stored_arithmetic_nested_delta(self):
        self.store.baseline()
        self.store.comparison("c002-x", nodes=["n001-base", "n002-rep"],
                              sample={"n001-base": ["n001-base"]},
                              extra={"stats": {"delta": 0.1, "range": [0.1, 0.2]}})
        self.assert_blocking("comparison-arithmetic")

    def test_sample_id_outside_compared_set(self):
        self.store.baseline()
        self.store.comparison("c002-x", nodes=["n001-base", "n002-rep"],
                              sample={"n001-base": ["n001-base", "n003-rep2"]})
        self.assert_blocking("sample-membership")

    def test_sample_id_dangling(self):
        self.store.baseline()
        self.store.comparison("c002-x", nodes=["n001-base", "n002-rep"],
                              sample={"n001-base": ["n099-nope"]})
        self.assert_blocking("dangling-ref")

    def test_confirmed_with_less_than_two_replicates(self):
        self.store.baseline()
        self.store.comparison("c002-x", nodes=["n001-base", "n002-rep"],
                              sample={"n001-base": ["n001-base"],
                                      "n002-rep": ["n002-rep"]},
                              claim="confirmed")
        self.assert_blocking("confirmed-replicates")

    def test_confirmed_subset_semantics_not_independent(self):
        self.store.dataset("ds-a-v1")
        self.store.node("n001-base", seed=1)
        self.store.node("n002-sub", parents=["n001-base"], seed=2, semantics="subset")
        self.store.node("n003-sub2", parents=["n001-base"], seed=3, semantics="subset")
        self.store.comparison("c001-cmp",
                              nodes=["n001-base", "n002-sub", "n003-sub2"],
                              sample={"n001-base": ["n001-base", "n002-sub", "n003-sub2"]},
                              claim="confirmed")
        self.store.decision("d001-init", targets=["n001-base", "n002-sub", "n003-sub2"],
                            allowance=5, evidence=["c001-cmp"])
        self.assert_blocking("confirmed-replicates")

    def test_confirmed_with_two_init_replicates_passes(self):
        self.store.baseline()  # c001-cmp is confirmed with 2 init replicates
        self.assertEqual(validate.scan(self.root), [])


    def test_confirmation_rejects_duplicate_sample_and_cannot_authorize_prune(self):
        self.store.baseline()
        base, rep = "n001-base", "n002-rep"
        self.store.comparison("c001-cmp", nodes=[base, rep],
                              sample={base: [base], rep: [rep, rep]}, claim="confirmed")
        self.store.decision("d002-prune", action="prune", targets=[base], evidence=["c001-cmp"])
        findings = validate.scan(self.root)
        self.assert_blocking("sample-membership", findings)
        self.assert_blocking("graded-evidence", findings)

    def test_confirmation_requires_successful_readouts_and_distinct_init_seeds(self):
        self.store.baseline()
        rep = "n003-rep2"
        for status, seed, metrics, rule in (
            ("planned", 3, None, "confirmed-sample"),
            ("failed", 3, None, "confirmed-sample"),
            ("done", 3, {}, "confirmed-sample"),
            ("done", 2, None, "confirmed-replicates"),
            ("done", 1, None, "confirmed-replicates"),
        ):
            with self.subTest(status=status, seed=seed, metrics=metrics):
                self.store.node(rep, parents=["n001-base"], status=status, seed=seed, metrics=metrics)
                self.assert_blocking(rule)

class BlockingDecisionTests(_StoreTest):
    def test_allowance_overage(self):
        self.store.baseline()  # 3 executed nodes under d001
        self.store.rewrite_decision("d001-init", lambda d: d.update(allowance=2))
        self.assert_blocking("allowance-accounting")

    def test_allowance_equal_is_fine(self):
        self.store.baseline()
        self.store.rewrite_decision("d001-init", lambda d: d.update(allowance=3))
        self.assertEqual(validate.scan(self.root), [])

    def test_bad_action(self):
        self.store.baseline()
        self.store.decision("d002-x", action="bogus", targets=["n001-base"],
                            evidence=["c001-cmp"])
        self.assert_blocking("decision-required")

    def test_allowance_not_positive_int(self):
        self.store.baseline()
        self.store.decision("d002-x", targets=["n001-base"], allowance=0,
                            evidence=["c001-cmp"])
        self.assert_blocking("decision-required")

    def test_missing_evidence_field(self):
        self.store.baseline()
        self.store.decision("d002-x", targets=["n001-base"], extra={"evidence": None})
        self.assert_blocking("decision-required")

    def test_dangling_targets_and_evidence(self):
        self.store.baseline()
        self.store.decision("d002-x", targets=["n099-nope"], evidence=["c099-nope"])
        findings = validate.scan(self.root)
        self.assert_blocking("dangling-ref", findings)
        details = " ".join(f.detail for f in findings if f.rule == "dangling-ref")
        self.assertIn("n099-nope", details)
        self.assertIn("c099-nope", details)

    def test_prune_needs_confirmed_or_override(self):
        self.store.baseline()
        self.store.comparison("c002-x", nodes=["n001-base", "n002-rep"],
                              sample={"n001-base": ["n001-base"]}, claim="unconfirmed")
        self.store.decision("d002-x", action="prune", targets=["n002-rep"],
                            evidence=["c002-x"])
        self.assert_blocking("graded-evidence")

    def test_prune_with_override_passes(self):
        self.store.baseline()
        self.store.comparison("c002-x", nodes=["n001-base", "n002-rep"],
                              sample={"n001-base": ["n001-base"]}, claim="unconfirmed")
        self.store.decision("d002-x", action="prune", targets=["n002-rep"],
                            evidence=["c002-x"],
                            override="Human judgement: branch is dead despite the data.")
        self.assertNotIn("graded-evidence", blocking_rules(validate.scan(self.root)))

    def test_prune_with_confirmed_evidence_passes(self):
        self.store.baseline()
        self.store.decision("d002-x", action="prune", targets=["n002-rep"],
                            evidence=["c001-cmp"])
        self.assertNotIn("graded-evidence", blocking_rules(validate.scan(self.root)))

    def test_extend_may_rest_on_unconfirmed(self):
        self.store.baseline()
        self.store.comparison("c002-x", nodes=["n001-base", "n002-rep"],
                              sample={"n001-base": ["n001-base"]}, claim="unconfirmed")
        self.store.decision("d002-x", action="extend", targets=["n002-rep"],
                            evidence=["c002-x"])
        self.assertNotIn("graded-evidence", blocking_rules(validate.scan(self.root)))


class BlockingRegistryTests(_StoreTest):
    def test_missing_registry_field(self):
        self.store.baseline()
        self.store.dataset("ds-a-v2", supersedes="ds-a-v1", omit=("protocol",))
        self.assert_blocking("registry-required")

    def test_component_missing_kind(self):
        self.store.baseline()
        self.store.dataset("ds-a-v2", supersedes="ds-a-v1",
                           components=[{"path": "data/ratings.csv", "sha256": "a" * 64}])
        self.assert_blocking("registry-required")

    def test_supersedes_dangling(self):
        self.store.baseline()
        self.store.dataset("ds-a-v2", supersedes="ds-a-v99")
        self.assert_blocking("dangling-ref")

    def test_registry_id_unique(self):
        self.store.baseline()
        self.store.dataset("ds-a-v2", supersedes="ds-a-v1")
        self.store.dataset("ds-a-v2-copy", name="ds-a", version=2)
        self.assert_blocking("registry-id-unique")

    def test_identity_component_path_must_exist(self):
        self.store.baseline()
        self.store.dataset("ds-a-v2", supersedes="ds-a-v1",
                           components=[{"path": "data/absent.csv",
                                        "sha256": "c" * 64, "kind": "ratings"}])
        findings = validate.scan(self.root)
        self.assert_blocking("component-path", findings)
        comp = [f for f in findings if f.rule == "component-path"]
        self.assertTrue(all(f.severity == validate.BLOCKING for f in comp))


# --------------------------------------------------------------------------
# advisory rules (never affect the exit code)
# --------------------------------------------------------------------------
class AdvisoryTests(_StoreTest):
    def test_fingerprint_collision_surfaced_not_refused(self):
        self.store.baseline()
        self.store.node("n004-twin", hypothesis="Does n001-base improve the primary?")
        findings = validate.scan(self.root)
        self.assert_advisory_only("fingerprint-collision")
        coll = [f for f in findings if f.rule == "fingerprint-collision"]
        self.assertEqual(coll[0].record_id, "n004-twin")
        self.assertIn("n001-base", coll[0].detail)

    def test_primary_missing_in_metrics(self):
        self.store.baseline()
        self.store.node("n004-x", metrics={"holdout.n": 10})
        self.assert_advisory_only("primary-missing")

    def test_dataset_absence_identity_undeclared(self):
        self.store.baseline()
        self.store.node("n004-x", dataset=None)
        self.assert_advisory_only("identity-undeclared")

    def test_corpus_component_path_missing_advisory(self):
        self.store.baseline()
        self.store.dataset("ds-a-v2", supersedes="ds-a-v1",
                           components=[{"path": "data/absent-corpus.npz",
                                        "sha256": "d" * 64, "kind": "corpus"}])
        self.assert_advisory_only("component-path")

    def test_component_hash_equality_across_versions(self):
        self.store.baseline()
        self.store.dataset("ds-a-v2", supersedes="ds-a-v1")  # same component hashes
        findings = validate.scan(self.root)
        self.assert_advisory_only("component-hash-equality")
        eq = [f for f in findings if f.rule == "component-hash-equality"]
        self.assertTrue(all(f.record_id == "ds-a-v2" for f in eq))

    def test_conclusion_ledger_advisory_checks(self):
        self.store.baseline()
        self.store.write_text("conclusions.md", (
            "# Conclusions\n\n"
            "## C01 — first\nEvidence: n001-base supports this.\n\n"
            "## C02 — second\nEvidence: c001-cmp and d001-init.\n\n"
            "## C02 — duplicate id\nRefs n099-nope.\n\n"
            "## C01 — out of order\nNothing new.\n"
        ))
        findings = validate.scan(self.root)
        self.assert_advisory_only("conclusion-ledger")
        ledger = [f for f in findings if f.rule == "conclusion-ledger"]
        details = " ".join(f.detail for f in ledger)
        self.assertIn("not unique", details)
        self.assertIn("monotonic", details)
        self.assertIn("n099-nope", details)

    def test_clean_ledger_resolves_bare_prefixes(self):
        self.store.baseline()
        self.store.write_text("conclusions.md", (
            "## C01 — first\nEvidence: n001 and c001 and d001.\n"
        ))
        self.assertEqual(validate.scan(self.root), [])

    def test_multiple_advisories_exit_0(self):
        self.store.baseline()
        self.store.node("n004-x", dataset=None, metrics={"holdout.n": 10})
        self.store.node("n005-twin", hypothesis="Does n001-base improve the primary?",
                        dataset=None)
        code, out = run_main(self.root)
        self.assertEqual(code, 0)
        self.assertIn("ADVISORY", out)
        self.assertNotIn("BLOCKING", out)


# --------------------------------------------------------------------------
# lifecycle staging
# --------------------------------------------------------------------------
class StagingTests(_StoreTest):
    def test_planned_skips_execution_checks(self):
        self.store.baseline()
        self.store.node("n004-plan", status="planned", metrics=_OMIT, decision=None,
                        sha="f" * 40, fingerprint="0" * 64, config_hash="0" * 64)
        self.assertEqual(validate.scan(self.root), [])

    def test_running_skips_execution_checks(self):
        self.store.baseline()
        self.store.node("n004-run", status="running", metrics=_OMIT, decision=None,
                        sha="f" * 40, fingerprint="0" * 64)
        self.assertEqual(validate.scan(self.root), [])

    def test_abandoned_skips_execution_checks(self):
        self.store.baseline()
        self.store.node("n004-gone", status="abandoned", metrics=_OMIT, decision=None,
                        sha="f" * 40, fingerprint="0" * 64)
        self.assertEqual(validate.scan(self.root), [])

    def test_planned_still_gets_schema_checks(self):
        self.store.baseline()
        self.store.node("n004-plan", status="planned", metrics=_OMIT, decision=None,
                        semantics="bogus")
        self.assert_blocking("seed-semantics")

    def test_planned_still_gets_reference_checks(self):
        self.store.baseline()
        self.store.node("n004-plan", status="planned", metrics=_OMIT, decision=None,
                        parents=["n099-nope"])
        self.assert_blocking("dangling-ref")

    def test_pruned_gets_full_execution_checks(self):
        self.store.baseline()
        self.store.node("n004-pruned", status="pruned", fingerprint="0" * 64)
        self.assert_blocking("fingerprint-recompute")

    def test_pruned_needs_decision_ref(self):
        self.store.baseline()
        self.store.node("n004-pruned", status="pruned", decision=None)
        self.assert_blocking("dangling-ref")

    def test_failed_node_gets_full_checks(self):
        self.store.baseline()
        self.store.node("n004-fail", status="failed", sha="f" * 40)
        self.assert_blocking("code-ref-sha")


# --------------------------------------------------------------------------
# F3: Decision evidence kinds (Comparison ids + human-instruction mappings)
# --------------------------------------------------------------------------
class DecisionEvidenceKindTests(_StoreTest):
    def test_inaugural_human_instruction_evidence(self):
        # Inaugural BDP: a planned node, no Comparison yet — the Decision
        # rests on the human's instruction.
        self.store.dataset("ds-a-v1")
        self.store.node("n001-base", status="planned", metrics=_OMIT, decision=None)
        self.store.decision("d001-init", action="extend", targets=["n001-base"],
                            allowance=2,
                            evidence=[{"kind": "human-instruction",
                                       "text": "Establish the baseline first."}])
        self.assertEqual(validate.scan(self.root), [])

    def test_mixed_evidence_kinds(self):
        self.store.baseline()
        self.store.decision("d002-x", targets=["n001-base"],
                            evidence=["c001-cmp",
                                      {"kind": "human-instruction",
                                       "text": "Also expand seeds."}])
        self.assertEqual(validate.scan(self.root), [])

    def test_single_human_instruction_mapping(self):
        self.store.baseline()
        self.store.decision("d002-x", targets=["n001-base"],
                            extra={"evidence": {"kind": "human-instruction",
                                                "text": "Human instruction."}})
        self.assertEqual(validate.scan(self.root), [])

    def test_malformed_human_instruction_entries(self):
        self.store.baseline()
        cases = [
            {"kind": "human-instruction"},                 # text missing
            {"kind": "human-instruction", "text": ""},     # empty text
            {"kind": "human-instruction", "text": "   "},  # whitespace-only
            {"kind": "human-instruction", "text": 42},     # non-string text
            {"kind": "human", "text": "wrong kind"},       # kind not exact
            {"kind": "comparison", "id": "c001-cmp"},      # kind not exact
        ]
        for entry in cases:
            with self.subTest(entry=entry):
                self.store.decision("d002-x", targets=["n001-base"],
                                    evidence=[entry])
                self.assert_blocking("decision-required")

    def test_human_instruction_never_counts_as_confirmed(self):
        self.store.baseline()
        self.store.decision("d002-x", action="prune", targets=["n002-rep"],
                            evidence=[{"kind": "human-instruction",
                                       "text": "Kill this branch."}])
        self.assert_blocking("graded-evidence")
        self.store.rewrite_decision(
            "d002-x", lambda d: d.update(override="Human judgement: branch is dead."))
        self.assertNotIn("graded-evidence", blocking_rules(validate.scan(self.root)))


# --------------------------------------------------------------------------
# F4: parent-executed staging (pending edges at proposal time)
# --------------------------------------------------------------------------
class ParentStagingTests(_StoreTest):
    def _planned_parent(self):
        self.store.node("n004-plan", status="planned", metrics=_OMIT, decision=None)

    def test_planned_child_of_planned_parent_is_legal(self):
        self.store.baseline()
        self._planned_parent()
        self.store.node("n005-child", status="planned", parents=["n004-plan"],
                        metrics=_OMIT, decision=None)
        self.assertEqual(validate.scan(self.root), [])

    def test_abandoned_child_of_planned_parent_is_legal(self):
        self.store.baseline()
        self._planned_parent()
        self.store.node("n005-child", status="abandoned", parents=["n004-plan"],
                        metrics=_OMIT, decision=None)
        self.assertEqual(validate.scan(self.root), [])

    def test_running_child_of_planned_parent_blocks(self):
        self.store.baseline()
        self._planned_parent()
        self.store.node("n005-run", status="running", parents=["n004-plan"],
                        metrics=_OMIT, decision=None)
        self.assert_blocking("parent-executed")

    def test_executed_child_of_planned_parent_blocks(self):
        self.store.baseline()
        self._planned_parent()
        for status in ("done", "failed", "pruned"):
            with self.subTest(status=status):
                self.store.node("n005-child", status=status, parents=["n004-plan"])
                self.assert_blocking("parent-executed")

    def test_planned_child_dangling_parent_still_blocks(self):
        self.store.baseline()
        self.store.node("n005-child", status="planned", parents=["n099-nope"],
                        metrics=_OMIT, decision=None)
        self.assert_blocking("dangling-ref")


# --------------------------------------------------------------------------
# F5: seed_semantics deterministic (valid enum, never independent)
# --------------------------------------------------------------------------
class DeterministicSemanticsTests(_StoreTest):
    def test_deterministic_is_valid_enum(self):
        self.store.baseline()
        self.store.node("n004-det", semantics="deterministic")
        self.assertEqual(validate.scan(self.root), [])

    def test_deterministic_replicates_not_independent(self):
        self.store.dataset("ds-a-v1")
        self.store.node("n001-base", seed=1, semantics="deterministic")
        self.store.node("n002-det", parents=["n001-base"], seed=2,
                        semantics="deterministic")
        self.store.node("n003-det2", parents=["n001-base"], seed=3,
                        semantics="deterministic")
        self.store.comparison("c001-cmp",
                              nodes=["n001-base", "n002-det", "n003-det2"],
                              sample={"n001-base": ["n001-base", "n002-det", "n003-det2"]},
                              claim="confirmed")
        self.store.decision("d001-init",
                            targets=["n001-base", "n002-det", "n003-det2"],
                            allowance=5, evidence=["c001-cmp"])
        self.assert_blocking("confirmed-replicates")


# --------------------------------------------------------------------------
# excluded checks must NOT fire
# --------------------------------------------------------------------------
class ExcludedChecksTests(_StoreTest):
    def test_uncertainty_axes_no_key_matching(self):
        self.store.baseline()
        self.store.node("n004-x", cfg_extra={
            "uncertainty_axes": {"nonexistent.*": "fold", "absent_key": "init"}})
        self.assertEqual(validate.scan(self.root), [])

    def test_no_component_sha256_rehashing(self):
        self.store.baseline()  # component hashes are placeholders, not real hashes
        self.assertEqual(validate.scan(self.root), [])

    def test_no_staleness_check(self):
        self.store.baseline()
        self.store.dataset("ds-a-v2", supersedes="ds-a-v1")
        # n001 still references the superseded ds-a-v1: no staleness finding.
        findings = validate.scan(self.root)
        self.assertEqual(blocking_rules(findings), set())
        self.assertNotIn("staleness", {f.rule for f in findings})

    def test_no_prose_or_gate_binding_checks(self):
        self.store.baseline()
        self.store.node("n004-x", hypothesis="Unrelated musing.",
                        metrics={"holdout.v_rmse": 0.5, "gate.budget": 0},
                        node_extra={"analysis": ""})
        self.assertEqual(validate.scan(self.root), [])

    def test_no_display_suppression_check(self):
        # n=1 vs n=3 confirmed comparison: the validator keeps only the >=2
        # replicate floor; the range-test display rule is Viewer-only.
        self.store.baseline()
        self.assertEqual(validate.scan(self.root), [])


# --------------------------------------------------------------------------
# report format
# --------------------------------------------------------------------------
class ReportTests(_StoreTest):
    def test_report_grouped_blocking_then_advisory(self):
        self.store.baseline()
        self.store.node("n004-x", parents=["n099-nope"], dataset=None)
        code, out = run_main(self.root)
        self.assertEqual(code, 1)
        self.assertIn("BLOCKING", out)
        self.assertIn("ADVISORY", out)
        self.assertLess(out.index("BLOCKING"), out.index("ADVISORY"))
        self.assertIn("n004-x", out)
        self.assertIn("dangling-ref", out)
        self.assertIn("identity-undeclared", out)

    def test_clean_report_line(self):
        self.store.baseline()
        code, out = run_main(self.root)
        self.assertEqual(code, 0)
        self.assertIn("no findings", out)


if __name__ == "__main__":
    unittest.main()
