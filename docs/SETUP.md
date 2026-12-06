# Setup and Deployment Guide — Push2Mate

Push2Mate runs entirely on GitHub repositories and GitHub Actions — no backend server, frontend app, database, or GitHub Pages site is required.

---

## 1. Local Development Setup

### Prerequisites
- Python **3.11+**
- Git

### Install Dependencies

```bash
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Run Automated Tests

```bash
pytest -v
```

### Simulate Gameplay Locally (No Commits or PRs Required)

Run the built-in end-to-end demo (covers valid moves, illegal moves, protected-file tampering, concurrent stale PRs, and duplicate PR idempotency in a temporary sandbox):

```bash
python -m scripts.simulate_local --demo
```

Simulate a specific sequence of moves (and optionally save outputs to inspect the generated SVG and README):

```bash
python -m scripts.simulate_local --moves e2e4 e7e5 g1f3 b8c6 --work-dir ./sim_preview
```

Launch an interactive local chess PR session:

```bash
python -m scripts.simulate_local --interactive
```

---

## 2. Deploying to GitHub

1. **Push the repository** to GitHub with your default branch set to `main` (or another default branch name — workflows read `github.event.repository.default_branch` automatically).
2. **Verify GitHub Actions permissions**:
   - Go to **Settings → Actions → General**.
   - Ensure Actions are enabled for the repository.
   - Under **Fork pull request workflows from outside collaborators**, choose the approval policy appropriate for your repo.
   - Each workflow declares explicit minimal `permissions:` blocks (`validate-pr.yml` uses `contents: read`; `process-merged-pr.yml` and `initialize-game.yml` use `contents: write`).
3. **Create game labels (optional — auto-created on first run)**:
   - `chess:valid` (`#2ea44f`)
   - `chess:invalid` (`#d73a4a`)
   - `chess:applied` (`#6f42c1`)
4. **Configure Branch Protection (Recommended)**:
   - Go to **Settings → Branches → Add branch protection rule** for `main`.
   - Enable **Require status checks to pass before merging** and select **Validate Proposed Move**.
   - Avoid rules that block `github-actions[bot]` commits from `process-merged-pr.yml` and `initialize-game.yml`.

---

## 3. Starting or Resetting a Game

1. Open the **Actions** tab in your GitHub repository.
2. Select **Initialize Chess Game** (`initialize-game.yml`).
3. Click **Run workflow** and optionally configure:
   - `white_player`: lock White to a specific GitHub username (or leave blank for first-mover assignment).
   - `black_player`: lock Black to a specific GitHub username (or leave blank).
   - `allow_same_player`: set `true` if you want to test both sides from a single GitHub account.
   - `initial_fen`: custom starting FEN (defaults to the standard chess opening position).

The workflow initializes `game/game_state.json` and `game/game.pgn`, regenerates `assets/chessboard.svg`, updates `README.md`, and commits the changes as `github-actions[bot]`.

---

## 4. Playing via Pull Requests

1. Fork the repository and create a new branch (e.g., `move-e2e4`).
2. Edit `moves/move.txt` with your move note (so GitHub has a non-empty diff without touching any protected files).
3. Open a Pull Request targeting the default branch titled `/move e2e4` (using lowercase UCI notation: `e2e4`, `e1g1`, `e7e8q`).
4. Wait for **Validate Chess Move PR** to comment and apply `chess:valid` (or `chess:invalid`).
5. Merge the validated PR. **Process Merged Chess Move PR** re-validates against the latest default branch, applies the move, regenerates `assets/chessboard.svg` and `README.md`, commits the update, and labels the PR `chess:applied`.

---

## 5. Security & Reliability Architecture

- **Untrusted fork isolation:** `validate-pr.yml` and `process-merged-pr.yml` use `pull_request_target` and check out **only the trusted base/default branch** — contributor PR code is never checked out or executed.
- **No shell injection:** Untrusted PR fields (`title`, `author`, `number`) are passed exclusively via environment variables and parsed in Python.
- **Protected-file enforcement:** Changed files are fetched from the GitHub REST API; any PR touching `game/`, `assets/`, `scripts/`, `.github/`, `tests/`, `docs/`, `README.md`, `requirements.txt`, `LICENSE`, `.svg`, or `.pgn` files is rejected.
- **Concurrency & idempotency:** Mutating workflows share the `chess-game-state-update` concurrency group (`cancel-in-progress: false`) so concurrent merges serialize cleanly. Every merged PR is re-validated against the latest state, recorded in `processed_prs`, and stale/duplicate PRs are rejected without modifying the game.
- **Atomic file writes:** State, PGN, SVG, and README updates write to a same-directory temporary file, `fsync`, and replace atomically.
