"""Tests for github_read_error: how a failed issue read is shown to the tool user."""

import time
from unittest.mock import MagicMock

import pytest
from github.GithubException import GithubException
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import Timeout

from mcp_workspace.github_operations import IssueIdentityMismatchError
from mcp_workspace.toolset._github_common import github_read_error, tool_error
from tests.github_operations.conftest import make_retry_error


@pytest.fixture
def manager() -> MagicMock:
    """A manager naming owner/repo without any request."""
    mgr = MagicMock()
    mgr.repo_identifier.full_name = "owner/repo"
    return mgr


@pytest.mark.parametrize("status", [404, 410])
def test_missing_issue_reads_not_found(manager: MagicMock, status: int) -> None:
    exc = GithubException(status, {"message": "Not Found"}, {})
    assert (
        github_read_error(exc, manager, number=7)
        == "Error: Issue #7 not found in owner/repo"
    )
    manager._get_repository.assert_not_called()


def test_404_on_listing_is_an_api_error(manager: MagicMock) -> None:
    exc = GithubException(404, {"message": "Not Found"}, {})
    assert github_read_error(exc, manager) == "Error: GitHub API error 404: Not Found"


def test_server_error_names_status_and_message(manager: MagicMock) -> None:
    exc = GithubException(500, {"message": "boom"}, {})
    assert (
        github_read_error(exc, manager, number=7) == "Error: GitHub API error 500: boom"
    )


def test_connection_error_hides_exception_text(manager: MagicMock) -> None:
    result = github_read_error(RequestsConnectionError("secret text"), manager, 7)
    assert result == "Error: network error: ConnectionError"
    assert "secret" not in result


def test_timeout_is_a_network_error(manager: MagicMock) -> None:
    assert github_read_error(Timeout(), manager, 7) == "Error: network error: Timeout"


def test_retry_error_after_server_errors_is_a_network_error(
    manager: MagicMock,
) -> None:
    assert (
        github_read_error(make_retry_error(502), manager, 7)
        == "Error: network error: RetryError"
    )


def test_rate_limit_matches_tool_error(manager: MagicMock) -> None:
    exc = GithubException(
        403,
        {"message": "API rate limit exceeded"},
        {
            "x-ratelimit-remaining": "0",
            "x-ratelimit-resource": "core",
            "x-ratelimit-reset": str(int(time.time()) + 600),
        },
    )
    result = github_read_error(exc, manager, number=7)
    assert result == tool_error(exc)
    assert "not found" not in result


def test_repository_failure_keeps_its_reason(manager: MagicMock) -> None:
    message = (
        "Failed to get repository (tried https://api.github.com): "
        "network error: ConnectionError"
    )
    assert github_read_error(RuntimeError(message), manager, 7) == f"Error: {message}"


def test_unknown_error_renders_its_text(manager: MagicMock) -> None:
    assert github_read_error(RuntimeError("boom"), manager, 7) == "Error: boom"


def test_identity_mismatch_renders_its_text(manager: MagicMock) -> None:
    exc = IssueIdentityMismatchError("Issue #72 was transferred ...")
    assert (
        github_read_error(exc, manager, number=72)
        == "Error: Issue #72 was transferred ..."
    )


def test_never_requests_the_repository(manager: MagicMock) -> None:
    for exc in (
        GithubException(404, {"message": "Not Found"}, {}),
        GithubException(500, {"message": "boom"}, {}),
        RequestsConnectionError(),
        RuntimeError("boom"),
    ):
        github_read_error(exc, manager, number=7)
    manager._get_repository.assert_not_called()
