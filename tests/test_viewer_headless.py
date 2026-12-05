"""Headless regressions for the single-window Viewer and its evidence display."""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from textual.containers import VerticalScroll
from textual.widgets import DataTable, Static

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import viewer
import viewer_i18n as i18n
import viewer_model
from validate import ADVISORY, BLOCKING, Finding

FIXTURE = REPO / "tests" / "fixtures" / "viewer"
SIZE = (132, 34)


def snapshot(root):
    return {path.relative_to(root): (path.stat().st_mtime_ns, path.read_bytes())
            for path in root.rglob("*") if path.is_file()}


def content(app, selector="#content"):
    return str(app.query_one(selector, Static).content)


async def until(pilot, predicate):
    async with asyncio.timeout(5):
        while not predicate():
            await pilot.pause(0.02)
    await pilot.pause()


async def ready(app, pilot):
    await until(pilot, lambda: not app.refreshing and not app.checking)


class FixtureViewerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "viewer"
        shutil.copytree(FIXTURE, self.root)

    async def test_axes_follow_the_layout_and_reveal_offscreen_cards(self):
        for size, lang in ((SIZE, "en"), ((78, 26), "zh")):
            with self.subTest(size=size, lang=lang):
                app = viewer.ViewerApp(self.root, lang=lang)
                async with app.run_test(size=size) as pilot:
                    await ready(app, pilot)
                    ids = {viewer.short(node_id): node_id for node_id in app.store.nodes}
                    graph = app.query_one(viewer.Map)
                    self.assertEqual(set(graph.tiles), set(app.store.nodes))
                    self.assertIn(ids["n002"], app.store.nodes[ids["n007"]].parents)
                    app.select(ids["n002"])
                    self.assertIs(app.focused, graph)
                    for key, node in (("right", "n003"), ("right", "n004"), ("right", "n007"),
                                      ("left", "n004"), ("left", "n003"), ("down", "n005"),
                                      ("up", "n003"), ("up", "n003"), ("left", "n002")):
                        await pilot.press(key)
                        self.assertEqual(app.selected, ids[node])
                        left, _, width, _ = graph.tiles[app.selected]
                        self.assertLessEqual(graph.xpos, left)
                        self.assertLessEqual(left + width, graph.xpos + graph.size.width)
                    await pilot.press("l")
                    self.assertTrue(app.focus_lineage)
                    self.assertEqual(set(graph.tiles), {node.id for node in app.scope()})
                    await pilot.press("l")
                    self.assertEqual(set(graph.tiles), set(app.store.nodes))

    async def test_search_list_detail_and_keyboard_scrolling(self):
        app = viewer.ViewerApp(self.root, lang="zh")
        async with app.run_test(size=(78, 26)) as pilot:
            await ready(app, pilot)
            await pilot.press("slash", *"n004", "enter")
            self.assertEqual(viewer.short(app.selected), "n004")
            self.assertIn("假设", content(app))
            self.assertIn("前置节点", content(app))
            await pilot.press("2", "down")
            self.assertEqual(viewer.short(app.selected), "n005")
            await pilot.press("enter")
            self.assertEqual(app.mode, "read")
            self.assertFalse(app.query_one(viewer.Map).display)
            await pilot.press("v")
            inspector = app.query_one(VerticalScroll)
            self.assertIs(app.focused, inspector)
            await pilot.press("down", "down", "down")
            await pilot.pause(0.25)
            self.assertGreater(inspector.scroll_y, 0)
            await pilot.press("escape")
            self.assertEqual(app.mode, "list")
            self.assertIs(app.focused, app.query_one(DataTable))

    async def test_compare_pins_and_findings_stay_in_one_read_only_window(self):
        before = snapshot(self.root)
        app = viewer.ViewerApp(self.root, lang="en")
        async with app.run_test(size=SIZE) as pilot:
            await ready(app, pilot)
            ids = {viewer.short(node_id): node_id for node_id in app.store.nodes}
            for node in ("n002", "n014"):
                app.select(ids[node])
                await pilot.press("c")
            await pilot.click("#tab-compare")
            table = app.query_one(DataTable)
            self.assertIs(app.focused, table)
            self.assertIn("Data version undeclared", content(app))
            self.assertIn("Recorded Comparisons", content(app, "#comparison-records"))
            await pilot.press("down")
            self.assertIn("Gate breached", content(app))
            await pilot.press("c")
            self.assertEqual(app.pins, [ids["n002"]])
            await pilot.press("shift+c")
            self.assertFalse(app.pins)
            self.assertIn("Temporary comparisons are not saved.", content(app))
            self.assertIs(app.focused, app.query_one(VerticalScroll))
            await pilot.click("#tab-findings")
            self.assertIs(app.focused, table)
            self.assertIn("Scan ", content(app))
            self.assertIn("Validation ", content(app))
            self.assertTrue(any(finding.severity == BLOCKING for finding in app.findings))
            index = next(index for index, finding in enumerate(app.findings)
                         if index > 0 and finding.record_id in app.store.nodes)
            expected = app.findings[index].record_id
            table.move_cursor(row=index)
            await pilot.press("g")
            self.assertEqual((app.mode, app.selected), ("graph", expected))
        self.assertEqual(before, snapshot(self.root))

    async def test_newest_refresh_replaces_snapshot_and_discards_old_validation(self):
        started, release = threading.Event(), threading.Event()
        node_id = "n001-baseline-ridge"
        path = self.root / "experiments" / node_id / "node.yaml"
        original = path.read_bytes()
        seen = []

        def slow_validate(root, *, files):
            record, _, _ = files.yaml(path)
            title = record["title"]
            seen.append(title)
            if len(seen) == 1:
                started.set()
                if not release.wait(5):
                    raise RuntimeError("validation worker did not receive release")
                self.assertEqual(files.yaml(path)[0]["title"], title)
            return [Finding(node_id, "synthetic", ADVISORY, title)]

        app = viewer.ViewerApp(self.root, lang="en")
        with mock.patch.object(viewer_model, "scan", side_effect=slow_validate):
            async with app.run_test(size=SIZE) as pilot:
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 2))
                    self.assertIn("Validating", content(app, "#status"))
                    app.select(node_id)
                    for title in (b"INTERMEDIATE", b"NEWEST"):
                        path.write_bytes(re.sub(rb"(?m)^title: [^\r\n]+", b"title: " + title, original, count=1))
                        await pilot.press("r")
                    await until(pilot, lambda: app.store.nodes[node_id].title == "NEWEST")
                    self.assertEqual(app.selected, node_id)
                    self.assertFalse(app.findings)
                    await pilot.press("5")
                    self.assertIn("Validating", content(app))
                finally:
                    release.set()
                await ready(app, pilot)
                self.assertEqual(len(seen), 2)
                self.assertEqual([finding.detail for finding in app.findings], ["NEWEST"])
                self.assertIn("NEWEST", content(app))


class EmptyViewerTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_store_and_explicit_locale_override(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with mock.patch.object(i18n, "detect_lang", return_value="zh"):
            self.assertEqual(viewer.ViewerApp(root).lang, "zh")
            app = viewer.ViewerApp(root, lang="en")
            async with app.run_test(size=(78, 26)) as pilot:
                await ready(app, pilot)
                self.assertEqual(app.lang, "en")
                await pilot.press("left", "right", "enter")
                self.assertIsNone(app.selected)
                self.assertIn("No experiment nodes.", content(app))


class EvidenceViewerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self._build(self.root)

    async def test_full_record_and_recorded_comparisons_preserve_evidence(self):
        app = viewer.ViewerApp(self.root, lang="en")
        async with app.run_test(size=SIZE) as pilot:
            await ready(app, pilot)
            app.select("n001-alpha")
            self.assertNotIn("synthetic run log", content(app))
            await pilot.press("v")
            detail = content(app)
            for phrase in ("Uncertainty Axis: fold", "Uncertainty Axis: item", "axis undeclared",
                           "identity superseded by ds-a-v2", "synthetic run log", "current best", "gate breached"):
                self.assertIn(phrase, detail)
            await pilot.press("4")
            recorded = content(app, "#comparison-records")
            for phrase in ("beats range", "recorded claim stays authority", "claim: unconfirmed",
                           "DATA IDENTITY MISMATCH", "ds-a-v1 vs ds-a-v2", "Synthetic verdict prose"):
                self.assertIn(phrase, recorded)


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
        for name in ("viewer.py", "viewer_model.py"):
            source = (REPO / "scripts" / name).read_text(encoding="utf-8")
            keys = set(re.findall(r'\btr\(\s*"([^"]+)"', source))
            keys.update(f"ui.{key}" for key in re.findall(r'\bui\(\s*"([^"]+)"', source))
            self.assertTrue(keys)
            self.assertFalse(keys - i18n.CATALOG.keys())
