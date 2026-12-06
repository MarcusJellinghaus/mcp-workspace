# Summary — #451 Cross-process file lock on the GitHub cache files (MW2)

## Goal

Several processes (hub, `mcp-coder coordinator`, Jenkins jobs setting labels, the MCP
server) write `~/.mcp_coder/coordinator_cache/<repo>.{issues,prs,branches}.json`.
Each save is atomic, but every read-modify-write is unguarded, so the last writer wins.
After this PR, concurrent writers no longer lose each other's updates.

Epic: MarcusJellinghaus/mcp_coder#1561 (step MW2). Builds on MW1 (#450, PR #453).
mcp_coder's dispatch lock (G6, mcp_coder#1570) and single-instance lock (H1b,
mcp_coder#1571) reuse the new public `file_lock` helper.

## Architectural / design changes

### 1. New public lock helper — `mcp_workspace/utils/file_lock.py` (stdlib only)

Two layers:

- **Primitive** `try_lock_fd(fd, tries, wait_seconds) -> bool` / `unlock_fd(fd)`:
  non-blocking OS lock on **one byte at a high offset** (`msvcrt.locking` on Windows,
  `fcntl.flock` elsewhere), retried `tries` times. The high offset keeps the start of
  the file free for a holder's info (G6 writes "lock held by …"), and a second handle
  appending to the file is not blocked. Extracted from `traffic_log._try_lock` /
  `_unlock`; `traffic_log` now uses it and keeps its own fd, `_thread_lock` and
  50 × 2 ms budget.
- **`file_lock(path, timeout)`** context manager: a per-path `threading.Lock` (registry
  keyed on the normalised absolute path, guarded by a lock; `Lock`, not `RLock`, since
  H1b releases from another thread), then the OS lock on `path` itself. Creates the
  parent folder, opens `O_RDWR | O_CREAT` without truncation, wraps it `r+b`, yields the
  file object at position 0, flushes before unlocking, never deletes the file.
  - A lock still held when `timeout` runs out → `FileLockTimeout(TimeoutError)`, also for
    in-process contention. `timeout=0` = one non-blocking attempt.
  - Failure to open the lock file → plain `OSError` (G6 maps it to exit 1).
  - `FileLockTimeout` is an `OSError` subclass (via `TimeoutError`), so callers that
    treat both alike catch `OSError` once.

tach: `mcp_workspace.traffic_log` gains `mcp_workspace.utils` in `depends_on`.
`utils/__init__.py` stays import-free, so `main.py` → `traffic_log` still loads stdlib only.

### 2. Cache lock in `caching/_store.py`

- `cache_lock(cache_path)` = `file_lock(<cache file>.lock, CACHE_LOCK_TIMEOUT_SECONDS)`
  (5 s, one constant, read at call time). A sidecar, because locking the data file
  conflicts with `os.replace` on Windows. OS locks die with the process: no stale PIDs.
- `run_locked(cache_path, update) -> bool`: the **single lock-failure path**. Runs
  `update()` (reload → modify → save) under `cache_lock`; a lock failure (`OSError`,
  incl. `FileLockTimeout`) logs a warning and returns `False`. Every cache site calls it,
  so tests patch one target (`_store.cache_lock`). `update` does its own load and save
  through its module's names, so existing patch targets keep working.
- `_save_cache_file` stays lock-free; its `os.replace` is now attempted
  `_REPLACE_ATTEMPTS` (5) times, 50 ms apart, on every platform (readers never lock; an
  open reader on Windows makes `os.replace` fail briefly).

### 3. Sites under the lock

| Site | Change |
|---|---|
| `update_issue_labels_in_cache`, `set_issue_labels_in_cache` | body runs inside `run_locked` |
| `PullRequestCache.save()`, `BranchLookupCache.save()`, `invalidate_branch_entry` | reload-merge-save inside `run_locked` |
| `merge_into_cache_file` (`issues/_cache_io.py`) | the single locked merge for the issue cache |
| `_save_fetched_keeping_parents`, `refresh_issue_in_cache` | go through `merge_into_cache_file` (as today) with the load-time snapshot |
| `get_all_cached_issues` step 6 | replaces its whole-file `_save_cache_file` by `merge_into_cache_file` |
| label-definition cache (`caching/labels.py`) | unchanged, stays unlocked |

No lock is ever held across a network call: only the final reload-merge-save runs
under it.

### 4. Locked merge — `merge_into_cache_file`

```
merge_into_cache_file(path, issues, cached_at, *, loaded, link_only=None, metadata=None) -> bool
```

Under `run_locked`, reload the file, then per key:

