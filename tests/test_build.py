"""Tests for mlstack build (src/mlstack/build.py).

Run from the repo root:

    .venv\\Scripts\\python.exe -m unittest discover -s tests -p test_build.py -v

Schema key sets below were fetched 2026-12-02 from the canonical schema URLs
(embedded so the tests stay hermetic — no network at test time).
"""
from __future__ import annotations

import importlib.util
import json
import re
import tomllib
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load_build():
    spec = importlib.util.spec_from_file_location(
        "mlstack_build", ROOT / "src" / "mlstack" / "build.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build = _load_build()

# --- Fetched schema facts (2026-12-02) -------------------------------------
# https://agent-plugins.org/schemas/1.0.0/plugin.schema.json
# Closed schema (additionalProperties: false); required: ["$schema", "name"].
AGENT_PLUGINS_SCHEMA_URL = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
AGENT_PLUGINS_KEYS = {
    "$schema", "name", "version", "description", "author", "homepage",
    "repository", "license", "keywords", "extensions",
}
AGENT_PLUGINS_REQUIRED = {"$schema", "name"}
AGENT_PLUGINS_NAME_RE = r"^(?!.*(?:--|\.\.))[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$"

# https://antigravity.google/schemas/v1/plugin.json
# Closed schema (additionalProperties: false); required: ["name"].
ANTIGRAVITY_SCHEMA_URL = "https://antigravity.google/schemas/v1/plugin.json"
ANTIGRAVITY_KEYS = {
    "$schema", "name", "displayName", "display_name", "description", "version",
    "disabled", "logo", "suggestedPrompts", "suggested_prompts", "skills",
    "author", "homepage", "repository", "license", "keywords", "extensions",
    "source", "sourcePath", "source_path",
}

PROTOCOL_DOCS = ("workflow.md", "store.md", "contract.md", "viewer.md", "packaging.md")
HELPER_SCRIPTS = ("validate.py", "run_workflow.py", "run_receipts.py", "viewer.py", "viewer_i18n.py", "viewer_graph.py", "viewer_graph.html")
VERSIONED_MANIFESTS = (
    "plugin.json",
    ".claude-plugin/plugin.json",
    "gemini-extension.json",
    ".antigravity-plugin/plugin.json",
)
CONSULT_BUNDLE_FILES = ("SKILL.md", "scripts/consult.py")
METHODOLOGY_BUNDLE_FILES = ("SKILL.md", "PRIORS.md", "NULLS.md", "PROTOCOL.md")
EXPECTED_OUTPUTS = (
    ["skills/experiment-tree-workflow/SKILL.md", "skills/mlstack-init/SKILL.md"]
    + [f"skills/multi-model-consult/{n}" for n in CONSULT_BUNDLE_FILES]
    + [f"skills/experiment-methodology/{n}" for n in METHODOLOGY_BUNDLE_FILES]
    + [f"skills/experiment-tree-workflow/protocols/{n}" for n in PROTOCOL_DOCS]
    + [f"skills/experiment-tree-workflow/scripts/{n}" for n in HELPER_SCRIPTS]
    + [f"protocols/{n}" for n in PROTOCOL_DOCS]
    + [f"protocols/methodology/{n}" for n in METHODOLOGY_BUNDLE_FILES]
    + [f"scripts/{n}" for n in HELPER_SCRIPTS]
    + ["AGENTS.md", "CLAUDE.md", "GLOSSARY.md"]
    + [
        ".agents/skills/experiment-tree-workflow/SKILL.md",
        ".claude/skills/experiment-tree-workflow/SKILL.md",
    ]
    + list(VERSIONED_MANIFESTS)
    + [".claude-plugin/marketplace.json"]
)


def _frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n", text, re.DOTALL)
    if not match:
        raise AssertionError(f"{path}: missing YAML frontmatter")
    return yaml.safe_load(match.group(1))


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_rc = build.run([])

    def test_build_creates_all_outputs(self):
        self.assertEqual(self.build_rc, 0)
        for rel in EXPECTED_OUTPUTS:
            self.assertTrue((ROOT / rel).is_file(), f"missing output: {rel}")

    def test_check_clean_after_build(self):
        self.assertEqual(build.run(["--check"]), 0)

    def test_check_detects_mutation(self):
        target = ROOT / "skills" / "mlstack-init" / "SKILL.md"
        original = target.read_bytes()
        try:
            target.write_bytes(original + b"\n<!-- drift -->\n")
            self.assertEqual(build.run(["--check"]), 1)
        finally:
            target.write_bytes(original)
        self.assertEqual(build.run(["--check"]), 0)

    def test_check_detects_unexpected_file_in_owned_tree(self):
        extra = ROOT / "skills" / "experiment-tree-workflow" / "protocols" / "_drift.md"
        try:
            extra.write_text("drift\n", encoding="utf-8")
            self.assertEqual(build.run(["--check"]), 1)
        finally:
            extra.unlink()
        self.assertEqual(build.run(["--check"]), 0)

    def test_check_detects_drift_in_consult_bundle(self):
        target = ROOT / "skills" / "multi-model-consult" / "scripts" / "consult.py"
        original = target.read_bytes()
        extra = ROOT / "skills" / "multi-model-consult" / "scripts" / "_drift.py"
        try:
            target.write_bytes(original + b"\n# drift\n")
            extra.write_text("drift\n", encoding="utf-8")
            self.assertEqual(build.run(["--check"]), 1)
        finally:
            target.write_bytes(original)
            extra.unlink()
        self.assertEqual(build.run(["--check"]), 0)

    def test_check_detects_drift_in_methodology_bundle(self):
        target = ROOT / "skills" / "experiment-methodology" / "PRIORS.md"
        original = target.read_bytes()
        extra = ROOT / "skills" / "experiment-methodology" / "_drift.md"
        try:
            target.write_bytes(original + b"\n<!-- drift -->\n")
            extra.write_text("drift\n", encoding="utf-8")
            self.assertEqual(build.run(["--check"]), 1)
        finally:
            target.write_bytes(original)
            extra.unlink()
        self.assertEqual(build.run(["--check"]), 0)

    def test_check_detects_drift_in_root_methodology(self):
        target = ROOT / "protocols" / "methodology" / "NULLS.md"
        original = target.read_bytes()
        try:
            target.write_bytes(original + b"\n<!-- drift -->\n")
            self.assertEqual(build.run(["--check"]), 1)
        finally:
            target.write_bytes(original)
        self.assertEqual(build.run(["--check"]), 0)

    def test_check_detects_unexpected_file_in_root_methodology(self):
        extra = ROOT / "protocols" / "methodology" / "_drift.md"
        try:
            extra.write_text("drift\n", encoding="utf-8")
            self.assertEqual(build.run(["--check"]), 1)
        finally:
            extra.unlink()
        self.assertEqual(build.run(["--check"]), 0)

    def test_manifest_versions_match_pyproject(self):
        pyproject = ROOT / "pyproject.toml"
        if pyproject.is_file():
            with pyproject.open("rb") as fh:
                expected = tomllib.load(fh)["project"]["version"]
        else:
            expected = "0.1.0"  # documented fallback while pyproject is absent
        self.assertEqual(build.read_version(ROOT), expected)
        for rel in VERSIONED_MANIFESTS:
            manifest = json.loads((ROOT / rel).read_text(encoding="utf-8"))
            self.assertEqual(manifest["version"], expected, rel)

    def test_bundle_self_contained(self):
        bundle = ROOT / "skills" / "experiment-tree-workflow"
        templates = ROOT / "src" / "mlstack" / "templates"
        self.assertEqual(
            (bundle / "SKILL.md").read_bytes(),
            (templates / "skills" / "experiment-tree-workflow.SKILL.md").read_bytes(),
        )
        for name in PROTOCOL_DOCS:
            self.assertEqual(
                (bundle / "protocols" / name).read_bytes(),
                (templates / "protocols" / name).read_bytes(),
                name,
            )
        for name in HELPER_SCRIPTS:
            self.assertEqual(
                (bundle / "scripts" / name).read_bytes(),
                (templates / "scripts" / name).read_bytes(),
                name,
            )
        self.assertEqual(
            (ROOT / "skills" / "mlstack-init" / "SKILL.md").read_bytes(),
            (templates / "skills" / "mlstack-init.SKILL.md").read_bytes(),
        )

    def test_directory_form_bundle_copied_verbatim(self):
        # multi-model-consult: templates/skills/<name>/ -> skills/<name>/,
        # every file byte-identical, no extras, nothing missing.
        src = ROOT / "src" / "mlstack" / "templates" / "skills" / "multi-model-consult"
        dest = ROOT / "skills" / "multi-model-consult"
        src_files = {
            f.relative_to(src).as_posix() for f in src.rglob("*") if f.is_file() and "__pycache__" not in f.parts
        }
        dest_files = {
            f.relative_to(dest).as_posix() for f in dest.rglob("*") if f.is_file() and "__pycache__" not in f.parts
        }
        self.assertEqual(src_files, dest_files)
        self.assertEqual(src_files, set(CONSULT_BUNDLE_FILES))
        for rel in sorted(src_files):
            self.assertEqual(
                (dest / rel).read_bytes(), (src / rel).read_bytes(), rel
            )

    def test_methodology_bundle_copied_verbatim(self):
        # experiment-methodology: templates/skills/<name>/ -> skills/<name>/,
        # self-contained (SKILL.md + PRIORS.md + NULLS.md + PROTOCOL.md),
        # every file byte-identical, no extras, nothing missing.
        src = ROOT / "src" / "mlstack" / "templates" / "skills" / "experiment-methodology"
        dest = ROOT / "skills" / "experiment-methodology"
        src_files = {
            f.relative_to(src).as_posix() for f in src.rglob("*") if f.is_file() and "__pycache__" not in f.parts
        }
        dest_files = {
            f.relative_to(dest).as_posix() for f in dest.rglob("*") if f.is_file() and "__pycache__" not in f.parts
        }
        self.assertEqual(src_files, dest_files)
        self.assertEqual(src_files, set(METHODOLOGY_BUNDLE_FILES))
        for rel in sorted(src_files):
            self.assertEqual(
                (dest / rel).read_bytes(), (src / rel).read_bytes(), rel
            )

    def test_root_methodology_matches_templates(self):
        # protocols/methodology/ — the project-local copy init scaffolds —
        # is regenerated verbatim from the same canonical skill templates as
        # the plugin bundle; no extras, nothing missing.
        src = ROOT / "src" / "mlstack" / "templates" / "skills" / "experiment-methodology"
        dest = ROOT / "protocols" / "methodology"
        src_files = {
            f.relative_to(src).as_posix() for f in src.rglob("*") if f.is_file() and "__pycache__" not in f.parts
        }
        dest_files = {
            f.relative_to(dest).as_posix() for f in dest.rglob("*") if f.is_file() and "__pycache__" not in f.parts
        }
        self.assertEqual(src_files, dest_files)
        self.assertEqual(src_files, set(METHODOLOGY_BUNDLE_FILES))
        for rel in sorted(src_files):
            self.assertEqual(
                (dest / rel).read_bytes(), (src / rel).read_bytes(), rel
            )

    def test_root_instance_matches_templates(self):
        templates = ROOT / "src" / "mlstack" / "templates"
        for name in PROTOCOL_DOCS:
            self.assertEqual(
                (ROOT / "protocols" / name).read_bytes(),
                (templates / "protocols" / name).read_bytes(),
                name,
            )
        for name in HELPER_SCRIPTS:
            self.assertEqual(
                (ROOT / "scripts" / name).read_bytes(),
                (templates / "scripts" / name).read_bytes(),
                name,
            )
        for name in ("AGENTS.md", "CLAUDE.md", "GLOSSARY.md"):
            self.assertEqual(
                (ROOT / name).read_bytes(),
                (templates / "seed" / name).read_bytes(),
                name,
            )

    def test_thin_project_copies_byte_identical(self):
        seed = (ROOT / "src" / "mlstack" / "templates" / "seed" / "SKILL.project.md").read_bytes()
        agents_copy = (ROOT / ".agents" / "skills" / "experiment-tree-workflow" / "SKILL.md").read_bytes()
        claude_copy = (ROOT / ".claude" / "skills" / "experiment-tree-workflow" / "SKILL.md").read_bytes()
        self.assertEqual(agents_copy, claude_copy)
        self.assertEqual(agents_copy, seed)

    def test_plugin_json_conforms_to_agent_plugins_schema(self):
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertLessEqual(set(manifest), AGENT_PLUGINS_KEYS)
        self.assertLessEqual(AGENT_PLUGINS_REQUIRED, set(manifest))
        self.assertEqual(manifest["$schema"], AGENT_PLUGINS_SCHEMA_URL)
        self.assertEqual(manifest["name"], "mlstack")
        self.assertRegex(manifest["name"], AGENT_PLUGINS_NAME_RE)
        self.assertLessEqual(len(manifest["name"]), 64)
        self.assertEqual(manifest["repository"], "https://github.com/Epulruse/mlstack")
        self.assertLessEqual(set(manifest["author"]), {"name", "email", "url"})
        self.assertIsInstance(manifest["keywords"], list)
        for keyword in manifest["keywords"]:
            self.assertIsInstance(keyword, str)
        # Skills are auto-discovered from skills/ immediate children — the
        # closed schema has no 'skills' key.
        self.assertNotIn("skills", manifest)

    def test_antigravity_manifest_conforms_to_schema(self):
        manifest = json.loads(
            (ROOT / ".antigravity-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        self.assertLessEqual(set(manifest), ANTIGRAVITY_KEYS)
        self.assertIn("name", manifest)
        self.assertRegex(manifest["name"], r"^[a-zA-Z0-9_-]+$")
        self.assertEqual(manifest["$schema"], ANTIGRAVITY_SCHEMA_URL)
        # Marketplace listing needs displayName/description/version.
        for key in ("displayName", "description", "version"):
            self.assertIn(key, manifest)
            self.assertIsInstance(manifest[key], str)

    def test_claude_manifests_shape(self):
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin["name"], "mlstack")
        self.assertEqual(
            plugin["skills"],
            [f"./skills/{name}" for name in build.SKILL_DIRS],
        )
        # Explicit array must cover all four shipped bundles.
        self.assertEqual(
            plugin["skills"],
            ["./skills/experiment-tree-workflow", "./skills/mlstack-init",
             "./skills/multi-model-consult", "./skills/experiment-methodology"],
        )
        marketplace = json.loads(
            (ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8")
        )
        self.assertEqual(marketplace["name"], "mlstack")
        self.assertEqual(marketplace["owner"], {"name": "Epulruse"})
        self.assertEqual(len(marketplace["plugins"]), 1)
        entry = marketplace["plugins"][0]
        self.assertEqual(entry["name"], "mlstack")
        self.assertEqual(entry["source"], "./")

    def test_gemini_manifest_shape(self):
        manifest = json.loads((ROOT / "gemini-extension.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "mlstack")
        self.assertEqual(manifest["contextFileName"], "AGENTS.md")

    def test_skill_frontmatter_portable_core(self):
        cases = (
            (ROOT / "skills" / "experiment-tree-workflow" / "SKILL.md", "experiment-tree-workflow"),
            (ROOT / "skills" / "mlstack-init" / "SKILL.md", "mlstack-init"),
            (ROOT / "skills" / "multi-model-consult" / "SKILL.md", "multi-model-consult"),
            (ROOT / ".agents" / "skills" / "experiment-tree-workflow" / "SKILL.md", "experiment-tree-workflow"),
        )
        for path, name in cases:
            frontmatter = _frontmatter(path)
            self.assertEqual(set(frontmatter), {"name", "description"}, str(path))
            self.assertEqual(frontmatter["name"], name, str(path))
            self.assertIsInstance(frontmatter["description"], str)
            self.assertTrue(frontmatter["description"].strip())
            self.assertLessEqual(len(frontmatter["description"]), 1024)

    def test_consult_gating_encoded_in_description_and_body(self):
        path = ROOT / "skills" / "multi-model-consult" / "SKILL.md"
        description = _frontmatter(path)["description"]
        # Both gates must be visible to the harness at trigger time.
        self.assertIn("ONLY", description)
        self.assertIn("explicitly asks", description)
        self.assertIn("stuck", description)
        self.assertIn("debug cap", description)
        self.assertIn("hypothesis failures", description)
        self.assertIn("Allowance exhausted", description)
        self.assertIn("Never always-on", description)
        body = path.read_text(encoding="utf-8")
        self.assertIn("Never** default/always-on", body)
        self.assertIn("Never silently substitute", body)
        self.assertIn("## Synthesis (driving agent fills)",
                      (ROOT / "skills" / "multi-model-consult" / "scripts"
                       / "consult.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
