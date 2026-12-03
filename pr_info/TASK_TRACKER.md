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

### Step 1: Integration-test cleanup — [step_1.md](./steps/step_1.md)

- [x] Implementation: remove duplicate/misgrouped integration tests, re-mark PR validation tests `git_integration`, add `close_issue(-1)` and whitespace-title unit cases
- [x] Quality checks (pylint, pytest `-n auto`, mypy, vulture) — fix all issues
- [x] Commit message prepared

### Step 2: GitHub layer `DependenciesMixin.write_blocked_by` — [step_2.md](./steps/step_2.md)

- [x] Implementation: tests in `test_dependencies_mixin.py` + `dependencies_mixin.py` + `IssueManager` base class
- [x] Quality checks (pylint, pytest `-n auto`, mypy, lint-imports) — fix all issues
- [x] Commit message prepared

### Step 3: Toolset `github_issue_blocked_by_add` / `_remove` — [step_3.md](./steps/step_3.md)

- [x] Implementation: tests (`test_github_dependencies_tools.py`, `EXPECTED`, schema snapshots, reference cases) + `github_dependencies.py`, `reference_name_text` move, `_GROUPS` registration
- [x] Quality checks (pylint, pytest `-n auto`, mypy, file size ≤ 750) — fix all issues
- [x] Commit message prepared

### Step 4: Documentation of the new tools — [step_4.md](./steps/step_4.md)

- [x] Implementation: `README.md`, `docs/LIBRARY_USE.md`, `.claude/CLAUDE.md`, `SECURITY.md`, `tests/LLM_Test.md`
- [x] Quality checks (pytest `-n auto`) — fix all issues
- [x] Commit message prepared

### Step 5: Cache re-reads issues that became blocked — [step_5.md](./steps/step_5.md)

- [ ] Implementation: conftest patch + `test_cache_newly_blocked.py` + `search_issues_advanced(per_page)`, `_reread_keys`, `blocked_search_query`, `search_blocked_numbers`, `reread_newly_blocked_issues`, `cache.py` step 5b2
- [ ] Quality checks (pylint, pytest `-n auto`, mypy, file size ≤ 750 for `cache.py`) — fix all issues
- [ ] Commit message prepared

### Step 6: Integration test against the test repo — [step_6.md](./steps/step_6.md)

- [ ] Implementation: `test_github_dependencies_integration.py` (lifecycle + cache query acceptance)
- [ ] Quality checks (pylint, mypy, pytest `-n auto`, single-module `github_integration` run) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main`
- [ ] PR summary prepared
