# Task Status Tracker

## Instructions for LLM

This tracks **Feature Implementation** consisting of multiple **Tasks**.

**Summary:** See [summary.md](./steps/summary.md) for implementation overview.

**How to update tasks:**

1. Change [ ] to [x] when implementation step is fully complete (code + checks pass)
2. Change [x] to [ ] if task needs to be reopened
3. Add brief notes in the linked detail files if needed
4. Keep it simple - just GitHub-style checkboxes

**Task format:**

- [x] = Task complete (code + all checks pass)
- [ ] = Task not complete
- Each task links to a detail file in steps/ folder

---

## Tasks

### Step 1: `_NoGcRepo` — close repos without forced gc ([step_1.md](./steps/step_1.md))

- [x] Implementation: `test_repo_close.py` no-gc test, `test_edge_cases.py` patch target, `_NoGcRepo` + openers in `core.py`, `_close_repo_safely` trimmed, gitdb config (`pyproject.toml`, `.importlinter`, `docs/ARCHITECTURE.md`)
- [x] Quality checks (pylint, pytest `-n auto`, mypy, lint-imports, deptry, vulture) — fix all issues
- [x] Commit message prepared

### Step 2: `clone_repo` through `_NoGcRepo`, closed after cloning ([step_2.md](./steps/step_2.md))

- [x] Implementation: red `close` assertions in `TestCloneRepo`, then `clone_repo` via `_NoGcRepo.clone_from` + close and all six patches retargeted
- [x] Quality checks (pylint, pytest `-n auto`, mypy, lint-imports, deptry, vulture) — fix all issues
- [x] Commit message prepared

### Step 3: Test — repo folder can be deleted without gc ([step_3.md](./steps/step_3.md))

- [x] Implementation: `test_repo_folder_deletable_without_gc` with `_rmtree` helpers in `test_repo_close.py`
- [x] Quality checks (pylint, pytest `-n auto`, mypy) — fix all issues
- [x] Commit message prepared

### Step 4: One repo open in `get_branch_diff` and `get_compact_diff` ([step_4.md](./steps/step_4.md))

- [x] Implementation: open-count, detached-HEAD, not-a-repository and remote-fallback tests; `_branch_diff` + `_local_branch_exists` in `diffs.py`; `get_compact_diff` opens once
- [x] Quality checks (pylint, pytest `-n auto`, mypy, lint-imports, vulture) — fix all issues
- [x] Commit message prepared

### Step 5: `test_diffs.py` — build the feature branch with GitPython directly ([step_5.md](./steps/step_5.md))

- [ ] Implementation: `_add_feature_commit` + `feature_repo` fixture, rewrite branch-diff tests, drop unused imports, check `--durations=25` against the 30 s limit
- [ ] Quality checks (pylint, pytest `-n auto`, mypy) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main`, address findings
- [ ] PR summary prepared
