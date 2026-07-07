"""Dry-run migration planner: walks roots, writes a rename PLAN, NEVER renames.

Hard constraint (Notion task): no rename is ever executed here — the only
filesystem write is the plan markdown in data/. Acceptance grep: this module
(and the whole src tree) contains no os.rename / Path.rename / shutil.move.

Run: `just plan` (or `uv run python -m job.migrate [root ...]`).
Default roots: ~/Desktop and ~/Documents (the owner's iCloud-synced tree).
"""

import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import structlog

from job.engine import detect_convention, normalize, should_skip

log = structlog.get_logger()

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ROOTS = [Path.home() / "Desktop", Path.home() / "Documents"]


@dataclass
class Entry:
    rel: str  # old path, relative to the plan's root
    new_name: str
    is_dir: bool


@dataclass
class Plan:
    root: Path
    renames: list[Entry] = field(default_factory=list)
    git_renames: list[Entry] = field(default_factory=list)  # inside git repos
    collisions: list[str] = field(default_factory=list)  # rendered lines, human decides
    conformant: int = 0


def build_plan(root: Path) -> Plan:
    plan = Plan(root=root)
    _walk(root, (root / ".git").is_dir(), plan)
    # Deepest-first so an executed plan renames children before their parent dirs.
    key = lambda e: (-e.rel.count("/"), e.rel)  # noqa: E731
    plan.renames.sort(key=key)
    plan.git_renames.sort(key=key)
    return plan


def _walk(d: Path, in_git: bool, plan: Plan) -> None:
    try:
        children = sorted(d.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        log.warning("unreadable_dir", path=str(d), error=str(exc))
        return
    candidates: list[tuple[Path, str]] = []
    for p in children:
        if should_skip(p):
            continue
        # ponytail: detect_convention re-walks ancestors per path; memoize per-dir if slow
        new = normalize(p.name, detect_convention(p))
        if new == p.name:
            plan.conformant += 1
        else:
            candidates.append((p, new))
        if p.is_dir():
            _walk(p, in_git or (p / ".git").is_dir(), plan)

    # Collision detection per directory: never auto-resolve, list for human decision.
    existing_lower = {p.name.lower() for p in children}
    by_target: dict[str, list[tuple[Path, str]]] = {}
    for p, new in candidates:
        by_target.setdefault(new.lower(), []).append((p, new))
    for target, group in by_target.items():
        if len(group) > 1:
            olds = " and ".join(f"`{_rel(p, plan.root)}`" for p, _ in group)
            plan.collisions.append(f"{olds} all normalize to `{group[0][1]}`")
            continue
        p, new = group[0]
        # Case-only renames are the same file on APFS, not a collision.
        if target in existing_lower and target != p.name.lower():
            plan.collisions.append(f"`{_rel(p, plan.root)}` -> `{new}`: target already exists")
            continue
        entry = Entry(rel=_rel(p, plan.root), new_name=new, is_dir=p.is_dir())
        (plan.git_renames if in_git else plan.renames).append(entry)


def _rel(p: Path, root: Path) -> str:
    return str(p.relative_to(root))


def _table(entries: list[Entry]) -> list[str]:
    return ["| Old path | New name |", "|---|---|"] + [
        f"| `{e.rel}` | `{e.new_name}` |" for e in entries
    ]


def render(plans: list[Plan]) -> str:
    lines = [
        f"# Migration plan — {date.today().isoformat()}",
        "",
        "**DRY RUN — nothing has been renamed.** This plan requires the owner's review",
        "and explicit approval before any rename is executed.",
        "",
        "Note: iCloud Drive may materialize placeholder files during the walk;",
        "`.icloud` placeholders are dotfiles and are skipped.",
    ]
    for plan in plans:
        to_rename = len(plan.renames) + len(plan.git_renames)
        lines += [
            "",
            f"## Root: {plan.root}",
            "",
            f"Summary: {plan.conformant} conformant / {to_rename} to rename"
            f" / {len(plan.collisions)} collisions",
        ]
        if plan.renames:
            lines += ["", "### Renames (deepest-first)", "", *_table(plan.renames)]
        if plan.git_renames:
            lines += [
                "",
                "### Code repos — review carefully, renames can break imports/links",
                "",
                *_table(plan.git_renames),
            ]
        if plan.collisions:
            lines += [
                "",
                "### NEEDS HUMAN DECISION (collisions — never auto-resolved)",
                "",
                *[f"- {c}" for c in plan.collisions],
            ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    args = argv if argv is not None else sys.argv[1:]
    roots = [Path(a).expanduser() for a in args] or DEFAULT_ROOTS
    plans = []
    for root in roots:
        if not root.is_dir():
            log.warning("root_missing", root=str(root))
            continue
        log.info("walking", root=str(root))
        plans.append(build_plan(root))
    out = REPO_ROOT / "data" / f"migration-plan-{date.today().isoformat()}.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(render(plans))
    print(f"Plan written to {out}")
    print("DRY RUN — nothing was renamed. Review the plan, then approve execution.")
    print("Note: iCloud Drive may materialize placeholder files during the walk.")


if __name__ == "__main__":
    main()
