"""``mlstack`` command line.

Subcommands:
    mlstack init [TARGET] [--force] [--no-venv] [--git-init] [--repo OWNER/REPO]
        Idempotent, non-destructive project scaffolding (mlstack.scaffold).
        On a non-git target, warns with the bootstrap commands unless
        --git-init opts into git init -b main + an initial commit honoring
        .gitignore (never pushes).
    mlstack build [--check]
        Plugin artifact build, dispatched lazily to mlstack.build.run(argv).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mlstack import scaffold
from mlstack.scaffold import DEFAULT_REPO


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mlstack",
        description="Experiment Tree Workflow — scaffold research projects "
                    "and build the harness-native plugin.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser(
        "init", help="scaffold an experiment-tree project (idempotent)")
    p_init.add_argument("target", nargs="?", default=".",
                        help="target directory (default: current directory)")
    p_init.add_argument("--force", action="store_true",
                        help="overwrite existing files that differ from the "
                             "canonical templates (default: preserve them)")
    p_init.add_argument("--no-venv", action="store_true",
                        help="skip .venv creation via uv")
    p_init.add_argument("--git-init", action="store_true",
                        help="on a non-git target: git init -b main + initial "
                             "commit of the existing tree honoring .gitignore "
                             "(never pushes; existing repos are kept untouched)")
    p_init.add_argument("--repo", default=DEFAULT_REPO, metavar="OWNER/REPO",
                        help="plugin repository used in the printed install "
                             f"commands (default: {DEFAULT_REPO})")

    p_build = sub.add_parser("build", help="build plugin artifacts")
    p_build.add_argument("--check", action="store_true",
                         help="check only; do not write artifacts")
    return parser


def _print_list(label: str, items: list[str]) -> None:
    if not items:
        return
    print(f"  {label} ({len(items)}):")
    for item in items:
        print(f"    {item}")


def _print_install_commands(repo: str) -> None:
    url = f"https://github.com/{repo}"
    print()
    print("Install the mlstack plugin in your harness")
    print(f"(private repo {repo}: git credentials required, e.g. `gh auth login`):")
    print(f"  claude plugin marketplace add {repo}")
    print("  claude plugin install mlstack@mlstack")
    print(f"  codex plugin marketplace add {repo}   # then install via /plugins TUI")
    print(f"  qwen extensions install {repo}")
    print(f"  gemini extensions install {url}")
    print(f"  agy plugin install {url}")
    print(f"  grok plugin install {repo} --trust")
    print(f"  npx skills add {repo}   # broad fallback")
    print("One-liner init from git (no plugin install):")
    print(f"  uvx --from git+{url} mlstack init")


def _init(args: argparse.Namespace) -> int:
    report = scaffold.init(Path(args.target), force=args.force,
                           no_venv=args.no_venv, git_init=args.git_init)
    print(f"mlstack init: {report.target}")
    _print_list("created", report.created)
    _print_list("skipped (identical)", report.skipped)
    _print_list("preserved (differing; use --force to overwrite)",
                report.preserved)
    _print_list("overwritten (--force)", report.overwritten)
    if report.gitignore_added:
        print(f"  .gitignore: appended {len(report.gitignore_added)} line(s): "
              + ", ".join(report.gitignore_added))
    if report.gitignore_indexed:
        print(f"  WARNING: {len(report.gitignore_indexed)} already-indexed data "
              "file(s) match the ignore patterns; adding ignores does NOT "
              "unstage them (left tracked, nothing unstaged):")
        for path in report.gitignore_indexed:
            print(f"    {path}")
        print("  To rebuild the index honoring .gitignore (files stay on disk):")
        print("    git rm -r --cached .")
        print("    git add -A")
        print('    git commit -m "rebuild index honoring .gitignore"')
    if report.git:
        print(f"  git: {report.git}")
    if report.git_warning:
        print("  WARNING:")
        for line in report.git_warning.splitlines():
            print(f"    {line}")
    print(f"  project skills: {report.skill_origin}")
    print(f"  env: {report.env}")
    if report.validator_code is None:
        print(f"  validator: not run — {report.validator_output}")
    else:
        print(f"  validator: exit {report.validator_code}")
        for line in report.validator_output.splitlines():
            print(f"    {line}")
    _print_install_commands(args.repo)
    print()
    print("Next steps:")
    print("  1. Read protocols/workflow.md and follow it.")
    print("  2. Launch the viewer from the project root: python scripts/viewer.py")
    print(r"     (Windows repo venv: .venv\Scripts\python.exe scripts\viewer.py)")
    return 0


def _build(args: argparse.Namespace) -> int:
    try:
        from mlstack import build  # lazy: keep init import-light
    except ImportError as exc:
        print(f"mlstack build: build module unavailable ({exc})",
              file=sys.stderr)
        return 1
    return build.run(["--check"] if args.check else [])


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "init":
        return _init(args)
    if args.command == "build":
        return _build(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())