"""Tests for the issue-PRs lookup used by github_issue_view."""

from typing import Any
from unittest.mock import MagicMock

import pytest
from github import GithubException

from mcp_workspace.github_operations.issues.issue_prs import (
    IssuePR,
    IssuePRs,
    _parse,
    query_issue_prs,
)

THIS_REPO = "owner/repo"
_CREATED = "2026-12-01T10:20:30Z"
_MERGED = "2026-12-02T11:00:00Z"
_CLOSED = "2026-12-03T12:00:00Z"


def _pr_node(  # pylint: disable=too-many-arguments
    number: int,
    *,
    state: str = "OPEN",
    is_draft: bool = False,
    base: str = "main",
    repo: str | None = THIS_REPO,
    login: str | None = "alice",
    typename: str = "User",
    association: str | None = "MEMBER",
) -> dict[str, Any]:
    node: dict[str, Any] = {
        "number": number,
        "state": state,
        "isDraft": is_draft,
        "baseRefName": base,
        "repository": {"nameWithOwner": repo} if repo is not None else None,
        "author": (
            {"__typename": typename, "login": login} if login is not None else None
        ),
        "authorAssociation": association,
    }
    return node


def _issue(
    nodes: list[Any] | None = None,
    *,
    closed: bool = False,
    state_reason: str | None = None,
    closer: Any = None,
    timeline: list[Any] | None = None,
) -> dict[str, Any]:
    if timeline is None:
        timeline = [{"closer": closer}] if closer is not None else []
    return {
        "closed": closed,
        "stateReason": state_reason,
        "closedByPullRequestsReferences": {"nodes": nodes or []},
        "timelineItems": {"nodes": timeline},
    }


class TestParsePRs:
    """PR nodes are turned into IssuePR tuples."""

    def test_states_draft_and_base(self) -> None:
        issue = _issue(
            [
                _pr_node(12),
                _pr_node(13, is_draft=True),
                _pr_node(14, state="MERGED", base="develop"),
                _pr_node(15, state="CLOSED"),
            ]
        )
        result = _parse(issue, THIS_REPO)
        assert result.prs == (
            IssuePR("#12", "open", False, "main", "alice", "MEMBER"),
            IssuePR("#13", "open", True, "main", "alice", "MEMBER"),
            IssuePR("#14", "merged", False, "develop", "alice", "MEMBER"),
            IssuePR("#15", "closed", False, "main", "alice", "MEMBER"),
        )

    def test_repo_name_case_differs_is_this_repo(self) -> None:
        result = _parse(_issue([_pr_node(7, repo="Owner/Repo")]), THIS_REPO)
        assert result.prs[0].ref == "#7"
        assert result.prs[0].association == "MEMBER"

    def test_other_repo_ref_and_no_association(self) -> None:
        result = _parse(
            _issue([_pr_node(3, repo="o/r", association="OWNER")]), THIS_REPO
        )
        assert result.prs[0].ref == "o/r#3"
        assert result.prs[0].association is None

    def test_bot_author_mapped(self) -> None:
        result = _parse(
            _issue([_pr_node(1, login="dependabot", typename="Bot")]), THIS_REPO
        )
        assert result.prs[0].author == "dependabot[bot]"

    def test_null_author_is_empty(self) -> None:
        result = _parse(_issue([_pr_node(1, login=None)]), THIS_REPO)
        assert result.prs[0].author == ""

    def test_non_string_association_is_none(self) -> None:
        result = _parse(_issue([_pr_node(1, association=None)]), THIS_REPO)
        assert result.prs[0].association is None

    def test_ordering(self) -> None:
        issue = _issue(
            [
                _pr_node(5, repo="z/z"),
                _pr_node(20),
                _pr_node(9, repo="A/b"),
                _pr_node(3, repo="z/z"),
                _pr_node(4),
            ]
        )
        refs = [pr.ref for pr in _parse(issue, THIS_REPO).prs]
        assert refs == ["#4", "#20", "A/b#9", "z/z#3", "z/z#5"]

    def test_null_node_and_node_without_repository_skipped(self) -> None:
        no_name = _pr_node(2)
        no_name["repository"] = {"nameWithOwner": None}
        issue = _issue([None, _pr_node(1, repo=None), no_name, _pr_node(3)])
        refs = [pr.ref for pr in _parse(issue, THIS_REPO).prs]
        assert refs == ["#3"]

    def test_missing_fields_tolerated(self) -> None:
        result = _parse(
            {"closedByPullRequestsReferences": None, "timelineItems": None},
            THIS_REPO,
        )
        assert result == IssuePRs()

    @pytest.mark.parametrize(
        ("times", "expected"),
        [
            (
                {"createdAt": _CREATED, "mergedAt": None, "closedAt": None},
                (_CREATED, None, None),
            ),
            (
                {"createdAt": _CREATED, "mergedAt": _MERGED, "closedAt": _MERGED},
                (_CREATED, _MERGED, _MERGED),
            ),
            (
                {"createdAt": _CREATED, "mergedAt": None, "closedAt": _CLOSED},
                (_CREATED, None, _CLOSED),
            ),
            ({}, (None, None, None)),
        ],
        ids=["open", "merged", "closed", "keys-missing"],
    )
    def test_times(
        self, times: dict[str, Any], expected: tuple[str | None, ...]
    ) -> None:
        node = _pr_node(12)
        node |= times
        pr = _parse(_issue([node]), THIS_REPO).prs[0]
        assert (pr.created_at, pr.merged_at, pr.closed_at) == expected


