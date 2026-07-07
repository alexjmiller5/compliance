"""The job. Plain Python — launchd runs this via scripts/run.sh."""

import structlog

log = structlog.get_logger()


def run() -> dict:
    log.info("job started")
    # convention engine + dry-run planner land here (suggest-only, never renames)
    return {"ok": True}


if __name__ == "__main__":
    run()
