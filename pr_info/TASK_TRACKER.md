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

### Step 1: `_require_repository()` carries the repository failure reason

See [step_1.md](./steps/step_1.md)

- [x] Implementation: tests + `_require_repository()` in `BaseGitHubManager`, used by `_list_issues_no_error_handling`
- [x] Quality checks — fix all issues
- [x] Commit message prepared

### Step 2: Public raising reads for an issue and its comments

See [step_2.md](./steps/step_2.md)

- [ ] Implementation: tests + `_read_issue`, `get_issue_or_raise`, `get_comments_or_raise`; `get_issue` / `get_comments` become wrappers
- [ ] Quality checks — fix all issues
- [ ] Commit message prepared

### Step 3: `github_read_error` helper

See [step_3.md](./steps/step_3.md)

- [ ] Implementation: tests + `github_read_error` in `toolset/_github_common.py`; re-export `RequestException`
- [ ] Quality checks — fix all issues
- [ ] Commit message prepared

### Step 4: `github_issue_view` and `github_issue_list` report failed reads

See [step_4.md](./steps/step_4.md)

- [ ] Implementation: tests + wire both tools to the raising reads, update existing tool tests and the `format_issue_list` comment
- [ ] Quality checks — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main`
- [ ] PR summary prepared
