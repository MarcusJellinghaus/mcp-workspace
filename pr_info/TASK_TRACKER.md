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

### Step 1: Manager-building base-branch detection in `github_operations` — [step_1.md](./steps/step_1.md)

- [ ] Implementation: tests (`test_base_branch.py`, `test_package_exports.py`) + `github_operations/base_branch.py`, `__init__.py` export, release note
- [ ] Quality checks: format, pylint, mypy, pytest, ruff, tach, lint-imports — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review all changes against `summary.md` and `step_1.md`
- [ ] PR summary prepared
