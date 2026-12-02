#!/usr/bin/env python3
"""Parallel read-only multi-model consultation via detected model CLIs.

CLI transport for the ``multi-model-consult`` skill. Stdlib only; no API keys —
auth rides on each CLI's existing sign-in. Writes NOTHING: reads the roster
config and the brief file, prints a markdown report to stdout, exits. The
driving agent (not this script) synthesizes, and the driving agent (not this
script) authors the config.

HARD RULE: this script NEVER modifies a called harness's own configuration
(~/.claude settings, ~/.codex/config.toml, ~/.qwen/settings.json, ...). Model
selection is per-invocation flags only (--model / -m), never a config edit,
never a persisted picker choice.

Roster config (project-local, committed, no secrets): .mlstack/consult.json

    {"version": 1,
     "roster": [{"harness": "claude", "models": ["sonnet", "opus"]},
                {"harness": "codex", "models": ["<full-model-id>"]}],
     "timeout_seconds": 300}

Legal: ONE harness with MULTIPLE models and/or multiple harnesses. One delegate
per (harness, model) pair, run in parallel. Model IDs are user-chosen and
persisted in the config — never hardcoded here. Missing/invalid config -> exit 2
with 'first-use init required (see SKILL.md)'; the skill body drives the
conversational first-use init.

Usage:

    python consult.py --brief FILE [--config PATH] [--timeout SECONDS]
                      [--cwd DIR]
    python consult.py --list-adapters     # detected CLIs + model-flag table
    python consult.py --check-config [--config PATH] [--cwd DIR]

  --brief FILE        Full consultation brief (UTF-8 text). Required for a
                      consult run; may reference repo-relative paths.
  --config PATH       Roster config override (default: <cwd>/.mlstack/consult.json).
  --timeout SECONDS   Per-delegate wall-clock budget; overrides the config's
                      timeout_seconds (default 300). On expiry the process tree
                      is killed. Timeout is NOT approval.
  --cwd DIR           Working directory for the delegates (default: cwd).
  --list-adapters     Print detected CLIs + per-invocation model-flag support
                      table. Detection only — no queries, no config needed.
  --check-config      Validate config schema + roster CLI availability and
                      report. No queries. Exit 0 = valid + all CLIs detected;
                      1 = valid but a roster CLI is missing; 2 = missing/invalid
                      config.

Report: one '## <harness>:<model> (status: ok|timeout|error|unavailable)'
section per delegate (response text + failure detail), then a
'## Synthesis (driving agent fills)' placeholder.

Exit codes: 0 = every delegate answered; 1 = any delegate failed/timed out/was
unavailable; 2 = usage error or missing/invalid config (first-use init).

Read-only enforcement is defense in depth: adapter flags restrict each CLI
(claude: read-only toolset; codex: read-only sandbox; gemini/qwen: plan
approval mode), and every brief is prefixed with an analysis-only instruction.

Flag provenance (verified via --help + live probe on Windows, 2026-12-02;
see .scratch/plugin-packaging-research/harness-model-selection.md):
  claude  -p reads the prompt from stdin; --tools restricts the built-in tool
          set; --strict-mcp-config with no --mcp-config disables MCP tools;
          --no-session-persistence keeps sessions off disk. --model <alias|id>
          is per-invocation. --output-format json + a modelUsage/model
          assertion: unknown or allowlist-blocked models can be SILENTLY
          substituted (warnings are suppressed in json output), so a response
          whose used model does not match the request fails loud.
  codex   exec reads stdin ('-' prompt); --sandbox read-only; --ephemeral
          keeps session files off disk; --json emits JSONL events — the final
          answer is the last item.completed/agent_message text. -m <full-id>
          is per-invocation (no alias system; no non-interactive list command).
  qwen    headless stdin-only verified; --approval-mode plan = "Analyze only,
          do not modify files or execute commands"; --no-chat-recording keeps
          chat history off disk. -m/--model verified via --help (0.29.1);
          per-session override, persists nothing. (-p is deprecated.)
  gemini  NOT present on the build machine — flags mirror the gemini-cli
          family (-p print mode, plan approval mode, -m model); UNVERIFIED.
          If they drift, the CLI errors and this script reports the failure
          loudly (never a silent substitution).
  agy     Antigravity CLI (Gemini CLI successor): 'agy -p --model <slug>',
          prompt via stdin; 'agy models' lists slugs. Docs-verified
          (antigravity.google/docs/cli/headless); UNVERIFIED locally (CLI
          absent). No verified read-only flag — the analysis-only preamble is
          the guard; fail loud on drift.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_TIMEOUT = 300.0
CONFIG_VERSION = 1
INIT_HINT = "first-use init required (see SKILL.md)"

READ_ONLY_PREAMBLE = (
    "You are a read-only consultation delegate. Analysis only: do not edit, "
    "create, or delete files, and do not run state-changing commands. Read "
    "the repo-relative paths referenced below as needed. Answer the brief "
    "directly in markdown: findings, confidence, and what evidence would "
    "change your mind.\n\n---\n\n"
)


class VerificationError(Exception):
    """A response cannot be accepted as the requested model's answer."""


