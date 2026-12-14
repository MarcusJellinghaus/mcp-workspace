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

### Step 1: PR times on IssuePR and in the query

See [step_1.md](./steps/step_1.md)

- [x] Implementation (tests + production code): `created_at` / `merged_at` / `closed_at` on `IssuePR`, query fields, `_parse`, release note
- [x] Quality checks — fix all issues (includes vulture, required by the issue; whitelist only flagged fields)
- [x] Commit message prepared

### Step 2: Export IssuePR, IssuePRs and query_issue_prs from github_operations.issues

See [step_2.md](./steps/step_2.md)

- [ ] Implementation (tests + production code): export test, `issues/__init__.py` import / `__all__` / docstring, release-note bullet
- [ ] Quality checks — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against the plan and summary
- [ ] PR summary prepared
