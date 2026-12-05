"""Unit tests for Phase 2 chess engine and persistent state in scripts/chess_engine.py."""

from __future__ import annotations

import io
from pathlib import Path

import chess
import chess.pgn
import pytest

from scripts.chess_engine import (
    GameStateError,
    apply_move,
    create_initial_state,
    get_san_move_pairs,
    initialize_game_files,
    load_game_state,
    rebuild_board,
    save_game_state,
    validate_move,
)


def _play_sequence(
    moves: list[str],
    initial_fen: str = chess.STARTING_FEN,
    white_player: str | None = "alice",
    black_player: str | None = "bob",
    allow_same_player: bool = False,
) -> dict:
    """Helper to apply a sequence of moves alternating players and PR numbers."""
    state = create_initial_state(
        initial_fen=initial_fen,
        white_player=white_player,
        black_player=black_player,
        allow_same_player=allow_same_player,
    )
    for idx, uci in enumerate(moves, start=1):
        player = white_player if state["turn"] == "white" else black_player
        result = apply_move(state, uci, player=player, pr_number=idx)
        assert result.applied, f"Move #{idx} ({uci}) failed: {result.validation.reason}"
        state = result.state
    return state


def test_initialize_save_and_load_game_files(tmp_path: Path) -> None:
    state_path = tmp_path / "game_state.json"
    pgn_path = tmp_path / "game.pgn"

    initial = initialize_game_files(state_path=state_path, pgn_path=pgn_path)
    assert state_path.exists()
    assert pgn_path.exists()
    assert initial["fen"] == chess.STARTING_FEN
    assert initial["turn"] == "white"
    assert initial["status"] == "in_progress"
    assert initial["is_game_over"] is False
    assert initial["moves"] == []
    assert initial["processed_prs"] == []

    loaded = load_game_state(state_path)
    assert loaded == initial

    # Apply a move and persist
    res = apply_move(loaded, "e2e4", player="alice", pr_number=1)
    assert res.applied
    save_game_state(res.state, state_path=state_path, pgn_path=pgn_path)

    reloaded = load_game_state(state_path)
    assert reloaded["moves"] == ["e2e4"]
    assert reloaded["moves_san"] == ["e4"]
    assert reloaded["turn"] == "black"
    assert reloaded["players"] == {"white": "alice", "black": None}
    assert reloaded["last_pr_number"] == 1
    assert reloaded["processed_prs"] == [1]

    # Verify PGN on disk is valid and parseable by python-chess
    pgn_content = pgn_path.read_text(encoding="utf-8")
    parsed_game = chess.pgn.read_game(io.StringIO(pgn_content))
    assert parsed_game is not None
    assert parsed_game.headers["White"] == "alice"
    assert parsed_game.headers["Result"] == "*"
    mainline = [move.uci() for move in parsed_game.mainline_moves()]
    assert mainline == ["e2e4"]


def test_valid_and_invalid_uci_moves() -> None:
    state = create_initial_state()

    valid = validate_move(state, "e2e4", player="alice")
    assert valid.valid is True
    assert valid.san == "e4"

    # Illegal move (pawn 3 squares)
    illegal = validate_move(state, "e2e5", player="alice")
    assert illegal.valid is False
    assert illegal.code == "illegal_move"

    # Empty square origin
    empty_origin = validate_move(state, "e3e4", player="alice")
    assert empty_origin.valid is False
    assert empty_origin.code == "illegal_move"

    # Invalid UCI syntax
    bad_uci = validate_move(state, "notamove", player="alice")
    assert bad_uci.valid is False
    assert bad_uci.code == "invalid_uci"