- `issues[k]` is an entry (**fetched**) → this call's entry; if the disk entry differs
  from `loaded[k]` (a key absent from `loaded` but on disk counts as changed), the disk
  `labels` win. `issues[k] is None` (**removed**) → entry and `cached_at` stamp dropped.
- `link_only[k]` → the disk entry with only `LINK_FIELDS` from this call (set if present,
  else deleted); skipped if the key is gone from disk.
- any other key → disk, untouched.
- `cached_at` stamps given are written; others stay as on disk.
- `metadata` (step 6 only): `last_checked`, `last_full_refresh` keep the newer of disk
  and this call; `updates_covered_through`, `version` come from this call.

`LINK_FIELDS` moves from `cache_links.py` to `types.py` (both `_cache_io` and
`cache_links` already import `types`; `_cache_io` can't import `cache_links`).

### 5. Key sets in `get_all_cached_issues` (no signature changes elsewhere)

- `loaded = dict(cache_data["issues"])` right after `_load_cache_file` (conflict baseline).
- **fetched** = `set(issues)` on a full refresh (the cache was cleared, so every
  remaining key was fetched or put back by `_put_back_session_issues`), else the
  existing `reread_keys`.
- **link-only** = keys whose entry object changed across `update_cache_links`
  (`before_links = dict(issues)` just before it) minus fetched.
- **removed** = `issues_snapshot.keys() - issues.keys()`.
- Return value unchanged (this call's data). Lock failure → returns the data unsaved,
  never reaching the API-failure path.

## Files

### Created

- `src/mcp_workspace/utils/file_lock.py`
- `tests/utils/test_file_lock.py`
- `tests/github_operations/issues/test_cache_labels_lock.py` (label helpers under the
  lock, incl. the two-process test)
- `tests/github_operations/issues/test_cache_merge.py` (`merge_into_cache_file` rules)
- `tests/github_operations/issues/test_cache_locked_merge.py` (`get_all_cached_issues`
  step-6 merge, no network while locked)
- Only if an existing test file would exceed 750 lines: a sibling file for the new tests
  (e.g. `test_cache_refresh_issue_lock.py`)

### Modified

- `src/mcp_workspace/traffic_log.py`
- `tach.toml`
- `src/mcp_workspace/github_operations/caching/_store.py`
- `src/mcp_workspace/github_operations/caching/pull_requests.py`
- `src/mcp_workspace/github_operations/caching/branches.py`
- `src/mcp_workspace/github_operations/issues/types.py`
- `src/mcp_workspace/github_operations/issues/_cache_io.py`
- `src/mcp_workspace/github_operations/issues/cache_labels.py`
- `src/mcp_workspace/github_operations/issues/cache_links.py`
- `src/mcp_workspace/github_operations/issues/cache.py` (stays ≤ 750 lines)
- `docs/release-notes.md`
- Tests: `tests/github_operations/caching/test_store.py`,
  `caching/test_pull_requests_snapshot.py`, `caching/test_branches.py`,
  `issues/test_cache_io.py`, `issues/test_cache_update.py`,
  `issues/test_cache_refresh_issue.py`, `issues/test_cache_carry_over.py`,
  `issues/test_cache_rate_limit.py`, `issues/test_cache_additional.py`,
  `issues/test_cache_refresh.py`

## Steps (one commit each)

1. `file_lock` helper + tests (incl. Windows-only real-lock tests = the Windows probe).
2. `traffic_log` on the primitive + tach.
3. `_store`: `cache_lock`, `run_locked`, `os.replace` retries.
4. Label helpers under the lock + two-process test.
5. PR and branch caches under the lock.
6. Locked merge in `merge_into_cache_file` (conflict rule, link-only, metadata,
   `LINK_FIELDS` move) + `_save_fetched_keeping_parents` / `refresh_issue_in_cache`.
7. `get_all_cached_issues` step 6 through the locked merge + key sets + test retargets +
   "no network while locked" test + release notes.

## Conventions for every step

- TDD: write the step's tests first, then the code.
- Checks before commit: `run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`,
  `run_mypy_check`; plus `run_tach_check` / `run_lint_imports_check` where a step says so.
  Then `run_format_code`, then `git_commit` with explicit `paths`.
- Unit tests are capped at 5 s: use short lock timeouts (≤ 0.2 s) or patch
  `_store.CACHE_LOCK_TIMEOUT_SECONDS`; tests that spawn interpreters carry
  `@pytest.mark.time_limit(60, reason="...")`.
- Files stay ≤ 750 lines (`check_file_size`); new tests go to new files when an existing
  test file would exceed that.
- Docstrings and comments say what the code does and why, not which issue changed it.
