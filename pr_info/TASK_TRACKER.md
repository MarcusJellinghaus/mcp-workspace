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

### Step 1: List fields in `OpenPullRequest`, parsing, snapshot reuse guard

See [step_1.md](./steps/step_1.md)

- [ ] Implementation (tests + production code): test helpers, parser / reuse-guard / merge tests, `_logins`, `_parse_pr` fields, `_LIST_FIELDS` guard in `_snapshot_or_fetch`, module docstring, README, release notes
- [ ] Quality checks (format, mypy, ruff, pytest caching tests + unit suite) — fix all issues
- [ ] Commit message prepared

### Step 2: Public `PullRequestCache.open_prs()`

See [step_2.md](./steps/step_2.md)

- [ ] Implementation (tests + production code): `TestOpenPrs`, `open_prs()` / `_open_prs`, module docstring, README, release notes
- [ ] Quality checks (format, mypy, ruff, pytest caching tests + unit suite) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main`
- [ ] PR summary prepared
