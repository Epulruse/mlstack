"""Headless tests for scripts/viewer.py — stdlib unittest + Textual Pilot.

Pattern: drive the app with Pilot and assert on the actual rendered screen text
(compositor strips), never on store cleanliness. The generic synthetic fixture
under tests/fixtures/viewer/ is copied into a temp dir and used as --root; a
snapshot of every file's hash/mtime/size proves the Viewer never writes.

The fixture deliberately predates several spec-final decisions (data.dataset /
data.hashes naming, full-length hashes, decision refs), so fixture nodes
legitimately show 'identity undeclared' and the real validator will report
blocking Findings on them — the app must still render everything. Assertions
target renderings and markers, not store cleanliness. A small synthetic
spec-final store exercises the renderings the fixture cannot (Comparable Set /
current best / gate marker / identity mismatch / axis declarations).

Run from repo root:
    .venv\\Scripts\\python.exe -m unittest discover -s tests -p test_viewer_headless.py -v
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import viewer  # noqa: E402
import viewer_i18n as i18n  # noqa: E402
from validate import Finding, BLOCKING, ADVISORY  # noqa: E402

from textual.widgets import Static, Tree  # noqa: E402

FIXTURE = REPO / "tests" / "fixtures" / "viewer"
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
    """The 18-node generic fixture, copied read-only into a temp dir."""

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
        app = viewer.ViewerApp(self.root, lang="en")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            ids = tree_ids(app)
            for nid in ("n001-baseline-ridge", "n002-context-features", "n005-lora-head",
                        "n006-lora-bs8", "n007-blend-context-lora", "n010-subset-seed-probe",
                        "n011-wide-mlp", "n013-big-transformer", "n014-gate-probe",
                        "n015-no-primary-key", "n016-dirty-blend"):
                self.assertIn(nid, ids)
            # default folding: abandoned + replication chains (incl. seed families)
            for nid in ("n003-context-seed2", "n004-context-seed3", "n012-noise-augment",
                        "n017-context-twin", "n018-subset-seed2"):
                self.assertNotIn(nid, ids)
            # multi-parent merge is never folded
            self.assertIn("n007-blend-context-lora", ids)
            text = screen_text(app)
            self.assertIn("TOPOLOGY", text)
            self.assertIn("longest path (6)", text)
            self.assertIn("read-only lens", text)

    async def test_fold_unfold_and_fold_summaries(self):
        app = viewer.ViewerApp(self.root, lang="en")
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
            for nid in ("n003-context-seed2", "n004-context-seed3", "n012-noise-augment",
                        "n017-context-twin", "n018-subset-seed2"):
                self.assertIn(nid, ids)
            await pilot.press("f")
            await pilot.pause()
            self.assertEqual(len(tree_ids(app)), 13)

    async def test_breadcrumb_depth_star_for_n016(self):
        app = viewer.ViewerApp(self.root, lang="en")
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
        app = viewer.ViewerApp(self.root, lang="en")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            app.select_node("n016-dirty-blend")
            await pilot.pause()
            await pilot.press("p")
            await pilot.pause()
            self.assertEqual(tree_ids(app), {
                "n001-baseline-ridge", "n002-context-features", "n005-lora-head",
                "n006-lora-bs8", "n007-blend-context-lora", "n016-dirty-blend"})
            await pilot.press("p")
            await pilot.pause()
            self.assertIn("n014-gate-probe", tree_ids(app))
            self.assertEqual(len(tree_ids(app)), 13)

    async def test_enter_selects_tree_node(self):
        app = viewer.ViewerApp(self.root, lang="en")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            tree = app.screen.query_one("#tree", Tree)
            tree.focus()
            tree.move_cursor(tree.get_node_at_line(1))  # n002 under n001
            await pilot.press("enter")
            await pilot.pause()
            self.assertEqual(app.selected, "n002-context-features")
            self.assertIn("n002-context-features", static_text(app, "#detail"))

    async def test_markers_missing_primary_axis_identity(self):
        app = viewer.ViewerApp(self.root, lang="en")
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
            app.select_node("n002-context-features")
            await pilot.pause()
            detail = static_text(app, "#detail")
            self.assertIn("axis undeclared", detail)
            # fixture predates data.dataset -> 'identity undeclared', unranked
            self.assertIn("identity undeclared", detail)

    async def test_comparison_screen(self):
        app = viewer.ViewerApp(self.root, lang="en")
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
            # (family root excluded): n001 side 0, context family side 2 (n003/n004)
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
            # exact-key alignment: n008 has no panel.a.rmse -> '—', never substituted
            table = app.screen.query_one("#cmp-table", viewer.DataTable)
            self.assertEqual(table.get_cell("n008-panel-b-probe", "panel.a.rmse"), "—")
            self.assertEqual(table.get_cell("n002-context-features", "panel.a.rmse"), "0.7710")
            await pilot.press("escape")
            await pilot.pause()
            self.assertNotIsInstance(app.screen, viewer.ComparisonScreen)

    async def test_refresh_rescans_and_reports_ms(self):
        app = viewer.ViewerApp(self.root, lang="en")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            await pilot.press("r")
            async with asyncio.timeout(4):
                while app.refresh_ms is None:
                    await pilot.pause(0.05)
            await pilot.pause()
            banner = static_text(app, "#findings")
            self.assertIn("refresh", banner)
            self.assertIn("ms", banner)
            self.assertEqual(len(tree_ids(app)), 13)
            # prove the re-scan really re-reads the authority: edit the TEMP COPY
            # (test-owned write, never the fixture), then refresh again.
            node_yaml = self.root / "experiments" / "n001-baseline-ridge" / "node.yaml"
            original = node_yaml.read_bytes()
            self.addCleanup(node_yaml.write_bytes, original)
            node_yaml.write_bytes(re.sub(rb"(?m)^title: [^\r\n]+", b"title: REFRESHED-TITLE-XYZ", original, count=1))
            self._snap = snapshot(self.root)  # the test wrote, not the app
            app.select_node("n001-baseline-ridge")
            await pilot.press("r")
            async with asyncio.timeout(4):
                while "REFRESHED-TITLE-XYZ" not in static_text(app, "#detail"):
                    await pilot.pause(0.05)
            await pilot.pause()
            self.assertIn("REFRESHED-TITLE-XYZ", static_text(app, "#detail"))

    async def test_slow_refresh_keeps_the_tree_interactive_and_discards_older_scans(self):
        started, release = threading.Event(), threading.Event()
        real_scan_store = viewer.scan_store
        calls = []

        def slow_scan_store(*args):
            store = real_scan_store(*args)
            calls.append(store)
            if len(calls) == 1:
                started.set()
                if not release.wait(5):
                    raise RuntimeError("test did not release the refresh")
            return store

        nid = "n001-baseline-ridge"
        path = self.root / "experiments" / nid / "node.yaml"
        original = path.read_bytes()
        self.addCleanup(path.write_bytes, original)
        with mock.patch.object(viewer, "scan", return_value=[]):
            app = viewer.ViewerApp(self.root, lang="en")
            async with app.run_test(size=SIZE) as pilot:
                first = app.store
                with mock.patch.object(viewer, "scan_store", side_effect=slow_scan_store):
                    try:
                        await pilot.press("r")
                        self.assertTrue(await asyncio.to_thread(started.wait, 1))
                        self.assertFalse(release.is_set())
                        self.assertTrue(app.store is first)
                        self.assertIn("Refreshing store", static_text(app, "#findings"))
                        await pilot.press("v")
                        self.assertIsInstance(app.screen, viewer.LookupScreen)
                        self.assertIn("Refreshing store", static_text(app, "#lookup-detail"))
                        path.write_bytes(re.sub(rb"(?m)^title: [^\r\n]+", b"title: NEWEST", original, count=1))
                        self._snap = snapshot(self.root)
                        app.action_refresh()
                    finally:
                        release.set()
                    async with asyncio.timeout(4):
                        while app.checking:
                            await pilot.pause(0.05)
                    self.assertEqual(len(calls), 2)
                    self.assertIs(app.store, calls[-1])
                    self.assertIn("NEWEST", app.store.nodes[nid].title)
                    await pilot.press("escape")
                    self.assertIn("NEWEST", static_text(app, "#detail"))

    async def test_find_hidden_node_and_show_recorded_reason(self):
        nid = "n012-noise-augment"
        node_path = self.root / "experiments" / nid / "node.yaml"
        original = node_path.read_bytes()
        self.addCleanup(node_path.write_bytes, original)
        node_path.write_bytes(original + b"\nabandoned_reason: archived after the pilot\n")
        self._snap = snapshot(self.root)
        app = viewer.ViewerApp(self.root, lang="en")
        async with app.run_test(size=SIZE) as pilot:
            self.assertNotIn(nid, tree_ids(app))
            self.assertIn("1 abandoned", static_text(app, "#topo-title"))
            await pilot.press("slash", "n", "0", "1", "2", "enter")
            await pilot.pause()
            self.assertEqual(app.selected, nid)
            self.assertIn(nid, tree_ids(app))
            self.assertIn("archived after the pilot", static_text(app, "#detail"))

    async def test_background_validation_uses_newest_snapshot_and_keeps_ui_interactive(self):
        started, release = threading.Event(), threading.Event()
        seen = []

        def slow_validate(root, *, files):
            data, _, _ = files.yaml(root / "experiments" / "n001-baseline-ridge" / "node.yaml")
            title = data["title"]
            seen.append(title)
            if len(seen) == 1:
                started.set()
                if not release.wait(5):
                    raise RuntimeError("test did not release the validator")
                old_after_edit, _, _ = files.yaml(root / "experiments" / "n001-baseline-ridge" / "node.yaml")
                if old_after_edit["title"] != title:
                    raise AssertionError("validator did not retain the Viewer snapshot")
            return [Finding("n001-baseline-ridge", "synthetic", ADVISORY, title)]

        node_file = self.root / "experiments" / "n001-baseline-ridge" / "node.yaml"
        old_bytes = node_file.read_bytes()
        old = old_bytes.decode("utf-8")
        orig = self._snap
        with mock.patch.object(viewer, "scan", side_effect=slow_validate):
            app = viewer.ViewerApp(self.root, lang="en")
            try:
                async with app.run_test(size=SIZE) as pilot:
                    self.assertTrue(await asyncio.to_thread(started.wait, 2))
                    self.assertIn("Checking store", static_text(app, "#findings"))
                    node_file.write_text(old.replace("Baseline: frozen features + ridge, family-isolated holdout", "INTERMEDIATE"), encoding="utf-8")
                    await pilot.press("r")
                    node_file.write_text(old.replace("Baseline: frozen features + ridge, family-isolated holdout", "NEWEST"), encoding="utf-8")
                    await pilot.press("r")
                    async with asyncio.timeout(4):
                        while "NEWEST" not in static_text(app, "#detail"):
                            await pilot.pause(0.05)
                    self.assertIn("NEWEST", static_text(app, "#detail"))
                    await pilot.press("v")
                    self.assertIsInstance(app.screen, viewer.LookupScreen)
                    release.set()
                    async with asyncio.timeout(4):
                        while app.checking:
                            await pilot.pause(0.05)
                    self.assertEqual(len(seen), 2)
                    self.assertEqual(seen[-1], "NEWEST")
                    self.assertEqual([f.detail for f in app.findings], ["NEWEST"])
                    self.assertIn("NEWEST", static_text(app, "#lookup-detail"))
                    await pilot.press("ctrl+y")
                    self.assertIn("NEWEST", app.clipboard)
                    await pilot.press("enter")
                    self.assertEqual(app.selected, "n001-baseline-ridge")
            finally:
                release.set()
                node_file.write_bytes(old_bytes)
                self._snap = snapshot(self.root)
                self.assertEqual({key: x[0] for key, x in self._snap.items()},
                                 {key: x[0] for key, x in orig.items()})

    async def test_graph_uses_full_offline_snapshot_and_escapes_content(self):
        app = viewer.ViewerApp(self.root, lang="zh")
        node = app.store.nodes["n012-noise-augment"]
        injected = "</script><script>alert(1)</script>"
        node.title = injected
        with mock.patch.object(viewer.webbrowser, "open", return_value=True) as browser:
            async with app.run_test(size=SIZE) as pilot:
                await pilot.press("g")
                browser.assert_called_once()
                file = Path(app._graph_temp.name) / "experiment-graph.html"
                page = file.read_text(encoding="utf-8")
                self.assertNotIn(injected, page)
                payload = re.search(r'<script id="snapshot" type="application/json">(.*?)</script>', page)[1]
                data = json.loads(payload)
                self.assertEqual(len(data["nodes"]), len(app.store.nodes))
                self.assertEqual(next(n for n in data["nodes"] if n["id"] == node.id)["title"], injected)
                self.assertEqual(len(next(n for n in data["nodes"] if n["id"] == "n007-blend-context-lora")["parents"]), 2)
                self.assertIn("default-src 'none'", page)
        try:
            self.assertFalse(file.exists())
        finally:
            app._close_graph()

    async def test_findings_rendered_conspicuously_never_refuses(self):
        findings = [
            Finding("n001-baseline-ridge", "fake-blocking-rule", BLOCKING,
                    "synthetic blocking detail"),
            Finding("c001-context-vs-baseline", "fake-advisory-rule", ADVISORY,
                    "synthetic advisory detail"),
        ]
        with mock.patch.object(viewer, "scan", return_value=findings):
            app = viewer.ViewerApp(self.root, lang="en")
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
        app = viewer.ViewerApp(self.root, lang="en")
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
    hashes, decision refs) exercising renderings the static fixture cannot:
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
            "name: ds-a\nversion: 1\n"
            f"components:\n  - {{path: data/ratings.csv, sha256: {h64}, kind: ratings}}\n"
            "protocol:\n  split_kind: family-isolated\n", encoding="utf-8")
        (root / "datasets" / "ds-a-v2.yaml").write_text(
            "name: ds-a\nversion: 2\nsupersedes: ds-a-v1\n"
            f"components:\n  - {{path: data/ratings.csv, sha256: {h64}, kind: ratings}}\n"
            "protocol:\n  split_kind: family-isolated\n", encoding="utf-8")
        (root / "decisions" / "d001-test.yaml").write_text(
            "action: extend\ntargets: [n001-alpha, n002-beta]\nallowance: 10\n"
            "evidence: [c001-test]\ncreated_at: 2026-12-01T09:00:00Z\n", encoding="utf-8")

        axes = ("uncertainty_axes:\n  fold.*: fold\n  \"*.sd\": init\n"
                "  holdout.rmse.sd: item\n")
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
                "primary_metric:\n  name: holdout.rmse\n  direction: minimize\n"
                + (axes if with_axes else ""))
            (d / "config.yaml").write_text(cfg, encoding="utf-8")
            metrics = (f"  holdout.rmse: {val}\n  holdout.n: 100\n"
                       f"  gate.g: {gate}\n")
            if with_axes:
                metrics += ("  fold.rmse.sd: 0.01\n  holdout.rmse.sd: 0.02\n"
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
        app = viewer.ViewerApp(self.root, lang="en")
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
        app = viewer.ViewerApp(self.root, lang="en")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            app.select_node("n001-alpha")
            await pilot.pause()
            detail = static_text(app, "#detail")
            lines = detail.splitlines()
            # glob fold.* labels fold.rmse.sd; exact key beats the *.sd glob;
            # extra.ci95_low matches nothing -> conspicuous undeclared marker
            for metric, label in (("fold.rmse.sd: 0.01", "fold"),
                                  ("holdout.rmse.sd: 0.02", "item")):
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
        app = viewer.ViewerApp(self.root, lang="en")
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
            app = viewer.ViewerApp(root, lang="en")
            async with app.run_test(size=SIZE) as pilot:
                await pilot.pause()
                self.assertIn("No experiment nodes", static_text(app, "#detail"))
                await pilot.press("c")
                await pilot.pause()
                self.assertIn("no comparison records", static_text(app, "#cmp-body"))
                await pilot.press("escape")
                await pilot.pause()


class DetectLangTests(unittest.TestCase):
    """detect_lang() / translator unit tests (stdlib locale + env monkeypatched)."""

    def test_zh_cn(self):
        with mock.patch.object(i18n.locale, "getlocale", return_value=("zh_CN", "UTF-8")):
            self.assertEqual(i18n.detect_lang(), "zh")

    def test_zh_hans_bcp47(self):
        with mock.patch.object(i18n.locale, "getlocale", return_value=("zh-Hans-CN", "UTF-8")):
            self.assertEqual(i18n.detect_lang(), "zh")

    def test_en_us(self):
        with mock.patch.object(i18n.locale, "getlocale", return_value=("en_US", "UTF-8")):
            self.assertEqual(i18n.detect_lang(), "en")

    def test_windows_chinese_display_name(self):
        # Windows locale.getlocale() yields display names, not 'zh_*'.
        with mock.patch.object(i18n.locale, "getlocale",
                               return_value=("Chinese (Simplified)_China", "utf8")):
            self.assertEqual(i18n.detect_lang(), "zh")

    def test_c_locale_is_en(self):
        with mock.patch.object(i18n.locale, "getlocale", return_value=("C", "UTF-8")), \
             mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(i18n.detect_lang(), "en")

    def test_none_locale_is_en(self):
        with mock.patch.object(i18n.locale, "getlocale", return_value=(None, None)), \
             mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(i18n.detect_lang(), "en")

    def test_env_lang_fallback_zh(self):
        with mock.patch.object(i18n.locale, "getlocale", return_value=(None, None)), \
             mock.patch.dict(os.environ, {"LANG": "zh_CN.UTF-8"}, clear=True):
            self.assertEqual(i18n.detect_lang(), "zh")

    def test_env_lc_all_priority_over_lang(self):
        with mock.patch.object(i18n.locale, "getlocale", return_value=(None, None)), \
             mock.patch.dict(os.environ,
                             {"LC_ALL": "en_US.UTF-8", "LANG": "zh_CN.UTF-8"}, clear=True):
            self.assertEqual(i18n.detect_lang(), "en")

    def test_make_t_rejects_unsupported(self):
        with self.assertRaises(ValueError):
            i18n.make_t("xx")

    def test_translator_falls_back_to_en_for_missing_lang(self):
        t = i18n.make_t("zh")
        with mock.patch.dict(i18n.CATALOG, {"tmp.key": {"en": "hello {name}"}}):
            self.assertEqual(t("tmp.key", name="x"), "hello x")

    def test_catalog_every_entry_has_both_languages(self):
        for key, entry in i18n.CATALOG.items():
            self.assertTrue(entry.get("en"), f"{key} missing en")
            self.assertTrue(entry.get("zh"), f"{key} missing zh")

    def test_every_key_used_by_viewer_exists_in_catalog(self):
        src = (REPO / "scripts" / "viewer.py").read_text(encoding="utf-8")
        keys = set(re.findall(r'\btr\(\s*"([^"]+)"', src))
        keys |= set(re.findall(r'"(bind\.[a-z_]+)"', src))
        self.assertTrue(keys)
        for key in sorted(keys):
            self.assertIn(key, i18n.CATALOG, f"viewer uses unknown catalog key {key!r}")


class LangResolutionTests(_ViewerTestCase):
    """ViewerApp lang parameter: explicit unsupported raises, None auto-detects."""

    async def test_unsupported_lang_raises_value_error(self):
        with tempfile.TemporaryDirectory(prefix="viewer-lang-") as td:
            with self.assertRaises(ValueError):
                viewer.ViewerApp(Path(td), lang="xx")

    async def test_auto_default_resolves_via_detect_lang(self):
        with tempfile.TemporaryDirectory(prefix="viewer-lang-") as td:
            with mock.patch.object(viewer, "detect_lang", return_value="zh"):
                app = viewer.ViewerApp(Path(td))  # lang=None -> auto
            self.assertEqual(app.lang, "zh")
            async with app.run_test(size=SIZE) as pilot:
                await pilot.pause()
                self.assertIn("拓扑", static_text(app, "#topo-title"))

    async def test_explicit_en_overrides_chinese_locale(self):
        with tempfile.TemporaryDirectory(prefix="viewer-lang-") as td:
            with mock.patch.object(viewer, "detect_lang", return_value="zh"):
                app = viewer.ViewerApp(Path(td), lang="en")
            self.assertEqual(app.lang, "en")
            async with app.run_test(size=SIZE) as pilot:
                await pilot.pause()
                self.assertIn("TOPOLOGY", static_text(app, "#topo-title"))

    def test_cli_rejects_unsupported_lang(self):
        with self.assertRaises(SystemExit) as cm:
            viewer.main(["--root", ".", "--lang", "xx"])
        self.assertEqual(cm.exception.code, 2)  # argparse choices rejection


class ZhFixtureViewerTests(_ViewerTestCase):
    """Chinese chrome on the 18-node generic fixture (copied read-only)."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="viewer-zh-fixture-")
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

    async def test_zh_topology_ancestry_and_detail_markers(self):
        app = viewer.ViewerApp(self.root, lang="zh")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            self.assertIn("拓扑", static_text(app, "#topo-title"))
            self.assertIn("最长路径（6）", static_text(app, "#topo-title"))
            self.assertIn("只读视图", screen_text(app))
            app.select_node("n016-dirty-blend")
            await pilot.pause()
            crumb = static_text(app, "#breadcrumb")
            self.assertIn("祖先路径", crumb)
            self.assertIn("深度 5", crumb)
            self.assertIn("2 条派生路径", crumb)
            detail = static_text(app, "#detail")
            self.assertIn("身份未声明（identity undeclared）", detail)
            self.assertIn("脏工作区（DIRTY）", detail)
            self.assertIn("状态 ", detail)

    async def test_zh_comparison_screen(self):
        app = viewer.ViewerApp(self.root, lang="zh")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            await pilot.press("c")
            await pilot.pause()
            self.assertIsInstance(app.screen, viewer.ComparisonScreen)
            self.assertIn("比较", screen_text(app))
            head = static_text(app, "#cmp-head")
            body = static_text(app, "#cmp-body")
            self.assertIn("当前最佳（current best）：无", head)
            self.assertIn("身份未声明（identity undeclared）", head)
            self.assertIn("主指标（Primary Metric）声明不同", head)
            # display suppression note localized; machine counts stay verbatim
            self.assertIn("极差检验不适用（init n=0 vs 2）", body)
            self.assertIn("均值", body)
            self.assertIn("极差", body)
            self.assertIn("声明（claim）：confirmed", body)
            self.assertIn("问题：", body)
            self.assertIn("判定（verdict）：", body)
            self.assertIn("身份未声明（identity undeclared）", body)
            await pilot.press("escape")
            await pilot.pause()
            self.assertNotIsInstance(app.screen, viewer.ComparisonScreen)

    async def test_zh_findings_grade_labels(self):
        findings = [
            Finding("n001-baseline-ridge", "fake-blocking-rule", BLOCKING,
                    "synthetic blocking detail"),
            Finding("c001-context-vs-baseline", "fake-advisory-rule", ADVISORY,
                    "synthetic advisory detail"),
        ]
        with mock.patch.object(viewer, "scan", return_value=findings):
            app = viewer.ViewerApp(self.root, lang="zh")
            async with app.run_test(size=SIZE) as pilot:
                await pilot.pause()
                banner = static_text(app, "#findings")
                self.assertIn("阻断（blocking）发现", banner)
                self.assertIn("建议（advisory）发现", banner)
                # Finding.rule / detail remain English (agent-facing diagnostics)
                self.assertIn("fake-blocking-rule", banner)
                self.assertIn("synthetic blocking detail", banner)
                self.assertIn("fake-advisory-rule", banner)

    async def test_zh_footer_binding_descriptions(self):
        app = viewer.ViewerApp(self.root, lang="zh")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            text = screen_text(app)
            self.assertIn("谱系聚焦", text)
            self.assertIn("退出", text)


