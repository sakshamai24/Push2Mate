"""Offline, deterministic SVG chessboard renderer for Push2Mate.

Generates a self-contained SVG chessboard ready for embedding in GitHub's README:
- 8x8 board with White at the bottom and rank/file coordinates around the frame.
- Vector Staunton chess pieces (from python-chess) requiring zero external fonts.
- Exact project color palette (#F0D9B5, #B58863, #FACC15, #161B22).
- Highlights for the most recent move (origin and destination squares).
- Radial glow indicator when a king is in check.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import chess
import chess.svg

from scripts.chess_engine import load_game_state, rebuild_board
from scripts.utils import CHESSBOARD_SVG_PATH, GAME_STATE_PATH, atomic_write_text

# Palette specifications
COLOR_LIGHT_SQUARE = "#F0D9B5"
COLOR_DARK_SQUARE = "#B58863"
COLOR_HIGHLIGHT = "#FACC15"
COLOR_BACKGROUND = "#161B22"
COLOR_FRAME_BORDER = "#30363D"
COLOR_BOARD_BORDER = "#0D1117"
COLOR_COORD_TEXT = "#C9D1D9"
COLOR_CHECK = "#EF4444"
COLOR_CHECK_RING = "#DC2626"

# Board layout geometry
SQUARE_SIZE = 64
BOARD_PIXELS = SQUARE_SIZE * 8  # 512
MARGIN = 44
CANVAS_SIZE = BOARD_PIXELS + (MARGIN * 2)  # 600
PIECE_PADDING = 4
PIECE_SCALE = (SQUARE_SIZE - (PIECE_PADDING * 2)) / 45.0  # Staunton defs are 45x45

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

FILES = "abcdefgh"
RANKS = "87654321"


def _square_coords(square: chess.Square) -> tuple[int, int]:
    """Return top-left `(x, y)` pixel coordinates for *square* (White at bottom)."""
    file_idx = chess.square_file(square)  # 0 (a) .. 7 (h)
    rank_idx = chess.square_rank(square)  # 0 (1) .. 7 (8)
    x = MARGIN + (file_idx * SQUARE_SIZE)
    y = MARGIN + ((7 - rank_idx) * SQUARE_SIZE)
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
            f'viewBox="0 0 {CANVAS_SIZE} {CANVAS_SIZE}" '
            f'width="{CANVAS_SIZE}" height="{CANVAS_SIZE}" '
            f'role="img" aria-label="GitHub Chess Arena Board">'
        ),
        "  <title>GitHub Chess Arena</title>",
        "  <defs>",
        '    <radialGradient id="check-glow" cx="50%" cy="50%" r="50%">',
        f'      <stop offset="0%" stop-color="{COLOR_CHECK}" stop-opacity="0.88"/>',
        f'      <stop offset="68%" stop-color="{COLOR_CHECK}" stop-opacity="0.50"/>',
        f'      <stop offset="100%" stop-color="{COLOR_CHECK}" stop-opacity="0.0"/>',
        "    </radialGradient>",
    ]

    for symbol in sorted(PIECE_IDS.keys()):
        lines.append(f"    {chess.svg.PIECES[symbol]}")

    lines.append("  </defs>")

    lines.extend(
        [
            f'  <rect id="canvas-bg" x="1" y="1" width="{CANVAS_SIZE - 2}" '
            f'height="{CANVAS_SIZE - 2}" rx="14" fill="{COLOR_BACKGROUND}" '
            f'stroke="{COLOR_FRAME_BORDER}" stroke-width="2"/>',
            f'  <rect id="board-frame" x="{MARGIN - 2}" y="{MARGIN - 2}" '
            f'width="{BOARD_PIXELS + 4}" height="{BOARD_PIXELS + 4}" rx="4" '
            f'fill="{COLOR_BOARD_BORDER}"/>',
        ]
    )

    # 8x8 Squares (rank 8 top -> rank 1 bottom, file a -> h)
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
                f'width="{SQUARE_SIZE}" height="{SQUARE_SIZE}" fill="{fill}"/>'
            )
    lines.append("  </g>")

    # Last move highlights (origin and destination squares)
    if from_sq is not None or to_sq is not None:
        lines.append('  <g id="last-move-highlight">')
        if from_sq is not None:
            fx, fy = _square_coords(from_sq)
            fname = chess.square_name(from_sq)
            lines.append(
                f'    <rect id="highlight-from-{fname}" x="{fx}" y="{fy}" '
                f'width="{SQUARE_SIZE}" height="{SQUARE_SIZE}" '
                f'fill="{COLOR_HIGHLIGHT}" fill-opacity="0.42"/>'
            )
            lines.append(
                f'    <rect x="{fx + 2}" y="{fy + 2}" '
                f'width="{SQUARE_SIZE - 4}" height="{SQUARE_SIZE - 4}" '
                f'fill="none" stroke="{COLOR_HIGHLIGHT}" stroke-width="2" '
                f'stroke-opacity="0.85"/>'
            )
        if to_sq is not None:
            tx, ty = _square_coords(to_sq)
            tname = chess.square_name(to_sq)
            lines.append(
                f'    <rect id="highlight-to-{tname}" x="{tx}" y="{ty}" '
                f'width="{SQUARE_SIZE}" height="{SQUARE_SIZE}" '
                f'fill="{COLOR_HIGHLIGHT}" fill-opacity="0.58"/>'
            )
            lines.append(
                f'    <rect x="{tx + 2}" y="{ty + 2}" '
                f'width="{SQUARE_SIZE - 4}" height="{SQUARE_SIZE - 4}" '
                f'fill="none" stroke="{COLOR_HIGHLIGHT}" stroke-width="2.5"/>'
            )
        lines.append("  </g>")

    if checked_sq is not None:
        cx, cy = _square_coords(checked_sq)
        cname = chess.square_name(checked_sq)
        lines.append('  <g id="check-indicator">')
        lines.append(
            f'    <rect id="check-{cname}" x="{cx}" y="{cy}" '
            f'width="{SQUARE_SIZE}" height="{SQUARE_SIZE}" fill="url(#check-glow)"/>'
        )
        lines.append(
            f'    <rect x="{cx + 2}" y="{cy + 2}" '
            f'width="{SQUARE_SIZE - 4}" height="{SQUARE_SIZE - 4}" '
            f'fill="none" stroke="{COLOR_CHECK_RING}" stroke-width="3" '
            f'stroke-opacity="0.9"/>'
        )
        lines.append("  </g>")

    font_family = "ui-sans-serif, system-ui, -apple-system, Segoe UI, Helvetica, Arial, sans-serif"
    lines.append(
        f'  <g id="coordinates" fill="{COLOR_COORD_TEXT}" '
        f'font-family="{font_family}" font-size="14" font-weight="600" '
        f'text-anchor="middle" dominant-baseline="central">'
    )
    for file_idx, file_char in enumerate(FILES):
        x_center = MARGIN + (file_idx * SQUARE_SIZE) + (SQUARE_SIZE // 2)
        lines.append(f'    <text x="{x_center}" y="{MARGIN // 2}">{file_char}</text>')
        lines.append(
            f'    <text x="{x_center}" y="{MARGIN + BOARD_PIXELS + (MARGIN // 2)}">'
            f"{file_char}</text>"
        )
    for row_idx, rank_char in enumerate(RANKS):
        y_center = MARGIN + (row_idx * SQUARE_SIZE) + (SQUARE_SIZE // 2)
        lines.append(f'    <text x="{MARGIN // 2}" y="{y_center}">{rank_char}</text>')
        lines.append(
            f'    <text x="{MARGIN + BOARD_PIXELS + (MARGIN // 2)}" y="{y_center}">'
            f"{rank_char}</text>"
        )
    lines.append("  </g>")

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
                f'transform="translate({px},{py}) scale({PIECE_SCALE:.4f})">'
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
