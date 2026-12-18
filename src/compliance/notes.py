"""Collect Notes metadata, read complete individual notes and remove reviewed notes by ID."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from .common import finding, load_policy, run_json


def bridge(action: str, payload: dict | None = None):
    return run_json(["osascript", "-l", "JavaScript", str(Path(__file__).with_suffix(".jxa")),
                     action, json.dumps(payload or {})], timeout=120)


def collect(policy: dict, **options) -> dict:
    raw = options.get("inventory")
    if raw is None:
        raw = bridge("scan")
    errors = list(raw.get("errors", []))
    accounts = raw.get("accounts", [])
    if not accounts and not errors:
        errors.append({"error": "No Notes accounts were available to verify"})
    items, findings = [], []
    removed_folders = set(policy.get("deleted_folder_names", []))
    allowed_folders = set(policy.get("allowed_folders", []))
    baseline = str(policy.get("allowed_folder_baseline", ""))
    allowed_notes = set(policy.get("allowed_notes", []))
    for account in accounts:
        for record in account.get("notes", []):
            if record.get("folder_name") in removed_folders:
                continue
            item = {key: record[key] for key in ("id", "title", "created_at", "modified_at", "locked", "folder_id", "folder_name", "error") if key in record}
            item["account_id"] = account["id"]
            items.append(item)
            if re.search(r"(?<![\w#])#keep(?![\w-])", item.get("title") or "", re.IGNORECASE):
                continue
            if item.get("error") or item.get("locked") is None:
                errors.append({"note_id": item["id"], "error": "Note metadata is incomplete"})
                rule, title = "note.unverified", "Note requires a readable refresh"
            elif item.get("folder_name") in allowed_folders:
                if item["id"] in allowed_notes or (baseline and str(item.get("created_at", ""))[:10] <= baseline):
                    continue
                findings.append(finding("note.new_in_allowed_folder", item["id"],
                                        f"New note in allowed folder {item['folder_name']}", item.get("title"),
                                        "Read it; if it fits the folder's pattern add its ID to allowed_notes in the notes policy, otherwise remove after approval"))
                continue
            elif item["locked"]:
                rule, title = "note.locked", "Protected note needs the user's decision"
            else:
                rule, title = "note.present", "Notes inbox contains a live note"
            findings.append(finding(rule, item["id"], title, item.get("title"),
                                    "Read full content, triage every fragment, then remove after approval"))
    return {"domain": "notes", "items": items, "findings": findings,
            "coverage": {"status": "partial" if errors and accounts else "unavailable" if errors else "complete",
                         "errors": errors, "accounts": [{"id": a["id"], "name": a.get("name")} for a in accounts]}}


def content_receipt(note: dict) -> str:
    value = {key: note.get(key) for key in ("id", "modified_at", "plaintext", "html", "attachments", "locked")}
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def check_deletion(note: dict, expected_receipt: str, *, approved: bool, deleted_folders=()):
    if not approved:
        raise ValueError("Per-note approval is required after all fragments and attachments are handled")
    if note.get("locked") or note.get("error"):
        raise ValueError("Unreadable note cannot be deleted")
    if note.get("folder_name") in deleted_folders:
        raise ValueError("Note is already deleted; deleting it again is permanent")
    if content_receipt(note) != expected_receipt:
        raise ValueError("Note changed since review; refresh the full note and obtain a new decision")


def main(argv=None, policy_path: Path | None = None):
    parser = argparse.ArgumentParser(prog="compliance notes", description=__doc__)
    parser.add_argument("action", choices=["scan", "read", "delete"])
    parser.add_argument("--policy", type=Path, default=policy_path)
    parser.add_argument("--id")
    parser.add_argument("--receipt")
    parser.add_argument("--approved", action="store_true", help="Use only after per-note approval and disposition of every fragment/attachment")
    args = parser.parse_args(argv)
    if args.action == "scan":
        result = collect(load_policy(args.policy))
    else:
        if not args.id:
            parser.error("--id is required")
        note = bridge("read", {"id": args.id})
        if args.action == "read":
            result = {**note, "receipt": content_receipt(note)}
        else:
            deleted_folders = load_policy(args.policy).get("deleted_folder_names", [])
            check_deletion(note, args.receipt or "", approved=args.approved, deleted_folders=deleted_folders)
            result = bridge("delete", {"id": args.id, "modified_at": note["modified_at"], "approved": True,
                                       "deleted_folders": deleted_folders})
    print(json.dumps(result, ensure_ascii=False))
    return 0