class ConfigError(ValueError):
    """Missing or invalid roster config -> exit 2, first-use init."""


# --- Adapter command construction ------------------------------------------
# Model IDs come ONLY from the persisted roster config (user-chosen), passed
# per invocation. Nothing here hardcodes a model or edits a harness config.

def _claude_argv(exe: str, cwd: str, model: str) -> list[str]:
    # Read-only: only Read/Glob/Grep exist; no MCP tools; no session files.
    # json output + modelUsage assertion (see _extract_claude): exit codes
    # alone cannot detect silent model substitution.
    return [exe, "-p", "--output-format", "json",
            "--tools", "Read,Glob,Grep",
            "--strict-mcp-config", "--no-session-persistence",
            "--model", model]


def _codex_argv(exe: str, cwd: str, model: str) -> list[str]:
    # Read-only sandbox; no session files; JSONL events for clean extraction.
    return [exe, "exec", "--json", "--sandbox", "read-only",
            "--skip-git-repo-check", "--ephemeral", "--color", "never",
            "-C", cwd, "-m", model, "-"]


def _gemini_argv(exe: str, cwd: str, model: str) -> list[str]:
    # Unverified on the build machine (CLI absent); gemini-cli family flags.
    # '-p ""' + piped stdin mirrors the verified qwen transport (prompt is
    # appended to stdin input). Plan approval mode = analyze only.
    return [exe, "-p", "", "--output-format", "text", "--approval-mode", "plan",
            "-m", model]


def _qwen_argv(exe: str, cwd: str, model: str) -> list[str]:
    # Verified: headless stdin-only; plan mode blocks edits and commands.
    return [exe, "--approval-mode", "plan", "--output-format", "text",
            "--no-chat-recording", "-m", model]


def _agy_argv(exe: str, cwd: str, model: str) -> list[str]:
    # Docs-verified, locally unverified (CLI absent). Print mode; prompt via
    # stdin. No verified read-only flag — the preamble is the guard.
    return [exe, "-p", "--model", model]


def _extract_codex(stdout: str, stderr: str, model: str) -> str | None:
    """Last agent_message from codex exec --json JSONL (stdout)."""
    last: str | None = None
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "item.completed":
            item = event.get("item") or {}
            if isinstance(item, dict) and item.get("type") == "agent_message":
                text = item.get("text")
                if isinstance(text, str) and text.strip():
                    last = text
        elif event.get("type") == "agent_message":
            # Older codex event shape.
            text = event.get("message")
            if isinstance(text, str) and text.strip():
                last = text
    return last.strip() if last else None


def _extract_stdout(stdout: str, stderr: str, model: str) -> str | None:
    text = stdout.strip()
    return text or None


