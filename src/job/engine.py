"""Naming-convention engine: pure functions, no I/O beyond a parent-dir walk.

Convention: kebab-case (hyphens) everywhere, snake_case (underscores) in
coding contexts (inside a git repo, or code file extensions).

ASSUMPTION (open question for the owner): lowercasing the stem is treated as part
of the convention — the Notion spec only talks about separators.
"""

import re
from enum import StrEnum
from pathlib import Path


class Convention(StrEnum):
    HYPHENS = "-"
    UNDERSCORES = "_"


# ponytail: flat set, tune as real files surface
CODE_EXTENSIONS = {
    "py", "pyi", "ipynb", "js", "mjs", "cjs", "ts", "jsx", "tsx", "svelte", "vue",
    "rs", "go", "c", "h", "cpp", "hpp", "cc", "java", "kt", "swift", "rb", "php",
    "sh", "bash", "zsh", "nix", "toml", "lock", "yaml", "yml", "json", "sql",
    "css", "scss", "html", "env", "tf", "proto", "mk",
}  # fmt: skip

SKIP_DIR_NAMES = {".git", "node_modules", ".venv", "__pycache__"}

_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_SEPARATOR_RUN = re.compile(r"[ _-]+")
# extension parts must start with a letter, so "v1.2" stays in the stem
_EXT_PART = re.compile(r"^\.[A-Za-z][A-Za-z0-9]*$")


def _split_ext(filename: str) -> tuple[str, str]:
    """Split into (stem, extension), keeping multi-part extensions like .tar.gz."""
    parts = Path(filename).suffixes
    ext = ""
    for part in reversed(parts):
        if not _EXT_PART.match(part):
            break
        ext = part + ext
    return filename[: len(filename) - len(ext)], ext


def normalize(filename: str, convention: Convention) -> str:
    """Return the convention-conformant name for `filename` (pure, idempotent)."""
    if filename.startswith("."):
        return filename
    stem, ext = _split_ext(filename)
    sep = str(convention)
    stem = _CAMEL_BOUNDARY.sub(sep, stem).lower()
    stem = _SEPARATOR_RUN.sub(sep, stem).strip(" _-")
    if not stem:
        return filename
    return stem + ext


def detect_convention(path: Path) -> Convention:
    """UNDERSCORES inside a git repo or for code extensions; HYPHENS otherwise."""
    home = Path.home()
    d = path.parent
    while True:
        if (d / ".git").is_dir():
            return Convention.UNDERSCORES
        if d == home or d == d.parent:  # stop at $HOME or filesystem root
            break
        d = d.parent
    if path.suffix.lstrip(".").lower() in CODE_EXTENSIONS:
        return Convention.UNDERSCORES
    return Convention.HYPHENS


def should_skip(path: Path) -> bool:
    """True for dotfiles, Finder junk, and anything under .git/node_modules/.venv/__pycache__."""
    if path.name.startswith(".") or path.name == "Icon\r":
        return True
    return any(part in SKIP_DIR_NAMES for part in path.parts)
