"""Unit tests for PullRequestManager.get_pr_feedback() and mergeable_state field."""

import logging
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, Mock, patch

import git
import pytest
from github.GithubException import GithubException, UnknownObjectException
from github.Requester import Requester
from requests.exceptions import RetryError

from mcp_workspace.checks.pr_feedback import collect_pr_feedback
from mcp_workspace.github_operations import IssueIdentityMismatchError
from mcp_workspace.github_operations._pr_feedback_sources import (
    _MAX_REVIEW_THREAD_PAGES,
    _has_permanent_error,
    _parse_changes_requested,
    _parse_submitted_at,
    _parse_thread_nodes,
    _request_review_page,
    alert_skip_status,
    fetch_code_scanning_alerts,
    fetch_conversation_comments,
)
from mcp_workspace.github_operations.exception_renderer import (
    render_exception_for_display,
)
from mcp_workspace.github_operations.pr_manager import PullRequestManager

from ._issue_test_helpers import make_mock_issue
from .conftest import make_retry_error

# An empty-but-valid GraphQL body used as the default POST response. It must
# resolve data.repository.pullRequest to a dict: a null pullRequest is exactly
# the retry trigger, so a thinner default would make every test that omits
# graphql_response run 3 attempts and sleep for real.
_EMPTY_REVIEW_DATA: dict[str, Any] = {
    "data": {
        "repository": {
            "pullRequest": {
                "reviewThreads": {"nodes": []},
                "latestOpinionatedReviews": {"nodes": []},
            }
        }
    }
}


def _null_pr_body(*errors: dict[str, Any]) -> dict[str, Any]:
    """Build a GraphQL body with a null pullRequest plus optional errors."""
    body: dict[str, Any] = {"data": {"repository": {"pullRequest": None}}}
    if errors:
        body["errors"] = list(errors)
    return body


def _post_call_count(manager: PullRequestManager) -> int:
    """Count GraphQL (POST) calls made through the mocked requester."""
    requester = manager._github_client._Github__requester  # type: ignore[attr-defined]
    return sum(
        1 for c in requester.requestJsonAndCheck.call_args_list if c.args[0] == "POST"
    )


def _review_threads_page(
    page_num: int,
    *,
    has_next_page: bool,
    end_cursor: Any = None,
    omit_page_info: bool = False,
    reviews: Any = None,
) -> dict[str, Any]:
    """Build a reviewThreads page body: 1 unresolved + 1 resolved thread.

    `reviews` populates `latestOpinionatedReviews` (only meaningful for page
    1, where `fetch_review_data` reads it); omitted (None) elsewhere.
    """
    review_threads: dict[str, Any] = {
        "nodes": [
            {
                "id": f"THREAD_{page_num}_UNRESOLVED",
                "isResolved": False,
                "comments": {
                    "nodes": [
                        {
                            "author": {"login": f"user{page_num}"},
                            "body": f"issue on page {page_num}",
                            "path": "src/foo.py",
                            "line": page_num,
                            "diffHunk": "@@ ... @@",
                            "databaseId": page_num * 100,
                        }
                    ]
                },
            },
            {
                "id": f"THREAD_{page_num}_RESOLVED",
                "isResolved": True,
                "comments": {"nodes": []},
            },
        ]
    }
    if not omit_page_info:
        review_threads["pageInfo"] = {
            "hasNextPage": has_next_page,
            "endCursor": end_cursor,
        }
    pull_request: dict[str, Any] = {"reviewThreads": review_threads}
    if reviews is not None:
        pull_request["latestOpinionatedReviews"] = {"nodes": reviews}
    return {"data": {"repository": {"pullRequest": pull_request}}}


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ({"errors": [{"message": "Field 'x' doesn't exist"}]}, True),  # no data key
        ({"data": None, "errors": [{"message": "timeout"}]}, False),  # data: null
    ],
)
def test_has_permanent_error_keys_on_data_presence(
    result: dict[str, Any], expected: bool
) -> None:
    """Errors without a `data` key are permanent; `data: null` is retryable."""
    assert _has_permanent_error(result) is expected


def _mock_requester(body: Any = None, *, bodies: Any = None) -> Mock:
    """Build a mock Requester for direct `_request_review_page` tests.

    `body` is returned for every call (reused across retries with an
    unchanging response); `bodies` supplies one body per successive call
    (for a response that changes between attempts).
    """
    requester = Mock()
    requester.graphql_url = "https://api.github.com/graphql"
    requester.createException = Requester.createException
    if bodies is not None:
        bodies_iter = iter(bodies)
        requester.requestJsonAndCheck = Mock(
            side_effect=lambda *a, **k: ({}, next(bodies_iter))
        )
    else:
        requester.requestJsonAndCheck = Mock(return_value=({}, body))
    return requester


