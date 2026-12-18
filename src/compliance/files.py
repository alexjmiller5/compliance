"""Enumerate and check every included name with one scandir per directory."""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from datetime import datetime

from .common import finding

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_SEPARATORS = re.compile(r"[\s_-]+")
_SOURCE = re.compile(r"^[A-Za-z0-9_.$@+\[\]()-]+$")


def normalize(name: str, convention: str) -> str:
    if convention == "preserve":
        return name
    prefix = "." if name.startswith(".") else ""
    rest = name[len(prefix):]
    stem, extension = os.path.splitext(rest)
    if convention == "source" and _SOURCE.fullmatch(rest):
        return name
    separator = "_" if convention == "snake" else "-"
    leading = re.match(r"_+", stem)
    trailing = re.search(r"_+$", stem)
    stem = _SEPARATORS.sub(separator, _CAMEL.sub(separator, stem)).strip("_- ").lower()
    if convention == "snake":
        stem = (leading.group() if leading else "") + stem + (trailing.group() if trailing else "")
    return prefix + stem + extension if stem else name


def voice_memos(library: str, archive: str) -> tuple[list, dict]:
    """Every recording outside Recently Deleted is a finding; the db is read from a copy."""
    coverage = {"library": library}
    if not os.path.isdir(library):
        return [], {**coverage, "status": "unavailable", "error": "Voice Memos library absent on this machine"}
    try:
        files = sorted(n for n in os.listdir(library) if n.endswith(".m4a"))
    except OSError as error:  # Privacy (TCC) refusal on another app's container.
        return [], {**coverage, "status": "unavailable", "error": f"Voice Memos library unreadable ({error.strerror})"}
    rows = None
    with tempfile.TemporaryDirectory() as scratch:
        try:
            for suffix in ("", "-wal", "-shm"):
                if os.path.exists(source := os.path.join(library, "CloudRecordings.db" + suffix)):
                    shutil.copy2(source, scratch)
            with closing(sqlite3.connect(os.path.join(scratch, "CloudRecordings.db"))) as db:
                rows = db.execute("SELECT ZUNIQUEID, ZDATE, COALESCE(NULLIF(ZENCRYPTEDTITLE, ''), ZCUSTOMLABEL), ZPATH FROM ZCLOUDRECORDING"
                                  " WHERE ZEVICTIONDATE IS NULL ORDER BY ZDATE").fetchall()
        except (OSError, sqlite3.Error) as error:
            coverage.update(status="partial", error=f"CloudRecordings.db unreadable ({type(error).__name__}); deletion state unknown")
    if rows is None:  # No db: every audio file is live as far as we can tell.
        rows = [(name, None, os.path.splitext(name)[0], name) for name in files]
    findings = []
    for unique_id, stamp, title, path in rows:
        day = datetime.fromtimestamp(stamp + 978307200).date().isoformat() if stamp is not None else "YYYY-MM-DD"
        target = os.path.join(archive, f"{day} - {title}.m4a")
        action = (f"Already archived at {target}; delete in Voice Memos" if os.path.exists(target)
                  else f"Export to {target} with a .metadata.json sidecar, then delete in Voice Memos")
        findings.append(finding("file.voice-memos-empty", unique_id, "Voice Memos recording outside the archive", path, action))
    return findings, {"status": "complete", **coverage, "live": len(findings), "audio_files": len(files)}


def collect(policy: dict, **options) -> dict:
    started = time.perf_counter()
    expand = lambda value: os.path.abspath(os.path.expanduser(value))
    roots = [expand(value) for value in options.get("roots", policy.get("roots", []))]
    if not roots:
        raise ValueError("At least one filesystem root is required")
    excluded = set(policy.get("exclude_dirs", []))
    special = set(policy.get("special_names", []))
    special_patterns = [re.compile(fnmatch.translate(p)) for p in policy.get("special_patterns", [])]
    extension_rules = policy.get("extension_conventions", {})
    extension_exempt = set(policy.get("extension_exempt_dirs", []))
    allowed = {expand(path): set(names) for path, names in policy.get("allowed_children", {}).items()}
    folders_only = {expand(path) for path in policy.get("folders_only", [])}
    placement_ignored = set(policy.get("placement_ignored_names", []))
    # A context matches exactly its directory (`*` is one path segment) and is inherited by descendants.
    contexts = [(re.compile(re.escape(expand(c["path"])).replace(r"\*", "[^/]*")), c) for c in policy.get("contexts", [])]
    items, findings, errors = [], [], []
    directories = pruned = 0
    stack = [(root, {"convention": policy.get("default_convention", "kebab")}) for root in reversed(roots)]
    visited = set()
    while stack:
        parent, inherited = stack.pop()
        if parent in visited:
            continue
        visited.add(parent)
        context = inherited
        for pattern, override in contexts:
            if pattern.fullmatch(parent):
                context = {**context, **override}
        try:
            with os.scandir(parent) as iterator:
                entries = list(iterator)
        except OSError as error:
            errors.append({"path": parent, "error": error.strerror})
            continue
        directories += 1
        existing = {entry.name.casefold(): entry.name for entry in entries}
        proposed_names = {}
        for entry in entries:
            name, path = entry.name, entry.path
            try:
                directory = entry.is_dir(follow_symlinks=False)
                symlink = entry.is_symlink()
            except OSError as error:
                errors.append({"path": path, "error": error.strerror})
                continue
            kind = "directory" if directory else "symlink" if symlink else "file"
            logical_name = name[1:-7] if not directory and name.startswith(".") and name.endswith(".icloud") else name
            convention = context["convention"]
            if not directory and convention != "preserve" and os.path.basename(parent) not in extension_exempt:
                convention = extension_rules.get(os.path.splitext(logical_name)[1], convention)
            items.append({"path": path, "kind": kind, "convention": convention})
            if parent in allowed and name not in placement_ignored and (name not in allowed[parent] or (parent in folders_only and not directory)):
                findings.append(finding("file.location", path, "Unexpected item in a governed folder", name,
                                        {"allowed_children": sorted(allowed[parent])}))
            if directory and name in excluded:
                pruned += 1
                continue
            if directory:
                stack.append((path, context))
            if (directory and name in allowed.get(parent, set())) or logical_name in special or any(pattern.fullmatch(logical_name) for pattern in special_patterns):
                continue
            normalized = normalize(logical_name, convention)
            if normalized == logical_name:
                continue
            target = os.path.join(parent, normalized)
            protected = context.get("read_only", False)
            current = finding("file.name", path, "Filename differs from its naming rule", name, target)
            if protected:
                current["read_only"] = True
            if logical_name != name:
                current["icloud_placeholder"] = True
            findings.append(current)
            key = normalized.casefold()
            other = existing.get(key)
            if (other and other != name) or key in proposed_names:
                findings.append(finding("file.collision", path, "Proposed name collides with another item", name, target))
            proposed_names[key] = path
    coverage = {"status": "partial" if errors and directories else "unavailable" if errors else "complete", "errors": errors,
                "roots": roots, "excluded_subtrees": pruned}
    if memos := policy.get("voice_memos"):
        # Per-machine source: its absence is reported here without degrading the filesystem scan.
        memo_findings, coverage["voice_memos"] = voice_memos(expand(memos["library"]), expand(memos["archive"]))
        findings.extend(memo_findings)
    return {"domain": "files", "items": items, "findings": findings, "coverage": coverage,
            "metrics": {"entries": len(items), "directories": directories, "scan_seconds": round(time.perf_counter() - started, 4)}}
