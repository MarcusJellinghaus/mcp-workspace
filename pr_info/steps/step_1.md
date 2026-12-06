# Step 1 — `file_lock` helper (primitive + context manager)

See `pr_info/steps/summary.md`, section "Architectural / design changes" § 1.

## Goal

A public, stdlib-only lock helper in `mcp_workspace/utils/file_lock.py`. Nothing uses it
yet; step 2 moves `traffic_log` onto it, steps 3–7 the caches.

## WHERE

- Create `src/mcp_workspace/utils/file_lock.py`
- Create `tests/utils/test_file_lock.py`
- `src/mcp_workspace/utils/__init__.py` stays import-free (do not touch).

## WHAT

```python
class FileLockTimeout(TimeoutError):
    """The lock was still held when the timeout ran out."""

def try_lock_fd(fd: int, tries: int, wait_seconds: float) -> bool: ...
def unlock_fd(fd: int) -> None: ...

@contextlib.contextmanager
def file_lock(path: str | os.PathLike[str], timeout: float) -> Iterator[BinaryIO]: ...

__all__ = ["FileLockTimeout", "file_lock", "try_lock_fd", "unlock_fd"]
```

Module constants: `_LOCK_OFFSET` (one byte just below 2**31, e.g. `0x7FFFFFF0`; stay
below 2**31), `_WAIT_SECONDS = 0.01` (retry interval of `file_lock`).
Private: `_registry: dict[str, threading.Lock]`, `_registry_guard = threading.Lock()`,
`_thread_lock_for(path) -> threading.Lock`.

## HOW

- Platform imports as in today's `traffic_log.py`: `if sys.platform == "win32": import
  msvcrt` else `import fcntl` (with the same `# pylint: disable=import-error`). The
  primitive branches **at call time** on `sys.platform == "win32"`, so tests can
  monkeypatch `sys.platform` and inject a fake `msvcrt` / `fcntl` module attribute
  (`raising=False`).
- Windows: `os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)` then
  `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)`; unlock: same seek, `msvcrt.LK_UNLCK`.
  POSIX: `fcntl.flock(fd, LOCK_EX | LOCK_NB)` / `fcntl.flock(fd, LOCK_UN)` (`flock`, not
  `lockf`: `lockf` locks are per process and dropped when any descriptor closes).
- The handle stays non-inheritable (Python default, nothing to do).
- Module docstring: what the two layers are for, the high-offset byte (holder info at the
  start; an appending handle is not blocked), no truncation, flush before unlock (the
  primitive moves the descriptor to the high offset; unflushed data would land there),
  never delete the lock file, not re-entrant, `FileLockTimeout` is an `OSError`.

## ALGORITHM

```
try_lock_fd: repeat tries times: attempt lock → True; on OSError sleep(wait); → False
file_lock:   deadline = now + timeout; tl = _thread_lock_for(path)
             acquired = tl.acquire(timeout=timeout) if timeout > 0 else tl.acquire(blocking=False)
             if not acquired: raise FileLockTimeout(path)
             try: mkdir parent; fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)); f = os.fdopen(fd, "r+b")
                  tries = 1 + int(max(0, deadline - now) / _WAIT_SECONDS)
                  if not try_lock_fd(f.fileno(), tries, _WAIT_SECONDS): f.close(); raise FileLockTimeout(path)
                  f.seek(0); try: yield f  finally: f.flush(); unlock_fd(f.fileno()); f.close()
             finally: tl.release()
```

Make sure the handle is closed on every failure path (open succeeded, lock failed) and
the thread lock is released on every path (including `os.open` raising `OSError`, which
propagates unchanged). `_thread_lock_for` keys on `os.path.normcase(os.path.abspath(path))`
and uses `dict.setdefault` under `_registry_guard`.

## DATA

- `try_lock_fd` → `True` when held, `False` after `tries` failed attempts.
- `file_lock` yields the open `r+b` file object positioned at 0.
- `FileLockTimeout` message names the path.

