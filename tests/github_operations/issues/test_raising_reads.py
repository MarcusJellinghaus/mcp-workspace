"""Unit tests for IssueManager reads that raise on failure."""

from unittest.mock import patch

import pytest

from mcp_workspace.github_operations.issues import IssueManager

REASON = "network error: ConnectionError"


def test_list_no_error_handling_raises_with_reason(
    mock_issue_manager: IssueManager,
) -> None:
    """A failed repository lookup raises with the stored reason."""
    manager = mock_issue_manager
    manager._last_repository_error = REASON

    with patch.object(manager, "_get_repository", return_value=None):
        with pytest.raises(RuntimeError, match="Failed to get repository") as info:
            manager._list_issues_no_error_handling()

    assert REASON in str(info.value)


def test_list_issues_keeps_empty_default(mock_issue_manager: IssueManager) -> None:
    """list_issues still turns a failed repository lookup into []."""
    manager = mock_issue_manager
    manager._last_repository_error = REASON

    with patch.object(manager, "_get_repository", return_value=None):
        assert manager.list_issues() == []