class TestParseCloser:
    """The last ClosedEvent's closer becomes a short reference."""

    def test_pr_this_repo(self) -> None:
        closer = {
            "__typename": "PullRequest",
            "number": 14,
            "repository": {"nameWithOwner": THIS_REPO},
        }
        assert _parse(_issue(closer=closer), THIS_REPO).closer == "PR #14"

    def test_pr_other_repo(self) -> None:
        closer = {
            "__typename": "PullRequest",
            "number": 3,
            "repository": {"nameWithOwner": "o/r"},
        }
        assert _parse(_issue(closer=closer), THIS_REPO).closer == "PR o/r#3"

    def test_commit_this_repo_cut_to_seven(self) -> None:
        closer = {
            "__typename": "Commit",
            "abbreviatedOid": "abc1234def",
            "repository": {"nameWithOwner": THIS_REPO},
        }
        assert _parse(_issue(closer=closer), THIS_REPO).closer == "commit abc1234"

    def test_commit_other_repo(self) -> None:
        closer = {
            "__typename": "Commit",
            "abbreviatedOid": "abc1234",
            "repository": {"nameWithOwner": "o/r"},
        }
        assert _parse(_issue(closer=closer), THIS_REPO).closer == "commit o/r@abc1234"

    def test_last_timeline_node_used(self) -> None:
        first = {
            "closer": {
                "__typename": "PullRequest",
                "number": 1,
                "repository": {"nameWithOwner": THIS_REPO},
            }
        }
        last = {
            "closer": {
                "__typename": "PullRequest",
                "number": 2,
                "repository": {"nameWithOwner": THIS_REPO},
            }
        }
        result = _parse(_issue(timeline=[first, last]), THIS_REPO)
        assert result.closer == "PR #2"

    def test_null_closer(self) -> None:
        issue = _issue(timeline=[{"closer": None}])
        assert _parse(issue, THIS_REPO).closer is None

    def test_no_timeline_nodes(self) -> None:
        assert _parse(_issue(timeline=[]), THIS_REPO).closer is None

    def test_null_timeline_node(self) -> None:
        assert _parse(_issue(timeline=[None]), THIS_REPO).closer is None

    def test_other_typename(self) -> None:
        closer = {"__typename": "ProjectV2"}
        assert _parse(_issue(closer=closer), THIS_REPO).closer is None

    def test_pr_closer_null_repository(self) -> None:
        closer = {"__typename": "PullRequest", "number": 1, "repository": None}
        assert _parse(_issue(closer=closer), THIS_REPO).closer is None

    def test_pr_closer_null_name(self) -> None:
        closer = {
            "__typename": "PullRequest",
            "number": 1,
            "repository": {"nameWithOwner": None},
        }
        assert _parse(_issue(closer=closer), THIS_REPO).closer is None

    def test_commit_closer_null_repository(self) -> None:
        closer = {
            "__typename": "Commit",
            "abbreviatedOid": "abc1234",
            "repository": None,
        }
        assert _parse(_issue(closer=closer), THIS_REPO).closer is None

    def test_commit_closer_null_name(self) -> None:
        closer = {
            "__typename": "Commit",
            "abbreviatedOid": "abc1234",
            "repository": {"nameWithOwner": None},
        }
        assert _parse(_issue(closer=closer), THIS_REPO).closer is None

    def test_closed_and_state_reason_passed_through(self) -> None:
        result = _parse(_issue(closed=True, state_reason="NOT_PLANNED"), THIS_REPO)
        assert result.closed is True
        assert result.state_reason == "NOT_PLANNED"

    def test_open_issue_defaults(self) -> None:
        result = _parse(_issue(), THIS_REPO)
        assert result.closed is False
        assert result.state_reason is None
        assert result.closer is None


