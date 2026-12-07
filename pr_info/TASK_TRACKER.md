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

### Step 1: Extract `poll_branch_status` / `BranchStatusPollResult`

See [step_1.md](./steps/step_1.md)

- [ ] Implementation: write `tests/checks/test_branch_status_poll_result.py`, add `BranchStatusPollResult` and `poll_branch_status` in `branch_status_polling.py`, have `async_poll_branch_status` call it, add the release-notes entry
- [ ] Quality checks (pylint, mypy, pytest `-n auto`, tach, lint-imports): fix all issues, existing tests unmodified
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: check the full branch diff against `summary.md`, and confirm `async_poll_branch_status` output is unchanged
- [ ] PR summary prepared
