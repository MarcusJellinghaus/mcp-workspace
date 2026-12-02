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

### Step 1: Shared `bot_login` helper; body-editor sites use it — [step_1.md](./steps/step_1.md)

- [x] Implementation: `test_bot_login` parametrized table in `tests/github_operations/test_trust.py`; `bot_login` in `trust.py` (+ module docstring fix); `_editor_login` and `fetch_body_editor` use it
- [x] Quality checks (pylint, pytest `-n auto`, mypy) — fix all issues
- [x] Commit message prepared

### Step 2: Feedback query selects `__typename`; parsers report `<slug>[bot]` — [step_2.md](./steps/step_2.md)

- [x] Implementation: parser test, renamed query test, end-to-end trust test (confirm it fails first); query selects `__typename` twice; `_author_login` used by both parsers
- [x] Quality checks (pylint, pytest `-n auto`, mypy) — fix all issues
- [x] Commit message prepared

### Step 3: README and release notes — [step_3.md](./steps/step_3.md)

- [ ] Implementation: README "GitHub configuration" and "Commenter trust" bot allowlist form; `docs/release-notes.md` entry for #439
- [ ] Quality checks (pylint, pytest `-n auto`, mypy) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review full branch diff against `main`, address findings
- [ ] PR summary prepared
