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

### Step 1: Row marker follows severity — [step_1.md](./steps/step_1.md)

- [x] Implementation (tests + production code): `_marker` helper in `verify_formatting.py`, `_combine_codeql` docstring, test helpers, fixture updates and new tests
- [x] Quality checks — fix all issues
- [x] Commit message prepared

### Step 2: Docs and release notes — [step_2.md](./steps/step_2.md)

- [ ] Implementation: `docs/verify.md` (CodeQL marker, exit-code wording, marker meaning) and `docs/release-notes.md` entry
- [ ] Quality checks — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review full branch diff against base branch, address findings
- [ ] PR summary prepared
