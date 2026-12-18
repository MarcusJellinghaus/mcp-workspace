"""Unit tests for `PRFeedback["commented_reviews"]`: parser, review fetch and collection."""

from typing import Any
from unittest.mock import Mock, patch

import pytest
from github.Requester import Requester

from mcp_workspace.github_operations import _pr_feedback_sources
from mcp_workspace.github_operations._pr_feedback_sources import (
    _parse_commented_reviews,
)
from mcp_workspace.github_operations.pr_manager import PullRequestManager

from ._issue_test_helpers import make_mock_issue


def _review(
    body: Any = "Please rename this.",
    login: str | None = "alice",
    *,
    typename: str | None = None,
    association: Any = "MEMBER",
    submitted_at: Any = "2026-01-02T03:04:05Z",
) -> dict[str, Any]:
    """Build one `reviews(states: [COMMENTED])` node."""
    author: dict[str, Any] | None = None
    if login is not None:
        author = {"login": login}
        if typename is not None:
            author["__typename"] = typename
    return {
        "author": author,
        "authorAssociation": association,
        "body": body,
        "submittedAt": submitted_at,
    }


def _body(reviews: list[Any]) -> dict[str, Any]:
    """Build a GraphQL body whose pullRequest carries commented `reviews`, no threads."""
    pull_request: dict[str, Any] = {
        "reviewThreads": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": [],
        },
        "latestOpinionatedReviews": {"nodes": []},
        "reviews": {"nodes": reviews},
    }
    return {"data": {"repository": {"pullRequest": pull_request}}}


def _manager(post_bodies: list[dict[str, Any]]) -> PullRequestManager:
    """Build a repo_url-mode manager whose GraphQL POSTs return `post_bodies`."""
    manager = PullRequestManager(
        repo_url="https://github.com/test/repo.git", github_token="dummy-token"
    )
    mock_repo = Mock()
    mock_repo.owner.login = "test"
    mock_repo.name = "repo"
    mock_repo.full_name = "test/repo"
    mock_issue = make_mock_issue(7)
    mock_issue.get_comments = Mock(return_value=[])
    mock_repo.get_issue = Mock(return_value=mock_issue)
    manager._repository = mock_repo

    requester = Mock()
    requester.graphql_url = "https://api.github.com/graphql"
    requester.createException = Requester.createException
    bodies = iter(post_bodies)

    def _request(verb: str, url: str, **kwargs: Any) -> tuple[dict[str, Any], Any]:
        if verb == "POST":
            return ({}, next(bodies))
        return ({}, [])

    requester.requestJsonAndCheck = Mock(side_effect=_request)
    manager._github_client._Github__requester = requester  # type: ignore[attr-defined]
    return manager


_ALICE = {
    "author": "alice",
    "body": "Please rename this.",
    "submitted_at": "2026-01-02T03:04:05+00:00",
    "author_association": "MEMBER",
}


class TestParseCommentedReviews:
    """Direct unit tests for `_parse_commented_reviews`."""

    def test_keeps_review_with_body(self) -> None:
        pr_data = {"reviews": {"nodes": [_review()]}}

        assert _parse_commented_reviews(pr_data) == [_ALICE]

    @pytest.mark.parametrize(
        "node",
        [None, _review(""), _review("  \n"), _review(None)],
        ids=["null-node", "empty", "whitespace", "null-body"],
    )
    def test_drops_null_and_empty(self, node: Any) -> None:
        pr_data = {"reviews": {"nodes": [node, _review()]}}

        assert _parse_commented_reviews(pr_data) == [_ALICE]

    def test_keeps_two_reviews_by_same_author(self) -> None:
        pr_data = {"reviews": {"nodes": [_review("first"), _review("second")]}}

        result = _parse_commented_reviews(pr_data)

        assert [r["body"] for r in result] == ["first", "second"]
        assert {r["author"] for r in result} == {"alice"}

    def test_bot_author(self) -> None:
        pr_data = {"reviews": {"nodes": [_review(login="copilot", typename="Bot")]}}

        assert _parse_commented_reviews(pr_data)[0]["author"] == "copilot[bot]"

    @pytest.mark.parametrize(
        "pr_data",
        [{}, {"reviews": None}, {"reviews": {"nodes": None}}],
        ids=["missing", "null", "null-nodes"],
    )
    def test_missing_or_null_reviews_is_empty(self, pr_data: dict[str, Any]) -> None:
        assert _parse_commented_reviews(pr_data) == []


class TestCollectCommentedReviews:
    """The `commented_reviews` key of `get_pr_feedback`."""

    def test_success_has_commented_reviews(self) -> None:
        manager = _manager([_body([_review(), _review("")])])

        feedback = manager.get_pr_feedback(7)

        assert feedback["commented_reviews"] == [_ALICE]
        assert feedback["unavailable"] == {}

    def test_fetch_raising_gives_empty_list(self) -> None:
        manager = _manager([])

        with patch.object(
            _pr_feedback_sources,
            "fetch_review_data",
            side_effect=RuntimeError("boom"),
        ):
            feedback = manager.get_pr_feedback(7)

        assert feedback["commented_reviews"] == []
        assert "threads" in feedback["unavailable"]

    def test_invalid_pr_number_gives_empty_list(self) -> None:
        manager = _manager([])

        feedback = manager.get_pr_feedback(0)

        assert feedback["commented_reviews"] == []