## Tests first — `tests/utils/test_file_lock.py`

Use short timeouts (≤ 0.2 s) so every unit test stays under the 5 s limit.

1. Acquire/release: inside `file_lock(p, 1)` the file exists and `f.tell() == 0`; after
   exit `file_lock(p, 0)` succeeds again; the file still exists (never deleted).
2. Parent folder is created (`tmp_path / "a" / "b" / "x.lock"`).
3. Same thread, nested `file_lock(p, 0)` → `FileLockTimeout` at once (not re-entrant).
4. Another thread holds the lock (use `threading.Event`s): `file_lock(p, 0)` raises at
   once; `file_lock(p, 0.1)` raises after ≥ 0.1 s; `isinstance(exc, TimeoutError)`.
5. Holder info survives: holder writes `b"held by 123"`, flushes; a waiter's
   `file_lock(p, 0)` fails; afterwards the content is still `b"held by 123"`; a new holder
   reads it at position 0 (no truncation).
6. Open failure: parent path is a regular file → `pytest.raises(OSError)` and the
   exception is **not** a `FileLockTimeout`; a following `file_lock` on a valid path in
   the same registry still works (thread lock released).
7. Killed holder: a child (`subprocess.Popen([sys.executable, "-c", ...])`) takes
   `file_lock(path, 5)`, prints `locked`, sleeps; parent waits for the line,
   `file_lock(path, 0)` raises; `child.kill(); child.wait()`; then `file_lock(path, 1)`
   succeeds. Mark `@pytest.mark.time_limit(60, reason="spawns a Python interpreter")`.
8. `msvcrt` branch, mocked: monkeypatch `sys.platform` to `"win32"`, set a `Mock` as the
   module's `msvcrt` (`raising=False`) and patch `os.lseek`; assert
   `lseek(fd, _LOCK_OFFSET, SEEK_SET)` and `locking(fd, LK_NBLCK, 1)`; with `locking`
   raising `OSError`, `try_lock_fd(fd, 3, 0)` returns `False` after 3 calls; `unlock_fd`
   calls `locking(fd, LK_UNLCK, 1)` after the seek.
9. `fcntl` branch, mocked likewise (platform `"linux"`, fake `fcntl`): `flock` called with
   `LOCK_EX | LOCK_NB`, then `LOCK_UN`.
10. Windows-only real-lock tests (`@pytest.mark.skipif(sys.platform != "win32", ...)`) —
    these are the recorded Windows probe:
    - while a holder has the lock, a second handle opened
      `os.O_WRONLY | os.O_APPEND` can append bytes (high-offset byte doesn't block it);
    - a holder that writes `b"info"` without calling `flush()` leaves a file of
      exactly 4 bytes after release (flush before unlock; no 2 GB file).

If a test in item 10 fails on Windows, write one line to `pr_info/.blocked.txt` naming
the failing test and stop.

## Checks

`run_pylint_check`, `run_pytest_check(extra_args=["-n", "auto"])`, `run_mypy_check`,
`run_tach_check`, `run_lint_imports_check`; `run_format_code`; commit with
`paths=["src/mcp_workspace/utils/file_lock.py", "tests/utils/test_file_lock.py"]`.

Commit message: `feat(utils): add cross-process file_lock helper`

## LLM prompt

> Read `pr_info/steps/summary.md` and `pr_info/steps/step_1.md`. Implement step 1 only:
> write `tests/utils/test_file_lock.py` first, then `src/mcp_workspace/utils/file_lock.py`
> as specified (stdlib only, two layers, per-path `threading.Lock` registry,
> `FileLockTimeout(TimeoutError)`, open failure stays plain `OSError`). Do not touch
> `traffic_log.py` or any cache module yet. Use the MCP tools, run pylint, pytest
> (`-n auto`), mypy, tach and lint-imports until all pass, format, and make one commit.
