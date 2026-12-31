"""Unit tests for IssueManager reads that raise on failure."""

import logging
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from github.GithubException import GithubException
from requests.exceptions import ConnectionError as RequestsConnectionError

from mcp_workspace.github_operations.base_manager import (
    IssueIdentityMismatchError,
    clear_repository_cache,
)
from mcp_workspace.github_operations.issues import IssueManager

from .._issue_test_helpers import make_mock_issue

REASON = "network error: ConnectionError"
_PARSE_PATH = "mcp_workspace.github_operations.issues.manager._parse_base_branch_fields"


def _issue(number: int = 5, **raw: Any) -> MagicMock:
    """Mock issue with plain attributes and a raw payload dict."""
    issue = make_mock_issue(number)
    issue.title = f"Issue {number}"
    issue.body = ""
    issue.state = "open"
    issue.labels = []
    issue.assignees = []
    issue.user.login = "owner"
    issue.created_at = None
    issue.updated_at = None
    issue.html_url = f"https://github.com/test/repo/issues/{number}"
    issue.locked = False
    issue._rawData = {"number": number, **raw}
    return issue


def _comment(comment_id: int, body: str) -> MagicMock:
    """Mock comment with plain attributes."""
    comment = MagicMock()
    comment.id = comment_id
    comment.body = body
    comment.user.login = "owner"
    comment.created_at = None
    comment.updated_at = None
    comment.html_url = (
        f"https://github.com/test/repo/issues/5#issuecomment-{comment_id}"
    )
    comment.author_association = "OWNER"
    return comment


def _unreachable(manager: IssueManager) -> Any:
    """Patch the repository lookup to fail with REASON stored."""
    manager._last_repository_error = REASON
    return patch.object(manager, "_get_repository", return_value=None)


def _rate_limit() -> GithubException:
    return GithubException(429, {"message": "Too Many Requests"}, None)


def _has_error_with_traceback(caplog: pytest.LogCaptureFixture) -> bool:
    """Whether an ERROR record carrying exc_info was captured."""
    return any(
        record.levelno == logging.ERROR and record.exc_info for record in caplog.records
    )


def test_list_no_error_handling_raises_with_reason(
    mock_issue_manager: IssueManager,
) -> None:
    """A failed repository lookup raises with the stored reason."""
    manager = mock_issue_manager

    with _unreachable(manager):
        with pytest.raises(RuntimeError, match="Failed to get repository") as info:
            manager._list_issues_no_error_handling()

    assert REASON in str(info.value)


def test_list_issues_keeps_empty_default(mock_issue_manager: IssueManager) -> None:
    """list_issues still turns a failed repository lookup into []."""
    manager = mock_issue_manager

    with _unreachable(manager):
        assert manager.list_issues() == []


