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

### Step 1: `describe` command — [step_1.md](./steps/step_1.md)

- [x] Implementation: tests (`test_arg_validation.py`, `test_git_path_args.py`, new `test_read_describe_reflog.py`) + `DESCRIBE_ALLOWED_FLAGS`, `describe` handler, tool description
- [x] Quality checks: format, pylint, pytest, mypy, ruff, tach, lint-imports, `check_file_size(max_lines=750)` — fix all issues
- [x] Commit message prepared

### Step 2: reflog via `log -g` / `--walk-reflogs`, with credential scrub — [step_2.md](./steps/step_2.md)

- [x] Implementation: tests (`test_arg_validation.py`, `test_arg_validation_clusters.py`, extend `test_read_describe_reflog.py`) + `-g`/`--walk-reflogs` in `LOG_ALLOWED_FLAGS`, scrub in `git_log`, docstrings, tool description
- [x] Quality checks: format, pylint, pytest, mypy, ruff, tach, lint-imports, `check_file_size(max_lines=750)` — fix all issues
- [x] Commit message prepared

### Step 3: Documentation — [step_3.md](./steps/step_3.md)

- [ ] Implementation: `README.md`, `SECURITY.md`, `.claude/CLAUDE.md`, `tests/LLM_Test.md` (Tests 2.1, 1.13), `docs/release-notes.md`
- [ ] Quality checks: pylint, pytest, mypy — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review full branch diff against `main`, address findings
- [ ] PR summary prepared
