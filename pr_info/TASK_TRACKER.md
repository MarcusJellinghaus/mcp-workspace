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

### Step 1: Public `check_linked_branch` and `LinkedBranchCheck`

See [step_1.md](./steps/step_1.md)

- [x] Implementation: tests in `tests/checks/test_linked_branch.py`, module `src/mcp_workspace/checks/linked_branch.py`, release-notes entry in `docs/release-notes.md`
- [x] Quality checks (format, pylint, mypy, pytest, tach, lint-imports, vulture) — fix all issues
- [x] Commit message prepared

### Step 2: `_collect_linked_branch_status` becomes a thin wrapper

See [step_2.md](./steps/step_2.md)

- [ ] Implementation: delegate `_collect_linked_branch_status` in `checks/branch_status.py` to `check_linked_branch`; update query comment in `linked_branches_mixin.py` (existing tests unchanged)
- [ ] Quality checks (format, pylint, mypy, pytest, tach, lint-imports, vulture, `branch_status.py` ≤ 750 lines) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main` and address findings
- [ ] PR summary prepared
