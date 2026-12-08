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

### Step 1: Rewrite "Code quality checks" in `.claude/CLAUDE.md` — [step_1.md](./steps/step_1.md)

- [x] Implementation: check preconditions, replace the "Code quality checks" section with the target text
- [x] Quality checks: run the new pytest recipes (targeted unit, targeted `git_integration`, full unit suite) and review the diff against Done-when — fix all issues
- [x] Commit message prepared

## Pull Request

- [ ] PR review: review all changes on the branch against the issue and plan
- [ ] PR summary prepared
