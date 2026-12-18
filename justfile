set shell := ["bash", "-cu"]

default:
    @just --list

# Run the CLI from the working tree, e.g. `just run show files`
run *ARGS:
    PYTHONPATH=src uv run python -m compliance.cli {{ARGS}}

test:
    uv run pytest -q && node --test tests/*.mjs

# All static analysis (read-only, CI-safe)
check:
    uv run ruff check . && nix flake check --no-build

fmt:
    uv run ruff check --fix .
