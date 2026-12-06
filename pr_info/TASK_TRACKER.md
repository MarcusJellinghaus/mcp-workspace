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

### Step 1: Port mcp_coder's task-tracker parser and its tests
[Details](./steps/step_1.md)

- [ ] Implementation: real-tracker guard test, ported parser tests, merged `test_task_tracker.py`, then rewritten `task_tracker.py`
- [ ] Quality checks (pylint, mypy, pytest, tach, lint-imports, vulture, ruff, file size) — fix all issues
- [ ] Commit message prepared

### Step 2: `get_step_progress` — assign tasks to steps by line number
[Details](./steps/step_2.md)

- [ ] Implementation: `test_task_tracker_step_progress.py` tests, then line-number-based `get_step_progress`
- [ ] Quality checks (pylint, mypy, pytest, tach, lint-imports, vulture, ruff, file size) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review all changes against the plan in `pr_info/steps/`
- [ ] PR summary prepared
