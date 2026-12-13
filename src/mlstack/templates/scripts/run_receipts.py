"""Read the published execution facts without consulting a run directory."""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path


NODE_ID = re.compile(r"n[0-9]+-[A-Za-z0-9][A-Za-z0-9._-]*\Z")
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
MAX_RECEIPT = 64 * 1024 * 1024
FACT_KEYS = frozenset({"config_hash", "code_ref", "fingerprint", "started_at", "finished_at",
                       "metrics", "out_dir", "env_snapshot"})


class ReceiptError(ValueError):
    pass


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def fingerprint(config_bytes: bytes, anchor: str, patch_bytes: bytes) -> str:
    """Canonical fingerprint: sha256(config + NUL + anchor + NUL + patch)."""
    sha = hashlib.sha256(config_bytes + b"\0" + anchor.encode("ascii") + b"\0")
    sha.update(patch_bytes)
    return sha.hexdigest()


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ReceiptError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def artifact_path(name):
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        raise ReceiptError("artifact paths must be relative POSIX paths")
    parts = name.split("/")
    if parts[0] != "artifacts" or len(parts) < 2 or any(part in {"", ".", ".."} for part in parts):
        raise ReceiptError(f"not an artifact path: {name!r}")
    return Path(*parts)


def _receipt_digest(ref):
    if not isinstance(ref, dict) or set(ref) != {"sha256"}:
        raise ReceiptError("receipt must be a mapping with only sha256")
    checksum = ref["sha256"]
    if not isinstance(checksum, str) or not SHA256.fullmatch(checksum):
        raise ReceiptError("receipt sha256 must be 64 lowercase hex digits")
    return checksum


def _read(path, files):
    return files.read_bytes(path) if files is not None else path.read_bytes()


def receipt_path(root, node_id, name="receipt.json"):
    root = Path(root).resolve()
    if not isinstance(node_id, str) or not NODE_ID.fullmatch(node_id):
        raise ReceiptError("invalid receipt node ID")
    path = root / "experiments" / node_id / name
    if path.resolve() != path:
        raise ReceiptError("receipt and its records cannot be redirected")
    return path


def terminal_receipt(blob, node_id, decision):
    if len(blob) > MAX_RECEIPT:
        raise ReceiptError("receipt exceeds its size limit")
    try:
        payload = json.loads(blob, object_pairs_hook=_unique_pairs)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ReceiptError(f"invalid receipt JSON: {exc}") from exc
    if (not isinstance(payload, dict) or payload.get("version") not in (1, 2, 3, 4)
            or payload.get("state") != "finished" or payload.get("node") != node_id
            or not isinstance(decision, str) or not decision or payload.get("decision") != decision):
        raise ReceiptError("expected a finished receipt for this node and Decision")
    if payload["version"] == 4 and "attempt" in payload:
        raise ReceiptError("version 4 receipts do not carry per-execution identifiers")
    required = {"exit_code", "failure", "config_sha256", "fingerprint", "patch_sha256", "metrics_sha256"}
    if not required.issubset(payload) or payload["version"] in (2, 3, 4) and "artifact_sha256" not in payload:
        raise ReceiptError("terminal receipt is missing execution fields")
    for field in ("config_sha256", "fingerprint", "patch_sha256", "metrics_sha256"):
        value = payload.get(field)
        if field in {"patch_sha256", "metrics_sha256"} and value is None:
            continue
        if not isinstance(value, str) or not SHA256.fullmatch(value):
            raise ReceiptError(f"invalid receipt {field}")
    anchor = payload.get("anchor")
    if not isinstance(anchor, str) or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", anchor):
        raise ReceiptError("invalid receipt code anchor")
    if any(not isinstance(payload.get(field), str) or not payload[field]
           for field in ("started_at", "finished_at")):
        raise ReceiptError("receipt lacks execution timestamps")
    failure = payload.get("failure")
    exit_code = payload.get("exit_code")
    values = payload.get("metrics")
    if not isinstance(values, dict) or (exit_code is not None and type(exit_code) is not int):
        raise ReceiptError("invalid receipt metrics or exit code")
    if failure is None:
        if type(exit_code) is not int or payload.get("metrics_sha256") is None:
            raise ReceiptError("successful receipt requires an exit code and metrics checksum")
        post_metrics_failure = payload.get("post_metrics_failure")
        if payload["version"] < 3 and exit_code != 0:
            raise ReceiptError("legacy successful receipt requires exit 0")
        if payload["version"] in (3, 4):
            if exit_code == 0 and post_metrics_failure is not None:
                raise ReceiptError("successful exit cannot carry a post-metrics failure")
            if exit_code != 0 and (not isinstance(post_metrics_failure, str) or not post_metrics_failure):
                raise ReceiptError("nonzero exit after metrics requires post_metrics_failure")
        for key, value in values.items():
            if (not key or any(not part for part in key.split(".")) or type(value) not in (int, float)
                    or isinstance(value, float) and not math.isfinite(value)
                    or key.startswith("gate.") and value not in (0, 1)):
                raise ReceiptError(f"invalid receipt metric: {key!r}")
    elif (payload["version"] >= 3 or not isinstance(failure, str) or not failure
          or values or payload.get("metrics_sha256") is not None):
        raise ReceiptError("failed terminal receipts are legacy-only and cannot claim successful metrics")
    artifacts = payload.setdefault("artifact_sha256", {})
    if not isinstance(artifacts, dict):
        raise ReceiptError("invalid receipt artifact map")
    for name, checksum in artifacts.items():
        artifact_path(name)
        if not isinstance(checksum, str) or not SHA256.fullmatch(checksum):
            raise ReceiptError(f"invalid receipt artifact checksum: {name}")
    return payload


