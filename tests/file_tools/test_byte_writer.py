"""Tests for the byte writer used to copy files as git checkout writes them."""

import os
import stat
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest

from mcp_workspace.file_tools import byte_writer
from mcp_workspace.file_tools.byte_writer import (
    set_executable,
    supports_exec_bit,
    write_bytes_atomically,
)

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")


@pytest.fixture
def umask_022() -> Iterator[None]:
    """Set the process umask to 022 for the test and restore it after."""
    previous = os.umask(0o022)
    try:
        yield
    finally:
        os.umask(previous)


@pytest.mark.parametrize(
    "data",
    [
        b"a\r\nb\r\n",
        b"a\rb\r",
        b"no trailing newline",
        b"nul\x00bytes\x00\xff",
        b"",
    ],
    ids=["crlf", "lone-cr", "no-trailing-newline", "nul-bytes", "empty"],
)
def test_writes_bytes_exactly(tmp_path: Path, data: bytes) -> None:
    target = tmp_path / "file.bin"

    write_bytes_atomically(target, data, executable=False)

    assert target.read_bytes() == data


def test_creates_missing_parent_directories(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "c.txt"

    write_bytes_atomically(target, b"x", executable=False)

    assert target.read_bytes() == b"x"


def test_replaces_existing_file(tmp_path: Path) -> None:
    target = tmp_path / "file.txt"
    target.write_bytes(b"old content that is longer")

    write_bytes_atomically(target, b"new", executable=False)

    assert target.read_bytes() == b"new"
    assert [p.name for p in tmp_path.iterdir()] == ["file.txt"]


def test_no_temp_file_left_after_failure(tmp_path: Path) -> None:
    target = tmp_path / "file.txt"

    with patch.object(os, "replace", side_effect=OSError("boom")):
        with pytest.raises(OSError, match="boom"):
            write_bytes_atomically(target, b"data", executable=False)

    assert list(tmp_path.iterdir()) == []


def test_supports_exec_bit_matches_platform() -> None:
    assert supports_exec_bit() is (os.name != "nt")


@posix_only
@pytest.mark.usefixtures("umask_022")
@pytest.mark.parametrize(("executable", "expected"), [(True, 0o755), (False, 0o644)])
def test_new_file_mode_applies_umask(
    tmp_path: Path, executable: bool, expected: int
) -> None:
    target = tmp_path / "file.sh"

    write_bytes_atomically(target, b"#!/bin/sh\n", executable=executable)

    assert stat.S_IMODE(target.stat().st_mode) == expected


@posix_only
def test_set_executable_derives_x_bits_from_r_bits(tmp_path: Path) -> None:
    target = tmp_path / "file.sh"
    target.write_bytes(b"x")
    os.chmod(target, 0o640)

    assert set_executable(target, True) is True
    assert stat.S_IMODE(target.stat().st_mode) == 0o750

    assert set_executable(target, False) is True
    assert stat.S_IMODE(target.stat().st_mode) == 0o640


@posix_only
def test_set_executable_unchanged_returns_false(tmp_path: Path) -> None:
    target = tmp_path / "file.sh"
    target.write_bytes(b"x")
    os.chmod(target, 0o640)

    assert set_executable(target, False) is False
    assert stat.S_IMODE(target.stat().st_mode) == 0o640

    assert set_executable(target, True) is True
    assert set_executable(target, True) is False
    assert stat.S_IMODE(target.stat().st_mode) == 0o750


def test_set_executable_is_noop_without_exec_bit_support(tmp_path: Path) -> None:
    target = tmp_path / "file.sh"
    target.write_bytes(b"x")
    mode_before = target.stat().st_mode

    with (
        patch.object(byte_writer, "supports_exec_bit", return_value=False),
        patch.object(os, "chmod") as chmod,
    ):
        assert set_executable(target, True) is False
        assert set_executable(target, False) is False

    chmod.assert_not_called()
    assert target.stat().st_mode == mode_before


@posix_only
@pytest.mark.usefixtures("umask_022")
@pytest.mark.parametrize("mode", [0o600, 0o664, 0o755])
def test_mode_is_set_before_the_swap(tmp_path: Path, mode: int) -> None:
    target = tmp_path / "file.txt"
    target.write_bytes(b"old")
    real_replace = os.replace
    modes: list[int] = []

    def spy(source: Path, destination: Path) -> None:
        modes.append(stat.S_IMODE(os.stat(source).st_mode))
        real_replace(source, destination)

    with patch.object(os, "replace", side_effect=spy):
        write_bytes_atomically(target, b"new", executable=False, mode=mode)

    assert modes == [mode]
    assert stat.S_IMODE(target.stat().st_mode) == mode


def test_failing_chmod_leaves_destination(tmp_path: Path) -> None:
    target = tmp_path / "file.txt"
    target.write_bytes(b"old")

    with patch.object(os, "chmod", side_effect=OSError("boom")):
        with pytest.raises(OSError, match="boom"):
            write_bytes_atomically(target, b"new", executable=False, mode=0o600)

    assert target.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["file.txt"]
