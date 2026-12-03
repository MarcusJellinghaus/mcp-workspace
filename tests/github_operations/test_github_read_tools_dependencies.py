"""Tests for the dependency lines of github_issue_view."""

from unittest.mock import MagicMock, patch

import pytest
from github import GithubException

from mcp_workspace.github_operations.issues.types import DependencyRef, IssueData
from tests.conftest import ToolMap

from ._github_read_tools_helpers import make_issue

_MANAGER = "mcp_workspace.github_operations.issues.IssueManager"


def _issue(
    blocked_by_total: int | None = None,
    blocking_total: int | None = None,
    blocked_by_open: int | None = None,
) -> IssueData:
    issue = make_issue()
    issue["blocked_by_open"] = blocked_by_open
    issue["blocked_by_total"] = blocked_by_total
    issue["blocking_total"] = blocking_total
    return issue


def _manager(mock_manager_cls: MagicMock, issue: IssueData) -> MagicMock:
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = issue
    mock_mgr.get_comments.return_value = []
    mock_mgr._get_repository.return_value.full_name = "owner/repo"
    mock_manager_cls.return_value = mock_mgr
    return mock_mgr


def _rate_limit() -> GithubException:
    return GithubException(
        403,
        {"message": "API rate limit exceeded"},
        {"x-ratelimit-remaining": "0", "x-ratelimit-resource": "core"},
    )


@pytest.mark.parametrize("total", [0, None])
@patch(_MANAGER)
def test_view_without_links_makes_no_request(
    mock_manager_cls: MagicMock, tools: ToolMap, total: int | None
) -> None:
    """Totals of 0 or None render no lines and cost no lookup."""
    mock_mgr = _manager(mock_manager_cls, _issue(total, total, total))

    result = tools["github_issue_view"](number=42)

    assert "Blocked by:" not in result
    assert "Blocking:" not in result
    mock_mgr.list_dependencies.assert_not_called()
    mock_mgr._get_repository.assert_not_called()


@patch(_MANAGER)
def test_view_with_keys_missing_makes_no_request(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """An IssueData without the dependency keys renders no lines."""
    mock_mgr = _manager(mock_manager_cls, make_issue())

    result = tools["github_issue_view"](number=42)

    assert "Blocked by:" not in result
    assert "Blocking:" not in result
    mock_mgr.list_dependencies.assert_not_called()
    mock_mgr._get_repository.assert_not_called()


@patch(_MANAGER)
def test_view_renders_refs_with_states(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Open, closed and cross-repo blockers render with their states."""
    mock_mgr = _manager(mock_manager_cls, _issue(3, 0, 1))
    mock_mgr.list_dependencies.return_value = [
        DependencyRef("owner/repo", 12, "open"),
        DependencyRef("Owner/Repo", 13, "closed"),
        DependencyRef("other/proj", 7, "closed"),
    ]

    result = tools["github_issue_view"](number=42)

    assert "Blocked by: #12 (open), #13 (closed), other/proj#7 (closed)" in result
    assert "Blocking:" not in result
    mock_mgr.list_dependencies.assert_called_once_with("owner/repo", 42, "blocked_by")


@patch(_MANAGER)
def test_view_partial_and_empty_lists(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Fewer readable links than the total → suffix; none readable → count."""
    mock_mgr = _manager(mock_manager_cls, _issue(2, 2, 1))
    mock_mgr.list_dependencies.side_effect = [
        [DependencyRef("owner/repo", 12, "open")],
        [],
    ]

    result = tools["github_issue_view"](number=42)

    assert "Blocked by: #12 (open) (+1 not readable)" in result
    assert "Blocking: none readable (2 total)" in result


@patch(_MANAGER)
def test_view_lookup_failure_renders_unknown(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A non-rate-limit failure renders unknown; the view still renders."""
    mock_mgr = _manager(mock_manager_cls, _issue(1, 1, 1))
    mock_mgr.list_dependencies.side_effect = [
        GithubException(404, {"message": "Not Found"}, None),
        [DependencyRef("owner/repo", 50, "open")],
    ]

    result = tools["github_issue_view"](number=42)

    assert "Test issue" in result
    assert "Blocked by: unknown (lookup failed)" in result
    assert "Blocking: #50 (open)" in result
    assert mock_mgr.list_dependencies.call_count == 2


@patch(_MANAGER)
def test_view_rate_limit_skips_further_lookups(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """The first rate limit marks that lookup failed and skips the next one."""
    mock_mgr = _manager(mock_manager_cls, _issue(2, 3, 1))
    mock_mgr.list_dependencies.side_effect = _rate_limit()

    result = tools["github_issue_view"](number=42)

    assert "Test issue" in result
    assert "Blocked by: unknown (lookup failed)" in result
    assert "Blocking: 3 total" in result
    mock_mgr.list_dependencies.assert_called_once_with("owner/repo", 42, "blocked_by")


@patch(_MANAGER)
def test_view_only_blocking_runs_one_lookup(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Only a positive blocking total triggers only the blocking lookup."""
    mock_mgr = _manager(mock_manager_cls, _issue(0, 1, 0))
    mock_mgr.list_dependencies.return_value = [DependencyRef("owner/repo", 9, "open")]

    result = tools["github_issue_view"](number=42)

    assert "Blocked by:" not in result
    assert "Blocking: #9 (open)" in result
    mock_mgr.list_dependencies.assert_called_once_with("owner/repo", 42, "blocking")


@patch(_MANAGER)
def test_view_repo_unresolved_falls_back_to_identifier(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """An unresolvable repository falls back to the configured identifier."""
    mock_mgr = _manager(mock_manager_cls, _issue(1, 0, 1))
    mock_mgr._get_repository.return_value = None
    mock_mgr.repo_identifier.full_name = "conf/repo"
    mock_mgr.list_dependencies.return_value = [DependencyRef("conf/repo", 4, "open")]

    result = tools["github_issue_view"](number=42)

    assert "Blocked by: #4 (open)" in result
    mock_mgr.list_dependencies.assert_called_once_with("conf/repo", 42, "blocked_by")
