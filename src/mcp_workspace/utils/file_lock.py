"""Cross-process file lock (stdlib only).

Two layers:

- **Primitive** ``try_lock_fd`` / ``unlock_fd``: a non-blocking OS lock on an open
  descriptor (``msvcrt.locking`` on Windows, ``fcntl.flock`` elsewhere), retried a
  given number of times. For callers that manage their own descriptor and thread
  lock.
- **``file_lock(path, timeout)``**: a per-path ``threading.Lock`` (OS locks don't
  exclude threads of one process reliably), then the OS lock on ``path`` itself.
  Yields the lock file opened ``r+b`` at position 0.

Rules the helper relies on:

- The OS lock covers one byte at a high offset (``_LOCK_OFFSET``), not the start of
  the file. A holder can write its info at the start, readers can read it, and a
  second handle appending to the file is not blocked.
- The lock file is opened without truncation, so a waiter that fails to get the
  lock leaves the holder's info intact.
- ``file_lock`` flushes before it unlocks: the primitive moves the descriptor to the
  high offset, and unflushed data written afterwards would land there.
- The lock file is never deleted: deleting it would let a waiter lock a new file
  while the old holder still holds the old one.
- Not re-entrant: a nested ``file_lock`` on the same path in the same thread times
  out. The thread lock is a ``Lock``, not an ``RLock``, so another thread may
  release it.
- A lock still held when ``timeout`` runs out raises ``FileLockTimeout``. It is a
  ``TimeoutError`` and so an ``OSError``; failing to open the lock file raises a
  plain ``OSError``. Callers treating both alike catch ``OSError`` once.
- OS locks die with their process, so a killed holder leaves no stale lock.
"""

import contextlib
import os
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

if sys.platform == "win32":
    import msvcrt  # pylint: disable=import-error
else:
    import fcntl  # pylint: disable=import-error

__all__ = ["FileLockTimeout", "file_lock", "try_lock_fd", "unlock_fd"]

# One byte just below 2**31: msvcrt.locking takes a C long offset.
_LOCK_OFFSET = 0x7FFFFFF0
_WAIT_SECONDS = 0.01

_registry: dict[str, threading.Lock] = {}
_registry_guard = threading.Lock()


class FileLockTimeout(TimeoutError):
    """The lock was still held when the timeout ran out."""


def try_lock_fd(fd: int, tries: int, wait_seconds: float) -> bool:
    """Take the non-blocking OS lock on ``fd``, retrying ``tries`` times.

    On Windows this moves the descriptor's position to the lock offset.

    Args:
        fd: Open file descriptor.
        tries: Number of attempts.
        wait_seconds: Sleep between attempts.

    Returns:
        True when the lock is held, False after ``tries`` failed attempts.
    """
    for attempt in range(tries):
        try:
            if sys.platform == "win32":
                os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if attempt + 1 < tries:
                time.sleep(wait_seconds)
    return False


def unlock_fd(fd: int) -> None:
    """Release the OS lock taken by ``try_lock_fd``.

    On Windows this moves the descriptor's position to the lock offset.

    Args:
        fd: The descriptor the lock was taken on.
    """
    if sys.platform == "win32":
        os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


def _thread_lock_for(path: str | os.PathLike[str]) -> threading.Lock:
    """Return the process-wide thread lock for ``path`` (one per normalised path)."""
    key = os.path.normcase(os.path.abspath(path))
    with _registry_guard:
        return _registry.setdefault(key, threading.Lock())


def _open_lock_file(path: str | os.PathLike[str]) -> BinaryIO:
    """Open ``path`` read-write, creating it and its parent folder, without truncating.

    Returns:
        The file opened ``r+b``.
    """
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0))
    try:
        return os.fdopen(fd, "r+b")
    except BaseException:
        os.close(fd)
        raise


@contextlib.contextmanager
def file_lock(path: str | os.PathLike[str], timeout: float) -> Iterator[BinaryIO]:
    """Hold the thread lock and the OS lock on ``path`` for the ``with`` block.

    Failing to create or open the lock file raises the plain ``OSError`` unchanged.

    Args:
        path: Lock file; created with its parent folder if missing, never deleted.
        timeout: Seconds to wait for the lock; ``0`` makes one non-blocking attempt.

    Yields:
        The lock file opened ``r+b``, positioned at 0.

    Raises:
        FileLockTimeout: The lock was still held when ``timeout`` ran out.
    """
    deadline = time.monotonic() + timeout
    thread_lock = _thread_lock_for(path)
    if timeout > 0:
        acquired = thread_lock.acquire(timeout=timeout)
    else:
        acquired = thread_lock.acquire(blocking=False)
    if not acquired:
        raise FileLockTimeout(f"Lock still held after {timeout} s: {path}")
    try:
        with _open_lock_file(path) as handle:
            tries = 1 + int(max(0.0, deadline - time.monotonic()) / _WAIT_SECONDS)
            if not try_lock_fd(handle.fileno(), tries, _WAIT_SECONDS):
                raise FileLockTimeout(f"Lock still held after {timeout} s: {path}")
            handle.seek(0)
            try:
                yield handle
            finally:
                handle.flush()
                unlock_fd(handle.fileno())
    finally:
        thread_lock.release()
