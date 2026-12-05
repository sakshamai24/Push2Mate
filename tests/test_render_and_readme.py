"""Unit tests for Phase 3 SVG renderer and README generator."""

from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

import chess

from scripts.chess_engine import apply_move, create_initial_state, save_game_state
from scripts.render_board import (
    COLOR_BACKGROUND,
    COLOR_DARK_SQUARE,
    COLOR_HIGHLIGHT,
    COLOR_LIGHT_SQUARE,
    generate_board_svg,
    render_board_svg,
    render_state_svg,
)
from scripts.update_readme import render_readme, update_readme

SVG_NS = "{http://www.w3.org/2000/svg}"


def test_svg_is_valid_xml_deterministic_and_uses_palette() -> None:
    state = create_initial_state()
    svg1 = render_state_svg(state)
    svg2 = render_state_svg(state)

    # Strictly deterministic output
    assert svg1 == svg2

    # Valid XML document
    root = ET.fromstring(svg1)
    assert root.tag == f"{SVG_NS}svg"

    # Required colors present
    assert COLOR_LIGHT_SQUARE in svg1
    assert COLOR_DARK_SQUARE in svg1
    assert COLOR_BACKGROUND in svg1

    # 64 squares rendered with correct chessboard polarity
    squares_group = root.find(f".//{SVG_NS}g[@id='squares']")
    assert squares_group is not None
    rects = squares_group.findall(f"{SVG_NS}rect")
    assert len(rects) == 64

    rect_by_id = {r.attrib["id"]: r for r in rects}
    assert rect_by_id["sq-a1"].attrib["fill"] == COLOR_DARK_SQUARE
    assert rect_by_id["sq-h1"].attrib["fill"] == COLOR_LIGHT_SQUARE
    assert rect_by_id["sq-a8"].attrib["fill"] == COLOR_LIGHT_SQUARE
    assert rect_by_id["sq-h8"].attrib["fill"] == COLOR_DARK_SQUARE

    # White at bottom: rank 1 y > rank 8 y
    assert int(rect_by_id["sq-e1"].attrib["y"]) > int(rect_by_id["sq-e8"].attrib["y"])

    # Initial position has 32 pieces
    pieces_group = root.find(f".//{SVG_NS}g[@id='pieces']")
    assert pieces_group is not None
    assert len(pieces_group.findall(f"{SVG_NS}g")) == 32

    # Coordinates a-h and 1-8 present
    coords_group = root.find(f".//{SVG_NS}g[@id='coordinates']")
    assert coords_group is not None
    coord_texts = {t.text for t in coords_group.findall(f"{SVG_NS}text")}
    assert set("abcdefgh12345678").issubset(coord_texts)

    # No scripts or external resource loads (only standard W3C xmlns URIs allowed)
    assert "<script" not in svg1.lower()
    assert "https://" not in svg1.lower()
    assert 'href="http' not in svg1.lower()
    assert "url(http" not in svg1.lower()


def test_svg_highlights_last_move_and_check_indicator() -> None:
    # 1. e4 f6 2. Qh5+ -> last move d1 -> h5, Black king on e8 in check
    state = create_initial_state(white_player="alice", black_player="bob")
    for idx, (uci, player) in enumerate(
        [("e2e4", "alice"), ("f7f6", "bob"), ("d1h5", "alice")], start=1
    ):
        res = apply_move(state, uci, player=player, pr_number=idx)
        assert res.applied
        state = res.state

    svg = render_state_svg(state)
    root = ET.fromstring(svg)

    assert COLOR_HIGHLIGHT in svg
    assert root.find(f".//{SVG_NS}rect[@id='highlight-from-d1']") is not None
    assert root.find(f".//{SVG_NS}rect[@id='highlight-to-h5']") is not None
    assert root.find(f".//{SVG_NS}rect[@id='check-e8']") is not None

    # White queen moved from d1 to h5
    assert root.find(f".//{SVG_NS}g[@id='piece-d1']") is None
    assert root.find(f".//{SVG_NS}g[@id='piece-h5']") is not None


def test_generate_board_svg_and_update_readme_end_to_end(tmp_path: Path) -> None:
    state_path = tmp_path / "game_state.json"
    pgn_path = tmp_path / "game.pgn"
    svg_path = tmp_path / "chessboard.svg"
    readme_path = tmp_path / "README.md"

    state = create_initial_state()
    state = apply_move(state, "e2e4", player="alice", pr_number=1).state
    state = apply_move(state, "e7e5", player="bob", pr_number=2).state
    state = apply_move(state, "g1f3", player="alice", pr_number=3).state
    save_game_state(state, state_path=state_path, pgn_path=pgn_path)

    svg = generate_board_svg(state_path=state_path, output_path=svg_path)
    assert svg_path.exists()
    assert svg_path.read_text(encoding="utf-8") == svg
    assert 'id="highlight-from-g1"' in svg
    assert 'id="highlight-to-f3"' in svg

    readme = update_readme(state_path=state_path, readme_path=readme_path)
    assert readme_path.exists()
    assert readme_path.read_text(encoding="utf-8") == readme

    # Verify required README sections & content
    assert "# GitHub Chess Arena" in readme
    assert "![GitHub Chess Board](assets/chessboard.svg)" in readme
    assert "## Game Information" in readme
    assert "## Move History" in readme
    assert "## How to Play" in readme
    assert "## Contribution Rules" in readme
    assert "`@alice`" in readme
    assert "`@bob`" in readme
    assert "Black to move" in readme
    assert "| 1 | `e4` | `e5` |" in readme
    assert "| 2 | `Nf3` | `—` |" in readme
    assert "**Nf3** (`g1f3`)" in readme


def test_readme_initial_and_game_over_states() -> None:
    initial = create_initial_state()
    initial_md = render_readme(initial)
    assert "White to move" in initial_md
    assert "_No moves played yet." in initial_md
    assert "_Waiting for player_" in initial_md

    # Fool's Mate -> checkmate display
    state = create_initial_state(white_player="alice", black_player="bob")
    for idx, (uci, player) in enumerate(
        [("f2f3", "alice"), ("e7e5", "bob"), ("g2g4", "alice"), ("d8h4", "bob")], start=1
    ):
        state = apply_move(state, uci, player=player, pr_number=idx).state

    over_md = render_readme(state)
    assert "Checkmate! Black wins." in over_md
    assert "Game Over" in over_md
    assert "0-1" in over_md


def test_render_board_svg_direct_board_check_fallback() -> None:
    # Even without explicit check_square argument, board.is_check() is detected
    board = chess.Board("4k3/8/8/8/8/8/4Q3/4K3 b - - 0 1")
    svg = render_board_svg(board)
    assert 'id="check-e8"' in svg
