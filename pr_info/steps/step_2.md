# Step 2 — `traffic_log` on the shared primitive, tach

See `pr_info/steps/summary.md`, § 1 (primitive, tach).

## Goal

`traffic_log` stops carrying its own `msvcrt` / `fcntl` code and uses `try_lock_fd` /
`unlock_fd` from step 1. Behaviour is otherwise unchanged; it keeps its `O_APPEND` fd,
`_thread_lock` and the 50 × 2 ms try budget.

## WHERE

- `src/mcp_workspace/traffic_log.py`
- `tach.toml` (module `mcp_workspace.traffic_log`)

## WHAT

- Delete `_try_lock(fd)`, `_unlock(fd)` and the platform imports from `traffic_log.py`.
- Add `from mcp_workspace.utils.file_lock import try_lock_fd, unlock_fd`.
- `_append` unchanged otherwise:

```python
with _thread_lock:
    fd = os.open(path, flags)
    try:
        if not try_lock_fd(fd, _LOCK_TRIES, _LOCK_WAIT_SECONDS):
            return
        try:
            os.write(fd, data)
        finally:
            unlock_fd(fd)
    finally:
        os.close(fd)
```

## HOW

- `tach.toml`: `mcp_workspace.traffic_log` → `depends_on = [{ path = "mcp_workspace.config" }, { path = "mcp_workspace.utils" }]`.
  `.importlinter` already layers `traffic_log` above `utils`; no change there.
- Module docstring: "Stdlib only (plus `mcp_workspace.config` and the stdlib-only
  `mcp_workspace.utils.file_lock`)". `_append` docstring: the cross-process exclusion
  uses the shared high-offset-byte primitive. Note in the module docstring that an old
  install (lock on byte 0) and a new one don't exclude each other; accepted because the
  log is opt-in.
- The lock byte moves from offset 0 to the high offset; with `O_APPEND` the write
  position is unaffected.

## ALGORITHM

None beyond the replacement above.

## DATA

No change.

## Tests first

- `tests/github_operations/test_traffic_log.py` must pass **unchanged** (it includes the
  8-process no-lost-lines test). No new tests needed; the primitive is covered in step 1.
- Confirm `tests/test_startup_performance.py` (stdlib-only import of `main`) still passes.

## Checks

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`,
`run_tach_check`, `run_lint_imports_check`; `run_format_code`; commit with
`paths=["src/mcp_workspace/traffic_log.py", "tach.toml"]`.

Commit message: `refactor(traffic_log): use the shared file lock primitive`

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_2.md`. Implement step 2 only:
> replace `traffic_log._try_lock` / `_unlock` with `try_lock_fd` / `unlock_fd` from
> `mcp_workspace.utils.file_lock`, keeping the `O_APPEND` fd, `_thread_lock` and the
> 50 × 2 ms budget; update the docstrings; add `mcp_workspace.utils` to
> `traffic_log`'s `depends_on` in `tach.toml`. `tests/github_operations/test_traffic_log.py`
> must pass unchanged. Run pylint, pytest (`-n auto`), mypy, tach and lint-imports,
> format, and make one commit.
