# Compliance

A command-line review of the things that drift on a Mac: file and folder names
and placement, an Apple Notes inbox, 1Password vault and item metadata, project
names and repositories across providers, and saved Chrome tab groups. Each scan
records the current observation and its coverage; nothing is renamed or deleted
without an explicit, per-item decision.

## Install

Nix (Home Manager):

```nix
inputs.compliance.url = "github:alexjmiller5/compliance";
# home-manager sharedModules: inputs.compliance.homeManagerModules.default
programs.compliance.enable = true;
```

Or run from a checkout: `PYTHONPATH=src python3 -m compliance.cli --help`.
Requires Python 3.13+, Node for the browser domain, and macOS for Notes and Chrome.

## Configure

Each domain reads a JSON policy you own:

```sh
compliance policy set files ./files.json   # or - for stdin
compliance policy show files
compliance connections set browser port 9222
compliance connections set browser group-script /path/to/cdp-group.mjs
```

Policies live in `$XDG_CONFIG_HOME/compliance/policy/`. The keys each collector
reads are the ones it looks up in `src/compliance/<domain>.py`.

## Use

```sh
compliance scan all            # exit 2 = incomplete coverage, not clean
compliance --json show notes --limit 5
compliance lookup resume
compliance notes read --id <note-id>
compliance browser review --group <guid>
compliance voice-memos         # dry run; --apply copies
```

## Permissions

Notes and Voice Memos need the calling terminal to hold Automation and Full
Disk Access permissions; macOS prompts on first use.
