"""Regenerate mlstack's commit-worthy build outputs from templates + version.

Usage (cwd = repo root, repo env active):

    mlstack build [--check]               # via the mlstack CLI
    python src/mlstack/build.py [--check] # direct

Outputs (generated — never hand-edit):

  (a) skills/experiment-tree-workflow/ — self-contained plugin skill bundle:
      SKILL.md + protocols/ + scripts/ copied verbatim from templates (Codex
      drops symlinks on install; the bundle references nothing outside itself).
  (b) skills/mlstack-init/SKILL.md, skills/multi-model-consult/, and
      skills/experiment-methodology/ — skill templates come in two forms: flat
      templates/skills/<name>.SKILL.md, or directory-form
      templates/skills/<name>/ (SKILL.md + supporting files such as scripts/,
      PRIORS.md, NULLS.md, PROTOCOL.md), copied verbatim as a self-contained
      bundle.
  (c) Root dogfood instance: protocols/ (including protocols/methodology/ — the
      project-local methodology references, same canonical templates as the
      skills/experiment-methodology/ bundle), scripts/ (validator and Viewer bundle),
      AGENTS.md, CLAUDE.md, GLOSSARY.md (from templates/seed), and the two thin
      project skill copies (.agents/skills/... and .claude/skills/..., from
      templates/seed/SKILL.project.md).
  (d) Manifests — plugin.json (Agent Plugins v1), .claude-plugin/plugin.json,
      .claude-plugin/marketplace.json, gemini-extension.json,
      .antigravity-plugin/plugin.json — with version synced from pyproject.toml
      [project].version (fallback '0.1.0' while pyproject.toml is absent).

``--check`` regenerates nothing: it compares expected outputs against disk and
exits 1 on any drift (missing, changed, or unexpected file in an owned tree).
Build mode writes only files whose bytes differ; it never deletes files.
"""
from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

VERSION_FALLBACK = "0.1.0"
PLUGIN_NAME = "mlstack"
OWNER = "Epulruse"
REPOSITORY = "https://github.com/Epulruse/mlstack"
DESCRIPTION = (
    "Experiment Tree ML research workflow: an experiment lineage DAG steered by "
    "the human at Branch Decision Points, with a thin execution contract, "
    "write-time validator, and read-only TUI viewer."
)
KEYWORDS = [
    "machine-learning",
    "experiments",
    "experiment-tree",
    "research-workflow",
    "agent-skills",
]

AGENT_PLUGINS_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
ANTIGRAVITY_SCHEMA = "https://antigravity.google/schemas/v1/plugin.json"

SKILL_DIRS = ("experiment-tree-workflow", "mlstack-init", "multi-model-consult",
              "experiment-methodology")
ROOT_SCRIPTS = ("validate.py", "run_workflow.py", "run_receipts.py", "viewer.py", "viewer_i18n.py", "viewer_graph.py", "viewer_graph.html")
SEED_ROOT_FILES = ("AGENTS.md", "CLAUDE.md", "GLOSSARY.md")
PROJECT_SKILL_COPIES = (
    ".agents/skills/experiment-tree-workflow/SKILL.md",
    ".claude/skills/experiment-tree-workflow/SKILL.md",
)
# Trees wholly owned by the build: unexpected files inside them are drift.
# (Root scripts/ is shared with non-generated helpers, e.g. sync_skills.py.)
OWNED_TREES = ("skills", "protocols")


def find_repo_root() -> Path:
    """Locate the repo root: walk up from cwd, then from this file's location."""
    marker = Path("src") / "mlstack" / "templates"
    cwd = Path.cwd().resolve()
    for base in (cwd, *cwd.parents):
        if (base / marker).is_dir():
            return base
    for base in Path(__file__).resolve().parents:
        if (base / marker).is_dir():
            return base
    raise FileNotFoundError("cannot locate repo root (no src/mlstack/templates found)")


def read_version(root: Path) -> str:
    """Version from pyproject.toml [project].version; fallback when absent."""
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        try:
            with pyproject.open("rb") as fh:
                data = tomllib.load(fh)
            version = data.get("project", {}).get("version")
            if isinstance(version, str) and version:
                return version
            print("build: pyproject.toml has no [project].version; using fallback",
                  file=sys.stderr)
        except (tomllib.TOMLDecodeError, OSError) as exc:
            print(f"build: cannot read pyproject.toml ({exc}); using fallback",
                  file=sys.stderr)
    return VERSION_FALLBACK


def _json_bytes(obj: dict) -> bytes:
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _tree_bytes(src_dir: Path) -> dict[str, bytes]:
    return {
        f.relative_to(src_dir).as_posix(): f.read_bytes()
        for f in sorted(src_dir.rglob("*"))
        if f.is_file()
        # Bytecode caches are local artifacts, never bundle content.
        and "__pycache__" not in f.parts
        and f.suffix != ".pyc"
    }


