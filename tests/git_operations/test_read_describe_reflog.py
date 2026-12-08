"""Integration tests for git describe and reflog walking through git()."""

from pathlib import Path

import pytest
from git import Repo
from git.exc import GitCommandError

from mcp_workspace.git_operations.read_operations import git

from .conftest import commit_files

pytestmark = pytest.mark.git_integration


def test_describe_tags_long(git_repo_with_commit: tuple[Repo, Path]) -> None:
    """--tags --long names a lightweight tag, the distance and the short sha."""
    repo, project_dir = git_repo_with_commit
    repo.create_tag("v1.0")
    sha = commit_files(repo, {"a.txt": "a"}, "second")

    out = git("describe", project_dir, args=["--tags", "--long", sha]).strip()

    assert out.startswith("v1.0-1-g")
    assert sha.startswith(out.rsplit("-g", 1)[1])


def test_describe_match_separate_value(
    git_repo_with_commit: tuple[Repo, Path],
) -> None:
    """--match with its pattern as a separate arg filters the candidate tags."""
    repo, project_dir = git_repo_with_commit
    repo.create_tag("v1.0")
    commit_files(repo, {"a.txt": "a"}, "second")
    repo.create_tag("other")

    out = git("describe", project_dir, args=["--tags", "--match", "v*", "HEAD"])

    assert out.startswith("v1.0-1-g")


def test_describe_without_tags_raises(
    git_repo_with_commit: tuple[Repo, Path],
) -> None:
    """A repo with no tags makes describe fail with GitCommandError."""
    _, project_dir = git_repo_with_commit

    with pytest.raises(GitCommandError):
        git("describe", project_dir, args=["HEAD"])
