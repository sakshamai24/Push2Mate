# GitHub Chess Arena

A serverless, GitHub-native multiplayer chess game powered entirely by Pull Requests, GitHub Actions, `python-chess`, and a live SVG chessboard rendered directly in this README.

![Status: In Progress](https://img.shields.io/badge/Status-In%20Progress-2ea44f?style=for-the-badge) ![Turn: White to move](https://img.shields.io/badge/Turn-White%20to%20move-f0d9b5?style=for-the-badge)

> **Current Turn:** ⬜ **White to move**

---

## Chessboard

![GitHub Chess Board](assets/chessboard.svg)

---

## Game Information

| Field | Value |
| :--- | :--- |
| **White Player** | _Waiting for player_ |
| **Black Player** | _Waiting for player_ |
| **Current Turn** | ⬜ **White to move** |
| **Game Status** | White to move. |
| **Last Move** | _None yet_ |
| **Total Moves** | `0` |
| **FEN** | `rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1` |
| **PGN** | [game/game.pgn](game/game.pgn) |

---

## Move History

_No moves played yet. Open a Pull Request titled `/move e2e4` to make the opening move!_

---

## How to Play

1. **Fork** this repository.
2. **Create a branch** for your move (for example, `move-e2e4`).
3. **Record your move note** in `moves/move.txt` so GitHub can open a Pull Request (never edit game state, SVG, script, or workflow files).
4. **Open a Pull Request** targeting the default branch with a title in exact UCI format:
   - `/move e2e4` (standard move)
   - `/move e1g1` (kingside castling)
   - `/move e7e8q` (pawn promotion to queen)
5. **Wait for GitHub Actions** to validate your move, post a comment, and apply a label (`chess:valid` or `chess:invalid`).
6. **Merge the PR** once it is validated as legal.
7. **Watch the README board update automatically** with the new position, SVG, PGN, and move history.

---

## Contribution Rules

- **One move per PR.**
- **Only propose the move** — keep PR diffs limited to `moves/`.
- **Do not manually edit** `game/`, `assets/`, `scripts/`, `.github/`, or `README.md`.
- **Invalid, out-of-turn, or stale moves are rejected** without altering the game state.
- **PRs must target the default branch.**
