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

### Step 1: Move recommendation logic to `branch_status_recommendations.py` (no behaviour change)
See [step_1.md](./steps/step_1.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [x] Commit message prepared

### Step 2: Extract shared collection helpers in `branch_status.py` (no behaviour change)
See [step_2.md](./steps/step_2.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [x] Commit message prepared

### Step 3: Report fields, `NOT_CHECKED` and remote rendering
See [step_3.md](./steps/step_3.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [x] Commit message prepared

### Step 4: Branch head and behind-by helpers on `BaseGitHubManager`
See [step_4.md](./steps/step_4.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [x] Commit message prepared

### Step 5: Repository-aware issue branch candidates (`get_issue_branch_candidates`)
See [step_5.md](./steps/step_5.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [x] Commit message prepared

### Step 6: Target module — strict issue → branch resolution
See [step_6.md](./steps/step_6.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [x] Commit message prepared

### Step 7: Local mode with a target — `collect_branch_status(..., *, target=None)`
See [step_7.md](./steps/step_7.md)

- [x] Implementation (tests + production code)
- [x] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [x] Commit message prepared

### Step 8: CI and wait helpers — optional manager and head-SHA parameters
See [step_8.md](./steps/step_8.md)

- [ ] Implementation (tests + production code)
- [ ] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [ ] Commit message prepared

### Step 9: Remote collector — `collect_remote_branch_status`
See [step_9.md](./steps/step_9.md)

- [ ] Implementation (tests + production code)
- [ ] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [ ] Commit message prepared

### Step 10: Polling — dispatch on `target`
See [step_10.md](./steps/step_10.md)

- [ ] Implementation (tests + production code)
- [ ] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [ ] Commit message prepared

### Step 11: Tool — `issue` and `reference_name` parameters
See [step_11.md](./steps/step_11.md)

- [ ] Implementation (tests + production code, schema snapshot)
- [ ] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [ ] Commit message prepared

### Step 12: Docs — usage text, README, release notes
See [step_12.md](./steps/step_12.md)

- [ ] Implementation (pinned usage-text tests + `reference.py`, README, release notes)
- [ ] Quality checks (pylint, pytest, mypy, ruff, lint-imports, tach, file size) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against the base branch and address findings
- [ ] PR summary prepared