def _manager(body: Any) -> MagicMock:
    manager = MagicMock()
    manager._get_repository.return_value.full_name = THIS_REPO
    manager._get_repository.return_value.name = "repo"
    manager._get_repository.return_value.owner.login = "owner"
    requester = manager._github_client._Github__requester
    requester.requestJsonAndCheck.return_value = ({}, body)
    return manager


class TestQueryIssuePRs:
    """query_issue_prs sends one POST and maps every failure to None."""

    def test_success(self) -> None:
        body = {"data": {"repository": {"issue": _issue([_pr_node(12)])}}}
        manager = _manager(body)
        result = query_issue_prs(manager, 42)
        assert result == IssuePRs(
            prs=(IssuePR("#12", "open", False, "main", "alice", "MEMBER"),)
        )
        requester = manager._github_client._Github__requester
        requester.requestJsonAndCheck.assert_called_once()
        args, kwargs = requester.requestJsonAndCheck.call_args
        assert args == ("POST", requester.graphql_url)
        payload = kwargs["input"]
        assert "includeClosedPrs: true" in payload["query"]
        for field in ("createdAt", "mergedAt", "closedAt"):
            assert field in payload["query"]
        assert payload["variables"] == {
            "owner": "owner",
            "repo": "repo",
            "issueNumber": 42,
        }

    def test_partial_response_keeps_remaining_prs(self) -> None:
        body = {
            "data": {"repository": {"issue": _issue([None, _pr_node(12)])}},
            "errors": [{"type": "FORBIDDEN", "path": ["repository", "issue", "x"]}],
        }
        result = query_issue_prs(_manager(body), 42)
        assert result is not None
        assert [pr.ref for pr in result.prs] == ["#12"]

    def test_issue_null_without_errors(self) -> None:
        body = {"data": {"repository": {"issue": None}}}
        assert query_issue_prs(_manager(body), 42) == IssuePRs()

    def test_issue_null_with_not_found_at_issue_path(self) -> None:
        body = {
            "data": {"repository": {"issue": None}},
            "errors": [{"type": "NOT_FOUND", "path": ["repository", "issue"]}],
        }
        assert query_issue_prs(_manager(body), 42) == IssuePRs()

    def test_issue_null_with_forbidden_error(self) -> None:
        body = {
            "data": {"repository": {"issue": None}},
            "errors": [{"type": "FORBIDDEN", "path": ["repository", "issue"]}],
        }
        assert query_issue_prs(_manager(body), 42) is None

    def test_issue_null_with_not_found_at_other_path(self) -> None:
        body = {
            "data": {"repository": {"issue": None}},
            "errors": [{"type": "NOT_FOUND", "path": ["repository"]}],
        }
        assert query_issue_prs(_manager(body), 42) is None

    def test_errors_without_data(self) -> None:
        body = {"errors": [{"type": "INTERNAL", "message": "boom"}]}
        assert query_issue_prs(_manager(body), 42) is None

    def test_repository_null(self) -> None:
        body = {"data": {"repository": None}}
        assert query_issue_prs(_manager(body), 42) is None

    def test_no_repository(self) -> None:
        manager = _manager({})
        manager._get_repository.return_value = None
        assert query_issue_prs(manager, 42) is None

    def test_request_raises(self) -> None:
        manager = _manager({})
        requester = manager._github_client._Github__requester
        requester.requestJsonAndCheck.side_effect = GithubException(
            403, {"message": "rate limit"}, None
        )
        assert query_issue_prs(manager, 42) is None
