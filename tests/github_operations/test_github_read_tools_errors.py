"""Tests for how github_issue_view and github_issue_list report failed reads."""

import time
from collections.abc import Generator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from github.GithubException import GithubException
from requests.exceptions import ConnectionError as RequestsConnectionError

from mcp_workspace.github_operations.issues.graphql_reads import IssueLinks
from mcp_workspace.github_operations.issues.issue_prs import IssuePRs
from mcp_workspace.toolset._github_common import tool_error
from tests.conftest import ToolMap

from ._github_read_tools_helpers import QUERY_ISSUE_LINKS, make_comment, make_issue

ISSUE_MANAGER = "mcp_workspace.github_operations.issues.IssueManager"
REPO_FAILURE = (
    "Failed to get repository (tried https://api.github.com): "
    "network error: ConnectionError"
)


@pytest.fixture(autouse=True)
def links_lookup() -> Generator[MagicMock, None, None]:
    """Stub the issue-links query."""
    with patch(QUERY_ISSUE_LINKS, return_value=IssueLinks(IssuePRs())) as lookup:
        yield lookup


@pytest.fixture
def mgr() -> Generator[MagicMock, None, None]:
    """A manager whose reads succeed unless a test makes them fail."""
    with patch(ISSUE_MANAGER) as cls:
        manager = cls.return_value
        manager.repo_identifier.full_name = "owner/repo"
        manager.get_issue_for_view.return_value = (make_issue(), [make_comment()])
        manager._list_issues_no_error_handling.return_value = []
        yield manager


# =============================================================================
# github_issue_view
# =============================================================================


def test_view_connection_error_is_not_not_found(mgr: MagicMock, tools: ToolMap) -> None:
    mgr.get_issue_for_view.side_effect = RequestsConnectionError("secret")

    result = tools["github_issue_view"](number=42)

    assert result == "Error: network error: ConnectionError"
    assert "not found" not in result
    mgr._get_repository.assert_not_called()


@pytest.mark.parametrize("status", [404, 410])
def test_view_missing_issue_is_not_found(
    mgr: MagicMock, tools: ToolMap, status: int
) -> None:
    mgr.get_issue_for_view.side_effect = GithubException(
        status, {"message": "Not Found"}, None
    )

    result = tools["github_issue_view"](number=999)

    assert result == "Error: Issue #999 not found in owner/repo"
    mgr._get_repository.assert_not_called()


def test_view_server_error_names_status(mgr: MagicMock, tools: ToolMap) -> None:
    mgr.get_issue_for_view.side_effect = GithubException(
        502, {"message": "Bad Gateway"}, None
    )

    result = tools["github_issue_view"](number=42)

    assert result == "Error: GitHub API error 502: Bad Gateway"


def test_view_failed_comments_fail_the_view(
    mgr: MagicMock, links_lookup: MagicMock, project_dir: Path, tools: ToolMap
) -> None:
    mgr.get_issue_for_view.side_effect = RequestsConnectionError()
    target = ".scratch/issue-42.md"

    result = tools["github_issue_view"](number=42, body_file=target)

    assert result == "Error: network error: ConnectionError"
    assert "Test issue" not in result
    assert not (project_dir / target).exists()
    links_lookup.assert_not_called()


def test_view_without_comments_asks_for_none(mgr: MagicMock, tools: ToolMap) -> None:
    mgr.get_issue_for_view.return_value = (make_issue(), [])

    result = tools["github_issue_view"](number=42, include_comments=False)

    assert result.startswith("# #42")
    assert "Error:" not in result
    mgr.get_issue_for_view.assert_called_once_with(42, False)


def test_view_rate_limit_matches_tool_error(mgr: MagicMock, tools: ToolMap) -> None:
    exc = GithubException(
        403,
        {"message": "API rate limit exceeded"},
        {
            "x-ratelimit-remaining": "0",
            "x-ratelimit-resource": "core",
            "x-ratelimit-reset": str(int(time.time()) + 600),
        },
    )
    mgr.get_issue_for_view.side_effect = exc

    result = tools["github_issue_view"](number=42)

    assert result == tool_error(exc)
    assert "not found" not in result


# =============================================================================
# github_issue_list
# =============================================================================


def test_list_connection_error_is_not_empty(mgr: MagicMock, tools: ToolMap) -> None:
    mgr._list_issues_no_error_handling.side_effect = RequestsConnectionError()

    result = tools["github_issue_list"]()

    assert result == "Error: network error: ConnectionError"
    assert "No issues found" not in result


def test_list_repository_failure_keeps_url_and_reason(
    mgr: MagicMock, tools: ToolMap
) -> None:
    mgr._list_issues_no_error_handling.side_effect = RuntimeError(REPO_FAILURE)

    result = tools["github_issue_list"]()

    assert result == f"Error: {REPO_FAILURE}"


def test_list_empty_names_repo_without_request(mgr: MagicMock, tools: ToolMap) -> None:
    result = tools["github_issue_list"]()

    assert result == "No issues found in owner/repo."
    mgr._get_repository.assert_not_called()
