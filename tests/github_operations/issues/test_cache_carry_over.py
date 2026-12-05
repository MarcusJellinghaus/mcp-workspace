"""Tests for carrying cached link fields over when an entry is rewritten.

A re-read issue comes back from the API without the ``blocked_by`` /
``sub_issues`` lists and their ``*_listed`` counts; every cache writer keeps
the previous entry's values through ``carry_over_links``.
"""

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations import GitHubRateLimitError
from mcp_workspace.github_operations.issues import CacheData, IssueData
from mcp_workspace.github_operations.issues._cache_io import _save_cache_file
from mcp_workspace.github_operations.issues.cache import (
    CACHE_SCHEMA_VERSION,
    get_all_cached_issues,
)
from mcp_workspace.github_operations.issues.cache_links import (
    LINK_FIELDS,
    carry_over_links,
)
from mcp_workspace.github_operations.issues.types import DependencyRef
from mcp_workspace.utils.repo_identifier import RepoIdentifier

_REPO = RepoIdentifier("owner", "repo")
_NOW = datetime(2025, 12, 31, 12, 0, 0, tzinfo=UTC)
_NOW_STR = "2025-12-31T12:00:00+00:00"
_OLD_STAMP = "2025-12-31T11:00:00+00:00"
_STALE_STAMP = "2025-12-29T11:00:00+00:00"
_COVERED_THROUGH = "2025-12-31T11:00:00+00:00"
_UPDATED_AT = "2025-12-31T09:00:00Z"
_NEW_UPDATED_AT = "2025-12-31T11:30:00Z"

_LINKS: dict[str, Any] = {
    "blocked_by": [{"repo_full_name": "owner/repo", "number": 90, "state": "open"}],
    "sub_issues": [
        {"repo_full_name": "owner/repo", "number": 91, "state": "closed"},
        {"repo_full_name": "owner/other", "number": 92, "state": "open"},
    ],
    "blocked_by_listed": {"open": 1, "total": 1},
    "sub_issues_listed": {"total": 2, "completed": 1},
}


def _issue(
    number: int,
    *,
    state: str = "open",
    blocked_by_open: int | None = 0,
    updated_at: str = _UPDATED_AT,
    links: bool = False,
) -> IssueData:
    """Build an IssueData, optionally holding the cached link fields."""
    issue = IssueData(
        number=number,
        state=state,
        labels=[],
        updated_at=updated_at,
        url=f"https://github.com/owner/repo/issues/{number}",
        title=f"Issue {number}",
        body="",
        assignees=[],
        user="testuser",
        created_at="2025-12-31T08:00:00Z",
        locked=False,
        author_association="OWNER",
        blocked_by_open=blocked_by_open,
        blocked_by_total=blocked_by_open,
        blocking_total=0,
    )
    if links:
        issue.update(copy.deepcopy(_LINKS))  # type: ignore[typeddict-item]
    return issue


def _seed(
    issues: dict[str, IssueData],
    *,
    last_checked: str = "2025-12-31T11:58:00+00:00",
    cached_at: dict[str, str] | None = None,
) -> CacheData:
    """Cache seed that stays on the incremental path under ``_NOW``."""
    stamps = dict.fromkeys(issues, _OLD_STAMP)
    stamps.update(cached_at or {})
    return {
        "last_checked": last_checked,
        "last_full_refresh": "2025-12-31T10:00:00+00:00",
        "updates_covered_through": _COVERED_THROUGH,
        "cached_at": stamps,
        "version": CACHE_SCHEMA_VERSION,
        "issues": issues,
    }


def _load(cache_file: Path) -> dict[str, Any]:
    with cache_file.open("r") as f:
        saved: dict[str, Any] = json.load(f)
    return saved


def _run(
    cache_file: Path,
    manager: Mock,
    seed: CacheData,
    *,
    force_refresh: bool = False,
    additional_issues: list[int] | None = None,
) -> dict[str, Any]:
    """Save the seed, run get_all_cached_issues at ``_NOW``, return saved JSON."""
    _save_cache_file(cache_file, seed)
    with (
        patch(
            "mcp_workspace.github_operations.issues.cache._get_cache_file_path",
            return_value=cache_file,
        ),
        patch(
            "mcp_workspace.github_operations.issues.cache.now_utc",
            return_value=_NOW,
        ),
    ):
        get_all_cached_issues(
            _REPO,
            manager,
            force_refresh=force_refresh,
            additional_issues=additional_issues,
        )
    return _load(cache_file)


def _assert_links(entry: dict[str, Any]) -> None:
    for field, value in _LINKS.items():
        assert entry[field] == value, field


