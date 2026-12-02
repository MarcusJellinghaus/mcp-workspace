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

### Step 1: `fetch_origin_pruned` — fetch origin with `--prune`

See [step_1.md](./steps/step_1.md)

- [x] Implementation (tests + production code): `PRUNE_FETCH_ARGS`, `fetch_origin_pruned`, module docstring
- [x] Quality checks (pylint, pytest, mypy) — fix all issues
- [x] Commit message prepared

### Step 2: `FastForwardResult` + `fast_forward_current_branch`

See [step_2.md](./steps/step_2.md)

- [ ] Implementation (tests + production code): `FastForwardResult` in `core.py` + export, `fast_forward_current_branch` in `branches.py`, `TestFastForwardCurrentBranch`
- [ ] Quality checks (pylint, pytest, mypy) — fix all issues
- [ ] Commit message prepared

### Step 3: `git_branch(update=True)` — tool wiring, rendering, tests

See [step_3.md](./steps/step_3.md)

- [ ] Implementation (tests + production code): `update` parameter, orchestration + `_render_update`, `switch_branch` hint text, schema snapshot, unit tests, `test_git_branch_update.py` integration tests
- [ ] Quality checks (pylint, pytest, mypy) — fix all issues
- [ ] Commit message prepared

### Step 4: Documentation

See [step_4.md](./steps/step_4.md)

- [ ] Implementation: README, SECURITY, LIBRARY_USE, ARCHITECTURE, `.claude/CLAUDE.md`, `tests/LLM_Test.md`, release notes; verify no doc still says `git_branch` never fetches
- [ ] Quality checks (pylint, pytest, mypy) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main`, address findings
- [ ] PR summary prepared
