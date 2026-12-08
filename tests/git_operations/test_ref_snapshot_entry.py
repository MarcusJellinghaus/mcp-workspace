"""Tests for ``RefSnapshot.read_entry``, ``common_dir`` and ``object_format``."""

# pylint cannot narrow open_ref_snapshot's RefSnapshot | RefFallback through
# _snapshot's isinstance check, so it reports every snapshot attribute.
# pylint: disable=no-member

from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock, patch

import git
import pytest

from mcp_workspace.git_operations.core import read_object_format
from mcp_workspace.git_operations.ref_snapshot import (
    NotAFileError,
    RefEntry,
    RefFallback,
    RefSnapshot,
    open_ref_snapshot,
)

pytestmark = pytest.mark.git_integration

NAME = "proj"
MakeClone = Callable[[str], Path]
_RUN_GIT_RAW = "mcp_workspace.git_operations.core.run_git_raw"


def _git(path: Path, *args: str) -> str:
    """Run a git command in ``path`` and return its stdout."""
    return str(git.Git(path).execute(["git", *args]))


def _snapshot(result: RefSnapshot | RefFallback) -> RefSnapshot:
    """Narrow an ``open_ref_snapshot`` result to a snapshot."""
    assert isinstance(result, RefSnapshot), result
    return result


@pytest.fixture
def entry_work(make_clone: MakeClone) -> Path:
    """Work clone of an origin whose main holds plain, executable and link entries.

    ``run.sh`` is ``100755``; ``link`` is a symlink and ``sub`` a gitlink, both
    built in the index only.
    """
    up = make_clone("up")
    files = {
        "plain.txt": b"plain\n",
        "crlf.txt": b"one\r\ntwo\r\n",
        "run.sh": b"#!/bin/sh\necho hi\n",
        "src/a.py": b"print('a')\n",
    }
    for rel, data in files.items():
        target = up / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    _git(up, "config", "core.autocrlf", "false")
    _git(up, "add", "--", *files)
    _git(up, "update-index", "--chmod=+x", "run.sh")
    _git(up, "commit", "-q", "-m", "files")
    blob = _git(up, "hash-object", "-w", "--", "plain.txt")
    head = _git(up, "rev-parse", "HEAD")
    _git(up, "update-index", "--add", "--cacheinfo", f"120000,{blob},link")
    _git(up, "update-index", "--add", "--cacheinfo", f"160000,{head},sub")
    _git(up, "commit", "-q", "-m", "link and gitlink")
    _git(up, "push", "-q", "origin", "HEAD:refs/heads/main")
    return make_clone("work")


class TestReadEntry:
    """Reading one file entry with its mode and blob id."""

    def test_executable_file(self, entry_work: Path) -> None:
        """A ``100755`` file reports its mode and its full blob id."""
        with open_ref_snapshot(entry_work, NAME) as result:
            snap = _snapshot(result)
            entry = snap.read_entry("run.sh")
            assert entry == RefEntry(
                data=b"#!/bin/sh\necho hi\n",
                mode="100755",
                blob=_git(entry_work, "rev-parse", f"{snap.sha}:run.sh"),
            )

    def test_regular_file(self, entry_work: Path) -> None:
        """A ``100644`` file reports ``100644``."""
        with open_ref_snapshot(entry_work, NAME) as result:
            snap = _snapshot(result)
            entry = snap.read_entry("src/a.py")
            assert entry.mode == "100644"
            assert entry.data == b"print('a')\n"
            assert entry.blob == _git(entry_work, "rev-parse", f"{snap.sha}:src/a.py")

    def test_crlf_bytes_kept_exactly(self, entry_work: Path) -> None:
        """Blob bytes come back unchanged, CRLF included."""
        with open_ref_snapshot(entry_work, NAME) as result:
            assert _snapshot(result).read_entry("crlf.txt").data == b"one\r\ntwo\r\n"

    @pytest.mark.parametrize(
        ("path", "kind"),
        [("link", "symlink (120000)"), ("sub", "submodule (160000)")],
    )
    def test_links_are_not_files(self, entry_work: Path, path: str, kind: str) -> None:
        """A symlink or a gitlink raises ``NotAFileError`` naming its kind."""
        with open_ref_snapshot(entry_work, NAME) as result:
            snap = _snapshot(result)
            with pytest.raises(NotAFileError) as info:
                snap.read_entry(path)
            assert str(info.value) == (
                f"Path '{path}' is a {kind} in {snap.where} "
                f"of reference '{NAME}'; not copied"
            )

    def test_not_a_file_is_a_value_error(self) -> None:
        """Callers catching ``ValueError`` also catch ``NotAFileError``."""
        assert issubclass(NotAFileError, ValueError)

    def test_display_path_in_messages(self, entry_work: Path) -> None:
        """The caller's path text is used verbatim in the message."""
        with open_ref_snapshot(entry_work, NAME) as result:
            snap = _snapshot(result)
            with pytest.raises(NotAFileError, match=r"^Path '\./link' is a symlink"):
                snap.read_entry("link", "./link")

    def test_missing(self, entry_work: Path) -> None:
        """A missing path is a ``FileNotFoundError``."""
        with open_ref_snapshot(entry_work, NAME) as result:
            snap = _snapshot(result)
            with pytest.raises(FileNotFoundError) as info:
                snap.read_entry("nope.txt")
            assert str(info.value) == (
                f"File 'nope.txt' is not in {snap.where} of reference '{NAME}'."
            )

    @pytest.mark.parametrize("path", ["src", ""])
    def test_directory_and_root(self, entry_work: Path, path: str) -> None:
        """A directory or the root is not a file."""
        with open_ref_snapshot(entry_work, NAME) as result:
            with pytest.raises(IsADirectoryError) as info:
                _snapshot(result).read_entry(path)
            assert str(info.value) == f"Path '{path}' is not a file"


class TestRepoFacts:
    """Repository facts the copy tool needs."""

    def test_common_dir(self, entry_work: Path) -> None:
        """``common_dir`` is the repository's ``.git`` directory."""
        with open_ref_snapshot(entry_work, NAME) as result:
            common_dir = _snapshot(result).common_dir
            assert isinstance(common_dir, str)
            assert Path(common_dir).resolve() == (entry_work / ".git").resolve()

    def test_object_format(self, entry_work: Path) -> None:
        """A default repository uses SHA-1."""
        with open_ref_snapshot(entry_work, NAME) as result:
            assert _snapshot(result).object_format == "sha1"


class TestReadObjectFormat:
    """``read_object_format`` never guesses."""

    def test_git_failure_carries_stderr(self) -> None:
        """A nonzero exit is a ``ValueError`` carrying git's stderr."""
        with patch(_RUN_GIT_RAW, return_value=(128, b"", "fatal: not a git repo")):
            with pytest.raises(ValueError, match="fatal: not a git repo"):
                read_object_format(MagicMock())

    def test_unknown_output(self) -> None:
        """Output that is neither format (an old git echoing the flag) is refused."""
        with patch(_RUN_GIT_RAW, return_value=(0, b"--show-object-format", "")):
            with pytest.raises(ValueError, match="--show-object-format"):
                read_object_format(MagicMock())

    def test_sha256(self) -> None:
        """``sha256`` is returned as is."""
        repo = MagicMock()
        with patch(_RUN_GIT_RAW, return_value=(0, b"sha256", "")) as run:
            assert read_object_format(repo) == "sha256"
        run.assert_called_once_with(repo, "rev_parse", "--show-object-format")