def read_published(root, node_id, node, files=None):
    def checksum_at(path, blob):
        return files.sha256(path) if files is not None else digest(blob)

    checksum = _receipt_digest(node.get("receipt"))
    receipt = receipt_path(root, node_id)
    blob = _read(receipt, files)
    if checksum_at(receipt, blob) != checksum:
        raise ReceiptError("published receipt checksum does not match node reference")
    payload = terminal_receipt(blob, node_id, node.get("decision"))
    config = receipt_path(root, node_id, "config.yaml")
    config_bytes = _read(config, files)
    if checksum_at(config, config_bytes) != payload["config_sha256"]:
        raise ReceiptError("Frozen Config differs from published receipt")
    dirty = payload["patch_sha256"] is not None
    patch = receipt_path(root, node_id, "patch.diff")
    patch_bytes = _read(patch, files) if dirty else b""
    if dirty and checksum_at(patch, patch_bytes) != payload["patch_sha256"]:
        raise ReceiptError("code patch differs from published receipt")
    if not dirty and patch.exists():
        raise ReceiptError("unexpected patch for a clean published receipt")
    if files is not None:
        expected = files.fingerprint(config, payload["anchor"], patch if dirty else None)
    else:
        expected = fingerprint(config_bytes, payload["anchor"], patch_bytes)
    if expected != payload["fingerprint"]:
        raise ReceiptError("fingerprint differs from published receipt")
    return payload


def _check_node_shape(node_id, node):
    if FACT_KEYS.intersection(node) or "status" in node and node["status"] != "pruned":
        raise ReceiptError("receipt-backed node repeats execution facts in node.yaml (only pruned is an override)")
    if node.get("id") != node_id:
        raise ReceiptError("receipt-backed node ID differs from directory name")


def node_view(root, node_id, node, files=None):
    if "receipt" not in node:
        return node
    _check_node_shape(node_id, node)
    payload = read_published(root, node_id, node, files)
    dirty = payload["patch_sha256"] is not None
    code_ref = {"sha": payload["anchor"], "dirty": dirty}
    if dirty:
        code_ref["patch"] = "patch.diff"
    return {**node, "status": node.get("status", "failed" if payload["failure"] else "done"),
            "metrics": payload["metrics"], "code_ref": code_ref, "config_hash": payload["config_sha256"],
            "fingerprint": payload["fingerprint"], "started_at": payload["started_at"],
            "finished_at": payload["finished_at"], "out_dir": f"runs/{node_id}"}


def read_input_receipt(root, ref, files=None):
    if not isinstance(ref, dict) or set(ref) != {"node", "sha256"}:
        raise ReceiptError("input receipt must carry node and sha256")
    node_id = ref["node"]
    path = receipt_path(root, node_id, "node.yaml")
    if files is None:
        if __package__:
            from .validate import FileSnapshot
        else:
            from validate import FileSnapshot
        files = FileSnapshot()
    node, duplicates, error = files.yaml(path)
    if duplicates or error or not isinstance(node, dict) or node.get("receipt") != {"sha256": ref["sha256"]}:
        raise ReceiptError("input receipt pin does not match its producer node")
    _check_node_shape(node_id, node)
    payload = read_published(root, node_id, node, files)
    if payload["failure"] is not None:
        raise ReceiptError("input receipt producer did not complete successfully")
    return payload
