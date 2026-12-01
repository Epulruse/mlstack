"""Headless tests for scripts/viewer.py — stdlib unittest + Textual Pilot.

Pattern follows the prototype's check_headless.py: drive the app with Pilot and
assert on the actual rendered screen text (compositor strips), never on store
cleanliness. The prototype fixture is copied into a temp dir and used as --root;
a snapshot of every file's hash/mtime/size proves the Viewer never writes.

The 08 fixture predates several spec-final decisions (data.dataset / data.hashes
naming, full-length hashes, decision refs), so fixture nodes legitimately show
'identity undeclared' and the real validator will report blocking Findings on
them — the app must still render everything. Assertions target renderings and
markers, not store cleanliness. A small synthetic spec-final store exercises the
renderings the fixture cannot (Comparable Set / current best / gate marker /
identity mismatch / axis declarations).

Run from repo root:
    .venv\\Scripts\\python.exe -m unittest discover -s tests -p test_viewer_headless.py -v
"""

from __future__ import annotations

import asyncio
import hashlib
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import viewer  # noqa: E402
from validate import Finding, BLOCKING, ADVISORY  # noqa: E402

from textual.widgets import Static, Tree  # noqa: E402

FIXTURE = REPO / ".scratch" / "experiment-tree-workflow" / "prototype-viewer" / "fixture"
SIZE = (160, 48)