def test_white_and_black_turns_and_player_enforcement() -> None:
    state = create_initial_state()

    # Black piece move on White's turn must fail
    wrong_color_piece = validate_move(state, "e7e5", player="alice")
    assert wrong_color_piece.valid is False
    assert wrong_color_piece.code == "illegal_move"
    assert "White's turn" in wrong_color_piece.reason

    # Alice claims White
    res1 = apply_move(state, "e2e4", player="alice", pr_number=1)
    assert res1.applied
    state = res1.state
    assert state["turn"] == "black"
    assert state["players"]["white"] == "alice"

    # Alice cannot also move for Black when allow_same_player=False
    double_move = validate_move(state, "e7e5", player="alice", pr_number=2)
    assert double_move.valid is False
    assert double_move.code == "wrong_turn"

    # Bob claims Black
    res2 = apply_move(state, "e7e5", player="bob", pr_number=2)
    assert res2.applied
    state = res2.state
    assert state["turn"] == "white"
    assert state["players"] == {"white": "alice", "black": "bob"}

    # Bob cannot move on White's turn
    bob_out_of_turn = validate_move(state, "g1f3", player="bob", pr_number=3)
    assert bob_out_of_turn.valid is False
    assert bob_out_of_turn.code == "wrong_turn"

    # A third user cannot hijack Alice's White seat
    intruder = validate_move(state, "g1f3", player="charlie", pr_number=3)
    assert intruder.valid is False
    assert intruder.code == "wrong_turn"

    # Solo / same-player mode permits single account testing
    solo_state = create_initial_state(allow_same_player=True)
    solo1 = apply_move(solo_state, "e2e4", player="alice", pr_number=1)
    assert solo1.applied
    solo2 = apply_move(solo1.state, "e7e5", player="alice", pr_number=2)
    assert solo2.applied
    assert solo2.state["players"] == {"white": "alice", "black": "alice"}


def test_check_and_checkmate() -> None:
    # Fool's Mate: 1. f3 e5 2. g4 Qh4#
    state = _play_sequence(["f2f3", "e7e5", "g2g4", "d8h4"])
    assert state["status"] == "checkmate"
    assert state["is_game_over"] is True
    assert state["winner"] == "black"
    assert state["result"] == "0-1"
    assert state["in_check"] is True
    assert state["check_square"] == "e1"

    # No further moves accepted after checkmate
    after = validate_move(state, "a2a3", player="alice", pr_number=5)
    assert after.valid is False
    assert after.code == "game_over"


def test_check_non_terminal_status() -> None:
    # 1. e4 f6 2. Qh5+ (Black is in check, not checkmate)
    state = _play_sequence(["e2e4", "f7f6", "d1h5"])
    assert state["status"] == "check"
    assert state["is_game_over"] is False
    assert state["in_check"] is True
    assert state["check_square"] == "e8"

    # Illegal move that leaves Black king in check must fail
    still_in_check = validate_move(state, "a7a6", player="bob")
    assert still_in_check.valid is False
    assert still_in_check.code == "illegal_move"

    # Legal block g6 resolves check
    block = apply_move(state, "g7g6", player="bob", pr_number=4)
    assert block.applied
    assert block.state["status"] == "in_progress"
    assert block.state["in_check"] is False
    assert block.state["check_square"] is None


def test_stalemate() -> None:
    # Black king on h8, White king on f7, White queen on g5 -> Qg6 is stalemate
    fen = "7k/5K2/8/6Q1/8/8/8/8 w - - 0 1"
    state = _play_sequence(["g5g6"], initial_fen=fen)
    assert state["status"] == "stalemate"
    assert state["is_game_over"] is True
    assert state["winner"] is None
    assert state["result"] == "1/2-1/2"
    assert state["in_check"] is False


def test_castling_both_sides() -> None:
    # White kingside castling (e1g1) and Black queenside castling (e8c8)
    fen = "r3k2r/pppppppp/8/8/8/8/PPPPPPPP/R3K2R w KQkq - 0 1"
    state = _play_sequence(["e1g1", "e8c8"], initial_fen=fen)
    assert state["moves_san"] == ["O-O", "O-O-O"]
    board = rebuild_board(state)
    assert board.piece_at(chess.G1) == chess.Piece(chess.KING, chess.WHITE)
    assert board.piece_at(chess.F1) == chess.Piece(chess.ROOK, chess.WHITE)
    assert board.piece_at(chess.C8) == chess.Piece(chess.KING, chess.BLACK)
    assert board.piece_at(chess.D8) == chess.Piece(chess.ROOK, chess.BLACK)


def test_en_passant() -> None:
    # 1. e4 a6 2. e5 d5 3. exd6 (en passant)
    state = _play_sequence(["e2e4", "a7a6", "e4e5", "d7d5", "e5d6"])
    assert state["moves_san"][-1] == "exd6"
    board = rebuild_board(state)
    assert board.piece_at(chess.D6) == chess.Piece(chess.PAWN, chess.WHITE)
    assert board.piece_at(chess.D5) is None


