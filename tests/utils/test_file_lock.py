"""Tests for the ``file_lock`` helper and its OS lock primitive."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock, call

import pytest

from mcp_workspace.utils import file_lock as fl_module
from mcp_workspace.utils.file_lock import (
    FileLockTimeout,
    file_lock,
    try_lock_fd,
    unlock_fd,
)

# time.monotonic() can tick in ~16 ms steps on Windows, so a measured wait may
# come out up to one tick short of the requested timeout.
_CLOCK_SLACK = 0.02


def _fresh_thread_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give every ``file_lock`` call its own thread lock, so the OS lock decides."""
    monkeypatch.setattr(fl_module, "_thread_lock_for", lambda _path: threading.Lock())


class TestFileLock:
    """``file_lock`` context manager on real files."""

    def test_acquire_and_release(self, tmp_path: Path) -> None:
        path = tmp_path / "x.lock"
        with file_lock(path, 1) as handle:
            assert path.exists()
            assert handle.tell() == 0
        with file_lock(path, 0):
            pass
        assert path.exists()

    def test_creates_parent_folder(self, tmp_path: Path) -> None:
        path = tmp_path / "a" / "b" / "x.lock"
        with file_lock(path, 0):
            assert path.exists()

    def test_not_reentrant(self, tmp_path: Path) -> None:
        path = tmp_path / "x.lock"
        with file_lock(path, 0):
            with pytest.raises(FileLockTimeout):
                with file_lock(path, 0):
                    pass

    def test_other_thread_holds_lock(self, tmp_path: Path) -> None:
        path = tmp_path / "x.lock"
        held, release = threading.Event(), threading.Event()

        def hold() -> None:
            with file_lock(path, 1):
                held.set()
                release.wait(5)

        holder = threading.Thread(target=hold)
        holder.start()
        try:
            assert held.wait(5)
            with pytest.raises(FileLockTimeout):
                with file_lock(path, 0):
                    pass

            started = time.monotonic()
            with pytest.raises(FileLockTimeout) as exc_info:
                with file_lock(path, 0.1):
                    pass
            assert time.monotonic() - started >= 0.1 - _CLOCK_SLACK
            assert isinstance(exc_info.value, TimeoutError)
            assert isinstance(exc_info.value, OSError)
            assert str(path) in str(exc_info.value)
        finally:
            release.set()
            holder.join(5)
        with file_lock(path, 0):
            pass

    def test_waiter_does_not_truncate_holder_info(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = tmp_path / "x.lock"
        _fresh_thread_lock(monkeypatch)
        with file_lock(path, 1) as holder:
            holder.write(b"held by 123")
            holder.flush()
            with pytest.raises(FileLockTimeout):
                with file_lock(path, 0):
                    pass
            assert path.read_bytes() == b"held by 123"
        assert path.read_bytes() == b"held by 123"
        with file_lock(path, 0) as new_holder:
            assert new_holder.read() == b"held by 123"

    def test_open_failure_is_plain_oserror(self, tmp_path: Path) -> None:
        not_a_dir = tmp_path / "file.txt"
        not_a_dir.write_text("x", encoding="utf-8")
        bad_path = not_a_dir / "x.lock"

        with pytest.raises(OSError) as exc_info:
            with file_lock(bad_path, 0):
                pass

        assert not isinstance(exc_info.value, FileLockTimeout)
        assert not fl_module._thread_lock_for(  # pylint: disable=protected-access
            bad_path
        ).locked()
        with file_lock(tmp_path / "ok.lock", 0):
            pass

    def test_releases_on_exception_in_body(self, tmp_path: Path) -> None:
        path = tmp_path / "x.lock"
        with pytest.raises(RuntimeError):
            with file_lock(path, 0):
                raise RuntimeError("boom")
        with file_lock(path, 0):
            pass


_HOLDER = """
import sys
import time
from mcp_workspace.utils.file_lock import file_lock

with file_lock(sys.argv[1], 5):
    print("locked", flush=True)
    time.sleep(60)
"""


@pytest.mark.time_limit(60, reason="spawns a Python interpreter")
def test_lock_dies_with_killed_holder(tmp_path: Path) -> None:
    """A killed holder process leaves no stale lock behind."""
    path = tmp_path / "x.lock"
    child = subprocess.Popen(  # pylint: disable=consider-using-with
        [sys.executable, "-c", _HOLDER, str(path)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "locked"
        with pytest.raises(FileLockTimeout):
            with file_lock(path, 0):
                pass
    finally:
        child.kill()
        child.wait(30)
        if child.stdout is not None:
            child.stdout.close()
    with file_lock(path, 1):
        pass


class TestPrimitiveMsvcrt:
    """``try_lock_fd`` / ``unlock_fd`` on the Windows branch, mocked."""

    @pytest.fixture
    def manager(self, monkeypatch: pytest.MonkeyPatch) -> Mock:
        manager = Mock()
        monkeypatch.setattr(sys, "platform", "win32")
        monkeypatch.setattr(fl_module, "msvcrt", manager.msvcrt, raising=False)
        monkeypatch.setattr(os, "lseek", manager.lseek)
        return manager

    def test_lock_seeks_to_high_offset_then_locks_one_byte(self, manager: Mock) -> None:
        assert try_lock_fd(7, 3, 0) is True
        assert manager.mock_calls == [
            call.lseek(7, fl_module._LOCK_OFFSET, os.SEEK_SET),
            call.msvcrt.locking(7, manager.msvcrt.LK_NBLCK, 1),
        ]

    def test_lock_gives_up_after_tries(self, manager: Mock) -> None:
        manager.msvcrt.locking.side_effect = OSError("locked")
        assert try_lock_fd(7, 3, 0) is False
        assert manager.msvcrt.locking.call_count == 3

    def test_unlock_seeks_then_unlocks(self, manager: Mock) -> None:
        unlock_fd(7)
        assert manager.mock_calls == [
            call.lseek(7, fl_module._LOCK_OFFSET, os.SEEK_SET),
            call.msvcrt.locking(7, manager.msvcrt.LK_UNLCK, 1),
        ]

    def test_offset_stays_below_2_gib(self) -> None:
        assert 0 < fl_module._LOCK_OFFSET < 2**31


class TestPrimitiveFcntl:
    """``try_lock_fd`` / ``unlock_fd`` on the POSIX branch, mocked."""

    @pytest.fixture
    def fcntl(self, monkeypatch: pytest.MonkeyPatch) -> Mock:
        fake = Mock(LOCK_EX=2, LOCK_NB=4, LOCK_UN=8)
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(fl_module, "fcntl", fake, raising=False)
        return fake

    def test_lock_and_unlock(self, fcntl: Mock) -> None:
        assert try_lock_fd(7, 1, 0) is True
        unlock_fd(7)
        assert fcntl.flock.call_args_list == [call(7, 2 | 4), call(7, 8)]

    def test_lock_gives_up_after_tries(self, fcntl: Mock) -> None:
        fcntl.flock.side_effect = BlockingIOError("locked")
        assert try_lock_fd(7, 3, 0) is False
        assert fcntl.flock.call_count == 3


@pytest.mark.skipif(sys.platform != "win32", reason="real msvcrt locks")
class TestWindowsRealLock:
    """Behaviour of the real Windows byte-range lock."""

    def test_appending_handle_is_not_blocked(self, tmp_path: Path) -> None:
        path = tmp_path / "x.lock"
        with file_lock(path, 1):
            flags = os.O_WRONLY | os.O_APPEND | getattr(os, "O_BINARY", 0)
            fd = os.open(path, flags)
            try:
                assert os.write(fd, b"tail") == 4
            finally:
                os.close(fd)
        assert path.read_bytes() == b"tail"

    def test_unflushed_write_lands_at_start(self, tmp_path: Path) -> None:
        path = tmp_path / "x.lock"
        with file_lock(path, 1) as handle:
            handle.write(b"info")
        assert path.stat().st_size == 4
        assert path.read_bytes() == b"info"
