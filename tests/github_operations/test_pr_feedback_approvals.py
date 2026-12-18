"""Unit tests for `PRFeedback["approvals"]`: parser, review fetch and collection.

Unit only: one token cannot approve its own PR, so no integration test can
produce an APPROVED review.
"""

from typing import Any
from unittest.mock import Mock, patch

import pytest
from github.Requester import Requester

from mcp_workspace.github_operations import _pr_feedback_sources
from mcp_workspace.github_operations._pr_feedback_sources import (
    _parse_approvals,
    fetch_review_data,
)
from mcp_workspace.github_operations.pr_manager import PullRequestManager

from ._issue_test_helpers import make_mock_issue

_SLEEP = "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"


def _review(
    state: str,
    login: str | None = "alice",
    *,
    typename: str | None = None,
    association: Any = "MEMBER",
    submitted_at: Any = "2026-01-02T03:04:05Z",
) -> dict[str, Any]:
    """Build one latestOpinionatedReviews node."""
    author: dict[str, Any] | None = None
    if login is not None:
        author = {"login": login}
        if typename is not None:
            author["__typename"] = typename
    return {
        "state": state,
        "author": author,
        "authorAssociation": association,
        "body": "text",
        "submittedAt": submitted_at,
    }


def _body(
    reviews: Any,
    *,
    has_next_page: bool = False,
    end_cursor: str | None = None,
    omit_reviews: bool = False,
) -> dict[str, Any]:
    """Build a GraphQL body whose pullRequest carries `reviews` and no threads."""
    pull_request: dict[str, Any] = {
        "reviewThreads": {
            "pageInfo": {"hasNextPage": has_next_page, "endCursor": end_cursor},
            "nodes": [],
        }
    }
    if not omit_reviews:
        pull_request["latestOpinionatedReviews"] = (
            None if reviews is None else {"nodes": reviews}
        )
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


class TestParseApprovals:
    """Direct unit tests for `_parse_approvals`."""

    def test_keeps_only_approved_nodes(self) -> None:
        pr_data = {
            "latestOpinionatedReviews": {
                "nodes": [
                    _review("CHANGES_REQUESTED", "bob"),
                    None,
                    _review("APPROVED", "alice"),
                    _review("COMMENTED", "carol"),
                ]
            }
        }

        assert _parse_approvals(pr_data) == [
            {
                "author": "alice",
                "submitted_at": "2026-01-02T03:04:05+00:00",
                "author_association": "MEMBER",
            }
        ]

    @pytest.mark.parametrize(
        ("login", "typename", "expected"),
        [
            ("renovate", "Bot", "renovate[bot]"),
            ("alice", "User", "alice"),
            (None, None, ""),
        ],
        ids=["bot", "user", "null-author"],
    )
    def test_author(
        self, login: str | None, typename: str | None, expected: str
    ) -> None:
        pr_data = {
            "latestOpinionatedReviews": {
                "nodes": [_review("APPROVED", login, typename=typename)]
            }
        }

        result = _parse_approvals(pr_data)

        assert result is not None
        assert result[0]["author"] == expected

    def test_non_string_association_normalized_to_none(self) -> None:
        pr_data = {
            "latestOpinionatedReviews": {
                "nodes": [_review("APPROVED", association=123)]
            }
        }

        result = _parse_approvals(pr_data)

        assert result is not None
        assert result[0]["author_association"] is None

    @pytest.mark.parametrize("raw", ["not-a-date", None])
    def test_bad_or_missing_submitted_at_gives_none(self, raw: Any) -> None:
        pr_data = {
            "latestOpinionatedReviews": {
                "nodes": [_review("APPROVED", submitted_at=raw)]
            }
        }

        result = _parse_approvals(pr_data)

        assert result is not None
        assert result[0]["submitted_at"] is None

    @pytest.mark.parametrize(
        "pr_data",
        [{}, {"latestOpinionatedReviews": None}],
        ids=["missing", "null"],
    )
    def test_missing_or_null_reviews_is_unknown(self, pr_data: dict[str, Any]) -> None:
        assert _parse_approvals(pr_data) is None

    def test_no_approved_nodes_is_empty_list(self) -> None:
        pr_data = {
            "latestOpinionatedReviews": {
                "nodes": [_review("CHANGES_REQUESTED"), _review("COMMENTED")]
            }
        }

        assert _parse_approvals(pr_data) == []


class TestFetchReviewDataApprovals:
    """The approvals element of `fetch_review_data`'s 6-tuple."""

    def test_approvals_from_page_one_only(self) -> None:
        manager = _manager(
            [
                _body(
                    [_review("APPROVED", "alice")], has_next_page=True, end_cursor="c1"
                ),
                _body([_review("APPROVED", "mallory")]),
            ]
        )

        _, _, _, _, approvals, error = fetch_review_data(manager, 7)

        assert error is None
        assert approvals is not None
        assert [a["author"] for a in approvals] == ["alice"]

    def test_null_pull_request_gives_none(self) -> None:
        null_body = {"data": {"repository": {"pullRequest": None}}}
        manager = _manager([null_body] * 3)

        with patch(_SLEEP):
            threads, resolved, changes, commented, approvals, error = fetch_review_data(
                manager, 7
            )

        assert (threads, resolved, changes, commented, approvals) == (
            [],
            0,
            [],
            [],
            None,
        )
        assert error is not None


class TestCollectApprovals:
    """The optional `approvals` key of `get_pr_feedback`."""

    def test_success_has_approvals(self) -> None:
        manager = _manager([_body([_review("APPROVED", "alice")])])

        feedback = manager.get_pr_feedback(7)

        assert feedback["approvals"] == [
            {
                "author": "alice",
                "submitted_at": "2026-01-02T03:04:05+00:00",
                "author_association": "MEMBER",
            }
        ]

    def test_no_approvals_is_empty_list(self) -> None:
        manager = _manager([_body([_review("CHANGES_REQUESTED")])])

        feedback = manager.get_pr_feedback(7)

        assert feedback.get("approvals") == []

    def test_fetch_raising_leaves_key_out(self) -> None:
        manager = _manager([])

        with patch.object(
            _pr_feedback_sources,
            "fetch_review_data",
            side_effect=RuntimeError("boom"),
        ):
            feedback = manager.get_pr_feedback(7)

        assert "threads" in feedback["unavailable"]
        assert "approvals" not in feedback

    def test_null_pull_request_leaves_key_out(self) -> None:
        null_body = {"data": {"repository": {"pullRequest": None}}}
        manager = _manager([null_body] * 3)

        with patch(_SLEEP):
            feedback = manager.get_pr_feedback(7)

        assert "threads" in feedback["unavailable"]
        assert "approvals" not in feedback

    def test_partial_page_with_null_reviews_leaves_key_out(self) -> None:
        body = _body(None)
        body["errors"] = [
            {"message": "Something went wrong", "path": ["latestOpinionatedReviews"]}
        ]
        manager = _manager([body])

        feedback = manager.get_pr_feedback(7)

        assert "threads" in feedback["unavailable"]
        assert "approvals" not in feedback

    def test_invalid_pr_number_leaves_key_out(self) -> None:
        manager = _manager([])

        feedback = manager.get_pr_feedback(0)

        assert "approvals" not in feedback
