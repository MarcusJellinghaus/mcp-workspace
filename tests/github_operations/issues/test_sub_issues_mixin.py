"""Unit tests for IssueManager sub-issue operations with mocked dependencies."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.base_manager import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues import IssueManager
from mcp_workspace.github_operations.issues.sub_issues_mixin import (
    SubIssueLink,
    sub_issue_total,
)

from .._issue_test_helpers import make_mock_issue

_URL = "https://github.com/test/repo/issues/3"


def _make_issue(number: int) -> MagicMock:
    """Create a mock issue that passes the pull-request guard."""
    mock_issue = make_mock_issue(number)
    mock_issue.pull_request = None
    return mock_issue


class TestIssueManagerSubIssues:
    """Unit tests for IssueManager sub-issue operations with mocked dependencies."""

    def test_add_sub_issue_success(self, mock_issue_manager: IssueManager) -> None:
        """The child object is linked; the count comes from the refetched parent."""
        mock_parent = _make_issue(3)
        mock_child = _make_issue(5)
        mock_refetched_parent = _make_issue(3)
        mock_refetched_parent.html_url = _URL
        mock_refetched_parent.sub_issues_summary.total = 1
        mock_issue_manager._repository.get_issue.side_effect = [
            mock_parent,
            mock_child,
            mock_refetched_parent,
        ]

        result = mock_issue_manager.add_sub_issue(3, 5)

        mock_parent.add_sub_issue.assert_called_once_with(mock_child)
        assert result == SubIssueLink(_URL, 1)

    def test_remove_sub_issue_success(self, mock_issue_manager: IssueManager) -> None:
        """The child object is unlinked; a missing summary yields no count."""
        mock_parent = _make_issue(3)
        mock_child = _make_issue(5)
        mock_refetched_parent = _make_issue(3)
        mock_refetched_parent.html_url = _URL
        mock_refetched_parent.sub_issues_summary = None
        mock_issue_manager._repository.get_issue.side_effect = [
            mock_parent,
            mock_child,
            mock_refetched_parent,
        ]

        result = mock_issue_manager.remove_sub_issue(3, 5)

        mock_parent.remove_sub_issue.assert_called_once_with(mock_child)
        mock_parent.add_sub_issue.assert_not_called()
        assert result == SubIssueLink(_URL, None)

    @pytest.mark.parametrize("unlink", [False, True], ids=["add", "remove"])
    @pytest.mark.parametrize(
        "refetch_error",
        [
            GithubException(502, {"message": "Bad Gateway"}, None),
            IssueIdentityMismatchError("issue #3 was transferred"),
        ],
        ids=["github_exception", "identity_mismatch"],
    )
    def test_failed_refetch_after_write_keeps_success(
        self,
        mock_issue_manager: IssueManager,
        unlink: bool,
        refetch_error: Exception,
    ) -> None:
        """A write that landed is still a success; only the count is lost."""
        mock_parent = _make_issue(3)
        mock_parent.html_url = _URL
        mock_child = _make_issue(5)
        mock_issue_manager._repository.get_issue.side_effect = [
            mock_parent,
            mock_child,
            refetch_error,
        ]

        write = (
            mock_issue_manager.remove_sub_issue
            if unlink
            else mock_issue_manager.add_sub_issue
        )
        result = write(3, 5)

        assert result == SubIssueLink(_URL, None)

    def test_list_sub_issues_returns_children_in_order(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Children come back in the order the API yields them."""
        mock_parent = _make_issue(3)
        children = [_make_issue(n) for n in (7, 5, 9)]
        mock_parent.get_sub_issues.return_value = iter(children)
        mock_issue_manager._repository.get_issue.return_value = mock_parent

        result = mock_issue_manager.list_sub_issues(3)

        assert result == children

    @pytest.mark.parametrize(
        ("max_results", "expected"),
        [(2, 2), (0, 0), (-1, 0)],
    )
    def test_list_sub_issues_honours_max_results(
        self, mock_issue_manager: IssueManager, max_results: int, expected: int
    ) -> None:
        """The result is capped at max_results; zero and negative yield []."""
        mock_parent = _make_issue(3)
        children = [_make_issue(n) for n in range(10, 15)]
        mock_parent.get_sub_issues.return_value = iter(children)
        mock_issue_manager._repository.get_issue.return_value = mock_parent

        result = mock_issue_manager.list_sub_issues(3, max_results=max_results)

        assert result == children[:expected]

    def test_parent_is_pull_request_raises(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A pull request as parent is rejected before any write."""
        mock_parent = make_mock_issue(3)  # pull_request stays a truthy Mock
        mock_issue_manager._repository.get_issue.side_effect = [mock_parent]

        with pytest.raises(ValueError, match="#3 is a pull request, not an issue"):
            mock_issue_manager.add_sub_issue(3, 5)

        mock_parent.add_sub_issue.assert_not_called()

    def test_child_is_pull_request_raises(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A pull request as child is rejected before any write."""
        mock_parent = _make_issue(3)
        mock_child = make_mock_issue(5)  # pull_request stays a truthy Mock
        mock_issue_manager._repository.get_issue.side_effect = [
            mock_parent,
            mock_child,
        ]

        with pytest.raises(ValueError, match="#5 is a pull request, not an issue"):
            mock_issue_manager.add_sub_issue(3, 5)

        mock_parent.add_sub_issue.assert_not_called()

    @pytest.mark.parametrize("bad_number", [0, -1])
    def test_invalid_issue_number_raises(
        self, mock_issue_manager: IssueManager, bad_number: int
    ) -> None:
        """Non-positive numbers are rejected by validate_issue_number."""
        with pytest.raises(ValueError):
            mock_issue_manager.add_sub_issue(bad_number, 5)
        with pytest.raises(ValueError):
            mock_issue_manager.remove_sub_issue(3, bad_number)
        with pytest.raises(ValueError):
            mock_issue_manager.list_sub_issues(bad_number)

    def test_repository_inaccessible_returns_none(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """All three methods return None when the repository is unavailable."""
        with patch.object(mock_issue_manager, "_get_repository", return_value=None):
            assert mock_issue_manager.add_sub_issue(3, 5) is None
            assert mock_issue_manager.remove_sub_issue(3, 5) is None
            assert mock_issue_manager.list_sub_issues(3) is None

    def test_github_exception_propagates(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A 422 escapes the mixin instead of being swallowed."""
        mock_parent = _make_issue(3)
        mock_child = _make_issue(5)
        mock_parent.add_sub_issue.side_effect = GithubException(
            422,
            {
                "message": "Issue may not contain duplicate sub-issues and "
                "Sub issue may only have one parent"
            },
            None,
        )
        mock_issue_manager._repository.get_issue.side_effect = [
            mock_parent,
            mock_child,
        ]

        with pytest.raises(GithubException) as exc_info:
            mock_issue_manager.add_sub_issue(3, 5)

        assert exc_info.value.status == 422


_QUERY_ROWS = (
    "mcp_workspace.github_operations.issues.graphql_reads.query_sub_issue_rows"
)


def _repo(manager: IssueManager, parent: MagicMock) -> MagicMock:
    """Return the manager's mock repository, answering get_issue with ``parent``."""
    repo = cast(MagicMock, manager._repository)
    repo.get_issue.return_value = parent
    return repo


class TestListSubIssueRows:
    """list_sub_issue_rows: REST parent guard, then one GraphQL query."""

    def test_rows_from_query(self, mock_issue_manager: IssueManager) -> None:
        """The parent is loaded, then the query runs with the repo's owner/name."""
        repo = _repo(mock_issue_manager, _make_issue(3))
        repo.owner.login = "test"
        repo.name = "repo"
        rows = [MagicMock()]
        with patch(_QUERY_ROWS, return_value=rows) as query:
            result = mock_issue_manager.list_sub_issue_rows(3, max_results=250)

        assert result is rows
        query.assert_called_once_with(mock_issue_manager, "test", "repo", 3, 100)

    @pytest.mark.parametrize("max_results", [0, -1])
    def test_non_positive_max_results_sends_no_query(
        self, mock_issue_manager: IssueManager, max_results: int
    ) -> None:
        """A cap of zero or less returns [] without the GraphQL request."""
        _repo(mock_issue_manager, _make_issue(3))
        with patch(_QUERY_ROWS) as query:
            assert mock_issue_manager.list_sub_issue_rows(3, max_results) == []

        query.assert_not_called()

    def test_pull_request_parent_raises(self, mock_issue_manager: IssueManager) -> None:
        """A pull request as parent is rejected before the query."""
        _repo(mock_issue_manager, make_mock_issue(3))  # truthy pull_request
        with (
            patch(_QUERY_ROWS) as query,
            pytest.raises(ValueError, match="#3 is a pull request, not an issue"),
        ):
            mock_issue_manager.list_sub_issue_rows(3)

        query.assert_not_called()

    def test_transferred_parent_raises(self, mock_issue_manager: IssueManager) -> None:
        """A transferred parent is reported before the query."""
        moved = make_mock_issue(3, repo_full_name="other/place")
        moved.pull_request = None
        _repo(mock_issue_manager, moved)
        with patch(_QUERY_ROWS) as query, pytest.raises(IssueIdentityMismatchError):
            mock_issue_manager.list_sub_issue_rows(3)

        query.assert_not_called()

    def test_repository_inaccessible_returns_none(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """No repository → None, no query."""
        with (
            patch.object(mock_issue_manager, "_get_repository", return_value=None),
            patch(_QUERY_ROWS) as query,
        ):
            assert mock_issue_manager.list_sub_issue_rows(3) is None

        query.assert_not_called()

    def test_invalid_number_raises(self, mock_issue_manager: IssueManager) -> None:
        """A non-positive number is rejected."""
        with pytest.raises(ValueError):
            mock_issue_manager.list_sub_issue_rows(0)


class TestSubIssueTotal:
    """Tests for sub_issue_total."""

    def test_none_summary_returns_none(self) -> None:
        """A payload without a summary yields None."""
        issue = SimpleNamespace(sub_issues_summary=None)

        assert sub_issue_total(cast(Any, issue)) is None

    def test_summary_total_returned(self) -> None:
        """The summary's total is returned as-is."""
        issue = SimpleNamespace(sub_issues_summary=SimpleNamespace(total=3))

        assert sub_issue_total(cast(Any, issue)) == 3