def _model_matches(requested: str, actual: str) -> bool:
    """Exact ID match, or documented family-alias resolution.

    claude aliases resolve to full IDs (sonnet -> claude-sonnet-<version>);
    the version may drift with CLI/provider, which is documented behavior.
    A DIFFERENT family (sonnet requested, opus used) never matches.
    """
    req, act = requested.lower(), actual.lower()
    return req == act or req in act


def _extract_claude(stdout: str, stderr: str, model: str) -> str | None:
    """Parse claude --output-format json; assert the requested model was used.

    Fail loud (VerificationError) on: an error result, a response with no
    model information, or a modelUsage/model mismatch (silent substitution).
    """
    text = stdout.strip()
    if not text:
        return None
    try:
        payload = json.loads(text)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    result = payload.get("result")
    if payload.get("is_error"):
        msg = result if isinstance(result, str) and result.strip() else text
        raise VerificationError(f"claude reported an error: {_tail(msg)}")
    used: list[str] = []
    usage = payload.get("modelUsage")
    if isinstance(usage, dict):
        used.extend(k for k in usage if isinstance(k, str) and k)
    top = payload.get("model")
    if isinstance(top, str) and top:
        used.append(top)
    if not used:
        raise VerificationError(
            f"cannot verify model for requested {model!r}: response carries "
            "no modelUsage/model field — failing loud, no substitution.")
    if not any(_model_matches(model, u) for u in used):
        raise VerificationError(
            f"model mismatch: requested {model!r}, response used "
            f"{', '.join(sorted(set(used)))} — possible silent substitution; "
            "failing loud.")
    if isinstance(result, str) and result.strip():
        return result.strip()
    return None


@dataclasses.dataclass(frozen=True)
class Adapter:
    cli: str                                  # base name for shutil.which
    argv: object                              # (exe, cwd, model) -> list[str]
    extract: object = _extract_stdout         # (stdout, stderr, model) -> str|None
    model_flag: str = "-m <id>"               # per-invocation flag (display)
    id_style: str = "full IDs"
    verification: str = "live-verified (Windows, 2026-12-02)"
    list_models: str = "no non-interactive list command"


# Insertion order = display order.
ADAPTERS: dict[str, Adapter] = {
    "claude": Adapter(
        "claude", _claude_argv, _extract_claude,
        "--model <alias|id>", "aliases (sonnet/opus/...) or full IDs",
        "live-verified flags; modelUsage assertion per docs",
        "/model picker (interactive only)"),
    "codex": Adapter(
        "codex", _codex_argv, _extract_codex,
        "-m <full-id>", "full IDs only (no aliases)",
        "live-verified", "/model picker (interactive only)"),
    "gemini": Adapter(
        "gemini", _gemini_argv, _extract_stdout,
        "-m <name>", "model names",
        "UNVERIFIED (CLI absent on build machine)",
        "/model dialog (interactive only)"),
    "qwen": Adapter(
        "qwen", _qwen_argv, _extract_stdout,
        "-m <id>", "IDs meaningful for the active provider/auth",
        "live-verified (-m via --help, 0.29.1)",
        "/model picker (interactive only)"),
    "agy": Adapter(
        "agy", _agy_argv, _extract_stdout,
        "--model <slug>", "model slugs",
        "docs-verified; UNVERIFIED locally (CLI absent)",
        "agy models (non-interactive)"),
}


def available_adapters(which=None) -> dict[str, str]:
    """Detected adapters: name -> resolved executable path.

    shutil.which resolves PATHEXT on Windows, so npm '.cmd' shims are found
    and can be launched with shell=False. Resolved at call time (late binding)
    so tests can monkeypatch shutil.which.
    """
    if which is None:
        which = shutil.which
    found: dict[str, str] = {}
    for name, adapter in ADAPTERS.items():
        exe = which(adapter.cli)
        if exe:
            found[name] = exe
    return found


