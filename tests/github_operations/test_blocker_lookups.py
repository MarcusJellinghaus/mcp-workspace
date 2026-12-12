"""Tests for blocker_lookups, the blocker data behind the sub-issue rows."""

from unittest.mock import MagicMock

from github import GithubException

from mcp_workspace.github_operations.issues.types import DependencyRef
from mcp_workspace.toolset._github_common import BlockerLookup, blocker_lookups

from ._github_read_tools_helpers import make_child, make_sub_manager, rate_limit_error


def test_unblocked_and_closed_children_need_no_lookup() -> None:
    """An unblocked child and a closed blocked child get no refs and no request."""
    children = [make_child(12), make_child(13, state="closed", blocked_by=1)]
    mock_mgr = make_sub_manager(MagicMock(), children)

    lookups, rate_limited = blocker_lookups(mock_mgr, children)

    assert lookups == [BlockerLookup(0, None), BlockerLookup(0, None)]
    assert rate_limited is False
    mock_mgr.list_dependencies.assert_not_called()


def test_blocked_open_child_gets_its_refs() -> None:
    """An open child with an open blocker gets the count and the looked-up refs."""
    children = [make_child(12, blocked_by=1)]
    mock_mgr = make_sub_manager(MagicMock(), children)
    ref = DependencyRef("owner/repo", 3, "open")
    mock_mgr.list_dependencies.return_value = [ref]

    lookups, rate_limited = blocker_lookups(mock_mgr, children)

    assert lookups == [BlockerLookup(1, [ref])]
    assert rate_limited is False
    mock_mgr.list_dependencies.assert_called_once_with("owner/repo", 12, "blocked_by")


def test_lookup_error_costs_only_that_row() -> None:
    """A failed lookup leaves refs None; the next child is still looked up."""
    children = [make_child(12, blocked_by=2), make_child(13, blocked_by=1)]
    mock_mgr = make_sub_manager(MagicMock(), children)
    ref = DependencyRef("owner/repo", 4, "open")
    mock_mgr.list_dependencies.side_effect = [
        GithubException(404, {"message": "Not Found"}, None),
        [ref],
    ]

    lookups, rate_limited = blocker_lookups(mock_mgr, children)

    assert lookups == [BlockerLookup(2, None), BlockerLookup(1, [ref])]
    assert rate_limited is False
    assert mock_mgr.list_dependencies.call_count == 2


def test_rate_limit_stops_later_lookups() -> None:
    """After a rate limit, later rows keep their count without a lookup."""
    children = [make_child(12, blocked_by=2), make_child(13, blocked_by=1)]
    mock_mgr = make_sub_manager(MagicMock(), children)
    mock_mgr.list_dependencies.side_effect = rate_limit_error()

    lookups, rate_limited = blocker_lookups(mock_mgr, children)

    assert lookups == [BlockerLookup(2, None), BlockerLookup(1, None)]
    assert rate_limited is True
    mock_mgr.list_dependencies.assert_called_once_with("owner/repo", 12, "blocked_by")