class TestRequestReviewPage:
    """Direct unit tests for `_request_review_page`."""

    def test_success_first_attempt(self) -> None:
        """Success on the first attempt → no sleep, pr_data populated, no error."""
        requester = _mock_requester({"data": {"repository": {"pullRequest": {"a": 1}}}})

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            _, pr_data, error = _request_review_page(requester, "query", {})

        assert pr_data == {"a": 1}
        assert error is None
        sleep.assert_not_called()
        assert requester.requestJsonAndCheck.call_count == 1

    def test_retry_then_success(self) -> None:
        """Null pullRequest + non-permanent error, then success → one retry."""
        requester = _mock_requester(
            bodies=[
                _null_pr_body({"message": "Could not resolve to a PullRequest"}),
                {"data": {"repository": {"pullRequest": {"a": 1}}}},
            ]
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            _, pr_data, error = _request_review_page(requester, "query", {})

        assert pr_data == {"a": 1}
        assert error is None
        assert sleep.call_count == 1
        assert requester.requestJsonAndCheck.call_count == 2

    def test_retry_exhausted_synthesizes_status_200_error(self) -> None:
        """Persisting null pullRequest, no errors → 3 attempts, synthesized 200."""
        requester = _mock_requester(_null_pr_body())

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            _, pr_data, error = _request_review_page(requester, "query", {})

        assert pr_data is None
        assert sleep.call_count == 2
        assert requester.requestJsonAndCheck.call_count == 3
        assert isinstance(error, GithubException)
        assert error.status == 200

    def test_permanent_error_not_retried(self) -> None:
        """A permanent error type (FORBIDDEN) → 1 attempt, no sleep."""
        requester = _mock_requester(
            _null_pr_body({"type": "FORBIDDEN", "message": "Resource not accessible"})
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            _, pr_data, error = _request_review_page(requester, "query", {})

        assert pr_data is None
        sleep.assert_not_called()
        assert requester.requestJsonAndCheck.call_count == 1
        assert isinstance(error, GithubException)

    def test_single_not_found_yields_unknown_object_exception(self) -> None:
        """A lone NOT_FOUND error → UnknownObjectException, status 404."""
        requester = _mock_requester(
            _null_pr_body(
                {"type": "NOT_FOUND", "message": "Could not resolve to a PullRequest"}
            )
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            _, pr_data, error = _request_review_page(requester, "query", {})

        assert pr_data is None
        assert sleep.call_count == 2
        assert requester.requestJsonAndCheck.call_count == 3
        assert isinstance(error, UnknownObjectException)
        assert error.status == 404

    def test_two_errors_yield_plain_github_exception(self) -> None:
        """Two errors in one response → plain GithubException, status 400."""
        requester = _mock_requester(
            _null_pr_body(
                {"type": "NOT_FOUND", "message": "first"},
                {"type": "NOT_FOUND", "message": "second"},
            )
        )

        with patch("mcp_workspace.github_operations._pr_feedback_sources.time.sleep"):
            _, pr_data, error = _request_review_page(requester, "query", {})

        assert pr_data is None
        assert type(error) is GithubException  # pylint: disable=unidiomatic-typecheck
        assert error.status == 400


class TestParseChangesRequested:
    """Direct unit tests for `_parse_changes_requested` and `_parse_submitted_at`."""

    def test_two_reviewers_both_kept_as_separate_entries(self) -> None:
        """Two CHANGES_REQUESTED nodes from different reviewers -> two entries.

        Documents that reduction to one entry per reviewer is GitHub's job
        (via `latestOpinionatedReviews`), not new code here.
        """
        pr_data = {
            "latestOpinionatedReviews": {
                "nodes": [
                    {
                        "state": "CHANGES_REQUESTED",
                        "author": {"login": "alice"},
                        "body": "fix a",
                        "submittedAt": None,
                    },
                    {
                        "state": "CHANGES_REQUESTED",
                        "author": {"login": "bob"},
                        "body": "fix b",
                        "submittedAt": None,
                    },
                ]
            }
        }

        result = _parse_changes_requested(pr_data)

        assert len(result) == 2
        assert {entry["author"] for entry in result} == {"alice", "bob"}

    def test_null_author_entries_both_kept_with_empty_string(self) -> None:
        """Two null-author entries are both kept — no accidental de-duplication."""
        pr_data = {
            "latestOpinionatedReviews": {
                "nodes": [
                    {
                        "state": "CHANGES_REQUESTED",
                        "author": None,
                        "body": "fix a",
                        "submittedAt": None,
                    },
                    {
                        "state": "CHANGES_REQUESTED",
                        "author": None,
                        "body": "fix b",
                        "submittedAt": None,
                    },
                ]
            }
        }

        result = _parse_changes_requested(pr_data)

        assert len(result) == 2
        assert result[0]["author"] == ""
        assert result[1]["author"] == ""

    def test_submitted_at_none_returns_none(self) -> None:
        """A missing submittedAt gives None, no debug log."""
        assert _parse_submitted_at(None) is None

    def test_submitted_at_unparseable_returns_none_and_logs_debug(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An unparseable submittedAt gives None and emits a DEBUG log line."""
        with caplog.at_level(
            logging.DEBUG,
            logger="mcp_workspace.github_operations._pr_feedback_sources",
        ):
            result = _parse_submitted_at("not-a-date")

        assert result is None
        assert "unparseable submittedAt" in caplog.text


class TestParseThreadNodes:
    """Direct unit tests for `_parse_thread_nodes`."""

    def test_resolved_and_unresolved_counted_separately(self) -> None:
        """One resolved + one unresolved node -> 1 thread, resolved_count 1."""
        pr_data = _review_threads_page(1, has_next_page=False)["data"]["repository"][
            "pullRequest"
        ]

        threads, resolved_count = _parse_thread_nodes(pr_data)

        assert len(threads) == 1
        assert threads[0]["thread_id"] == "THREAD_1_UNRESOLVED"
        assert resolved_count == 1

    def test_missing_review_threads_returns_empty(self) -> None:
        """No reviewThreads key -> ([], 0), not a KeyError."""
        threads, resolved_count = _parse_thread_nodes({})

        assert threads == []
        assert resolved_count == 0


@pytest.mark.parametrize(
    ("author", "expected"),
    [
        ({"__typename": "Bot", "login": "x"}, "x[bot]"),
        ({"__typename": "User", "login": "x"}, "x"),
        ({"login": "x"}, "x"),
        (None, ""),
    ],
    ids=["bot", "user", "no-typename", "null-author"],
)
def test_parsers_report_bot_authors_with_suffix(
    author: dict[str, Any] | None, expected: str
) -> None:
    """Both parsers report a Bot author as ``<slug>[bot]``; others unchanged."""
    pr_data: dict[str, Any] = {
        "reviewThreads": {
            "nodes": [
                {
                    "id": "T",
                    "isResolved": False,
                    "comments": {"nodes": [{"author": author, "body": "b"}]},
                }
            ]
        },
        "latestOpinionatedReviews": {
            "nodes": [{"state": "CHANGES_REQUESTED", "author": author, "body": "b"}]
        },
    }

    assert _parse_thread_nodes(pr_data)[0][0]["author"] == expected
    assert _parse_changes_requested(pr_data)[0]["author"] == expected


class TestGetPRFeedback:
    """Tests for PullRequestManager.get_pr_feedback() method."""

    @pytest.fixture
    def mock_manager(self) -> PullRequestManager:
        """Create a PullRequestManager in repo_url mode (no git repo needed)."""
        return PullRequestManager(
            repo_url="https://github.com/test/repo.git", github_token="dummy-token"
        )

    def _setup_mocks(
        self,
        manager: PullRequestManager,
        graphql_response: Any = None,
        graphql_responses: Any = None,
        graphql_raises: Any = None,
        comments: Any = None,
        comments_raises: Any = None,
        alerts_response: Any = None,
        alerts_raises: Any = None,
    ) -> Mock:
        """Set up requester and repository mocks on manager.

        Both review data and code-scanning alerts now go through
        `requestJsonAndCheck`, so the single mock dispatches on the verb:
        GraphQL is the only POST, alerts the only GET.

        `graphql_responses` supplies one body per successive POST (retry tests);
        `graphql_response` supplies one body for every POST. `graphql_raises`
        means an HTTP-level failure of the GraphQL request.

        Returns the mocked repository for additional configuration.
        """
        mock_repo = Mock()
        mock_repo.owner.login = "test"
        mock_repo.name = "repo"
        mock_repo.full_name = "test/repo"
        manager._repository = mock_repo

        mock_requester = Mock()
        manager._github_client._Github__requester = mock_requester  # type: ignore[attr-defined]

        # Concrete string, not an auto-created Mock, so call-arg assertions read
        # cleanly; the real classmethod, so isinstance(..., GithubException)
        # assertions cannot pass vacuously against a Mock.
        mock_requester.graphql_url = "https://api.github.com/graphql"
        mock_requester.createException = Requester.createException

        post_bodies = iter(graphql_responses) if graphql_responses is not None else None

        def _request(verb: str, url: str, **kwargs: Any) -> tuple[dict[str, Any], Any]:
            if verb == "POST":
                if graphql_raises is not None:
                    raise graphql_raises
                if post_bodies is not None:
                    try:
                        return ({}, next(post_bodies))
                    except StopIteration:
                        # BaseException, so get_pr_feedback's broad `except
                        # Exception` cannot turn a short harness into a
                        # plausible-looking "threads unavailable" pass.
                        pytest.fail(
                            "graphql_responses exhausted: the code under test "
                            "made more POSTs than bodies were supplied for"
                        )
                return ({}, graphql_response or _EMPTY_REVIEW_DATA)
            if alerts_raises is not None:
                raise alerts_raises
            return ({}, alerts_response or [])

        mock_requester.requestJsonAndCheck = Mock(side_effect=_request)

        # REST conversation comments via repo.get_issue(...).get_comments()
        mock_issue = make_mock_issue(42)
        if comments_raises is not None:
            mock_issue.get_comments = Mock(side_effect=comments_raises)
        else:
            mock_issue.get_comments = Mock(return_value=comments or [])
        mock_repo.get_issue = Mock(return_value=mock_issue)

        return mock_repo

    def _make_comment(
        self,
        login: str,
        body: str,
        comment_id: int = 1,
        created_at: str = "2024-01-01T00:00:00",
        author_association: Any = "OWNER",
    ) -> Mock:
        """Create a mock conversation comment."""
        comment = Mock()
        comment.user.login = login
        comment.body = body
        comment.id = comment_id
        comment.created_at.isoformat.return_value = created_at
        comment.author_association = author_association
        return comment

    def test_happy_path(self, mock_manager: PullRequestManager) -> None:
        """All sources return data — populated PRFeedback."""
        graphql_response = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "nodes": [
                                {
                                    "id": "THREAD_1",
                                    "isResolved": False,
                                    "comments": {
                                        "nodes": [
                                            {
                                                "author": {"login": "alice"},
                                                "body": "issue here",
                                                "path": "src/foo.py",
                                                "line": 10,
                                                "diffHunk": "@@ ... @@",
                                                "databaseId": 111,
                                            }
                                        ]
                                    },
                                },
                                {
                                    "id": "THREAD_2",
                                    "isResolved": False,
                                    "comments": {
                                        "nodes": [
                                            {
                                                "author": {"login": "bob"},
                                                "body": "another",
                                                "path": "src/bar.py",
                                                "line": 5,
                                                "diffHunk": "@@ ... @@",
                                                "databaseId": 222,
                                            }
                                        ]
                                    },
                                },
                                {
                                    "id": "THREAD_3",
                                    "isResolved": True,
                                    "comments": {
                                        "nodes": [
                                            {
                                                "author": {"login": "carol"},
                                                "body": "fixed",
                                                "path": "src/baz.py",
                                                "line": 1,
                                                "diffHunk": "@@ ... @@",
                                                "databaseId": 333,
                                            }
                                        ]
                                    },
                                },
                            ]
                        },
                        "latestOpinionatedReviews": {
                            "nodes": [
                                {
                                    "state": "CHANGES_REQUESTED",
                                    "author": {"login": "alice"},
                                    "body": "please fix",
                                    "submittedAt": "2025-01-01T00:00:00Z",
                                },
                                {
                                    "state": "APPROVED",
                                    "author": {"login": "bob"},
                                    "body": "lgtm",
                                    "submittedAt": "2025-01-02T00:00:00Z",
                                },
                            ]
                        },
                    }
                }
            }
        }
        comments = [
            self._make_comment(
                "alice",
                "general comment 1",
                comment_id=101,
                created_at="2024-01-01T00:00:00",
            ),
            self._make_comment(
                "bob",
                "general comment 2",
                comment_id=102,
                created_at="2024-01-02T00:00:00",
            ),
        ]
        alerts_response = [
            {
                "number": 51,
                "rule": {"id": "py/sql-injection", "description": "SQL injection"},
                "most_recent_instance": {
                    "message": {"text": "potential SQLi"},
                    "location": {"path": "src/foo.py", "start_line": 42},
                },
            }
        ]
        self._setup_mocks(
            mock_manager,
            graphql_response=graphql_response,
            comments=comments,
            alerts_response=alerts_response,
        )

        result = mock_manager.get_pr_feedback(42)

        assert len(result["unresolved_threads"]) == 2
        assert result["unresolved_threads"][0]["path"] == "src/foo.py"
        assert result["unresolved_threads"][0]["line"] == 10
        assert result["unresolved_threads"][0]["author"] == "alice"
        assert result["unresolved_threads"][0]["body"] == "issue here"
        assert result["unresolved_threads"][0]["diff_hunk"] == "@@ ... @@"
        assert result["unresolved_threads"][0]["comment_id"] == 111
        assert result["unresolved_threads"][0]["thread_id"] == "THREAD_1"
        assert result["unresolved_threads"][1]["comment_id"] == 222
        assert result["unresolved_threads"][1]["thread_id"] == "THREAD_2"
        assert result["resolved_thread_count"] == 1
        assert len(result["changes_requested"]) == 1
        assert result["changes_requested"][0]["author"] == "alice"
        assert result["changes_requested"][0]["body"] == "please fix"
        assert (
            result["changes_requested"][0]["submitted_at"]
            == "2025-01-01T00:00:00+00:00"
        )
        assert len(result["conversation_comments"]) == 2
        assert result["conversation_comments"][0]["author"] == "alice"
        assert result["conversation_comments"][0]["body"] == "general comment 1"
        assert result["conversation_comments"][0]["id"] == 101
        assert result["conversation_comments"][0]["created_at"] == "2024-01-01T00:00:00"
        assert result["alerts"] == [
            {
                "number": 51,
                "rule_id": "py/sql-injection",
                "rule_description": "SQL injection",
                "message": "potential SQLi",
                "path": "src/foo.py",
                "line": 42,
            }
        ]
        assert result["unavailable"] == {}

    def test_include_alerts_false_skips_code_scanning_request(
        self, mock_manager: PullRequestManager
    ) -> None:
        """include_alerts=False → no alerts request; threads and comments still fetched."""
        self._setup_mocks(
            mock_manager,
            comments=[self._make_comment("alice", "general comment")],
            alerts_raises=GithubException(500, {"message": "boom"}, None),
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources."
            "fetch_code_scanning_alerts"
        ) as fetch_alerts:
            result = mock_manager.get_pr_feedback(42, include_alerts=False)

        fetch_alerts.assert_not_called()
        assert result["alerts"] == []
        assert "alerts" not in result["unavailable"]
        assert "alerts" not in result["skipped"]
        assert result["unavailable"] == {}
        assert _post_call_count(mock_manager) == 1
        assert len(result["conversation_comments"]) == 1

    def test_include_alerts_default_fetches_alerts_once(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Default call → code-scanning alerts fetched exactly once."""
        self._setup_mocks(mock_manager, comments=[], alerts_response=[])

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources."
            "fetch_code_scanning_alerts",
            return_value=[],
        ) as fetch_alerts:
            mock_manager.get_pr_feedback(42)

        fetch_alerts.assert_called_once_with(mock_manager, 42)

    def test_thread_missing_ids_falls_back_to_none(
        self, mock_manager: PullRequestManager
    ) -> None:
        """A thread/comment omitting id/databaseId yields None, not a raise."""
        graphql_response: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "nodes": [
                                {
                                    "isResolved": False,
                                    "comments": {
                                        "nodes": [
                                            {
                                                "author": {"login": "alice"},
                                                "body": "issue here",
                                                "path": "src/foo.py",
                                                "line": 10,
                                                "diffHunk": "@@ ... @@",
                                            }
                                        ]
                                    },
                                }
                            ]
                        },
                        "latestOpinionatedReviews": {"nodes": []},
                    }
                }
            }
        }
        self._setup_mocks(
            mock_manager,
            graphql_response=graphql_response,
            comments=[],
            alerts_response=[],
        )

        result = mock_manager.get_pr_feedback(42)

        assert len(result["unresolved_threads"]) == 1
        assert result["unresolved_threads"][0]["comment_id"] is None
        assert result["unresolved_threads"][0]["thread_id"] is None

    @pytest.mark.parametrize(
        ("association_fields", "expected"),
        [
            ({"authorAssociation": "MEMBER"}, "MEMBER"),
            ({}, None),
        ],
    )
    def test_author_association_mapped_from_graphql(
        self,
        mock_manager: PullRequestManager,
        association_fields: dict[str, Any],
        expected: Any,
    ) -> None:
        """Thread opener and CHANGES_REQUESTED association map through; missing → None."""
        graphql_response: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "nodes": [
                                {
                                    "id": "THREAD_1",
                                    "isResolved": False,
                                    "comments": {
                                        "nodes": [
                                            {
                                                "author": {"login": "alice"},
                                                "body": "issue here",
                                                "path": "src/foo.py",
                                                "line": 10,
                                                "diffHunk": "@@ ... @@",
                                                "databaseId": 111,
                                                **association_fields,
                                            },
                                            {
                                                "author": {"login": "bob"},
                                                "authorAssociation": "NONE",
                                                "body": "reply",
                                                "path": "src/foo.py",
                                                "line": 10,
                                                "diffHunk": "@@ ... @@",
                                                "databaseId": 112,
                                            },
                                        ]
                                    },
                                }
                            ]
                        },
                        "latestOpinionatedReviews": {
                            "nodes": [
                                {
                                    "state": "CHANGES_REQUESTED",
                                    "author": {"login": "alice"},
                                    "body": "please fix",
                                    "submittedAt": None,
                                    **association_fields,
                                }
                            ]
                        },
                    }
                }
            }
        }
        self._setup_mocks(
            mock_manager,
            graphql_response=graphql_response,
            comments=[],
            alerts_response=[],
        )

        result = mock_manager.get_pr_feedback(42)

        assert result["unresolved_threads"][0]["author_association"] == expected
        assert result["changes_requested"][0]["author_association"] == expected

    def test_graphql_query_requests_author_fields(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Comments, opinionated and commented reviews select authorAssociation and __typename."""
        self._setup_mocks(mock_manager, comments=[], alerts_response=[])

        mock_manager.get_pr_feedback(42)

        requester = mock_manager._github_client._Github__requester  # type: ignore[attr-defined]
        post_call = next(
            c
            for c in requester.requestJsonAndCheck.call_args_list
            if c.args[0] == "POST"
        )
        query = post_call.kwargs["input"]["query"]
        assert query.count("authorAssociation") == 3
        assert query.count("__typename") == 3

    @pytest.mark.parametrize(
        ("trusted", "shown"),
        [
            (frozenset({"github-advanced-security[bot]"}), True),
            (frozenset({"github-advanced-security"}), False),
        ],
        ids=["suffixed-entry-trusted", "bare-entry-withheld"],
    )
    def test_bot_thread_trusted_by_suffixed_allowlist_entry(
        self,
        mock_manager: PullRequestManager,
        trusted: frozenset[str],
        shown: bool,
    ) -> None:
        """A GraphQL Bot thread author matches only the ``<slug>[bot]`` entry."""
        graphql_response: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "nodes": [
                                {
                                    "id": "THREAD_1",
                                    "isResolved": False,
                                    "comments": {
                                        "nodes": [
                                            {
                                                "author": {
                                                    "__typename": "Bot",
                                                    "login": "github-advanced-security",
                                                },
                                                "authorAssociation": "NONE",
                                                "body": "bot finding",
                                                "path": "src/foo.py",
                                                "line": 1,
                                                "diffHunk": "@@",
                                                "databaseId": 1,
                                            }
                                        ]
                                    },
                                }
                            ]
                        },
                        "latestOpinionatedReviews": {"nodes": []},
                    }
                }
            }
        }
        self._setup_mocks(
            mock_manager,
            graphql_response=graphql_response,
            comments=[],
            alerts_response=[],
        )

        text, _, _ = collect_pr_feedback(mock_manager, 42, trusted)

        assert text is not None
        if shown:
            assert "bot finding" in text
            assert "Withheld from untrusted authors" not in text
        else:
            assert "Withheld from untrusted authors: 1 thread" in text
            assert "bot finding" not in text

    def test_clean_state(self, mock_manager: PullRequestManager) -> None:
        """All sources return empty — empty PRFeedback, no unavailable entries."""
        graphql_response: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {"nodes": []},
                        "latestOpinionatedReviews": {"nodes": []},
                    }
                }
            }
        }
        self._setup_mocks(
            mock_manager,
            graphql_response=graphql_response,
            comments=[],
            alerts_response=[],
        )

        result = mock_manager.get_pr_feedback(42)

        assert result["unresolved_threads"] == []
        assert result["resolved_thread_count"] == 0
        assert result["changes_requested"] == []
        assert result["conversation_comments"] == []
        assert result["alerts"] == []
        assert result["unavailable"] == {}
        assert result["skipped"] == {}

    @pytest.mark.parametrize(
        ("exc", "section"),
        [
            (GithubException(403, {"message": "forbidden"}, None), "skipped"),
            (GithubException(404, {"message": "no analysis found"}, None), "skipped"),
            (
                GithubException(
                    403,
                    {"message": "API rate limit exceeded"},
                    {
                        "x-ratelimit-remaining": "0",
                        "x-ratelimit-resource": "core",
                        "x-ratelimit-reset": str(int(time.time()) + 600),
                    },
                ),
                "unavailable",
            ),
            (GithubException(500, {"message": "server error"}, None), "unavailable"),
        ],
        ids=["403", "404", "403-rate-limit", "500"],
    )
    def test_code_scanning_error_routing(
        self,
        mock_manager: PullRequestManager,
        exc: GithubException,
        section: str,
    ) -> None:
        """403/404 (not rate-limited) on alerts → skipped; anything else → unavailable."""
        graphql_response: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {"nodes": []},
                        "latestOpinionatedReviews": {"nodes": []},
                    }
                }
            }
        }
        self._setup_mocks(
            mock_manager,
            graphql_response=graphql_response,
            comments=[],
            alerts_raises=exc,
        )

        result = mock_manager.get_pr_feedback(42)

        other = "unavailable" if section == "skipped" else "skipped"
        assert result["alerts"] == []
        assert result[section]["alerts"] is exc  # type: ignore[literal-required]
        assert "alerts" not in result[other]  # type: ignore[literal-required]

    def test_code_scanning_alerts_unpacks_two_tuple(
        self, mock_manager: PullRequestManager
    ) -> None:
        """requestJsonAndCheck returns (headers, data) — a 2-tuple, not a 3-tuple."""
        alerts_response = [
            {
                "number": 51,
                "rule": {"id": "py/sql-injection", "description": "SQL injection"},
                "most_recent_instance": {
                    "message": {"text": "potential SQLi"},
                    "location": {"path": "src/foo.py", "start_line": 42},
                },
            }
        ]
        self._setup_mocks(mock_manager, alerts_response=alerts_response)

        alerts = fetch_code_scanning_alerts(mock_manager, 42)

        assert alerts == [
            {
                "number": 51,
                "rule_id": "py/sql-injection",
                "rule_description": "SQL injection",
                "message": "potential SQLi",
                "path": "src/foo.py",
                "line": 42,
            }
        ]
        requester = mock_manager._github_client._Github__requester  # type: ignore[attr-defined]
        get_call = next(
            c
            for c in requester.requestJsonAndCheck.call_args_list
            if c.args[0] == "GET"
        )
        assert get_call.args[1] == "/repos/test/repo/code-scanning/alerts"
        assert get_call.kwargs["parameters"] == {
            "pr": 42,
            "state": "open",
            "per_page": 100,
        }

    def test_graphql_request_shape(self, mock_manager: PullRequestManager) -> None:
        """The direct call must reproduce `graphql_query`'s URL and payload.

        Every other test mocks `requestJsonAndCheck` and would pass against a
        wrong wrapper, so the request shape needs its own assertion.
        """
        self._setup_mocks(mock_manager, comments=[], alerts_response=[])

        mock_manager.get_pr_feedback(42)

        requester = mock_manager._github_client._Github__requester  # type: ignore[attr-defined]
        post = next(
            c
            for c in requester.requestJsonAndCheck.call_args_list
            if c.args[0] == "POST"
        )
        assert post.args[1] == requester.graphql_url
        payload = post.kwargs["input"]
        assert set(payload) == {"query", "variables"}
        assert payload["variables"] == {
            "owner": "test",
            "repo": "repo",
            "prNumber": 42,
            "cursor": None,
            "includeReviews": True,
        }
        assert "pullRequest(number: $prNumber)" in payload["query"]

    def test_repository_unavailable_fails_closed(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Repository not accessible → flagged, not rendered as clean."""
        self._setup_mocks(mock_manager, comments=[], alerts_response=[])

        with patch.object(mock_manager, "_get_repository", return_value=None):
            result = mock_manager.get_pr_feedback(42)
            _, _, undeterminable = collect_pr_feedback(mock_manager, 42, frozenset())

        assert _post_call_count(mock_manager) == 0
        exc = result["unavailable"]["threads"]
        assert isinstance(exc, ValueError)
        assert (
            render_exception_for_display(exc)
            == "ValueError — Repository not accessible"
        )
        assert undeterminable is True

    def test_graphql_http_failure(self, mock_manager: PullRequestManager) -> None:
        """GraphQL HTTP failure raises → 'threads' unavailable, not retried."""
        self._setup_mocks(
            mock_manager,
            graphql_raises=GithubException(500, {"message": "boom"}, None),
            comments=[],
            alerts_response=[],
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 1
        sleep.assert_not_called()
        assert result["unresolved_threads"] == []
        assert result["resolved_thread_count"] == 0
        assert result["changes_requested"] == []
        assert "threads" in result["unavailable"]
        assert isinstance(result["unavailable"]["threads"], GithubException)

    def test_review_data_retry_then_success(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Null PR + non-permanent error, then success → retried once."""
        valid_response = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "nodes": [
                                {
                                    "isResolved": False,
                                    "comments": {
                                        "nodes": [
                                            {
                                                "author": {"login": "alice"},
                                                "body": "issue here",
                                                "path": "src/foo.py",
                                                "line": 10,
                                                "diffHunk": "@@ ... @@",
                                            }
                                        ]
                                    },
                                }
                            ]
                        },
                        "latestOpinionatedReviews": {"nodes": []},
                    }
                }
            }
        }
        self._setup_mocks(
            mock_manager,
            graphql_responses=[
                _null_pr_body({"message": "Could not resolve to a PullRequest"}),
                valid_response,
            ],
            comments=[],
            alerts_response=[],
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 2
        assert len(result["unresolved_threads"]) == 1
        assert result["unresolved_threads"][0]["author"] == "alice"
        assert "threads" not in result["unavailable"]
        assert sleep.call_count == 1

    def test_review_data_retry_exhausted_unavailable(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Persistent null PR + non-permanent error → 3 attempts, then flagged."""
        self._setup_mocks(
            mock_manager,
            graphql_response=_null_pr_body({"message": "Could not resolve"}),
            comments=[],
            alerts_response=[],
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 3
        assert "threads" in result["unavailable"]
        assert isinstance(result["unavailable"]["threads"], GithubException)
        assert sleep.call_count == 2

    def test_permanent_error_not_retried(
        self, mock_manager: PullRequestManager
    ) -> None:
        """A permanent error type gives up after one attempt."""
        self._setup_mocks(
            mock_manager,
            graphql_response=_null_pr_body(
                {"type": "FORBIDDEN", "message": "Resource not accessible"}
            ),
            comments=[],
            alerts_response=[],
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 1
        sleep.assert_not_called()
        assert "threads" in result["unavailable"]

    def test_message_less_permanent_error_not_retried(
        self, mock_manager: PullRequestManager
    ) -> None:
        """A permanent error type with no message still stops the retry loop."""
        self._setup_mocks(
            mock_manager,
            graphql_response=_null_pr_body({"type": "RATE_LIMITED"}),
            comments=[],
            alerts_response=[],
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 1
        sleep.assert_not_called()
        assert "threads" in result["unavailable"]
        assert (
            render_exception_for_display(result["unavailable"]["threads"])
            == "GraphQL RATE_LIMITED"
        )

    def test_usable_data_with_errors_not_retried(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Data came back alongside errors → no retry, but still flagged."""
        body: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {"nodes": []},
                        "latestOpinionatedReviews": {"nodes": []},
                    }
                }
            },
            "errors": [{"message": "something partial"}],
        }
        self._setup_mocks(
            mock_manager,
            graphql_response=body,
            comments=[],
            alerts_response=[],
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 1
        sleep.assert_not_called()
        assert "threads" in result["unavailable"]

    def test_partial_data_threads_nulled_still_recovers_reviews(
        self, mock_manager: PullRequestManager
    ) -> None:
        """reviewThreads errored → reviews still recovered, threads flagged."""
        body: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": None,
                        "latestOpinionatedReviews": {
                            "nodes": [
                                {
                                    "state": "CHANGES_REQUESTED",
                                    "author": {"login": "alice"},
                                    "body": "fix",
                                }
                            ]
                        },
                    }
                }
            },
            "errors": [
                {
                    "type": "FORBIDDEN",
                    "message": "Resource not accessible",
                    "path": ["repository", "pullRequest", "reviewThreads"],
                }
            ],
        }
        self._setup_mocks(
            mock_manager, graphql_response=body, comments=[], alerts_response=[]
        )

        result = mock_manager.get_pr_feedback(42)

        assert len(result["changes_requested"]) == 1
        assert result["changes_requested"][0]["author"] == "alice"
        assert "threads" in result["unavailable"]
        assert (
            render_exception_for_display(result["unavailable"]["threads"])
            == "GraphQL FORBIDDEN — Resource not accessible"
        )

    def test_partial_data_reviews_nulled_still_recovers_threads(
        self, mock_manager: PullRequestManager
    ) -> None:
        """reviews errored → unresolved threads still recovered, threads flagged."""
        body: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "nodes": [
                                {
                                    "isResolved": False,
                                    "comments": {
                                        "nodes": [
                                            {
                                                "author": {"login": "bob"},
                                                "body": "issue here",
                                                "path": "src/foo.py",
                                                "line": 10,
                                                "diffHunk": "@@ ... @@",
                                            }
                                        ]
                                    },
                                }
                            ]
                        },
                        "latestOpinionatedReviews": None,
                    }
                }
            },
            "errors": [
                {
                    "type": "FORBIDDEN",
                    "message": "Resource not accessible",
                    "path": ["repository", "pullRequest", "latestOpinionatedReviews"],
                }
            ],
        }
        self._setup_mocks(
            mock_manager, graphql_response=body, comments=[], alerts_response=[]
        )

        result = mock_manager.get_pr_feedback(42)

        assert len(result["unresolved_threads"]) == 1
        assert result["unresolved_threads"][0]["author"] == "bob"
        assert result["changes_requested"] == []
        assert "threads" in result["unavailable"]
        assert (
            render_exception_for_display(result["unavailable"]["threads"])
            == "GraphQL FORBIDDEN — Resource not accessible"
        )

    def test_null_thread_nodes_skipped_siblings_recovered(
        self, mock_manager: PullRequestManager
    ) -> None:
        """A nulled thread node and a nulled comment skip only themselves."""
        body: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "nodes": [
                                None,
                                {
                                    "isResolved": False,
                                    "comments": {"nodes": [None]},
                                },
                                {
                                    "isResolved": False,
                                    "comments": {
                                        "nodes": [
                                            {
                                                "author": {"login": "bob"},
                                                "body": "issue here",
                                                "path": "src/foo.py",
                                                "line": 10,
                                                "diffHunk": "@@ ... @@",
                                            }
                                        ]
                                    },
                                },
                            ]
                        },
                        "latestOpinionatedReviews": {"nodes": []},
                    }
                }
            },
            "errors": [
                {
                    "type": "FORBIDDEN",
                    "message": "Resource not accessible",
                    "path": ["repository", "pullRequest", "reviewThreads", "nodes", 0],
                }
            ],
        }
        self._setup_mocks(
            mock_manager, graphql_response=body, comments=[], alerts_response=[]
        )

        result = mock_manager.get_pr_feedback(42)

        assert len(result["unresolved_threads"]) == 1
        assert result["unresolved_threads"][0]["author"] == "bob"
        assert (
            render_exception_for_display(result["unavailable"]["threads"])
            == "GraphQL FORBIDDEN — Resource not accessible"
        )

    def test_null_review_nodes_skipped_threads_recovered(
        self, mock_manager: PullRequestManager
    ) -> None:
        """A nulled review node does not discard already-recovered threads."""
        body: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {
                            "nodes": [
                                {
                                    "isResolved": False,
                                    "comments": {
                                        "nodes": [
                                            {
                                                "author": {"login": "bob"},
                                                "body": "issue here",
                                                "path": "src/foo.py",
                                                "line": 10,
                                                "diffHunk": "@@ ... @@",
                                            }
                                        ]
                                    },
                                }
                            ]
                        },
                        "latestOpinionatedReviews": {
                            "nodes": [
                                None,
                                {
                                    "state": "CHANGES_REQUESTED",
                                    "author": {"login": "alice"},
                                    "body": "fix",
                                },
                            ]
                        },
                    }
                }
            },
            "errors": [
                {
                    "type": "FORBIDDEN",
                    "message": "Resource not accessible",
                    "path": [
                        "repository",
                        "pullRequest",
                        "latestOpinionatedReviews",
                        "nodes",
                        0,
                    ],
                }
            ],
        }
        self._setup_mocks(
            mock_manager, graphql_response=body, comments=[], alerts_response=[]
        )

        result = mock_manager.get_pr_feedback(42)

        assert len(result["unresolved_threads"]) == 1
        assert result["unresolved_threads"][0]["author"] == "bob"
        assert len(result["changes_requested"]) == 1
        assert result["changes_requested"][0]["author"] == "alice"
        assert (
            render_exception_for_display(result["unavailable"]["threads"])
            == "GraphQL FORBIDDEN — Resource not accessible"
        )

    def test_single_not_found_yields_unknown_object_exception(
        self, mock_manager: PullRequestManager
    ) -> None:
        """A lone NOT_FOUND is retried and surfaces as UnknownObjectException."""
        self._setup_mocks(
            mock_manager,
            graphql_response=_null_pr_body(
                {"type": "NOT_FOUND", "message": "Could not resolve to a PullRequest"}
            ),
            comments=[],
            alerts_response=[],
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 3
        assert sleep.call_count == 2
        exc = result["unavailable"]["threads"]
        assert isinstance(exc, UnknownObjectException)
        assert exc.status == 404
        assert exc.message == "Could not resolve to a PullRequest"

    def test_multiple_errors_yield_plain_github_exception(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Two errors → plain GithubException 400 with no message."""
        self._setup_mocks(
            mock_manager,
            graphql_response=_null_pr_body(
                {"type": "NOT_FOUND", "message": "first"},
                {"type": "NOT_FOUND", "message": "second"},
            ),
            comments=[],
            alerts_response=[],
        )

        with patch("mcp_workspace.github_operations._pr_feedback_sources.time.sleep"):
            result = mock_manager.get_pr_feedback(42)

        exc = result["unavailable"]["threads"]
        assert type(exc) is GithubException  # pylint: disable=unidiomatic-typecheck
        assert exc.status == 400
        assert exc.message is None

    def test_null_pull_request_no_errors_flagged(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Null pullRequest with no errors → synthesized status-200 exception."""
        self._setup_mocks(
            mock_manager,
            graphql_response=_null_pr_body(),
            comments=[],
            alerts_response=[],
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 3
        assert sleep.call_count == 2
        exc = result["unavailable"]["threads"]
        assert isinstance(exc, GithubException)
        assert exc.status == 200
        assert (
            render_exception_for_display(exc)
            == "GraphQL error — pullRequest not returned"
        )

    def test_null_data_with_untyped_error_retried(
        self, mock_manager: PullRequestManager
    ) -> None:
        """`data: null` with an untyped error (a timeout) is still retried."""
        self._setup_mocks(
            mock_manager,
            graphql_response={
                "data": None,
                "errors": [
                    {"message": "Something went wrong while executing your query."}
                ],
            },
            comments=[],
            alerts_response=[],
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 3
        assert sleep.call_count == 2
        assert "threads" in result["unavailable"]

    def test_null_pull_request_with_error_flagged(
        self, mock_manager: PullRequestManager
    ) -> None:
        """An invalid query (errors, no `data`) fails once, without retrying."""
        self._setup_mocks(
            mock_manager,
            graphql_response={
                "errors": [{"message": "Field 'x' doesn't exist on type 'Y'"}]
            },
            comments=[],
            alerts_response=[],
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 1
        sleep.assert_not_called()
        assert (
            render_exception_for_display(result["unavailable"]["threads"])
            == "GraphQL error — Field 'x' doesn't exist on type 'Y'"
        )

    def test_returned_graphql_error_logged_at_warning(
        self, mock_manager: PullRequestManager, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The returned (not raised) exception still gets its own WARNING log."""
        self._setup_mocks(
            mock_manager,
            graphql_response=_null_pr_body(
                {"type": "FORBIDDEN", "message": "Resource not accessible"}
            ),
            comments=[],
            alerts_response=[],
        )

        with caplog.at_level(
            logging.WARNING, logger="mcp_workspace.github_operations.pr_feedback_mixin"
        ):
            mock_manager.get_pr_feedback(42)

        # The interpolated exception is the only surviving carrier of the HTTP
        # status and the raw GraphQL body — the renderer drops both — so pin
        # the detail, not just the prefix.
        assert "Failed to fetch review data for PR #42" in caplog.text
        assert "400" in caplog.text
        assert "FORBIDDEN" in caplog.text
        assert "Resource not accessible" in caplog.text

    def test_fetch_conversation_comments_returns_all_four_keys(
        self, mock_manager: PullRequestManager
    ) -> None:
        """fetch_conversation_comments() builds author/body/id/created_at per comment."""
        comment_with_date = self._make_comment(
            "alice", "hello", comment_id=55, created_at="2024-03-01T12:00:00"
        )
        comment_without_date = Mock()
        comment_without_date.user.login = "bob"
        comment_without_date.body = "hi"
        comment_without_date.id = 56
        comment_without_date.created_at = None
        comment_without_date.author_association = "CONTRIBUTOR"

        self._setup_mocks(
            mock_manager, comments=[comment_with_date, comment_without_date]
        )

        result = fetch_conversation_comments(mock_manager, 42)

        assert result == [
            {
                "author": "alice",
                "body": "hello",
                "id": 55,
                "created_at": "2024-03-01T12:00:00",
                "author_association": "OWNER",
            },
            {
                "author": "bob",
                "body": "hi",
                "id": 56,
                "created_at": None,
                "author_association": "CONTRIBUTOR",
            },
        ]

    def test_fetch_conversation_comments_non_str_association_is_none(
        self, mock_manager: PullRequestManager
    ) -> None:
        """A MagicMock author_association (not a str) maps to None."""
        comment = self._make_comment("alice", "hello", author_association=MagicMock())
        self._setup_mocks(mock_manager, comments=[comment])

        result = fetch_conversation_comments(mock_manager, 42)

        assert result[0]["author_association"] is None

    def test_conversation_comments_failure(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Comments fetch raises → 'comments' in unavailable, comments empty."""
        graphql_response: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {"nodes": []},
                        "latestOpinionatedReviews": {"nodes": []},
                    }
                }
            }
        }
        self._setup_mocks(
            mock_manager,
            graphql_response=graphql_response,
            comments_raises=GithubException(500, {"message": "boom"}, None),
            alerts_response=[],
        )

        result = mock_manager.get_pr_feedback(42)

        assert result["conversation_comments"] == []
        assert "comments" in result["unavailable"]
        assert isinstance(result["unavailable"]["comments"], GithubException)

    def test_conversation_comments_transferred_raises(
        self, mock_manager: PullRequestManager
    ) -> None:
        """The inherited guard fires on the PR-feedback REST fetch too."""
        mock_repo = self._setup_mocks(mock_manager)
        mock_repo.get_issue = Mock(
            return_value=make_mock_issue(220, repo_full_name="test/other-repo")
        )

        with pytest.raises(IssueIdentityMismatchError):
            fetch_conversation_comments(mock_manager, 72)

    def test_conversation_comments_transferred_reported_unavailable(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Through get_pr_feedback the guard surfaces as unavailable['comments']."""
        graphql_response: dict[str, Any] = {
            "data": {
                "repository": {
                    "pullRequest": {
                        "reviewThreads": {"nodes": []},
                        "latestOpinionatedReviews": {"nodes": []},
                    }
                }
            }
        }
        mock_repo = self._setup_mocks(
            mock_manager,
            graphql_response=graphql_response,
            alerts_response=[],
        )
        transferred = make_mock_issue(220, repo_full_name="test/other-repo")
        mock_repo.get_issue = Mock(return_value=transferred)

        result = mock_manager.get_pr_feedback(72)

        assert result["conversation_comments"] == []
        reason = result["unavailable"]["comments"]
        assert isinstance(reason, IssueIdentityMismatchError)
        assert "was transferred to test/other-repo#220" in str(reason)
        transferred.get_comments.assert_not_called()

    def test_review_threads_pagination_accumulates_across_pages(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Threads spanning 3 pages are all returned, resolved count summed."""
        page1 = _review_threads_page(
            1,
            has_next_page=True,
            end_cursor="CURSOR_1",
            reviews=[
                {
                    "state": "CHANGES_REQUESTED",
                    "author": {"login": "alice"},
                    "body": "fix",
                    "submittedAt": "2025-01-01T00:00:00Z",
                }
            ],
        )
        page2 = _review_threads_page(2, has_next_page=True, end_cursor="CURSOR_2")
        page3 = _review_threads_page(3, has_next_page=False)
        self._setup_mocks(
            mock_manager,
            graphql_responses=[page1, page2, page3],
            comments=[],
            alerts_response=[],
        )

        result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 3
        assert [t["thread_id"] for t in result["unresolved_threads"]] == [
            "THREAD_1_UNRESOLVED",
            "THREAD_2_UNRESOLVED",
            "THREAD_3_UNRESOLVED",
        ]
        assert result["resolved_thread_count"] == 3
        assert len(result["changes_requested"]) == 1
        assert "threads" not in result["unavailable"]

    def test_missing_page_info_treated_as_single_page(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Page 1 missing pageInfo entirely -> no pagination, exactly 1 POST."""
        page1 = _review_threads_page(
            1, has_next_page=False, omit_page_info=True, reviews=[]
        )
        self._setup_mocks(
            mock_manager, graphql_responses=[page1], comments=[], alerts_response=[]
        )

        result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 1
        assert len(result["unresolved_threads"]) == 1
        assert "threads" not in result["unavailable"]

    def test_follow_up_page_requests_cursor_and_excludes_reviews(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Page 2's request carries includeReviews=False and page 1's endCursor."""
        page1 = _review_threads_page(
            1, has_next_page=True, end_cursor="CURSOR_1", reviews=[]
        )
        page2 = _review_threads_page(2, has_next_page=False)
        self._setup_mocks(
            mock_manager,
            graphql_responses=[page1, page2],
            comments=[],
            alerts_response=[],
        )

        mock_manager.get_pr_feedback(42)

        requester = mock_manager._github_client._Github__requester  # type: ignore[attr-defined]
        post_calls = [
            c
            for c in requester.requestJsonAndCheck.call_args_list
            if c.args[0] == "POST"
        ]
        assert len(post_calls) == 2
        page2_variables = post_calls[1].kwargs["input"]["variables"]
        assert page2_variables["includeReviews"] is False
        assert page2_variables["cursor"] == "CURSOR_1"

    @pytest.mark.parametrize("follow_up_pages", [1, 2])
    def test_post_count_matches_follow_up_pages(
        self, mock_manager: PullRequestManager, follow_up_pages: int
    ) -> None:
        """POST count equals 1 (first page) plus the number of follow-up pages."""
        total_pages = 1 + follow_up_pages
        pages = []
        for i in range(1, total_pages + 1):
            has_next = i < total_pages
            pages.append(
                _review_threads_page(
                    i,
                    has_next_page=has_next,
                    end_cursor=f"C{i}" if has_next else None,
                    reviews=[] if i == 1 else None,
                )
            )
        self._setup_mocks(
            mock_manager, graphql_responses=pages, comments=[], alerts_response=[]
        )

        mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == total_pages

    def test_transient_not_found_on_follow_up_page_retried(
        self, mock_manager: PullRequestManager
    ) -> None:
        """A NOT_FOUND-then-success sequence on page 2 still yields page 2's threads."""
        page1 = _review_threads_page(1, has_next_page=True, end_cursor="C1", reviews=[])
        page2 = _review_threads_page(2, has_next_page=False)
        self._setup_mocks(
            mock_manager,
            graphql_responses=[
                page1,
                _null_pr_body({"message": "Could not resolve to a PullRequest"}),
                page2,
            ],
            comments=[],
            alerts_response=[],
        )

        with patch(
            "mcp_workspace.github_operations._pr_feedback_sources.time.sleep"
        ) as sleep:
            result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 3
        assert sleep.call_count == 1
        assert "threads" not in result["unavailable"]
        assert any(
            t["thread_id"] == "THREAD_2_UNRESOLVED"
            for t in result["unresolved_threads"]
        )

    def test_follow_up_page_permanent_failure_keeps_earlier_pages(
        self, mock_manager: PullRequestManager
    ) -> None:
        """Page 2 fails permanently -> page 1's data survives, threads flagged."""
        page1 = _review_threads_page(
            1,
            has_next_page=True,
            end_cursor="C1",
            reviews=[
                {
                    "state": "CHANGES_REQUESTED",
                    "author": {"login": "alice"},
                    "body": "fix",
                    "submittedAt": "2025-01-01T00:00:00Z",
                }
            ],
        )
        page2_error = _null_pr_body(
            {"type": "FORBIDDEN", "message": "Resource not accessible"}
        )
        self._setup_mocks(
            mock_manager,
            graphql_responses=[page1, page2_error],
            comments=[],
            alerts_response=[],
        )

        result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == 2
        assert [t["thread_id"] for t in result["unresolved_threads"]] == [
            "THREAD_1_UNRESOLVED"
        ]
        assert len(result["changes_requested"]) == 1
        assert "threads" in result["unavailable"]
        assert isinstance(result["unavailable"]["threads"], GithubException)

    @pytest.mark.parametrize("page_10_has_next_page", [False, True])
    def test_review_threads_page_cap(
        self, mock_manager: PullRequestManager, page_10_has_next_page: bool
    ) -> None:
        """10th page not hasNextPage stops cleanly; hasNextPage synthesizes an error."""
        pages = []
        for i in range(1, _MAX_REVIEW_THREAD_PAGES + 1):
            has_next = page_10_has_next_page if i == _MAX_REVIEW_THREAD_PAGES else True
            pages.append(
                _review_threads_page(
                    i,
                    has_next_page=has_next,
                    end_cursor=f"C{i}" if has_next else None,
                    reviews=[] if i == 1 else None,
                )
            )
        self._setup_mocks(
            mock_manager, graphql_responses=pages, comments=[], alerts_response=[]
        )

        result = mock_manager.get_pr_feedback(42)

        assert _post_call_count(mock_manager) == _MAX_REVIEW_THREAD_PAGES
        assert len(result["unresolved_threads"]) == _MAX_REVIEW_THREAD_PAGES
        if page_10_has_next_page:
            exc = result["unavailable"]["threads"]
            assert isinstance(exc, GithubException)
            assert exc.status == 200
            assert "truncated after 10 pages" in render_exception_for_display(exc)
        else:
            assert "threads" not in result["unavailable"]

    def test_invalid_pr_number(self, mock_manager: PullRequestManager) -> None:
        """pr_number=0 → empty PRFeedback."""
        result = mock_manager.get_pr_feedback(0)

        assert result["unresolved_threads"] == []
        assert result["resolved_thread_count"] == 0
        assert result["changes_requested"] == []
        assert result["conversation_comments"] == []
        assert result["alerts"] == []
        assert result["unavailable"] == {}
        assert result["skipped"] == {}


class TestAlertSkipStatus:
    """Direct unit tests for `alert_skip_status`."""

    @pytest.mark.parametrize(
        ("exc", "expected"),
        [
            (GithubException(403, {"message": "forbidden"}, None), 403),
            (GithubException(404, {"message": "no analysis found"}, None), 404),
            (UnknownObjectException(404, {"message": "Not Found"}, None), 404),
            (
                GithubException(
                    403,
                    {"message": "API rate limit exceeded"},
                    {
                        "x-ratelimit-remaining": "0",
                        "x-ratelimit-resource": "core",
                        "x-ratelimit-reset": str(int(time.time()) + 600),
                    },
                ),
                None,
            ),
            (make_retry_error(403), None),
            (make_retry_error(500), None),
            (RetryError(), None),
            (GithubException(500, {"message": "server error"}, None), None),
            (ValueError("x"), None),
        ],
        ids=[
            "403",
            "404",
            "unknown-object-404",
            "403-rate-limit",
            "retry-403",
            "retry-500",
            "retry-unknown",
            "500",
            "value-error",
        ],
    )
    def test_alert_skip_status(self, exc: BaseException, expected: int | None) -> None:
        """Only a non-rate-limit 403/404 is a skip; it returns that status."""
        assert alert_skip_status(exc) == expected


@pytest.mark.git_integration
class TestMergeableStateField:
    """Verify mergeable_state flows through PullRequestData unchanged."""

    @pytest.mark.parametrize(
        "state_value", ["clean", "dirty", "unstable", "blocked", None]
    )
    @patch("mcp_workspace.github_operations._client.Github")
    def test_get_pull_request_mergeable_state_flows_through(
        self,
        mock_github: Mock,
        state_value: Any,
        tmp_path: Path,
    ) -> None:
        """mergeable_state flows from PyGithub PR to PullRequestData unchanged."""
        git_dir = tmp_path / "git_dir"
        git_dir.mkdir()
        repo = git.Repo.init(git_dir)
        repo.create_remote("origin", "https://github.com/test/repo.git")

        mock_pr = MagicMock()
        mock_pr.number = 123
        mock_pr.title = "Test PR"
        mock_pr.body = "Test description"
        mock_pr.state = "open"
        mock_pr.head.ref = "feature-branch"
        mock_pr.base.ref = "main"
        mock_pr.html_url = "https://github.com/test/repo/pull/123"
        mock_pr.mergeable = True
        mock_pr.mergeable_state = state_value
        mock_pr.merged = False
        mock_pr.draft = False
        mock_pr.created_at.isoformat.return_value = "2023-01-01T00:00:00Z"
        mock_pr.updated_at.isoformat.return_value = "2023-01-01T00:00:00Z"
        mock_pr.user.login = "testuser"

        mock_repo = MagicMock()
        mock_repo.get_pull.return_value = mock_pr
        mock_github_client = MagicMock()
        mock_github_client.get_repo.return_value = mock_repo
        mock_github.return_value = mock_github_client

        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="dummy-token",
        ):
            manager = PullRequestManager(git_dir)
            result = manager.get_pull_request(123)
            assert result["mergeable_state"] == state_value


@pytest.mark.git_integration
class TestAuthorAssociationField:
    """Verify _pr_to_data maps author_association through normalization."""

    @pytest.mark.parametrize(
        ("raw", "expected"), [("OWNER", "OWNER"), (MagicMock(), None)]
    )
    @patch("mcp_workspace.github_operations._client.Github")
    def test_get_pull_request_author_association(
        self,
        mock_github: Mock,
        raw: Any,
        expected: Any,
        tmp_path: Path,
    ) -> None:
        """A str association flows through; a non-str value becomes None."""
        git_dir = tmp_path / "git_dir"
        git_dir.mkdir()
        repo = git.Repo.init(git_dir)
        repo.create_remote("origin", "https://github.com/test/repo.git")

        mock_pr = MagicMock()
        mock_pr.number = 123
        mock_pr.title = "Test PR"
        mock_pr.body = "Test description"
        mock_pr.state = "open"
        mock_pr.head.ref = "feature-branch"
        mock_pr.base.ref = "main"
        mock_pr.html_url = "https://github.com/test/repo/pull/123"
        mock_pr.user.login = "testuser"
        mock_pr.author_association = raw

        mock_repo = MagicMock()
        mock_repo.get_pull.return_value = mock_pr
        mock_github_client = MagicMock()
        mock_github_client.get_repo.return_value = mock_repo
        mock_github.return_value = mock_github_client

        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="dummy-token",
        ):
            manager = PullRequestManager(git_dir)
            result = manager.get_pull_request(123)
            assert result["author_association"] == expected
