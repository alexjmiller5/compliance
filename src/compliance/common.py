"""Shared JSON and current-observation primitives; no source-specific policy."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import UTC, date, datetime
from pathlib import Path


def now() -> str:
    return datetime.now(UTC).isoformat()


def load_policy(path: Path) -> dict:
    """Policy is user state: one JSON object per domain under <config>/policy/."""
    if not Path(path).exists():
        raise ValueError(f"No policy at {path}; set one with `compliance policy set`")
    value = json.loads(Path(path).read_text())
    if not isinstance(value, dict):
        raise TypeError("Policy must be a JSON object")
    return value


def run_json(argv: list[str], timeout: int = 60) -> object:
    process = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    if process.returncode:
        # Upstream errors can echo credentials or record contents.
        raise RuntimeError(f"{Path(argv[0]).name} exited {process.returncode}; inspect its authentication/access separately")
    return json.loads(process.stdout)


def finding(rule, object_id, title, observed, proposed=None, requires_decision=True):
    return {"rule": rule, "object_id": str(object_id), "title": title,
            "observed": observed, "proposed": proposed, "requires_decision": requires_decision}


def atomic_json(path: Path, value: object):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(value, stream, ensure_ascii=False, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def save_snapshot(state_dir: Path, snapshot: dict) -> dict:
    domain = snapshot["domain"]
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", domain):
        raise ValueError("Invalid snapshot domain")
    status = snapshot.get("coverage", {}).get("status")
    if status not in {"complete", "partial", "unavailable"}:
        raise ValueError("Collector must specify complete, partial or unavailable coverage")
    path = Path(state_dir) / f"{domain}.json"
    result = {"schema_version": 1, "collected_at": now(), **snapshot, "stale": status != "complete"}
    for entry in result.get("findings", []):
        entry.setdefault("id", hashlib.sha256(f"{domain}\0{entry['rule']}\0{entry['object_id']}".encode()).hexdigest()[:20])
    if status != "complete" and path.exists():
        previous = json.loads(path.read_text())
        if previous.get("coverage", {}).get("status") == "complete":
            result = {**previous, "stale": True, "last_attempt": {
                "collected_at": result["collected_at"], "coverage": snapshot["coverage"],
                "item_count": len(snapshot.get("items", [])),
                "findings": snapshot.get("findings", [])}}
    atomic_json(path, result)
    return result


def apply_exceptions(domain: str, findings: list[dict], exceptions: list[dict]) -> list[dict]:
    today = datetime.now().astimezone().date().isoformat()
    allowed = set()
    for item in exceptions:
        if not item.get("reason") or item.get("domain") != domain:
            continue
        expiry = item.get("expires")
        if not expiry:
            continue  # Allowances are temporary; no expiry is not permission.
        date.fromisoformat(expiry)  # Invalid exception data is not permission.
        if expiry < today:
            continue
        allowed.add((item.get("rule"), item.get("object_id")))
    return [item for item in findings if (item["rule"], item["object_id"]) not in allowed]
