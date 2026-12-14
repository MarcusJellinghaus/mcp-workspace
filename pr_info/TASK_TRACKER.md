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

### Step 1: ruff selects PLE and PLW; pylint W0603 owned by ruff; fix the 6 hits — [step_1.md](./steps/step_1.md)

- [x] Implementation: `pyproject.toml` (ruff `select` gets `PLE`/`PLW`, pylint disables `W0603`, reworded jenkins_watch comment), `noqa: PLW0603` at the 5 `global` sites, loop-variable rename in `tree_listing.py`
- [x] Quality checks — fix all issues
- [x] Commit message prepared

### Step 2: CI pylint runs with `--jobs 0` — [step_2.md](./steps/step_2.md)

- [ ] Implementation: `push-checks` pylint row in `.github/workflows/ci.yml` gets `--jobs 0` and its comment
- [ ] Quality checks — fix all issues
- [ ] Commit message prepared

### Step 3: Rules text — pylint runs in CI only — [step_3.md](./steps/step_3.md)

- [ ] Implementation: `.claude/CLAUDE.md` Pylint paragraph, `run_pylint_check` → `run_ruff_check` in refactoring guide and rebase skill, `python.md` copied from mcp_coder
- [ ] Quality checks — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main`; address findings
- [ ] PR summary prepared
