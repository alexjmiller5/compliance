# filesystem-naming-convention-renamer

Suggest-only naming-convention renamer for the owner's Mac. Scans `~/Desktop` and
`~/Documents` for files/folders that violate his naming convention
(hyphen-case default, underscores in git/code contexts) and emits a
reviewable rename plan. **It never renames without explicit human approval.**

## Convention engine (`src/job/engine.py`)

Pure functions: `normalize(filename, convention)` (idempotent, preserves
extensions incl. `.tar.gz`, splits camelCase, never touches dotfiles),
`detect_convention(path)` (resolution order: nearest `.naming` override →
`.git` ancestor or code extension → hyphen default — walk stops at
`$HOME`/root), and `should_skip(path)` (dotfiles, Finder junk, anything under
`.git/`, `node_modules/`, `.venv/`, `__pycache__/`).

**Assumption (open question for the owner):** lowercasing the stem is treated as
part of the convention — the Notion spec only specifies separators.

### `.naming` per-directory override

Drop a `.naming` file in a directory to force a convention for it and all
subfolders, beating git/extension auto-detection (e.g. force hyphens inside a
code repo). Content is a single word: `hyphens` (or `kebab`) / `underscores`
(or `snake`) — case-insensitive, surrounding whitespace ignored. Nearest
ancestor's file wins; unknown content logs a warning and falls through to
auto-detection; the upward search stops at `$HOME`.

**Assumption (open question for the owner):** Notion Task 2 specified neither the
dotfile name nor its format — `.naming` + the one-word vocabulary above is a
choice; rename/extend if you prefer.

## Dry-run migration planner (`src/job/migrate.py`)

`just plan` (or `uv run python -m job.migrate [root ...]`) walks the roots and
writes a reviewable plan to `data/migration-plan-YYYY-MM-DD.md` (gitignored).
**It never renames anything** — the only write is the plan file; applying an
approved plan is a separate, human-triggered step that does not exist yet.
Per root the plan has: a deepest-first rename table (children before parent
dirs), a separate "Code repos — review carefully" table for anything inside a
git repo (renames can break imports/links), a "NEEDS HUMAN DECISION" section
for collisions (two siblings normalizing to the same name, or the target name
already taken — never auto-resolved), and a summary
(`N conformant / M to rename / K collisions`). The engine's skip predicate
applies (dotfiles — which covers `.icloud` placeholders — `.git/`,
`node_modules/`, `.venv/`, `__pycache__/`, `.DS_Store`). iCloud Drive may
materialize placeholder files during the walk.

**Assumptions (open questions for the owner):**

- Roots are `~/Desktop` and `~/Documents` (the iCloud-synced personal tree);
  pass other roots as CLI args to override.
- The Notion task says "files", but directories are also reported as rename
  candidates (deepest-first so a future executor renames children first).
- Case-only renames (`FOO.txt` → `foo.txt`) are planned as normal renames —
  same file on APFS, not a collision.
- The module lives at `job.migrate` (the scaffold's package is `job`, not
  `renamer`).

**Findings from the first real run (2026-07-07, ~112k paths, 37s):**

- `normalize` strips leading underscores, so `_utils.py` / Jekyll `_drafts`
  plan to `utils.py` / `drafts` — almost certainly wrong in code contexts.
  Review those rows skeptically (open question: preserve leading `_`?).
- Everything under `coding/reference-repos/` is a read-only clone; its rows
  land in the code-repos section and should probably all be rejected (open
  question: exclude that folder outright?).
- App-managed data dirs inside projects (browser session storage, caches)
  inflate the plan; plain `venv/` is now skipped like `.venv/`.

## Deployment target

This job runs on **the owner's laptop** (where his iCloud-synced `~/Desktop` and
`~/Documents` live), NOT the mac mini. Deployed via nix-darwin: add this repo
as a flake input to the laptop's nix config, enable
`services.filesystem-naming-convention-renamer`, `just switch`.

## Layout

```
src/job/          the job (plain Python)
scripts/run.sh    launchd entrypoint
nix/darwin.nix    nix-darwin module (launchd user agent, schedule options)
flake.nix         exposes darwinModules.default for nix-config to consume
.env.tpl          empty — this project needs no secrets
justfile          run / test / check / fmt
```

## Secrets

None. This tool only touches the local filesystem; `.env.tpl` is empty and no
1Password vault/service account exists for it. `just store-op-token` is inert
and unneeded here.

## Manual one-time steps (cannot be codified)

- **Full Disk Access (TCC):** the runner (launchd agent / python) must be
  granted Full Disk Access in System Settings → Privacy & Security to read
  and — once a plan is approved — rename files under `~/Desktop` and
  `~/Documents`. TCC is SIP-protected and cannot be set from Nix or scripts.
