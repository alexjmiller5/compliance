"""Naming-convention engine: pure functions, no I/O beyond a parent-dir walk.

Convention: kebab-case (hyphens) everywhere, snake_case (underscores) in
coding contexts (inside a git repo, or code file extensions). A `.naming`
dotfile in any ancestor directory (nearest wins) overrides auto-detection.

ASSUMPTION (open question for the owner): lowercasing the stem is treated as part
of the convention — the Notion spec only talks about separators.
"""

import re
from enum import StrEnum
from pathlib import Path

import structlog

log = structlog.get_logger()


class Convention(StrEnum):
    HYPHENS = "-"
    UNDERSCORES = "_"


# ASSUMPTION (open question for the owner): Notion Task 2 specifies neither dotfile
# name nor format. Chosen: file named `.naming`, entire content one word —
# hyphens/kebab or underscores/snake (case-insensitive, surrounding whitespace
# ignored). Unknown content -> warn + fall through to auto-detection. Nearest
# ancestor's file wins; the upward search stops at $HOME.
NAMING_DOTFILE = ".naming"
_NAMING_WORDS = {
    "hyphens": Convention.HYPHENS,
    "kebab": Convention.HYPHENS,
    "underscores": Convention.UNDERSCORES,
    "snake": Convention.UNDERSCORES,
}

# ponytail: flat set, tune as real files surface
CODE_EXTENSIONS = {
    "py", "pyi", "ipynb", "js", "mjs", "cjs", "ts", "jsx", "tsx", "svelte", "vue",
    "rs", "go", "c", "h", "cpp", "hpp", "cc", "java", "kt", "swift", "rb", "php",
    "sh", "bash", "zsh", "nix", "toml", "lock", "yaml", "yml", "json", "sql",
    "css", "scss", "html", "env", "tf", "proto", "mk",
}  # fmt: skip

SKIP_DIR_NAMES = {".git", "node_modules", ".venv", "venv", "__pycache__"}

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


def _ancestors(path: Path) -> list[Path]:
    """path.parent up to and including $HOME (or filesystem root)."""
    home = Path.home()
    out = []
    d = path.parent
    while True:
        out.append(d)
        if d == home or d == d.parent:
            break
        d = d.parent
    return out


def _naming_override(dirs: list[Path]) -> Convention | None:
    """Nearest valid .naming dotfile among `dirs`; invalid content warns + falls through."""
    for d in dirs:
        f = d / NAMING_DOTFILE
        if f.is_file():
            word = f.read_text().strip().lower()
            if word in _NAMING_WORDS:
                return _NAMING_WORDS[word]
            log.warning("invalid_naming_dotfile", path=str(f), content=word)
            return None  # ponytail: nearest file decides even when invalid
    return None


def detect_convention(path: Path) -> Convention:
    """Resolution order: nearest .naming override -> git/.extension auto-detect -> hyphen default."""
    dirs = _ancestors(path)
    override = _naming_override(dirs)
    if override is not None:
        return override
    if any((d / ".git").is_dir() for d in dirs):
        return Convention.UNDERSCORES
    if path.suffix.lstrip(".").lower() in CODE_EXTENSIONS:
        return Convention.UNDERSCORES
    return Convention.HYPHENS


def should_skip(path: Path) -> bool:
    """True for dotfiles, Finder junk, and anything under .git/node_modules/.venv/__pycache__."""
    if path.name.startswith(".") or path.name == "Icon\r":
        return True
    return any(part in SKIP_DIR_NAMES for part in path.parts)
