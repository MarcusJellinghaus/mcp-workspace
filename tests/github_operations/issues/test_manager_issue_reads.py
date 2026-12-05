"""Tests for ``IssueReadsMixin``: raising reads used by the issue cache."""

from typing import Any
from unittest.mock import MagicMock

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.issues import IssueManager
from mcp_workspace.github_operations.issues.types import DependencyRef


def _ref_payload(repo: str, number: int, state: str) -> dict[str, Any]:
    return {
        "url": f"https://api.github.com/repos/{repo}/issues/{number}",
        "repository_url": f"https://api.github.com/repos/{repo}",
        "number": number,
        "state": state,
        "title": f"Issue {number}",
    }


def _with_requester(manager: IssueManager, requester: MagicMock) -> IssueManager:
    client = MagicMock()
    client.requester = requester
    manager._cached_github_client = client
    return manager


class TestListSubIssueRefs:
    """``list_sub_issue_refs`` reads the sub-issues endpoint without fetching the parent."""

    def test_returns_refs_from_one_request(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """One GET; each ref keeps its own repo, so cross-repo children keep theirs."""
        requester = MagicMock()
        requester.requestJsonAndCheck.return_value = (
            {},
            [
                _ref_payload("o/r", 3, "open"),
                _ref_payload("Other/Repo", 7, "closed"),
            ],
        )
        manager = _with_requester(mock_issue_manager, requester)

        result = manager.list_sub_issue_refs("o/r", 5)

        assert result == [
            DependencyRef("o/r", 3, "open"),
            DependencyRef("Other/Repo", 7, "closed"),
        ]
        requester.requestJsonAndCheck.assert_called_once()
        mock_issue_manager._repository.get_issue.assert_not_called()

    def test_requests_sub_issues_endpoint_with_page_size_100(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """GitHub caps sub-issues at 100 per parent, so one page of 100 holds all."""
        requester = MagicMock()
        requester.requestJsonAndCheck.return_value = ({}, [])
        manager = _with_requester(mock_issue_manager, requester)

        manager.list_sub_issue_refs("o/r", 5)

        call = requester.requestJsonAndCheck.call_args
        assert call.args[0] == "GET"
        assert call.args[1].endswith("/repos/o/r/issues/5/sub_issues")
        assert call.kwargs["parameters"]["per_page"] == 100

    def test_invalid_number_raises(self, mock_issue_manager: IssueManager) -> None:
        """A non-positive issue number is rejected before any request."""
        requester = MagicMock()
        manager = _with_requester(mock_issue_manager, requester)

        with pytest.raises(ValueError):
            manager.list_sub_issue_refs("o/r", 0)
        requester.requestJsonAndCheck.assert_not_called()

    def test_github_exception_propagates(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Errors reach the caller instead of becoming an empty list."""
        requester = MagicMock()
        requester.requestJsonAndCheck.side_effect = GithubException(
            404, {"message": "Not Found"}, {}
        )
        manager = _with_requester(mock_issue_manager, requester)

        with pytest.raises(GithubException):
            manager.list_sub_issue_refs("o/r", 5)

    def test_empty_list(self, mock_issue_manager: IssueManager) -> None:
        """A parent without sub-issues yields an empty list."""
        requester = MagicMock()
        requester.requestJsonAndCheck.return_value = ({}, [])
        manager = _with_requester(mock_issue_manager, requester)

        assert manager.list_sub_issue_refs("o/r", 5) == []
