"""Tests for IssueManager dependency support: list loop, ``blocked`` filter, links."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from github.GithubException import GithubException
from github.Issue import Issue

from mcp_workspace.github_operations.issues import IssueManager
from mcp_workspace.github_operations.issues.types import DependencyRef

_PARSE_PATH = "mcp_workspace.github_operations.issues.manager._parse_base_branch_fields"


def _summary(blocked_by: int, total_blocked_by: int) -> dict[str, int]:
    return {
        "blocked_by": blocked_by,
        "total_blocked_by": total_blocked_by,
        "blocking": 0,
        "total_blocking": 0,
    }


def _payload(number: int, **extra: Any) -> dict[str, Any]:
    """Full REST issue attributes, so reading them never completes the object."""
    payload: dict[str, Any] = {
        "url": f"https://api.github.com/repos/test/repo/issues/{number}",
        "repository_url": "https://api.github.com/repos/test/repo",
        "html_url": f"https://github.com/test/repo/issues/{number}",
        "number": number,
        "title": f"Issue {number}",
        "body": "",
        "state": "open",
        "labels": [],
        "assignees": [],
        "user": {"login": "owner"},
        "created_at": "2024-01-01T00:00:00Z",
        "updated_at": "2024-01-02T00:00:00Z",
        "locked": False,
        "author_association": "OWNER",
    }
    payload.update(extra)
    return payload


def _requester() -> MagicMock:
    return MagicMock()


def _issue(requester: MagicMock, number: int, **extra: Any) -> Issue:
    # completed=False: lazy object, so any unset attribute read would GET
    return Issue(requester, {}, _payload(number, **extra), completed=False)


def _mock_item(number: int, raw: dict[str, Any]) -> MagicMock:
    item = MagicMock()
    item.number = number
    item.body = ""
    item._rawData = raw
    return item


class TestListLoopRequests:
    """The list loop reads PR status from the raw payload."""

    def test_list_issues_makes_no_extra_requests(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Real Issues are listed without a lazy GET; the PR is skipped."""
        requester = _requester()
        mock_issue_manager._repository.get_issues.return_value = [
            _issue(requester, 1),
            _issue(
                requester,
                2,
                pull_request={"url": "https://api.github.com/pulls/2"},
            ),
            _issue(requester, 3, issue_dependencies_summary=_summary(1, 1)),
        ]

        result = mock_issue_manager.list_issues()

        assert [r["number"] for r in result] == [1, 3]
        assert result[1]["blocked_by_open"] == 1
        requester.requestJsonAndCheck.assert_not_called()
        requester.requestJson.assert_not_called()

    def test_include_pull_requests_keeps_pr(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """include_pull_requests=True keeps items carrying a pull_request key."""
        requester = _requester()
        mock_issue_manager._repository.get_issues.return_value = [
            _issue(requester, 1),
            _issue(requester, 2, pull_request={"url": "u"}),
        ]

        result = mock_issue_manager.list_issues(include_pull_requests=True)

        assert [r["number"] for r in result] == [1, 2]


class TestBlockedFilter:
    """``blocked`` filters on native dependency links only."""

    def _items(self) -> list[MagicMock]:
        return [
            _mock_item(1, {"issue_dependencies_summary": _summary(2, 2)}),
            _mock_item(2, {"issue_dependencies_summary": None}),
            _mock_item(3, {}),
            _mock_item(4, {"issue_dependencies_summary": _summary(0, 3)}),
            _mock_item(5, {"issue_dependencies_summary": _summary(1, 1)}),
        ]

    def test_blocked_true_returns_only_blocked(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """blocked=True keeps issues with an open blocker."""
        mock_issue_manager._repository.get_issues.return_value = self._items()

        result = mock_issue_manager.list_issues(blocked=True)

        assert [r["number"] for r in result] == [1, 5]

    def test_blocked_false_returns_the_rest(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """blocked=False keeps null/missing summaries and all-closed blockers."""
        mock_issue_manager._repository.get_issues.return_value = self._items()

        result = mock_issue_manager.list_issues(blocked=False)

        assert [r["number"] for r in result] == [2, 3, 4]

    def test_blocked_none_returns_all(self, mock_issue_manager: IssueManager) -> None:
        """The default applies no dependency filter."""
        mock_issue_manager._repository.get_issues.return_value = self._items()

        result = mock_issue_manager.list_issues()

        assert [r["number"] for r in result] == [1, 2, 3, 4, 5]

    def test_blocked_label_is_ignored(self, mock_issue_manager: IssueManager) -> None:
        """A ``blocked`` label without native links does not count as blocked."""
        item = _mock_item(1, {})
        label = MagicMock()
        label.name = "blocked"
        item.labels = [label]
        mock_issue_manager._repository.get_issues.return_value = [item]

        assert not mock_issue_manager.list_issues(blocked=True)
        assert [r["number"] for r in mock_issue_manager.list_issues(blocked=False)] == [
            1
        ]

    def test_filter_applies_before_cap(self, mock_issue_manager: IssueManager) -> None:
        """max_results counts only matching issues."""
        items = [
            _mock_item(1, {}),
            _mock_item(2, {"issue_dependencies_summary": _summary(1, 1)}),
            _mock_item(3, {}),
            _mock_item(4, {"issue_dependencies_summary": _summary(1, 1)}),
            _mock_item(5, {"issue_dependencies_summary": _summary(1, 1)}),
        ]
        mock_issue_manager._repository.get_issues.return_value = items

        result = mock_issue_manager.list_issues(blocked=True, max_results=2)

        assert [r["number"] for r in result] == [2, 4]

    def test_filtered_out_issues_skip_base_branch_parsing(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Only matching issues reach the body-trust / base-branch step."""
        mock_issue_manager._repository.get_issues.return_value = self._items()

        with patch(_PARSE_PATH, return_value=(None, None)) as parse:
            result = mock_issue_manager.list_issues(blocked=True)

        assert len(result) == 2
        assert parse.call_count == 2

    def test_list_issues_forwards_blocked(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """list_issues passes blocked through to the private method."""
        with patch.object(
            mock_issue_manager, "_list_issues_no_error_handling", return_value=[]
        ) as private:
            mock_issue_manager.list_issues(blocked=True)

        assert private.call_args.kwargs["blocked"] is True


def _link_payload(repo: str, number: int, state: str) -> dict[str, Any]:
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


class TestListDependencies:
    """``list_dependencies`` reads the dependency endpoint without fetching the issue."""

    def test_returns_refs_from_one_request(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """One GET per page; each ref keeps its own repo, number and state."""
        requester = _requester()
        requester.requestJsonAndCheck.return_value = (
            {},
            [
                _link_payload("o/r", 3, "open"),
                _link_payload("Other/Repo", 7, "closed"),
            ],
        )
        manager = _with_requester(mock_issue_manager, requester)

        result = manager.list_dependencies("o/r", 5, "blocked_by")

        assert result == [
            DependencyRef("o/r", 3, "open"),
            DependencyRef("Other/Repo", 7, "closed"),
        ]
        requester.requestJsonAndCheck.assert_called_once()
        call = requester.requestJsonAndCheck.call_args
        assert call.args[0] == "GET"
        assert call.args[1].endswith("/repos/o/r/issues/5/dependencies/blocked_by")
        assert call.kwargs["parameters"]["per_page"] == 50
        mock_issue_manager._repository.get_issue.assert_not_called()

    def test_blocking_kind_uses_blocking_endpoint(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """kind="blocking" reads the blocking endpoint."""
        requester = _requester()
        requester.requestJsonAndCheck.return_value = ({}, [])
        manager = _with_requester(mock_issue_manager, requester)

        assert not manager.list_dependencies("o/r", 5, "blocking")
        url = requester.requestJsonAndCheck.call_args.args[1]
        assert url.endswith("/repos/o/r/issues/5/dependencies/blocking")

    def test_invalid_kind_raises(self, mock_issue_manager: IssueManager) -> None:
        """An unknown kind is rejected before any request."""
        requester = _requester()
        manager = _with_requester(mock_issue_manager, requester)

        with pytest.raises(ValueError):
            manager.list_dependencies("o/r", 5, "parent")
        requester.requestJsonAndCheck.assert_not_called()

    def test_invalid_number_raises(self, mock_issue_manager: IssueManager) -> None:
        """A non-positive issue number is rejected before any request."""
        requester = _requester()
        manager = _with_requester(mock_issue_manager, requester)

        with pytest.raises(ValueError):
            manager.list_dependencies("o/r", 0, "blocked_by")
        requester.requestJsonAndCheck.assert_not_called()

    def test_github_exception_propagates(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """Errors reach the caller instead of becoming an empty list."""
        requester = _requester()
        requester.requestJsonAndCheck.side_effect = GithubException(
            404, {"message": "Not Found"}, {}
        )
        manager = _with_requester(mock_issue_manager, requester)

        with pytest.raises(GithubException):
            manager.list_dependencies("o/r", 5, "blocked_by")
