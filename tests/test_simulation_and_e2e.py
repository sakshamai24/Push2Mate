"""End-to-end tests for local simulation, concurrent merges, and repo deliverables."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
import xml.etree.ElementTree as ET

from scripts.chess_engine import load_game_state
from scripts.process_move import process_merged_pull_request
from scripts.render_board import render_state_svg
from scripts.simulate_local import (
    create_sandbox,
    main as simulate_main,
    run_demo,
    run_move_sequence,
)
from scripts.update_readme import render_readme
from scripts.utils import (
    CHESSBOARD_SVG_PATH,
    GAME_PGN_PATH,
    GAME_STATE_PATH,
    README_PATH,
    REPO_ROOT,
)


def test_local_simulation_demo_covers_all_acceptance_scenarios(tmp_path: Path) -> None:
    paths = create_sandbox(tmp_path)
    demo = run_demo(paths, verbose=False)
    final_state = demo["final_state"]

    # Demo applies e2e4 (PR #1), e7e5 (PR #4), g1f3 (PR #6),
    # rejecting PR #2 (illegal), PR #3 (protected), PR #5 (stale), and PR #4 replay (duplicate).
    assert final_state["moves"] == ["e2e4", "e7e5", "g1f3"]
    assert final_state["moves_san"] == ["e4", "e5", "Nf3"]
    assert final_state["turn"] == "black"
    assert final_state["players"] == {"white": "alice", "black": "bob"}
    assert final_state["processed_prs"] == [1, 4, 6]

    # SVG and README match final state
    svg_text = paths["svg"].read_text(encoding="utf-8")
    assert ET.fromstring(svg_text) is not None
    assert 'id="highlight-from-g1"' in svg_text
    assert 'id="highlight-to-f3"' in svg_text

    readme_text = paths["readme"].read_text(encoding="utf-8")
    assert "| 1 | `e4` | `e5` |" in readme_text
    assert "| 2 | `Nf3` | `—` |" in readme_text


def test_local_simulation_cli_moves_and_invalid_exit_code(tmp_path: Path) -> None:
    work_dir = tmp_path / "sim_valid"
    exit_code = simulate_main(
        ["--moves", "f2f3", "e7e5", "g2g4", "d8h4", "--work-dir", str(work_dir)]
    )
    assert exit_code == 0

    state = load_game_state(work_dir / "game" / "game_state.json")
    assert state["status"] == "checkmate"
    assert state["winner"] == "black"
    assert state["result"] == "0-1"

    # Illegal move sequence returns exit code 1
    work_dir_bad = tmp_path / "sim_invalid"
    bad_exit = simulate_main(["--moves", "e2e5", "--work-dir", str(work_dir_bad)])
    assert bad_exit == 1
    assert load_game_state(work_dir_bad / "game" / "game_state.json")["moves"] == []


def test_serialized_concurrent_merge_processing(tmp_path: Path) -> None:
    """Simulate concurrent PR merges serialized by a concurrency lock."""
    paths = create_sandbox(tmp_path)
    lock = threading.Lock()
    candidates = [
        ("/move e2e4", "alice", 101),
        ("/move d2d4", "bob", 102),
        ("/move g1f3", "charlie", 103),
        ("/move c2c4", "dana", 104),
    ]

    def _merge_worker(item: tuple[str, str, int]) -> dict:
        title, author, pr_num = item
        with lock:
            return process_merged_pull_request(
                pr_title=title,
                pr_author=author,
                pr_number=pr_num,
                changed_files=["moves/move.txt"],
                state_path=paths["state"],
                pgn_path=paths["pgn"],
                svg_path=paths["svg"],
                readme_path=paths["readme"],
            )

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_merge_worker, candidates))

    applied = [o for o in outcomes if o["applied"]]
    rejected = [o for o in outcomes if not o["applied"]]

    # Exactly one White opening PR wins; all three competing PRs are safely rejected
    assert len(applied) == 1
    assert len(rejected) == 3

    final_state = load_game_state(paths["state"])
    assert len(final_state["moves"]) == 1
    assert final_state["turn"] == "black"
    assert len(final_state["processed_prs"]) == 1


def test_run_move_sequence_stops_cleanly_on_invalid_move(tmp_path: Path) -> None:
    paths = create_sandbox(tmp_path)
    results = run_move_sequence(paths, ["e2e4", "e7e4", "g1f3"], verbose=False)
    assert len(results) == 2
    assert results[0]["validation"]["valid"] is True
    assert results[1]["validation"]["valid"] is False
    assert load_game_state(paths["state"])["moves"] == ["e2e4"]


def test_repository_deliverables_exist_and_generated_files_are_in_sync() -> None:
    required_files = [
        REPO_ROOT / "requirements.txt",
        REPO_ROOT / "LICENSE",
        REPO_ROOT / "README.md",
        REPO_ROOT / "docs" / "SETUP.md",
        REPO_ROOT / "moves" / "move.txt",
        REPO_ROOT / "game" / "game_state.json",
        REPO_ROOT / "game" / "game.pgn",
        REPO_ROOT / "assets" / "chessboard.svg",
        REPO_ROOT / ".github" / "workflows" / "validate-pr.yml",
        REPO_ROOT / ".github" / "workflows" / "process-merged-pr.yml",
        REPO_ROOT / ".github" / "workflows" / "initialize-game.yml",
        REPO_ROOT / ".github" / "PULL_REQUEST_TEMPLATE" / "chess-move.md",
        REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "bug_report.md",
        REPO_ROOT / "scripts" / "utils.py",
        REPO_ROOT / "scripts" / "chess_engine.py",
        REPO_ROOT / "scripts" / "render_board.py",
        REPO_ROOT / "scripts" / "update_readme.py",
        REPO_ROOT / "scripts" / "validate_move.py",
        REPO_ROOT / "scripts" / "process_move.py",
        REPO_ROOT / "scripts" / "simulate_local.py",
    ]
    for path in required_files:
        assert path.exists(), f"Missing deliverable: {path}"

    state = load_game_state(GAME_STATE_PATH)
    assert GAME_PGN_PATH.read_text(encoding="utf-8") == state["pgn"]
    assert CHESSBOARD_SVG_PATH.read_text(encoding="utf-8") == render_state_svg(state)
    assert README_PATH.read_text(encoding="utf-8") == render_readme(state)
