"""Hermetic tests for the multi-model-consult fallback script (stdlib only).

Run from the repo root:

    .venv\\Scripts\\python.exe -m unittest discover -s tests -p test_consult.py -v

Loads the CANONICAL template script (no build step required). No network, no
real model CLIs: subprocess behavior is exercised with fake adapters backed by
the test runner's own Python interpreter, and detection is monkeypatched.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "src" / "mlstack" / "templates" / "skills"
          / "multi-model-consult" / "scripts" / "consult.py")


def _load_consult():
    spec = importlib.util.spec_from_file_location("consult_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    # Register before exec: dataclasses resolves annotations via sys.modules.
    sys.modules[spec.name] = module
    # Never write __pycache__ next to the canonical template.
    saved = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = saved
    return module


consult = _load_consult()


def _fake_adapter(code: str) -> consult.Adapter:
    """Adapter whose CLI is this Python interpreter running `-c code`."""
    return consult.Adapter(
        cli="fake-python", argv=lambda exe, cwd: [exe, "-c", code]
    )


FAKE_OK = _fake_adapter("print('FAKE-OK')")
FAKE_ECHO = _fake_adapter("import sys; print(sys.stdin.read())")
FAKE_SLOW = _fake_adapter("import time; time.sleep(30)")
FAKE_ERR = _fake_adapter(
    "import sys; sys.stderr.write('boom\\n'); sys.exit(3)"
)
FAKE_WHICH = lambda name: sys.executable  # noqa: E731


class AdapterCommandTests(unittest.TestCase):
    def test_readonly_flags_per_cli(self):
        cwd = str(ROOT)
        claude = consult.build_argv("claude", "claude-exe", cwd)
        self.assertIn("-p", claude)
        self.assertEqual(claude[claude.index("--tools") + 1], "Read,Glob,Grep")
        self.assertIn("--no-session-persistence", claude)
        self.assertIn("--strict-mcp-config", claude)
        self.assertEqual(
            claude[claude.index("--output-format") + 1], "text")

        codex = consult.build_argv("codex", "codex-exe", cwd)
        self.assertIn("exec", codex)
        self.assertEqual(codex[codex.index("--sandbox") + 1], "read-only")
        self.assertIn("--ephemeral", codex)
        self.assertIn("--skip-git-repo-check", codex)
        self.assertEqual(codex[codex.index("-C") + 1], cwd)

        gemini = consult.build_argv("gemini", "gemini-exe", cwd)
        self.assertIn("-p", gemini)
        self.assertEqual(
            gemini[gemini.index("--approval-mode") + 1], "plan")

        qwen = consult.build_argv("qwen", "qwen-exe", cwd)
        self.assertEqual(qwen[qwen.index("--approval-mode") + 1], "plan")
        self.assertIn("--no-chat-recording", qwen)

    def test_no_hardcoded_model_ids_or_unsafe_flags(self):
        for name in consult.ADAPTERS:
            argv = consult.build_argv(name, "exe", ".")
            self.assertNotIn("--model", argv, name)
            self.assertNotIn("-m", argv, name)
            for unsafe in ("--dangerously-skip-permissions",
                           "--dangerously-bypass-approvals-and-sandbox",
                           "--yolo", "-y", "--approval-mode yolo"):
                self.assertNotIn(unsafe, argv, name)


class DetectionTests(unittest.TestCase):
    def test_auto_detection_monkeypatched_which(self):
        paths = {"claude": "/fake/claude", "qwen": "/fake/qwen.cmd"}
        found = consult.available_adapters(which=paths.get)
        self.assertEqual(found, {"claude": "/fake/claude", "qwen": "/fake/qwen.cmd"})
        # Insertion order follows ADAPTERS, not the fake map.
        self.assertEqual(list(found), ["claude", "qwen"])

    def test_auto_detection_none_available(self):
        self.assertEqual(consult.available_adapters(which=lambda name: None), {})

    def test_which_resolves_cmd_shims(self):
        # shutil.which honors PATHEXT on Windows; the script must pass the
        # RESOLVED path to subprocess (shell=False), not the bare name.
        with mock.patch.object(consult.shutil, "which",
                               return_value="C:\\npm\\codex.cmd") as fake:
            found = consult.available_adapters()
        self.assertEqual(found["codex"], "C:\\npm\\codex.cmd")
        self.assertTrue(all(call.args[0] == a.cli
                            for call, a in zip(fake.call_args_list,
                                               consult.ADAPTERS.values())))


class ExtractionTests(unittest.TestCase):
    # Shape captured live from codex-cli 0.170.0 on Windows (2026-12-02).
    CODEX_JSONL = (
        '{"type":"thread.started","thread_id":"t1"}\n'
        '{"type":"item.completed","item":{"id":"item_0","type":"error",'
        '"message":"config warning"}}\n'
        '{"type":"turn.started"}\n'
        '{"type":"item.completed","item":{"id":"item_2",'
        '"type":"agent_message","text":"PONG"}}\n'
        '{"type":"turn.completed","usage":{"input_tokens":1}}\n'
    )

    def test_codex_jsonl_last_agent_message(self):
        self.assertEqual(consult.extract_response("codex", self.CODEX_JSONL, ""),
                         "PONG")

    def test_codex_legacy_event_shape(self):
        out = '{"type":"agent_message","message":"OLD-OK"}\n'
        self.assertEqual(consult.extract_response("codex", out, ""), "OLD-OK")

    def test_codex_no_message_is_none(self):
        self.assertIsNone(consult.extract_response("codex", "noise\n", ""))
        self.assertIsNone(consult.extract_response(
            "codex", '{"type":"item.completed","item":{"type":"agent_message",'
                     '"text":"   "}}\n', ""))

    def test_stdout_adapters_strip(self):
        for name in ("claude", "gemini", "qwen"):
            self.assertEqual(consult.extract_response(name, "  hi \n", ""), "hi")
            self.assertIsNone(consult.extract_response(name, "  \n", ""))


class ConsultOrchestrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cwd = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_parallel_collection(self):
        spans = []

        def fake_run(name, exe, prompt, cwd, timeout):
            start = time.monotonic()
            time.sleep(0.2)
            spans.append((start, time.monotonic()))
            return consult.Result(name, "ok", f"resp-{name}")

        roster = {"a": FAKE_OK, "b": FAKE_OK, "c": FAKE_OK}
        with mock.patch.dict(consult.ADAPTERS, roster, clear=True), \
                mock.patch.object(consult, "run_model", fake_run):
            results, exit_code = consult.consult(
                ["a", "b", "c"], "brief", self.cwd, 5, which=FAKE_WHICH)
        self.assertEqual(exit_code, 0)
        self.assertEqual([r.name for r in results], ["a", "b", "c"])
        self.assertEqual([r.response for r in results],
                         ["resp-a", "resp-b", "resp-c"])
        # Overlap proves parallelism: serial execution cannot overlap 0.2s spans.
        self.assertLess(max(s for s, _ in spans), min(e for _, e in spans))

    def test_per_model_timeout_kills_and_fails(self):
        with mock.patch.dict(consult.ADAPTERS, {"slow": FAKE_SLOW}, clear=True):
            start = time.monotonic()
            results, exit_code = consult.consult(
                ["slow"], "brief", self.cwd, 1.0, which=FAKE_WHICH)
        elapsed = time.monotonic() - start
        self.assertEqual(exit_code, 1)  # timeout is NOT approval
        self.assertEqual(results[0].status, "timeout")
        self.assertIn("not approval", results[0].detail)
        self.assertLess(elapsed, 15)  # killed, not waited out (30s sleep)

    def test_cli_error_fails_loud(self):
        with mock.patch.dict(consult.ADAPTERS, {"bad": FAKE_ERR}, clear=True):
            results, exit_code = consult.consult(
                ["bad"], "brief", self.cwd, 30, which=FAKE_WHICH)
        self.assertEqual(exit_code, 1)
        self.assertEqual(results[0].status, "error")
        self.assertEqual(results[0].returncode, 3)
        self.assertIn("boom", results[0].detail)

    def test_missing_requested_member_never_substituted(self):
        ghost = consult.Adapter(cli="mlstack-definitely-missing-cli",
                                argv=lambda exe, cwd: [exe])
        which = lambda name: None if name == ghost.cli else sys.executable  # noqa: E731
        with mock.patch.dict(consult.ADAPTERS,
                             {"ghost": ghost, "fast": FAKE_OK}, clear=True):
            results, exit_code = consult.consult(
                ["ghost", "fast"], "brief", self.cwd, 30, which=which)
        self.assertEqual(exit_code, 1)
        self.assertEqual([r.name for r in results], ["ghost", "fast"])
        self.assertEqual(results[0].status, "unavailable")
        self.assertIn("no substitution", results[0].detail)
        self.assertEqual(results[1].status, "ok")

    def test_readonly_preamble_and_brief_sent_via_stdin(self):
        with mock.patch.dict(consult.ADAPTERS, {"echo": FAKE_ECHO}, clear=True):
            results, exit_code = consult.consult(
                ["echo"], "BRIEF-BODY", self.cwd, 30, which=FAKE_WHICH)
        self.assertEqual(exit_code, 0)
        self.assertIn("Analysis only", results[0].response)
        self.assertIn("BRIEF-BODY", results[0].response)

    def test_no_files_written(self):
        (self.cwd / "sub").mkdir()
        (self.cwd / "sub" / "node.yaml").write_text("x: 1\n", encoding="utf-8")
        (self.cwd / "keep.txt").write_text("keep\n", encoding="utf-8")
        brief = self.cwd / "brief.md"
        brief.write_text("BRIEF-BODY", encoding="utf-8")

        def snapshot():
            return {f.relative_to(self.cwd).as_posix(): f.read_bytes()
                    for f in self.cwd.rglob("*") if f.is_file()}

        before = snapshot()
        with mock.patch.dict(consult.ADAPTERS,
                             {"one": FAKE_OK, "two": FAKE_ECHO}, clear=True):
            results, exit_code = consult.consult(
                ["one", "two"], brief.read_text(encoding="utf-8"),
                self.cwd, 30, which=FAKE_WHICH)
        self.assertEqual(exit_code, 0)
        self.assertEqual(snapshot(), before)


class ReportTests(unittest.TestCase):
    def test_report_markdown_structure(self):
        results = [
            consult.Result("claude", "ok", "CLAUDE-TEXT"),
            consult.Result("codex", "timeout", "", "timed out after 1s"),
            consult.Result("gemini", "unavailable", "", "CLI 'gemini' not found"),
        ]
        report = consult.render_report(results, "brief.md", "repo", 300)
        self.assertIn("# Multi-model consultation", report)
        self.assertIn("## claude (status: ok)", report)
        self.assertIn("CLAUDE-TEXT", report)
        self.assertIn("## codex (status: timeout)", report)
        self.assertIn("timed out after 1s", report)
        self.assertIn("## gemini (status: unavailable)", report)
        self.assertIn("(no response captured)", report)
        self.assertTrue(report.rstrip().endswith(
            "## Synthesis (driving agent fills)"))
        # The script never synthesizes.
        self.assertNotIn("CLAUDE-TEXT", report.split(
            "## Synthesis (driving agent fills)")[1])


class MainTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.brief = self.tmp / "brief.md"
        self.brief.write_text("BRIEF-BODY", encoding="utf-8")

    def _main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = consult.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_end_to_end_auto_roster(self):
        with mock.patch.dict(consult.ADAPTERS, {"fast": FAKE_OK}, clear=True), \
                mock.patch.object(consult.shutil, "which",
                                  return_value=sys.executable):
            rc, out, err = self._main(
                ["--brief", str(self.brief), "--models", "auto",
                 "--timeout", "30", "--cwd", str(self.tmp)])
        self.assertEqual(rc, 0)
        self.assertIn("## fast (status: ok)", out)
        self.assertIn("FAKE-OK", out)
        self.assertIn("## Synthesis (driving agent fills)", out)

    def test_end_to_end_failure_exit(self):
        with mock.patch.dict(consult.ADAPTERS, {"bad": FAKE_ERR}, clear=True), \
                mock.patch.object(consult.shutil, "which",
                                  return_value=sys.executable):
            rc, out, _ = self._main(
                ["--brief", str(self.brief), "--models", "bad",
                 "--cwd", str(self.tmp)])
        self.assertEqual(rc, 1)
        self.assertIn("## bad (status: error)", out)

    def test_auto_mode_no_clis_is_blocker(self):
        with mock.patch.object(consult.shutil, "which", return_value=None):
            rc, out, err = self._main(["--brief", str(self.brief)])
        self.assertEqual(rc, 1)
        self.assertIn("no model CLIs detected", err)

    def test_usage_errors(self):
        rc, _, err = self._main(
            ["--brief", str(self.brief), "--models", "bogus"])
        self.assertEqual(rc, 2)
        self.assertIn("unknown adapter", err)
        rc, _, err = self._main(["--brief", str(self.tmp / "absent.md")])
        self.assertEqual(rc, 2)
        self.assertIn("brief file not found", err)
        rc, _, err = self._main(
            ["--brief", str(self.brief), "--timeout", "0"])
        self.assertEqual(rc, 2)
        rc, _, err = self._main(
            ["--brief", str(self.brief), "--cwd", str(self.tmp / "absent")])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
