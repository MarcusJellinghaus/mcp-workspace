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

### Step 1: Reset tolerance in the rate-limit budget record — [step_1.md](./steps/step_1.md)

- [x] Implementation: `test_merge_window` parameter table (drift rows fail first), `RESET_TOLERANCE` and tolerance in `_merge`, release-notes section
- [x] Quality checks — fix all issues
- [x] Commit message prepared

### Step 2: No traceback for a rate limit in `_get_repository` — [step_2.md](./steps/step_2.md)

- [x] Implementation: extend `test_rate_limit_error_propagates` with log assertions (fails first), remove `@log_function_call` and its import, release-notes line
- [x] Quality checks — fix all issues
- [x] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main`, fix any findings
- [ ] PR summary prepared
