"""Opt-in contract smoke, execution receipts, and read-only recovery."""
from __future__ import annotations

import argparse
import errno
import json
import math
import os
import re
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from hashlib import file_digest, sha256
from pathlib import Path

if __package__:
    from .validate import (BLOCKING, FileSnapshot, _COMPONENT_KINDS, _IDENTITY_KINDS,
                           _fingerprint, _registry_id, external_temp, scan)
    from .run_receipts import (MAX_RECEIPT, artifact_path, node_view, read_published,
                               receipt_path, terminal_receipt)
else:
    from validate import (BLOCKING, FileSnapshot, _COMPONENT_KINDS, _IDENTITY_KINDS,
                          _fingerprint, _registry_id, external_temp, scan)
    from run_receipts import (MAX_RECEIPT, artifact_path, node_view, read_published,
                              receipt_path, terminal_receipt)


NODE_ID = re.compile(r"n[0-9]+-[A-Za-z0-9][A-Za-z0-9._-]*\Z")
DECISION_ID = re.compile(r"d([0-9]+)-[A-Za-z0-9][A-Za-z0-9._-]*\Z")
EXECUTED = {"done", "failed", "pruned"}
RECEIPT = "receipt.json"
MAX_JSON = 8 * 1024 * 1024
PREFLIGHT_TIMEOUT = 30
ADMISSION_TIMEOUT = 30
CODE_SNAPSHOT_PATHS = (
    ".",
    *(f":(top,glob,exclude)experiments/n[0-9]*-*/{name}"
      for name in ("node.yaml", "config.yaml", "receipt.json", "patch.diff")),
    *(f":(top,glob,exclude){directory}/*.yaml"
      for directory in ("comparisons", "decisions", "datasets")),
    ":(top,literal,exclude)PROJECT.md",
    ":(top,literal,exclude)conclusions.md",
)


class WorkflowError(Exception):
    pass


class Busy(WorkflowError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def digest(data):
    return sha256(data).hexdigest()


def local_path(root, name):
    path = Path(name)
    if path.anchor or not path.parts or ".." in path.parts:
        raise WorkflowError(f"expected a project-relative path: {name}")
    target = root / path
    if target.resolve() != target:
        raise WorkflowError(f"workflow paths cannot be redirected: {name}")
    return target


def record(files, path):
    data, duplicates, error = files.yaml(path)
    if duplicates or error or not isinstance(data, dict):
        raise WorkflowError(f"{path.name}: {error or 'expected a mapping without duplicate keys'}")
    return data


def interpreter(root, explicit):
    if explicit:
        path = Path(explicit)
        return str(root / path) if not path.is_absolute() and (len(path.parts) > 1 or (root / path).is_file()) else explicit
    relative = ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
    candidate = root / relative
    return str(candidate) if candidate.is_file() else sys.executable


def git(root, *args, extra_env=None, required=True):
    unset = {"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_NAMESPACE",
             "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX",
             "GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS"}
    env = {key: value for key, value in os.environ.items() if key.upper() not in unset}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    env.update(extra_env or {})
    result = subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, timeout=120)
    if required and result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise WorkflowError(f"git {args[0]}: {detail or f'exit {result.returncode}'}")
    return result


