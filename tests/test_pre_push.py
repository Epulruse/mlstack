"""Exercise the versioned hook with real pushes to a disposable bare repo."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PrePushTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name) / "checkout"
        self.remote = Path(temporary.name) / "remote.git"
        self.repo.mkdir()
        self.env = dict(os.environ, PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
        shutil.copytree(ROOT / "src" / "mlstack", self.repo / "src" / "mlstack",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(ROOT / "pyproject.toml", self.repo / "pyproject.toml")
        shutil.copyfile(ROOT / ".gitattributes", self.repo / ".gitattributes")
        shutil.copytree(ROOT / ".githooks", self.repo / ".githooks")
        (self.repo / ".githooks" / "pre-push").chmod(0o755)
        self.version = tomllib.loads((self.repo / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        subprocess.run([sys.executable, "-B", "src/mlstack/build.py"], cwd=self.repo,
                       check=True, capture_output=True, timeout=15)
        self.git("init", "-b", "main")
        self.git("init", "--bare", str(self.remote))
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "core.hooksPath", ".githooks")
        self.git("add", "-A")
        self.git("commit", "-m", "Build outputs")

    def git(self, *args, expect_success=True):
        result = subprocess.run(["git", "-c", "core.safecrlf=false", *args], cwd=self.repo,
                                env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode == 0, expect_success, result.stdout + result.stderr)
        return result.stderr

    def test_push_accepts_matching_branch_and_annotated_tag(self):
        tag = f"v{self.version}"
        self.git("tag", "-a", tag, "-m", "Test release")
        self.git("push", "--atomic", str(self.remote), "main", tag)

    def test_push_rejects_tag_mismatched_to_project_version(self):
        self.git("tag", "v9999.0.0")
        error = self.git("push", str(self.remote), "v9999.0.0", expect_success=False)
        self.assertIn("does not match pyproject.toml", error)

    def test_push_rejects_uncommitted_changes_and_committed_drift(self):
        (self.repo / "protocols" / "methodology" / "NULLS.md").write_text("drift\n", encoding="utf-8")
        error = self.git("push", str(self.remote), "main", expect_success=False)
        self.assertIn("tracked checkout differs", error)
        self.git("add", "protocols/methodology/NULLS.md")
        self.git("commit", "-m", "Introduce generator drift")
        error = self.git("push", str(self.remote), "main", expect_success=False)
        self.assertIn("changed: protocols/methodology/NULLS.md", error)

    def test_push_rejects_untracked_output_missing_from_commit(self):
        self.git("rm", "--cached", "protocols/methodology/NULLS.md")
        self.git("commit", "-m", "Omit an output from the commit")
        error = self.git("push", str(self.remote), "main", expect_success=False)
        self.assertIn("untracked build inputs or outputs", error)
