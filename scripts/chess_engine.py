"""Chess rules engine and persistent game-state manager backed by python-chess.

Responsibilities:
- Initialize, load, and atomically persist `game/game_state.json` and `game/game.pgn`.
- Reconstruct the board from move history so repetition and 50-move draw rules
  are evaluated accurately.
- Validate proposed UCI moves (legal rules, turn checks, terminal conditions,
  and PR idempotency).
- Apply validated moves and keep FEN, SAN/UCI move history, PGN, player seats,
  and terminal status synchronized.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chess
import chess.pgn

from scripts.utils import (
    GAME_PGN_PATH,
    GAME_STATE_PATH,
    atomic_write_json,
    atomic_write_text,
    is_valid_uci_syntax,
    read_json,
    sanitize_username,
)


class GameStateError(ValueError):
    """Raised when the persisted game state is missing, invalid, or corrupted."""


@dataclass(frozen=True)
class ValidationResult:
    """Structured result of validating a proposed chess move."""

    valid: bool
    code: str
    reason: str
    turn: str
    uci: str | None = None
    san: str | None = None


@dataclass(frozen=True)
class MoveApplicationResult:
    """Result of attempting to apply a move to a game state."""

    applied: bool
    validation: ValidationResult
    state: dict[str, Any]


def _color_name(color: chess.Color) -> str:
    return "white" if color == chess.WHITE else "black"


def _opposite_color(color_name: str) -> str:
    return "black" if color_name == "white" else "white"


def _sanitize_optional_player(player: str | None) -> str | None:
    if player is None:
        return None
    cleaned = sanitize_username(player, fallback="")
    return cleaned or None


def determine_game_status(board: chess.Board) -> dict[str, Any]:
    """Compute status, check info, winner, and PGN result from *board*."""
    turn = _color_name(board.turn)
    in_check = board.is_check()
    king_sq = board.king(board.turn)
    check_square = chess.square_name(king_sq) if (in_check and king_sq is not None) else None

    outcome = board.outcome(claim_draw=False)
    if outcome is not None:
        result = outcome.result()
        winner = _color_name(outcome.winner) if outcome.winner is not None else None
        termination = outcome.termination

        if termination == chess.Termination.CHECKMATE:
            winner_title = winner.capitalize() if winner else "Unknown"
            status = "checkmate"
            status_message = f"Checkmate! {winner_title} wins."
        elif termination == chess.Termination.STALEMATE:
            status = "stalemate"
            status_message = "Draw by stalemate."
        elif termination == chess.Termination.INSUFFICIENT_MATERIAL:
            status = "draw_insufficient_material"
            status_message = "Draw due to insufficient material."
        elif termination == chess.Termination.SEVENTYFIVE_MOVES:
            status = "draw_seventyfive_moves"
            status_message = "Draw by the seventy-five-move rule."
        elif termination == chess.Termination.FIVEFOLD_REPETITION:
            status = "draw_fivefold_repetition"
            status_message = "Draw by fivefold repetition."
        else:
            status = "draw"
            status_message = "Game ended in a draw."

        return {
            "turn": turn,
            "status": status,
            "status_message": status_message,
            "is_game_over": True,
            "result": result,
            "winner": winner,
            "in_check": in_check,
            "check_square": check_square,
        }

    # Evaluate fifty-move and threefold-repetition draws once actually reached
    # (rather than lookahead claims before the final move is played).
    if board.is_fifty_moves():
        return {
            "turn": turn,
            "status": "draw_fifty_move_rule",
            "status_message": "Draw by the fifty-move rule.",
            "is_game_over": True,
            "result": "1/2-1/2",
            "winner": None,
            "in_check": in_check,
            "check_square": check_square,
        }

    if board.is_repetition(3):
        return {
            "turn": turn,
            "status": "draw_threefold_repetition",
            "status_message": "Draw by threefold repetition.",
            "is_game_over": True,
            "result": "1/2-1/2",
            "winner": None,
            "in_check": in_check,
            "check_square": check_square,
        }

    turn_title = turn.capitalize()
    if in_check:
        status = "check"
        status_message = f"{turn_title} is in check — {turn_title} to move."
    else:
        status = "in_progress"
        status_message = f"{turn_title} to move."

    return {
        "turn": turn,
        "status": status,
        "status_message": status_message,
        "is_game_over": False,
        "result": "*",
        "winner": None,
        "in_check": in_check,
        "check_square": check_square,
    }


def build_pgn(
    initial_fen: str,
    moves_uci: list[str],
    players: dict[str, str | None],
    result: str,
) -> str:
    """Build a deterministic, standards-compliant PGN string from move history."""
    game = chess.pgn.Game()
    game.headers["Event"] = "Push2Mate"
    game.headers["Site"] = "GitHub"
    game.headers["Date"] = "????.??.??"
    game.headers["Round"] = "1"
    game.headers["White"] = players.get("white") or "?"
    game.headers["Black"] = players.get("black") or "?"
    game.headers["Result"] = result

    board = chess.Board(initial_fen)
    if initial_fen != chess.STARTING_FEN:
        game.setup(board)

    node: chess.pgn.GameNode = game
    for uci in moves_uci:
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            raise GameStateError(f"Illegal move `{uci}` found while building PGN.")
        board.push(move)
        node = node.add_variation(move)

    exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=False)
    return game.accept(exporter).strip() + "\n"


def rebuild_board(state: dict[str, Any]) -> chess.Board:
    """Rebuild a `chess.Board` by replaying `state['moves']` from `initial_fen`.

    Replaying from the initial position preserves full repetition and halfmove
    history and verifies consistency against `state['fen']`.
    """
    if not isinstance(state, dict):
        raise GameStateError("Game state must be a JSON object.")

    initial_fen = state.get("initial_fen", chess.STARTING_FEN)
    try:
        board = chess.Board(initial_fen)
    except ValueError as exc:
        raise GameStateError(f"Invalid initial FEN in game state: {exc}") from exc

    moves = state.get("moves")
    if not isinstance(moves, list):
        raise GameStateError("Game state `moves` must be a list of UCI strings.")

    for idx, uci in enumerate(moves):
        if not isinstance(uci, str) or not is_valid_uci_syntax(uci):
            raise GameStateError(f"Corrupted move at index {idx}: {uci!r}")
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            raise GameStateError(
                f"Corrupted move history: move `{uci}` at index {idx} is illegal."
            )
        board.push(move)

    stored_fen = state.get("fen")
    if stored_fen is not None and board.fen() != stored_fen:
        raise GameStateError(
            f"FEN mismatch in game state: expected `{board.fen()}`, found `{stored_fen}`."
        )

    return board


def create_initial_state(
    initial_fen: str = chess.STARTING_FEN,
    white_player: str | None = None,
    black_player: str | None = None,
    allow_same_player: bool = False,
) -> dict[str, Any]:
    """Create a fresh game state dictionary from *initial_fen* (default standard start)."""
    try:
        board = chess.Board(initial_fen)
    except ValueError as exc:
        raise GameStateError(f"Invalid initial FEN: {exc}") from exc

    canonical_fen = board.fen()
    players = {
        "white": _sanitize_optional_player(white_player),
        "black": _sanitize_optional_player(black_player),
    }
    status_info = determine_game_status(board)
    pgn = build_pgn(canonical_fen, [], players, status_info["result"])

    return {
        "initial_fen": canonical_fen,
        "fen": canonical_fen,
        "moves": [],
        "moves_san": [],
        "pgn": pgn,
        "turn": status_info["turn"],
        "status": status_info["status"],
        "status_message": status_info["status_message"],
        "is_game_over": status_info["is_game_over"],
        "result": status_info["result"],
        "winner": status_info["winner"],
        "in_check": status_info["in_check"],
        "check_square": status_info["check_square"],
        "players": players,
        "allow_same_player": bool(allow_same_player),
        "last_move": None,
        "total_moves": 0,
        "last_pr_number": None,
        "processed_prs": [],
    }


def load_game_state(state_path: Path | str = GAME_STATE_PATH) -> dict[str, Any]:
    """Load and verify `game_state.json` from *state_path*."""
    path = Path(state_path)
    if not path.exists():
        raise GameStateError(f"Game state file not found: {path}")

    try:
        state = read_json(path)
    except Exception as exc:
        raise GameStateError(f"Failed to read game state JSON: {exc}") from exc

    rebuild_board(state)
    return state


def save_game_state(
    state: dict[str, Any],
    state_path: Path | str = GAME_STATE_PATH,
    pgn_path: Path | str = GAME_PGN_PATH,
) -> None:
    """Atomically persist `game_state.json` and `game.pgn`."""
    rebuild_board(state)
    atomic_write_json(state_path, state)
    pgn_text = state.get("pgn", "")
    if pgn_text and not pgn_text.endswith("\n"):
        pgn_text += "\n"
    atomic_write_text(pgn_path, pgn_text)


def initialize_game_files(
    state_path: Path | str = GAME_STATE_PATH,
    pgn_path: Path | str = GAME_PGN_PATH,
    initial_fen: str = chess.STARTING_FEN,
    white_player: str | None = None,
    black_player: str | None = None,
    allow_same_player: bool = False,
) -> dict[str, Any]:
    """Create and atomically write initial `game_state.json` and `game.pgn`."""
    state = create_initial_state(
        initial_fen=initial_fen,
        white_player=white_player,
        black_player=black_player,
        allow_same_player=allow_same_player,
    )
    save_game_state(state, state_path=state_path, pgn_path=pgn_path)
    return state


def validate_move(
    state: dict[str, Any],
    uci_move: str,
    player: str | None = None,
    pr_number: int | None = None,
) -> ValidationResult:
    """Validate a proposed UCI move against *state* without mutating *state*."""
    try:
        board = rebuild_board(state)
    except GameStateError as exc:
        return ValidationResult(
            valid=False,
            code="corrupted_state",
            reason=str(exc),
            turn=str(state.get("turn", "white")) if isinstance(state, dict) else "white",
            uci=uci_move if isinstance(uci_move, str) else None,
        )

    turn = _color_name(board.turn)
    processed_prs = state.get("processed_prs", [])

    if pr_number is not None and pr_number in processed_prs:
        return ValidationResult(
            valid=False,
            code="duplicate_pr",
            reason=f"PR #{pr_number} has already been processed.",
            turn=turn,
            uci=uci_move if isinstance(uci_move, str) else None,
        )

    status_info = determine_game_status(board)
    if status_info["is_game_over"]:
        return ValidationResult(
            valid=False,
            code="game_over",
            reason=f"The game is already over: {status_info['status_message']}",
            turn=turn,
            uci=uci_move if isinstance(uci_move, str) else None,
        )

    clean_player = _sanitize_optional_player(player)
    players = state.get("players", {})
    allow_same_player = bool(state.get("allow_same_player", False))
    assigned_current = players.get(turn)
    assigned_opposite = players.get(_opposite_color(turn))

    if clean_player is not None:
        if assigned_current is not None and clean_player.lower() != assigned_current.lower():
            return ValidationResult(
                valid=False,
                code="wrong_turn",
                reason=(
                    f"It is {turn.capitalize()}'s turn (`@{assigned_current}`). "
                    f"`@{clean_player}` cannot move for {turn.capitalize()}."
                ),
                turn=turn,
                uci=uci_move if isinstance(uci_move, str) else None,
            )
        if (
            assigned_current is None
            and not allow_same_player
            and assigned_opposite is not None
            and clean_player.lower() == assigned_opposite.lower()
        ):
            return ValidationResult(
                valid=False,
                code="wrong_turn",
                reason=(
                    f"It is {turn.capitalize()}'s turn. `@{clean_player}` is already "
                    f"playing {_opposite_color(turn).capitalize()}."
                ),
                turn=turn,
                uci=uci_move if isinstance(uci_move, str) else None,
            )

    if not isinstance(uci_move, str) or not is_valid_uci_syntax(uci_move):
        return ValidationResult(
            valid=False,
            code="invalid_uci",
            reason=f"Invalid UCI move syntax `{uci_move}`.",
            turn=turn,
            uci=uci_move if isinstance(uci_move, str) else None,
        )

    move = chess.Move.from_uci(uci_move)
    if move not in board.legal_moves:
        origin_piece = board.piece_at(move.from_square)
        if origin_piece is None:
            detail = f"No piece on `{chess.square_name(move.from_square)}`."
        elif origin_piece.color != board.turn:
            piece_side = _color_name(origin_piece.color).capitalize()
            detail = (
                f"Piece on `{chess.square_name(move.from_square)}` belongs to {piece_side}, "
                f"but it is {turn.capitalize()}'s turn."
            )
        else:
            detail = f"Move `{uci_move}` is not legal in the current position."
        return ValidationResult(
            valid=False,
            code="illegal_move",
            reason=detail,
            turn=turn,
            uci=uci_move,
        )

    san = board.san(move)
    return ValidationResult(
        valid=True,
        code="ok",
        reason=f"Move `{uci_move}` ({san}) is legal for {turn.capitalize()}.",
        turn=turn,
        uci=uci_move,
        san=san,
    )


def apply_move(
    state: dict[str, Any],
    uci_move: str,
    player: str | None = None,
    pr_number: int | None = None,
) -> MoveApplicationResult:
    """Validate and apply *uci_move*, returning a new state without mutating *state*."""
    validation = validate_move(state, uci_move, player=player, pr_number=pr_number)
    if not validation.valid:
        return MoveApplicationResult(
            applied=False,
            validation=validation,
            state=deepcopy(state),
        )

    new_state = deepcopy(state)
    board = rebuild_board(new_state)
    move = chess.Move.from_uci(uci_move)
    moving_color = _color_name(board.turn)
    san = board.san(move)
    board.push(move)

    players = dict(new_state.get("players", {"white": None, "black": None}))
    clean_player = _sanitize_optional_player(player)
    if clean_player is not None and players.get(moving_color) is None:
        players[moving_color] = clean_player

    moves = list(new_state.get("moves", []))
    moves.append(uci_move)

    moves_san = list(new_state.get("moves_san", []))
    moves_san.append(san)

    status_info = determine_game_status(board)
    initial_fen = new_state.get("initial_fen", chess.STARTING_FEN)
    pgn = build_pgn(initial_fen, moves, players, status_info["result"])

    processed_prs = list(new_state.get("processed_prs", []))
    if pr_number is not None and pr_number not in processed_prs:
        processed_prs.append(pr_number)

    new_state.update(
        {
            "initial_fen": initial_fen,
            "fen": board.fen(),
            "moves": moves,
            "moves_san": moves_san,
            "pgn": pgn,
            "turn": status_info["turn"],
            "status": status_info["status"],
            "status_message": status_info["status_message"],
            "is_game_over": status_info["is_game_over"],
            "result": status_info["result"],
            "winner": status_info["winner"],
            "in_check": status_info["in_check"],
            "check_square": status_info["check_square"],
            "players": players,
            "last_move": {
                "uci": uci_move,
                "san": san,
                "from_square": chess.square_name(move.from_square),
                "to_square": chess.square_name(move.to_square),
                "color": moving_color,
                "player": clean_player or players.get(moving_color),
                "pr_number": pr_number,
            },
            "total_moves": len(moves),
            "last_pr_number": pr_number if pr_number is not None else new_state.get("last_pr_number"),
            "processed_prs": processed_prs,
        }
    )

    return MoveApplicationResult(
        applied=True,
        validation=validation,
        state=new_state,
    )


def get_san_move_pairs(state: dict[str, Any]) -> list[tuple[int, str, str | None]]:
    """Return move history grouped as `(move_number, white_san, black_san)` tuples.

    If `moves_san` is missing, SAN notation is recomputed from `moves`.
    """
    moves_san = state.get("moves_san")
    if not isinstance(moves_san, list) or len(moves_san) != len(state.get("moves", [])):
        board = chess.Board(state.get("initial_fen", chess.STARTING_FEN))
        moves_san = []
        for uci in state.get("moves", []):
            move = chess.Move.from_uci(uci)
            moves_san.append(board.san(move))
            board.push(move)

    pairs: list[tuple[int, str, str | None]] = []
    for i in range(0, len(moves_san), 2):
        move_number = (i // 2) + 1
        white_san = moves_san[i]
        black_san = moves_san[i + 1] if i + 1 < len(moves_san) else None
        pairs.append((move_number, white_san, black_san))
    return pairs


def _parse_bool_env(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for initializing game state and PGN files."""
    import argparse
    import os

    parser = argparse.ArgumentParser(description="Initialize Push2Mate chess game files.")
    parser.add_argument("--init", action="store_true", help="Initialize a fresh game.")
    parser.add_argument("--state-path", default=str(GAME_STATE_PATH))
    parser.add_argument("--pgn-path", default=str(GAME_PGN_PATH))
    parser.add_argument(
        "--initial-fen",
        default=os.environ.get("INITIAL_FEN") or chess.STARTING_FEN,
    )
    parser.add_argument("--white-player", default=os.environ.get("WHITE_PLAYER") or None)
    parser.add_argument("--black-player", default=os.environ.get("BLACK_PLAYER") or None)
    parser.add_argument(
        "--allow-same-player",
        action="store_true",
        default=_parse_bool_env(os.environ.get("ALLOW_SAME_PLAYER")),
    )
    args = parser.parse_args(argv)

    if args.init:
        fen = (args.initial_fen or "").strip() or chess.STARTING_FEN
        state = initialize_game_files(
            state_path=args.state_path,
            pgn_path=args.pgn_path,
            initial_fen=fen,
            white_player=args.white_player,
            black_player=args.black_player,
            allow_same_player=args.allow_same_player,
        )
        print(f"Initialized game at FEN: {state['fen']}")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
