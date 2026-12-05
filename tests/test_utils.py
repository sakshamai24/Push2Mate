"""Unit tests for Phase 1 core utilities in scripts/utils.py."""

from __future__ import annotations

from pathlib import Path
import pytest

from scripts.utils import (
    MoveTitleError,
    atomic_write_json,
    atomic_write_text,
    find_protected_modifications,
    is_protected_path,
    is_valid_uci_syntax,
    parse_move_title,
    read_json,
    sanitize_markdown_text,
    sanitize_username,
)


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("/move e2e4", "e2e4"),
        ("  /move   g1f3  ", "g1f3"),
        ("/move e7e8q", "e7e8q"),
        ("/move a7a8n", "a7a8n"),
    ],
)
def test_parse_move_title_valid(title: str, expected: str) -> None:
    assert parse_move_title(title) == expected


@pytest.mark.parametrize(
    "title",
    [
        None,
        "",
        "   ",
        "e2e4",
        "move e2e4",
        "/move",
        "/move e2e4 extra",
        "/MOVE e2e4",
        "/move E2E4",
        "/move e2e9",
        "/move i2e4",
        "/move e7e8k",
        "/move e2e2",
        "Update README /move e2e4",
    ],
)
def test_parse_move_title_invalid(title: str | None) -> None:
    with pytest.raises(MoveTitleError):
        parse_move_title(title)


def test_is_valid_uci_syntax() -> None:
    assert is_valid_uci_syntax("e2e4") is True
    assert is_valid_uci_syntax("h7h8r") is True
    assert is_valid_uci_syntax("e2e2") is False
    assert is_valid_uci_syntax("e2e4x") is False


@pytest.mark.parametrize(
    "path",
    [
        "game/game_state.json",
        "game/game.pgn",
        "assets/chessboard.svg",
        ".github/workflows/validate-pr.yml",
        "scripts/chess_engine.py",
        "tests/test_utils.py",
        "README.md",
        "readme.md",
        "requirements.txt",
        "LICENSE",
        ".gitignore",
        "moves/diagram.svg",
        "moves/history.pgn",
        "../outside.txt",
        "/etc/passwd",
        "C:/Windows/win.ini",
        "",
    ],
)
def test_protected_paths_blocked(path: str) -> None:
    assert is_protected_path(path) is True


@pytest.mark.parametrize(
    "path",
    [
        "moves/move.txt",
        "./moves/move.txt",
        "moves\\move.txt",
        "moves/turn-001.md",
    ],
)
def test_allowed_move_paths(path: str) -> None:
    assert is_protected_path(path) is False


def test_find_protected_modifications() -> None:
    changed = [
        "moves/move.txt",
        "game/game_state.json",
        "README.md",
        "assets\\chessboard.svg",
    ]
    assert find_protected_modifications(changed) == [
        "README.md",
        "assets/chessboard.svg",
        "game/game_state.json",
    ]


def test_atomic_write_text_and_json(tmp_path: Path) -> None:
    text_file = tmp_path / "nested" / "sample.txt"
    atomic_write_text(text_file, "hello\nworld\n")
    assert text_file.read_text(encoding="utf-8") == "hello\nworld\n"

    # Overwrite atomically and verify no leftover .tmp files
    atomic_write_text(text_file, "updated\n")
    assert text_file.read_text(encoding="utf-8") == "updated\n"
    assert not list(text_file.parent.glob("*.tmp"))

    json_file = tmp_path / "state.json"
    payload = {"fen": "startpos", "moves": ["e2e4"], "processed_prs": [1]}
    atomic_write_json(json_file, payload)
    assert read_json(json_file) == payload
    assert not list(tmp_path.glob("*.tmp"))


def test_sanitizers() -> None:
    assert sanitize_username("octocat") == "octocat"
    assert sanitize_username("@octo-cat") == "octo-cat"
    assert sanitize_username("github-actions[bot]") == "github-actions[bot]"
    assert sanitize_username("bad<script>user") == "badscriptuser"
    assert sanitize_username(None) == "unknown"

    cleaned = sanitize_markdown_text("hello\n`world` | <tag>")
    assert "\n" not in cleaned
    assert "`" not in cleaned
    assert "&lt;tag&gt;" in cleaned
    assert "\\|" in cleaned
