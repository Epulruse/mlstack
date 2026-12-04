"""Idempotent, non-destructive project scaffolding behind ``mlstack init``.

Deploys the canonical templates (package data, resolved via
``importlib.resources`` so editable installs and uvx-from-git both work):

* store skeleton dirs (``experiments/ comparisons/ decisions/ datasets/
  src/ data/ runs/``; ``.gitkeep`` in the committed ones, ``runs/`` is
  gitignored),
* seed files (``AGENTS.md``, ``CLAUDE.md``, ``GLOSSARY.md``, ``PROJECT.md``),
* ``protocols/`` and ``scripts/`` documents,
* the governing methodology references under ``protocols/methodology/``
  (project-local copy of the ``experiment-methodology`` skill bundle —
  searchable and drivable offline; the plugin bundle is the distribution
  source),
* thin project skill copies under ``.agents/skills/`` and ``.claude/skills/``.

Merge rules (never rewrite unrelated user content):

* identical existing file -> skip; differing existing file -> preserve and
  report (overwrite only with ``force=True``);
* ``AGENTS.md``: absent -> write the seed wrapped in BEGIN/END mlstack
  markers; present without markers -> append the marked pointer block once;
  present with markers -> leave untouched;
* ``.gitignore``: append only the missing lines.

Git bootstrap (the workflow needs >=1 commit before the first execution):
on a non-git target, ``init`` warns and prints the exact bootstrap commands
(non-destructive default); with ``git_init=True`` it runs ``git init -b
main`` plus an initial commit of the existing tree honoring ``.gitignore``
(corpora/features/runs stay untracked; nothing is ever pushed). An existing
git repository is always kept untouched. When ignore lines are appended to
a repo whose index already holds matching ``data/`` files, ``init`` warns
(adding ignores does not unstage indexed files) but never unstages them.

Then optionally provisions ``.venv`` via uv (unless ``no_venv`` or uv is
missing) and runs ``scripts/validate.py`` in the target, reporting its exit
code. ``init`` itself succeeds (returns a report) even when the validator
finds blocking issues in pre-existing records — scaffolding and store health
are reported separately.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path

DEFAULT_REPO = "Epulruse/mlstack"

SKELETON_DIRS = ("experiments", "comparisons", "decisions", "datasets",
                 "src", "data", "runs")
# runs/ is wholly gitignored; the other skeleton dirs are committed.
GITKEEP_DIRS = tuple(d for d in SKELETON_DIRS if d != "runs")

BEGIN_MARKER = "<!-- BEGIN mlstack -->"
END_MARKER = "<!-- END mlstack -->"

GIT_BOOTSTRAP_COMMIT_MSG = "mlstack init: bootstrap experiment-tree store"
# Fallback commit identity, used only when git has no user.email configured
# (passed via -c for the one commit; never written to any git config).
GIT_FALLBACK_IDENTITY = ("mlstack init", "mlstack-init@localhost")

SKILL_RELPATH = Path("skills") / "experiment-tree-workflow" / "SKILL.md"
SKILL_HARNESS_DIRS = (".agents", ".claude")

# Fallback thin-skill body, used only when templates/seed/SKILL.project.md
# is absent from the package data.
FALLBACK_SKILL_MD = """\
---
name: experiment-tree-workflow
description: Experiment Tree Workflow entry point — read protocols/workflow.md and follow it; GLOSSARY.md is the vocabulary authority.
---

