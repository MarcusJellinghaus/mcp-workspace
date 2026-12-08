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

### Step 1: Byte writer (`file_tools/byte_writer.py`)
See [step_1.md](./steps/step_1.md)

- [x] Implementation: tests + `write_bytes_atomically`, `set_executable`, `supports_exec_bit`
- [x] Quality checks (pylint, pytest, mypy) — fix all issues
- [x] Commit message prepared

### Step 2: `RefSnapshot.read_entry`, `common_dir`, `object_format`
See [step_2.md](./steps/step_2.md)

- [x] Implementation: tests + `RefEntry`, `NotAFileError`, `read_entry`, `common_dir`, `object_format`, `read_object_format`
- [x] Quality checks (pylint, pytest, mypy) — fix all issues
- [x] Commit message prepared

### Step 3: `open_ref_snapshot(..., ref=)` resolution
See [step_3.md](./steps/step_3.md)

- [x] Implementation: tests + `RefNotFoundError`, `_resolve_ref`, `ref` parameter
- [x] Quality checks (pylint, pytest, mypy) — fix all issues
- [x] Commit message prepared

### Step 4: `fetch_if_stale(..., force=)`
See [step_4.md](./steps/step_4.md)

- [x] Implementation: tests + `force` flag skipping the staleness throttle
- [x] Quality checks (pylint, pytest, mypy) — fix all issues
- [x] Commit message prepared

### Step 5: `checkout_render.py`: workspace settings, index, filter attributes
See [step_5.md](./steps/step_5.md)

- [x] Implementation: tests + `fold_path`, `_folded` via `fold_path`, `open_checkout`, `CheckoutRepo.read_index`, `filter_drivers`
- [x] Quality checks (pylint, pytest, mypy) — fix all issues
- [x] Commit message prepared

### Step 6: `checkout_render.py`: render, hash, stage
See [step_6.md](./steps/step_6.md)

- [x] Implementation: tests + `render`, `hash_bytes_at`, `hash_worktree`, `stage_mode`
- [x] Quality checks (pylint, pytest, mypy) — fix all issues
- [x] Commit message prepared

### Step 7: Diff report (`create_diff` / `is_binary` made public)
See [step_7.md](./steps/step_7.md)

- [x] Implementation: tests + renames, `_reference_copy_diff.py` (`line_ending_label`, `describe_difference`, `cap_diffs`)
- [x] Quality checks (pylint, pytest, mypy) — fix all issues
- [x] Commit message prepared

### Step 8: Phase 1: `read_sources`
See [step_8.md](./steps/step_8.md)

- [x] Implementation: tests + `_notes` → `reference_notes`, `_reference_copy_source.py` (`SourceItem`, `SourceBatch`, `read_sources`)
- [x] Quality checks (pylint, pytest, mypy) — fix all issues
- [x] Commit message prepared

### Step 9: Pure decision: `destination_mode`, `decide`
See [step_9.md](./steps/step_9.md)

- [x] Implementation: table-driven tests + `destination_mode`, `DestState`, `Decision`, `decide`
- [x] Quality checks (pylint, pytest, mypy) — fix all issues
- [x] Commit message prepared

### Step 10: Phase 2, evaluation and dry run: `apply_items(dry_run=True)`
See [step_10.md](./steps/step_10.md)

- [ ] Implementation: tests + `DestPlan`, `_evaluate`, `apply_items` (dry run only)
- [ ] Quality checks (pylint, pytest, mypy) — fix all issues
- [ ] Commit message prepared

### Step 11: Phase 2, real run: write, chmod, stage, confirm
See [step_11.md](./steps/step_11.md)

- [ ] Implementation: tests + real run in `apply_items` (write, chmod, stage, index confirmation)
- [ ] Quality checks (pylint, pytest, mypy) — fix all issues
- [ ] Commit message prepared

### Step 12: The tool `copy_reference_files`, registration, acceptance tests
See [step_12.md](./steps/step_12.md)

- [ ] Implementation: acceptance tests + `reference_copy.py`, registration, toolset/schema test updates, schema snapshot
- [ ] Quality checks (pylint, pytest, mypy, lint-imports, tach) — fix all issues
- [ ] Commit message prepared

### Step 13: Docs
See [step_13.md](./steps/step_13.md)

- [ ] Implementation: `reference.py` docstring/`usage`, README, LIBRARY_USE, SECURITY, reference-projects, ARCHITECTURE, CLAUDE.md, release notes
- [ ] Quality checks (pylint, pytest, mypy) — fix all issues
- [ ] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main`, address findings
- [ ] PR summary prepared