def build_argv(name: str, exe: str, cwd: str | Path, model: str) -> list[str]:
    return ADAPTERS[name].argv(exe, str(cwd), model)


def extract_response(name: str, stdout: str, stderr: str, model: str) -> str | None:
    return ADAPTERS[name].extract(stdout, stderr, model)


# --- Roster config -----------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Delegate:
    harness: str
    model: str

    @property
    def name(self) -> str:
        return f"{self.harness}:{self.model}"


@dataclasses.dataclass(frozen=True)
class Config:
    delegates: tuple[Delegate, ...]
    timeout_seconds: int


def validate_config(data: object, path: Path | str = "<config>") -> Config:
    """Validate the roster schema; raise ConfigError with a clear reason."""
    def fail(msg: str):
        raise ConfigError(f"invalid config {path}: {msg} — {INIT_HINT}")

    if not isinstance(data, dict):
        fail("top level must be a JSON object")
    version = data.get("version")
    if type(version) is not int or version != CONFIG_VERSION:
        fail(f"version must be the integer {CONFIG_VERSION} (got {version!r})")
    roster = data.get("roster")
    if not isinstance(roster, list) or not roster:
        fail("roster must be a non-empty list")
    delegates: list[Delegate] = []
    for i, entry in enumerate(roster):
        if not isinstance(entry, dict):
            fail(f"roster[{i}] must be an object")
        harness = entry.get("harness")
        if not isinstance(harness, str) or harness not in ADAPTERS:
            fail(f"roster[{i}].harness {harness!r} is not a known adapter "
                 f"(known: {', '.join(ADAPTERS)})")
        models = entry.get("models")
        if not isinstance(models, list) or not models:
            fail(f"roster[{i}].models must be a non-empty list")
        seen: set[str] = set()
        for j, model in enumerate(models):
            if not isinstance(model, str) or not model.strip():
                fail(f"roster[{i}].models[{j}] must be a non-empty string")
            if model in seen:
                fail(f"roster[{i}].models contains duplicate model {model!r}")
            seen.add(model)
            delegates.append(Delegate(harness, model))
    if not delegates:
        fail("roster expands to zero delegates")
    timeout = data.get("timeout_seconds")
    if type(timeout) is not int or timeout <= 0:
        fail(f"timeout_seconds must be a positive integer (got {timeout!r})")
    return Config(tuple(delegates), timeout)


