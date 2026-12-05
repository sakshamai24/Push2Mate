"""README dashboard generator for Push2Mate (GitHub Chess Arena).

Generates a polished, deterministic `README.md` from `game/game_state.json`,
embedding the generated SVG chessboard, status badges, game metadata,
SAN move history, gameplay instructions, and contribution rules.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from scripts.chess_engine import get_san_move_pairs, load_game_state
from scripts.utils import (
    GAME_STATE_PATH,
    README_PATH,
    atomic_write_text,
    sanitize_markdown_text,
    sanitize_username,
)

STATUS_DISPLAY: dict[str, tuple[str, str]] = {
    "in_progress": ("In Progress", "2ea44f"),
    "check": ("Check", "d97706"),
    "checkmate": ("Checkmate", "7c3aed"),
    "stalemate": ("Stalemate", "6b7280"),
    "draw_insufficient_material": ("Draw - Insufficient Material", "6b7280"),
    "draw_fifty_move_rule": ("Draw - 50-Move Rule", "6b7280"),
    "draw_threefold_repetition": ("Draw - Threefold Repetition", "6b7280"),
    "draw_seventyfive_moves": ("Draw - 75-Move Rule", "6b7280"),
    "draw_fivefold_repetition": ("Draw - Fivefold Repetition", "6b7280"),
    "draw": ("Draw", "6b7280"),
}


def _shields_badge(label: str, message: str, color: str) -> str:
    safe_label = quote(label.replace("-", "--").replace("_", "__"), safe="")
    safe_message = quote(message.replace("-", "--").replace("_", "__"), safe="")
    return f"![{label}: {message}](https://img.shields.io/badge/{safe_label}-{safe_message}-{color}?style=for-the-badge)"


def _format_player(player: str | None) -> str:
    if not player:
        return "_Waiting for player_"
    safe = sanitize_username(player)
    return f"`@{safe}`"


def _format_last_move(last_move: dict[str, Any] | None) -> str:
    if not last_move:
        return "_None yet_"

    san = sanitize_markdown_text(str(last_move.get("san", "")), max_length=20)
    uci = sanitize_markdown_text(str(last_move.get("uci", "")), max_length=10)
    color = sanitize_markdown_text(str(last_move.get("color", "")).capitalize(), max_length=10)
    player = last_move.get("player")
    pr_number = last_move.get("pr_number")

    parts = [f"**{san}** (`{uci}`)"]
    if color:
        parts.append(f"by {color}")
    if player:
        parts.append(f"(`@{sanitize_username(str(player))}`)")
    if isinstance(pr_number, int):
        parts.append(f"— PR #{pr_number}")
    return " ".join(parts)


def render_readme(state: dict[str, Any]) -> str:
    """Render the complete `README.md` Markdown content from *state*."""
    status_key = str(state.get("status", "in_progress"))
    status_label, status_color = STATUS_DISPLAY.get(status_key, ("In Progress", "2ea44f"))
    status_message = sanitize_markdown_text(
        str(state.get("status_message", f"{status_label}")),
        max_length=160,
    )

    is_game_over = bool(state.get("is_game_over", False))
    turn_raw = str(state.get("turn", "white")).lower()
    result = sanitize_markdown_text(str(state.get("result", "*")), max_length=16)

    if is_game_over:
        turn_badge_text = f"Game Over ({result})"
        turn_badge_color = "6b7280"
        turn_indicator = f"**Game Over** — Result: `{result}`"
    elif turn_raw == "white":
        turn_badge_text = "White to move"
        turn_badge_color = "f0d9b5"
        turn_indicator = "⬜ **White to move**"
    else:
        turn_badge_text = "Black to move"
        turn_badge_color = "1f2937"
        turn_indicator = "⬛ **Black to move**"

    status_badge = _shields_badge("Status", status_label, status_color)
    turn_badge = _shields_badge("Turn", turn_badge_text, turn_badge_color)

    players = state.get("players") or {}
    white_player = _format_player(players.get("white"))
    black_player = _format_player(players.get("black"))
    last_move_str = _format_last_move(state.get("last_move"))
    total_moves = int(state.get("total_moves", len(state.get("moves", []))))
    fen = sanitize_markdown_text(str(state.get("fen", "")), max_length=120)

    move_pairs = get_san_move_pairs(state)
    if move_pairs:
        history_lines = [
            "| Move | White | Black |",
            "| ---: | :---: | :---: |",
        ]
        for move_no, white_san, black_san in move_pairs:
            w_cell = sanitize_markdown_text(white_san, max_length=20)
            b_cell = sanitize_markdown_text(black_san, max_length=20) if black_san else "—"
            history_lines.append(f"| {move_no} | `{w_cell}` | `{b_cell}` |")
        move_history_md = "\n".join(history_lines)
    else:
        move_history_md = (
            "_No moves played yet. Open a Pull Request titled `/move e2e4` to make the opening move!_"
        )

    sections = [
        "# GitHub Chess Arena",
        "",
        "A serverless, GitHub-native multiplayer chess game powered entirely by Pull Requests, "
        "GitHub Actions, `python-chess`, and a live SVG chessboard rendered directly in this README.",
        "",
        f"{status_badge} {turn_badge}",
        "",
        f"> **Current Turn:** {turn_indicator}",
        "",
        "---",
        "",
        "## Chessboard",
        "",
        "![GitHub Chess Board](assets/chessboard.svg)",
        "",
        "---",
        "",
        "## Game Information",
        "",
        "| Field | Value |",
        "| :--- | :--- |",
        f"| **White Player** | {white_player} |",
        f"| **Black Player** | {black_player} |",
        f"| **Current Turn** | {turn_indicator} |",
        f"| **Game Status** | {status_message} |",
        f"| **Last Move** | {last_move_str} |",
        f"| **Total Moves** | `{total_moves}` |",
        f"| **FEN** | `{fen}` |",
        "| **PGN** | [game/game.pgn](game/game.pgn) |",
        "",
        "---",
        "",
        "## Move History",
        "",
        move_history_md,
        "",
        "---",
        "",
        "## How to Play",
        "",
        "1. **Fork** this repository.",
        "2. **Create a branch** for your move (for example, `move-e2e4`).",
        "3. **Record your move note** in `moves/move.txt` so GitHub can open a Pull Request "
        "(never edit game state, SVG, script, or workflow files).",
        "4. **Open a Pull Request** targeting the default branch with a title in exact UCI format:",
        "   - `/move e2e4` (standard move)",
        "   - `/move e1g1` (kingside castling)",
        "   - `/move e7e8q` (pawn promotion to queen)",
        "5. **Wait for GitHub Actions** to validate your move, post a comment, and apply a label "
        "(`chess:valid` or `chess:invalid`).",
        "6. **Merge the PR** once it is validated as legal.",
        "7. **Watch the README board update automatically** with the new position, SVG, PGN, and move history.",
        "",
        "---",
        "",
        "## Contribution Rules",
        "",
        "- **One move per PR.**",
        "- **Only propose the move** — keep PR diffs limited to `moves/`.",
        "- **Do not manually edit** `game/`, `assets/`, `scripts/`, `.github/`, or `README.md`.",
        "- **Invalid, out-of-turn, or stale moves are rejected** without altering the game state.",
        "- **PRs must target the default branch.**",
        "",
    ]
    return "\n".join(sections)


def update_readme(
    state_path: Path | str = GAME_STATE_PATH,
    readme_path: Path | str = README_PATH,
) -> str:
    """Load game state, render `README.md`, and atomically write it to *readme_path*."""
    state = load_game_state(state_path)
    content = render_readme(state)
    atomic_write_text(readme_path, content)
    return content


if __name__ == "__main__":
    update_readme()
