"""End-to-end contract smoke test (spec §11 acceptance, items 8–9).

Enacts a mini loop in a throwaway git repo: init + first commit → propose a
planned node → Decision d001 (extend, allowance 1) + BDP commit → execute the
contract subprocess → record the node (metrics copied in, canonical hashes) →
run the mandated validator (must exit 0) → a dangling-parent negative case
(must exit 1). The real store is never touched.

Run: .venv\\Scripts\\python.exe -m unittest discover -s tests -p test_contract_smoke.py -v
"""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATE = REPO_ROOT / "scripts" / "validate.py"
PY = sys.executable

ENTRYPOINT = '''\
import argparse, json, math, os, random, sys
from pathlib import Path
import yaml

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(int(cfg["seed"]))
    rows = Path(cfg["data"]["paths"][0]).read_text(encoding="utf-8").splitlines()[1:]
    ys = [float(r.split(",")[1]) for r in rows if r.strip()]
    mean = sum(ys) / len(ys)
    preds = [mean + rng.gauss(0, 0.01) for _ in ys]
    rmse = math.sqrt(sum((p - y) ** 2 for p, y in zip(preds, ys)) / len(ys))
    budget = float(cfg["hyperparams"]["rmse_budget"])
    metrics = {
        "holdout.rmse": round(rmse, 6),
        "holdout.n": len(ys),
        "gate.rmse_budget": 1 if rmse < budget else 0,
    }
    tmp = out / "metrics.json.tmp"
    tmp.write_text(json.dumps({"metrics": metrics}), encoding="utf-8")
    os.replace(tmp, out / "metrics.json")
    print(f"synth run seed={cfg['seed']} rmse={rmse:.6f}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
'''

CONFIG = """\
hypothesis: |
  A seeded mean predictor on the synthetic holdout establishes the contract floor. Expect rmse ~0.1.
parents: []
entrypoint: src/run_synth.py
seed: 17
data:
  paths:
    - data/synth.csv
hyperparams:
  seed_semantics: init
  rmse_budget: 0.5
primary_metric:
  name: holdout.rmse
  direction: minimize
"""

DECISION = """\
action: extend
targets:
  - n001-synth-baseline
allowance: 1
evidence: []
created_at: 2026-12-01T10:00:00Z
"""


def git(tmp: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=tmp, capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout.strip()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class ContractSmoke(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        git(self.tmp, "init", "-b", "main")
        git(self.tmp, "config", "user.email", "smoke@test.local")
        git(self.tmp, "config", "user.name", "Smoke Test")
        (self.tmp / "src").mkdir()
        (self.tmp / "src" / "run_synth.py").write_text(ENTRYPOINT, encoding="utf-8")
        (self.tmp / "data").mkdir()
        rows = ["x,y"] + [f"{i},{0.2 + (i % 5) * 0.01}" for i in range(20)]
        (self.tmp / "data" / "synth.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
        (self.tmp / ".gitignore").write_text("runs/\n__pycache__/\n", encoding="utf-8")
        for d in ("experiments", "comparisons", "decisions", "datasets"):
            (self.tmp / d).mkdir()
        git(self.tmp, "add", "-A")
        git(self.tmp, "commit", "-m", "init: skeleton + synthetic experiment code")

    def tearDown(self):
        self._tmp.cleanup()

    def test_mini_loop(self):
        tmp = self.tmp
        node_dir = tmp / "experiments" / "n001-synth-baseline"
        node_dir.mkdir(parents=True)
        (node_dir / "config.yaml").write_text(CONFIG, encoding="utf-8")
        (tmp / "decisions" / "d001-launch.yaml").write_text(DECISION, encoding="utf-8")
        git(tmp, "add", "-A")
        git(tmp, "commit", "-m", "BDP d001: extend n001-synth-baseline, allowance 1")
        anchor = git(tmp, "rev-parse", "HEAD")

        out_dir = tmp / "runs" / "n001-synth-baseline"
        r = subprocess.run(
            [PY, "src/run_synth.py", "--config", "experiments/n001-synth-baseline/config.yaml",
             "--out", "runs/n001-synth-baseline"],
            cwd=tmp, capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "run.log").write_text(r.stdout, encoding="utf-8")
        (out_dir / "run.err.log").write_text(r.stderr, encoding="utf-8")

        metrics_path = out_dir / "metrics.json"
        self.assertTrue(metrics_path.is_file())
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))["metrics"]
        for k, v in metrics.items():
            self.assertIsInstance(v, (int, float), k)
            self.assertTrue(math.isfinite(v), k)
        self.assertIn("holdout.rmse", metrics)
        self.assertIn("gate.rmse_budget", metrics)

        config_bytes = (node_dir / "config.yaml").read_bytes()
        config_hash = sha256_bytes(config_bytes)
        fingerprint = sha256_bytes(config_bytes + b"\x00" + anchor.encode("ascii") + b"\x00" + b"")
        metrics_yaml = "\n".join(f"  {k}: {v}" for k, v in metrics.items())
        node_yaml = f"""\
id: n001-synth-baseline
title: "Synthetic contract floor"
status: done
config_ref: config.yaml
config_hash: {config_hash}
code_ref:
  sha: {anchor}
  dirty: false
fingerprint: {fingerprint}
created_at: 2026-12-01T10:01:00Z
started_at: 2026-12-01T10:02:00Z
finished_at: 2026-12-01T10:03:00Z
out_dir: runs/n001-synth-baseline
decision: d001-launch
metrics:
{metrics_yaml}
analysis: |
  Supported. Contract floor established; gate passed. Smoke record — synthetic data only.
"""
        (node_dir / "node.yaml").write_text(node_yaml, encoding="utf-8")

        v = subprocess.run([PY, str(VALIDATE)], cwd=tmp, capture_output=True, text=True)
        self.assertEqual(v.returncode, 0, f"validator blocked a clean store:\n{v.stdout}\n{v.stderr}")

        bad = tmp / "experiments" / "n002-dangling"
        bad.mkdir()
        (bad / "config.yaml").write_text(
            CONFIG.replace("parents: []", "parents: [n999-nonexistent]"), encoding="utf-8")
        (bad / "node.yaml").write_text(
            "id: n002-dangling\ntitle: bad\nstatus: planned\nconfig_ref: config.yaml\n",
            encoding="utf-8")
        v2 = subprocess.run([PY, str(VALIDATE)], cwd=tmp, capture_output=True, text=True)
        self.assertEqual(v2.returncode, 1, "dangling parent must block")


if __name__ == "__main__":
    unittest.main()
