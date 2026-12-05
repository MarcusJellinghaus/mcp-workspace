"""Tests for ``IssueReadsMixin``: raising reads used by the issue cache."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.base_manager import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues import IssueManager
from mcp_workspace.github_operations.issues.types import DependencyRef

from .._issue_test_helpers import make_mock_issue

_PARSE_PATH = "mcp_workspace.github_operations.issues.manager._parse_base_branch_fields"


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


def _single_issue(
    number: int = 5, repo_full_name: str = "test/repo", **raw: Any
) -> MagicMock:
    """Mock issue with plain attributes and a raw payload dict."""
    issue = make_mock_issue(number, repo_full_name)
    issue.title = f"Issue {number}"
    issue.body = ""
    issue.state = "open"
    issue.labels = []
    issue.assignees = []
    issue.user.login = "owner"
    issue.created_at = None
    issue.updated_at = None
    issue.html_url = f"https://github.com/{repo_full_name}/issues/{number}"
    issue.locked = False
    issue._rawData = {"number": number, **raw}
    return issue


class TestGetIssueNoErrorHandling:
    """``_get_issue_no_error_handling`` raises where ``get_issue`` returns empty data."""

    def test_returns_issue_data_with_base_branch(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Payload fields and the parsed base branch are both filled."""
        mock_issue_manager._repository.get_issue.return_value = _single_issue(
            5, sub_issues_summary={"total": 2, "completed": 1}
        )

        with patch(_PARSE_PATH, return_value=("develop", None)) as parse:
            data = mock_issue_manager._get_issue_no_error_handling(5)

        assert data["number"] == 5
        assert data["title"] == "Issue 5"
        assert data["base_branch"] == "develop"
        assert data["base_branch_error"] is None
        assert data["sub_issues_total"] == 2
        assert data["sub_issues_completed"] == 1
        parse.assert_called_once()

    def test_body_without_section_has_no_base_branch(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Without a Base Branch section both fields are None."""
        mock_issue_manager._repository.get_issue.return_value = _single_issue(5)

        data = mock_issue_manager._get_issue_no_error_handling(5)

        assert data["base_branch"] is None
        assert data["base_branch_error"] is None

    @pytest.mark.parametrize(
        "error",
        [
            GithubException(404, {"message": "Not Found"}, {}),
            GithubException(410, {"message": "Gone"}, {}),
            GithubException(502, {"message": "Bad Gateway"}, {}),
            ConnectionError("network down"),
        ],
        ids=["404", "410", "502", "network"],
    )
    def test_errors_propagate_unchanged(
        self, mock_issue_manager: IssueManager, error: Exception
    ) -> None:
        """Each error reaches the caller as raised, not as an empty IssueData."""
        mock_issue_manager._repository.get_issue.side_effect = error

        with pytest.raises(type(error)) as exc_info:
            mock_issue_manager._get_issue_no_error_handling(5)

        assert exc_info.value is error

    def test_no_repository_raises_runtime_error(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A repository that cannot be resolved is a failure, not an empty issue."""
        with patch.object(mock_issue_manager, "_get_repository", return_value=None):
            with pytest.raises(RuntimeError):
                mock_issue_manager._get_issue_no_error_handling(5)

    def test_pull_request_raises_value_error(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A PR is detected from the raw payload."""
        mock_issue_manager._repository.get_issue.return_value = _single_issue(
            5, pull_request={"url": "https://api.github.com/repos/test/repo/pulls/5"}
        )

        with pytest.raises(ValueError, match="pull request") as exc_info:
            mock_issue_manager._get_issue_no_error_handling(5)

        assert not isinstance(exc_info.value, IssueIdentityMismatchError)

    def test_transferred_issue_raises_identity_mismatch(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """An issue of another repo is rejected before the PR check."""
        mock_issue_manager._repository.get_issue.return_value = _single_issue(
            5,
            "other/repo",
            pull_request={"url": "https://api.github.com/repos/other/repo/pulls/5"},
        )

        with pytest.raises(IssueIdentityMismatchError):
            mock_issue_manager._get_issue_no_error_handling(5)

    def test_invalid_number_raises_without_api_call(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A non-positive number is rejected before any request."""
        with pytest.raises(ValueError):
            mock_issue_manager._get_issue_no_error_handling(0)

        mock_issue_manager._repository.get_issue.assert_not_called()
