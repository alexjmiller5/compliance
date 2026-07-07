"""Suggest-only watchdog handler: new/renamed nonconformant names -> suggestion.

Never renames anything (human-approval hard constraint). Each suggestion is
logged via structlog, appended to data/suggestions.log, and (best-effort)
surfaced as a macOS notification.
"""

import subprocess
import time
from datetime import datetime
from pathlib import Path

import structlog
from watchdog.events import FileSystemEvent, FileSystemEventHandler

from job.engine import detect_convention, normalize, should_skip

log = structlog.get_logger()

PARTIAL_SUFFIXES = (".part", ".crdownload", ".icloud", ".download")
DEDUPE_SECONDS = 2.0  # watchdog fires bursts of events per filesystem op


class SuggestHandler(FileSystemEventHandler):
    def __init__(self, suggestions_log: Path, notify: bool = False) -> None:
        self.suggestions_log = suggestions_log
        self.notify = notify
        self._last_seen: dict[str, float] = {}

    def on_created(self, event: FileSystemEvent) -> None:
        self._check(Path(str(event.src_path)))

    def on_moved(self, event: FileSystemEvent) -> None:
        self._check(Path(str(event.dest_path)))

    def _check(self, path: Path) -> None:
        if should_skip(path) or path.name.endswith(PARTIAL_SUFFIXES):
            return
        now = time.monotonic()
        # ponytail: unbounded dict; fine at human file-creation rates
        if now - self._last_seen.get(str(path), -DEDUPE_SECONDS) < DEDUPE_SECONDS:
            return
        self._last_seen[str(path)] = now
        new_name = normalize(path.name, detect_convention(path))
        if new_name == path.name:
            return
        log.info("rename_suggested", path=str(path), new_name=new_name)
        self.suggestions_log.parent.mkdir(parents=True, exist_ok=True)
        with self.suggestions_log.open("a") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')}\t{path}\t{new_name}\n")
        if self.notify:
            _notify(path.name, new_name)


def _notify(old: str, new: str) -> None:
    """Best-effort macOS notification — the daemon must never die over this."""
    script = f'display notification "{old} → {new}" with title "naming-convention renamer"'
    try:
        subprocess.run(["osascript", "-e", script], check=False, timeout=5, capture_output=True)
    except Exception as exc:
        log.debug("notify_failed", error=str(exc))
