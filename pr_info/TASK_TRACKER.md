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

### Step 1: `file_lock` helper (primitive + context manager) — [step_1.md](./steps/step_1.md)

- [x] Implementation: tests in `tests/utils/test_file_lock.py` + `src/mcp_workspace/utils/file_lock.py`
- [x] Quality checks: pylint, pytest, mypy, tach, lint-imports — fix all issues
- [x] Commit message prepared

### Step 2: `traffic_log` on the shared primitive, tach — [step_2.md](./steps/step_2.md)

- [x] Implementation: `traffic_log.py` uses `try_lock_fd` / `unlock_fd`; `tach.toml` dependency (existing traffic log tests unchanged)
- [x] Quality checks: pylint, pytest, mypy, tach, lint-imports — fix all issues
- [x] Commit message prepared

### Step 3: `cache_lock`, `run_locked` and `os.replace` retries in `_store` — [step_3.md](./steps/step_3.md)

- [x] Implementation: `TestCacheLock`, updated `TestSaveCacheFileAtomicity` + `caching/_store.py`
- [x] Quality checks: pylint, pytest, mypy, tach — fix all issues
- [x] Commit message prepared

### Step 4: Label helpers under the cache lock, two-process test — [step_4.md](./steps/step_4.md)

- [x] Implementation: fake-path fixes in `test_cache_update.py`, new `test_cache_labels_lock.py` + `cache_labels.py` via `run_locked`
- [x] Quality checks: pylint, pytest, mypy, file size — fix all issues
- [x] Commit message prepared

### Step 5: PR and branch caches under the cache lock — [step_5.md](./steps/step_5.md)

- [x] Implementation: lock-held / lock-failure tests + `pull_requests.py` and `branches.py` via `run_locked`
- [x] Quality checks: pylint, pytest, mypy — fix all issues
- [x] Commit message prepared

### Step 6: Locked merge in `merge_into_cache_file` — [step_6.md](./steps/step_6.md)

- [x] Implementation: `test_cache_merge.py`, `test_cache_locked_merge.py`, refresh-issue tests + `LINK_FIELDS` move, `merge_into_cache_file` with `loaded` / `link_only` / `metadata`, `loaded` snapshot passed by callers
- [x] Quality checks: pylint, pytest, mypy, vulture, file size — fix all issues
- [x] Commit message prepared

### Step 7: `get_all_cached_issues` step 6 through the locked merge — [step_7.md](./steps/step_7.md)

- [x] Implementation: extended `test_cache_locked_merge.py`, test retargets + key sets and `merge_into_cache_file` call in `cache.py`, release notes
- [x] Quality checks: pylint, pytest (incl. serial performance tests), mypy, vulture, file size — fix all issues
- [x] Commit message prepared

## Pull Request

- [ ] PR review: review the full branch diff against `main`, address findings
- [ ] PR summary prepared