def test_pawn_promotion() -> None:
    fen = "4k3/P7/8/8/8/8/8/4K3 w - - 0 1"
    state = create_initial_state(initial_fen=fen, white_player="alice", black_player="bob")

    # Promotion without suffix must be rejected
    missing_promo = validate_move(state, "a7a8", player="alice")
    assert missing_promo.valid is False
    assert missing_promo.code == "illegal_move"

    # Underpromotion to knight works
    knight_promo = apply_move(state, "a7a8n", player="alice", pr_number=1)
    assert knight_promo.applied
    assert knight_promo.state["moves_san"] == ["a8=N"]
    board = rebuild_board(knight_promo.state)
    assert board.piece_at(chess.A8) == chess.Piece(chess.KNIGHT, chess.WHITE)

    # Queen promotion works (a8=Q+)
    queen_promo = apply_move(state, "a7a8q", player="alice", pr_number=1)
    assert queen_promo.applied
    assert queen_promo.state["moves_san"] == ["a8=Q+"]


def test_draw_insufficient_material() -> None:
    # White king captures Black's last pawn leaving K vs K
    fen = "4k3/8/8/8/8/8/4p3/4K3 w - - 0 1"
    state = _play_sequence(["e1e2"], initial_fen=fen)
    assert state["status"] == "draw_insufficient_material"
    assert state["is_game_over"] is True
    assert state["result"] == "1/2-1/2"


def test_draw_threefold_repetition() -> None:
    # Repeat initial position 3 times via knight moves
    moves = [
        "g1f3", "g8f6", "f3g1", "f6g8",  # 2nd occurrence
        "g1f3", "g8f6", "f3g1", "f6g8",  # 3rd occurrence
    ]
    state = _play_sequence(moves)
    assert state["status"] == "draw_threefold_repetition"
    assert state["is_game_over"] is True
    assert state["result"] == "1/2-1/2"


def test_draw_fifty_move_rule() -> None:
    # Position with halfmove clock at 99; one quiet move hits 100 halfmoves (50 full moves)
    fen = "4k2r/8/8/8/8/8/8/4K2R w - - 99 60"
    state = _play_sequence(["h1h2"], initial_fen=fen)
    assert state["status"] == "draw_fifty_move_rule"
    assert state["is_game_over"] is True
    assert state["result"] == "1/2-1/2"


def test_duplicate_pr_idempotency() -> None:
    state = create_initial_state()
    res1 = apply_move(state, "e2e4", player="alice", pr_number=42)
    assert res1.applied

    # Re-applying PR #42 even with a legal Black move must be rejected
    dup = apply_move(res1.state, "e7e5", player="bob", pr_number=42)
    assert dup.applied is False
    assert dup.validation.code == "duplicate_pr"
    assert dup.state == res1.state


def test_stale_pr_rejected_without_mutating_state() -> None:
    initial = create_initial_state()
    # Two PRs both prepared on initial board for White: e2e4 and d2d4
    assert validate_move(initial, "e2e4", player="alice", pr_number=10).valid
    assert validate_move(initial, "d2d4", player="alice", pr_number=11).valid

    # PR #10 merges first
    merged_first = apply_move(initial, "e2e4", player="alice", pr_number=10)
    assert merged_first.applied

    # PR #11 merges second against updated state -> rejected as stale/wrong turn
    merged_second = apply_move(merged_first.state, "d2d4", player="alice", pr_number=11)
    assert merged_second.applied is False
    assert merged_second.state == merged_first.state


def test_corrupted_state_detected() -> None:
    state = _play_sequence(["e2e4"])
    state["fen"] = chess.STARTING_FEN  # Mismatched FEN
    with pytest.raises(GameStateError, match="FEN mismatch"):
        rebuild_board(state)

    result = validate_move(state, "e7e5", player="bob")
    assert result.valid is False
    assert result.code == "corrupted_state"


def test_san_move_pairs_and_pgn_roundtrip() -> None:
    state = _play_sequence(["e2e4", "e7e5", "g1f3"])
    assert get_san_move_pairs(state) == [(1, "e4", "e5"), (2, "Nf3", None)]

    parsed = chess.pgn.read_game(io.StringIO(state["pgn"]))
    assert parsed is not None
    assert [m.uci() for m in parsed.mainline_moves()] == ["e2e4", "e7e5", "g1f3"]
    assert parsed.headers["White"] == "alice"
    assert parsed.headers["Black"] == "bob"
    assert parsed.headers["Result"] == "*"
