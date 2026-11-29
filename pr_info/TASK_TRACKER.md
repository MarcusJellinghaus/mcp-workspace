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

<!-- Tasks populated from pr_info/steps/ by prepare_task_tracker -->

### Step 1: Default-setup probe in `verify_github_security` — [step_1.md](./steps/step_1.md)

- [x] Implementation: tests first (`test_security_probes.py`: key order, URL-dispatching `_make_repo`, request-shape tests by URL, `TestProbeDefaultSetup`), then `_probe_default_setup`, `codeql_default_setup` in `_SECURITY_KEYS` and return dict, docstrings
- [x] Quality checks (pylint, pytest `-n auto`, mypy, lint-imports) — fix all issues
- [x] Commit message prepared

### Step 2: Stricter workflow scan and combined `CodeQL` row — [step_2.md](./steps/step_2.md)

- [ ] Implementation: tests first (`test_security_rows.py`, `test_verify_formatting_github.py`, `test_verify.py`), then `_CODEQL_ANALYSIS_ACTIONS`, `_find_codeql_workflow`, `_combine_codeql`, `codeql` row key, `_LABEL_MAP` label `CodeQL`, docstrings
- [ ] Quality checks (pylint, pytest `-n auto`, mypy, lint-imports; no leftover `codeql_workflow` / `"CodeQL workflow"` / `_check_codeql_workflow` / `_CODEQL_ACTION_PREFIX`) — fix all issues
- [ ] Commit message prepared

### Step 3: Docs — `verify.md` and release notes — [step_3.md](./steps/step_3.md)

- [ ] Implementation: `docs/verify.md` GITHUB SECURITY CodeQL row and permission; `docs/release-notes.md` new `#426` section at top
- [ ] Quality checks (Markdown read back, pytest `-n auto`) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review full branch diff against `main`, address findings
- [ ] PR summary prepared
