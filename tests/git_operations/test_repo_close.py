"""Tests that repos opened by git_operations close without a forced gc."""

import gc
import weakref
from pathlib import Path
from unittest.mock import patch

import git
import pytest
from git import Repo

from mcp_workspace.git_operations import core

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
