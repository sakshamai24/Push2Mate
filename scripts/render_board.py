"""Offline, deterministic SVG chessboard renderer for Push2Mate.

Implements a crisp editorial blue-and-white chessboard design inspired by
classic printed chess diagrams:
- Clean white canvas with asymmetric margins (ranks 8-1 on left, files a-h on bottom).
- Sky blue (#99CCFF) light squares and deep ocean blue (#006699) dark squares
  separated by crisp 1px black grid lines and a clean black outer frame.
- Custom high-contrast black-and-white vector chess pieces (masonry rooks,
  mitred cross bishops, 5-point dotted queens, arched-crown kings, sleek knights
  and pawns) requiring zero external fonts or assets.
- Golden last-move highlights (#FACC15) and radial crimson check indicator (#EF4444).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import chess

from scripts.chess_engine import load_game_state, rebuild_board
from scripts.utils import CHESSBOARD_SVG_PATH, GAME_STATE_PATH, atomic_write_text

# Editorial blue-and-white palette
COLOR_LIGHT_SQUARE = "#99CCFF"
COLOR_DARK_SQUARE = "#006699"
COLOR_HIGHLIGHT = "#FACC15"
COLOR_BACKGROUND = "#FFFFFF"
COLOR_GRID_LINE = "#000000"
COLOR_COORD_TEXT = "#000000"
COLOR_CHECK = "#EF4444"
COLOR_CHECK_RING = "#DC2626"

# Layout geometry (664x664 square canvas with left/bottom coordinate gutters)
SQUARE_SIZE = 72
BOARD_PIXELS = SQUARE_SIZE * 8  # 576
MARGIN_LEFT = 56
MARGIN_TOP = 32
MARGIN_RIGHT = 32
MARGIN_BOTTOM = 56
CANVAS_WIDTH = MARGIN_LEFT + BOARD_PIXELS + MARGIN_RIGHT  # 664
CANVAS_HEIGHT = MARGIN_TOP + BOARD_PIXELS + MARGIN_BOTTOM  # 664

# Each piece definition is authored in a crisp 64x64 local coordinate box
PIECE_BOX = 64.0
PIECE_PADDING = 4.0
PIECE_SCALE = (SQUARE_SIZE - (PIECE_PADDING * 2)) / PIECE_BOX  # 1.0000 exact!

PIECE_IDS: dict[str, str] = {
    "B": "white-bishop",
    "K": "white-king",
    "N": "white-knight",
    "P": "white-pawn",
    "Q": "white-queen",
    "R": "white-rook",
    "b": "black-bishop",
    "k": "black-king",
    "n": "black-knight",
    "p": "black-pawn",
    "q": "black-queen",
    "r": "black-rook",
}

# Hand-crafted vector chess pieces on a 64x64 coordinate box matching the
# crisp editorial black-and-white diagram style.
PIECE_DEFS: dict[str, str] = {
    "R": (
        '<g id="white-rook" stroke="#000000" stroke-width="1.5" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M16 9h7v5h5V9h8v5h5V9h7v10H16Z" fill="#FFFFFF"/>'
        '<rect x="16" y="18" width="32" height="3.2" fill="#000000"/>'
        '<path d="M21 21.2h22L46 47H18Z" fill="#FFFFFF"/>'
        '<line x1="20.2" y1="27.5" x2="43.8" y2="27.5" stroke-width="1.1"/>'
        '<line x1="19.5" y1="34" x2="44.5" y2="34" stroke-width="1.1"/>'
        '<line x1="18.7" y1="40.5" x2="45.3" y2="40.5" stroke-width="1.1"/>'
        '<line x1="32" y1="21.2" x2="32" y2="27.5" stroke-width="1.1"/>'
        '<line x1="26" y1="27.5" x2="26" y2="34" stroke-width="1.1"/>'
        '<line x1="38" y1="27.5" x2="38" y2="34" stroke-width="1.1"/>'
        '<line x1="32" y1="34" x2="32" y2="40.5" stroke-width="1.1"/>'
        '<line x1="25" y1="40.5" x2="25" y2="47" stroke-width="1.1"/>'
        '<line x1="39" y1="40.5" x2="39" y2="47" stroke-width="1.1"/>'
        '<path d="M16 47h32l2 4.5H14Z" fill="#000000"/>'
        '<rect x="14" y="51.5" width="36" height="5" fill="#FFFFFF"/>'
        "</g>"
    ),
    "r": (
        '<g id="black-rook" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M16 9h7v5h5V9h8v5h5V9h7v10l-2 2.2L46 47l4 4.5v5H14v-5l4-4.5 3-25.8L16 19Z" '
        'fill="#000000" stroke="#000000" stroke-width="1.2"/>'
        '<rect x="16.5" y="17.5" width="31" height="2.4" fill="#FFFFFF"/>'
        '<g stroke="#FFFFFF" stroke-width="1.2">'
        '<line x1="20.4" y1="27.5" x2="43.6" y2="27.5"/>'
        '<line x1="19.7" y1="34" x2="44.3" y2="34"/>'
        '<line x1="18.9" y1="40.5" x2="45.1" y2="40.5"/>'
        '<line x1="32" y1="20.2" x2="32" y2="27.5"/>'
        '<line x1="26" y1="27.5" x2="26" y2="34"/>'
        '<line x1="38" y1="27.5" x2="38" y2="34"/>'
        '<line x1="32" y1="34" x2="32" y2="40.5"/>'
        '<line x1="25" y1="40.5" x2="25" y2="47"/>'
        '<line x1="39" y1="40.5" x2="39" y2="47"/>'
        "</g>"
        '<rect x="15.5" y="47.2" width="33" height="2.5" fill="#FFFFFF"/>'
        '<line x1="14.5" y1="53.5" x2="49.5" y2="53.5" stroke="#FFFFFF" stroke-width="1.2"/>'
        "</g>"
    ),
    "N": (
        '<g id="white-knight" stroke="#000000" stroke-width="1.5" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M18 56.5h30.5c1.8-7.5 2.3-16.5 0.5-25.5-1.8-9.2-7.8-15.6-16.5-17.8'
        'L30.5 8.5l-3.8 4.2-2.7-3.2-1.5 5.2c-4.2 3.2-7 8.4-8.8 14.3-0.7 2.2-0.3 4.2 1.2 5.1'
        ' 1.4 0.8 3.2 0.2 4.3-0.9 0.9 1.2 2.8 1.2 4.4-0.1 2.2-1.8 4.4-4 6.2-5.4'
        '-1.5 5.3-7.8 9.7-10.3 17.5-1.1 3.5-1.5 7.2-1.5 11.3Z" fill="#FFFFFF"/>'
        '<path d="M35.5 17.5c5.8 3.8 9.2 10.2 9.8 19.5 0.4 6.3-0.5 12.6-2.2 19.5" '
        'fill="none" stroke-width="1.3"/>'
        '<circle cx="23.5" cy="19.5" r="1.4" fill="#000000"/>'
        '<path d="M21 17.2c1.6-0.9 3.6-0.9 5 0" fill="none" stroke-width="1.2"/>'
        '<circle cx="17.2" cy="30.2" r="1.1" fill="#000000"/>'
        '<path d="M16.2 33.8c1.7-0.5 3.1-1.3 4.1-2.2" fill="none" stroke-width="1.1"/>'
        "</g>"
    ),
    "n": (
        '<g id="black-knight" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M18 56.5h30.5c1.8-7.5 2.3-16.5 0.5-25.5-1.8-9.2-7.8-15.6-16.5-17.8'
        'L30.5 8.5l-3.8 4.2-2.7-3.2-1.5 5.2c-4.2 3.2-7 8.4-8.8 14.3-0.7 2.2-0.3 4.2 1.2 5.1'
        ' 1.4 0.8 3.2 0.2 4.3-0.9 0.9 1.2 2.8 1.2 4.4-0.1 2.2-1.8 4.4-4 6.2-5.4'
        '-1.5 5.3-7.8 9.7-10.3 17.5-1.1 3.5-1.5 7.2-1.5 11.3Z" '
        'fill="#000000" stroke="#000000" stroke-width="1.2"/>'
        '<path d="M35.5 17.5c5.8 3.8 9.2 10.2 9.8 19.5 0.4 6.3-0.5 12.6-2.2 19.5" '
        'fill="none" stroke="#FFFFFF" stroke-width="1.3"/>'
        '<circle cx="23.5" cy="19.5" r="1.5" fill="#FFFFFF"/>'
        '<path d="M21 17c1.6-0.9 3.6-0.9 5 0" fill="none" stroke="#FFFFFF" stroke-width="1.1"/>'
        '<circle cx="17.3" cy="30.2" r="1.1" fill="#FFFFFF"/>'
        '<path d="M22.5 33.4c2.4-1.6 4.9-3.9 7.2-6.1" fill="none" stroke="#FFFFFF" stroke-width="1.1"/>'
        "</g>"
    ),
    "B": (
        '<g id="white-bishop" stroke="#000000" stroke-width="1.5" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="32" cy="9.5" r="2.7" fill="#FFFFFF"/>'
        '<path d="M32 12.2c8.8 4.5 13.8 12.5 13 21.8-0.5 5.4-3.2 8.7-5.5 10.5H24.5'
        'c-2.3-1.8-5-5.1-5.5-10.5-0.8-9.3 4.2-17.3 13-21.8Z" fill="#FFFFFF"/>'
        '<path d="M30.2 21.5h3.6v4.7h4.7v3.6h-4.7v4.7h-3.6v-4.7h-4.7v-3.6h4.7Z" '
        'fill="#000000" stroke="none"/>'
        '<rect x="23" y="44.5" width="18" height="3.8" rx="1.2" fill="#FFFFFF"/>'
        '<path d="M23 48.3h18l2 3.2c2.8 0.8 5 2 6.2 4.3-4.6 1.2-10.5-1.1-17.2-2.2'
        '-6.7 1.1-12.6 3.4-17.2 2.2 1.2-2.3 3.4-3.5 6.2-4.3Z" fill="#FFFFFF"/>'
        '<path d="M21 51.5h22" fill="none" stroke-width="1.3"/>'
        "</g>"
    ),
    "b": (
        '<g id="black-bishop" stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="32" cy="9.5" r="2.7" fill="#000000"/>'
        '<path d="M32 12.2c8.8 4.5 13.8 12.5 13 21.8-0.5 5.4-3.2 8.7-5.5 10.5H24.5'
        'c-2.3-1.8-5-5.1-5.5-10.5-0.8-9.3 4.2-17.3 13-21.8Z" '
        'fill="#000000" stroke="#000000" stroke-width="1.2"/>'
        '<path d="M30.2 21.5h3.6v4.7h4.7v3.6h-4.7v4.7h-3.6v-4.7h-4.7v-3.6h4.7Z" fill="#FFFFFF"/>'
        '<rect x="23" y="44.5" width="18" height="3.8" rx="1.2" fill="#000000"/>'
        '<line x1="23.5" y1="45" x2="40.5" y2="45" stroke="#FFFFFF" stroke-width="1.5"/>'
        '<path d="M23 48.3h18l2 3.2c2.8 0.8 5 2 6.2 4.3-4.6 1.2-10.5-1.1-17.2-2.2'
        '-6.7 1.1-12.6 3.4-17.2 2.2 1.2-2.3 3.4-3.5 6.2-4.3Z" fill="#000000"/>'
        '<path d="M21.5 51.4h21" fill="none" stroke="#FFFFFF" stroke-width="1.4"/>'
        '<path d="M17.5 54.4c4.5 0.5 9.2-1.2 14.5-2.1 5.3 0.9 10 2.6 14.5 2.1" '
        'fill="none" stroke="#FFFFFF" stroke-width="1.3"/>'
        "</g>"
    ),
    "Q": (
        '<g id="white-queen" stroke="#000000" stroke-width="1.5" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M18 45.5L11 23l9 12.5L21 17l7.5 16.5L32 14.5l3.5 19L43 17l1 18.5'
        'L53 23l-7 22.5Z" fill="#FFFFFF"/>'
        '<circle cx="11" cy="21.5" r="2.2" fill="#FFFFFF"/>'
        '<circle cx="21" cy="15.5" r="2.2" fill="#FFFFFF"/>'
        '<circle cx="32" cy="13" r="2.3" fill="#FFFFFF"/>'
        '<circle cx="43" cy="15.5" r="2.2" fill="#FFFFFF"/>'
        '<circle cx="53" cy="21.5" r="2.2" fill="#FFFFFF"/>'
        '<path d="M17.5 45.5q14.5-3.8 29 0v5.5q-14.5-3.2-29 0Z" fill="#FFFFFF"/>'
        '<path d="M17.5 51q14.5-3.2 29 0v4.2q-14.5 3.6-29 0Z" fill="#FFFFFF"/>'
        '<g fill="#000000" stroke="none">'
        '<circle cx="22" cy="47.8" r="1.3"/>'
        '<circle cx="27" cy="46.8" r="1.3"/>'
        '<circle cx="32" cy="46.5" r="1.3"/>'
        '<circle cx="37" cy="46.8" r="1.3"/>'
        '<circle cx="42" cy="47.8" r="1.3"/>'
        "</g>"
        "</g>"
    ),
    "q": (
        '<g id="black-queen" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M18 45.5L11 23l9 12.5L21 17l7.5 16.5L32 14.5l3.5 19L43 17l1 18.5'
        'L53 23l-7 22.5Z" fill="#000000" stroke="#FFFFFF" stroke-width="0.7"/>'
        '<circle cx="11" cy="21.5" r="2.2" fill="#000000" stroke="#FFFFFF" stroke-width="0.6"/>'
        '<circle cx="21" cy="15.5" r="2.2" fill="#000000" stroke="#FFFFFF" stroke-width="0.6"/>'
        '<circle cx="32" cy="13" r="2.3" fill="#000000" stroke="#FFFFFF" stroke-width="0.6"/>'
        '<circle cx="43" cy="15.5" r="2.2" fill="#000000" stroke="#FFFFFF" stroke-width="0.6"/>'
        '<circle cx="53" cy="21.5" r="2.2" fill="#000000" stroke="#FFFFFF" stroke-width="0.6"/>'
        '<path d="M17.5 45.5q14.5-3.8 29 0v9.7q-14.5 3.6-29 0Z" fill="#000000"/>'
        '<path d="M13 26.5l6.8 11.2M22 20.5l5.8 14.2M32 17.5v16.5M42 20.5l-5.8 14.2M51 26.5l-6.8 11.2" '
        'stroke="#FFFFFF" stroke-width="1.05"/>'
        '<path d="M18 45.2q14-3.6 28 0" fill="none" stroke="#FFFFFF" stroke-width="1.2"/>'
        '<path d="M18 50.8q14-3.2 28 0" fill="none" stroke="#FFFFFF" stroke-width="1.3"/>'
        '<path d="M19 54.6q13 3.2 26 0" fill="none" stroke="#FFFFFF" stroke-width="1.1"/>'
        '<g fill="#FFFFFF">'
        '<circle cx="22" cy="47.6" r="1.3"/>'
        '<circle cx="27" cy="46.6" r="1.3"/>'
        '<circle cx="32" cy="46.3" r="1.3"/>'
        '<circle cx="37" cy="46.6" r="1.3"/>'
        '<circle cx="42" cy="47.6" r="1.3"/>'
        "</g>"
        "</g>"
    ),
    "K": (
        '<g id="white-king" stroke="#000000" stroke-width="1.5" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="27.5" y="7" width="9" height="8" rx="1" fill="#FFFFFF"/>'
        '<path d="M32 8.6v4.8M29.6 11h4.8" stroke="#000000" stroke-width="1.6"/>'
        '<path d="M21 44.5C15.5 36.5 13 26 17.5 21.5c3.5-3.5 9.5-2.5 12.5 2.5'
        'L32 16l2 8c3-5 9-6 12.5-2.5 4.5 4.5 2 15-3.5 23Z" fill="#FFFFFF"/>'
        '<path d="M26 44.5C24.8 34 27 23.5 32 18.5c5 5 7.2 15.5 6 26" '
        'fill="#FFFFFF" stroke="#000000" stroke-width="1.4"/>'
        '<path d="M21.5 26.5c-2.2 2.4-1.8 8.8 1.5 14.5M42.5 26.5c2.2 2.4 1.8 8.8-1.5 14.5" '
        'fill="none" stroke="#000000" stroke-width="1.2"/>'
        '<path d="M32 23v18.5" fill="none" stroke="#000000" stroke-width="1.2"/>'
        '<path d="M19.5 44.5q12.5-3.4 25 0v5.8q-12.5-3-25 0Z" fill="#FFFFFF"/>'
        '<path d="M19.5 50.3q12.5-3 25 0v4.8q-12.5 3.4-25 0Z" fill="#FFFFFF"/>'
        '<g fill="#000000" stroke="none">'
        '<circle cx="23.5" cy="47.2" r="1.2"/>'
        '<circle cx="27.8" cy="46.4" r="1.2"/>'
        '<circle cx="32" cy="46.1" r="1.2"/>'
        '<circle cx="36.2" cy="46.4" r="1.2"/>'
        '<circle cx="40.5" cy="47.2" r="1.2"/>'
        "</g>"
        "</g>"
    ),
    "k": (
        '<g id="black-king" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="27.5" y="7" width="9" height="8" rx="1" fill="#000000"/>'
        '<path d="M32 8.6v4.8M29.6 11h4.8" stroke="#FFFFFF" stroke-width="1.7"/>'
        '<path d="M21 44.5C15.5 36.5 13 26 17.5 21.5c3.5-3.5 9.5-2.5 12.5 2.5'
        'L32 16l2 8c3-5 9-6 12.5-2.5 4.5 4.5 2 15-3.5 23Z" '
        'fill="#000000" stroke="#000000" stroke-width="1.2"/>'
        '<path d="M22.2 26c-2.6 2.5-2 9.4 1.6 15.2 2.2-0.5 3.2-0.6 4.2-0.8-1.5-6-1.8-11.5-5.8-14.4Z" '
        'fill="none" stroke="#FFFFFF" stroke-width="1.4"/>'
        '<path d="M41.8 26c2.6 2.5 2 9.4-1.6 15.2-2.2-0.5-3.2-0.6-4.2-0.8 1.5-6 1.8-11.5 5.8-14.4Z" '
        'fill="none" stroke="#FFFFFF" stroke-width="1.4"/>'
        '<path d="M32 22.5c-2.6 4-3.2 11.2-2.2 18.2h4.4c1-7 0.4-14.2-2.2-18.2Z" '
        'fill="none" stroke="#FFFFFF" stroke-width="1.4"/>'
        '<path d="M19.5 44.5q12.5-3.4 25 0v10.6q-12.5 3.4-25 0Z" fill="#000000"/>'
        '<path d="M20 44.6q12-3.2 24 0" fill="none" stroke="#FFFFFF" stroke-width="1.3"/>'
        '<path d="M20 50.3q12-3 24 0" fill="none" stroke="#FFFFFF" stroke-width="1.3"/>'
        '<path d="M20.5 54.4q11.5 3 23 0" fill="none" stroke="#FFFFFF" stroke-width="1.1"/>'
        '<g fill="#FFFFFF">'
        '<circle cx="23.5" cy="47.2" r="1.2"/>'
        '<circle cx="27.8" cy="46.4" r="1.2"/>'
        '<circle cx="32" cy="46.1" r="1.2"/>'
        '<circle cx="36.2" cy="46.4" r="1.2"/>'
        '<circle cx="40.5" cy="47.2" r="1.2"/>'
        "</g>"
        "</g>"
    ),
    "P": (
        '<g id="white-pawn" stroke="#000000" stroke-width="1.5" '
        'stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="32" cy="17.5" r="7.2" fill="#FFFFFF"/>'
        '<path d="M25.5 24.5q6.5 2 13 0c0.8 2-0.5 3.6-2.2 4.1q-4.3 1-8.6 0c-1.7-0.5-3-2.1-2.2-4.1Z" '
        'fill="#FFFFFF"/>'
        '<path d="M27.6 28.6c-0.6 8.2-3.4 15.8-8.6 20.6h26c-5.2-4.8-8-12.4-8.6-20.6Z" '
        'fill="#FFFFFF"/>'
        '<path d="M17.5 49.2q14.5-2.2 29 0l1.5 3.6q-16 3-32 0Z" fill="#FFFFFF"/>'
        '<path d="M15.8 52.8q16.2 3 32.4 0v2.6q-16.2 3.2-32.4 0Z" fill="#FFFFFF"/>'
        "</g>"
    ),
    "p": (
        '<g id="black-pawn" stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="32" cy="17.5" r="7.2" fill="#000000"/>'
        '<path d="M25.5 24.5q6.5 2 13 0c0.8 2-0.5 3.6-2.2 4.1-0.6 8.2 2.2 15.8 8.7 20.6'
        'l1.5 0l1.5 3.6v2.6q-16 3.2-32 0v-2.6l1.5-3.6h1.5c6.5-4.8 9.3-12.4 8.7-20.6'
        '-1.7-0.5-3-2.1-2.2-4.1Z" fill="#000000"/>'
        '<path d="M28.2 13.5a5 5 0 0 0-1.6 6.2" fill="none" stroke="#FFFFFF" stroke-width="1.2"/>'
        '<path d="M26 24.6q6 1.8 12 0" fill="none" stroke="#FFFFFF" stroke-width="1"/>'
        '<path d="M26.8 27.6q5.2 1.3 10.4 0" fill="none" stroke="#FFFFFF" stroke-width="1"/>'
        '<path d="M19 49.6q13 2.2 26 0" fill="none" stroke="#FFFFFF" stroke-width="1.2"/>'
        '<path d="M16.5 53q15.5 2.8 31 0" fill="none" stroke="#FFFFFF" stroke-width="1.2"/>'
        "</g>"
    ),
}

FILES = "abcdefgh"
RANKS = "87654321"


def _square_coords(square: chess.Square) -> tuple[int, int]:
    """Return top-left `(x, y)` pixel coordinates for *square* (White at bottom)."""
    file_idx = chess.square_file(square)  # 0 (a) .. 7 (h)
    rank_idx = chess.square_rank(square)  # 0 (1) .. 7 (8)
    x = MARGIN_LEFT + (file_idx * SQUARE_SIZE)
    y = MARGIN_TOP + ((7 - rank_idx) * SQUARE_SIZE)
    return x, y


def _parse_square_name(name: str | None) -> chess.Square | None:
    if not name or not isinstance(name, str):
        return None
    try:
        return chess.parse_square(name.strip().lower())
    except ValueError:
        return None


def render_board_svg(
    board: chess.Board,
    last_move_from: str | None = None,
    last_move_to: str | None = None,
    check_square: str | None = None,
) -> str:
    """Render *board* into a deterministic, self-contained SVG string."""
    from_sq = _parse_square_name(last_move_from)
    to_sq = _parse_square_name(last_move_to)

    checked_sq = _parse_square_name(check_square)
    if checked_sq is None and board.is_check():
        checked_sq = board.king(board.turn)

    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'viewBox="0 0 {CANVAS_WIDTH} {CANVAS_HEIGHT}" '
            f'width="{CANVAS_WIDTH}" height="{CANVAS_HEIGHT}" '
            f'role="img" aria-label="GitHub Chess Arena Board">'
        ),
        "  <title>GitHub Chess Arena</title>",
        "  <defs>",
        '    <radialGradient id="check-glow" cx="50%" cy="50%" r="50%">',
        f'      <stop offset="0%" stop-color="{COLOR_CHECK}" stop-opacity="0.88"/>',
        f'      <stop offset="68%" stop-color="{COLOR_CHECK}" stop-opacity="0.52"/>',
        f'      <stop offset="100%" stop-color="{COLOR_CHECK}" stop-opacity="0.0"/>',
        "    </radialGradient>",
    ]

    # Embed all 12 custom editorial vector piece definitions in deterministic order.
    for symbol in sorted(PIECE_IDS.keys()):
        lines.append(f"    {PIECE_DEFS[symbol]}")

    lines.append("  </defs>")

    # Crisp white editorial canvas background
    lines.append(
        f'  <rect id="canvas-bg" x="0" y="0" width="{CANVAS_WIDTH}" '
        f'height="{CANVAS_HEIGHT}" fill="{COLOR_BACKGROUND}"/>'
    )

    # 8x8 Squares with crisp black grid lines (rank 8 top -> rank 1 bottom, file a -> h)
    lines.append('  <g id="squares">')
    for rank_idx in range(7, -1, -1):
        for file_idx in range(8):
            sq = chess.square(file_idx, rank_idx)
            sq_name = chess.square_name(sq)
            x, y = _square_coords(sq)
            is_light = (file_idx + rank_idx) % 2 == 1
            fill = COLOR_LIGHT_SQUARE if is_light else COLOR_DARK_SQUARE
            lines.append(
                f'    <rect id="sq-{sq_name}" x="{x}" y="{y}" '
                f'width="{SQUARE_SIZE}" height="{SQUARE_SIZE}" '
                f'fill="{fill}" stroke="{COLOR_GRID_LINE}" stroke-width="1"/>'
            )
    lines.append("  </g>")

    # Last move highlights (origin and destination squares)
    if from_sq is not None or to_sq is not None:
        lines.append('  <g id="last-move-highlight">')
        if from_sq is not None:
            fx, fy = _square_coords(from_sq)
            fname = chess.square_name(from_sq)
            lines.append(
                f'    <rect id="highlight-from-{fname}" x="{fx + 1}" y="{fy + 1}" '
                f'width="{SQUARE_SIZE - 2}" height="{SQUARE_SIZE - 2}" '
                f'fill="{COLOR_HIGHLIGHT}" fill-opacity="0.45"/>'
            )
            lines.append(
                f'    <rect x="{fx + 2}" y="{fy + 2}" '
                f'width="{SQUARE_SIZE - 4}" height="{SQUARE_SIZE - 4}" '
                f'fill="none" stroke="{COLOR_HIGHLIGHT}" stroke-width="2.5" '
                f'stroke-opacity="0.9"/>'
            )
        if to_sq is not None:
            tx, ty = _square_coords(to_sq)
            tname = chess.square_name(to_sq)
            lines.append(
                f'    <rect id="highlight-to-{tname}" x="{tx + 1}" y="{ty + 1}" '
                f'width="{SQUARE_SIZE - 2}" height="{SQUARE_SIZE - 2}" '
                f'fill="{COLOR_HIGHLIGHT}" fill-opacity="0.62"/>'
            )
            lines.append(
                f'    <rect x="{tx + 2}" y="{ty + 2}" '
                f'width="{SQUARE_SIZE - 4}" height="{SQUARE_SIZE - 4}" '
                f'fill="none" stroke="{COLOR_HIGHLIGHT}" stroke-width="3"/>'
            )
        lines.append("  </g>")

    # Check indicator around the checked king
    if checked_sq is not None:
        cx, cy = _square_coords(checked_sq)
        cname = chess.square_name(checked_sq)
        lines.append('  <g id="check-indicator">')
        lines.append(
            f'    <rect id="check-{cname}" x="{cx + 1}" y="{cy + 1}" '
            f'width="{SQUARE_SIZE - 2}" height="{SQUARE_SIZE - 2}" fill="url(#check-glow)"/>'
        )
        lines.append(
            f'    <rect x="{cx + 2}" y="{cy + 2}" '
            f'width="{SQUARE_SIZE - 4}" height="{SQUARE_SIZE - 4}" '
            f'fill="none" stroke="{COLOR_CHECK_RING}" stroke-width="3" '
            f'stroke-opacity="0.95"/>'
        )
        lines.append("  </g>")

    # Crisp outer black border around the 8x8 board
    lines.append(
        f'  <rect id="board-frame" x="{MARGIN_LEFT}" y="{MARGIN_TOP}" '
        f'width="{BOARD_PIXELS}" height="{BOARD_PIXELS}" '
        f'fill="none" stroke="{COLOR_GRID_LINE}" stroke-width="1.8"/>'
    )

    # Editorial coordinates: ranks 8-1 on left, files a-h on bottom
    font_family = "Arial, Helvetica, ui-sans-serif, system-ui, sans-serif"
    lines.append(
        f'  <g id="coordinates" fill="{COLOR_COORD_TEXT}" '
        f'font-family="{font_family}" font-size="22" font-weight="400" '
        f'text-anchor="middle" dominant-baseline="central">'
    )
    for row_idx, rank_char in enumerate(RANKS):
        y_center = MARGIN_TOP + (row_idx * SQUARE_SIZE) + (SQUARE_SIZE // 2)
        lines.append(f'    <text x="{MARGIN_LEFT // 2}" y="{y_center}">{rank_char}</text>')
    for file_idx, file_char in enumerate(FILES):
        x_center = MARGIN_LEFT + (file_idx * SQUARE_SIZE) + (SQUARE_SIZE // 2)
        y_bottom = MARGIN_TOP + BOARD_PIXELS + (MARGIN_BOTTOM // 2)
        lines.append(f'    <text x="{x_center}" y="{y_bottom}">{file_char}</text>')
    lines.append("  </g>")

    # Pieces rendered in deterministic square order
    lines.append('  <g id="pieces">')
    for rank_idx in range(7, -1, -1):
        for file_idx in range(8):
            sq = chess.square(file_idx, rank_idx)
            piece = board.piece_at(sq)
            if piece is None:
                continue
            sq_name = chess.square_name(sq)
            piece_id = PIECE_IDS[piece.symbol()]
            x, y = _square_coords(sq)
            px = x + PIECE_PADDING
            py = y + PIECE_PADDING
            lines.append(
                f'    <g id="piece-{sq_name}" '
                f'transform="translate({px:.0f},{py:.0f}) scale({PIECE_SCALE:.4f})">'
                f'<use href="#{piece_id}" xlink:href="#{piece_id}"/></g>'
            )
    lines.append("  </g>")

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def render_state_svg(state: dict[str, Any]) -> str:
    """Render an SVG chessboard directly from a persisted game state dictionary."""
    board = rebuild_board(state)
    last_move = state.get("last_move") or {}
    return render_board_svg(
        board=board,
        last_move_from=last_move.get("from_square"),
        last_move_to=last_move.get("to_square"),
        check_square=state.get("check_square"),
    )


def generate_board_svg(
    state_path: Path | str = GAME_STATE_PATH,
    output_path: Path | str = CHESSBOARD_SVG_PATH,
) -> str:
    """Load game state, render the SVG, and atomically write it to *output_path*."""
    state = load_game_state(state_path)
    svg = render_state_svg(state)
    atomic_write_text(output_path, svg)
    return svg


if __name__ == "__main__":
    generate_board_svg()
