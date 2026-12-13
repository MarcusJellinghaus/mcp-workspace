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

### Step 1: `update_branch` with `UpdateBranchResult` — [step_1.md](./steps/step_1.md)

- [x] Implementation (tests + production code): `UpdateBranchResult`, `update_branch`, package export, `merge_env` fixture move, `TestUpdateBranch`, release note
- [x] Quality checks — fix all issues (step's "Done when" also requires vulture clean, whitelisting an `UpdateBranchResult` field only if flagged)
- [x] Commit message prepared

## Pull Request

- [ ] PR review — review the full branch diff against `main`
- [ ] PR summary prepared
