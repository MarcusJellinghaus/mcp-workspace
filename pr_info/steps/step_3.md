# Step 3 — `cache_lock`, `run_locked` and `os.replace` retries in `_store`

See `pr_info/steps/summary.md`, § 2.

## Goal

The cache store gets its sidecar lock and the one shared lock-failure path. No cache
site uses them yet (steps 4–7).

## WHERE

- `src/mcp_workspace/github_operations/caching/_store.py`
- `tests/github_operations/caching/test_store.py`
- `tests/github_operations/issues/test_cache_io.py` (`TestSaveCacheFileAtomicity` only)

## WHAT

```python
# Lock wait for one cache reload-merge-save; read at call time so tests can shorten it.
CACHE_LOCK_TIMEOUT_SECONDS: float = 5.0
_REPLACE_ATTEMPTS: int = 5
_REPLACE_RETRY_DELAY_SECONDS: float = 0.05

def cache_lock(cache_path: Path) -> contextlib.AbstractContextManager[BinaryIO]:
    """Lock ``<cache file>.lock``; raises FileLockTimeout or OSError."""

def run_locked(cache_path: Path, update: Callable[[], bool]) -> bool:
    """Run ``update`` (reload → modify → save) under ``cache_lock``.

    Returns update's result, or False with a warning when the lock can't be taken.
    """
```

## HOW

- Import `from mcp_workspace.utils.file_lock import file_lock` (tach: `github_operations`
  already depends on `mcp_workspace.utils`).
- `cache_lock` returns `file_lock(cache_path.with_name(cache_path.name + ".lock"),
  CACHE_LOCK_TIMEOUT_SECONDS)`. Docstring: sidecar because locking the data file
  conflicts with `os.replace` on Windows; OS locks die with the process; the lock file is
  never deleted; not re-entrant — never nest two cache locks.
- `run_locked` catches `OSError` (covers `FileLockTimeout`, a `TimeoutError`) around
  `with cache_lock(cache_path): return update()` and logs
  `logger.warning(f"Cache lock for {cache_path} unavailable ({e!r}); save skipped")`.
  `update` callables only call `load_json` / `_load_cache_file` / `_save_cache_file`,
  which never raise `OSError`; any other exception propagates to the caller.
- `run_locked` must look up `cache_lock` through the module global (plain call), so a
  test patching `mcp_workspace.github_operations.caching._store.cache_lock` reaches every
  site.
- `_save_cache_file`: replace the single retry with a loop of `_REPLACE_ATTEMPTS`
  attempts; sleep `_REPLACE_RETRY_DELAY_SECONDS` between attempts (not after the last);
  the last failure falls through to the existing `except OSError` (warning, `False`, temp
  file removed). Update its docstring ("retried a few short times, on every platform;
  callers hold the cache lock").

## ALGORITHM

```
for attempt in range(_REPLACE_ATTEMPTS):
    try: os.replace(temp, target); return True
    except OSError:
        if attempt == _REPLACE_ATTEMPTS - 1: raise
        time.sleep(_REPLACE_RETRY_DELAY_SECONDS)
```

## DATA

- `run_locked` → `bool` (update's result, or `False` on lock failure).

## Tests first

`tests/github_operations/caching/test_store.py`, new `TestCacheLock`:

1. Sidecar path: inside `cache_lock(tmp_path / "x.issues.json")`,
   `tmp_path / "x.issues.json.lock"` exists; it still exists after release.
2. Acquire/release: after the `with`, a second `cache_lock` succeeds.
3. Timeout: monkeypatch `_store.CACHE_LOCK_TIMEOUT_SECONDS` to `0.05`; while another
   thread holds `cache_lock(path)`, `cache_lock(path)` raises `FileLockTimeout`.
4. `run_locked` returns update's result and calls it while the lock is held (inside
   `update`, `file_lock(<path>.lock, 0)` from another thread fails).
5. `run_locked` lock failure: patch `_store.cache_lock` with
   `side_effect=FileLockTimeout("held")` → returns `False`, `update` not called, a
   warning containing "save skipped" is logged; same with `side_effect=OSError("denied")`.

`tests/github_operations/issues/test_cache_io.py::TestSaveCacheFileAtomicity`:

- `test_replace_fails_once_then_succeeds`: still `True`, `mock_sleep.call_count == 1`.
- `test_replace_fails_twice_returns_false` → rename to
  `test_replace_fails_every_attempt_returns_false`: `mock_rep.call_count ==
  _REPLACE_ATTEMPTS`, `mock_sleep.call_count == _REPLACE_ATTEMPTS - 1` (import the
  constant from `_store`).

## Checks

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`,
`run_tach_check`; `run_format_code`; commit with the three files above as `paths`.

Commit message: `feat(caching): add cache_lock, run_locked and os.replace retries`

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_3.md`. Implement step 3 only:
> tests first (`test_store.py` `TestCacheLock`, updated `TestSaveCacheFileAtomicity`),
> then `CACHE_LOCK_TIMEOUT_SECONDS`, `cache_lock`, `run_locked` and the multi-attempt
> `os.replace` in `caching/_store.py`. Don't change any cache site yet. Run pylint,
> pytest (`-n auto`), mypy and tach, format, and make one commit.
