# Step 5 — PR and branch caches under the cache lock

See `pr_info/steps/summary.md`, § 3.

## Goal

`PullRequestCache.save()`, `BranchLookupCache.save()` and `invalidate_branch_entry` run
their reload → merge → save under `cache_lock` via `run_locked`. A lock failure skips
the save with a warning; nothing raises.

## WHERE

- `src/mcp_workspace/github_operations/caching/pull_requests.py`
- `src/mcp_workspace/github_operations/caching/branches.py`
- `tests/github_operations/caching/test_pull_requests_snapshot.py`
- `tests/github_operations/caching/test_branches.py`

## WHAT

Public signatures unchanged. Internals:

```python
# branches.py
def _write_entries(repo_identifier, entries) -> bool   # returns _save_cache_file's result

# BranchLookupCache.save
path = cache_file_path(self.repo_identifier, _SUFFIX)
run_locked(path, self._merge_and_write)       # or a nested def; returns bool

# invalidate_branch_entry: _forget in memory first (no lock needed), then
run_locked(path, lambda: entries.pop(key, None) is not None and _write_entries(...))
# (load inside the callable; see ALGORITHM)

# PullRequestCache.save: early returns (rate limited / nothing fetched) stay outside;
run_locked(self._path, self._merge_and_save)  # nested def returning bool
```

## HOW

- Import `run_locked` from `._store`.
- `PullRequestCache.save`: `now`, the disk load, `_merged_snapshot`, results pruning and
  `_save_cache_file` move into the callable; `snapshot is None` → return `False`.
- `BranchLookupCache.save`: `_load_entries` → drop expired → `update(self._fetched)` →
  `_write_entries` inside the callable.
- `invalidate_branch_entry`: the in-memory `_forget` loop stays before the lock; the
  load → pop → write runs in the callable; the existing broad `except` stays.
- No network call happens in any of these callables (they only touch the file).
- Update the `save()` docstrings: "Under the cache lock, merge …; a lock failure skips the
  save with a warning."

## ALGORITHM

```
def _update():
    entries = _load_entries(repo)
    if entries.pop(key, None) is None: return False
    return _write_entries(repo, entries)
run_locked(cache_file_path(repo, _SUFFIX), _update)
```

## DATA

`_write_entries` now returns `bool`; public methods still return `None`.

## Tests first

`test_branches.py`:

1. `save()` and `invalidate_branch_entry` write while the lock is held (patch
   `mcp_workspace.github_operations.caching._store.cache_lock` with a recording context
   manager; assert the patched `branches._save_cache_file` saw it held).
2. Lock failure (`side_effect=FileLockTimeout("held")`): `save()` and
   `invalidate_branch_entry` don't raise, the file is unchanged, a warning containing
   "save skipped" is logged; the in-memory entry is still forgotten by
   `invalidate_branch_entry`.

`test_pull_requests_snapshot.py`:

3. `save()` writes while the lock is held (same recording patch, on
   `pull_requests._save_cache_file`).
4. Lock failure: `save()` doesn't raise, file unchanged, warning logged.

If `test_pull_requests_snapshot.py` would exceed 750 lines, put the new PR tests into
`test_pull_requests_results.py` instead.

## Checks

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`;
`run_format_code`; commit with the four files as `paths`.

Commit message: `feat(caching): save PR and branch caches under the cache lock`

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_5.md`. Implement step 5 only:
> tests first (lock-held and lock-failure tests for `PullRequestCache.save`,
> `BranchLookupCache.save` and `invalidate_branch_entry`), then wrap each reload → merge →
> save in `run_locked`. Leave `caching/labels.py` unlocked. Run pylint, pytest
> (`-n auto`) and mypy, format, and make one commit.
