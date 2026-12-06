"""Local PR gameplay simulator for Push2Mate (GitHub Chess Arena).

Test full Pull Request validation and merge-processing cycles locally without
pushing commits or opening GitHub Pull Requests. Runs inside an isolated sandbox
directory by default so the repository's live game files remain untouched.

Examples:
    python -m scripts.simulate_local --demo
    python -m scripts.simulate_local --moves e2e4 e7e5 g1f3 b8c6
    python -m scripts.simulate_local --interactive
    python -m scripts.simulate_local --moves e2e4 e7e5 --work-dir ./tmp_sim
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path
from typing import Any

import chess

from scripts.chess_engine import initialize_game_files, load_game_state, rebuild_board
from scripts.process_move import process_merged_pull_request
from scripts.render_board import generate_board_svg
from scripts.update_readme import update_readme
from scripts.validate_move import validate_pull_request


def create_sandbox(
    work_dir: Path,
    white_player: str | None = None,
    black_player: str | None = None,
    allow_same_player: bool = False,
    initial_fen: str = chess.STARTING_FEN,
) -> dict[str, Path]:
    """Initialize a fresh local simulation workspace inside *work_dir*."""
    paths = {
        "root": work_dir,
        "state": work_dir / "game" / "game_state.json",
        "pgn": work_dir / "game" / "game.pgn",
        "svg": work_dir / "assets" / "chessboard.svg",
        "readme": work_dir / "README.md",
    }
    initialize_game_files(
        state_path=paths["state"],
        pgn_path=paths["pgn"],
        initial_fen=initial_fen,
        white_player=white_player,
        black_player=black_player,
        allow_same_player=allow_same_player,
    )
    generate_board_svg(state_path=paths["state"], output_path=paths["svg"])
    update_readme(state_path=paths["state"], readme_path=paths["readme"])
    return paths


def simulate_pr_cycle(
    paths: dict[str, Path],
    pr_title: str,
    pr_author: str,
    pr_number: int,
    changed_files: list[str] | None = None,
    merge_if_valid: bool = True,
    force_merge: bool = False,
) -> dict[str, Any]:
    """Simulate opening a PR (validate-pr.yml) and optionally merging it (process-merged-pr.yml)."""
    files = changed_files if changed_files is not None else ["moves/move.txt"]

    validation = validate_pull_request(
        pr_title=pr_title,
        pr_author=pr_author,
        pr_number=pr_number,
        changed_files=files,
        base_ref="main",
        default_branch="main",
        state_path=paths["state"],
    )

    merge_result: dict[str, Any] | None = None
    if force_merge or (merge_if_valid and validation["valid"]):
        merge_result = process_merged_pull_request(
            pr_title=pr_title,
            pr_author=pr_author,
            pr_number=pr_number,
            changed_files=files,
            state_path=paths["state"],
            pgn_path=paths["pgn"],
            svg_path=paths["svg"],
            readme_path=paths["readme"],
        )

    return {
        "pr_number": pr_number,
        "pr_title": pr_title,
        "pr_author": pr_author,
        "validation": validation,
        "merge": merge_result,
    }


def _print_board(paths: dict[str, Path]) -> None:
    state = load_game_state(paths["state"])
    board = rebuild_board(state)
    print(board)
    print(
        f"Status: {state['status_message']} | Turn: {state['turn']} | "
        f"Total moves: {state['total_moves']}"
    )


def run_demo(paths: dict[str, Path], verbose: bool = True) -> dict[str, Any]:
    """Run an end-to-end demo covering valid, illegal, protected, stale, and duplicate PRs."""
    results: list[dict[str, Any]] = []

    def _log(msg: str) -> None:
        if verbose:
            print(msg)

    _log("=== Push2Mate Local PR Gameplay Demo ===\n")

    # 1. Valid White opening move
    r1 = simulate_pr_cycle(paths, "/move e2e4", "alice", 1)
    results.append(r1)
    _log(f"[PR #1] /move e2e4 by alice -> valid={r1['validation']['valid']}, applied={r1['merge']['applied']}")

    # 2. Illegal move for Black (rejected, board untouched)
    r2 = simulate_pr_cycle(paths, "/move e7e4", "bob", 2)
    results.append(r2)
    _log(f"[PR #2] /move e7e4 by bob -> valid={r2['validation']['valid']} ({r2['validation']['code']})")

    # 3. Protected file tampering attempt (rejected)
    r3 = simulate_pr_cycle(
        paths,
        "/move e7e5",
        "bob",
        3,
        changed_files=["moves/move.txt", "game/game_state.json"],
    )
    results.append(r3)
    _log(f"[PR #3] Protected file edit -> valid={r3['validation']['valid']} ({r3['validation']['code']})")

    # 4. Concurrent Black PRs both validated against same state: #4 (e7e5) and #5 (d7d5)
    v4 = validate_pull_request("/move e7e5", "bob", 4, ["moves/move.txt"], "main", "main", paths["state"])
    v5 = validate_pull_request("/move d7d5", "charlie", 5, ["moves/move.txt"], "main", "main", paths["state"])
    m4 = process_merged_pull_request(
        "/move e7e5", "bob", 4, ["moves/move.txt"],
        paths["state"], paths["pgn"], paths["svg"], paths["readme"],
    )
    # #5 merges second against updated board -> rejected as stale!
    m5 = process_merged_pull_request(
        "/move d7d5", "charlie", 5, ["moves/move.txt"],
        paths["state"], paths["pgn"], paths["svg"], paths["readme"],
    )
    results.append({"pr_number": 4, "validation": v4, "merge": m4})
    results.append({"pr_number": 5, "validation": v5, "merge": m5})
    _log(f"[PR #4] /move e7e5 by bob -> pre-valid={v4['valid']}, merged applied={m4['applied']}")
    _log(f"[PR #5] /move d7d5 by charlie (stale) -> pre-valid={v5['valid']}, merged applied={m5['applied']} ({m5['code']})")

    # 5. Duplicate re-run of PR #4 -> idempotent skip
    dup = process_merged_pull_request(
        "/move e7e5", "bob", 4, ["moves/move.txt"],
        paths["state"], paths["pgn"], paths["svg"], paths["readme"],
    )
    results.append({"pr_number": 4, "duplicate_reprocess": dup})
    _log(f"[PR #4 replay] duplicate -> applied={dup['applied']} ({dup['code']})")

    # 6. White's second move
    r6 = simulate_pr_cycle(paths, "/move g1f3", "alice", 6)
    results.append(r6)
    _log(f"[PR #6] /move g1f3 by alice -> valid={r6['validation']['valid']}, applied={r6['merge']['applied']}")

    if verbose:
        print("\nFinal simulated board:")
        _print_board(paths)
        print(f"\nSandbox files generated under: {paths['root']}")

    return {
        "results": results,
        "final_state": load_game_state(paths["state"]),
    }


def run_move_sequence(
    paths: dict[str, Path],
    moves: list[str],
    white_player: str = "alice",
    black_player: str = "bob",
    verbose: bool = True,
) -> list[dict[str, Any]]:
    """Simulate a sequence of UCI moves alternating between White and Black PRs."""
    results: list[dict[str, Any]] = []
    for idx, raw_move in enumerate(moves, start=1):
        state = load_game_state(paths["state"])
        author = white_player if state["turn"] == "white" else black_player
        title = raw_move if raw_move.strip().startswith("/move") else f"/move {raw_move.strip()}"
        outcome = simulate_pr_cycle(paths, title, author, idx)
        results.append(outcome)
        if verbose:
            val = outcome["validation"]
            merged = outcome["merge"]
            status_str = f"APPLIED ({merged['san']})" if (merged and merged["applied"]) else f"REJECTED ({val['code']}: {val['reason']})"
            print(f"[PR #{idx}] {title} by @{author} -> {status_str}")
        if not outcome["validation"]["valid"]:
            break

    if verbose:
        print()
        _print_board(paths)
    return results


def run_interactive(
    paths: dict[str, Path],
    white_player: str = "alice",
    black_player: str = "bob",
) -> None:
    """Interactive REPL for testing `/move <UCI>` PRs locally."""
    print("=== Push2Mate Interactive Local Simulator ===")
    print("Commands: `/move <uci>`, `board`, `history`, `reset`, `quit`\n")
    _print_board(paths)
    pr_counter = 1

    while True:
        state = load_game_state(paths["state"])
        current_player = white_player if state["turn"] == "white" else black_player
        try:
            raw = input(f"\n[{state['turn'].capitalize()} (@{current_player})]> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting simulator.")
            break

        if not raw:
            continue
        lowered = raw.lower()
        if lowered in {"quit", "exit", "q"}:
            break
        if lowered == "board":
            _print_board(paths)
            continue
        if lowered == "history":
            print("Moves (SAN):", " ".join(state["moves_san"]) or "(none)")
            print("Moves (UCI):", " ".join(state["moves"]) or "(none)")
            continue
        if lowered == "reset":
            create_sandbox(paths["root"])
            pr_counter = 1
            print("Game reset to starting position.")
            _print_board(paths)
            continue

        title = raw if raw.startswith("/move") else f"/move {raw}"
        outcome = simulate_pr_cycle(paths, title, current_player, pr_counter)
        pr_counter += 1
        val = outcome["validation"]
        merged = outcome["merge"]
        if merged and merged["applied"]:
            print(f"OK: Applied {merged['san']} ({merged['uci']})")
            _print_board(paths)
        else:
            print(f"REJECTED [{val['code']}]: {val['reason']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Simulate Push2Mate PR validation and merge processing locally."
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run a full demonstration covering valid, invalid, protected, stale, and duplicate PRs.",
    )
    parser.add_argument(
        "--moves",
        nargs="+",
        help="Sequence of UCI moves to simulate (e.g., --moves e2e4 e7e5 g1f3).",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Launch an interactive local PR move simulator.",
    )
    parser.add_argument(
        "--work-dir",
        default=None,
        help="Optional directory to persist simulated game_state.json, SVG, and README.md.",
    )
    parser.add_argument("--white-player", default="alice")
    parser.add_argument("--black-player", default="bob")
    parser.add_argument("--allow-same-player", action="store_true")
    args = parser.parse_args(argv)

    def _execute(target_dir: Path) -> int:
        paths = create_sandbox(
            target_dir,
            allow_same_player=args.allow_same_player,
        )
        if args.moves:
            results = run_move_sequence(
                paths,
                args.moves,
                white_player=args.white_player,
                black_player=args.black_player,
            )
            return 0 if all(r["validation"]["valid"] for r in results) else 1
        if args.interactive:
            run_interactive(paths, white_player=args.white_player, black_player=args.black_player)
            return 0
        # Default to --demo if no explicit mode chosen
        run_demo(paths)
        return 0

    if args.work_dir:
        return _execute(Path(args.work_dir).resolve())

    with tempfile.TemporaryDirectory(prefix="push2mate_sim_") as tmp:
        return _execute(Path(tmp))


if __name__ == "__main__":
    sys.exit(main())
