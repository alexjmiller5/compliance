"""Settings from env vars — injected by `op run` (see scripts/run.sh).

One field per line in .env.tpl. Instantiate Settings() inside main(),
not at import time, so tests can run without secrets.
"""

from pathlib import Path

from pydantic_settings import BaseSettings

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    watch_roots: list[Path] = [Path.home() / "Desktop", Path.home() / "Documents"]
    # Hard constraint: suggest-only until the owner flips this. Flipping it today
    # only logs a warning — the rename path is deliberately NOT implemented
    # (human-approval constraint; the whole src tree contains no rename call).
    auto_rename: bool = False
    suggestions_log: Path = REPO_ROOT / "data" / "suggestions.log"
    notify: bool = True  # best-effort macOS notification per suggestion
