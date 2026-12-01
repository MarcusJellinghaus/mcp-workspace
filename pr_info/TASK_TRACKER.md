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

### Step 1: `git_move` passes `--` before both paths

See [step_1.md](./steps/step_1.md)

- [x] Implementation (tests + production code): parametrized `test_move_tracked_file_special_name_uses_git` (fails first), then `repo.git.mv("--", source_git, dest_git)`
- [x] Quality checks (format, pylint, pytest `-n auto`, mypy) — fix all issues
- [x] Commit message prepared

### Step 2: `is_file_tracked` decides on the return code of `ls-files --error-unmatch`

See [step_2.md](./steps/step_2.md)

- [ ] Implementation (tests + production code): `_setup_special_names` helper + parametrized `test_is_file_tracked_special_names`, move rows for `ü.txt` / `-a.txt` (expected rows fail first), then `run_git_raw` + return code in `is_file_tracked`, docstring update, release-notes entry
- [ ] Quality checks (format, pylint, pytest `-n auto`, mypy) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review full branch diff against `main`, address findings
- [ ] PR summary prepared