class TestGetIssueOrRaise:
    """``get_issue_or_raise`` lets every failure through."""

    def test_returns_issue_data(self, mock_issue_manager: IssueManager) -> None:
        """An existing issue is returned with its payload fields."""
        mock_issue_manager._repository.get_issue.return_value = _issue(5)

        data = mock_issue_manager.get_issue_or_raise(5)

        assert data["number"] == 5
        assert data["title"] == "Issue 5"
        assert data["base_branch"] is None

    def test_accepts_pull_request(self, mock_issue_manager: IssueManager) -> None:
        """A pull request number is read like an issue, as get_issue does."""
        mock_issue_manager._repository.get_issue.return_value = _issue(
            5, pull_request={"url": "https://api.github.com/repos/test/repo/pulls/5"}
        )

        assert mock_issue_manager.get_issue_or_raise(5)["number"] == 5

    @pytest.mark.parametrize(
        "error",
        [
            GithubException(404, {"message": "Not Found"}, None),
            RequestsConnectionError("network down"),
        ],
        ids=["404", "connection"],
    )
    def test_errors_propagate_unchanged(
        self, mock_issue_manager: IssueManager, error: Exception
    ) -> None:
        """The original exception reaches the caller."""
        mock_issue_manager._repository.get_issue.side_effect = error

        with pytest.raises(type(error)) as info:
            mock_issue_manager.get_issue_or_raise(5)

        assert info.value is error

    def test_unreachable_repository_raises_with_reason(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A failed repository lookup is a RuntimeError carrying the reason."""
        with _unreachable(mock_issue_manager):
            with pytest.raises(RuntimeError) as info:
                mock_issue_manager.get_issue_or_raise(5)

        assert REASON in str(info.value)

    def test_repository_404_stays_repository_error(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A 404 on the repository is not reported as a missing issue."""
        manager = mock_issue_manager
        manager._repository = None
        clear_repository_cache()
        client = MagicMock()
        client.get_repo.side_effect = GithubException(
            404, {"message": "Not Found"}, None
        )
        manager._cached_github_client = client

        with pytest.raises(RuntimeError) as info:
            manager.get_issue_or_raise(5)

        assert "GitHub API error 404" in str(info.value)

    def test_404_logs_error_with_traceback(
        self, mock_issue_manager: IssueManager, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A missing issue is logged at ERROR with a traceback before it raises."""
        mock_issue_manager._repository.get_issue.side_effect = GithubException(
            404, {"message": "Not Found"}, None
        )

        with caplog.at_level(logging.DEBUG):
            with pytest.raises(GithubException):
                mock_issue_manager.get_issue_or_raise(5)

        assert _has_error_with_traceback(caplog)


class TestFindIssue:
    """``find_issue`` returns None for a missing issue and raises the rest."""

    @pytest.mark.parametrize(
        "raw",
        [
            {},
            {"pull_request": {"url": "https://api.github.com/repos/test/repo/pulls/5"}},
        ],
        ids=["issue", "pull_request"],
    )
    def test_returns_same_data_as_get_issue_or_raise(
        self, mock_issue_manager: IssueManager, raw: dict[str, Any]
    ) -> None:
        """An existing issue or pull request yields the get_issue_or_raise data."""
        mock_issue_manager._repository.get_issue.return_value = _issue(5, **raw)

        found = mock_issue_manager.find_issue(5)

        assert found == mock_issue_manager.get_issue_or_raise(5)
        assert found is not None
        assert found["number"] == 5

    @pytest.mark.parametrize("status", [404, 410])
    def test_missing_issue_returns_none_without_warning(
        self,
        mock_issue_manager: IssueManager,
        caplog: pytest.LogCaptureFixture,
        status: int,
    ) -> None:
        """A 404 or 410 on the issue read is None, with nothing at WARNING+."""
        mock_issue_manager._repository.get_issue.side_effect = GithubException(
            status, {"message": "Not Found"}, None
        )

        with caplog.at_level(logging.DEBUG):
            assert mock_issue_manager.find_issue(5) is None

        assert not [r for r in caplog.records if r.levelno >= logging.WARNING]

    @pytest.mark.parametrize(
        "error",
        [
            GithubException(403, {"message": "Forbidden"}, None),
            GithubException(500, {"message": "Server Error"}, None),
            _rate_limit(),
            RequestsConnectionError("network down"),
        ],
        ids=["403", "500", "rate_limit", "connection"],
    )
    def test_other_errors_raise_and_log_error(
        self,
        mock_issue_manager: IssueManager,
        caplog: pytest.LogCaptureFixture,
        error: Exception,
    ) -> None:
        """Any other failure reaches the caller and is logged at ERROR."""
        mock_issue_manager._repository.get_issue.side_effect = error

        with caplog.at_level(logging.DEBUG):
            with pytest.raises(type(error)) as info:
                mock_issue_manager.find_issue(5)

        assert info.value is error
        assert _has_error_with_traceback(caplog)

    def test_invalid_number_raises(self, mock_issue_manager: IssueManager) -> None:
        """An invalid issue number is a ValueError, not None."""
        with pytest.raises(ValueError):
            mock_issue_manager.find_issue(0)

    def test_transferred_issue_raises(self, mock_issue_manager: IssueManager) -> None:
        """An issue answered from another repository raises."""
        mock_issue_manager._repository.get_issue.return_value = make_mock_issue(
            5, "other/repo"
        )

        with pytest.raises(IssueIdentityMismatchError):
            mock_issue_manager.find_issue(5)

    def test_inaccessible_repository_raises(
        self, mock_issue_manager: IssueManager, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A 404 on the repository lookup raises instead of returning None."""
        manager = mock_issue_manager
        manager._repository = None
        clear_repository_cache()
        client = MagicMock()
        client.get_repo.side_effect = GithubException(
            404, {"message": "Not Found"}, None
        )
        manager._cached_github_client = client

        with caplog.at_level(logging.DEBUG):
            with pytest.raises(RuntimeError):
                manager.find_issue(5)

        assert _has_error_with_traceback(caplog)


class TestGetIssueNoErrorHandlingViaReadIssue:
    """``_get_issue_no_error_handling`` keeps rejecting pull requests."""

    def test_pull_request_rejected_before_base_branch_lookup(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """The PR check runs before the trust lookup, which costs a request."""
        mock_issue_manager._repository.get_issue.return_value = _issue(
            5, pull_request={"url": "https://api.github.com/repos/test/repo/pulls/5"}
        )

        with patch(_PARSE_PATH) as parse:
            with pytest.raises(ValueError, match="pull request"):
                mock_issue_manager._get_issue_no_error_handling(5)

        parse.assert_not_called()

    def test_unreachable_repository_raises_with_reason(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """The cache sees the reason the repository lookup failed."""
        with _unreachable(mock_issue_manager):
            with pytest.raises(RuntimeError) as info:
                mock_issue_manager._get_issue_no_error_handling(5)

        assert REASON in str(info.value)


class TestGetCommentsOrRaise:
    """``get_comments_or_raise`` lets every failure through."""

    def test_returns_comments(self, mock_issue_manager: IssueManager) -> None:
        """Each comment is converted in API order."""
        issue = make_mock_issue(5)
        issue.get_comments.return_value = [_comment(1, "a"), _comment(2, "b")]
        mock_issue_manager._repository.get_issue.return_value = issue

        comments = mock_issue_manager.get_comments_or_raise(5)

        assert [c["id"] for c in comments] == [1, 2]
        assert [c["body"] for c in comments] == ["a", "b"]

    def test_issue_without_comments_returns_empty(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """An empty list means the issue has no comments."""
        issue = make_mock_issue(5)
        issue.get_comments.return_value = []
        mock_issue_manager._repository.get_issue.return_value = issue

        assert mock_issue_manager.get_comments_or_raise(5) == []

    def test_server_error_propagates(self, mock_issue_manager: IssueManager) -> None:
        """A 500 while listing comments reaches the caller."""
        error = GithubException(500, {"message": "Server Error"}, None)
        issue = make_mock_issue(5)
        issue.get_comments.side_effect = error
        mock_issue_manager._repository.get_issue.return_value = issue

        with pytest.raises(GithubException) as info:
            mock_issue_manager.get_comments_or_raise(5)

        assert info.value is error

    def test_unreachable_repository_raises_with_reason(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A failed repository lookup is a RuntimeError carrying the reason."""
        with _unreachable(mock_issue_manager):
            with pytest.raises(RuntimeError) as info:
                mock_issue_manager.get_comments_or_raise(5)

        assert REASON in str(info.value)


class TestWrappersKeepDefaults:
    """``get_issue`` / ``get_comments`` keep their defaults for existing callers."""

    def test_get_issue_404_returns_empty(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A missing issue still yields number 0."""
        mock_issue_manager._repository.get_issue.side_effect = GithubException(
            404, {"message": "Not Found"}, None
        )

        assert mock_issue_manager.get_issue(5)["number"] == 0

    def test_get_issue_unreachable_returns_empty(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """An unreachable repository still yields number 0."""
        with _unreachable(mock_issue_manager):
            assert mock_issue_manager.get_issue(5)["number"] == 0

    def test_get_comments_500_returns_empty(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A server error still yields []."""
        issue = make_mock_issue(5)
        issue.get_comments.side_effect = GithubException(
            500, {"message": "Server Error"}, None
        )
        mock_issue_manager._repository.get_issue.return_value = issue

        assert mock_issue_manager.get_comments(5) == []

    def test_get_comments_unreachable_returns_empty(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """An unreachable repository still yields []."""
        with _unreachable(mock_issue_manager):
            assert mock_issue_manager.get_comments(5) == []

    def test_get_issue_rate_limit_propagates(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A rate limit is never turned into the default."""
        mock_issue_manager._repository.get_issue.side_effect = _rate_limit()

        with pytest.raises(GithubException):
            mock_issue_manager.get_issue(5)

    def test_get_comments_rate_limit_propagates(
        self, mock_issue_manager: IssueManager
    ) -> None:
        """A rate limit is never turned into the default."""
        mock_issue_manager._repository.get_issue.side_effect = _rate_limit()

        with pytest.raises(GithubException):
            mock_issue_manager.get_comments(5)
