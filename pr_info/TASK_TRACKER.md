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

### Step 1: Commit failure — stdout in error text + stdout fallback ([step_1.md](./steps/step_1.md))

- [x] Implementation (tests + production code): `_commit_failure`, `_run_commit`, `_NOTHING_TO_COMMIT*` constants, stdout tests
- [x] Quality checks (pylint, pytest, mypy, format) — fix all issues
- [x] Commit message prepared

### Step 2: Nothing-to-commit pre-check against HEAD / empty tree ([step_2.md](./steps/step_2.md))

- [x] Implementation (scratch-probe preconditions, tests + production code): `_base_tree`, `_change_check`, `diff --quiet` pre-check, updated mocked sequences, new integration tests, docstring note
- [x] Quality checks (pylint, pytest, mypy, format, `.scratch/` deleted) — fix all issues
- [x] Commit message prepared

### Step 3: Pure parser for `git diff --raw -z` ([step_3.md](./steps/step_3.md))

- [ ] Implementation (tests + production code): `DiffRawEntry`, `parse_diff_raw_z`, `TestParseDiffRawZ`
- [ ] Quality checks (pylint, pytest, mypy, format) — fix all issues
- [ ] Commit message prepared

### Step 4: `_chunk_paths` per-item overhead ([step_4.md](./steps/step_4.md))

- [ ] Implementation (tests + production code): `overhead` parameter, overhead tests
- [ ] Quality checks (pylint, pytest, mypy, format) — fix all issues
- [ ] Commit message prepared

### Step 5: Trigger + temp-index route ([step_5.md](./steps/step_5.md))

- [ ] Implementation (tests + production code): `_needs_temp_index`, `_commit_via_temp_index`, trigger query, docstring rewrite, mocked sequences/failure-path tests, new `test_commit_paths_mode.py`
- [ ] Quality checks (pylint, pytest, mypy, format) — fix all issues
- [ ] Commit message prepared

### Step 6: Merge / cherry-pick guard on the temp-index route ([step_6.md](./steps/step_6.md))

- [ ] Implementation (tests + production code): `_PARTIAL_COMMIT_STATE` guard, docstring, merge and cherry-pick integration tests
- [ ] Quality checks (pylint, pytest, mypy, format) — fix all issues
- [ ] Commit message prepared

### Step 7: Tool description, README, release notes ([step_7.md](./steps/step_7.md))

- [ ] Implementation: `git_commit` docstring, README row, release-notes entry
- [ ] Quality checks (pylint, pytest, mypy, format) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main`; fix findings
- [ ] PR summary prepared (title + description)