def plan(root: Path) -> dict[str, bytes]:
    """Compute every generated output as {repo-relative path: bytes}."""
    templates = root / "src" / "mlstack" / "templates"
    out: dict[str, bytes] = {}

    # (a) + (b) plugin skill bundles. Two template forms per skill:
    # flat templates/skills/<name>.SKILL.md, or directory-form
    # templates/skills/<name>/ copied verbatim (self-contained bundle).
    for skill in SKILL_DIRS:
        flat = templates / "skills" / f"{skill}.SKILL.md"
        bundle = templates / "skills" / skill
        if flat.is_file():
            out[f"skills/{skill}/SKILL.md"] = flat.read_bytes()
        elif (bundle / "SKILL.md").is_file():
            for rel, data in _tree_bytes(bundle).items():
                out[f"skills/{skill}/{rel}"] = data
        else:
            raise FileNotFoundError(
                f"no skill template for {skill!r} "
                f"(expected {flat} or {bundle / 'SKILL.md'})"
            )
    for sub in ("protocols", "scripts"):
        for rel, data in _tree_bytes(templates / sub).items():
            out[f"skills/experiment-tree-workflow/{sub}/{rel}"] = data

    # (c) root dogfood instance.
    for rel, data in _tree_bytes(templates / "protocols").items():
        out[f"protocols/{rel}"] = data
    # Project-local methodology references: the same copy init scaffolds into
    # a target's protocols/methodology/ (canonical source: the methodology
    # skill templates; the plugin bundle above stays the distribution source).
    # protocols/ is an owned tree, so these outputs ride the drift gate and
    # the unexpected-file scan.
    for rel, data in _tree_bytes(templates / "skills" / "experiment-methodology").items():
        out[f"protocols/methodology/{rel}"] = data
    for name in ROOT_SCRIPTS:
        out[f"scripts/{name}"] = (templates / "scripts" / name).read_bytes()
    for name in SEED_ROOT_FILES:
        out[name] = (templates / "seed" / name).read_bytes()
    out["experiments/.gitattributes"] = (templates / "seed" / "experiment.gitattributes").read_bytes()
    project_skill = (templates / "seed" / "SKILL.project.md").read_bytes()
    for dest in PROJECT_SKILL_COPIES:
        out[dest] = project_skill

    # (d) manifests, version-synced.
    version = read_version(root)
    author = {"name": OWNER}
    out["plugin.json"] = _json_bytes({
        "$schema": AGENT_PLUGINS_SCHEMA,
        "name": PLUGIN_NAME,
        "version": version,
        "description": DESCRIPTION,
        "author": author,
        "repository": REPOSITORY,
        "keywords": KEYWORDS,
    })
    out[".claude-plugin/plugin.json"] = _json_bytes({
        "name": PLUGIN_NAME,
        "version": version,
        "description": DESCRIPTION,
        "author": author,
        "repository": REPOSITORY,
        "skills": [f"./skills/{skill}" for skill in SKILL_DIRS],
    })
    out[".claude-plugin/marketplace.json"] = _json_bytes({
        "name": PLUGIN_NAME,
        "owner": {"name": OWNER},
        "plugins": [
            {"name": PLUGIN_NAME, "source": "./", "description": DESCRIPTION},
        ],
    })
    out["gemini-extension.json"] = _json_bytes({
        "name": PLUGIN_NAME,
        "version": version,
        "description": DESCRIPTION,
        "contextFileName": "AGENTS.md",
    })
    out[".antigravity-plugin/plugin.json"] = _json_bytes({
        "$schema": ANTIGRAVITY_SCHEMA,
        "name": PLUGIN_NAME,
        "displayName": "mlstack — Experiment Tree Workflow",
        "description": DESCRIPTION,
        "version": version,
        "author": author,
        "repository": REPOSITORY,
        "keywords": KEYWORDS,
    })
    return out


def drift(root: Path, expected: dict[str, bytes]) -> list[str]:
    """List every difference between expected outputs and disk."""
    problems: list[str] = []
    for rel, data in sorted(expected.items()):
        dest = root / rel
        if not dest.is_file():
            problems.append(f"missing: {rel}")
        elif dest.read_bytes() != data:
            problems.append(f"changed: {rel}")
    for tree in OWNED_TREES:
        base = root / tree
        if not base.is_dir():
            continue
        for f in sorted(base.rglob("*")):
            if f.is_file():
                rel = f.relative_to(root).as_posix()
                if rel not in expected:
                    problems.append(f"unexpected: {rel}")
    return problems


def run(argv: list[str]) -> int:
    """Entry point for 'mlstack build [--check]'. Returns the exit code."""
    args = list(argv)
    if args and args[0] == "build":
        args = args[1:]
    check = False
    for arg in args:
        if arg == "--check":
            check = True
        elif arg in ("-h", "--help"):
            print(__doc__)
            return 0
        else:
            print(f"build: unknown argument {arg!r}", file=sys.stderr)
            return 2

    try:
        root = find_repo_root()
        expected = plan(root)
    except (OSError, ValueError) as exc:
        print(f"build: {exc}", file=sys.stderr)
        return 1

    if check:
        problems = drift(root, expected)
        if problems:
            for problem in problems:
                print(f"build --check: {problem}", file=sys.stderr)
            print(f"build --check: {len(problems)} drift(s); "
                  "run 'mlstack build' to regenerate", file=sys.stderr)
            return 1
        print(f"build --check: {len(expected)} outputs up to date")
        return 0

    written = unchanged = 0
    for rel, data in sorted(expected.items()):
        dest = root / rel
        if dest.is_file() and dest.read_bytes() == data:
            unchanged += 1
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        written += 1
        print(f"build: wrote {rel}")
    print(f"build: {written} written, {unchanged} unchanged "
          f"({len(expected)} outputs)")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
