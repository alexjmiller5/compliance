#!/bin/bash
# launchd entrypoint for the suggest-only watcher daemon. This project has no
# secrets (see CLAUDE.md), so no 1Password/keychain step — just exec the daemon.
set -euo pipefail

cd "${PROJECT_DIR:?PROJECT_DIR must be set (launchd EnvironmentVariables)}"
export PYTHONPATH=src

exec uv run python -m job.main
