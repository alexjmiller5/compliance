# CLAUDE.md

Filesystem naming-convention renamer: scans the owner's iCloud-synced `~/Desktop`
and `~/Documents`, checks names against his convention (hyphen-case by
default, underscores in git/code contexts), and **suggests** renames.

**Hard constraint: this tool NEVER renames anything without explicit human
approval.** It emits a reviewable rename plan (dry-run only); applying a plan
is a separate, human-triggered step.

## Deviations from the mini-job template

1. **No secrets.** This tool only touches the local filesystem, so `.env.tpl`
   is intentionally empty and NO 1Password vault or service account was
   created for this project (don't burn a vault on a secretless project).
   `scripts/run.sh`'s `op run` wrapper is kept but inert — with an empty env
   file it just execs the command.
2. **Deployment target is the owner's LAPTOP, not the mac mini.** His iCloud-synced
   `~/Desktop` and `~/Documents` live there. `nix/darwin.nix` is kept and is
   consumed via nix-darwin on the laptop. Full Disk Access (TCC) is required
   to touch those folders — non-codifiable, documented in README.

## How it runs

nix-darwin launchd user agent (`nix/darwin.nix`) → `scripts/run.sh` →
`uv run python -m job.main`.

## Stack

uv · pydantic-settings (env config) · structlog · pytest + pytest-mock · ruff.
Logs land in `data/launchd.log` / `data/launchd.err.log` (gitignored).
Instantiate `Settings()` inside `main()`, never at import time.

## Commands

Standard verb set (see global CLAUDE.md) — the justfile is the interface,
not a script catalog; one-offs go in `scripts/` and run directly.

| Command | Purpose |
|---|---|
| `just run` (alias `dev`) | Execute the job locally |
| `just plan [roots...]` | Dry-run migration plan → `data/migration-plan-<date>.md` (report only, NEVER renames) |
| `just test` / `just check` / `just fmt` | pytest / ruff read-only / ruff fix |
| `just logs` | Tail launchd logs |

## TDD

Write the test in `tests/` first, then the `src/job/` code.
