"""Unit tests for Phase 4 PR validation, merge processing, and workflow security."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.chess_engine import initialize_game_files, load_game_state
from scripts.process_move import main as process_main
from scripts.process_move import process_merged_pull_request
from scripts.utils import REPO_ROOT
from scripts.validate_move import (
    LABEL_APPLIED,
    LABEL_INVALID,
    LABEL_VALID,
    main as validate_main,
    validate_pull_request,
)


def _setup_temp_game(tmp_path: Path) -> dict[str, Path]:
    paths = {
        "state": tmp_path / "game" / "game_state.json",
        "pgn": tmp_path / "game" / "game.pgn",
        "svg": tmp_path / "assets" / "chessboard.svg",
        "readme": tmp_path / "README.md",
    }
    initialize_game_files(state_path=paths["state"], pgn_path=paths["pgn"])
    return paths


def test_validate_pr_is_read_only_and_accepts_legal_move(tmp_path: Path) -> None:
    paths = _setup_temp_game(tmp_path)
    before_bytes = paths["state"].read_bytes()

    report = validate_pull_request(
        pr_title="/move e2e4",
        pr_author="alice",
        pr_number=1,
        changed_files=["moves/move.txt"],
        base_ref="main",
        default_branch="main",
        state_path=paths["state"],
    )

    assert report["valid"] is True
    assert report["code"] == "ok"
    assert report["uci"] == "e2e4"
    assert report["san"] == "e4"
    assert report["label"] == LABEL_VALID
    assert report["remove_labels"] == [LABEL_INVALID]
    assert "e4" in report["comment"]
    # Strictly read-only: game_state.json must not change
    assert paths["state"].read_bytes() == before_bytes


def test_validate_pr_rejects_illegal_title_branch_and_protected_files(tmp_path: Path) -> None:
    paths = _setup_temp_game(tmp_path)
    before_bytes = paths["state"].read_bytes()

    # Protected file edit
    protected = validate_pull_request(
        pr_title="/move e2e4",
        pr_author="alice",
        pr_number=2,
        changed_files=["moves/move.txt", "game/game_state.json", "assets/chessboard.svg"],
        base_ref="main",
        default_branch="main",
        state_path=paths["state"],
    )
    assert protected["valid"] is False
    assert protected["code"] == "protected_files_modified"
    assert protected["label"] == LABEL_INVALID
    assert "game/game_state.json" in protected["protected_violations"]

    # Wrong base branch
    wrong_branch = validate_pull_request(
        pr_title="/move e2e4",
        pr_author="alice",
        pr_number=3,
        changed_files=["moves/move.txt"],
        base_ref="dev",
        default_branch="main",
        state_path=paths["state"],
    )
    assert wrong_branch["valid"] is False
    assert wrong_branch["code"] == "wrong_base_branch"

    # Malformed title
    bad_title = validate_pull_request(
        pr_title="Play e2e4",
        pr_author="alice",
        pr_number=4,
        changed_files=["moves/move.txt"],
        base_ref="main",
        default_branch="main",
        state_path=paths["state"],
    )
    assert bad_title["valid"] is False
    assert bad_title["code"] == "invalid_title"

    # Illegal move
    illegal = validate_pull_request(
        pr_title="/move e2e5",
        pr_author="alice",
        pr_number=5,
        changed_files=["moves/move.txt"],
        base_ref="main",
        default_branch="main",
        state_path=paths["state"],
    )
    assert illegal["valid"] is False
    assert illegal["code"] == "illegal_move"

    assert paths["state"].read_bytes() == before_bytes


def test_process_merged_pr_updates_all_artifacts_and_next_turn(tmp_path: Path) -> None:
    paths = _setup_temp_game(tmp_path)

    # White plays PR #1: /move e2e4
    res1 = process_merged_pull_request(
        pr_title="/move e2e4",
        pr_author="alice",
        pr_number=1,
        changed_files=["moves/move.txt"],
        state_path=paths["state"],
        pgn_path=paths["pgn"],
        svg_path=paths["svg"],
        readme_path=paths["readme"],
    )
    assert res1["applied"] is True
    assert res1["label"] == LABEL_APPLIED
    assert "[skip ci]" in res1["commit_message"]
    assert paths["svg"].exists()
    assert paths["readme"].exists()

    state1 = load_game_state(paths["state"])
    assert state1["moves"] == ["e2e4"]
    assert state1["turn"] == "black"
    assert state1["processed_prs"] == [1]
    assert 'id="highlight-to-e4"' in paths["svg"].read_text(encoding="utf-8")
    assert "| 1 | `e4` | `—` |" in paths["readme"].read_text(encoding="utf-8")

    # Black validates & merges PR #2: /move e7e5 against updated state
    val2 = validate_pull_request(
        pr_title="/move e7e5",
        pr_author="bob",
        pr_number=2,
        changed_files=["moves/move.txt"],
        state_path=paths["state"],
    )
    assert val2["valid"] is True

    res2 = process_merged_pull_request(
        pr_title="/move e7e5",
        pr_author="bob",
        pr_number=2,
        changed_files=["moves/move.txt"],
        state_path=paths["state"],
        pgn_path=paths["pgn"],
        svg_path=paths["svg"],
        readme_path=paths["readme"],
    )
    assert res2["applied"] is True
    state2 = load_game_state(paths["state"])
    assert state2["moves"] == ["e2e4", "e7e5"]
    assert state2["turn"] == "white"
    assert "| 1 | `e4` | `e5` |" in paths["readme"].read_text(encoding="utf-8")


def test_process_merged_pr_handles_bot_duplicate_and_concurrent_stale_prs(tmp_path: Path) -> None:
    paths = _setup_temp_game(tmp_path)

    # Bot PR is ignored cleanly
    bot_res = process_merged_pull_request(
        pr_title="/move e2e4",
        pr_author="github-actions[bot]",
        pr_number=99,
        changed_files=["moves/move.txt"],
        state_path=paths["state"],
        pgn_path=paths["pgn"],
        svg_path=paths["svg"],
        readme_path=paths["readme"],
    )
    assert bot_res["applied"] is False
    assert bot_res["skipped"] is True
    assert bot_res["code"] == "bot_ignored"

    # Two concurrent White PRs both validated on initial board
    assert validate_pull_request("/move e2e4", "alice", 10, ["moves/move.txt"], state_path=paths["state"])["valid"]
    assert validate_pull_request("/move d2d4", "charlie", 11, ["moves/move.txt"], state_path=paths["state"])["valid"]

    # PR #10 merges first and applies e2e4
    first = process_merged_pull_request(
        pr_title="/move e2e4",
        pr_author="alice",
        pr_number=10,
        changed_files=["moves/move.txt"],
        state_path=paths["state"],
        pgn_path=paths["pgn"],
        svg_path=paths["svg"],
        readme_path=paths["readme"],
    )
    assert first["applied"] is True
    snapshot_after_first = paths["state"].read_bytes()

    # Duplicate reprocessing of PR #10 is idempotently rejected
    dup = process_merged_pull_request(
        pr_title="/move e2e4",
        pr_author="alice",
        pr_number=10,
        changed_files=["moves/move.txt"],
        state_path=paths["state"],
        pgn_path=paths["pgn"],
        svg_path=paths["svg"],
        readme_path=paths["readme"],
    )
    assert dup["applied"] is False
    assert dup["code"] == "duplicate_pr"
    assert paths["state"].read_bytes() == snapshot_after_first

    # PR #11 merges second (stale!) -> rejected without overwriting game state
    stale = process_merged_pull_request(
        pr_title="/move d2d4",
        pr_author="charlie",
        pr_number=11,
        changed_files=["moves/move.txt"],
        state_path=paths["state"],
        pgn_path=paths["pgn"],
        svg_path=paths["svg"],
        readme_path=paths["readme"],
    )
    assert stale["applied"] is False
    assert stale["label"] == LABEL_INVALID
    assert "stale or illegal" in stale["reason"].lower()
    assert paths["state"].read_bytes() == snapshot_after_first


def test_cli_entrypoints_write_output_json(tmp_path: Path) -> None:
    paths = _setup_temp_game(tmp_path)
    changed_json = tmp_path / "changed.json"
    changed_json.write_text(json.dumps(["moves/move.txt"]), encoding="utf-8")
    val_out = tmp_path / "val.json"
    proc_out = tmp_path / "proc.json"

    exit_valid = validate_main(
        [
            "--pr-title", "/move g1f3",
            "--pr-author", "alice",
            "--pr-number", "7",
            "--base-ref", "main",
            "--default-branch", "main",
            "--changed-files-json", str(changed_json),
            "--state-path", str(paths["state"]),
            "--output-json", str(val_out),
        ]
    )
    assert exit_valid == 0
    assert json.loads(val_out.read_text(encoding="utf-8"))["san"] == "Nf3"

    exit_invalid = validate_main(
        [
            "--pr-title", "/move g1f4",
            "--pr-author", "alice",
            "--pr-number", "8",
            "--changed-files-json", str(changed_json),
            "--state-path", str(paths["state"]),
        ]
    )
    assert exit_invalid == 1

    exit_proc = process_main(
        [
            "--pr-title", "/move g1f3",
            "--pr-author", "alice",
            "--pr-number", "7",
            "--changed-files-json", str(changed_json),
            "--state-path", str(paths["state"]),
            "--pgn-path", str(paths["pgn"]),
            "--svg-path", str(paths["svg"]),
            "--readme-path", str(paths["readme"]),
            "--output-json", str(proc_out),
        ]
    )
    assert exit_proc == 0
    assert json.loads(proc_out.read_text(encoding="utf-8"))["applied"] is True


def test_workflow_files_enforce_security_invariants() -> None:
    workflows_dir = REPO_ROOT / ".github" / "workflows"
    validate_yml = (workflows_dir / "validate-pr.yml").read_text(encoding="utf-8")
    process_yml = (workflows_dir / "process-merged-pr.yml").read_text(encoding="utf-8")
    init_yml = (workflows_dir / "initialize-game.yml").read_text(encoding="utf-8")

    # Never checkout untrusted PR head code in pull_request_target workflows
    assert "pull_request.head" not in validate_yml
    assert "pull_request.head" not in process_yml

    # Minimal permissions on validate-pr.yml (no contents: write)
    assert "contents: read" in validate_yml
    assert "contents: write" not in validate_yml

    # Serialized concurrency on mutating workflows
    assert "group: chess-game-state-update" in process_yml
    assert "cancel-in-progress: false" in process_yml
    assert "group: chess-game-state-update" in init_yml
    assert "cancel-in-progress: false" in init_yml

    # Pinned exact action versions across all workflows
    for content in (validate_yml, process_yml, init_yml):
        assert "actions/checkout@v4.2.2" in content
        assert "actions/setup-python@v5.6.0" in content