class ZhSyntheticViewerTests(_ViewerTestCase):
    """Chinese chrome on the spec-final synthetic store (ranked Comparable Set,
    gate marker, qualified 'beats range', identity mismatch, axis declarations)."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="viewer-zh-synthetic-")
        cls.root = Path(cls._tmp.name) / "store"
        SyntheticSpecStoreTests._build(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        self._snap = snapshot(self.root)

    def tearDown(self):
        self.assertEqual(snapshot(self.root), self._snap,
                         "Viewer must never write to the store")

    async def test_zh_current_best_gate_and_beats_range(self):
        app = viewer.ViewerApp(self.root, lang="zh")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            await pilot.press("c")
            await pilot.pause()
            head = static_text(app, "#cmp-head")
            body = static_text(app, "#cmp-body")
            self.assertIn("当前最佳（current best）", head)
            self.assertIn("n002-beta", head)
            self.assertIn("可比集（Comparable Set）", head)
            self.assertIn("ds-a-v1", head)
            self.assertIn("门槛（Gate）失守", head)
            self.assertIn("超出范围（beats range）", body)
            self.assertIn("已记录的声明仍为权威", body)
            self.assertIn("声明（claim）：unconfirmed", body)
            self.assertIn("数据身份（Data Identity）不一致", body)
            self.assertIn("ds-a-v1 vs ds-a-v2", body)

    async def test_zh_axis_and_staleness_markers(self):
        app = viewer.ViewerApp(self.root, lang="zh")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            app.select_node("n001-alpha")
            await pilot.pause()
            detail = static_text(app, "#detail")
            self.assertIn("不确定性轴（Uncertainty Axis）：fold", detail)
            self.assertIn("轴未声明（axis undeclared）", detail)
            self.assertIn("身份已被 ds-a-v2 取代", detail)
            app.select_node("n006-noid")
            await pilot.pause()
            self.assertIn("身份未声明（identity undeclared）",
                          static_text(app, "#detail"))


if __name__ == "__main__":
    unittest.main()
