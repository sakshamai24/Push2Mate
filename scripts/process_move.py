"""Post-merge Pull Request processor for Push2Mate.

Runs ONLY after a Pull Request has been merged into the default branch:
1. Ignores bot-authored PRs safely to avoid workflow loops.
2. Re-validates the PR title, protected files, idempotency, and move legality
   against the LATEST default-branch game state (never trusts prior PR checks).
3. If valid: applies the move, atomically updates `game/game_state.json`,
   `game/game.pgn`, `assets/chessboard.svg`, and `README.md`.
4. If stale, duplicate, or invalid: preserves the existing game state untouched
   and reports a clear diagnostic comment for the PR.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable

from scripts.chess_engine import GameStateError, apply_move, load_game_state, save_game_state
from scripts.render_board import generate_board_svg
from scripts.update_readme import update_readme
from scripts.utils import (
    CHESSBOARD_SVG_PATH,
    GAME_PGN_PATH,
    GAME_STATE_PATH,
    README_PATH,
    MoveTitleError,
    atomic_write_json,
    find_protected_modifications,
    parse_move_title,
    sanitize_markdown_text,
    sanitize_username,
)
from scripts.validate_move import LABEL_APPLIED, LABEL_INVALID, LABEL_VALID

BOT_AUTHORS: frozenset[str] = frozenset(
    {
        "github-actions[bot]",
        "dependabot[bot]",
        "renovate[bot]",
    }
)


def is_bot_author(author: str | None) -> bool:
    """Return True if *author* represents an automated GitHub bot account."""
    if not author or not isinstance(author, str):
        return False
    lowered = author.strip().lower()
    return lowered in BOT_AUTHORS or lowered.endswith("[bot]")


def _build_applied_comment(state: dict[str, Any], pr_number: int | None) -> str:
    last_move = state.get("last_move") or {}
    uci = sanitize_markdown_text(str(last_move.get("uci", "")), max_length=16)
    san = sanitize_markdown_text(str(last_move.get("san", "")), max_length=16)
    color = sanitize_markdown_text(str(last_move.get("color", "")).capitalize(), max_length=16)
    player = last_move.get("player")
    actor = f"`@{sanitize_username(str(player))}`" if player else "Player"
    status_message = sanitize_markdown_text(str(state.get("status_message", "")), max_length=160)
    pr_ref = f" (PR #{pr_number})" if pr_number is not None else ""

    return "\n".join(
        [
            f"### ♟️ Move Applied{pr_ref}",
            "",
            f"- **Move:** **{san}** (`{uci}`)",
            f"- **Played By:** {color} ({actor})",
            f"- **Game Status:** {status_message}",
            f"- **Total Moves:** `{state.get('total_moves', 0)}`",
            "",
            "The game state, PGN, SVG chessboard, and `README.md` have been updated automatically.",
        ]
    )


def _build_rejected_merge_comment(
    code: str,
    reason: str,
    pr_title: str | None,
    violations: list[str] | None = None,
) -> str:
    safe_title = sanitize_markdown_text(pr_title or "", max_length=100)
    heading = (
        "### ℹ️ Move Already Processed"
        if code == "duplicate_pr"
        else "### ⚠️ Merged PR Move Not Applied"
    )
    lines = [
        heading,
        "",
        f"- **PR Title:** `{safe_title or '(empty)'}`",
        f"- **Reason:** {reason}",
    ]
    if violations:
        lines.append("- **Protected Files Modified:**")
        for path in violations:
            lines.append(f"  - `{sanitize_markdown_text(path, max_length=150)}`")
    lines.extend(
        [
            "",
            "The existing game state on the default branch was **not** modified or reset.",
        ]
    )
    return "\n".join(lines)


def process_merged_pull_request(
    pr_title: str | None,
    pr_author: str | None = None,
    pr_number: int | None = None,
    changed_files: Iterable[str] = (),
    state_path: Path | str = GAME_STATE_PATH,
    pgn_path: Path | str = GAME_PGN_PATH,
    svg_path: Path | str = CHESSBOARD_SVG_PATH,
    readme_path: Path | str = README_PATH,
) -> dict[str, Any]:
    """Re-validate and apply a merged chess move PR against the latest game state."""
    # 1. Ignore bot commits / PRs to prevent infinite loops
    if is_bot_author(pr_author):
        return {
            "applied": False,
            "skipped": True,
            "code": "bot_ignored",
            "reason": f"Ignored bot-authored PR from `{sanitize_username(pr_author)}`.",
            "uci": None,
            "san": None,
            "label": None,
            "remove_labels": [],
            "comment": None,
            "commit_message": None,
        }

    # 2. Re-check protected files
    violations = find_protected_modifications(changed_files)
    if violations:
        reason = (
            "Merged PR modified protected files. Move was rejected to protect game integrity."
        )
        return {
            "applied": False,
            "skipped": False,
            "code": "protected_files_modified",
            "reason": reason,
            "uci": None,
            "san": None,
            "protected_violations": violations,
            "label": LABEL_INVALID,
            "remove_labels": [LABEL_VALID],
            "comment": _build_rejected_merge_comment(
                "protected_files_modified", reason, pr_title, violations=violations
            ),
            "commit_message": None,
        }

    # 3. Parse `/move <UCI_MOVE>` from PR title
    try:
        uci_move = parse_move_title(pr_title)
    except MoveTitleError as exc:
        reason = str(exc)
        return {
            "applied": False,
            "skipped": False,
            "code": "invalid_title",
            "reason": reason,
            "uci": None,
            "san": None,
            "label": LABEL_INVALID,
            "remove_labels": [LABEL_VALID],
            "comment": _build_rejected_merge_comment("invalid_title", reason, pr_title),
            "commit_message": None,
        }

    # 4. Load LATEST game state from default branch
    try:
        current_state = load_game_state(state_path)
    except GameStateError as exc:
        reason = f"Failed to load latest game state: {exc}"
        return {
            "applied": False,
            "skipped": False,
            "code": "corrupted_state",
            "reason": reason,
            "uci": uci_move,
            "san": None,
            "label": LABEL_INVALID,
            "remove_labels": [LABEL_VALID],
            "comment": _build_rejected_merge_comment("corrupted_state", reason, pr_title),
            "commit_message": None,
        }

    # 5. Re-validate and apply move against the latest state
    outcome = apply_move(
        state=current_state,
        uci_move=uci_move,
        player=pr_author,
        pr_number=pr_number,
    )
    if not outcome.applied:
        code = outcome.validation.code
        reason = outcome.validation.reason
        if code == "duplicate_pr":
            return {
                "applied": False,
                "skipped": True,
                "code": code,
                "reason": reason,
                "uci": uci_move,
                "san": None,
                "label": None,
                "remove_labels": [],
                "comment": _build_rejected_merge_comment(code, reason, pr_title),
                "commit_message": None,
            }
        stale_reason = (
            f"Re-validation against the latest board failed (stale or illegal move): {reason}"
        )
        return {
            "applied": False,
            "skipped": False,
            "code": code,
            "reason": stale_reason,
            "uci": uci_move,
            "san": None,
            "label": LABEL_INVALID,
            "remove_labels": [LABEL_VALID],
            "comment": _build_rejected_merge_comment(code, stale_reason, pr_title),
            "commit_message": None,
        }

    # 6. Atomically persist game state, PGN, SVG chessboard, and README
    new_state = outcome.state
    save_game_state(new_state, state_path=state_path, pgn_path=pgn_path)
    generate_board_svg(state_path=state_path, output_path=svg_path)
    update_readme(state_path=state_path, readme_path=readme_path)

    san = outcome.validation.san or uci_move
    pr_suffix = f" (PR #{pr_number})" if pr_number is not None else ""
    commit_message = f"chore(chess): apply move {san} ({uci_move}){pr_suffix} [skip ci]"

    return {
        "applied": True,
        "skipped": False,
        "code": "ok",
        "reason": outcome.validation.reason,
        "uci": uci_move,
        "san": san,
        "turn": new_state["turn"],
        "status": new_state["status"],
        "label": LABEL_APPLIED,
        "remove_labels": [LABEL_INVALID],
        "comment": _build_applied_comment(new_state, pr_number),
        "commit_message": commit_message,
    }


def _load_changed_files(args: argparse.Namespace) -> list[str]:
    files: list[str] = list(args.changed_file or [])
    if args.changed_files_json:
        raw = Path(args.changed_files_json).read_text(encoding="utf-8")
        parsed = json.loads(raw)
        if not isinstance(parsed, list):
            raise ValueError("--changed-files-json must contain a JSON array of file paths.")
        files.extend(str(item) for item in parsed)
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Process a merged chess move PR.")
    parser.add_argument("--pr-title", default=os.environ.get("PR_TITLE", ""))
    parser.add_argument("--pr-author", default=os.environ.get("PR_AUTHOR"))
    parser.add_argument("--pr-number", type=int, default=None)
    parser.add_argument("--changed-file", action="append", default=[])
    parser.add_argument("--changed-files-json", default=None)
    parser.add_argument("--state-path", default=str(GAME_STATE_PATH))
    parser.add_argument("--pgn-path", default=str(GAME_PGN_PATH))
    parser.add_argument("--svg-path", default=str(CHESSBOARD_SVG_PATH))
    parser.add_argument("--readme-path", default=str(README_PATH))
    parser.add_argument("--output-json", default=None)
    args = parser.parse_args(argv)

    pr_number = args.pr_number
    if pr_number is None and os.environ.get("PR_NUMBER", "").isdigit():
        pr_number = int(os.environ["PR_NUMBER"])

    changed_files = _load_changed_files(args)
    report = process_merged_pull_request(
        pr_title=args.pr_title,
        pr_author=args.pr_author,
        pr_number=pr_number,
        changed_files=changed_files,
        state_path=args.state_path,
        pgn_path=args.pgn_path,
        svg_path=args.svg_path,
        readme_path=args.readme_path,
    )

    if args.output_json:
        atomic_write_json(args.output_json, report)

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
