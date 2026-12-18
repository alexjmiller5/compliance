"""Refresh current compliance observations and inspect findings or file locations."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from .common import apply_exceptions, atomic_json, load_policy, save_snapshot

DOMAINS = ("files", "notes", "onepassword", "projects", "browser")
CHROME = Path(__file__).with_name("chrome_tabs.mjs")


def policy_path(config: Path, domain: str) -> Path:
    return config / "policy" / f"{domain}.json"


def browser_argv(command: str, config: Path, extra: list[str]) -> list[str]:
    argv = ["node", str(CHROME), command, "--policy", str(policy_path(config, "browser"))]
    for key, value in read_json(config / "connections.json", {}).get("browser", {}).items():
        argv.extend([f"--{key}", str(value)])
    return argv + extra


def read_json(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def scan_domain(domain: str, state: Path, config: Path) -> dict:
    if domain not in DOMAINS:
        raise ValueError("Unknown domain")
    try:
        policy = load_policy(policy_path(config, domain))
        connections = read_json(config / "connections.json", {}).get(domain, {})
        if domain == "browser":
            argv = browser_argv("collect", config, [])
            process = subprocess.run(argv, capture_output=True, text=True, timeout=180, check=False)
            # A collector may return exit 2 alongside a valid partial observation.
            snapshot = json.loads(process.stdout)
        else:
            snapshot = importlib.import_module(f".{domain}", __package__).collect(policy, **connections)
        if snapshot.get("domain") != domain:
            raise ValueError("Collector domain mismatch")
        if snapshot.get("coverage", {}).get("status") not in {"complete", "partial", "unavailable"}:
            raise ValueError("Collector coverage missing")
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        # Never persist subprocess stderr, exception text, or credentials.
        snapshot = {"domain": domain, "items": [], "findings": [], "coverage": {
            "status": "unavailable", "errors": [f"{type(error).__name__}: collector failed; check source access and run its command directly"]}}
    return save_snapshot(state, snapshot)


def present(snapshot: dict, exceptions: list) -> dict:
    latest = snapshot.get("last_attempt", snapshot)
    raw = snapshot.get("findings", [])
    findings = apply_exceptions(snapshot["domain"], raw, exceptions)
    result = {key: value for key, value in snapshot.items() if key not in {"items", "findings", "last_attempt"}}
    result.update(coverage=latest["coverage"], item_count=len(snapshot.get("items", [])),
                  findings=findings, excepted_count=len(raw) - len(findings))
    if "last_attempt" in snapshot:
        result["last_attempt"] = {**latest, "findings": apply_exceptions(snapshot["domain"], latest.get("findings", []), exceptions)}
    return result


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    parser = argparse.ArgumentParser(prog="compliance", description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "compliance")
    parser.add_argument("--config-dir", type=Path, default=Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "compliance")
    parser.add_argument("--json", action="store_true", help="Structured reports; snapshots retain full observations")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("scan", "show"):
        child = sub.add_parser(command, help="Refresh sources" if command == "scan" else "Read last observations without refreshing")
        child.add_argument("domains", nargs="*", choices=[*DOMAINS, "all"], default=["all"])
        child.add_argument("--limit", type=int, default=20, help="Maximum displayed findings per domain; 0 means all")
        child.add_argument("--offset", type=int, default=0)
    lookup = sub.add_parser("lookup", help="Find paths in the shared file snapshot")
    lookup.add_argument("query")
    lookup.add_argument("--refresh", action="store_true")
    lookup.add_argument("--limit", type=int, default=50)
    exception = sub.add_parser("exceptions", help="Manage central temporary exceptions")
    exception.add_argument("action", choices=["list", "add", "remove"])
    exception.add_argument("--domain", choices=DOMAINS)
    exception.add_argument("--rule")
    exception.add_argument("--object-id")
    exception.add_argument("--reason")
    exception.add_argument("--expires", help="YYYY-MM-DD, required for temporary allowances")
    connection = sub.add_parser("connections", help="Per-machine source settings passed to collectors (connections.json)")
    connection.add_argument("action", choices=["list", "set", "remove"])
    connection.add_argument("domain", nargs="?", choices=DOMAINS)
    connection.add_argument("key", nargs="?", help="Collector option, e.g. port, phone-session, max-age-hours")
    connection.add_argument("value", nargs="?")
    policy = sub.add_parser("policy", help="Read or replace a domain's policy (JSON state in <config-dir>/policy)")
    policy.add_argument("action", choices=["list", "show", "set"])
    policy.add_argument("domain", nargs="?", choices=DOMAINS)
    policy.add_argument("source", nargs="?", help="JSON file for set, or - for stdin")
    for name, text in (("notes", "Read or delete one reviewed note (compliance notes --help)"),
                       ("browser", "Review or delete one saved tab group (compliance browser --help)"),
                       ("voice-memos", "Copy live Voice Memos into the archive (dry run unless --apply)")):
        sub.add_parser(name, help=text, add_help=False)
    # Action commands take their own options; split them off before parsing the global ones.
    index = 0
    while index < len(argv) and argv[index].startswith("-"):
        index += 2 if argv[index] in ("--state-dir", "--config-dir") else 1
    if index < len(argv) and argv[index] in ("notes", "browser", "voice-memos"):
        args, rest = parser.parse_args(argv[:index + 1]), argv[index + 1:]
    else:
        args, rest = parser.parse_args(argv), []
    if args.command == "notes":
        from . import notes
        return notes.main(rest, policy_path(args.config_dir, "notes"))
    if args.command == "browser":
        return subprocess.run(browser_argv(rest[0] if rest else "--help", args.config_dir, rest[1:]), check=False).returncode
    if args.command == "voice-memos":
        from . import voice_memos
        return voice_memos.main(rest, load_policy(policy_path(args.config_dir, "files")).get("voice_memos", {}))
    if args.command == "policy":
        if args.action == "list":
            print(json.dumps({d: policy_path(args.config_dir, d).exists() for d in DOMAINS}, indent=2))
            return 0
        if not args.domain:
            parser.error("domain is required")
        path = policy_path(args.config_dir, args.domain)
        if args.action == "set":
            if not args.source:
                parser.error("source is required for set")
            value = json.loads(sys.stdin.read() if args.source == "-" else Path(args.source).read_text())
            if not isinstance(value, dict):
                parser.error("Policy must be a JSON object")
            atomic_json(path, value)
        print(json.dumps(load_policy(path), ensure_ascii=False, indent=2))
        return 0
    exception_path = args.config_dir / "exceptions.json"
    exceptions = read_json(exception_path, [])
    if args.command == "connections":
        path = args.config_dir / "connections.json"
        connections = read_json(path, {})
        if args.action != "list":
            if not args.domain or not args.key or (args.action == "set" and args.value is None):
                parser.error("domain, key and (for set) value are required")
            domain = connections.setdefault(args.domain, {})
            if args.action == "set":
                domain[args.key] = int(args.value) if args.value.isdigit() else args.value
            else:
                domain.pop(args.key, None)
            atomic_json(path, connections)
        print(json.dumps(connections, ensure_ascii=False, indent=2))
        return 0
    if args.command == "exceptions":
        if args.action != "list":
            if not all((args.domain, args.rule, args.object_id)):
                parser.error("--domain, --rule and --object-id are required")
            exceptions = [e for e in exceptions if (e["domain"], e["rule"], e["object_id"]) != (args.domain, args.rule, args.object_id)]
            if args.action == "add":
                if not args.reason or not args.expires:
                    parser.error("--reason and --expires are required")
                if date.fromisoformat(args.expires) < datetime.now().astimezone().date():
                    parser.error("Exception expiry is already past")
                exceptions.append({"domain": args.domain, "rule": args.rule, "object_id": args.object_id,
                                   "reason": args.reason, "expires": args.expires})
            atomic_json(exception_path, exceptions)
        print(json.dumps(exceptions, ensure_ascii=False, indent=2))
        return 0
    if args.command == "lookup":
        snapshot = scan_domain("files", args.state_dir, args.config_dir) if args.refresh else read_json(args.state_dir / "files.json", {})
        if not snapshot:
            parser.error("No file snapshot. Run scan files or lookup --refresh first")
        matches = [i for i in snapshot["items"] if args.query.casefold() in i["path"].casefold()]
        print(json.dumps({"collected_at": snapshot["collected_at"], "stale": snapshot.get("stale", False),
                          "coverage": snapshot.get("last_attempt", snapshot)["coverage"],
                          "match_count": len(matches), "items": matches[:args.limit]}, ensure_ascii=False, indent=2))
        return 2 if snapshot.get("stale") else 0
    domains = DOMAINS if not args.domains or "all" in args.domains else list(dict.fromkeys(args.domains))
    results = []
    for domain in domains:
        snapshot = scan_domain(domain, args.state_dir, args.config_dir) if args.command == "scan" else read_json(args.state_dir / f"{domain}.json", {})
        if not snapshot:
            snapshot = {"domain": domain, "stale": True, "coverage": {"status": "unavailable", "errors": ["Never scanned"]}, "items": [], "findings": []}
        result = present(snapshot, exceptions)
        result["finding_count"] = len(result["findings"])
        end = args.offset + args.limit if args.limit else None
        home = f"{Path.home()}/"
        folders = Counter("/".join(f["object_id"].removeprefix(home).split("/")[:2]) for f in result["findings"]) if domain == "files" else Counter()
        result["findings"] = result["findings"][args.offset:end]
        results.append(result)
        if not args.json:
            freshness = "STALE" if result.get("stale") else "observed"
            print(f"{domain}: {result['coverage']['status']}, {result['item_count']} items, {result['finding_count']} findings, {result['excepted_count']} exceptions ({freshness} {result.get('collected_at', 'never')})")
            for error in result["coverage"].get("errors", []):
                print(f"  Coverage: {json.dumps(error, ensure_ascii=False)}")
            if "voice_memos" in result["coverage"]:
                print(f"  Voice Memos: {json.dumps(result['coverage']['voice_memos'], ensure_ascii=False)}")
            if result["finding_count"] > len(result["findings"]):
                for folder, count in folders.most_common(12):
                    print(f"  By folder: {count} | {folder}")
            for entry in result["findings"]:
                print(f"  {entry['rule']} | {entry['object_id']} | {entry['title']}")
            if result["finding_count"] > len(result["findings"]):
                print("  More findings available with show --offset/--limit (0 means all)")
            if "last_attempt" in result:
                print(f"  Latest incomplete attempt: {len(result['last_attempt'].get('findings', []))} findings; inspect --json for these alongside the retained observation")
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return 2 if any(r["coverage"]["status"] != "complete" for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
