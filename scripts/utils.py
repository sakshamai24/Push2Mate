"""Shared utilities for Push2Mate (GitHub README Chess).

Provides:
- Canonical repository path constants.
- Strict `/move <UCI>` Pull Request title parsing and validation.
- Protected-file verification so contributor PRs cannot tamper with game state,
  generated assets, scripts, or workflows.
- Atomic text and JSON file writes to prevent partial/corrupted state updates.
- Safe sanitization helpers for untrusted GitHub user strings.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

# Canonical repository paths
REPO_ROOT = Path(__file__).resolve().parent.parent
GAME_DIR = REPO_ROOT / "game"
GAME_STATE_PATH = GAME_DIR / "game_state.json"
GAME_PGN_PATH = GAME_DIR / "game.pgn"
ASSETS_DIR = REPO_ROOT / "assets"
CHESSBOARD_SVG_PATH = ASSETS_DIR / "chessboard.svg"
README_PATH = REPO_ROOT / "README.md"
MOVES_DIR = REPO_ROOT / "moves"

# Validation regexes
UCI_MOVE_PATTERN = re.compile(r"^[a-h][1-8][a-h][1-8][qrbn]?$")
MOVE_TITLE_PATTERN = re.compile(r"^/move\s+([a-h][1-8][a-h][1-8][qrbn]?)$")
GITHUB_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")

# Paths that contributor PRs are forbidden from modifying
PROTECTED_PREFIXES: tuple[str, ...] = (
    ".github/",
    "game/",
    "assets/",
    "scripts/",
    "tests/",
    "docs/",
)

PROTECTED_FILES: frozenset[str] = frozenset(
    {
        "readme.md",
        "requirements.txt",
        "license",
        ".gitignore",
    }
)

PROTECTED_EXTENSIONS: frozenset[str] = frozenset({".svg", ".pgn"})


class MoveTitleError(ValueError):
    """Raised when a Pull Request title does not match `/move <UCI_MOVE>`."""


def is_valid_uci_syntax(uci: str) -> bool:
    """Return True if *uci* matches strict lowercase UCI syntax (e.g., e2e4, e7e8q)."""
    if not isinstance(uci, str):
        return False
    if not UCI_MOVE_PATTERN.fullmatch(uci):
        return False
    # Origin and destination squares cannot be identical.
    return uci[:2] != uci[2:4]


def parse_move_title(title: str | None) -> str:
    """Extract and validate a UCI move from a PR title formatted as `/move <UCI_MOVE>`.

    Raises:
        MoveTitleError: If the title is missing, malformed, or has invalid UCI syntax.
    """
    if not isinstance(title, str) or not title.strip():
        raise MoveTitleError(
            "PR title is empty. Expected format: `/move <UCI_MOVE>` (for example, `/move e2e4`)."
        )

    cleaned = title.strip()
    match = MOVE_TITLE_PATTERN.fullmatch(cleaned)
    if not match:
        raise MoveTitleError(
            f"Invalid PR title `{sanitize_markdown_text(cleaned, max_length=80)}`. "
            "Expected exact format: `/move <UCI_MOVE>` using lowercase UCI notation "
            "(for example, `/move e2e4` or `/move e7e8q`)."
        )

    uci_move = match.group(1)
    if not is_valid_uci_syntax(uci_move):
        raise MoveTitleError(
            f"Invalid UCI move `{uci_move}`: origin and destination squares must differ."
        )

    return uci_move


def normalize_repo_path(path: str) -> str:
    """Normalize a repository-relative path to POSIX format.

    Raises:
        ValueError: If the path is empty, absolute, or attempts directory traversal.
    """
    if not isinstance(path, str) or not path.strip():
        raise ValueError("File path cannot be empty.")

    raw = path.strip().replace("\\", "/")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:/", raw):
        raise ValueError(f"Absolute path is not allowed: {path!r}")

    while raw.startswith("./"):
        raw = raw[2:]

    posix_path = PurePosixPath(raw)
    if not raw or any(part == ".." for part in posix_path.parts):
        raise ValueError(f"Unsafe path traversal detected: {path!r}")

    return posix_path.as_posix()


def is_protected_path(path: str) -> bool:
    """Return True if *path* points to a protected file, directory, or unsafe path."""
    try:
        normalized = normalize_repo_path(path)
    except ValueError:
        return True

    lowered = normalized.lower()
    if lowered in PROTECTED_FILES:
        return True

    if any(lowered.startswith(prefix) for prefix in PROTECTED_PREFIXES):
        return True

    suffix = PurePosixPath(lowered).suffix
    if suffix in PROTECTED_EXTENSIONS:
        return True

    return False


def find_protected_modifications(changed_files: Iterable[str]) -> list[str]:
    """Return a sorted list of changed files that violate protected-file rules."""
    violations: list[str] = []
    for file_path in changed_files:
        if is_protected_path(file_path):
            try:
                violations.append(normalize_repo_path(file_path))
            except ValueError:
                violations.append(str(file_path))
    return sorted(set(violations))


def atomic_write_text(path: Path | str, content: str, encoding: str = "utf-8") -> None:
    """Atomically write *content* to *path* using a same-directory temp file + replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path | str, data: Any, indent: int = 2) -> None:
    """Atomically serialize *data* as deterministic UTF-8 JSON to *path*."""
    serialized = json.dumps(data, indent=indent, ensure_ascii=False) + "\n"
    atomic_write_text(path, serialized, encoding="utf-8")


def read_json(path: Path | str) -> Any:
    """Read and parse a UTF-8 JSON file from *path*."""
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def sanitize_username(username: str | None, fallback: str = "unknown") -> str:
    """Validate and sanitize a GitHub username for safe inclusion in Markdown/JSON."""
    if not isinstance(username, str):
        return fallback

    cleaned = username.strip().lstrip("@")
    if cleaned.endswith("[bot]"):
        base = cleaned[:-5]
        if GITHUB_USERNAME_PATTERN.fullmatch(base):
            return cleaned

    if GITHUB_USERNAME_PATTERN.fullmatch(cleaned):
        return cleaned

    safe = re.sub(r"[^A-Za-z0-9_-]", "", cleaned)[:39]
    return safe or fallback


def sanitize_markdown_text(text: str | None, max_length: int = 200) -> str:
    """Sanitize untrusted text before embedding it in Markdown or PR comments."""
    if not isinstance(text, str):
        return ""

    # Collapse control characters and newlines into single spaces.
    single_line = re.sub(r"[\r\n\t\x00-\x1f\x7f]+", " ", text).strip()
    # Escape characters that could break inline code, tables, or HTML rendering.
    escaped = (
        single_line.replace("\\", "\\\\")
        .replace("`", "'")
        .replace("|", "\\|")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    if len(escaped) > max_length:
        return escaped[: max_length - 3].rstrip() + "..."
    return escaped
