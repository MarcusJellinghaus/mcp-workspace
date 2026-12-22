"""Tests for the combined GraphQL reads used by the issue tools."""

from typing import Any
from unittest.mock import MagicMock

import requests
from github import GithubException

from mcp_workspace.github_operations.issues.graphql_reads import (
    IssueLinks,
    query_issue_links,
)
from mcp_workspace.github_operations.issues.issue_prs import IssuePR, IssuePRs
from mcp_workspace.github_operations.issues.types import DependencyRef

THIS_REPO = "owner/repo"


def _manager(body: Any) -> MagicMock:
    manager = MagicMock()
    manager._get_repository.return_value.full_name = THIS_REPO
    manager._get_repository.return_value.name = "repo"
    manager._get_repository.return_value.owner.login = "owner"
    requester = manager._github_client._Github__requester
    requester.requestJsonAndCheck.return_value = ({}, body)
    return manager


def _requester(manager: MagicMock) -> MagicMock:
    requester: MagicMock = manager._github_client._Github__requester
    return requester


def _ref_node(number: int, state: str = "OPEN", repo: str = THIS_REPO) -> Any:
    return {"number": number, "state": state, "repository": {"nameWithOwner": repo}}


def _issue(**overrides: Any) -> dict[str, Any]:
    issue: dict[str, Any] = {
        "closed": False,
        "stateReason": None,
        "closedByPullRequestsReferences": {
            "nodes": [
                {
                    "number": 12,
                    "state": "OPEN",
                    "isDraft": False,
                    "baseRefName": "main",
                    "repository": {"nameWithOwner": THIS_REPO},
                    "author": {"__typename": "User", "login": "alice"},
                    "authorAssociation": "MEMBER",
                }
            ]
        },
        "timelineItems": {"nodes": []},
        "linkedBranches": {
            "nodes": [{"ref": {"name": "511-fix"}}, {"ref": {"name": "511-alt"}}]
        },
        "blockedBy": {"nodes": [_ref_node(3, "OPEN"), _ref_node(9, "CLOSED", "o/r")]},
        "blocking": {"nodes": [_ref_node(20, "CLOSED")]},
    }
    issue.update(overrides)
    return issue


def _body(issue: Any, errors: list[Any] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"data": {"repository": {"issue": issue}}}
    if errors is not None:
        body["errors"] = errors
    return body


class TestQueryIssueLinks:
    """query_issue_links sends one POST and parses every part on its own."""

    def test_full_answer(self) -> None:
        manager = _manager(_body(_issue()))
        result = query_issue_links(manager, 42)
        assert result == IssueLinks(
            issue_prs=IssuePRs(
                prs=(IssuePR("#12", "open", False, "main", "alice", "MEMBER"),)
            ),
            linked_branches=["511-fix", "511-alt"],
            blocked_by=[
                DependencyRef(THIS_REPO, 3, "open"),
                DependencyRef("o/r", 9, "closed"),
            ],
            blocking=[DependencyRef(THIS_REPO, 20, "closed")],
            rate_limited=False,
        )
        requester = _requester(manager)
        requester.requestJsonAndCheck.assert_called_once()
        args, kwargs = requester.requestJsonAndCheck.call_args
        assert args == ("POST", requester.graphql_url)
        assert kwargs["input"]["variables"] == {
            "owner": "owner",
            "repo": "repo",
            "issueNumber": 42,
        }

    def test_query_orders_dependencies_oldest_first(self) -> None:
        manager = _manager(_body(_issue()))
        query_issue_links(manager, 42)
        query = _requester(manager).requestJsonAndCheck.call_args.kwargs["input"][
            "query"
        ]
        order = "orderBy: {field: DEPENDENCY_ADDED_AT, direction: ASC}"
        assert f"blockedBy(first: 100, {order})" in query
        assert f"blocking(first: 100, {order})" in query
        assert "includeClosedPrs: true" in query
        assert "linkedBranches(first: 100)" in query
        assert "@include" not in query

    def test_partial_answer_blocked_by_null(self) -> None:
        body = _body(
            _issue(blockedBy=None),
            errors=[
                {"type": "FORBIDDEN", "path": ["repository", "issue", "blockedBy"]}
            ],
        )
        result = query_issue_links(_manager(body), 42)
        assert result.blocked_by is None
        assert result.issue_prs is not None
        assert result.linked_branches == ["511-fix", "511-alt"]
        assert result.blocking == [DependencyRef(THIS_REPO, 20, "closed")]
        assert result.rate_limited is False

    def test_null_parts_are_unknown(self) -> None:
        body = _body(_issue(linkedBranches=None, blocking=None))
        result = query_issue_links(_manager(body), 42)
        assert result.linked_branches is None
        assert result.blocking is None
        assert result.blocked_by is not None

    def test_null_node_in_blocking_skipped(self) -> None:
        body = _body(_issue(blocking={"nodes": [None, _ref_node(5)]}))
        result = query_issue_links(_manager(body), 42)
        assert result.blocking == [DependencyRef(THIS_REPO, 5, "open")]

    def test_null_branch_nodes_skipped(self) -> None:
        branches = {"nodes": [None, {"ref": None}, {"ref": {"name": "keep"}}]}
        body = _body(_issue(linkedBranches=branches))
        assert query_issue_links(_manager(body), 42).linked_branches == ["keep"]

    def test_schema_error_without_data(self) -> None:
        body = {"errors": [{"message": "Field 'x' doesn't exist"}]}
        assert query_issue_links(_manager(body), 42) == IssueLinks()

    def test_graphql_rate_limited(self) -> None:
        body = {"data": None, "errors": [{"type": "RATE_LIMITED", "message": "x"}]}
        assert query_issue_links(_manager(body), 42) == IssueLinks(rate_limited=True)

    def test_http_rate_limit(self) -> None:
        manager = _manager({})
        _requester(manager).requestJsonAndCheck.side_effect = GithubException(
            403, {"message": "rate limit"}, {"X-RateLimit-Remaining": "0"}
        )
        assert query_issue_links(manager, 42) == IssueLinks(rate_limited=True)

    def test_other_http_error_not_rate_limited(self) -> None:
        manager = _manager({})
        _requester(manager).requestJsonAndCheck.side_effect = GithubException(
            404, {"message": "Not Found"}, None
        )
        assert query_issue_links(manager, 42) == IssueLinks()

    def test_connection_error(self) -> None:
        manager = _manager({})
        _requester(manager).requestJsonAndCheck.side_effect = requests.ConnectionError(
            "down"
        )
        result = query_issue_links(manager, 42)
        assert result == IssueLinks()
        assert result.rate_limited is False

    def test_pr_number(self) -> None:
        body = _body(
            None, errors=[{"type": "NOT_FOUND", "path": ["repository", "issue"]}]
        )
        assert query_issue_links(_manager(body), 42) == IssueLinks(issue_prs=IssuePRs())

    def test_null_issue_with_other_error(self) -> None:
        body = _body(
            None, errors=[{"type": "FORBIDDEN", "path": ["repository", "issue"]}]
        )
        assert query_issue_links(_manager(body), 42) == IssueLinks()

    def test_repository_null(self) -> None:
        body = {"data": {"repository": None}}
        assert query_issue_links(_manager(body), 42) == IssueLinks()

    def test_no_repository_sends_no_request(self) -> None:
        manager = _manager({})
        manager._get_repository.return_value = None
        assert query_issue_links(manager, 42) == IssueLinks()
        _requester(manager).requestJsonAndCheck.assert_not_called()
