# Compliance

Ad hoc compliance review CLI. `compliance scan` collects current state for five
domains (files, notes, onepassword, projects, browser), applies each domain's
policy and stores the latest observation; `show` and `lookup` read it back.
Review procedure and prose policy live in the agent-config `compliance` skill;
this repo ships only the mechanics.

## Layout

```
src/compliance/cli.py          entry point: scan, show, lookup, policy, exceptions, connections, notes, browser, voice-memos
src/compliance/common.py       snapshot, policy and exception primitives
src/compliance/<domain>.py     one collector per domain (collect(policy, **connections))
src/compliance/notes.jxa       Notes bridge (osascript)
src/compliance/chrome_tabs.mjs browser collector and group review/delete (node)
src/compliance/chrome_groups.swift native Chrome confirmation helper
package.nix, home-manager.nix  Nix package and `programs.compliance` module
```

## State, never code

- Policy: `<config-dir>/policy/<domain>.json`, managed with `compliance policy set|show|list`.
  A policy change needs no commit. A missing policy is `unavailable` coverage, never clean.
- Per-machine source settings: `<config-dir>/connections.json` (`connections set`).
  The browser domain needs `group-script`, a cdp-group.mjs that owns one tab group per session.
- Temporary allowances: `<config-dir>/exceptions.json`.
- Observations: `<state-dir>/<domain>.json`.
- Defaults: `$XDG_CONFIG_HOME/compliance` and `$XDG_STATE_HOME/compliance`.

No personal values in code or tests: commands that reach 1Password, GitHub or a
catalog come from policy. Collectors never persist subprocess stderr.

## Commands

| Command | Purpose |
|---|---|
| `just run <args>` | CLI from the working tree |
| `just test` | pytest + node tests |
| `just check` | ruff + flake check |
| `just fmt` | ruff fixes |

CI (`.github/workflows/check.yml`) runs the same checks on push. Install is the
flake's `homeManagerModules.default` with `programs.compliance.enable = true`.