class TestCarryOverLinks:
    """Unit tests of carry_over_links."""

    def test_copies_the_list_fields(self) -> None:
        result = carry_over_links(_issue(1), _issue(1, links=True))

        assert set(LINK_FIELDS) == {
            "blocked_by",
            "sub_issues",
            "blocked_by_listed",
            "sub_issues_listed",
            "sub_issues_relist_pending",
        }
        _assert_links(dict(result))

    def test_copies_relist_pending_marker(self) -> None:
        previous = _issue(1, links=True)
        previous["sub_issues_relist_pending"] = True

        result = carry_over_links(_issue(1), previous)

        assert result.get("sub_issues_relist_pending") is True
        _assert_links(dict(result))

    def test_previous_none_returns_new(self) -> None:
        new = _issue(1)

        assert carry_over_links(new, None) is new

    def test_previous_without_links_returns_new(self) -> None:
        new = _issue(1)

        assert carry_over_links(new, _issue(1)) is new

    def test_new_field_keeps_its_own_value(self) -> None:
        own = [{"repo_full_name": "owner/repo", "number": 5, "state": "closed"}]
        new = _issue(1)
        new["blocked_by"] = own  # type: ignore[typeddict-item]

        result = carry_over_links(new, _issue(1, links=True))

        assert result["blocked_by"] == own
        assert result["sub_issues"] == _LINKS["sub_issues"]

    def test_inputs_not_mutated(self) -> None:
        new = _issue(1, state="closed")
        previous = _issue(1, links=True)
        new_before = copy.deepcopy(new)
        previous_before = copy.deepcopy(previous)

        result = carry_over_links(new, previous)

        assert new == new_before
        assert previous == previous_before
        assert result is not new
        assert result["state"] == "closed"


class TestCarryOverThroughCache:
    """get_all_cached_issues keeps the link fields of every rewritten entry."""

    def test_incremental_list_keeps_links(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = [
            _issue(1, blocked_by_open=1, updated_at=_NEW_UPDATED_AT)
        ]

        saved = _run(
            tmp_path / "cache.json",
            mock_cache_issue_manager,
            _seed({"1": _issue(1, blocked_by_open=1, links=True)}),
        )

        mock_cache_issue_manager.list_dependencies.assert_not_called()
        assert saved["issues"]["1"]["updated_at"] == _NEW_UPDATED_AT
        _assert_links(saved["issues"]["1"])

    def test_blocked_reread_keeps_links(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []
        mock_cache_issue_manager.get_issue.return_value = _issue(
            2, blocked_by_open=1, updated_at=_NEW_UPDATED_AT
        )

        saved = _run(
            tmp_path / "cache.json",
            mock_cache_issue_manager,
            _seed({"2": _issue(2, blocked_by_open=1, links=True)}),
        )

        mock_cache_issue_manager.get_issue.assert_called_once_with(2)
        assert saved["cached_at"]["2"] == _NOW_STR
        assert saved["issues"]["2"]["updated_at"] == _NEW_UPDATED_AT
        _assert_links(saved["issues"]["2"])

    def test_full_refresh_open_list_keeps_links(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = [
            _issue(1, blocked_by_open=1, updated_at=_NEW_UPDATED_AT)
        ]
        # A full refresh re-lists every open blocked issue; same refs as cached.
        mock_cache_issue_manager.list_dependencies.return_value = [
            DependencyRef("owner/repo", 90, "open")
        ]

        saved = _run(
            tmp_path / "cache.json",
            mock_cache_issue_manager,
            _seed({"1": _issue(1, blocked_by_open=1, links=True)}),
            force_refresh=True,
        )

        assert saved["last_full_refresh"] == _NOW_STR
        assert saved["issues"]["1"]["updated_at"] == _NEW_UPDATED_AT
        _assert_links(saved["issues"]["1"])

    def test_full_refresh_put_back_session_issue_keeps_links(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []
        mock_cache_issue_manager.get_issue.return_value = _issue(
            5, state="closed", updated_at=_NEW_UPDATED_AT
        )
        seed = _seed({"5": _issue(5, links=True)})
        seed["last_full_refresh"] = "2025-12-29T10:00:00+00:00"

        saved = _run(
            tmp_path / "cache.json",
            mock_cache_issue_manager,
            seed,
            additional_issues=[5],
        )

        mock_cache_issue_manager.get_issue.assert_called_once_with(5)
        assert saved["last_full_refresh"] == _NOW_STR
        assert saved["issues"]["5"]["state"] == "closed"
        assert saved["cached_at"]["5"] == _NOW_STR
        _assert_links(saved["issues"]["5"])

    @pytest.mark.parametrize(
        "last_checked",
        ["2025-12-31T11:58:00+00:00", "2025-12-31T11:59:40+00:00"],
        ids=["incremental", "duplicate-protection"],
    )
    def test_stale_additional_issue_keeps_links(
        self, last_checked: str, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []
        mock_cache_issue_manager.get_issue.return_value = _issue(
            3, state="closed", updated_at=_NEW_UPDATED_AT
        )

        saved = _run(
            tmp_path / "cache.json",
            mock_cache_issue_manager,
            _seed(
                {"3": _issue(3, links=True)},
                last_checked=last_checked,
                cached_at={"3": _STALE_STAMP},
            ),
            additional_issues=[3],
        )

        mock_cache_issue_manager.get_issue.assert_called_once_with(3)
        assert saved["issues"]["3"]["state"] == "closed"
        assert saved["cached_at"]["3"] == _NOW_STR
        _assert_links(saved["issues"]["3"])

    def test_full_refresh_rate_limit_keeps_old_lists(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        original = GithubException(
            403, {"message": "API rate limit exceeded"}, {"X-RateLimit-Remaining": "0"}
        )
        mock_cache_issue_manager._list_issues_no_error_handling.side_effect = original
        cache_file = tmp_path / "cache.json"

        with pytest.raises(GitHubRateLimitError) as info:
            _run(
                cache_file,
                mock_cache_issue_manager,
                _seed({"1": _issue(1, links=True)}),
                force_refresh=True,
            )

        assert info.value.__cause__ is original
        _assert_links(_load(cache_file)["issues"]["1"])
