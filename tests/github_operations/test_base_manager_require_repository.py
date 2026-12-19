"""Unit tests for BaseGitHubManager._require_repository."""

from unittest.mock import patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.issues import IssueManager


def test_returns_cached_repository(mock_issue_manager: IssueManager) -> None:
    """A repository already on the manager is returned as is."""
    assert mock_issue_manager._require_repository() is mock_issue_manager._repository


def test_failure_message_carries_url_and_reason(
    mock_issue_manager: IssueManager,
) -> None:
    """The message names the API URL tried and the stored reason."""
    manager = mock_issue_manager
    manager._last_repository_error = "network error: ConnectionError"
    url = manager.repo_identifier.api_base_url

    with patch.object(manager, "_get_repository", return_value=None):
        with pytest.raises(RuntimeError) as info:
            manager._require_repository()

    assert str(info.value) == (
        f"Failed to get repository (tried {url}): network error: ConnectionError"
    )


def test_failure_message_without_reason(mock_issue_manager: IssueManager) -> None:
    """Without a stored reason the message ends after the URL."""
    manager = mock_issue_manager
    manager._last_repository_error = None
    url = manager.repo_identifier.api_base_url

    with patch.object(manager, "_get_repository", return_value=None):
        with pytest.raises(RuntimeError) as info:
            manager._require_repository()

    assert str(info.value) == f"Failed to get repository (tried {url})"


def test_rate_limit_propagates_unchanged(mock_issue_manager: IssueManager) -> None:
    """A rate-limit error from the lookup is not wrapped."""
    error = GithubException(429, {"message": "Too Many Requests"}, {})

    with patch.object(mock_issue_manager, "_get_repository", side_effect=error):
        with pytest.raises(GithubException) as info:
            mock_issue_manager._require_repository()

    assert info.value is error
