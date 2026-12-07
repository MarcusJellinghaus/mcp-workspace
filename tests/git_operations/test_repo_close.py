"""Tests that repos opened by git_operations close without a forced gc."""

import gc
import os
import shutil
import stat
import sys
import weakref
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import git
import pytest
from git import Repo

from mcp_workspace.git_operations import core
from mcp_workspace.git_operations.branches import checkout_branch, create_branch
from mcp_workspace.git_operations.diffs import get_branch_diff
from mcp_workspace.git_operations.ref_snapshot import RefSnapshot, open_ref_snapshot
from mcp_workspace.git_operations.remotes import fetch_remote
from mcp_workspace.git_operations.workflows import commit_all_changes

pytestmark = pytest.mark.git_integration


def _open_and_close(opener: str, repo_dir: Path) -> "weakref.ref[Repo]":
    """Open ``repo_dir`` via ``opener``, close it, and return a weak reference.

    The repo's only strong references are locals here, so they are gone once
    this returns.
    """
    if opener == "safe_repo_context":
        with core.safe_repo_context(repo_dir) as repo:
            assert isinstance(repo, core._NoGcRepo)
            return weakref.ref(repo)
    opened = core.open_repo_if_any(repo_dir)
    assert isinstance(opened, core._NoGcRepo)
    core._close_repo_safely(opened)
    return weakref.ref(opened)


@pytest.mark.parametrize("opener", ["safe_repo_context", "open_repo_if_any"])
def test_close_runs_no_gc(opener: str, tmp_path: Path) -> None:
    """Closing and finalizing a repo from either opener never calls gc.collect().

    The isinstance check in ``_open_and_close`` matters: GitPython runs no gc in
    close() outside Windows, so the count alone proves nothing there.
    """
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    # git.Git, not git.Repo: a plain Repo's __del__ would call gc.collect().
    git.Git(str(repo_dir)).init()

    real_collect = gc.collect
    real_collect()  # flush garbage left by earlier tests
    calls: list[int] = []

    def counting_collect(*_args: object, **_kwargs: object) -> int:
        calls.append(1)
        return 0

    with patch("gc.collect", side_effect=counting_collect):
        ref = _open_and_close(opener, repo_dir)
        real_collect()  # runs __del__ -> close() on the dropped repo

    assert not calls
    assert ref() is None


def _make_writable_and_retry(
    func: Callable[[str], object], path: str, _exc: object
) -> None:
    """rmtree handler: git object files are read-only, which fails a plain rmtree on Windows."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _rmtree(path: Path) -> None:
    """shutil.rmtree with _make_writable_and_retry: onexc on 3.12+, onerror on 3.11."""
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_make_writable_and_retry)
    else:
        shutil.rmtree(  # pylint: disable=deprecated-argument
            path, onerror=_make_writable_and_retry
        )


def test_repo_folder_deletable_without_gc(tmp_path: Path) -> None:
    """With gc off, no repo opened by git_operations keeps a file handle open.

    On Windows an open handle makes the folder undeletable, so the final rmtree
    proves every repo was closed. A zero gc.collect() count proves every open
    went through ``_NoGcRepo``. Setup uses git.Git, not a plain Repo, whose
    close() would call gc.collect().
    """
    remote = tmp_path / "remote.git"
    git.Git(str(tmp_path)).init("--bare", str(remote))
    work = tmp_path / "work"
    work.mkdir()
    work_git = git.Git(str(work))
    work_git.init()
    work_git.config("user.name", "Test User")
    work_git.config("user.email", "test@example.com")
    work_git.config("commit.gpgsign", "false")
    work_git.config("core.autocrlf", "false")
    work_git.remote("add", "origin", str(remote))

    calls: list[int] = []

    def counting_collect(*_args: object, **_kwargs: object) -> int:
        calls.append(1)
        return 0

    gc.disable()
    try:
        with patch("gc.collect", side_effect=counting_collect):
            repo = core._NoGcRepo(work)
            (work / "a.txt").write_bytes(b"a\n")
            repo.index.add(["a.txt"])
            repo.index.commit("init")
            repo.git.branch("-M", "main")
            repo.git.push("origin", "main")
            core._close_repo_safely(repo)
            del repo

            assert create_branch("feature", work)
            (work / "b.txt").write_bytes(b"b\n")
            assert commit_all_changes("feature", work)["success"]
            assert fetch_remote(work)
            assert "b.txt" in get_branch_diff(work, "main")
            assert checkout_branch("main", work)

            with open_ref_snapshot(work, "proj") as snap:
                assert isinstance(snap, RefSnapshot)
                assert "a.txt" in snap.list_files()
                assert snap.read_bytes("a.txt") == b"a\n"

            _rmtree(work)
            assert not work.exists()
            assert not calls
    finally:
        gc.enable()
