# Step 4 — Label helpers under the cache lock, two-process test

See `pr_info/steps/summary.md`, § 2 and § 3.

## Goal

`update_issue_labels_in_cache` and `set_issue_labels_in_cache` run their load → modify →
save under `cache_lock` via `run_locked`. Two processes setting labels on one cache file
lose no update. Both helpers still never raise.

## WHERE

- `src/mcp_workspace/github_operations/issues/cache_labels.py`
- `tests/github_operations/issues/test_cache_update.py` (fake-path adjustments only; the
  file is at 665 lines, so new tests go to the new file)
- Create `tests/github_operations/issues/test_cache_labels_lock.py`

## WHAT

Signatures unchanged:

```python
def update_issue_labels_in_cache(repo_identifier, issue_number, old_label, new_label) -> None
def set_issue_labels_in_cache(repo_identifier, issue_number, labels) -> None
```

Each helper moves its current body (load → find → modify → save → log) into a nested
`def _update() -> bool:` and calls `run_locked(cache_file_path, _update)` inside the
existing `try` / broad `except`.

## HOW

- Import `run_locked` from `..caching._store`. Keep `_load_cache_file` /
  `_save_cache_file` imported from `._cache_io` and called by those names inside
  `_update`, so the tests' existing `cache_labels._load_cache_file` /
  `cache_labels._save_cache_file` patches keep working.
- `_update` returns `False` for "issue not cached" (with the existing warning / debug log)
  and the result of `_save_cache_file` otherwise (with the existing debug / warning logs).
- `_get_cache_file_path` is still called outside `_update` (the lock needs the path).
- Lock failure: `run_locked` already warns and returns `False`; the helpers ignore the
  return value. Other exceptions still land in the existing broad `except` (warning).
- Module docstring: both write under the cache lock and never raise.

## ALGORITHM

```
path = _get_cache_file_path(repo)
def _update():
    data = _load_cache_file(path); issue = data["issues"].get(key)
    if issue is None: log miss; return False
    issue["labels"] = new labels; ok = _save_cache_file(path, data); log; return ok
run_locked(path, _update)
```

## DATA

No change (`None` returns).

## Tests first

`tests/github_operations/issues/test_cache_update.py`:

1. Change the tests pointing the cache path at `Path("/fake/cache.json")` /
   `Path("/nonexistent/cache.json")` (around lines 110, 132, 402, 642) to
   `tmp_path / "cache.json"`. Otherwise the lock creates `C:\fake` on Windows, or fails on
   Linux and changes the logged warning.

`tests/github_operations/issues/test_cache_labels_lock.py` (new):

2. Both helpers save while the lock is held: patch
   `mcp_workspace.github_operations.caching._store.cache_lock` with a recording context
   manager (sets a flag on enter, clears it on exit) and assert that the patched
   `cache_labels._save_cache_file` saw the flag set.
3. Lock failure: patch `_store.cache_lock` with `side_effect=FileLockTimeout("held")`,
   then with `side_effect=OSError("denied")`. Expect no exception, the file unchanged, and
   a warning containing "save skipped", for both helpers.
4. Two processes, `@pytest.mark.time_limit(60, reason="spawns 2 Python interpreters")`:
   - Seed 100 issues (`"1"`…`"100"`, labels `[]`) with `_save_cache_file` at the path
     the children will use: `tmp_path / ".mcp_coder" / "coordinator_cache" /
     f"{repo.cache_safe_name}.issues.json"`. The autouse `cache_dir` fixture redirects
     only this process, and `get_user_app_data_dir` returns `Path.home() / ".mcp_coder"`.
   - Start two children with `subprocess.Popen([sys.executable, "-c", _WRITER,
     str(start)], env={**os.environ, "HOME": str(tmp_path), "USERPROFILE":
     str(tmp_path)})`, starts 1 and 51. `_WRITER` calls
     `set_issue_labels_in_cache(RepoIdentifier.from_full_name("o/r"), n, [f"label-{n}"])`
     for `n` in `range(start, start + 50)`.
   - Both exit 0, and every issue `n` in the file has labels `[f"label-{n}"]`.

## Checks

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`,
`check_file_size(max_lines=750)`; `run_format_code`; commit with the three files as
`paths`.

Commit message: `feat(issues): set cached labels under the cache lock`

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_4.md`. Implement step 4 only.
> Tests first: the fake-path adjustments in `test_cache_update.py`, and the new
> `test_cache_labels_lock.py` (lock-held, lock-failure and two-process tests). Then move
> the bodies of `update_issue_labels_in_cache` / `set_issue_labels_in_cache` into a nested
> `_update` run through `run_locked`. The helpers must never raise. Run pylint, pytest
> (`-n auto`) and mypy, format, and make one commit.
