# Push2Mate

A serverless, GitHub-native multiplayer chess game powered entirely by Pull Requests, GitHub Actions, `python-chess`, and a live SVG chessboard rendered directly in this README.

![Status: In Progress](https://img.shields.io/badge/Status-In%20Progress-2ea44f?style=for-the-badge) ![Turn: Black to move](https://img.shields.io/badge/Turn-Black%20to%20move-1f2937?style=for-the-badge)

> **Current Turn:** ⬛ **Black to move**

---

## Chessboard

![GitHub Chess Board](assets/chessboard.svg)

---

## Game Information

| Field | Value |
| :--- | :--- |
| **White Player** | `@sksmagr23` |
| **Black Player** | _Waiting for player_ |
| **Current Turn** | ⬛ **Black to move** |
| **Game Status** | Black to move. |
| **Last Move** | **e3** (`e2e3`) by White (`@sksmagr23`) — PR #2 |
| **Total Moves** | `1` |
| **FEN** | `rnbqkbnr/pppppppp/8/8/8/4P3/PPPP1PPP/RNBQKBNR b KQkq - 0 1` |
| **PGN** | [game/game.pgn](game/game.pgn) |

---

## Move History

| Move | White | Black |
| ---: | :---: | :---: |
| 1 | `e3` | `—` |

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
