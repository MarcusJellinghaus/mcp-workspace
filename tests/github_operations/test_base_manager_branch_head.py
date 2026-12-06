"""Tests for BaseGitHubManager.get_branch_head() and get_behind_by()."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.base_manager import BaseGitHubManager, BranchHead

_MODULE = "mcp_workspace.github_operations.base_manager"


@pytest.fixture(name="manager")
def _manager() -> Iterator[BaseGitHubManager]:
    """Manager on a repo URL with a patched token and no real client."""
    with (
        patch(f"{_MODULE}.get_github_token", return_value="fake_token"),
        patch("mcp_workspace.github_operations._client.Github"),
    ):
        yield BaseGitHubManager(repo_url="https://github.com/test-owner/test-repo.git")


def _repo_with_head(committer: MagicMock | None) -> MagicMock:
    """Repository mock whose get_branch(...).commit carries committer."""
    repo = MagicMock()
    commit = repo.get_branch.return_value.commit
    commit.sha = "abc123"
    commit.commit.committer = committer
    return repo


def _committer(date: datetime) -> MagicMock:
    committer = MagicMock()
    committer.date = date
    return committer


class TestGetBranchHead:
    """get_branch_head returns the head SHA and a UTC committer date."""

    def test_returns_sha_and_utc_date(self, manager: BaseGitHubManager) -> None:
        date = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
        repo = _repo_with_head(_committer(date))
        with patch.object(manager, "_get_repository", return_value=repo):
            head = manager.get_branch_head("feature")

        assert head == BranchHead(sha="abc123", committed_at=date)
        repo.get_branch.assert_called_once_with("feature")

    def test_aware_non_utc_date_is_converted(self, manager: BaseGitHubManager) -> None:
        date = datetime(2026, 1, 2, 5, 4, 5, tzinfo=timezone(timedelta(hours=2)))
        repo = _repo_with_head(_committer(date))
        with patch.object(manager, "_get_repository", return_value=repo):
            head = manager.get_branch_head("feature")

        assert head.committed_at == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
        assert head.committed_at is not None
        assert head.committed_at.tzinfo == UTC

    def test_naive_date_gets_utc(self, manager: BaseGitHubManager) -> None:
        repo = _repo_with_head(_committer(datetime(2026, 1, 2, 3, 4, 5)))
        with patch.object(manager, "_get_repository", return_value=repo):
            head = manager.get_branch_head("feature")

        assert head.committed_at == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

    def test_missing_committer_gives_none(self, manager: BaseGitHubManager) -> None:
        repo = _repo_with_head(None)
        with patch.object(manager, "_get_repository", return_value=repo):
            head = manager.get_branch_head("feature")

        assert head == BranchHead(sha="abc123", committed_at=None)

    def test_repository_not_accessible(self, manager: BaseGitHubManager) -> None:
        with patch.object(manager, "_get_repository", return_value=None):
            with pytest.raises(ValueError, match="Repository not accessible"):
                manager.get_branch_head("feature")

    def test_github_exception_propagates(self, manager: BaseGitHubManager) -> None:
        repo = MagicMock()
        repo.get_branch.side_effect = GithubException(
            404, {"message": "Branch not found"}, None
        )
        with patch.object(manager, "_get_repository", return_value=repo):
            with pytest.raises(GithubException):
                manager.get_branch_head("feature")


class TestGetBehindBy:
    """get_behind_by returns how many commits branch is behind base."""

    def test_returns_behind_by(self, manager: BaseGitHubManager) -> None:
        repo = MagicMock()
        repo.compare.return_value.behind_by = 7
        with patch.object(manager, "_get_repository", return_value=repo):
            result = manager.get_behind_by("main", "feature")

        assert result == 7
        assert isinstance(result, int)
        repo.compare.assert_called_once_with("main", "feature")

    def test_repository_not_accessible(self, manager: BaseGitHubManager) -> None:
        with patch.object(manager, "_get_repository", return_value=None):
            with pytest.raises(ValueError, match="Repository not accessible"):
                manager.get_behind_by("main", "feature")

    def test_github_exception_propagates(self, manager: BaseGitHubManager) -> None:
        repo = MagicMock()
        repo.compare.side_effect = GithubException(404, {"message": "No common"}, None)
        with patch.object(manager, "_get_repository", return_value=repo):
            with pytest.raises(GithubException):
                manager.get_behind_by("main", "feature")
