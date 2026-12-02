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

### Step 1: `issue_prs.py` — types, parser, query ([step_1.md](./steps/step_1.md))

- [ ] Implementation: tests in `tests/github_operations/issues/test_issue_prs.py`, then `src/mcp_workspace/github_operations/issues/issue_prs.py` (`IssuePR`, `IssuePRs`, `_parse`, `query_issue_prs`)
- [ ] Quality checks (pylint, pytest `-n auto`, mypy) — fix all issues
- [ ] Commit message prepared

### Step 2: Formatter — render the PR and Closed lines ([step_2.md](./steps/step_2.md))

- [ ] Implementation: tests in `tests/github_operations/test_formatters_issue_prs.py`, then `issue_prs` parameter and `_issue_pr_lines` in `formatters.py`
- [ ] Quality checks (pylint, pytest `-n auto`, mypy) — fix all issues
- [ ] Commit message prepared

### Step 3: Wire the lookup into `github_issue_view` ([step_3.md](./steps/step_3.md))

- [ ] Implementation: autouse lookup stubs and new tool tests, then `query_issue_prs` call, PR associations in `allowlist_for`, and docstring in `toolset/github_read.py`
- [ ] Quality checks (pylint, pytest `-n auto`, mypy) — fix all issues
- [ ] Commit message prepared

### Step 4: Docs and the `issue_update` skill ([step_4.md](./steps/step_4.md))

- [ ] Implementation: `README.md`, `SECURITY.md`, `docs/release-notes.md`, `.claude/skills/issue_update/SKILL.md`
- [ ] Quality checks (pylint, pytest `-n auto`, mypy) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main` and address findings
- [ ] PR summary prepared
