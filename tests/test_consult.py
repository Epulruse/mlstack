"""Hermetic tests for the multi-model-consult CLI script (stdlib only).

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
import json
import os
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
        cli="fake-python", argv=lambda exe, cwd, model: [exe, "-c", code]
    )


FAKE_OK = _fake_adapter("print('FAKE-OK')")
FAKE_ECHO = _fake_adapter("import sys; print(sys.stdin.read())")
FAKE_SLOW = _fake_adapter("import time; time.sleep(30)")
FAKE_ERR = _fake_adapter(
    "import sys; sys.stderr.write('boom\\n'); sys.exit(3)"
)
# Echoes the per-invocation model argument (argv[1] after -c code).
FAKE_MODEL_ECHO = consult.Adapter(
    cli="fake-python",
    argv=lambda exe, cwd, model: [exe, "-c",
                                  "import sys; print('MODEL=' + sys.argv[1])",
                                  model],
)
FAKE_WHICH = lambda name: sys.executable  # noqa: E731


def _cfg(**over) -> dict:
    base = {"version": 1,
            "roster": [{"harness": "claude", "models": ["sonnet"]}],
            "timeout_seconds": 300}
    base.update(over)
    return base


def _delegate(harness: str, model: str) -> consult.Delegate:
    return consult.Delegate(harness, model)


class AdapterCommandTests(unittest.TestCase):
    def test_readonly_flags_per_cli(self):
        cwd = str(ROOT)
        claude = consult.build_argv("claude", "claude-exe", cwd, "M")
        self.assertIn("-p", claude)
        self.assertEqual(claude[claude.index("--tools") + 1], "Read,Glob,Grep")
        self.assertIn("--no-session-persistence", claude)
        self.assertIn("--strict-mcp-config", claude)
        # json output is required for the modelUsage fail-loud assertion.
        self.assertEqual(
            claude[claude.index("--output-format") + 1], "json")

        codex = consult.build_argv("codex", "codex-exe", cwd, "M")
        self.assertIn("exec", codex)
        self.assertEqual(codex[codex.index("--sandbox") + 1], "read-only")
        self.assertIn("--ephemeral", codex)
        self.assertIn("--skip-git-repo-check", codex)
        self.assertEqual(codex[codex.index("-C") + 1], cwd)

        gemini = consult.build_argv("gemini", "gemini-exe", cwd, "M")
        self.assertIn("-p", gemini)
        self.assertEqual(
            gemini[gemini.index("--approval-mode") + 1], "plan")

        qwen = consult.build_argv("qwen", "qwen-exe", cwd, "M")
        self.assertEqual(qwen[qwen.index("--approval-mode") + 1], "plan")
        self.assertIn("--no-chat-recording", qwen)

        agy = consult.build_argv("agy", "agy-exe", cwd, "M")
        self.assertIn("-p", agy)

    def test_model_flag_per_adapter(self):
        # Per-invocation model flags only — never a harness config edit.
        cases = {
            "claude": "--model",
            "codex": "-m",
            "gemini": "-m",
            "qwen": "-m",
            "agy": "--model",
        }
        for name, flag in cases.items():
            argv = consult.build_argv(name, "exe", ".", "USER-CHOSEN-ID")
            self.assertIn(flag, argv, name)
            self.assertEqual(argv[argv.index(flag) + 1], "USER-CHOSEN-ID",
                             name)

    def test_no_hardcoded_model_ids_or_unsafe_flags(self):
        for name in consult.ADAPTERS:
            argv = consult.build_argv(name, "exe", ".", "M")
            # The only model string is the caller-supplied one.
            for literal in ("sonnet", "opus", "haiku", "fable", "gpt-",
                            "gemini-", "qwen3", "claude-"):
                self.assertNotIn(literal, argv, name)
            for unsafe in ("--dangerously-skip-permissions",
                           "--dangerously-bypass-approvals-and-sandbox",
                           "--yolo", "-y", "--approval-mode yolo", "--trust"):
                self.assertNotIn(unsafe, argv, name)
        # No default model exists: the model argument is mandatory.
        with self.assertRaises(TypeError):
            consult.build_argv("claude", "exe", ".")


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
        self.assertEqual(
            consult.extract_response("codex", self.CODEX_JSONL, "", "M"),
            "PONG")

    def test_codex_legacy_event_shape(self):
        out = '{"type":"agent_message","message":"OLD-OK"}\n'
        self.assertEqual(consult.extract_response("codex", out, "", "M"),
                         "OLD-OK")

    def test_codex_no_message_is_none(self):
        self.assertIsNone(consult.extract_response("codex", "noise\n", "", "M"))
        self.assertIsNone(consult.extract_response(
            "codex", '{"type":"item.completed","item":{"type":"agent_message",'
                     '"text":"   "}}\n', "", "M"))

    def test_stdout_adapters_strip(self):
        for name in ("gemini", "qwen", "agy"):
            self.assertEqual(consult.extract_response(name, "  hi \n", "", "M"),
                             "hi")
            self.assertIsNone(consult.extract_response(name, "  \n", "", "M"))

    # --- claude: json result + modelUsage/model fail-loud assertion ---------

    def test_claude_json_alias_resolution_accepted(self):
        out = json.dumps({"result": "TEXT",
                          "modelUsage": {"claude-sonnet-4-6": {}}})
        self.assertEqual(consult.extract_response("claude", out, "", "sonnet"),
                         "TEXT")

    def test_claude_json_full_id_exact_accepted(self):
        out = json.dumps({"result": "TEXT",
                          "modelUsage": {"claude-opus-4-8": {}}})
        self.assertEqual(
            consult.extract_response("claude", out, "", "claude-opus-4-8"),
            "TEXT")

    def test_claude_top_level_model_field_accepted(self):
        out = json.dumps({"result": "TEXT", "model": "claude-sonnet-4-6"})
        self.assertEqual(consult.extract_response("claude", out, "", "sonnet"),
                         "TEXT")

    def test_claude_model_mismatch_fails_loud(self):
        out = json.dumps({"result": "SUBSTITUTED",
                          "modelUsage": {"claude-opus-4-8": {}}})
        with self.assertRaises(consult.VerificationError) as ctx:
            consult.extract_response("claude", out, "", "sonnet")
        self.assertIn("model mismatch", str(ctx.exception))
        self.assertIn("sonnet", str(ctx.exception))
        self.assertIn("claude-opus-4-8", str(ctx.exception))

    def test_claude_no_model_info_fails_loud(self):
        out = json.dumps({"result": "TEXT"})
        with self.assertRaises(consult.VerificationError) as ctx:
            consult.extract_response("claude", out, "", "sonnet")
        self.assertIn("cannot verify model", str(ctx.exception))

    def test_claude_error_result_fails_loud(self):
        out = json.dumps({"is_error": True,
                          "result": "API Error: 400 overdue payment"})
        with self.assertRaises(consult.VerificationError) as ctx:
            consult.extract_response("claude", out, "", "sonnet")
        self.assertIn("400 overdue payment", str(ctx.exception))

    def test_claude_non_json_is_none(self):
        self.assertIsNone(consult.extract_response("claude", "noise", "", "M"))
        self.assertIsNone(consult.extract_response("claude", "", "", "M"))

    def test_claude_empty_result_with_valid_usage_is_none(self):
        out = json.dumps({"result": "  ",
                          "modelUsage": {"claude-sonnet-4-6": {}}})
        self.assertIsNone(consult.extract_response("claude", out, "", "sonnet"))


class ConfigTests(unittest.TestCase):
    def test_legal_single_harness_multiple_models(self):
        config = consult.validate_config(_cfg(roster=[
            {"harness": "claude", "models": ["sonnet", "opus"]}]))
        self.assertEqual([d.name for d in config.delegates],
                         ["claude:sonnet", "claude:opus"])
        self.assertEqual(config.timeout_seconds, 300)

    def test_legal_multiple_harnesses_order_preserved(self):
        config = consult.validate_config(_cfg(roster=[
            {"harness": "codex", "models": ["gpt-x"]},
            {"harness": "claude", "models": ["sonnet", "opus"]},
            {"harness": "qwen", "models": ["qwen-x"]},
        ]))
        self.assertEqual([d.name for d in config.delegates],
                         ["codex:gpt-x", "claude:sonnet", "claude:opus",
                          "qwen:qwen-x"])

    def test_illegal_configs_rejected(self):
        cases = {
            "empty roster": _cfg(roster=[]),
            "missing roster": {"version": 1, "timeout_seconds": 300},
            "roster not list": _cfg(roster="claude"),
            "entry not object": _cfg(roster=["claude"]),
            "unknown harness": _cfg(roster=[
                {"harness": "bogus", "models": ["m"]}]),
            "harness not string": _cfg(roster=[
                {"harness": 7, "models": ["m"]}]),
            "empty models": _cfg(roster=[
                {"harness": "claude", "models": []}]),
            "missing models": _cfg(roster=[{"harness": "claude"}]),
            "duplicate models": _cfg(roster=[
                {"harness": "claude", "models": ["sonnet", "sonnet"]}]),
            "model not string": _cfg(roster=[
                {"harness": "claude", "models": [7]}]),
            "empty model string": _cfg(roster=[
                {"harness": "claude", "models": [""]}]),
            "blank model string": _cfg(roster=[
                {"harness": "claude", "models": ["   "]}]),
            "version mismatch": _cfg(version=2),
            "version string": _cfg(version="1"),
            "version bool": _cfg(version=True),
            "missing version": {"roster": [
                {"harness": "claude", "models": ["m"]}],
                "timeout_seconds": 300},
            "timeout zero": _cfg(timeout_seconds=0),
            "timeout negative": _cfg(timeout_seconds=-5),
            "timeout float": _cfg(timeout_seconds=1.5),
            "timeout string": _cfg(timeout_seconds="300"),
            "timeout bool": _cfg(timeout_seconds=True),
            "missing timeout": {"version": 1, "roster": [
                {"harness": "claude", "models": ["m"]}]},
            "top level not object": [1, 2],
        }
        for label, data in cases.items():
            with self.subTest(label=label):
                with self.assertRaises(consult.ConfigError) as ctx:
                    consult.validate_config(data)
                self.assertIn("first-use init required (see SKILL.md)",
                              str(ctx.exception))

    def test_load_config_missing_and_unreadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "absent.json"
            with self.assertRaises(consult.ConfigError) as ctx:
                consult.load_config(missing)
            self.assertIn("first-use init required (see SKILL.md)",
                          str(ctx.exception))
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            with self.assertRaises(consult.ConfigError):
                consult.load_config(bad)


class ConsultOrchestrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cwd = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_parallel_collection(self):
        spans = []

        def fake_run(delegate, exe, prompt, cwd, timeout):
            start = time.monotonic()
            time.sleep(0.2)
            spans.append((start, time.monotonic()))
            return consult.Result(delegate.name, "ok",
                                  f"resp-{delegate.name}")

        roster = {"a": FAKE_OK, "b": FAKE_OK, "c": FAKE_OK}
        delegates = [_delegate("a", "m"), _delegate("b", "m"),
                     _delegate("c", "m")]
        with mock.patch.dict(consult.ADAPTERS, roster, clear=True), \
                mock.patch.object(consult, "run_model", fake_run):
            results, exit_code = consult.consult(
                delegates, "brief", self.cwd, 5, which=FAKE_WHICH)
        self.assertEqual(exit_code, 0)
        self.assertEqual([r.name for r in results], ["a:m", "b:m", "c:m"])
        self.assertEqual([r.response for r in results],
                         ["resp-a:m", "resp-b:m", "resp-c:m"])
        # Overlap proves parallelism: serial execution cannot overlap 0.2s spans.
        self.assertLess(max(s for s, _ in spans), min(e for _, e in spans))

    def test_roster_expansion_one_harness_two_models_parallel(self):
        config = consult.validate_config(_cfg(roster=[
            {"harness": "claude", "models": ["sonnet", "opus"]}]))
        spans = []

        def fake_run(delegate, exe, prompt, cwd, timeout):
            start = time.monotonic()
            time.sleep(0.2)
            spans.append((start, time.monotonic()))
            return consult.Result(delegate.name, "ok",
                                  f"resp-{delegate.model}")

        with mock.patch.dict(consult.ADAPTERS, {"claude": FAKE_OK},
                             clear=True), \
                mock.patch.object(consult, "run_model", fake_run):
            results, exit_code = consult.consult(
                list(config.delegates), "brief", self.cwd, 5,
                which=FAKE_WHICH)
        self.assertEqual(exit_code, 0)
        self.assertEqual([r.name for r in results],
                         ["claude:sonnet", "claude:opus"])
        self.assertEqual([r.response for r in results],
                         ["resp-sonnet", "resp-opus"])
        self.assertLess(max(s for s, _ in spans), min(e for _, e in spans))

    def test_per_model_timeout_kills_and_fails(self):
        with mock.patch.dict(consult.ADAPTERS, {"slow": FAKE_SLOW}, clear=True):
            start = time.monotonic()
            results, exit_code = consult.consult(
                [_delegate("slow", "m")], "brief", self.cwd, 1.0,
                which=FAKE_WHICH)
        elapsed = time.monotonic() - start
        self.assertEqual(exit_code, 1)  # timeout is NOT approval
        self.assertEqual(results[0].status, "timeout")
        self.assertIn("not approval", results[0].detail)
        self.assertLess(elapsed, 15)  # killed, not waited out (30s sleep)

    def test_cli_error_fails_loud(self):
        with mock.patch.dict(consult.ADAPTERS, {"bad": FAKE_ERR}, clear=True):
            results, exit_code = consult.consult(
                [_delegate("bad", "m")], "brief", self.cwd, 30,
                which=FAKE_WHICH)
        self.assertEqual(exit_code, 1)
        self.assertEqual(results[0].status, "error")
        self.assertEqual(results[0].returncode, 3)
        self.assertIn("boom", results[0].detail)

    def test_missing_requested_member_never_substituted(self):
        ghost = consult.Adapter(cli="mlstack-definitely-missing-cli",
                                argv=lambda exe, cwd, model: [exe])
        which = lambda name: None if name == ghost.cli else sys.executable  # noqa: E731
        with mock.patch.dict(consult.ADAPTERS,
                             {"ghost": ghost, "fast": FAKE_OK}, clear=True):
            results, exit_code = consult.consult(
                [_delegate("ghost", "m"), _delegate("fast", "m")],
                "brief", self.cwd, 30, which=which)
        self.assertEqual(exit_code, 1)
        self.assertEqual([r.name for r in results], ["ghost:m", "fast:m"])
        self.assertEqual(results[0].status, "unavailable")
        self.assertIn("no substitution", results[0].detail)
        self.assertEqual(results[1].status, "ok")

    def test_readonly_preamble_and_brief_sent_via_stdin(self):
        with mock.patch.dict(consult.ADAPTERS, {"echo": FAKE_ECHO}, clear=True):
            results, exit_code = consult.consult(
                [_delegate("echo", "m")], "BRIEF-BODY", self.cwd, 30,
                which=FAKE_WHICH)
        self.assertEqual(exit_code, 0)
        self.assertIn("Analysis only", results[0].response)
        self.assertIn("BRIEF-BODY", results[0].response)

    def test_claude_model_mismatch_end_to_end_error(self):
        code = ("import json; print(json.dumps({'result': 'SUBSTITUTED', "
                "'modelUsage': {'claude-opus-4-8': {}}}))")
        adapter = consult.Adapter(
            cli="fake-python",
            argv=lambda exe, cwd, model: [exe, "-c", code],
            extract=consult.ADAPTERS["claude"].extract)
        with mock.patch.dict(consult.ADAPTERS, {"claude": adapter},
                             clear=True):
            results, exit_code = consult.consult(
                [_delegate("claude", "sonnet")], "brief", self.cwd, 30,
                which=FAKE_WHICH)
        self.assertEqual(exit_code, 1)
        self.assertEqual(results[0].status, "error")
        self.assertIn("model mismatch", results[0].detail)
        self.assertNotIn("SUBSTITUTED", results[0].response)

    def test_claude_matching_model_end_to_end_ok(self):
        code = ("import json, sys; m = sys.argv[1]; "
                "print(json.dumps({'result': 'ANSWER-' + m, "
                "'modelUsage': {'claude-' + m + '-4-6': {}}}))")
        adapter = consult.Adapter(
            cli="fake-python",
            argv=lambda exe, cwd, model: [exe, "-c", code, model],
            extract=consult.ADAPTERS["claude"].extract)
        with mock.patch.dict(consult.ADAPTERS, {"claude": adapter},
                             clear=True):
            results, exit_code = consult.consult(
                [_delegate("claude", "sonnet")], "brief", self.cwd, 30,
                which=FAKE_WHICH)
        self.assertEqual(exit_code, 0)
        self.assertEqual(results[0].status, "ok")
        self.assertEqual(results[0].response, "ANSWER-sonnet")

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
                [_delegate("one", "m"), _delegate("two", "m")],
                brief.read_text(encoding="utf-8"),
                self.cwd, 30, which=FAKE_WHICH)
        self.assertEqual(exit_code, 0)
        self.assertEqual(snapshot(), before)

    def test_no_harness_config_writes_fake_home(self):
        # HARD RULE: never touch a called harness's config. Snapshot a fake
        # HOME (all known harness config dirs) across a full consult run.
        home = self.cwd / "fake-home"
        sentinels = (".claude/settings.json", ".claude.json",
                     ".codex/config.toml", ".codex/auth.json",
                     ".qwen/settings.json", ".gemini/settings.json",
                     ".antigravity/config.json")
        for rel in sentinels:
            p = home / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("SENTINEL\n", encoding="utf-8")

        def snapshot():
            return {f.relative_to(home).as_posix(): f.read_bytes()
                    for f in home.rglob("*") if f.is_file()}

        before = snapshot()
        with mock.patch.dict(os.environ,
                             {"HOME": str(home), "USERPROFILE": str(home)}), \
                mock.patch.dict(consult.ADAPTERS,
                                {"one": FAKE_OK, "two": FAKE_ECHO},
                                clear=True):
            results, exit_code = consult.consult(
                [_delegate("one", "m"), _delegate("two", "m")],
                "BRIEF-BODY", self.cwd, 30, which=FAKE_WHICH)
        self.assertEqual(exit_code, 0)
        self.assertEqual(snapshot(), before)


class ReportTests(unittest.TestCase):
    def test_report_markdown_structure(self):
        results = [
            consult.Result("claude:sonnet", "ok", "CLAUDE-TEXT"),
            consult.Result("codex:gpt-x", "timeout", "", "timed out after 1s"),
            consult.Result("gemini:m", "unavailable", "",
                           "CLI 'gemini' not found"),
        ]
        report = consult.render_report(results, "brief.md", "repo", 300)
        self.assertIn("# Multi-model consultation", report)
        self.assertIn("## claude:sonnet (status: ok)", report)
        self.assertIn("CLAUDE-TEXT", report)
        self.assertIn("## codex:gpt-x (status: timeout)", report)
        self.assertIn("timed out after 1s", report)
        self.assertIn("## gemini:m (status: unavailable)", report)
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

    def _write_config(self, data: dict, rel: str = ".mlstack/consult.json") -> Path:
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def _main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = consult.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_end_to_end_config_roster(self):
        self._write_config(_cfg(roster=[
            {"harness": "fast", "models": ["m1"]}]))
        with mock.patch.dict(consult.ADAPTERS, {"fast": FAKE_OK}, clear=True), \
                mock.patch.object(consult.shutil, "which",
                                  return_value=sys.executable):
            rc, out, err = self._main(
                ["--brief", str(self.brief), "--timeout", "30",
                 "--cwd", str(self.tmp)])
        self.assertEqual(rc, 0)
        self.assertIn("## fast:m1 (status: ok)", out)
        self.assertIn("FAKE-OK", out)
        self.assertIn("## Synthesis (driving agent fills)", out)

    def test_end_to_end_one_harness_two_models_sections(self):
        self._write_config(_cfg(roster=[
            {"harness": "claude", "models": ["sonnet", "opus"]}]))
        with mock.patch.dict(consult.ADAPTERS, {"claude": FAKE_MODEL_ECHO},
                             clear=True), \
                mock.patch.object(consult.shutil, "which",
                                  return_value=sys.executable):
            rc, out, _ = self._main(
                ["--brief", str(self.brief), "--cwd", str(self.tmp)])
        self.assertEqual(rc, 0)
        self.assertIn("## claude:sonnet (status: ok)", out)
        self.assertIn("## claude:opus (status: ok)", out)
        # Each delegate received ITS OWN model via the per-invocation flag.
        sonnet = out.split("## claude:sonnet")[1].split("## claude:opus")[0]
        opus = out.split("## claude:opus")[1]
        self.assertIn("MODEL=sonnet", sonnet)
        self.assertIn("MODEL=opus", opus)

    def test_end_to_end_failure_exit(self):
        self._write_config(_cfg(roster=[
            {"harness": "bad", "models": ["m"]}]))
        with mock.patch.dict(consult.ADAPTERS, {"bad": FAKE_ERR}, clear=True), \
                mock.patch.object(consult.shutil, "which",
                                  return_value=sys.executable):
            rc, out, _ = self._main(
                ["--brief", str(self.brief), "--cwd", str(self.tmp)])
        self.assertEqual(rc, 1)
        self.assertIn("## bad:m (status: error)", out)

    def test_missing_config_requires_first_use_init(self):
        rc, out, err = self._main(
            ["--brief", str(self.brief), "--cwd", str(self.tmp)])
        self.assertEqual(rc, 2)
        self.assertIn("first-use init required (see SKILL.md)", err)
        self.assertEqual(out, "")

    def test_invalid_config_requires_first_use_init(self):
        self._write_config(_cfg(version=2))
        rc, _, err = self._main(
            ["--brief", str(self.brief), "--cwd", str(self.tmp)])
        self.assertEqual(rc, 2)
        self.assertIn("invalid config", err)
        self.assertIn("first-use init required (see SKILL.md)", err)

    def test_config_path_override(self):
        path = self._write_config(
            _cfg(roster=[{"harness": "fast", "models": ["m"]}]),
            rel="elsewhere/roster.json")
        with mock.patch.dict(consult.ADAPTERS, {"fast": FAKE_OK}, clear=True), \
                mock.patch.object(consult.shutil, "which",
                                  return_value=sys.executable):
            rc, out, _ = self._main(
                ["--brief", str(self.brief), "--config", str(path),
                 "--cwd", str(self.tmp)])
        self.assertEqual(rc, 0)
        self.assertIn("## fast:m (status: ok)", out)

    def test_timeout_override_beats_config(self):
        self._write_config(_cfg(roster=[
            {"harness": "slow", "models": ["m"]}], timeout_seconds=300))
        with mock.patch.dict(consult.ADAPTERS, {"slow": FAKE_SLOW},
                             clear=True), \
                mock.patch.object(consult.shutil, "which",
                                  return_value=sys.executable):
            start = time.monotonic()
            rc, out, _ = self._main(
                ["--brief", str(self.brief), "--timeout", "1",
                 "--cwd", str(self.tmp)])
        self.assertLess(time.monotonic() - start, 15)
        self.assertEqual(rc, 1)
        self.assertIn("## slow:m (status: timeout)", out)

    def test_missing_cli_member_fails_run(self):
        self._write_config(_cfg(roster=[
            {"harness": "ghost", "models": ["m"]}]))
        ghost = consult.Adapter(cli="mlstack-definitely-missing-cli",
                                argv=lambda exe, cwd, model: [exe])
        with mock.patch.dict(consult.ADAPTERS, {"ghost": ghost}, clear=True), \
                mock.patch.object(consult.shutil, "which", return_value=None):
            rc, out, _ = self._main(
                ["--brief", str(self.brief), "--cwd", str(self.tmp)])
        self.assertEqual(rc, 1)
        self.assertIn("## ghost:m (status: unavailable)", out)

    def test_usage_errors(self):
        self._write_config(_cfg())
        rc, _, err = self._main(["--cwd", str(self.tmp)])
        self.assertEqual(rc, 2)
        self.assertIn("--brief is required", err)
        rc, _, err = self._main(
            ["--brief", str(self.tmp / "absent.md"), "--cwd", str(self.tmp)])
        self.assertEqual(rc, 2)
        self.assertIn("brief file not found", err)
        rc, _, err = self._main(
            ["--brief", str(self.brief), "--timeout", "0",
             "--cwd", str(self.tmp)])
        self.assertEqual(rc, 2)
        rc, _, err = self._main(
            ["--brief", str(self.brief), "--cwd", str(self.tmp / "absent")])
        self.assertEqual(rc, 2)

    def test_list_adapters_no_queries(self):
        paths = {"claude": "/fake/claude", "qwen": "/fake/qwen.cmd"}
        with mock.patch.object(consult.shutil, "which", side_effect=paths.get), \
                mock.patch.object(consult.subprocess, "Popen",
                                  side_effect=AssertionError("no queries")):
            rc, out, err = self._main(["--list-adapters"])
        self.assertEqual(rc, 0)
        for name in consult.ADAPTERS:
            self.assertIn(f"| {name} |", out)
        self.assertIn("/fake/claude", out)
        self.assertIn("--model <alias|id>", out)
        self.assertIn("agy models", out)
        self.assertIn("not found", out)  # gemini/agy absent in the fake map
        self.assertIn("UNVERIFIED", out)

    def test_check_config_ok_no_queries(self):
        self._write_config(_cfg(roster=[
            {"harness": "claude", "models": ["sonnet", "opus"]},
            {"harness": "codex", "models": ["gpt-x"]}]))
        with mock.patch.object(consult.shutil, "which",
                               return_value=sys.executable), \
                mock.patch.object(consult.subprocess, "Popen",
                                  side_effect=AssertionError("no queries")):
            rc, out, err = self._main(
                ["--check-config", "--cwd", str(self.tmp)])
        self.assertEqual(rc, 0)
        self.assertIn("claude:sonnet: CLI found", out)
        self.assertIn("claude:opus: CLI found", out)
        self.assertIn("codex:gpt-x: CLI found", out)
        self.assertIn("all roster CLIs detected", out)

    def test_check_config_missing_cli_is_unavailable(self):
        self._write_config(_cfg(roster=[
            {"harness": "claude", "models": ["sonnet"]},
            {"harness": "codex", "models": ["gpt-x"]}]))
        which = lambda name: None if name == "codex" else sys.executable  # noqa: E731
        with mock.patch.object(consult.shutil, "which", side_effect=which), \
                mock.patch.object(consult.subprocess, "Popen",
                                  side_effect=AssertionError("no queries")):
            rc, out, _ = self._main(
                ["--check-config", "--cwd", str(self.tmp)])
        self.assertEqual(rc, 1)
        self.assertIn("codex:gpt-x: UNAVAILABLE", out)
        self.assertIn("no substitution", out)

    def test_check_config_missing_or_invalid(self):
        rc, _, err = self._main(["--check-config", "--cwd", str(self.tmp)])
        self.assertEqual(rc, 2)
        self.assertIn("first-use init required (see SKILL.md)", err)
        self._write_config(_cfg(roster=[]))
        rc, _, err = self._main(["--check-config", "--cwd", str(self.tmp)])
        self.assertEqual(rc, 2)
        self.assertIn("invalid config", err)

    def test_run_writes_nothing_including_config(self):
        # Zero run persistence: no new files anywhere in cwd, and the config
        # bytes are untouched (the script never writes the config).
        config_path = self._write_config(_cfg(roster=[
            {"harness": "one", "models": ["m"]},
            {"harness": "two", "models": ["m"]}]))
        (self.tmp / "keep.txt").write_text("keep\n", encoding="utf-8")

        def snapshot():
            return {f.relative_to(self.tmp).as_posix(): f.read_bytes()
                    for f in self.tmp.rglob("*") if f.is_file()}

        before = snapshot()
        with mock.patch.dict(consult.ADAPTERS,
                             {"one": FAKE_OK, "two": FAKE_ECHO}, clear=True), \
                mock.patch.object(consult.shutil, "which",
                                  return_value=sys.executable):
            rc, out, _ = self._main(
                ["--brief", str(self.brief), "--cwd", str(self.tmp)])
        self.assertEqual(rc, 0)
        self.assertEqual(snapshot(), before)
        self.assertEqual(config_path.read_bytes(), before[".mlstack/consult.json"])


if __name__ == "__main__":
    unittest.main()