def snapshot(root: Path) -> dict:
    """relpath -> (sha256, mtime_ns, size) for every file under root."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            st = p.stat()
            out[str(p.relative_to(root))] = (
                hashlib.sha256(p.read_bytes()).hexdigest(), st.st_mtime_ns, st.st_size)
    return out


def screen_text(app) -> str:
    strips = app.screen._compositor.render_strips()
    return "\n".join(s.text.rstrip() for s in strips)


def static_text(app, selector: str) -> str:
    """Full text of a Static widget, independent of scroll position/visibility.

    Query from app.screen: app.query_one resolves against the default screen,
    which does not contain widgets on a pushed screen (e.g. ComparisonScreen).
    """
    return str(app.screen.query_one(selector, Static).content)


def tree_ids(app) -> set:
    ids = set()

    def walk(node):
        if node.data:
            ids.add(node.data)
        for ch in node.children:
            walk(ch)

    walk(app.screen.query_one("#tree", Tree).root)
    return ids


class _ViewerTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # IsolatedAsyncioTestCase enables asyncio debug mode; raise the
        # slow-callback threshold so sub-second Pilot waits don't spam -v output.
        asyncio.get_running_loop().slow_callback_duration = 10.0


class FixtureViewerTests(_ViewerTestCase):
    """The 18-node prototype fixture, copied read-only into a temp dir."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="viewer-headless-")
        cls.root = Path(cls._tmp.name) / "store"
        shutil.copytree(FIXTURE, cls.root)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        self._snap = snapshot(self.root)

    def tearDown(self):
        self.assertEqual(snapshot(self.root), self._snap,
                         "Viewer must never write to the store")

    async def test_mounts_and_renders_topology(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            ids = tree_ids(app)
            for nid in ("n001-baseline-ridge", "n002-encoder-b-features", "n005-lora-head",
                        "n006-lora-bs8", "n007-blend-encoder-b-lora", "n010-subset-seed-probe",
                        "n011-wide-mlp", "n013-big-transformer", "n014-gate-probe",
                        "n015-no-primary-key", "n016-dirty-blend"):
                self.assertIn(nid, ids)
            # default folding: abandoned + replication chains (incl. seed families)
            for nid in ("n003-encoder-b-seed2", "n004-encoder-b-seed3", "n012-tempo-augment",
                        "n017-encoder-b-twin", "n018-subset-seed2"):
                self.assertNotIn(nid, ids)
            # multi-parent merge is never folded
            self.assertIn("n007-blend-encoder-b-lora", ids)
            text = screen_text(app)
            self.assertIn("TOPOLOGY", text)
            self.assertIn("longest path (6)", text)
            self.assertIn("read-only lens", text)

    async def test_fold_unfold_and_fold_summaries(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            text = screen_text(app)
            self.assertIn("+3 rep", text)   # n002 init family: n003/n004/n017
            self.assertIn("+1 rep", text)   # n010 subset family: n018
            self.assertIn("axis=subset", text)
            self.assertEqual(len(tree_ids(app)), 13)
            await pilot.press("f")
            await pilot.pause()
            ids = tree_ids(app)
            self.assertEqual(len(ids), 18)
            for nid in ("n003-encoder-b-seed2", "n004-encoder-b-seed3", "n012-tempo-augment",
                        "n017-encoder-b-twin", "n018-subset-seed2"):
                self.assertIn(nid, ids)
            await pilot.press("f")
            await pilot.pause()
            self.assertEqual(len(tree_ids(app)), 13)

    async def test_breadcrumb_depth_star_for_n016(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            app.select_node("n016-dirty-blend")
            await pilot.pause()
            crumb = static_text(app, "#breadcrumb")
            self.assertIn("ANCESTRY", crumb)
            self.assertIn("depth 5", crumb)
            self.assertIn("★", crumb)
            # every root->n016 path with each step's primary value (merge: 2 paths)
            self.assertIn("2 derivation paths", crumb)
            for val in ("0.9140", "0.8123", "0.8009", "0.7802", "0.7781"):
                self.assertIn(val, crumb)
            self.assertIn("n005", crumb)
            # topology header names the longest path (furthest = depth)
            header = static_text(app, "#topo-title")
            self.assertIn("longest path (6)", header)
            self.assertIn("n001 → n002 → n005 → n006 → n007 → n016", header)
            # detail: dirty code_ref anchor + patch
            detail = static_text(app, "#detail")
            self.assertIn("DIRTY", detail)
            self.assertIn("patch.diff", detail)

    async def test_lineage_focus_narrows_tree(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            app.select_node("n016-dirty-blend")
            await pilot.pause()
            await pilot.press("p")
            await pilot.pause()
            self.assertEqual(tree_ids(app), {
                "n001-baseline-ridge", "n002-encoder-b-features", "n005-lora-head",
                "n006-lora-bs8", "n007-blend-encoder-b-lora", "n016-dirty-blend"})
            await pilot.press("p")
            await pilot.pause()
            self.assertIn("n014-gate-probe", tree_ids(app))
            self.assertEqual(len(tree_ids(app)), 13)

    async def test_enter_selects_tree_node(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            tree = app.screen.query_one("#tree", Tree)
            tree.focus()
            tree.move_cursor(tree.get_node_at_line(1))  # n002 under n001
            await pilot.press("enter")
            await pilot.pause()
            self.assertEqual(app.selected, "n002-encoder-b-features")
            self.assertIn("n002-encoder-b-features", static_text(app, "#detail"))

    async def test_markers_missing_primary_axis_identity(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            # n015: declared primary absent from metrics -> '—', done, unranked
            app.select_node("n015-no-primary-key")
            await pilot.pause()
            detail = static_text(app, "#detail")
            self.assertIn("missing primary key", detail)
            self.assertIn("unranked", detail)
            self.assertIn("holdout.n", detail)  # support count explains the gap
            self.assertIn("= —", detail)
            # n002: spread/CI keys with no uncertainty_axes declaration in the
            # fixture -> conspicuous 'axis undeclared', never a suffix guess
            app.select_node("n002-encoder-b-features")
            await pilot.pause()
            detail = static_text(app, "#detail")
            self.assertIn("axis undeclared", detail)
            # fixture predates data.dataset -> 'identity undeclared', unranked
            self.assertIn("identity undeclared", detail)

    async def test_comparison_screen(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            await pilot.press("c")
            await pilot.pause()
            self.assertIsInstance(app.screen, viewer.ComparisonScreen)
            self.assertIn("COMPARISONS", screen_text(app))  # visibly mounted
            head = static_text(app, "#cmp-head")
            body = static_text(app, "#cmp-body")
            for cid in ("c001", "c002", "c003", "c004"):
                self.assertIn(cid, body)
            self.assertIn("claim: confirmed", body)
            self.assertIn("claim: unconfirmed", body)
            self.assertIn("question:", body)
            self.assertIn("verdict:", body)
            # display suppression: spec machine count = replication-kind + init
            # (family root excluded): n001 side 0, encoder-b family side 2 (n003/n004)
            self.assertIn("range test n/a (init n=0 vs 2)", body)
            # differing primaries -> no single-axis verdict
            self.assertIn("DIFFERENT PRIMARY DECLARATIONS", body)
            self.assertIn("DIFFERENT PRIMARY DECLARATIONS", head)
            # fixture nodes lack data.dataset -> identity undeclared, unranked
            self.assertIn("identity undeclared", body)
            self.assertIn("identity undeclared", head)
            self.assertIn("current best: none", head)
            # derived aggregates: values + mean + range
            self.assertIn("mean 0.8156", body)
            self.assertIn("range 0.8054–0.8291", body)
            # exact-key alignment: n008 has no memo.v_rmse -> '—', never substituted
            table = app.screen.query_one("#cmp-table", viewer.DataTable)
            self.assertEqual(table.get_cell("n008-panel-b-only-probe", "memo.v_rmse"), "—")
            self.assertEqual(table.get_cell("n002-encoder-b-features", "memo.v_rmse"), "0.7710")
            await pilot.press("escape")
            await pilot.pause()
            self.assertNotIsInstance(app.screen, viewer.ComparisonScreen)

    async def test_refresh_rescans_and_reports_ms(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            await pilot.press("r")
            await pilot.pause()
            banner = static_text(app, "#findings")
            self.assertIn("refresh", banner)
            self.assertIn("ms", banner)
            self.assertEqual(len(tree_ids(app)), 13)
            # prove the re-scan really re-reads the authority: edit the TEMP COPY
            # (test-owned write, never the prototype), then refresh again.
            node_yaml = self.root / "experiments" / "n001-baseline-ridge" / "node.yaml"
            node_yaml.write_text(
                node_yaml.read_text(encoding="utf-8").replace(
                    "Baseline: encoder-a + Ridge, family-isolated holdout",
                    "REFRESHED-TITLE-XYZ"),
                encoding="utf-8")
            self._snap = snapshot(self.root)  # the test wrote, not the app
            app.select_node("n001-baseline-ridge")
            await pilot.press("r")
            await pilot.pause()
            self.assertIn("REFRESHED-TITLE-XYZ", static_text(app, "#detail"))

    async def test_findings_rendered_conspicuously_never_refuses(self):
        findings = [
            Finding("n001-baseline-ridge", "fake-blocking-rule", BLOCKING,
                    "synthetic blocking detail"),
            Finding("c001-encoder-b-vs-baseline", "fake-advisory-rule", ADVISORY,
                    "synthetic advisory detail"),
        ]
        with mock.patch.object(viewer, "scan", return_value=findings):
            app = viewer.ViewerApp(self.root)
            async with app.run_test(size=SIZE) as pilot:
                await pilot.pause()
                banner = static_text(app, "#findings")
                self.assertIn("BLOCKING FINDINGS", banner)
                self.assertIn("fake-blocking-rule", banner)
                self.assertIn("ADVISORY FINDINGS", banner)
                self.assertIn("fake-advisory-rule", banner)
                self.assertIn("BLOCKING FINDINGS", screen_text(app))  # conspicuous
                # never refuses to render: topology and detail still work
                self.assertIn("n001-baseline-ridge", tree_ids(app))
                app.select_node("n016-dirty-blend")
                await pilot.pause()
                self.assertIn("ANCESTRY", static_text(app, "#breadcrumb"))

    async def test_full_session_stays_read_only(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            app.select_node("n016-dirty-blend")
            await pilot.press("p", "f", "r", "c")
            await pilot.pause()
            await pilot.press("escape", "q")
            await pilot.pause()
        # tearDown re-checks the snapshot; assert explicitly here too
        self.assertEqual(snapshot(self.root), self._snap)


class SyntheticSpecStoreTests(_ViewerTestCase):
    """A minimal spec-final store (data.dataset / data.hashes, full-length
    hashes, decision refs) exercising renderings the 08 fixture cannot:
    Comparable Set + current best + gate marker, identity mismatch, axis
    declaration matching, staleness, and the qualified 'beats range' path."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="viewer-synthetic-")
        cls.root = Path(cls._tmp.name) / "store"
        cls._build(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        self._snap = snapshot(self.root)

    def tearDown(self):
        self.assertEqual(snapshot(self.root), self._snap,
                         "Viewer must never write to the store")

    @staticmethod
    def _build(root: Path):
        h64 = hashlib.sha256(b"synthetic").hexdigest()
        sha40 = hashlib.sha256(b"code").hexdigest()
        for sub in ("experiments", "comparisons", "datasets", "decisions", "runs"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        (root / "datasets" / "ds-a-v1.yaml").write_text(
            "name: memo\nversion: 1\n"
            f"components:\n  - {{path: data/ratings.csv, sha256: {h64}, kind: ratings}}\n"
            "protocol:\n  split_kind: family-isolated\n", encoding="utf-8")
        (root / "datasets" / "ds-a-v2.yaml").write_text(
            "name: memo\nversion: 2\nsupersedes: ds-a-v1\n"
            f"components:\n  - {{path: data/ratings.csv, sha256: {h64}, kind: ratings}}\n"
            "protocol:\n  split_kind: family-isolated\n", encoding="utf-8")
        (root / "decisions" / "d001-test.yaml").write_text(
            "action: extend\ntargets: [n001-alpha, n002-beta]\nallowance: 10\n"
            "evidence: [c001-test]\ncreated_at: 2026-12-01T09:00:00Z\n", encoding="utf-8")

        axes = ("uncertainty_axes:\n  fold.*: fold\n  \"*.sd\": init\n"
                "  holdout.v_rmse.sd: item\n")
        nodes = [
            # id, parents, seed, dataset, primary value, gate, extra metrics
            ("n001-alpha", [], 11, "ds-a-v1", 0.90, 1, True),
            ("n002-beta", [], 11, "ds-a-v1", 0.80, 0, False),
            ("n003-alpha-seed2", ["n001-alpha"], 22, "ds-a-v1", 0.92, 1, False),
            ("n004-beta-seed2", ["n002-beta"], 22, "ds-a-v1", 0.82, 0, False),
            ("n005-gamma", [], 11, "ds-a-v2", 0.70, 1, False),
            ("n006-noid", [], 11, None, 0.60, 1, False),
            ("n007-alpha-seed3", ["n001-alpha"], 33, "ds-a-v1", 0.91, 1, False),
            ("n008-beta-seed3", ["n002-beta"], 33, "ds-a-v1", 0.81, 0, False),
        ]
        for nid, parents, seed, ds, val, gate, with_axes in nodes:
            d = root / "experiments" / nid
            d.mkdir(parents=True, exist_ok=True)
            ds_line = f"  dataset: {ds}\n" if ds else ""
            cfg = (
                "hypothesis: |\n  Synthetic hypothesis for the viewer test.\n"
                f"parents: [{', '.join(parents)}]\n"
                "entrypoint: src/run.py\n"
                f"seed: {seed}\n"
                "data:\n"
                f"{ds_line}"
                "  paths:\n    - data/ratings.csv\n"
                f"  hashes:\n    data/ratings.csv: {h64}\n"
                "hyperparams:\n  seed_semantics: init\n"
                "primary_metric:\n  name: holdout.v_rmse\n  direction: minimize\n"
                + (axes if with_axes else ""))
            (d / "config.yaml").write_text(cfg, encoding="utf-8")
            metrics = (f"  holdout.v_rmse: {val}\n  holdout.n: 100\n"
                       f"  gate.g: {gate}\n")
            if with_axes:
                metrics += ("  fold.v_rmse.sd: 0.01\n  holdout.v_rmse.sd: 0.02\n"
                            "  extra.ci95_low: 0.85\n")
            derivation = ("derivation: |\n  Synthetic derivation prose.\n"
                          if parents else "")
            fp = hashlib.sha256(nid.encode()).hexdigest()
            rec = (
                f"id: {nid}\ntitle: \"{nid}\"\nstatus: done\n"
                "config_ref: config.yaml\n"
                f"config_hash: {h64}\n"
                f"code_ref:\n  sha: {sha40}\n  dirty: false\n"
                f"fingerprint: {fp}\n"
                f"out_dir: runs/{nid}\n"
                "decision: d001-test\n"
                f"{derivation}"
                f"metrics:\n{metrics}"
                "analysis: |\n  Synthetic analysis.\n")
            (d / "node.yaml").write_text(rec, encoding="utf-8")
            out = root / "runs" / nid
            out.mkdir(parents=True, exist_ok=True)
            (out / "run.log").write_text("synthetic run log\n", encoding="utf-8")

        (root / "comparisons" / "c001-test.yaml").write_text(
            "id: c001-test\ntitle: \"Alpha vs Beta\"\n"
            "nodes: [n001-alpha, n002-beta]\n"
            "question: |\n  Does beta beat alpha?\n"
            "sample:\n"
            "  n001-alpha: [n001-alpha, n003-alpha-seed2, n007-alpha-seed3]\n"
            "  n002-beta: [n002-beta, n004-beta-seed2, n008-beta-seed3]\n"
            "claim: unconfirmed\n"
            "verdict: |\n  Synthetic verdict prose.\n", encoding="utf-8")
        (root / "comparisons" / "c002-test.yaml").write_text(
            "id: c002-test\ntitle: \"Cross identity\"\n"
            "nodes: [n002-beta, n005-gamma]\n"
            "question: |\n  Cross-identity probe.\n"
            "sample:\n"
            "  n002-beta: [n002-beta]\n"
            "  n005-gamma: [n005-gamma]\n"
            "claim: unconfirmed\n"
            "verdict: |\n  Synthetic cross-identity verdict.\n", encoding="utf-8")

    async def test_current_best_gate_marker_and_comparable_set(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            await pilot.press("c")
            await pilot.pause()
            head = static_text(app, "#cmp-head")
            body = static_text(app, "#cmp-body")
            self.assertIn("current best", head)
            self.assertIn("n002-beta", head)
            self.assertIn("Comparable Set", head)
            self.assertIn("ds-a-v1", head)
            self.assertIn("gate breached", head)  # conspicuous derived ⚠ marker
            # both sides have 2 replication-kind init replicates (n003/n007,
            # n004/n008; roots excluded) -> qualified range test; delta 0.10 >
            # range 0.02, but recorded claim stays authority
            self.assertIn("beats range", body)
            self.assertIn("recorded claim stays authority", body)
            self.assertIn("claim: unconfirmed", body)
            # declared identity mismatch is conspicuous, never refused
            self.assertIn("DATA IDENTITY MISMATCH", body)
            self.assertIn("ds-a-v1 vs ds-a-v2", body)

    async def test_axis_declaration_matching_and_staleness(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            app.select_node("n001-alpha")
            await pilot.pause()
            detail = static_text(app, "#detail")
            lines = detail.splitlines()
            # glob fold.* labels fold.v_rmse.sd; exact key beats the *.sd glob;
            # extra.ci95_low matches nothing -> conspicuous undeclared marker
            for metric, label in (("fold.v_rmse.sd: 0.01", "fold"),
                                  ("holdout.v_rmse.sd: 0.02", "item")):
                idx = next(i for i, ln in enumerate(lines) if metric in ln)
                self.assertIn(f"Uncertainty Axis: {label}", lines[idx + 1])
            self.assertIn("axis undeclared", detail)
            # registry supersedes -> derived staleness, never rewritten
            self.assertIn("identity superseded by ds-a-v2", detail)
            # n006 has no data.dataset -> identity undeclared, unranked
            app.select_node("n006-noid")
            await pilot.pause()
            self.assertIn("identity undeclared", static_text(app, "#detail"))

    async def test_synthetic_folding_and_lazy_runs(self):
        app = viewer.ViewerApp(self.root)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            ids = tree_ids(app)
            self.assertNotIn("n003-alpha-seed2", ids)  # replication folds
            self.assertNotIn("n004-beta-seed2", ids)
            self.assertIn("n005-gamma", ids)
            app.select_node("n001-alpha")
            await pilot.pause()
            detail = static_text(app, "#detail")
            self.assertIn("RUN OUTPUT", detail)
            self.assertIn("synthetic run log", detail)  # lazy-loaded from runs/
            self.assertIn("metrics.json: (absent)", detail)


class EmptyStoreTests(_ViewerTestCase):
    async def test_empty_store_mounts_without_crash(self):
        with tempfile.TemporaryDirectory(prefix="viewer-empty-") as td:
            root = Path(td)
            app = viewer.ViewerApp(root)
            async with app.run_test(size=SIZE) as pilot:
                await pilot.pause()
                self.assertIn("No experiment nodes", static_text(app, "#detail"))
                await pilot.press("c")
                await pilot.pause()
                self.assertIn("no comparison records", static_text(app, "#cmp-body"))
                await pilot.press("escape")
                await pilot.pause()


if __name__ == "__main__":
    unittest.main()
