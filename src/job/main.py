"""Watcher daemon (suggest-only). launchd keep-alive agent runs this via
scripts/run.sh; `just run` for foreground testing (Ctrl-C to stop)."""

import time

import structlog
from watchdog.observers import Observer

from job.config import Settings
from job.watcher import SuggestHandler

log = structlog.get_logger()


def main() -> None:
    settings = Settings()
    if settings.auto_rename:
        # Rename path deliberately unimplemented — human-approval hard constraint.
        log.warning("auto_rename set but not implemented; running suggest-only")
    handler = SuggestHandler(settings.suggestions_log, notify=settings.notify)
    observer = Observer()
    for root in settings.watch_roots:
        if root.is_dir():
            observer.schedule(handler, str(root), recursive=True)
            log.info("watching", root=str(root))
        else:
            log.warning("missing_watch_root", root=str(root))
    observer.start()
    log.info("daemon started", suggestions_log=str(settings.suggestions_log))
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        observer.stop()
        observer.join()


if __name__ == "__main__":
    main()
