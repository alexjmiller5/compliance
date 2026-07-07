set shell := ["bash", "-cu"]
export PYTHONPATH := "src"

default:
    @just --list

# Run the watcher daemon in the foreground (Ctrl-C to stop); no secrets needed
run:
    uv run python -m job.main

alias dev := run

test:
    uv run pytest

# All static analysis (read-only, CI-safe)
check:
    uv run ruff check . && uv run ruff format --check .

fmt:
    uv run ruff format . && uv run ruff check --fix .

# Tail the daemon logs + suggestions
logs:
    tail -F data/launchd.log data/launchd.err.log data/suggestions.log

# One-time per machine: put the 1Password SA token in the login Keychain
store-op-token:
    ./scripts/store_op_token.sh filesystem-naming-convention-renamer-op-token

# --- project-specific recipes below (one-offs live in scripts/, run directly) ---

# Dry-run migration plan (report only, NEVER renames) -> data/migration-plan-<date>.md
plan *ARGS:
    uv run python -m job.migrate {{ARGS}}
