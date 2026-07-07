"""Handler logic tests (fake events, no Observer) + one Observer smoke test."""

import time
from pathlib import Path

from watchdog.events import DirCreatedEvent, FileCreatedEvent, FileMovedEvent
from watchdog.observers import Observer

from job.config import Settings
from job.watcher import SuggestHandler


def make_handler(tmp_path: Path) -> tuple[SuggestHandler, Path]:
    log_path = tmp_path / "suggestions.log"
    return SuggestHandler(suggestions_log=log_path), log_path


def touch(tmp_path: Path, name: str) -> Path:
    p = tmp_path / name
    p.touch()
    return p


def test_created_nonconformant_file_is_suggested_not_renamed(tmp_path):
    handler, log_path = make_handler(tmp_path)
    p = touch(tmp_path, "Bad Name.txt")
    handler.on_created(FileCreatedEvent(str(p)))
    line = log_path.read_text()
    assert str(p) in line
    assert "bad-name.txt" in line
    assert p.exists()  # suggest-only: never renamed
    assert not (tmp_path / "bad-name.txt").exists()


def test_conformant_file_ignored(tmp_path):
    handler, log_path = make_handler(tmp_path)
    p = touch(tmp_path, "good-name.txt")
    handler.on_created(FileCreatedEvent(str(p)))
    assert not log_path.exists()


def test_moved_event_checks_dest_path(tmp_path):
    handler, log_path = make_handler(tmp_path)
    p = touch(tmp_path, "Renamed To Bad.txt")
    handler.on_moved(FileMovedEvent(str(tmp_path / "was-fine.txt"), str(p)))
    assert "renamed-to-bad.txt" in log_path.read_text()


def test_partial_download_suffixes_ignored(tmp_path):
    handler, log_path = make_handler(tmp_path)
    for name in ("Big File.zip.part", "Movie Night.crdownload", "Doc X.icloud", "A B.download"):
        p = touch(tmp_path, name)
        handler.on_created(FileCreatedEvent(str(p)))
    assert not log_path.exists()


def test_skip_predicate_applies(tmp_path):
    handler, log_path = make_handler(tmp_path)
    p = touch(tmp_path, ".DS_Store")
    handler.on_created(FileCreatedEvent(str(p)))
    assert not log_path.exists()


def test_directory_events_suggested(tmp_path):
    handler, log_path = make_handler(tmp_path)
    d = tmp_path / "My New Folder"
    d.mkdir()
    handler.on_created(DirCreatedEvent(str(d)))
    assert "my-new-folder" in log_path.read_text()


def test_duplicate_events_deduped_within_window(tmp_path):
    handler, log_path = make_handler(tmp_path)
    p = touch(tmp_path, "Bad Name.txt")
    handler.on_created(FileCreatedEvent(str(p)))
    handler.on_created(FileCreatedEvent(str(p)))  # watchdog fires bursts
    assert log_path.read_text().count("bad-name.txt") == 1


def test_settings_defaults():
    s = Settings()
    assert s.auto_rename is False
    assert Path.home() / "Desktop" in s.watch_roots
    assert Path.home() / "Documents" in s.watch_roots


def test_observer_smoke(tmp_path):
    """Integration: real Observer sees a touched file and a suggestion appears."""
    handler, log_path = make_handler(tmp_path)
    observer = Observer()
    watched = tmp_path / "watched"
    watched.mkdir()
    observer.schedule(handler, str(watched), recursive=True)
    observer.start()
    try:
        (watched / "Bad Name.txt").touch()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if log_path.exists() and "bad-name.txt" in log_path.read_text():
                return
            time.sleep(0.1)
        raise AssertionError("no suggestion appeared within 10s")
    finally:
        observer.stop()
        observer.join(5)
