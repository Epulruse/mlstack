"""Run the real CLI in disposable projects; never write the dogfood store."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from hashlib import sha256
from pathlib import Path

import yaml
from mlstack.templates.scripts.run_receipts import read_input_receipt
from mlstack.templates.scripts.validate import FileSnapshot, scan

import test_contract_smoke as fixture_store
from test_contract_smoke import CONFIG, DECISION, REPO_ROOT, git


SCRIPT = REPO_ROOT / "scripts/run_workflow.py"
NODE = "n001-synth-baseline"
DECISION_ID = "d001-launch"


class RunWorkflowTests(unittest.TestCase):
    def setUp(self):
        fixture = fixture_store.ContractSmoke()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.root = fixture.tmp
        self.directory = self.root / "experiments" / NODE
        self.out = self.root / "runs" / NODE
        self.receipt = self.out / "receipt.json"
        self.config = self.directory / "config.yaml"
        self.node_path = self.directory / "node.yaml"
        self.entrypoint = self.root / "src" / "run_synth.py"

    def command(self, *args, module=False):
        prefix = ["-m", "mlstack.cli"] if module else [str(SCRIPT)]
        return [sys.executable, "-B", *prefix, *args]

    def call(self, *args, expected=0, module=False):
        result = subprocess.run(self.command(*args, module=module), cwd=self.root,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def recovery(self):
        return json.loads(self.call("resume", NODE, "--json").stdout)

    def test_snapshot_is_clean_with_uncommitted_ledger_and_frozen_config(self):
        self.approve()
        with self.config.open("a", encoding="utf-8") as config:
            config.write("\n# Frozen after the batch code commit.\n")
        (self.root / "PROJECT.md").write_text("# Project facts\n", encoding="utf-8")
        (self.root / "conclusions.md").write_text("# Conclusions\n", encoding="utf-8")
        self.call("run", NODE)
        self.assertFalse((self.out / "patch.diff").exists())
        receipt = json.loads(self.receipt.read_bytes())
        self.assertIsNone(receipt["patch_sha256"])
        self.assertEqual(receipt["config_sha256"], sha256(self.config.read_bytes()).hexdigest())
        self.call("seal", NODE)

    def register_dataset(self):
        settings = yaml.safe_load(self.config.read_bytes())
        settings["data"]["dataset"] = "ds-synthetic-v1"
        self.config.write_text(yaml.safe_dump(settings), encoding="utf-8")
        paths = [self.root / "data" / name for name in ("ratings.csv", "features.bin")]
        paths[0].parent.mkdir(exist_ok=True)
        for path in paths:
            path.write_bytes(b"registered bytes\n")
        manifest = {"name": "ds-synthetic", "version": 1, "protocol": {}, "components": [
            {"path": path.relative_to(self.root).as_posix(), "kind": kind,
             "sha256": sha256(path.read_bytes()).hexdigest()}
            for path, kind in zip(paths, ("ratings", "features"))
        ]}
        (self.root / "datasets" / "ds-synthetic-v1.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
        return paths

    def test_run_stops_before_fit_when_identity_file_drifted(self):
        self.approve()
        ratings, _ = self.register_dataset()
        original = ratings.read_bytes()
        ratings.write_bytes(b"drifted bytes\n")
        self.assertFalse(any(f.severity == "blocking" for f in scan(self.root)))
        error = self.call("run", NODE, expected=2).stderr
        self.assertIn("ds-synthetic-v1", error)
        self.assertIn("ratings.csv", error)
        self.assertIn("SHA256 mismatch", error)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.recovery()["decision"]["completed"], 0)
        self.assertEqual(self.recovery()["decision"]["reserved"], 1)
        self.assertEqual(self.recovery()["decision"]["available"], 0)
        ratings.write_bytes(original)
        self.call("run", NODE)

    def test_doctor_and_runner_can_opt_in_to_large_component_hashes(self):
        self.approve()
        _, features = self.register_dataset()
        features.write_bytes(b"changed features\n")
        config = self.config.relative_to(self.root).as_posix()
        checked = json.loads(self.call("doctor", "--verify-data", config, module=True).stdout)
        self.assertEqual(checked["verified"], ["data/ratings.csv"])
        self.assertEqual(checked["skipped"], ["data/features.bin"])
        self.assertIn("features.bin", self.call("doctor", "--verify-data", config,
                                               "--all-data", expected=2).stderr)
        self.assertIn("features.bin", self.call("run", NODE, "--all-data", expected=2).stderr)
        self.assertFalse(self.out.exists())
        self.call("run", NODE)

    def test_snapshot_captures_code_and_inputs_without_nesting_prior_patches(self):
        self.approve()
        prior_patch = self.directory / "patch.diff"
        prior_patch.write_bytes(b"historical patch bytes must not be carried into the code snapshot\n")
        (self.directory / "helper.py").write_text("VALUE = 9\n", encoding="utf-8")
        helper_dir = self.root / "src" / "helpers"
        helper_dir.mkdir()
        (helper_dir / "config.yaml").write_text("model: synthetic\n", encoding="utf-8")
        (self.root / "data" / "extra.dat").write_bytes(b"fresh input\0data")
        tracked = self.entrypoint.read_bytes()
        self.entrypoint.write_bytes(tracked + b"\n# Source edit captured alongside new files.\n")
        self.call("run", NODE)
        patch = (self.out / "patch.diff").read_bytes()
        for path in (f"experiments/{NODE}/helper.py", "src/helpers/config.yaml",
                     "src/run_synth.py", "data/extra.dat"):
            self.assertIn(path.encode(), patch)
        self.assertNotIn(b"historical patch bytes", patch)
        self.assertNotIn(f"experiments/{NODE}/node.yaml".encode(), patch)
        git(self.root, "apply", "--check", "--reverse", str(self.out / "patch.diff"))

    def write_node(self, **fields):
        self.node_path.write_text(yaml.safe_dump({"id": NODE, "title": "Synthetic", "config_ref": "config.yaml",
                                                  "created_at": "2026-12-01T10:01:00Z", **fields}), encoding="utf-8")

    def approve(self, *, failing_gate=False):
        self.directory.mkdir()
        self.config.write_text(CONFIG.replace("rmse_budget: 0.5", "rmse_budget: 0.0") if failing_gate else CONFIG,
                               encoding="utf-8")
        self.write_node(status="planned")
        (self.root / "decisions" / (DECISION_ID + ".yaml")).write_text(DECISION, encoding="utf-8")
        git(self.root, "add", "--", "experiments", "decisions")
        git(self.root, "commit", "-m", "BDP d001: extend synthetic baseline")
        self.write_node(status="running", decision=DECISION_ID)

    def approve_peer(self):
        peer = "n002-synth-peer"
        directory = self.root / "experiments" / peer
        directory.mkdir()
        shutil.copyfile(self.config, directory / "config.yaml")
        (directory / "node.yaml").write_text(
            f"id: {peer}\ntitle: Peer\nstatus: running\nconfig_ref: config.yaml\n"
            f"decision: {DECISION_ID}\ncreated_at: 2026-12-01T10:01:00Z\n", encoding="utf-8",
        )
        record = self.root / "decisions" / (DECISION_ID + ".yaml")
        text = record.read_text(encoding="utf-8").replace("allowance: 1", "allowance: 2")
        record.write_text(text.replace(f"  - {NODE}\n", f"  - {NODE}\n  - {peer}\n"), encoding="utf-8")
        return peer

    def test_independent_fits_can_run_concurrently_in_one_store(self):
        self.approve()
        peer = self.approve_peer()
        self.entrypoint.write_text('''import sys, time
from pathlib import Path

out = Path(sys.argv[-1])
other = next(path for path in Path('experiments').glob('n*') if path.name != out.name)
(out / 'fitting').touch()
deadline = time.monotonic() + 15
while not (Path('runs') / other.name / 'fitting').exists():
    if time.monotonic() > deadline:
        sys.exit('peer never entered the fit')
    time.sleep(.03)
(out / 'metrics.json').write_text('{"metrics":{"holdout.rmse":0.1}}')
''', encoding="utf-8")
        with subprocess.Popen(self.command("run", NODE), cwd=self.root, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as first, \
             subprocess.Popen(self.command("run", peer), cwd=self.root, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as second:
            try:
                for process in (first, second):
                    stdout, stderr = process.communicate(timeout=25)
                    self.assertEqual(process.returncode, 0, stdout + stderr)
                    self.assertEqual(json.loads(stdout)["state"], "ready_to_seal")
            finally:
                for process in (first, second):
                    if process.poll() is None:
                        process.kill()
                        process.communicate(timeout=20)
        report = json.loads(self.call("resume", "--json").stdout)
        self.assertEqual(report["decision"]["reserved"], 2)
        self.assertEqual(report["decision"]["available"], 0)
        self.assertEqual({node["state"] for node in report["nodes"]}, {"ready_to_seal"})

    def test_finished_peer_does_not_require_sealing_before_independent_fit(self):
        self.approve()
        peer = self.approve_peer()
        self.call("run", NODE)
        self.call("run", peer)
        self.assertFalse((self.directory / "receipt.json").exists())

    def test_reserved_peer_without_started_run_does_not_block_admission(self):
        self.approve()
        peer = self.approve_peer()
        (self.root / "runs" / peer).mkdir(parents=True)
        result = json.loads(self.call("run", NODE).stdout)
        self.assertEqual(result["state"], "ready_to_seal")
        self.assertEqual(self.recovery()["decision"]["reserved"], 2)

    def test_running_peer_from_older_decision_blocks_admission(self):
        self.approve()
        self.call("run", NODE)
        peer = self.approve_peer()
        latest = "d002-next"
        (self.root / "decisions" / f"{latest}.yaml").write_text(
            DECISION.replace(NODE, peer), encoding="utf-8",
        )
        peer_record = self.root / "experiments" / peer / "node.yaml"
        peer_record.write_text(peer_record.read_text(encoding="utf-8").replace(DECISION_ID, latest),
                               encoding="utf-8")
        self.assertIn(f"reconcile running node {NODE}", self.call("run", peer, expected=2).stderr)

    def test_concurrent_launches_do_not_execute_same_node_twice(self):
        self.approve()
        with subprocess.Popen(self.command("run", NODE), cwd=self.root, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as first, \
             subprocess.Popen(self.command("run", NODE), cwd=self.root, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as second:
            results = [(process, *process.communicate(timeout=25)) for process in (first, second)]
        self.assertIn(sorted(process.returncode for process, _, _ in results), ([0, 0], [0, 2]), results)
        for process, stdout, stderr in results:
            if process.returncode == 0:
                self.assertEqual(json.loads(stdout)["state"], "ready_to_seal")
            else:
                self.assertIn("execution lock", stderr)
        self.assertEqual((self.out / "run.log").read_text(encoding="utf-8").count("synth run"), 1)

    def test_smoke_requires_no_store_git_or_viewer(self):
        with tempfile.TemporaryDirectory() as directory:
            bare = Path(directory)
            for name in ("src", "data"):
                shutil.copytree(self.root / name, bare / name)
            config = bare / "smoke.yaml"
            config.write_text(CONFIG, encoding="utf-8")
            before = sorted(str(path.relative_to(bare)) for path in bare.rglob("*"))
            results = subprocess.run(self.command("doctor", "--smoke", "smoke.yaml", module=True),
                                     cwd=bare, check=True, capture_output=True, text=True, timeout=30)
            self.assertEqual(json.loads(results.stdout)["metrics"]["gate.rmse_budget"], 1)
            self.assertEqual(sorted(str(path.relative_to(bare)) for path in bare.rglob("*")), before)

    def test_smoke_times_out(self):
        self.entrypoint.write_text("import time\ntime.sleep(10)\n", encoding="utf-8")
        (self.root / "smoke.yaml").write_text(CONFIG, encoding="utf-8")
        report = self.call("doctor", "--smoke", "smoke.yaml", "--timeout", "0.15", expected=1)
        self.assertEqual(json.loads(report.stdout)["failure"], "timeout")
        self.assertFalse((self.root / "runs").exists())

    def test_nested_entrypoint_can_import_project_receipt_reader(self):
        scripts = self.root / "scripts"
        scripts.mkdir()
        shutil.copyfile(SCRIPT.parent / "run_receipts.py", scripts / "run_receipts.py")
        self.entrypoint.write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "from scripts.run_receipts import read_input_receipt\n"
            "assert callable(read_input_receipt)\n"
            "Path(sys.argv[-1], 'metrics.json').write_text(json.dumps({'metrics': {'smoke.import': 1}}))\n",
            encoding="utf-8",
        )
        (self.root / "smoke.yaml").write_text(CONFIG, encoding="utf-8")
        report = self.call("doctor", "--smoke", "smoke.yaml")
        self.assertEqual(json.loads(report.stdout)["metrics"]["smoke.import"], 1)

    def test_preflight_and_fit_share_nested_entrypoint_and_launch_environment(self):
        self.approve()
        with self.config.open("a", encoding="utf-8") as config:
            config.write("\npreflight: true\n")
        scripts = self.root / "scripts"
        scripts.mkdir()
        shutil.copyfile(SCRIPT.parent / "run_receipts.py", scripts / "run_receipts.py")
        self.entrypoint.write_text('''import argparse, json, os, sys
from pathlib import Path
from scripts.run_receipts import read_input_receipt

parser = argparse.ArgumentParser()
parser.add_argument('--config', required=True)
parser.add_argument('--out', required=True, type=Path)
parser.add_argument('--preflight', action='store_true')
args = parser.parse_args()
assert callable(read_input_receipt)
assert Path.cwd() == Path(__file__).resolve().parents[1]
assert os.environ['PYTHONPATH'].split(os.pathsep)[0] == str(Path.cwd())
assert os.environ['PYTHONDONTWRITEBYTECODE'] == '1'
assert args.config == os.path.join('experiments', 'n001-synth-baseline', 'config.yaml')
print(json.dumps([sys.executable, sys.argv[0], args.config, os.environ['PYTHONPATH']]))
if args.preflight:
    print('preflight completed')
    (args.out / 'preflight.json').write_text('{"ok":true}')
else:
    (args.out / 'metrics.json').write_text('{"metrics":{"holdout.rmse":0.1}}')
''', encoding="utf-8")
        relative_config = self.config.relative_to(self.root).as_posix()
        report = json.loads(self.call("doctor", "--preflight", relative_config, "--python", sys.executable).stdout)
        self.assertTrue(report["ok"])
        self.assertFalse(self.out.exists())
        result = json.loads(self.call("run", NODE, "--python", sys.executable).stdout)
        self.assertEqual(result["state"], "ready_to_seal")
        self.assertEqual(result["preflight"]["run.log"].splitlines()[0],
                         (self.out / "run.log").read_text(encoding="utf-8").splitlines()[0])

    def test_preflight_missing_marker_cannot_pass(self):
        self.entrypoint.write_text("print('legacy entrypoint ignores the command line')\n", encoding="utf-8")
        (self.root / "probe.yaml").write_text(CONFIG, encoding="utf-8")
        report = json.loads(self.call("doctor", "--preflight", "probe.yaml", expected=1).stdout)
        self.assertFalse(report["ok"])
        self.assertIn("preflight.json", report["failure"])
        self.assertIn("ignores the command line", report["run.log"])

    def test_run_preflight_timeout_is_not_a_training_attempt(self):
        self.approve()
        with self.config.open("a", encoding="utf-8") as config:
            config.write("\npreflight: true\n")
        self.entrypoint.write_text("import time\ntime.sleep(10)\n", encoding="utf-8")
        report = json.loads(self.call("run", NODE, "--preflight-timeout", "0.15", expected=2).stdout)
        self.assertEqual(report["preflight"]["failure"], "timeout")
        self.assertFalse(self.out.exists())

    def test_run_rejects_non_boolean_preflight_setting(self):
        self.approve()
        with self.config.open("a", encoding="utf-8") as config:
            config.write('\npreflight: "true"\n')
        report = self.call("run", NODE, expected=2)
        self.assertIn("preflight-config", report.stderr)
        self.assertFalse(self.out.exists())

    def test_failed_automatic_preflight_leaves_no_attempt_and_can_be_fixed(self):
        self.approve()
        with self.config.open("a", encoding="utf-8") as config:
            config.write("\npreflight: true\n")
        self.entrypoint.write_text('''import sys
from pathlib import Path
if '--preflight' in sys.argv:
    if not Path('dependency.ok').is_file():
        sys.exit('missing fixture dependency')
    out = Path(sys.argv[sys.argv.index('--out') + 1])
    (out / 'preflight.json').write_text('{"ok":true}')
else:
    Path('trained').touch()
    Path(sys.argv[-1], 'metrics.json').write_text('{"metrics":{"holdout.rmse":0.1}}')
''', encoding="utf-8")
        before = self.node_path.read_bytes()
        report = json.loads(self.call("run", NODE, expected=2).stdout)
        self.assertEqual(report["state"], "preflight_failed")
        self.assertIn("missing fixture dependency", report["preflight"]["run.err.log"])
        self.assertFalse(self.out.exists())
        self.assertFalse((self.root / "trained").exists())
        self.assertEqual(self.node_path.read_bytes(), before)
        self.assertEqual(self.recovery()["decision"]["completed"], 0)
        self.assertEqual(self.recovery()["decision"]["reserved"], 1)
        self.assertEqual(self.recovery()["decision"]["available"], 0)
        (self.root / "dependency.ok").touch()
        self.call("run", NODE)
        self.assertTrue((self.root / "trained").exists())

    def test_terminal_receipt_recovers_with_node_still_running(self):
        self.approve(failing_gate=True)
        (self.root / "src" / "new_code.py").write_text("VALUE = 42\n", encoding="utf-8")
        node_before, config_before = self.node_path.read_bytes(), self.config.read_bytes()
        git_dir = self.root / ".git"
        git_before = {path.relative_to(git_dir): path.read_bytes() for path in git_dir.rglob("*") if path.is_file()}
        self.call("run", NODE)
        self.assertEqual(self.node_path.read_bytes(), node_before)
        self.assertEqual(self.config.read_bytes(), config_before)
        self.assertEqual({path.relative_to(git_dir): path.read_bytes() for path in git_dir.rglob("*") if path.is_file()}, git_before)
        self.assertIn(b"src/new_code.py", (self.out / "patch.diff").read_bytes())
        report = self.recovery()
        self.assertEqual(report["decision"]["reserved"], 1)
        self.assertEqual(report["decision"]["available"], 0)
        state, = report["nodes"]
        self.assertEqual(state["state"], "ready_to_seal")
        self.assertEqual(state["failed_gates"], ["gate.rmse_budget"])
        self.assertEqual(state["outcome"], "done")
        existing = json.loads(self.call("run", NODE).stdout)
        self.assertEqual(existing["state"], "ready_to_seal")
        self.call("seal", NODE, expected=2)
        patch = json.loads(self.call("seal", NODE, "--include-patch").stdout)["record_patch"]
        self.assertEqual(set(patch), {"receipt"})
        shutil.rmtree(self.out)
        self.assertEqual(self.recovery()["nodes"][0]["state"], "ready_to_record")
        self.assertIn("published result already exists", self.call("run", NODE, expected=2).stderr)
        self.write_node(decision=DECISION_ID, **patch)
        subprocess.run([sys.executable, "-B", str(REPO_ROOT / "scripts/validate.py")], cwd=self.root,
                       check=True, capture_output=True, timeout=30)
        self.assertEqual(self.recovery()["nodes"][0]["state"], "recorded")
        self.assertEqual(read_input_receipt(self.root, {"node": NODE, **patch["receipt"]})["metrics"]["gate.rmse_budget"], 0)
        files = FileSnapshot()
        record, _, _ = files.yaml(self.node_path)
        self.assertEqual(files.node_view(self.directory, record)["status"], "done")
        published_patch = self.directory / "patch.diff"
        original_patch = published_patch.read_bytes()
        try:
            published_patch.write_bytes(original_patch[:-1] + b"!")
            self.assertFalse(any(f.rule == "execution-receipt" for f in scan(self.root, files=files)))
            self.assertTrue(any(f.rule == "execution-receipt" for f in scan(self.root)))
        finally:
            published_patch.write_bytes(original_patch)
        self.write_node(decision=DECISION_ID, metrics={"gate.rmse_budget": 1}, **patch)
        result = subprocess.run([sys.executable, "-B", str(REPO_ROOT / "scripts/validate.py")], cwd=self.root,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1)
        self.assertIn("execution-receipt", result.stdout)
        self.write_node(decision=DECISION_ID, **patch)
        published = self.directory / "receipt.json"
        published.write_bytes(published.read_bytes() + b"\n")
        self.assertEqual(self.recovery()["nodes"][0]["state"], "unknown")

    def test_receipt_distinguishes_active_and_interrupted_runner(self):
        self.approve()
        self.entrypoint.write_text('''import time
from pathlib import Path
deadline = time.monotonic() + 3
while not Path("child-stop").exists() and time.monotonic() < deadline:
    time.sleep(0.03)
''', encoding="utf-8")
        with subprocess.Popen(self.command("run", NODE, "--timeout", "5"), cwd=self.root,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
            try:
                deadline = time.monotonic() + 5
                while not self.receipt.exists() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.03)
                self.assertTrue(self.receipt.is_file())
                self.assertEqual(self.recovery()["nodes"][0]["state"], "running")
                proc.kill()
                proc.wait(timeout=5)
                self.assertEqual(self.recovery()["nodes"][0]["state"], "ready_to_run")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
                (self.root / "child-stop").touch()
                if sys.platform == "win32":
                    deadline = time.monotonic() + 5
                    log = self.out / "run.err.log"
                    while log.exists():
                        try:
                            log.unlink()
                        except PermissionError:
                            if time.monotonic() >= deadline:
                                raise
                            time.sleep(0.04)

    def test_metrics_bytes_drift_cannot_be_recorded(self):
        self.approve()
        self.call("run", NODE)
        (self.out / "metrics.json").write_text('{"metrics":{"gate.rmse_budget":0}}', encoding="utf-8")
        recovered = self.recovery()["nodes"][0]
        self.assertEqual(recovered["state"], "unknown")
        self.assertNotIn("record_patch", recovered)

    def test_technical_errors_stay_on_the_same_authorized_target(self):
        self.approve()
        self.entrypoint.write_text('''import sys
from pathlib import Path
Path(sys.argv[-1], "metrics.json").write_text('{"metrics":{"gate.shape":2}}')
''', encoding="utf-8")
        for _ in range(2):
            result = json.loads(self.call("run", NODE, expected=2).stdout)
            self.assertEqual(result["state"], "ready_to_run")
            report = self.recovery()
            self.assertEqual(report["decision"]["completed"], 0)
            self.assertEqual(report["decision"]["reserved"], 1)
            self.assertEqual(report["decision"]["available"], 0)
            self.assertEqual(report["nodes"][0]["state"], "ready_to_run")

        self.entrypoint.write_text('''import sys
from pathlib import Path
Path(sys.argv[-1], "metrics.json").write_text('{"metrics":{"holdout.rmse":9.0,"gate.shape":0}}')
''', encoding="utf-8")
        result = json.loads(self.call("run", NODE).stdout)
        self.assertEqual(result["state"], "ready_to_seal")
        self.assertEqual(result["failed_gates"], ["gate.shape"])
        self.assertFalse((self.out / "attempts").exists())
        receipt = json.loads(self.receipt.read_bytes())
        self.assertEqual(receipt["version"], 4)
        self.assertNotIn("attempt", receipt)

        sealed = json.loads(self.call("seal", NODE, "--include-patch").stdout)
        self.write_node(decision=DECISION_ID, **sealed["record_patch"])
        allowance = self.recovery()["decision"]
        self.assertEqual(allowance["completed"], 1)
        self.assertEqual(allowance["reserved"], 0)
        self.assertEqual(allowance["available"], 0)

    def test_git_checkout_and_viewer_use_only_published_facts(self):
        shutil.copyfile(REPO_ROOT / "experiments/.gitattributes", self.root / "experiments/.gitattributes")
        git(self.root, "config", "core.autocrlf", "true")
        self.approve()
        self.call("run", NODE)
        sealed = json.loads(self.call("seal", NODE).stdout)
        self.write_node(decision=DECISION_ID, **sealed["record_patch"])
        git(self.root, "add", "--", "experiments")
        git(self.root, "commit", "-m", "Publish receipt in fixture")
        with tempfile.TemporaryDirectory() as parent:
            checkout = Path(parent) / "checkout"
            git(self.root, "-c", "core.autocrlf=true", "clone", "--no-local", str(self.root), str(checkout))
            self.assertFalse((checkout / "runs").exists())
            validation = subprocess.run([sys.executable, "-B", str(REPO_ROOT / "scripts/validate.py")],
                                        cwd=checkout, capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(validation.returncode, 0, validation.stdout + validation.stderr)
            report = subprocess.run([*self.command("resume", "--json")], cwd=checkout,
                                    check=True, capture_output=True, timeout=30)
            self.assertEqual(json.loads(report.stdout)["nodes"][0]["state"], "recorded")
            probe = subprocess.run([
                sys.executable, "-B", "-c", "import sys; from pathlib import Path; "
                "sys.path.insert(0, sys.argv[1]); import viewer; "
                "node = viewer.scan_store(Path.cwd()).nodes[sys.argv[2]]; "
                "assert node.status == 'done' and node.primary_value is not None", str(SCRIPT.parent), NODE,
            ], cwd=checkout, capture_output=True, text=True, timeout=30)
            self.assertEqual(probe.returncode, 0, probe.stdout + probe.stderr)

    def test_declared_artifact_drift_cannot_be_sealed(self):
        self.approve()
        with self.config.open("a", encoding="utf-8") as config:
            config.write("\nreceipt_artifacts: [artifacts/predictions.txt]\n")
        source = self.entrypoint.read_text(encoding="utf-8").replace(
            '    print(f"synth run',
            '    (out / "artifacts").mkdir()\n'
            '    (out / "artifacts/predictions.txt").write_text("original", encoding="utf-8")\n'
            '    print(f"synth run',
        )
        self.entrypoint.write_text(source, encoding="utf-8")
        self.call("run", NODE)
        (self.out / "artifacts/predictions.txt").write_text("tampered", encoding="utf-8")
        self.assertIn("artifact contents differ", self.call("seal", NODE, "--include-patch", expected=2).stderr)
        self.assertFalse((self.directory / "receipt.json").exists())
        self.assertFalse((self.directory / "patch.diff").exists())

    def test_refuses_without_decision_or_remaining_allowance(self):
        self.approve()
        self.write_node(status="running")
        self.assertIn("valid Decision", self.call("run", NODE, expected=2).stderr)
        self.write_node(status="running", decision=DECISION_ID)
        second = self.root / "experiments" / "n002-other"
        second.mkdir()
        (second / "node.yaml").write_text("id: n002-other\nstatus: running\ndecision: d001-launch\n", encoding="utf-8")
        self.assertIn("Run Allowance exceeded", self.call("run", NODE, expected=2).stderr)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