def load_config(path: Path) -> Config:
    if not path.is_file():
        raise ConfigError(f"config not found: {path} — {INIT_HINT}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ConfigError(f"cannot read config {path}: {exc} — {INIT_HINT}") from exc
    return validate_config(data, path)


# --- Subprocess execution ---------------------------------------------------

@dataclasses.dataclass
class Result:
    name: str                      # '<harness>:<model>'
    status: str                    # ok | timeout | error | unavailable
    response: str = ""
    detail: str = ""
    returncode: int | None = None
    elapsed: float = 0.0


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the process AND its children (CLI shims spawn node subprocesses)."""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (OSError, ProcessLookupError):
            proc.kill()


def _tail(text: str, limit: int = 2000) -> str:
    text = text.strip()
    return text if len(text) <= limit else "..." + text[-limit:]


def run_model(delegate: Delegate, exe: str, prompt: str, cwd: str | Path,
              timeout: float) -> Result:
    """Run one delegate to completion (or timeout). Never raises for CLI faults."""
    argv = build_argv(delegate.harness, exe, cwd, delegate.model)
    kwargs: dict = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, cwd=str(cwd), text=True,
                        encoding="utf-8", errors="replace")
    if os.name != "nt":
        kwargs["start_new_session"] = True
    start = time.monotonic()
    try:
        proc = subprocess.Popen(argv, **kwargs)
    except OSError as exc:
        return Result(delegate.name, "error", "",
                      f"cannot launch {exe!r}: {exc}",
                      None, time.monotonic() - start)
    try:
        out, err = proc.communicate(input=prompt, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            out, err = "", ""
        try:
            partial = extract_response(delegate.harness, out, err,
                                       delegate.model) or ""
        except VerificationError:
            partial = ""
        return Result(
            delegate.name, "timeout", partial,
            f"timed out after {timeout:g}s; process tree killed. "
            "Timeout is not approval — treat this member as unanswered.",
            proc.returncode, time.monotonic() - start)
    elapsed = time.monotonic() - start
    if proc.returncode != 0:
        detail = f"exit code {proc.returncode}. stderr: {_tail(err)}"
        if not err.strip() and out.strip():
            detail = f"exit code {proc.returncode}. stdout: {_tail(out)}"
        return Result(delegate.name, "error", "", detail,
                      proc.returncode, elapsed)
    try:
        response = extract_response(delegate.harness, out, err, delegate.model)
    except VerificationError as exc:
        return Result(delegate.name, "error", "", str(exc),
                      proc.returncode, elapsed)
    if response is None:
        return Result(delegate.name, "error", "",
                      "exit code 0 but no final message captured. "
                      f"stderr: {_tail(err)}", proc.returncode, elapsed)
    return Result(delegate.name, "ok", response, "", proc.returncode, elapsed)


def consult(delegates: list[Delegate], brief_text: str, cwd: str | Path,
            timeout: float, which=None) -> tuple[list[Result], int]:
    """Run the configured roster in parallel; return (results, exit_code).

    One delegate per (harness, model) pair. Results keep the config order. A
    missing member is 'unavailable' and fails the run — it is never replaced
    by another model.
    """
    if which is None:
        which = shutil.which
    prompt = READ_ONLY_PREAMBLE + brief_text
    harnesses = list(dict.fromkeys(d.harness for d in delegates))
    exes = {h: which(ADAPTERS[h].cli) for h in harnesses}
    runnable = [d for d in delegates if exes[d.harness]]
    ran: list[Result] = []
    if runnable:
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=len(runnable)) as pool:
            futures = [
                (d, pool.submit(run_model, d, exes[d.harness], prompt,
                                cwd, timeout))
                for d in runnable
            ]
            ran = [future.result() for _, future in futures]
    ran_iter = iter(ran)
    results: list[Result] = []
    for d in delegates:
        if exes[d.harness]:
            results.append(next(ran_iter))
        else:
            results.append(Result(
                d.name, "unavailable", "",
                f"CLI {ADAPTERS[d.harness].cli!r} not found on PATH. Requested "
                "member missing — failing loud; no substitution.", None, 0.0))
    exit_code = 0 if all(r.status == "ok" for r in results) else 1
    return results, exit_code


# --- Report ------------------------------------------------------------------

def render_report(results: list[Result], brief_path: str, cwd: str | Path,
                  timeout: float) -> str:
    lines = [
        "# Multi-model consultation",
        "",
        f"- Brief: `{brief_path}`",
        f"- Working directory: `{cwd}`",
        f"- Per-delegate timeout: {timeout:g}s",
        f"- Roster: {', '.join(r.name for r in results)}",
        "",
    ]
    for result in results:
        lines.append(f"## {result.name} (status: {result.status})")
        lines.append("")
        if result.detail:
            lines.extend([result.detail, ""])
        if result.response:
            lines.extend([result.response, ""])
        elif result.status != "ok":
            lines.extend(["(no response captured)", ""])
    lines.extend(["## Synthesis (driving agent fills)", ""])
    return "\n".join(lines)


def render_adapters(found: dict[str, str]) -> str:
    lines = [
        "# Consult adapters (detection only — no model queries)",
        "",
        "| harness | detected | model flag | model IDs | verification | list models |",
        "|---|---|---|---|---|---|",
    ]
    for name, adapter in ADAPTERS.items():
        detected = f"`{found[name]}`" if name in found else "**not found**"
        lines.append(
            f"| {name} | {detected} | `{adapter.model_flag}` | "
            f"{adapter.id_style} | {adapter.verification} | "
            f"{adapter.list_models} |")
    lines.extend(["", "Model selection is per-invocation only; this script "
                  "never edits a harness's own configuration.", ""])
    return "\n".join(lines)


def render_check(config: Config, config_path: Path,
                 exes: dict[str, str | None]) -> tuple[str, int]:
    lines = [
        "# Consult config check (no model queries)",
        "",
        f"- Config: `{config_path}`",
        f"- Delegates: {len(config.delegates)}; "
        f"timeout: {config.timeout_seconds}s",
        "",
    ]
    missing = 0
    for d in config.delegates:
        exe = exes[d.harness]
        if exe:
            lines.append(f"- {d.name}: CLI found (`{exe}`)")
        else:
            missing += 1
            lines.append(f"- {d.name}: UNAVAILABLE — CLI "
                         f"{ADAPTERS[d.harness].cli!r} not found on PATH")
    lines.extend(["", "Result: " + (
        "all roster CLIs detected" if not missing else
        f"{missing} member(s) unavailable — failing loud, no substitution"), ""])
    return "\n".join(lines), (1 if missing else 0)


# --- CLI ---------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(
        description="Parallel read-only multi-model consultation via detected "
                    "model CLIs. Prints a markdown report; synthesizes nothing; "
                    "writes nothing (the driving agent authors the config).")
    parser.add_argument("--brief",
                        help="path to the consultation brief (UTF-8 text); "
                             "required for a consult run")
    parser.add_argument("--config",
                        help="roster config path (default: "
                             "<cwd>/.mlstack/consult.json)")
    parser.add_argument("--timeout", type=float, default=None,
                        help="per-delegate timeout in seconds; overrides the "
                             "config's timeout_seconds (default 300)")
    parser.add_argument("--cwd", default=".",
                        help="working directory for delegates (default: cwd)")
    parser.add_argument("--list-adapters", action="store_true",
                        help="print detected CLIs + model-flag support table "
                             "(no queries, no config needed)")
    parser.add_argument("--check-config", action="store_true",
                        help="validate config schema + CLI availability and "
                             "report (no queries)")
    args = parser.parse_args(argv)

    if args.list_adapters:
        print(render_adapters(available_adapters()))
        return 0

    cwd = Path(args.cwd).resolve()
    if not cwd.is_dir():
        print(f"consult: --cwd is not a directory: {cwd}", file=sys.stderr)
        return 2
    config_path = (Path(args.config) if args.config
                   else cwd / ".mlstack" / "consult.json")

    if args.check_config:
        try:
            config = load_config(config_path)
        except ConfigError as exc:
            print(f"consult: {exc}", file=sys.stderr)
            return 2
        harnesses = list(dict.fromkeys(d.harness for d in config.delegates))
        exes = {h: shutil.which(ADAPTERS[h].cli) for h in harnesses}
        report, exit_code = render_check(config, config_path, exes)
        print(report)
        return exit_code

    if not args.brief:
        print("consult: --brief is required for a consult run", file=sys.stderr)
        return 2
    try:
        config = load_config(config_path)
    except ConfigError as exc:
        print(f"consult: {exc}", file=sys.stderr)
        return 2
    timeout = args.timeout if args.timeout is not None else float(
        config.timeout_seconds)
    if timeout <= 0:
        print("consult: --timeout must be positive", file=sys.stderr)
        return 2
    brief_path = Path(args.brief)
    if not brief_path.is_file():
        print(f"consult: brief file not found: {brief_path}", file=sys.stderr)
        return 2
    try:
        brief_text = brief_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        print(f"consult: cannot read brief: {exc}", file=sys.stderr)
        return 2

    results, exit_code = consult(list(config.delegates), brief_text, cwd, timeout)
    print(render_report(results, str(brief_path), cwd, timeout))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
