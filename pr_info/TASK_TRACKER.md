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

### Step 1: `dependency_summary` and the `IssueData` counts — [step_1.md](./steps/step_1.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, lint-imports) — fix all issues
- [x] Commit message prepared

### Step 2: List loop — raw-payload PR detection and the `blocked` filter — [step_2.md](./steps/step_2.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, lint-imports) — fix all issues
- [x] Commit message prepared

### Step 3: `IssueManager.list_dependencies` + `repo_full_name_from_api_url` — [step_3.md](./steps/step_3.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, lint-imports) — fix all issues
- [x] Commit message prepared

### Step 4: Formatter helpers, view lines, list marker — [step_4.md](./steps/step_4.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, lint-imports) — fix all issues
- [x] Commit message prepared

### Step 5: `github_issue_view` dependency lines — [step_5.md](./steps/step_5.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, lint-imports, file size ≤ 750) — fix all issues
- [x] Commit message prepared

### Step 6: `github_issue_list` `blocked` param and marker — [step_6.md](./steps/step_6.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, lint-imports, file size ≤ 750) — fix all issues
- [x] Commit message prepared

### Step 7: `github_subissue_list` blocked markers — [step_7.md](./steps/step_7.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, lint-imports, file size ≤ 750) — fix all issues
- [x] Commit message prepared

### Step 8: `SearchSpec` — dependency qualifiers, wrapping, sort/order validation — [step_8.md](./steps/step_8.md)

- [ ] Implementation (tests + production code)
- [ ] Quality checks (pylint, pytest, mypy, lint-imports) — fix all issues
- [ ] Commit message prepared

### Step 9: Advanced-search transport and `github_search` wiring — [step_9.md](./steps/step_9.md)

- [ ] Implementation (tests + production code)
- [ ] Quality checks (pylint, pytest, mypy, lint-imports, file size ≤ 750) — fix all issues
- [ ] Commit message prepared

### Step 10: Cache schema version 2 forces one full refresh — [step_10.md](./steps/step_10.md)

- [ ] Implementation (tests + production code)
- [ ] Quality checks (pylint, pytest, mypy, lint-imports) — fix all issues
- [ ] Commit message prepared

### Step 11: Cache re-read of issues cached as blocked — [step_11.md](./steps/step_11.md)

- [ ] Implementation (tests + production code)
- [ ] Quality checks (pylint, pytest, mypy, lint-imports, file size ≤ 750) — fix all issues
- [ ] Commit message prepared

### Step 12: README — [step_12.md](./steps/step_12.md)

- [ ] Implementation (README updates, within the 750-line limit)
- [ ] Quality checks (pylint, pytest, mypy, file size ≤ 750) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main`, address findings
- [ ] PR summary prepared