def snapshot(root):
    """Capture execution files, including untracked ones, without the store ledger."""
    anchor = git(root, "rev-parse", "--verify", "HEAD^{commit}").stdout.decode("ascii").strip()
    if not git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all",
               "--", *CODE_SNAPSHOT_PATHS).stdout:
        return anchor, b""
    objects = git(root, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    with external_temp(root, "mlstack-snapshot-") as directory:
        temporary = Path(directory)
        (temporary / "objects/info").mkdir(parents=True)
        (temporary / "objects/info/alternates").write_bytes(objects.stdout.rstrip(b"\r\n") + b"\n")
        env = {"GIT_INDEX_FILE": str(temporary / "index"),
               "GIT_OBJECT_DIRECTORY": str(temporary / "objects")}
        options = ("-c", f"core.hooksPath={temporary / 'no-hooks'}", "-c", "core.splitIndex=false",
                   "-c", "core.fsmonitor=false", "-c", "core.sparseCheckout=false")
        git(root, *options, "read-tree", anchor, extra_env=env)
        git(root, *options, "add", "--all", "--", *CODE_SNAPSHOT_PATHS, extra_env=env)
        patch = git(root, *options, "diff", "--cached", "--binary", "--no-ext-diff", "--no-textconv",
                    "--no-color", "--src-prefix=a/", "--dst-prefix=b/", anchor, "--",
                    *CODE_SNAPSHOT_PATHS, extra_env=env)
    return anchor, patch.stdout


@contextmanager
def lock(path, *, create=True):
    with path.open("ab+" if create else "r+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                raise
            raise Busy("another workflow process holds the execution lock") from exc
        yield


@contextmanager
def admission_lock(path):
    deadline = time.monotonic() + ADMISSION_TIMEOUT
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(lock(path))
                break
            except Busy as exc:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise Busy("timed out waiting for run admission") from exc
                time.sleep(min(remaining, 0.05))
        yield


def active(path):
    try:
        with lock(path, create=False):
            return False
    except Busy:
        return True
    except OSError:
        return False


def atomic_receipt(path, receipt):
    temporary = path.with_suffix(".tmp")
    with temporary.open("x", encoding="utf-8", newline="\n") as stream:
        print(json.dumps(receipt, ensure_ascii=True, allow_nan=False, indent=2), file=stream)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise WorkflowError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def read_json(path, label, maximum=MAX_JSON):
    if path.is_symlink():
        raise WorkflowError(f"{label} cannot be redirected")
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise WorkflowError(f"{label} exceeds its size limit")
    return json.loads(raw, object_pairs_hook=unique_keys), digest(raw)


def metrics(path):
    payload, checksum = read_json(path, "metrics.json")
    values = payload.get("metrics") if isinstance(payload, dict) else None
    if not isinstance(values, dict):
        raise WorkflowError("metrics.json must contain a metrics mapping")
    for key, value in values.items():
        if not key or any(not part for part in key.split(".")):
            raise WorkflowError(f"invalid metric key: {key!r}")
        if type(value) not in {int, float} or (isinstance(value, float) and not math.isfinite(value)):
            raise WorkflowError(f"metric {key!r} must be a finite number")
        if key.startswith("gate.") and value not in {0, 1}:
            raise WorkflowError(f"Gate {key!r} must be 0 or 1")
    return values, checksum


def contract_paths(root, config, files):
    value = record(files, config).get("entrypoint")
    if not isinstance(value, str):
        raise WorkflowError("config must declare an entrypoint")
    entrypoint = local_path(root, value)
    if not entrypoint.is_file():
        raise WorkflowError(f"entrypoint not found: {value}")
    return entrypoint


def verify_dataset(root, settings, *, all_data=False, required=False):
    data = settings.get("data")
    if not isinstance(data, dict):
        raise WorkflowError("config.data must be a mapping")
    dataset = data.get("dataset")
    if dataset is None and not required:
        return None
    if not isinstance(dataset, str) or not dataset.strip() or any(char in dataset for char in "/\\:"):
        raise WorkflowError("config.data.dataset must name a Dataset Version")
    manifest = record(FileSnapshot(), local_path(root, f"datasets/{dataset}.yaml"))
    components = manifest.get("components")
    if _registry_id(dataset, manifest) != dataset or not isinstance(components, list):
        raise WorkflowError(f"{dataset}: invalid Dataset Version manifest")

    verified, skipped = [], []
    for component in components:
        if not isinstance(component, dict):
            raise WorkflowError(f"{dataset}: expected a component mapping")
        path, kind = component.get("path"), component.get("kind")
        if not isinstance(path, str) or not path.strip() or not isinstance(kind, str) or kind not in _COMPONENT_KINDS:
            raise WorkflowError(f"{dataset}: each component needs a path and a valid kind")
        if not all_data and kind not in _IDENTITY_KINDS:
            skipped.append(path)
            continue
        expected = component.get("sha256")
        if not isinstance(expected, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", expected):
            raise WorkflowError(f"{dataset}: {path}: expected a 64-digit SHA256 pin")
        if ":" in path:
            raise WorkflowError(f"{dataset}: {path}: expected a project-relative file path")
        try:
            target = local_path(root, path)
            if not target.is_file():
                raise WorkflowError("expected a regular file")
            with target.open("rb") as stream:
                actual = file_digest(stream, "sha256").hexdigest()
        except (OSError, ValueError, WorkflowError) as exc:
            raise WorkflowError(f"{dataset}: {path}: cannot verify component: {exc}") from exc
        if actual != expected.lower():
            raise WorkflowError(f"{dataset}: {path}: SHA256 mismatch; restore the registered bytes or register a new Dataset Version")
        verified.append(path)
    return {"dataset": dataset, "verified": verified, "skipped": skipped}


def launch_contract(root, python, entrypoint, config, out, timeout, *, preflight=False):
    result = {"exit_code": None, "failure": None}
    output = out.relative_to(root) if out.is_relative_to(root) else out
    command = [python, str(entrypoint.relative_to(root)), "--config", str(config.relative_to(root)),
               "--out", str(output)]
    if preflight:
        command.append("--preflight")
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    python_path = os.environ.get("PYTHONPATH")
    env["PYTHONPATH"] = os.pathsep.join((str(root), python_path)) if python_path else str(root)
    try:
        with (out / "run.log").open("xb") as stdout, (out / "run.err.log").open("xb") as stderr:
            proc = subprocess.run(command, cwd=root, stdout=stdout, stderr=stderr, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        result["failure"] = "timeout"
    except OSError as exc:
        result["failure"] = f"could not execute contract: {exc.strerror or type(exc).__name__}"
    else:
        result["exit_code"] = proc.returncode
        if proc.returncode:
            result["failure"] = "nonzero_exit"
    return result


def contract(root, python, entrypoint, config, out, timeout):
    result = launch_contract(root, python, entrypoint, config, out, timeout)
    result.update(metrics={}, metrics_sha256=None)
    if result["failure"] is None:
        try:
            result["metrics"], result["metrics_sha256"] = metrics(out / "metrics.json")
        except OSError as exc:
            result["failure"] = f"unreadable metrics.json: {exc.strerror or type(exc).__name__}"
        except (ValueError, RecursionError, WorkflowError) as exc:
            result["failure"] = f"invalid metrics.json: {exc}"
    return result


def contract_preflight(root, python, entrypoint, config, out, timeout):
    result = launch_contract(root, python, entrypoint, config, out, timeout, preflight=True)
    if result["failure"] is None:
        try:
            if (out / "metrics.json").exists():
                raise WorkflowError("preflight must not write training metrics.json")
            marker, _ = read_json(out / "preflight.json", "preflight.json", maximum=4096)
            if not isinstance(marker, dict) or set(marker) != {"ok"} or marker["ok"] is not True:
                raise WorkflowError('preflight.json must contain {"ok": true}')
        except OSError as exc:
            result["failure"] = f"unreadable preflight.json: {exc.strerror or type(exc).__name__}"
        except (ValueError, RecursionError, WorkflowError) as exc:
            result["failure"] = f"invalid preflight result: {exc}"
    return dict(result, ok=result["failure"] is None)


def preview(root, python, entrypoint, config, timeout, *, preflight=False):
    prefix = "mlstack-preflight-" if preflight else "mlstack-smoke-"
    with external_temp(root, prefix) as directory:
        out = Path(directory).resolve() / "out"
        out.mkdir()
        execute = contract_preflight if preflight else contract
        result = execute(root, python, entrypoint, config, out, timeout)
        if preflight or result["failure"] is not None:
            for name in ("run.err.log", "run.log"):
                path = out / name
                if path.is_file():
                    with path.open("rb") as stream:
                        stream.seek(max(0, path.stat().st_size - 2048))
                        detail = stream.read(2048).decode("utf-8", errors="replace").strip()
                    if detail:
                        result[name] = detail
    return result


def doctor(root, args):
    if args.verify_data is not None:
        config = local_path(root, args.verify_data)
        print_json(verify_dataset(root, record(FileSnapshot(), config), all_data=args.all_data, required=True))
        return 0
    if args.all_data:
        raise WorkflowError("doctor --all-data requires --verify-data")
    config = local_path(root, args.preflight if args.preflight is not None else args.smoke)
    entrypoint = contract_paths(root, config, FileSnapshot())
    result = preview(root, interpreter(root, args.python), entrypoint, config, args.timeout,
                     preflight=args.preflight is not None)
    print_json(result)
    return 1 if result["failure"] else 0


def latest_decision(root, files):
    choices = []
    for path in files.paths(local_path(root, "decisions"), "*.yaml"):
        match = DECISION_ID.fullmatch(path.stem)
        if match:
            choices.append((int(match[1]), path))
    if not choices:
        return None, None
    number, path = max(choices)
    if sum(sequence == number for sequence, _ in choices) != 1:
        raise WorkflowError("latest Decision sequence is ambiguous")
    return path.stem, record(files, local_path(root, f"decisions/{path.name}"))


def load_nodes(root, files):
    nodes = {}
    for directory in files.paths(local_path(root, "experiments"), "*", directories=True):
        if NODE_ID.fullmatch(directory.name):
            try:
                node = record(files, local_path(root, f"experiments/{directory.name}/node.yaml"))
                if node.get("id") != directory.name:
                    raise WorkflowError("record ID does not match its directory")
            except WorkflowError as exc:
                node = {"_error": str(exc)}
            nodes[directory.name] = node
    return nodes


def run_allowance(root, decision_id, decision, nodes):
    if decision_id is None:
        return None
    granted = decision.get("allowance")
    if type(granted) is not int or granted < 1:
        raise WorkflowError("latest Decision does not grant a valid Run Allowance")
    statuses = []
    for node_id, node in nodes.items():
        if node.get("decision") != decision_id:
            continue
        try:
            statuses.append(node_view(root, node_id, node).get("status"))
        except (OSError, ValueError):
            statuses.append("running")
    used = sum(status in EXECUTED for status in statuses if isinstance(status, str))
    reserved = statuses.count("running")
    return {"id": decision_id, "action": decision.get("action"), "granted": granted,
            "used": used, "reserved": reserved, "remaining": granted - used,
            "unreserved": granted - used - reserved}


def authorize_run(root, node_id):
    files = FileSnapshot()
    decision_id, decision = latest_decision(root, files)
    nodes = load_nodes(root, files)
    node = nodes.get(node_id, {})
    if node.get("status") != "running":
        raise WorkflowError("expected an approved node already recorded as running")
    if decision_id is None or node.get("decision") != decision_id:
        raise WorkflowError("the running node must reference the latest Decision")
    targets = decision.get("targets")
    if decision.get("action") not in ("extend", "merge") or not isinstance(targets, list) or node_id not in targets:
        raise WorkflowError("the latest Decision must explicitly authorize this node")
    if node.get("out_dir", f"runs/{node_id}") != f"runs/{node_id}":
        raise WorkflowError("node out_dir must be its canonical runs/<node-id> path")
    if run_allowance(root, decision_id, decision, nodes)["unreserved"] < 0:
        raise WorkflowError("Run Allowance exhausted (including reserved running nodes)")
    for other_id, other in nodes.items():
        if other_id != node_id and other.get("status") == "running":
            previous_output = local_path(root, f"runs/{other_id}")
            if previous_output.exists() or receipt_path(root, other_id).exists():
                other_state = run_state(root, other_id, other)["state"]
                if (other.get("decision") != decision_id
                        or other_state not in {"running", "ready_to_seal", "ready_to_record"}):
                    raise WorkflowError(f"reconcile running node {other_id} with resume before executing another node")
    blocking = [finding for finding in scan(root, files=files) if finding.severity == BLOCKING]
    if blocking:
        first = blocking[0]
        raise WorkflowError(f"store has blocking Findings; run validate.py ({first.record_id}: {first.rule})")
    config = local_path(root, f"experiments/{node_id}/config.yaml")
    settings = record(files, config)
    for parent in settings.get("parents") or []:
        state = run_state(root, parent, nodes[parent])["state"]
        if state not in {"recorded", "no_receipt"}:
            raise WorkflowError(f"parent {parent} needs receipt reconciliation before running")
        gate_values = node_view(root, parent, nodes[parent], files).get("metrics") or {}
        if any(key.startswith("gate.") and value == 0 for key, value in gate_values.items()):
            override = decision.get("override")
            if not isinstance(override, str) or not override.strip() or nodes[parent].get("decision") == decision_id:
                raise WorkflowError(f"failed Gate on {parent}; return to a Branch Decision Point")
    return (decision_id, config, contract_paths(root, config, files), files.read_bytes(config),
            settings)


def artifact_checksums(out, names):
    checksums = {}
    for name in names:
        path = local_path(out, artifact_path(name).as_posix())
        try:
            with path.open("rb") as stream:
                checksums[name] = file_digest(stream, "sha256").hexdigest()
        except OSError as exc:
            raise WorkflowError(f"unreadable artifact {name}: {exc.strerror or type(exc).__name__}") from exc
    return checksums


def run(root, args):
    node_id = args.node
    if not NODE_ID.fullmatch(node_id):
        raise WorkflowError("invalid Experiment Node ID")
    top = git(root, "rev-parse", "--show-toplevel").stdout.decode("utf-8").strip()
    if Path(top).resolve() != root:
        raise WorkflowError("run must target the root of the Git repository")
    relative = f"runs/{node_id}"
    out = local_path(root, relative)
    sealed = receipt_path(root, node_id)
    if out.exists() or sealed.exists():
        raise WorkflowError("run output or sealed receipt already exists; use resume, never rerun this node")
    lock_path = "runs/.mlstack.lock"
    tracked = git(root, "ls-files", "-z", "--", relative, lock_path)
    ignored = all(git(root, "check-ignore", "-q", path, required=False).returncode == 0
                  for path in (relative + "/", lock_path))
    if tracked.stdout or not ignored:
        raise WorkflowError("run directory and workflow lock must be gitignored and untracked")
    out.parent.mkdir(exist_ok=True)
    admission = local_path(root, lock_path)
    python = interpreter(root, args.python)
    checked = None
    checked_inputs = None
    with ExitStack() as attempt:
        while True:
            with admission_lock(admission):
                if out.exists() or sealed.exists():
                    raise WorkflowError("run output or sealed receipt already exists; use resume, never rerun this node")
                decision, config, entrypoint, config_bytes, settings = authorize_run(root, node_id)
                artifacts = settings.get("receipt_artifacts", [])
                use_preflight = settings.get("preflight", False)
                inputs = decision, config_bytes
                if checked_inputs is not None and inputs != checked_inputs:
                    raise WorkflowError("Decision or Frozen Config changed during execution preflight")
                if not use_preflight or checked_inputs is not None:
                    verify_dataset(root, settings, all_data=args.all_data, required=args.all_data)
                    anchor, patch = snapshot(root)
                    if config.read_bytes() != config_bytes:
                        raise WorkflowError("Frozen Config changed during execution preflight")
                    out.mkdir()
                    attempt.enter_context(lock(out / ".active"))
                    if patch:
                        (out / "patch.diff").write_bytes(patch)
                    receipt = {"version": 2, "node": node_id, "decision": decision, "state": "running",
                               "started_at": now(), "anchor": anchor, "config_sha256": digest(config_bytes),
                               "patch_sha256": digest(patch) if patch else None,
                               "fingerprint": _fingerprint(config_bytes, anchor, patch)}
                    atomic_receipt(out / RECEIPT, receipt)
                    break
            checked = preview(root, python, entrypoint, config, args.preflight_timeout, preflight=True)
            if not checked["ok"]:
                print_json({"id": node_id, "state": "preflight_failed", "preflight": checked})
                return 2
            checked_inputs = inputs
        receipt.update(contract(root, python, entrypoint, config, out, args.timeout))
        receipt["artifact_sha256"] = {}
        if receipt["failure"] is None:
            try:
                receipt["artifact_sha256"] = artifact_checksums(out, artifacts)
            except (OSError, ValueError, WorkflowError) as exc:
                receipt.update(failure=f"invalid receipt artifact: {exc}", metrics={}, metrics_sha256=None)
        receipt.update(state="finished", finished_at=now())
        atomic_receipt(out / RECEIPT, receipt)
    state = run_state(root, node_id, {"status": "running", "decision": decision})
    if checked is not None:
        state["preflight"] = checked
    print_json(state)
    if state["state"] != "ready_to_seal":
        return 2
    return 1 if receipt["failure"] else 0


def run_state(root, node_id, node):
    status = node.get("status")
    result = {"id": node_id, "node_status": status}
    if "_error" in node:
        return dict(result, state="unknown", reason=node["_error"])
    try:
        published = receipt_path(root, node_id)
        if "receipt" in node:
            files = FileSnapshot()
            effective = node_view(root, node_id, node, files)
            receipt = read_published(root, node_id, node, files)
            return dict(result, state="recorded", node_status=effective["status"],
                        receipt=f"experiments/{node_id}/{RECEIPT}", exit_code=receipt["exit_code"],
                        failure=receipt["failure"], failed_gates=failed_gates(receipt))
        if status == "running" and published.is_file():
            ref = {"sha256": digest(published.read_bytes())}
            receipt = read_published(root, node_id, {**node, "receipt": ref})
            return dict(result, state="ready_to_record", receipt=f"experiments/{node_id}/{RECEIPT}",
                        record_patch={"receipt": ref}, remove_fields=["status", *(["out_dir"] if "out_dir" in node else [])],
                        exit_code=receipt["exit_code"], failure=receipt["failure"], failed_gates=failed_gates(receipt))
        out = local_path(root, f"runs/{node_id}")
        path = local_path(root, f"runs/{node_id}/{RECEIPT}")
        if not path.is_file():
            pending = status == "running" or (out.exists() and status not in tuple(EXECUTED))
            return dict(result, state="unknown" if pending else "no_receipt",
                        **({"reason": "no receipt; inspect the existing state before retrying"} if pending else {}))
        receipt, _ = read_json(path, "receipt.json", maximum=MAX_RECEIPT)
        result["receipt"] = f"runs/{node_id}/{RECEIPT}"
        if (not isinstance(receipt, dict) or receipt.get("version") not in (1, 2) or receipt.get("node") != node_id
                or receipt.get("decision") != node.get("decision")):
            raise WorkflowError("receipt does not match this node and Decision")
        if receipt.get("state") == "running":
            if status == "running" and active(local_path(root, f"runs/{node_id}/.active")):
                return dict(result, state="running")
            receipt, _ = read_json(path, "receipt.json", maximum=MAX_RECEIPT)
            if isinstance(receipt, dict) and receipt.get("state") == "running":
                raise WorkflowError("no live runner and no final receipt; do not rerun")
        if not isinstance(receipt, dict) or receipt.get("state") != "finished":
            raise WorkflowError("unrecognized receipt state")
        receipt = terminal_receipt(path.read_bytes(), node_id, node.get("decision"))
        config = local_path(root, f"experiments/{node_id}/config.yaml").read_bytes()
        if digest(config) != receipt["config_sha256"]:
            raise WorkflowError("Frozen Config differs from the execution receipt")
        anchor = receipt["anchor"]
        if not isinstance(anchor, str) or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", anchor):
            raise WorkflowError("invalid code anchor in receipt")
        patch = b""
        if receipt["patch_sha256"] is not None:
            patch = local_path(root, f"runs/{node_id}/patch.diff").read_bytes()
            if digest(patch) != receipt["patch_sha256"]:
                raise WorkflowError("code patch differs from the execution receipt")
        if _fingerprint(config, anchor, patch) != receipt["fingerprint"]:
            raise WorkflowError("fingerprint differs from the execution receipt")
        failure, exit_code = receipt["failure"], receipt["exit_code"]
        if failure is None:
            values, checksum = metrics(local_path(root, f"runs/{node_id}/metrics.json"))
            if exit_code != 0 or checksum != receipt["metrics_sha256"] or values != receipt["metrics"]:
                raise WorkflowError("metrics or exit status differs from the execution receipt")
        elif isinstance(failure, str) and failure:
            values = {}
        else:
            raise WorkflowError("unrecognized failure in receipt")
        fields = {"status": "done" if failure is None else "failed", "config_ref": "config.yaml",
                  "config_hash": receipt["config_sha256"], "code_ref": {"sha": anchor, "dirty": bool(patch)},
                  "fingerprint": receipt["fingerprint"], "started_at": receipt["started_at"],
                  "finished_at": receipt["finished_at"], "decision": receipt["decision"],
                  "out_dir": f"runs/{node_id}", "metrics": values}
        result.update(exit_code=exit_code, failure=failure,
                      failed_gates=sorted(key for key, value in values.items() if key.startswith("gate.") and value == 0))
        if patch:
            fields["code_ref"]["patch"] = "patch.diff"
            result["patch_copy"] = {"from": f"runs/{node_id}/patch.diff", "to": f"experiments/{node_id}/patch.diff"}
        if status == "running":
            if receipt["version"] == 2:
                return dict(result, state="ready_to_seal", outcome=fields["status"])
            return dict(result, state="ready_to_record", record_patch=fields)
        if isinstance(status, str) and status in EXECUTED:
            matches = (status == fields["status"] or status == "pruned") and all(
                node.get(key) == fields[key] for key in ("config_hash", "code_ref", "fingerprint", "metrics"))
            if matches and patch:
                copy = local_path(root, f"experiments/{node_id}/patch.diff")
                matches = copy.is_file() and copy.read_bytes() == patch
            return dict(result, state="recorded" if matches else "record_mismatch",
                        **({"record_patch": fields} if not matches else {}))
        raise WorkflowError("terminal receipt exists for a node that is not running or executed")
    except (KeyError, OSError, ValueError, RecursionError, WorkflowError) as exc:
        return dict(result, state="unknown", reason=str(exc))


def failed_gates(receipt):
    return sorted(key for key, value in receipt["metrics"].items() if key.startswith("gate.") and value == 0)


def publish_file(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise WorkflowError(f"refusing to replace published {path.name}")
        return
    temporary = path.with_name(f".{path.name}.seal-tmp")
    with temporary.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.link(temporary, path)
    finally:
        temporary.unlink()


def seal(root, args):
    node_id = args.node
    directory = receipt_path(root, node_id).parent
    node = record(FileSnapshot(), directory / "node.yaml")
    if node.get("id") != node_id or node.get("status") != "running" or "receipt" in node:
        raise WorkflowError("seal expects an unrecorded running node")
    out = local_path(root, f"runs/{node_id}")
    serialized = local_path(root, f"runs/{node_id}/{RECEIPT}")
    published = receipt_path(root, node_id)
    if not published.exists():
        with lock(local_path(root, f"runs/{node_id}/.active"), create=False):
            state = run_state(root, node_id, node)
            if state["state"] not in ("ready_to_seal", "ready_to_record"):
                raise WorkflowError(state.get("reason", "no verified finished receipt"))
            blob = serialized.read_bytes()
            receipt = terminal_receipt(blob, node_id, node.get("decision"))
            if artifact_checksums(out, receipt["artifact_sha256"]) != receipt["artifact_sha256"]:
                raise WorkflowError("artifact contents differ from receipt")
            if receipt["patch_sha256"] is not None:
                if not args.include_patch:
                    raise WorkflowError("review runs/<node>/patch.diff for private material, then pass --include-patch")
                patch = local_path(root, f"runs/{node_id}/patch.diff").read_bytes()
                if digest(patch) != receipt["patch_sha256"]:
                    raise WorkflowError("code patch differs from receipt")
                publish_file(receipt_path(root, node_id, "patch.diff"), patch)
            publish_file(published, blob)
    state = run_state(root, node_id, node)
    if state["state"] != "ready_to_record":
        raise WorkflowError(state.get("reason", "could not verify published receipt"))
    print_json(state)
    return 0


def resume(root, args):
    files = FileSnapshot()
    nodes = load_nodes(root, files)
    decision_id, decision = latest_decision(root, files)
    if args.node is not None and args.node not in nodes:
        raise WorkflowError(f"unknown Experiment Node: {args.node}")
    states = [run_state(root, node_id, node) for node_id, node in nodes.items()
              if args.node is None or args.node == node_id]
    report = {"version": 1, "decision": run_allowance(root, decision_id, decision, nodes), "nodes": states}
    if args.json:
        print_json(report)
    else:
        print(f"Latest Decision: {decision_id or '(none)'}")
        for state in states:
            print(f"{state['id']}: {state['state']}" + (f" — {state['reason']}" if "reason" in state else ""))
        print("Use --json for Run Allowance, receipt details, and suggested record patches.")
    return 0


def print_json(value):
    print(json.dumps(value, ensure_ascii=True, allow_nan=False, indent=2))


def timeout_seconds(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("timeout must be a positive number of seconds")
    return seconds


def add_commands(subparsers):
    smoke = subparsers.add_parser("doctor", help="check data pins or test a trusted contract outside the Experiment Tree")
    mode = smoke.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", metavar="CONFIG", help="check setup without fitting")
    mode.add_argument("--smoke", metavar="CONFIG", help="run a cheap test config end to end")
    mode.add_argument("--verify-data", metavar="CONFIG", help="verify its Dataset Version without running the entrypoint")
    smoke.add_argument("--timeout", type=timeout_seconds, default=PREFLIGHT_TIMEOUT)
    execute = subparsers.add_parser("run", help="execute an approved running node and record a local receipt")
    execute.add_argument("node")
    execute.add_argument("--timeout", type=timeout_seconds)
    execute.add_argument("--preflight-timeout", type=timeout_seconds, default=PREFLIGHT_TIMEOUT,
                         help="seconds for an opted-in preflight (default: 30)")
    for parser in (smoke, execute):
        parser.add_argument("--python", help="project interpreter (default: .venv, then current Python)")
        parser.add_argument("--all-data", action="store_true", help="verify all registered dataset components, including large files")
    recovery = subparsers.add_parser("resume", help="inspect receipts; never execute or write records")
    recovery.add_argument("node", nargs="?")
    recovery.add_argument("--json", action="store_true")
    archive = subparsers.add_parser("seal", help="publish verified run facts without editing node YAML")
    archive.add_argument("node")
    archive.add_argument("--include-patch", action="store_true", help="publish the reviewed dirty Git patch")


def dispatch(args):
    try:
        return {"doctor": doctor, "run": run, "resume": resume, "seal": seal}[args.command](Path.cwd().resolve(), args)
    except (OSError, ValueError, subprocess.SubprocessError, WorkflowError) as exc:
        if args.command == "resume" and args.json:
            print_json({"version": 1, "error": str(exc)})
        else:
            print(f"{args.command}: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted; inspect receipts with resume, do not rerun automatically", file=sys.stderr)
        return 130


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_commands(parser.add_subparsers(dest="command", required=True))
    return dispatch(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
