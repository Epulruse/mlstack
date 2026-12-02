#!/usr/bin/env python3
"""Parallel read-only multi-model consultation via detected model CLIs.

Fallback transport for the ``multi-model-consult`` skill, for harnesses without
native cross-model subagents. Stdlib only; no API keys — auth rides on each
CLI's existing sign-in. Writes NOTHING: reads the brief file, prints a markdown
report to stdout, exits. The driving agent (not this script) synthesizes.

Usage:

    python consult.py --brief FILE [--models auto|claude,codex,gemini,qwen]
                      [--timeout SECONDS] [--cwd DIR]

  --brief FILE        Full consultation brief (UTF-8 text). May reference
                      repo-relative paths the delegates can read.
  --models            'auto' = every detected CLI (default), or a comma list
                      of adapter names. A requested member whose CLI is missing
                      is reported as 'unavailable' and fails the run — never
                      silently substituted.
  --timeout SECONDS   Per-model wall-clock budget (default 300). On expiry the
                      process tree is killed. Timeout is NOT approval.
  --cwd DIR           Working directory for the delegates (default: cwd).

Report: one '## <adapter> (status: ok|timeout|error|unavailable)' section per
requested member (response text + failure detail), then a
'## Synthesis (driving agent fills)' placeholder.

Exit codes: 0 = every requested member answered; 1 = any member
failed/timed out/was unavailable (or none detected in auto mode); 2 = usage
error.

Read-only enforcement is defense in depth: adapter flags restrict each CLI
(claude: read-only toolset; codex: read-only sandbox; gemini/qwen: plan
approval mode), and every brief is prefixed with an analysis-only instruction.

Flag provenance (verified via --help + live probe on Windows, 2026-12-02):
  claude  -p reads the prompt from stdin; --tools restricts the built-in tool
          set; --strict-mcp-config with no --mcp-config disables MCP tools;
          --no-session-persistence keeps sessions off disk.
  codex   exec reads stdin ('-' prompt); --sandbox read-only; --ephemeral
          keeps session files off disk; --json emits JSONL events — the final
          answer is the last item.completed/agent_message text.
  qwen    headless stdin-only verified; --approval-mode plan = "Analyze only,
          do not modify files or execute commands"; --no-chat-recording keeps
          chat history off disk. (-p is deprecated in current qwen.)
  gemini  NOT present on the build machine — flags mirror the gemini-cli
          family that qwen forks (-p print mode, plan approval mode);
          unverified. If they drift, the CLI errors and this script reports
          the failure loudly (never a silent substitution).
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

READ_ONLY_PREAMBLE = (
    "You are a read-only consultation delegate. Analysis only: do not edit, "
    "create, or delete files, and do not run state-changing commands. Read "
    "the repo-relative paths referenced below as needed. Answer the brief "
    "directly in markdown: findings, confidence, and what evidence would "
    "change your mind.\n\n---\n\n"
)


# --- Adapter command construction ------------------------------------------
# No model IDs anywhere: each CLI resolves its own configured default model
# (latest flagship) at call time. Roster overrides name adapters, not models.

def _claude_argv(exe: str, cwd: str) -> list[str]:
    # Read-only: only Read/Glob/Grep exist; no MCP tools; no session files.
    return [exe, "-p", "--output-format", "text",
            "--tools", "Read,Glob,Grep",
            "--strict-mcp-config", "--no-session-persistence"]


def _codex_argv(exe: str, cwd: str) -> list[str]:
    # Read-only sandbox; no session files; JSONL events for clean extraction.
    return [exe, "exec", "--json", "--sandbox", "read-only",
            "--skip-git-repo-check", "--ephemeral", "--color", "never",
            "-C", cwd, "-"]


def _gemini_argv(exe: str, cwd: str) -> list[str]:
    # Unverified on the build machine (CLI absent); gemini-cli family flags.
    # '-p ""' + piped stdin mirrors the verified qwen transport (prompt is
    # appended to stdin input). Plan approval mode = analyze only.
    return [exe, "-p", "", "--output-format", "text", "--approval-mode", "plan"]


def _qwen_argv(exe: str, cwd: str) -> list[str]:
    # Verified: headless stdin-only; plan mode blocks edits and commands.
    return [exe, "--approval-mode", "plan", "--output-format", "text",
            "--no-chat-recording"]


def _extract_codex(stdout: str, stderr: str) -> str | None:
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


def _extract_stdout(stdout: str, stderr: str) -> str | None:
    text = stdout.strip()
    return text or None


@dataclasses.dataclass(frozen=True)
class Adapter:
    cli: str                                  # base name for shutil.which
    argv: object                              # (exe, cwd) -> list[str]
    extract: object = _extract_stdout         # (stdout, stderr) -> str | None


# Insertion order = auto-roster order.
ADAPTERS: dict[str, Adapter] = {
    "claude": Adapter("claude", _claude_argv),
    "codex": Adapter("codex", _codex_argv, _extract_codex),
    "gemini": Adapter("gemini", _gemini_argv),
    "qwen": Adapter("qwen", _qwen_argv),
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


def build_argv(name: str, exe: str, cwd: str | Path) -> list[str]:
    return ADAPTERS[name].argv(exe, str(cwd))


def extract_response(name: str, stdout: str, stderr: str) -> str | None:
    return ADAPTERS[name].extract(stdout, stderr)


# --- Subprocess execution ---------------------------------------------------

@dataclasses.dataclass
class Result:
    name: str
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


def run_model(name: str, exe: str, prompt: str, cwd: str | Path,
              timeout: float) -> Result:
    """Run one adapter to completion (or timeout). Never raises for CLI faults."""
    argv = build_argv(name, exe, cwd)
    kwargs: dict = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, cwd=str(cwd), text=True,
                        encoding="utf-8", errors="replace")
    if os.name != "nt":
        kwargs["start_new_session"] = True
    start = time.monotonic()
    try:
        proc = subprocess.Popen(argv, **kwargs)
    except OSError as exc:
        return Result(name, "error", "", f"cannot launch {exe!r}: {exc}",
                      None, time.monotonic() - start)
    try:
        out, err = proc.communicate(input=prompt, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            out, err = "", ""
        partial = extract_response(name, out, err) or ""
        return Result(
            name, "timeout", partial,
            f"timed out after {timeout:g}s; process tree killed. "
            "Timeout is not approval — treat this member as unanswered.",
            proc.returncode, time.monotonic() - start)
    elapsed = time.monotonic() - start
    response = extract_response(name, out, err)
    if proc.returncode != 0:
        return Result(name, "error", response or "",
                      f"exit code {proc.returncode}. stderr: {_tail(err)}",
                      proc.returncode, elapsed)
    if response is None:
        return Result(name, "error", "",
                      "exit code 0 but no final message captured. "
                      f"stderr: {_tail(err)}", proc.returncode, elapsed)
    return Result(name, "ok", response, "", proc.returncode, elapsed)


def consult(names: list[str], brief_text: str, cwd: str | Path,
            timeout: float, which=None) -> tuple[list[Result], int]:
    """Run the requested roster in parallel; return (results, exit_code).

    Results keep the requested order. A missing member is 'unavailable' and
    fails the run — it is never replaced by another model.
    """
    if which is None:
        which = shutil.which
    prompt = READ_ONLY_PREAMBLE + brief_text
    exes = {name: which(ADAPTERS[name].cli) for name in names}
    runnable = [name for name in names if exes[name]]
    ran: dict[str, Result] = {}
    if runnable:
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=len(runnable)) as pool:
            futures = {
                name: pool.submit(run_model, name, exes[name], prompt,
                                  cwd, timeout)
                for name in runnable
            }
            for name, future in futures.items():
                ran[name] = future.result()
    results: list[Result] = []
    for name in names:
        if name in ran:
            results.append(ran[name])
        else:
            results.append(Result(
                name, "unavailable", "",
                f"CLI {ADAPTERS[name].cli!r} not found on PATH. Requested "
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
        f"- Per-model timeout: {timeout:g}s",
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


# --- CLI ---------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(
        description="Parallel read-only multi-model consultation via detected "
                    "model CLIs. Prints a markdown report; synthesizes nothing.")
    parser.add_argument("--brief", required=True,
                        help="path to the consultation brief (UTF-8 text)")
    parser.add_argument("--models", default="auto",
                        help="'auto' (all detected CLIs) or comma list of "
                             f"adapter names: {', '.join(ADAPTERS)}")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                        help="per-model timeout in seconds (default 300)")
    parser.add_argument("--cwd", default=".",
                        help="working directory for delegates (default: cwd)")
    args = parser.parse_args(argv)

    if args.timeout <= 0:
        print("consult: --timeout must be positive", file=sys.stderr)
        return 2
    cwd = Path(args.cwd).resolve()
    if not cwd.is_dir():
        print(f"consult: --cwd is not a directory: {cwd}", file=sys.stderr)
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

    if args.models.strip().lower() == "auto":
        names = list(available_adapters())
        if not names:
            print("consult: no model CLIs detected (looked for: "
                  f"{', '.join(a.cli for a in ADAPTERS.values())}). "
                  "Blocker: no consultation route available.", file=sys.stderr)
            return 1
    else:
        names = []
        for token in args.models.split(","):
            name = token.strip()
            if not name:
                continue
            if name not in ADAPTERS:
                print(f"consult: unknown adapter {name!r} "
                      f"(known: {', '.join(ADAPTERS)})", file=sys.stderr)
                return 2
            if name not in names:
                names.append(name)
        if not names:
            print("consult: --models listed no adapters", file=sys.stderr)
            return 2

    results, exit_code = consult(names, brief_text, cwd, args.timeout)
    print(render_report(results, str(brief_path), cwd, args.timeout))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