Read `protocols/workflow.md` and follow it. The protocol docs live in
`protocols/` (workflow, store, contract, viewer, packaging); the vocabulary
authority is `GLOSSARY.md`.
"""

# Fallback .gitignore lines (mirror of templates/seed/gitignore.template,
# which mirrors the repo's .gitignore). Used only when the template file is
# absent from the package data.
FALLBACK_GITIGNORE_LINES = (
    "runs/",
    "data/**/*.zip",
    "data/**/*.tar",
    "data/**/*.gz",
    "data/**/*.npz",
    "data/**/*.npy",
    "data/**/*.h5",
    "data/**/*.hdf5",
    "data/**/*.pt",
    "data/**/*.pth",
    "data/**/*.wav",
    "data/**/*.mp3",
    "data/**/*.flac",
    "data/**/*.ogg",
    "data/**/*.m4a",
    ".venv/",
    ".qwen/",
    ".qoder/settings.local.json",
    "__pycache__/",
    "*.pyc",
)


@dataclass
class InitReport:
    """What ``init`` did, for the CLI summary and for tests."""

    target: Path
    created: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    preserved: list[str] = field(default_factory=list)
    overwritten: list[str] = field(default_factory=list)
    gitignore_added: list[str] = field(default_factory=list)
    gitignore_indexed: list[str] = field(default_factory=list)
    git: str = ""
    git_warning: str = ""
    skill_origin: str = ""
    env: str = ""
    validator_code: int | None = None
    validator_output: str = ""


def templates_root():
    """Canonical templates as package data (Traversable; zip-safe reads)."""
    return files("mlstack").joinpath("templates")


def _child_env() -> dict[str, str]:
    # Force UTF-8 in Python children so captured output decodes cleanly on
    # Windows consoles with a non-UTF-8 locale.
    return {**os.environ, "PYTHONUTF8": "1"}


def _copy_bytes(data: bytes, dest: Path, label: str, force: bool,
                report: InitReport) -> None:
    """Idempotent, non-destructive file deployment."""
    if dest.exists():
        if dest.read_bytes() == data:
            report.skipped.append(label)
            return
        if not force:
            report.preserved.append(label)
            return
        dest.write_bytes(data)
        report.overwritten.append(label)
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    report.created.append(label)


def _agents_md(target: Path, seed, report: InitReport) -> None:
    seed_text = (seed / "AGENTS.md").read_text(encoding="utf-8")
    if BEGIN_MARKER in seed_text:
        # Seed already carries the marker block (build-owned roots use it
        # verbatim); never double-wrap.
        block = seed_text if seed_text.endswith("\n") else seed_text + "\n"
    else:
        block = (BEGIN_MARKER + "\n" + seed_text.rstrip("\n") + "\n"
                 + END_MARKER + "\n")
    path = target / "AGENTS.md"
    if not path.exists():
        path.write_text(block, encoding="utf-8")
        report.created.append("AGENTS.md")
        return
    text = path.read_text(encoding="utf-8")
    if BEGIN_MARKER in text:
        report.skipped.append("AGENTS.md (mlstack block present)")
        return
    base = text.rstrip("\n")
    path.write_text((base + "\n\n" if base else "") + block, encoding="utf-8")
    report.created.append("AGENTS.md (mlstack block inserted)")


def _gitignore_lines(seed) -> tuple[str, ...]:
    template = seed / "gitignore.template"
    if template.is_file():
        lines = tuple(line.strip()
                      for line in template.read_text(encoding="utf-8").splitlines()
                      if line.strip() and not line.strip().startswith("#"))
        if lines:
            return lines
    return FALLBACK_GITIGNORE_LINES


def _gitignore(target: Path, seed, report: InitReport) -> None:
    path = target / ".gitignore"
    if path.exists():
        text = path.read_text(encoding="utf-8")
        present = {line.strip() for line in text.splitlines()}
    else:
        text = ""
        present = set()
    missing = [line for line in _gitignore_lines(seed) if line not in present]
    if not missing:
        report.skipped.append(".gitignore (all lines present)")
        return
    prefix = ""
    if text:
        prefix = ("" if text.endswith("\n") else "\n") + "\n"
    path.write_text(text + prefix + "\n".join(missing) + "\n", encoding="utf-8")
    report.gitignore_added = missing
    if not text:
        report.created.append(".gitignore")


def _git(target: Path, args: list[str], *, input_bytes: bytes | None = None):
    """Run git in the target; never raises on a missing git binary."""
    try:
        return subprocess.run(
            ["git", *args], cwd=target, input=input_bytes,
            capture_output=True, env=_child_env(),
            **({"text": True, "encoding": "utf-8", "errors": "replace"}
               if input_bytes is None else {}))
    except (OSError, subprocess.SubprocessError):
        return None


def _is_git_repo(target: Path) -> bool | None:
    """True/False for git-repo presence; None when git is unavailable."""
    proc = _git(target, ["rev-parse", "--is-inside-work-tree"])
    if proc is None:
        return None
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def _indexed_ignored_data(target: Path, report: InitReport) -> None:
    """Warn-only: indexed data/ files matching newly appended ignore lines.

    Adding ignores does not unstage already-indexed files; detection uses
    ``git ls-files data/`` + ``git check-ignore --no-index`` (pattern match
    regardless of index state). Never unstages anything.
    """
    if not any(line.startswith("data/") for line in report.gitignore_added):
        return
    proc = _git(target, ["ls-files", "-z", "--", "data/"], input_bytes=b"")
    if proc is None or proc.returncode != 0 or not proc.stdout:
        return
    paths = [p for p in proc.stdout.split(b"\0") if p]
    if not paths:
        return
    proc = _git(target, ["check-ignore", "--no-index", "--stdin", "-z"],
                input_bytes=b"\0".join(paths) + b"\0")
    if proc is None or proc.returncode not in (0, 1):
        return
    matched = sorted(p.decode("utf-8", "replace")
                     for p in proc.stdout.split(b"\0") if p)
    if matched:
        report.gitignore_indexed = matched


def _git_bootstrap(target: Path, git_init: bool, report: InitReport) -> None:
    """Non-git detection + opt-in bootstrap; existing repos kept untouched."""
    state = _is_git_repo(target)
    if state is None:
        report.git = "git not available on PATH; git checks skipped"
        return
    if state:
        report.git = "kept existing git repository (no init, no commit)"
        _indexed_ignored_data(target, report)
        return
    if not git_init:
        report.git = "not a git repository (nothing initialized)"
        report.git_warning = (
            "target is not a git repository; the workflow needs at least one "
            "commit before the first execution (a Code Snapshot anchors HEAD). "
            "Either re-run with the opt-in bootstrap:\n"
            "    mlstack init --git-init\n"
            "  (git init -b main + initial commit of the existing tree "
            "honoring .gitignore; never pushes), or run manually:\n"
            "    git init -b main\n"
            "    git add -A\n"
            f'    git commit -m "{GIT_BOOTSTRAP_COMMIT_MSG}"')
        return
    proc = _git(target, ["init", "-b", "main"])
    if proc is None:
        report.git = "git not available on PATH; --git-init skipped"
        return
    if proc.returncode != 0:
        # Older git without `init -b`: plain init, then point HEAD at main.
        proc = _git(target, ["init"])
        if proc is None or proc.returncode != 0:
            detail = proc.stderr.strip() if proc is not None else "git unavailable"
            report.git = f"git init failed: {detail}"
            return
        _git(target, ["symbolic-ref", "HEAD", "refs/heads/main"])
    proc = _git(target, ["add", "-A"])
    if proc is None or proc.returncode != 0:
        detail = proc.stderr.strip() if proc is not None else "git unavailable"
        report.git = f"git repo initialized, but git add -A failed: {detail}"
        return
    commit = ["commit", "-m", GIT_BOOTSTRAP_COMMIT_MSG]
    identity = _git(target, ["config", "user.email"])
    if identity is None or identity.returncode != 0 or not identity.stdout.strip():
        name, email = GIT_FALLBACK_IDENTITY
        commit = ["-c", f"user.name={name}", "-c", f"user.email={email}", *commit]
    proc = _git(target, commit)
    if proc is None or proc.returncode != 0:
        detail = proc.stderr.strip() if proc is not None else "git unavailable"
        report.git = f"git repo initialized, but initial commit failed: {detail}"
        return
    sha = _git(target, ["rev-parse", "--short", "HEAD"])
    sha_text = sha.stdout.strip() if sha is not None and sha.returncode == 0 else "?"
    report.git = (f"initialized git repo (branch main) + initial commit {sha_text} "
                  "of the existing tree, honoring .gitignore "
                  "(corpora/features/runs untracked; nothing pushed)")


def _env(target: Path, no_venv: bool, report: InitReport, *, with_viewer: bool) -> Path | None:
    """Provision .venv via uv; return its python iff created this run."""
    if no_venv:
        report.env = "skipped (--no-venv)"
        return None
    uv = shutil.which("uv")
    if not uv:
        report.env = "skipped (uv not found on PATH; create .venv manually)"
        return None
    venv = target / ".venv"
    if venv.exists():
        report.env = "kept existing .venv (not modified)"
        return None
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    proc = subprocess.run([uv, "venv", ".venv"], cwd=target,
                          capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=_child_env())
    if proc.returncode != 0:
        report.env = (f"uv venv failed (exit {proc.returncode}): "
                      f"{proc.stderr.strip()}")
        return None
    dependencies = ["pyyaml>=6.0.4"]
    if with_viewer:
        dependencies.append("textual==8.2.8")
    proc = subprocess.run(
        [uv, "pip", "install", "--python", str(python), *dependencies],
        cwd=target, capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=_child_env())
    if proc.returncode != 0:
        report.env = (f"uv pip install failed (exit {proc.returncode}): "
                      f"{proc.stderr.strip()}")
        return None
    report.env = "created .venv via uv; installed " + ", ".join(dependencies)
    return python


def _validate(target: Path, venv_python: Path | None,
              report: InitReport) -> None:
    script = target / "scripts" / "validate.py"
    if not script.is_file():
        report.validator_output = "scripts/validate.py missing; validator skipped"
        return
    python = str(venv_python) if venv_python is not None else sys.executable
    proc = subprocess.run([python, str(script)], cwd=target,
                          capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=_child_env())
    report.validator_code = proc.returncode
    report.validator_output = (proc.stdout + proc.stderr).strip()


def init(target: Path | str, *, force: bool = False,
         no_venv: bool = False, git_init: bool = False, with_viewer: bool = False) -> InitReport:
    """Scaffold (or re-scaffold) an experiment-tree project at ``target``."""
    target = Path(target).resolve()
    target.mkdir(parents=True, exist_ok=True)
    report = InitReport(target=target)
    tpl = templates_root()
    seed = tpl / "seed"

    # Store skeleton.
    for dirname in SKELETON_DIRS:
        path = target / dirname
        if not path.exists():
            path.mkdir(parents=True)
            report.created.append(dirname + "/")
    for dirname in GITKEEP_DIRS:
        _copy_bytes(b"", target / dirname / ".gitkeep",
                    f"{dirname}/.gitkeep", force, report)
    _copy_bytes((seed / "experiment.gitattributes").read_bytes(),
                target / "experiments" / ".gitattributes", "experiments/.gitattributes", False, report)

    # Seed files (AGENTS.md gets marker-block merge semantics). PROJECT.md holds
    # user-recorded project facts once filled: it is ALWAYS preserved when
    # differing, even under --force (force applies to scaffold-owned files only),
    # so a re-sync can never clobber measured facts. CLAUDE.md/GLOSSARY.md are
    # scaffold-owned and honor force.
    for name in ("CLAUDE.md", "GLOSSARY.md"):
        _copy_bytes((seed / name).read_bytes(), target / name, name,
                    force, report)
    _copy_bytes((seed / "PROJECT.md").read_bytes(), target / "PROJECT.md",
                "PROJECT.md", False, report)
    _agents_md(target, seed, report)

    # Protocol docs and scripts.
    for subdir in ("protocols", "scripts"):
        for entry in sorted((tpl / subdir).iterdir(), key=lambda e: e.name):
            if not entry.is_file() or entry.name.startswith("."):
                continue
            _copy_bytes(entry.read_bytes(), target / subdir / entry.name,
                        f"{subdir}/{entry.name}", force, report)

    # Methodology references: project-local copy of the governing
    # experiment-methodology bundle (same canonical templates as the plugin
    # bundle, which stays the distribution source). Plain project files under
    # protocols/methodology/ — searchable and drivable offline.
    methodology_src = tpl / "skills" / "experiment-methodology"
    for entry in sorted(methodology_src.iterdir(), key=lambda e: e.name):
        if not entry.is_file() or entry.name.startswith("."):
            continue
        _copy_bytes(entry.read_bytes(),
                    target / "protocols" / "methodology" / entry.name,
                    f"protocols/methodology/{entry.name}", force, report)

    # Thin project skill copies (harness-native project skills).
    skill_src = seed / "SKILL.project.md"
    if skill_src.is_file():
        skill_body = skill_src.read_bytes()
        report.skill_origin = "templates/seed/SKILL.project.md"
    else:
        skill_body = FALLBACK_SKILL_MD.encode("utf-8")
        report.skill_origin = ("built-in fallback "
                               "(templates/seed/SKILL.project.md absent)")
    for harness_dir in SKILL_HARNESS_DIRS:
        dest = target / harness_dir / SKILL_RELPATH
        _copy_bytes(skill_body, dest, dest.relative_to(target).as_posix(),
                    force, report)

    _gitignore(target, seed, report)
    # Git bootstrap after .gitignore so the initial commit honors ignores,
    # and before .venv provisioning so the venv never enters the index.
    _git_bootstrap(target, git_init, report)
    venv_python = _env(target, no_venv, report, with_viewer=with_viewer)
    _validate(target, venv_python, report)
    return report
