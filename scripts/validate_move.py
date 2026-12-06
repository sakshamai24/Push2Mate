"""Read-only Pull Request move validator for Push2Mate.

Validates a proposed chess move PR against the trusted base branch's game state
without ever mutating repository files:
1. Verifies the PR targets the default branch (when provided).
2. Verifies the PR does not modify protected game, SVG, script, or workflow files.
3. Parses `/move <UCI_MOVE>` strictly from the PR title.
4. Loads `game/game_state.json` from the base branch and validates the move,
   player turn, terminal game conditions, and PR idempotency via python-chess.
5. Emits structured JSON (comment + label instructions) for GitHub Actions.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable

from scripts.chess_engine import GameStateError, load_game_state, validate_move
from scripts.utils import (
    GAME_STATE_PATH,
    MoveTitleError,
    atomic_write_json,
    find_protected_modifications,
    parse_move_title,
    sanitize_markdown_text,
    sanitize_username,
)

LABEL_VALID = "chess:valid"
LABEL_INVALID = "chess:invalid"
LABEL_APPLIED = "chess:applied"


def _build_valid_comment(
    uci: str,
    san: str,
    turn: str,
    author: str | None,
    state: dict[str, Any],
) -> str:
    actor = f"`@{sanitize_username(author)}`" if author else "Player"
    turn_label = turn.capitalize()
    next_turn = "Black" if turn == "white" else "White"
    move_num = (int(state.get("total_moves", 0)) // 2) + 1
    return "\n".join(
        [
            "### ✅ Chess Move Validated",
            "",
            f"- **Proposed Move:** `{uci}` (**{san}**)",
            f"- **Side:** {turn_label} (Move #{move_num})",
            f"- **Submitted By:** {actor}",
            f"- **Next Turn After Merge:** {next_turn}",
            "",
            "This move is legal against the current board position. "
            "Merge this Pull Request to apply the move and update the README chessboard.",
            "",
            "_Note: The move will be re-validated against the latest default branch upon merge._",
        ]
    )


def _build_invalid_comment(
    reason: str,
    pr_title: str | None,
    violations: list[str] | None = None,
) -> str:
    safe_title = sanitize_markdown_text(pr_title or "", max_length=100)
    lines = [
        "### ❌ Chess Move Validation Failed",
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
                "Please revert changes to protected files and only modify files inside `moves/` "
                "(for example, `moves/move.txt`).",
            ]
        )
    else:
        lines.extend(
            [
                "",
                "Please update your PR title to `/move <UCI_MOVE>` (for example, `/move e2e4`) "
                "with a legal move for the active side.",
            ]
        )
    lines.extend(
        [
            "",
            "_This validation step is read-only; the game state was not modified._",
        ]
    )
    return "\n".join(lines)


def validate_pull_request(
    pr_title: str | None,
    pr_author: str | None = None,
    pr_number: int | None = None,
    changed_files: Iterable[str] = (),
    base_ref: str | None = None,
    default_branch: str | None = None,
    state_path: Path | str = GAME_STATE_PATH,
) -> dict[str, Any]:
    """Perform full read-only validation of a chess move Pull Request."""
    # 1. Target branch check
    if base_ref and default_branch and base_ref != default_branch:
        reason = (
            f"Pull Requests must target the default branch `{sanitize_markdown_text(default_branch, 60)}` "
            f"(received `{sanitize_markdown_text(base_ref, 60)}`)."
        )
        return {
            "valid": False,
            "code": "wrong_base_branch",
            "reason": reason,
            "uci": None,
            "san": None,
            "label": LABEL_INVALID,
            "remove_labels": [LABEL_VALID],
            "comment": _build_invalid_comment(reason, pr_title),
        }

    # 2. Protected-file modification check
    violations = find_protected_modifications(changed_files)
    if violations:
        reason = (
            "Pull Request modifies protected repository files. "
            "Players may only edit files under `moves/`."
        )
        return {
            "valid": False,
            "code": "protected_files_modified",
            "reason": reason,
            "uci": None,
            "san": None,
            "protected_violations": violations,
            "label": LABEL_INVALID,
            "remove_labels": [LABEL_VALID],
            "comment": _build_invalid_comment(reason, pr_title, violations=violations),
        }

    # 3. Strict PR title parsing
    try:
        uci_move = parse_move_title(pr_title)
    except MoveTitleError as exc:
        reason = str(exc)
        return {
            "valid": False,
            "code": "invalid_title",
            "reason": reason,
            "uci": None,
            "san": None,
            "label": LABEL_INVALID,
            "remove_labels": [LABEL_VALID],
            "comment": _build_invalid_comment(reason, pr_title),
        }

    # 4. Load base-branch game state (read-only)
    try:
        state = load_game_state(state_path)
    except GameStateError as exc:
        reason = f"Unable to load game state from base branch: {exc}"
        return {
            "valid": False,
            "code": "corrupted_state",
            "reason": reason,
            "uci": uci_move,
            "san": None,
            "label": LABEL_INVALID,
            "remove_labels": [LABEL_VALID],
            "comment": _build_invalid_comment(reason, pr_title),
        }

    # 5. Validate chess move, turn, terminal state, and PR idempotency
    result = validate_move(
        state=state,
        uci_move=uci_move,
        player=pr_author,
        pr_number=pr_number,
    )
    if not result.valid:
        return {
            "valid": False,
            "code": result.code,
            "reason": result.reason,
            "uci": uci_move,
            "san": None,
            "turn": result.turn,
            "label": LABEL_INVALID,
            "remove_labels": [LABEL_VALID],
            "comment": _build_invalid_comment(result.reason, pr_title),
        }

    assert result.san is not None
    return {
        "valid": True,
        "code": "ok",
        "reason": result.reason,
        "uci": uci_move,
        "san": result.san,
        "turn": result.turn,
        "label": LABEL_VALID,
        "remove_labels": [LABEL_INVALID],
        "comment": _build_valid_comment(uci_move, result.san, result.turn, pr_author, state),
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
    parser = argparse.ArgumentParser(description="Read-only chess move PR validator.")
    parser.add_argument("--pr-title", default=os.environ.get("PR_TITLE", ""))
    parser.add_argument("--pr-author", default=os.environ.get("PR_AUTHOR"))
    parser.add_argument("--pr-number", type=int, default=None)
    parser.add_argument("--base-ref", default=os.environ.get("PR_BASE_REF"))
    parser.add_argument("--default-branch", default=os.environ.get("DEFAULT_BRANCH"))
    parser.add_argument("--changed-file", action="append", default=[])
    parser.add_argument("--changed-files-json", default=None)
    parser.add_argument("--state-path", default=str(GAME_STATE_PATH))
    parser.add_argument("--output-json", default=None)
    args = parser.parse_args(argv)

    pr_number = args.pr_number
    if pr_number is None and os.environ.get("PR_NUMBER", "").isdigit():
        pr_number = int(os.environ["PR_NUMBER"])

    changed_files = _load_changed_files(args)
    report = validate_pull_request(
        pr_title=args.pr_title,
        pr_author=args.pr_author,
        pr_number=pr_number,
        changed_files=changed_files,
        base_ref=args.base_ref,
        default_branch=args.default_branch,
        state_path=args.state_path,
    )

    if args.output_json:
        atomic_write_json(args.output_json, report)

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
