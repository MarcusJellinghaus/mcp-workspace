"""Minimal tests for git diff operations."""

import logging
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from git import Repo
from git.exc import GitCommandError

from mcp_workspace.git_operations import core
from mcp_workspace.git_operations.branch_queries import branch_exists
from mcp_workspace.git_operations.diffs import (
    _branch_diff,
    get_branch_diff,
    get_git_diff_for_commit,
)

from .conftest import commit_files

# safe_repo_context calls _close_repo_safely once per open: call_count = repos opened
_CLOSE_TARGET = "mcp_workspace.git_operations.core._close_repo_safely"
_REAL_CLOSE = core._close_repo_safely  # pylint: disable=protected-access


def _add_feature_commit(repo: Repo) -> str:
    """Branch ``feature`` off HEAD, commit feature.py on it, return the base branch name.

    Built with GitPython directly: the code under test is not used for setup.
    """
    base = repo.active_branch.name
    repo.git.config("core.autocrlf", "false")
    repo.git.checkout("-b", "feature")
    commit_files(repo, {"feature.py": "# Feature file"}, "Add feature file")
    return base


@pytest.fixture
def feature_repo(git_repo_with_commit: tuple[Repo, Path]) -> tuple[Path, str]:
    """Repo on ``feature`` with one commit over its base; returns (project_dir, base_branch)."""
    repo, project_dir = git_repo_with_commit
    return project_dir, _add_feature_commit(repo)


@pytest.mark.git_integration
class TestDiffOperations:
    """Minimal tests for diff operations - one test per function."""

    def test_get_git_diff_for_commit(
        self, git_repo_with_commit: tuple[Repo, Path]
    ) -> None:
        """Test get_git_diff_for_commit returns diff for staged/unstaged changes."""
        _repo, project_dir = git_repo_with_commit

        # Create a new file (unstaged)
        test_file = project_dir / "test.py"
        test_file.write_text("# Test file\ndef hello():\n    print('Hello')")

        # Get diff for current changes
        diff = get_git_diff_for_commit(project_dir)

        assert diff is not None
        assert "test.py" in diff
        assert "def hello():" in diff

    def test_get_branch_diff(self, feature_repo: tuple[Path, str]) -> None:
        """Test get_branch_diff returns diff between branches."""
        project_dir, base_branch = feature_repo

        diff = get_branch_diff(project_dir, base_branch)

        assert diff != ""
        assert "feature.py" in diff
        assert "# Feature file" in diff

    def test_get_branch_diff_with_base_branch(
        self, feature_repo: tuple[Path, str]
    ) -> None:
        """Test get_branch_diff with explicit base branch."""
        project_dir, base_branch = feature_repo

        diff = get_branch_diff(project_dir, base_branch=base_branch)

        assert diff != ""
        assert "feature.py" in diff

    def test_get_branch_diff_falls_back_to_remote(
        self, git_repo_with_remote: tuple[Repo, Path, Path]
    ) -> None:
        """Test get_branch_diff falls back to remote ref when local branch missing."""
        repo, project_dir, _ = git_repo_with_remote

        repo.git.push("-u", "origin", repo.active_branch.name)
        base = _add_feature_commit(repo)

        # Delete the local base branch (simulating a CI checkout)
        repo.git.branch("-D", base)
        assert branch_exists(project_dir, base) is False

        # get_branch_diff should still work using origin/<base>
        diff = get_branch_diff(project_dir, base)

        assert diff != ""
        assert "feature.py" in diff
        assert "# Feature file" in diff

    def test_get_branch_diff_returns_empty_when_no_base_branch(
        self, git_repo_with_commit: tuple[Repo, Path]
    ) -> None:
        """get_branch_diff returns empty string when base_branch is None."""
        _, project_dir = git_repo_with_commit

        result = get_branch_diff(project_dir, base_branch=None)

        assert result == ""

    def test_get_branch_diff_logs_error_when_no_base_branch(
        self, git_repo_with_commit: tuple[Repo, Path], caplog: pytest.LogCaptureFixture
    ) -> None:
        """get_branch_diff logs error when base_branch is None."""
        _, project_dir = git_repo_with_commit

        with caplog.at_level(logging.ERROR):
            result = get_branch_diff(project_dir, base_branch=None)

        assert result == ""
        assert "base_branch is required" in caplog.text

    def test_get_branch_diff_ansi_false_returns_plain_text(
        self, feature_repo: tuple[Path, str]
    ) -> None:
        """Default ansi=False returns a string without ANSI escape codes."""
        project_dir, base_branch = feature_repo

        diff = get_branch_diff(project_dir, base_branch)
        assert "\x1b[" not in diff

    def test_get_branch_diff_ansi_parameter_accepted(
        self, feature_repo: tuple[Path, str]
    ) -> None:
        """ansi=True is accepted without error (smoke test — ANSI may or may not
        appear depending on git/terminal, but the call must not raise)."""
        project_dir, base_branch = feature_repo

        diff = get_branch_diff(project_dir, base_branch, ansi=True)
        assert isinstance(diff, str)

    def test_get_branch_diff_opens_repo_once(
        self, feature_repo: tuple[Path, str]
    ) -> None:
        """get_branch_diff opens the repository exactly once."""
        project_dir, base = feature_repo

        with patch(_CLOSE_TARGET, wraps=_REAL_CLOSE) as close:
            diff = get_branch_diff(project_dir, base)

        assert "feature.py" in diff
        assert close.call_count == 1

    def test_get_branch_diff_detached_head_returns_empty(
        self, git_repo_with_commit: tuple[Repo, Path]
    ) -> None:
        """A detached HEAD gives an empty diff, not base...HEAD."""
        repo, project_dir = git_repo_with_commit
        base = _add_feature_commit(repo)
        repo.git.checkout("--detach", "feature")

        assert get_branch_diff(project_dir, base) == ""


@pytest.mark.parametrize("kind", ["plain_folder", "missing_path"])
def test_branch_diff_not_a_repository_returns_empty(tmp_path: Path, kind: str) -> None:
    """A plain folder or a missing path gives an empty diff."""
    path = tmp_path / kind
    if kind == "plain_folder":
        path.mkdir()

    assert get_branch_diff(path, "main") == ""


def test_local_branch_error_falls_back_to_remote() -> None:
    """An error listing local branches falls through to origin/<base>."""
    repo = MagicMock()
    repo.active_branch.name = "feature"
    repo.branches.__iter__.side_effect = GitCommandError("branch", 1)
    origin = MagicMock()
    origin.name = "origin"
    ref = MagicMock()
    ref.name = "origin/main"
    repo.remotes.__iter__.return_value = iter([origin])
    repo.remotes.origin.refs = [ref]
    repo.git.diff.return_value = "DIFF"

    assert _branch_diff(repo, "main", None, False) == "DIFF"
    assert "origin/main...HEAD" in repo.git.diff.call_args.args
