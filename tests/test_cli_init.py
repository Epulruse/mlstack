"""Tests for mlstack init (scaffold + CLI dispatch).

Run from repo root (after `uv pip install --python .venv\\Scripts\\python.exe -e .`):
    .venv\\Scripts\\python.exe -m unittest discover -s tests -p test_cli_init.py -v

Hermetic by design: env provisioning is exercised via --no-venv and a
mocked-missing uv; the real uv path is covered by manual smoke runs.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from mlstack import cli, scaffold

PROTOCOL_DOCS = ("workflow.md", "store.md", "contract.md", "viewer.md",
                 "packaging.md")
SCRIPT_FILES = ("validate.py", "run_workflow.py", "run_receipts.py", "viewer.py", "viewer_i18n.py", "viewer_graph.py", "viewer_graph.html")
SEED_FILES = ("AGENTS.md", "CLAUDE.md", "GLOSSARY.md", "PROJECT.md")
METHODOLOGY_FILES = ("PRIORS.md", "NULLS.md", "PROTOCOL.md")


def snapshot(root: Path) -> dict[str, bytes]:
    """relpath -> bytes for every file under root (idempotency oracle)."""
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


class ScaffoldTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name)

    def init(self, **kwargs) -> scaffold.InitReport:
        kwargs.setdefault("no_venv", True)
        return scaffold.init(self.target, **kwargs)

    # -- fresh init ---------------------------------------------------------

    def test_empty_dir_skeleton_templates_and_validator(self):
        report = self.init()
        for dirname in scaffold.SKELETON_DIRS:
            self.assertTrue((self.target / dirname).is_dir(), dirname)
        for dirname in scaffold.GITKEEP_DIRS:
            self.assertTrue((self.target / dirname / ".gitkeep").is_file())
        self.assertFalse((self.target / "runs" / ".gitkeep").exists())
        for name in PROTOCOL_DOCS:
            self.assertTrue((self.target / "protocols" / name).is_file())
        for name in SCRIPT_FILES:
            self.assertTrue((self.target / "scripts" / name).is_file())
        for name in SEED_FILES:
            self.assertTrue((self.target / name).is_file())
        for harness in scaffold.SKILL_HARNESS_DIRS:
            skill = self.target / harness / scaffold.SKILL_RELPATH
            self.assertTrue(skill.is_file())
            self.assertTrue(skill.read_bytes())
        # Deployed content is byte-identical to the canonical templates.
        tpl = scaffold.templates_root()
        for name in PROTOCOL_DOCS:
            self.assertEqual((self.target / "protocols" / name).read_bytes(),
                             (tpl / "protocols" / name).read_bytes())
        for name in SCRIPT_FILES:
            self.assertEqual((self.target / "scripts" / name).read_bytes(),
                             (tpl / "scripts" / name).read_bytes())
        # Fresh AGENTS.md carries the seed inside the markers, exactly once.
        agents = (self.target / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(agents.count(scaffold.BEGIN_MARKER), 1)
        self.assertEqual(agents.count(scaffold.END_MARKER), 1)
        self.assertIn("protocols/workflow.md", agents)
        # Empty store validates clean.
        self.assertEqual(report.validator_code, 0, report.validator_output)
        self.assertEqual(report.preserved, [])
        self.assertEqual(report.overwritten, [])

    def test_second_run_zero_changes(self):
        self.init()
        before = snapshot(self.target)
        report = self.init()
        self.assertEqual(snapshot(self.target), before)
        self.assertEqual(report.created, [])
        self.assertEqual(report.overwritten, [])
        self.assertEqual(report.preserved, [])
        self.assertEqual(report.gitignore_added, [])

    # -- PROJECT.md (project-facts template) ---------------------------------

    def test_project_md_scaffolded_in_empty_dir(self):
        report = self.init()
        deployed = self.target / "PROJECT.md"
        self.assertTrue(deployed.is_file())
        self.assertEqual(
            deployed.read_bytes(),
            (scaffold.templates_root() / "seed" / "PROJECT.md").read_bytes())
        self.assertIn("PROJECT.md", report.created)

    def test_project_md_preserved_when_differing(self):
        user_facts = "# PROJECT.md\n\nRecorded effect-size history.\n"
        (self.target / "PROJECT.md").write_text(user_facts, encoding="utf-8")
        report = self.init()
        self.assertIn("PROJECT.md", report.preserved)
        self.assertEqual(
            (self.target / "PROJECT.md").read_text(encoding="utf-8"),
            user_facts)
        # PROJECT.md holds user-recorded facts: --force must NEVER clobber it
        # (force applies to scaffold-owned files only).
        report = self.init(force=True)
        self.assertIn("PROJECT.md", report.preserved)
        self.assertNotIn("PROJECT.md", report.overwritten)
        self.assertEqual(
            (self.target / "PROJECT.md").read_text(encoding="utf-8"),
            user_facts)

    def test_project_md_idempotent_second_run(self):
        self.init()
        before = snapshot(self.target)
        report = self.init()
        self.assertEqual(snapshot(self.target), before)
        self.assertIn("PROJECT.md", report.skipped)
        self.assertNotIn("PROJECT.md", report.created)
        self.assertNotIn("PROJECT.md", report.preserved)

    # -- methodology references (protocols/methodology/) ---------------------

    def methodology_src(self):
        return scaffold.templates_root() / "protocols" / "methodology"

    def test_methodology_scaffolded_in_empty_dir(self):
        report = self.init()
        for name in METHODOLOGY_FILES:
            deployed = self.target / "protocols" / "methodology" / name
            self.assertTrue(deployed.is_file(), name)
            self.assertEqual(deployed.read_bytes(),
                             (self.methodology_src() / name).read_bytes(), name)
            self.assertIn(f"protocols/methodology/{name}", report.created)
        self.assertFalse((self.target / "protocols" / "methodology" / "SKILL.md").exists())

    def test_methodology_preserved_when_differing(self):
        dest = self.target / "protocols" / "methodology"
        dest.mkdir(parents=True)
        user_priors = "# PRIORS.md\n\nProject-specific structural priors.\n"
        (dest / "PRIORS.md").write_text(user_priors, encoding="utf-8")
        report = self.init()
        self.assertIn("protocols/methodology/PRIORS.md", report.preserved)
        self.assertEqual((dest / "PRIORS.md").read_text(encoding="utf-8"),
                         user_priors)
        # The other references are still scaffolded around the user's file.
        for name in ("NULLS.md", "PROTOCOL.md"):
            self.assertIn(f"protocols/methodology/{name}", report.created)

    def test_methodology_idempotent_second_run(self):
        self.init()
        before = snapshot(self.target)
        report = self.init()
        self.assertEqual(snapshot(self.target), before)
        for name in METHODOLOGY_FILES:
            label = f"protocols/methodology/{name}"
            self.assertIn(label, report.skipped)
            self.assertNotIn(label, report.created)
            self.assertNotIn(label, report.preserved)

    def test_methodology_force_overwrites(self):
        dest = self.target / "protocols" / "methodology"
        dest.mkdir(parents=True)
        (dest / "NULLS.md").write_text("user edits\n", encoding="utf-8")
        legacy = dest / "SKILL.md"
        legacy.write_bytes(b"local notes in an old methodology skill\n")
        workflow = dest.parent / "workflow.md"
        workflow.write_bytes(b"old workflow\n")
        report = self.init(force=True)
        self.assertIn("protocols/workflow.md", report.overwritten)
        self.assertIn("protocols/methodology/NULLS.md", report.overwritten)
        self.assertEqual((dest / "NULLS.md").read_bytes(),
                         (self.methodology_src() / "NULLS.md").read_bytes())
        self.assertEqual(legacy.read_bytes(), b"local notes in an old methodology skill\n")
        self.assertNotIn(b"experiment-methodology", workflow.read_bytes())

    # -- adopt-existing-repo ------------------------------------------------

    def test_preserves_user_files_and_inserts_marker_once(self):
        (self.target / "src").mkdir()
        user_code = b"print('user model')\n"
        (self.target / "src" / "mymodel.py").write_bytes(user_code)
        (self.target / "README.md").write_bytes(b"# my project\n")
        (self.target / "AGENTS.md").write_text(
            "# My agents\n\nCustom instructions.\n", encoding="utf-8")
        (self.target / "CLAUDE.md").write_text(
            "user claude notes\n", encoding="utf-8")

        report = self.init()

        self.assertEqual((self.target / "src" / "mymodel.py").read_bytes(),
                         user_code)
        self.assertEqual((self.target / "README.md").read_bytes(),
                         b"# my project\n")
        self.assertEqual((self.target / "CLAUDE.md").read_text(encoding="utf-8"),
                         "user claude notes\n")
        self.assertIn("CLAUDE.md", report.preserved)
        agents = (self.target / "AGENTS.md").read_text(encoding="utf-8")
        self.assertTrue(agents.startswith("# My agents\n\nCustom instructions.\n"))
        self.assertEqual(agents.count(scaffold.BEGIN_MARKER), 1)
        self.assertIn("protocols/workflow.md", agents)
        self.assertIn("GLOSSARY.md", agents)

        # Re-run: nothing changes, marker block not duplicated.
        before = snapshot(self.target)
        self.init()
        self.assertEqual(snapshot(self.target), before)
        self.assertEqual(
            (self.target / "AGENTS.md").read_text(encoding="utf-8").count(
                scaffold.BEGIN_MARKER), 1)

    def test_force_overwrites_differing_file(self):
        (self.target / "protocols").mkdir()
        victim = self.target / "protocols" / "workflow.md"
        victim.write_text("user edits\n", encoding="utf-8")

        report = self.init()
        self.assertIn("protocols/workflow.md", report.preserved)
        self.assertEqual(victim.read_text(encoding="utf-8"), "user edits\n")

        report = self.init(force=True)
        self.assertIn("protocols/workflow.md", report.overwritten)
        self.assertEqual(
            victim.read_bytes(),
            (scaffold.templates_root() / "protocols" / "workflow.md").read_bytes())

    # -- .gitignore ---------------------------------------------------------

    def test_gitignore_append_idempotent(self):
        (self.target / ".gitignore").write_text(
            "custom/\nruns/\n", encoding="utf-8")
        report = self.init()
        text = (self.target / ".gitignore").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("custom/\nruns/\n"))
        lines = text.splitlines()
        for line in scaffold._gitignore_lines(scaffold.templates_root() / "seed"):
            self.assertIn(line, lines)
        self.assertNotIn("runs/", report.gitignore_added)  # already present
        self.assertIn("custom/", lines)  # unrelated line kept

        before = snapshot(self.target)
        report = self.init()
        self.assertEqual(snapshot(self.target), before)
        self.assertEqual(report.gitignore_added, [])

    def test_gitignore_created_when_absent(self):
        report = self.init()
        self.assertIn(".gitignore", report.created)
        lines = (self.target / ".gitignore").read_text(encoding="utf-8").splitlines()
        for line in scaffold.FALLBACK_GITIGNORE_LINES:
            self.assertIn(line, lines)

    # -- env ----------------------------------------------------------------

    def test_no_venv_skips_env(self):
        report = self.init(no_venv=True)
        self.assertIn("--no-venv", report.env)
        self.assertFalse((self.target / ".venv").exists())
        self.assertEqual(report.validator_code, 0)

    def test_uv_missing_skips_env(self):
        with mock.patch.object(scaffold.shutil, "which", return_value=None):
            report = scaffold.init(self.target, no_venv=False)
        self.assertIn("uv not found", report.env)
        self.assertFalse((self.target / ".venv").exists())
        # Validator fell back to sys.executable and still ran.
        self.assertEqual(report.validator_code, 0, report.validator_output)

    def test_new_environment_installs_viewer_only_on_request(self):
        for with_viewer in (False, True):
            with self.subTest(with_viewer=with_viewer), \
                    mock.patch.object(scaffold.shutil, "which", return_value="uv"), \
                    mock.patch.object(scaffold.subprocess, "run", return_value=mock.Mock(returncode=0)) as process:
                report = scaffold.InitReport(target=self.target)
                scaffold._env(self.target, False, report, with_viewer=with_viewer)
                install = process.call_args.args[0]
                self.assertIn("pyyaml>=6.0.4", install)
                self.assertEqual("textual==8.2.8" in install, with_viewer)

    def test_existing_venv_kept(self):
        (self.target / ".venv").mkdir()
        report = scaffold.init(self.target, with_viewer=True)
        self.assertIn("kept existing .venv", report.env)
        self.assertEqual(list((self.target / ".venv").iterdir()), [])


def _git(root: Path, *args: str):
    return subprocess.run(["git", *args], cwd=str(root), capture_output=True,
                          text=True, encoding="utf-8", errors="replace", check=True)


class GitBootstrapTest(unittest.TestCase):
    """F1/F2: non-git detection, opt-in --git-init, indexed-data warning."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name)

    def init(self, **kwargs) -> scaffold.InitReport:
        kwargs.setdefault("no_venv", True)
        return scaffold.init(self.target, **kwargs)

    def make_repo(self):
        _git(self.target, "init", "-b", "main")
        _git(self.target, "config", "user.email", "test@example.com")
        _git(self.target, "config", "user.name", "Test")

    def tracked(self) -> list[str]:
        return _git(self.target, "ls-files").stdout.splitlines()

    def test_git_init_creates_repo_and_commit_honoring_ignores(self):
        (self.target / "src").mkdir()
        (self.target / "src" / "mymodel.py").write_text(
            "print('user model')\n", encoding="utf-8")
        (self.target / "data").mkdir()
        (self.target / "data" / "ratings.csv").write_text(
            "id,rating\n1,0.5\n", encoding="utf-8")
        (self.target / "data" / "features.npz").write_bytes(b"features")
        (self.target / "data" / "corpus.zip").write_bytes(b"corpus")
        (self.target / "runs" / "old").mkdir(parents=True)
        (self.target / "runs" / "old" / "metrics.json").write_text(
            "{}", encoding="utf-8")

        report = self.init(git_init=True)

        self.assertTrue((self.target / ".git").is_dir())
        self.assertIn("initial commit", report.git)
        self.assertEqual(report.git_warning, "")
        self.assertEqual(
            _git(self.target, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip(),
            "main")
        _git(self.target, "rev-parse", "HEAD")  # >=1 commit exists
        tracked = self.tracked()
        # Identity files + user code + scaffold committed.
        for path in ("data/ratings.csv", "src/mymodel.py", ".gitignore",
                     "protocols/workflow.md"):
            self.assertIn(path, tracked)
        # Corpora/features/runs excluded by the kind-aware ignores.
        for path in ("data/features.npz", "data/corpus.zip",
                     "runs/old/metrics.json"):
            self.assertNotIn(path, tracked)
        # Never pushes: no remote configured, tree fully committed.
        self.assertEqual(_git(self.target, "remote").stdout.strip(), "")
        self.assertEqual(_git(self.target, "status", "--porcelain").stdout.strip(), "")

    def test_git_init_second_run_keeps_history(self):
        self.init(git_init=True)
        sha = _git(self.target, "rev-parse", "HEAD").stdout.strip()
        report = self.init(git_init=True)
        self.assertIn("kept existing", report.git)
        self.assertEqual(_git(self.target, "rev-parse", "HEAD").stdout.strip(), sha)
        self.assertEqual(
            _git(self.target, "rev-list", "--count", "HEAD").stdout.strip(), "1")

    def test_non_git_without_flag_warns_and_does_not_init(self):
        report = self.init()
        self.assertFalse((self.target / ".git").exists())
        self.assertIn("not a git repository", report.git)
        self.assertIn("git init -b main", report.git_warning)
        self.assertIn("--git-init", report.git_warning)
        self.assertIn("git add -A", report.git_warning)
        self.assertEqual(report.gitignore_indexed, [])
        self.assertEqual(report.validator_code, 0, report.validator_output)

    def test_git_init_on_existing_repo_keeps_history(self):
        self.make_repo()
        (self.target / "README.md").write_text("# proj\n", encoding="utf-8")
        _git(self.target, "add", "-A")
        _git(self.target, "commit", "-m", "user commit")
        sha = _git(self.target, "rev-parse", "HEAD").stdout.strip()
        report = self.init(git_init=True)
        self.assertIn("kept existing", report.git)
        self.assertEqual(_git(self.target, "rev-parse", "HEAD").stdout.strip(), sha)
        self.assertEqual(
            _git(self.target, "rev-list", "--count", "HEAD").stdout.strip(), "1")
        self.assertEqual(report.gitignore_indexed, [])

    def test_indexed_data_files_warn_but_never_unstaged(self):
        self.make_repo()
        (self.target / "data").mkdir()
        (self.target / "data" / "features.npz").write_bytes(b"features")
        (self.target / "data" / "ratings.csv").write_text(
            "id,rating\n1,0.5\n", encoding="utf-8")
        _git(self.target, "add", "-A")
        _git(self.target, "commit", "-m", "indexed before ignores existed")

        report = self.init()

        self.assertIn("data/**/*.npz", report.gitignore_added)
        self.assertIn("data/features.npz", report.gitignore_indexed)
        self.assertNotIn("data/ratings.csv", report.gitignore_indexed)
        # Warn-only: the file stays tracked and on disk.
        self.assertIn("data/features.npz", self.tracked())
        self.assertTrue((self.target / "data" / "features.npz").is_file())


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name)

    def test_cli_init_subprocess(self):
        proc = subprocess.run(
            [sys.executable, "-m", "mlstack.cli", "init", str(self.target),
             "--no-venv", "--repo", "Foo/bar"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", env={**os.environ, "PYTHONUTF8": "1"})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = proc.stdout
        self.assertIn("claude plugin marketplace add Foo/bar", out)
        self.assertIn("claude plugin install mlstack@mlstack", out)
        self.assertIn("codex plugin marketplace add Foo/bar", out)
        self.assertIn("qwen extensions install Foo/bar", out)
        self.assertIn("gemini extensions install https://github.com/Foo/bar", out)
        self.assertIn("agy plugin install https://github.com/Foo/bar", out)
        self.assertIn("grok plugin install Foo/bar --trust", out)
        self.assertIn("npx skills add Foo/bar", out)
        self.assertIn("uvx --from git+https://github.com/Foo/bar mlstack init", out)
        self.assertIn("public repo Foo/bar", out)
        self.assertIn("validator: exit 0", out)
        self.assertIn("protocols/workflow.md", out)
        self.assertTrue((self.target / "protocols" / "workflow.md").is_file())

    def test_default_repo(self):
        args = cli._parser().parse_args(["init"])
        self.assertEqual(args.repo, "Epulruse/mlstack")
        self.assertEqual(args.target, ".")
        self.assertFalse(args.git_init)

    def test_git_init_flag_parses(self):
        args = cli._parser().parse_args(["init", "--git-init"])
        self.assertTrue(args.git_init)

    def test_cli_init_git_init_subprocess(self):
        proc = subprocess.run(
            [sys.executable, "-m", "mlstack.cli", "init", str(self.target),
             "--no-venv", "--git-init"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", env={**os.environ, "PYTHONUTF8": "1"})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("git: initialized git repo", proc.stdout)
        self.assertIn("initial commit", proc.stdout)
        self.assertTrue((self.target / ".git").is_dir())
        _git(self.target, "rev-parse", "HEAD")  # commit exists

    def test_cli_init_non_git_warning_subprocess(self):
        proc = subprocess.run(
            [sys.executable, "-m", "mlstack.cli", "init", str(self.target),
             "--no-venv"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", env={**os.environ, "PYTHONUTF8": "1"})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("WARNING", proc.stdout)
        self.assertIn("not a git repository", proc.stdout)
        self.assertIn("git init -b main", proc.stdout)
        self.assertIn("mlstack init --git-init", proc.stdout)
        self.assertFalse((self.target / ".git").exists())

    def test_build_dispatch_check(self):
        fake = types.ModuleType("mlstack.build")
        calls = []
        fake.run = lambda argv: (calls.append(list(argv)), 0)[1]
        with mock.patch.dict(sys.modules, {"mlstack.build": fake}):
            rc = cli.main(["build", "--check"])
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [["--check"]])

    def test_build_dispatch_plain(self):
        fake = types.ModuleType("mlstack.build")
        calls = []
        fake.run = lambda argv: (calls.append(list(argv)), 3)[1]
        with mock.patch.dict(sys.modules, {"mlstack.build": fake}):
            rc = cli.main(["build"])
        self.assertEqual(rc, 3)
        self.assertEqual(calls, [[]])

    def test_build_import_failure_is_graceful(self):
        with mock.patch.dict(sys.modules, {"mlstack.build": None}):
            rc = cli.main(["build"])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
