"""Idempotent, non-destructive project scaffolding behind ``mlstack init``.

Deploys the canonical templates (package data, resolved via
``importlib.resources`` so editable installs and uvx-from-git both work):

* store skeleton dirs (``experiments/ comparisons/ decisions/ datasets/
  src/ data/ runs/``; ``.gitkeep`` in the committed ones, ``runs/`` is
  gitignored),
* seed files (``AGENTS.md``, ``CLAUDE.md``, ``GLOSSARY.md``, ``PROJECT.md``),
* ``protocols/`` and ``scripts/`` documents,
* thin project skill copies under ``.agents/skills/`` and ``.claude/skills/``.

Merge rules (never rewrite unrelated user content):

* identical existing file -> skip; differing existing file -> preserve and
  report (overwrite only with ``force=True``);
* ``AGENTS.md``: absent -> write the seed wrapped in BEGIN/END mlstack
  markers; present without markers -> append the marked pointer block once;
  present with markers -> leave untouched;
* ``.gitignore``: append only the missing lines.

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


def _env(target: Path, no_venv: bool, report: InitReport) -> Path | None:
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
    proc = subprocess.run(
        [uv, "pip", "install", "--python", str(python),
         "pyyaml>=6.0.4", "textual==8.2.8"],
        cwd=target, capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=_child_env())
    if proc.returncode != 0:
        report.env = (f"uv pip install failed (exit {proc.returncode}): "
                      f"{proc.stderr.strip()}")
        return None
    report.env = "created .venv via uv; installed pyyaml>=6.0.4, textual==8.2.8"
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
         no_venv: bool = False) -> InitReport:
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

    # Seed files (AGENTS.md gets marker-block merge semantics). PROJECT.md is
    # the empty project-facts template: identical -> skip, differing -> preserve
    # (overwrite only with force), so user-recorded facts are never touched.
    for name in ("CLAUDE.md", "GLOSSARY.md", "PROJECT.md"):
        _copy_bytes((seed / name).read_bytes(), target / name, name,
                    force, report)
    _agents_md(target, seed, report)

    # Protocol docs and scripts.
    for subdir in ("protocols", "scripts"):
        for entry in sorted((tpl / subdir).iterdir(), key=lambda e: e.name):
            if not entry.is_file() or entry.name.startswith("."):
                continue
            _copy_bytes(entry.read_bytes(), target / subdir / entry.name,
                        f"{subdir}/{entry.name}", force, report)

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
    venv_python = _env(target, no_venv, report)
    _validate(target, venv_python, report)
    return report