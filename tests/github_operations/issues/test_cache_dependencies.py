"""Tests for the cache re-read of issues cached as blocked."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations import GitHubRateLimitError
from mcp_workspace.github_operations.base_manager import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues import CacheData, IssueData, IssueManager
from mcp_workspace.github_operations.issues._cache_io import _save_cache_file
from mcp_workspace.github_operations.issues.cache import (
    CACHE_SCHEMA_VERSION,
    get_all_cached_issues,
)
from mcp_workspace.github_operations.issues.cache_dependencies import (
    BlockedSearch,
    reread_blocked_issues,
)
from mcp_workspace.utils.repo_identifier import RepoIdentifier

_MODULE = "mcp_workspace.github_operations.issues.cache_dependencies"
_REPO = RepoIdentifier("owner", "repo")
_NOW = datetime(2025, 12, 31, 12, 0, 0, tzinfo=UTC)
_NOW_STR = "2025-12-31T12:00:00+00:00"
_OLD_STAMP = "2025-12-31T11:00:00+00:00"
_YOUNG_STAMP = "2025-12-31T11:55:00+00:00"
_AT_LIMIT_STAMP = "2025-12-31T11:45:00+00:00"
_COVERED_THROUGH = "2025-12-31T11:00:00+00:00"
_UPDATED_AT = "2025-12-31T09:00:00Z"


def _issue(
    number: int,
    state: str = "open",
    blocked_by_open: int | None = 0,
    updated_at: str = _UPDATED_AT,
) -> IssueData:
    """Build an IssueData with dependency counts."""
    return IssueData(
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


def _seed(issues: dict[str, IssueData]) -> CacheData:
    """Cache seed that stays on the incremental path under ``_NOW``."""
    return {
        "last_checked": "2025-12-31T11:58:00+00:00",
        "last_full_refresh": "2025-12-31T10:00:00+00:00",
        "updates_covered_through": _COVERED_THROUGH,
        "cached_at": dict.fromkeys(issues, _OLD_STAMP),
        "version": CACHE_SCHEMA_VERSION,
        "issues": issues,
    }


def _run(
    cache_file: Path,
    manager: Mock,
    seed: CacheData,
    *,
    force_refresh: bool = False,
    additional_issues: list[int] | None = None,
) -> tuple[list[IssueData], dict[str, Any]]:
    """Save the seed, run get_all_cached_issues at ``_NOW``, return result + JSON."""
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
        result = get_all_cached_issues(
            RepoIdentifier.from_full_name("owner/repo"),
            manager,
            force_refresh=force_refresh,
            additional_issues=additional_issues,
        )
    with cache_file.open("r") as f:
        saved: dict[str, Any] = json.load(f)
    return result, saved


def _by_number(issues: list[IssueData]) -> dict[int, IssueData]:
    return {issue["number"]: issue for issue in issues}


class TestRereadThroughCache:
    """The incremental refresh re-reads open issues cached as blocked."""

    def test_blocker_closed_is_picked_up(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        """Same updated_at, blocked_by_open 1 -> 0: the cache shows 0."""
        cache_file = tmp_path / "cache.json"
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []
        mock_cache_issue_manager.find_issue.return_value = _issue(5, blocked_by_open=0)

        result, saved = _run(
            cache_file,
            mock_cache_issue_manager,
            _seed({"5": _issue(5, blocked_by_open=1)}),
        )

        mock_cache_issue_manager.find_issue.assert_called_once_with(5)
        assert _by_number(result)[5].get("blocked_by_open") == 0
        assert saved["issues"]["5"]["blocked_by_open"] == 0
        assert saved["cached_at"]["5"] == _NOW_STR
        assert saved["updates_covered_through"] == _COVERED_THROUGH

    def test_closed_result_stored_as_closed(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        cache_file = tmp_path / "cache.json"
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []
        mock_cache_issue_manager.find_issue.return_value = _issue(
            5, state="closed", blocked_by_open=1
        )

        result, saved = _run(
            cache_file,
            mock_cache_issue_manager,
            _seed({"5": _issue(5, blocked_by_open=1)}),
        )

        assert _by_number(result)[5]["state"] == "closed"
        assert saved["issues"]["5"]["state"] == "closed"

    def test_rate_limit_propagates(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        cache_file = tmp_path / "cache.json"
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []
        original = GithubException(
            403, {"message": "API rate limit exceeded"}, {"X-RateLimit-Remaining": "0"}
        )
        mock_cache_issue_manager.find_issue.side_effect = original

        with pytest.raises(GitHubRateLimitError) as info:
            _run(
                cache_file,
                mock_cache_issue_manager,
                _seed({"5": _issue(5, blocked_by_open=1)}),
            )

        assert info.value.__cause__ is original

    def test_skips_unblocked_closed_and_unknown(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        cache_file = tmp_path / "cache.json"
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []

        _run(
            cache_file,
            mock_cache_issue_manager,
            _seed(
                {
                    "1": _issue(1, blocked_by_open=0),
                    "2": _issue(2, state="closed", blocked_by_open=1),
                    "3": _issue(3, blocked_by_open=None),
                }
            ),
        )

        mock_cache_issue_manager.find_issue.assert_not_called()

    def test_skips_issue_in_fresh_list(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        cache_file = tmp_path / "cache.json"
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = [
            _issue(5, blocked_by_open=1, updated_at="2025-12-31T11:30:00Z")
        ]

        _run(
            cache_file,
            mock_cache_issue_manager,
            _seed({"5": _issue(5, blocked_by_open=1)}),
        )

        mock_cache_issue_manager.find_issue.assert_not_called()

    def test_skips_additional_issue_fetched_this_call(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        """An additional issue fetched in step 2 is not read a second time."""
        cache_file = tmp_path / "cache.json"
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []
        mock_cache_issue_manager.find_issue.return_value = _issue(7, blocked_by_open=1)

        _run(
            cache_file,
            mock_cache_issue_manager,
            _seed({}),
            additional_issues=[7],
        )

        mock_cache_issue_manager.find_issue.assert_called_once_with(7)

    def test_no_reread_on_full_refresh(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        cache_file = tmp_path / "cache.json"
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = [
            _issue(5, blocked_by_open=1)
        ]

        _run(
            cache_file,
            mock_cache_issue_manager,
            _seed(
                {"5": _issue(5, blocked_by_open=1), "6": _issue(6, blocked_by_open=1)}
            ),
            force_refresh=True,
        )

        mock_cache_issue_manager.find_issue.assert_not_called()


class TestRereadBlockedIssues:
    """Direct tests of reread_blocked_issues failure handling."""

    @staticmethod
    def _cache(issue: IssueData) -> CacheData:
        key = str(issue["number"])
        return {
            "last_checked": None,
            "issues": {key: issue},
            "cached_at": {key: _OLD_STAMP},
        }

    def test_identity_mismatch_drops_entry(self) -> None:
        manager = Mock()
        manager.find_issue.side_effect = IssueIdentityMismatchError("transferred")
        cache_data = self._cache(_issue(5, blocked_by_open=1))

        assert reread_blocked_issues(manager, _REPO, cache_data, set(), _NOW) == set()

        assert "5" not in cache_data["issues"]
        assert "5" not in cache_data.get("cached_at", {})

    def test_missing_issue_drops_entry(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO)
        manager = Mock()
        manager.find_issue.return_value = None
        cache_data = self._cache(_issue(5, blocked_by_open=1))

        assert reread_blocked_issues(manager, _REPO, cache_data, set(), _NOW) == set()

        assert "5" not in cache_data["issues"]
        assert "5" not in cache_data.get("cached_at", {})
        assert (logging.INFO, "Issue #5 dropped from cache: not found") in [
            (r.levelno, r.getMessage()) for r in caplog.records
        ]

    @pytest.mark.parametrize(
        "status, kept, errors, warns",
        [(404, False, 0, False), (500, True, 1, True)],
        ids=["missing", "failed"],
    )
    def test_missing_or_failed_read_with_real_manager(
        self,
        mock_issue_manager: IssueManager,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        status: int,
        kept: bool,
        errors: int,
        warns: bool,
    ) -> None:
        """A 404 drops the entry quietly; a 5xx keeps it and its old stamp."""
        monkeypatch.setattr(
            f"{_MODULE}.search_blocked_numbers",
            lambda *_a, **_k: BlockedSearch([5], True),
        )
        mock_issue_manager._repository.get_issue.side_effect = GithubException(
            status, {"message": "error"}, {}
        )
        cache_data = self._cache(_issue(5, blocked_by_open=1))

        assert (
            reread_blocked_issues(mock_issue_manager, _REPO, cache_data, set(), _NOW)
            == set()
        )

        assert ("5" in cache_data["issues"]) is kept
        assert cache_data.get("cached_at", {}).get("5") == (
            _OLD_STAMP if kept else None
        )
        levels = [r.levelno for r in caplog.records]
        assert levels.count(logging.ERROR) == errors
        assert (logging.WARNING in levels) is warns
        assert not [level for level in levels if level > logging.ERROR]

    def test_other_exception_keeps_entry(self) -> None:
        manager = Mock()
        manager.find_issue.side_effect = RuntimeError("boom")
        cached = _issue(5, blocked_by_open=1)
        cache_data = self._cache(cached)

        assert reread_blocked_issues(manager, _REPO, cache_data, set(), _NOW) == set()

        assert cache_data["issues"]["5"] is cached
        assert cache_data.get("cached_at", {})["5"] == _OLD_STAMP

    def test_skip_keys_respected(self) -> None:
        manager = Mock()
        cache_data = self._cache(_issue(5, blocked_by_open=1))

        assert reread_blocked_issues(manager, _REPO, cache_data, {"5"}, _NOW) == set()

        manager.find_issue.assert_not_called()

    def test_success_stores_and_stamps(self) -> None:
        manager = Mock()
        fresh = _issue(5, blocked_by_open=0)
        manager.find_issue.return_value = fresh
        cache_data = self._cache(_issue(5, blocked_by_open=1))

        assert reread_blocked_issues(manager, _REPO, cache_data, set(), _NOW) == {"5"}

        assert cache_data["issues"]["5"] is fresh
        assert cache_data.get("cached_at", {})["5"] == _NOW_STR


class TestRereadRule:
    """reread_blocked_issues compares the is:blocked search with the cache."""

    @pytest.mark.parametrize(
        ("state", "blocked_by_open", "stamp", "search", "read"),
        [
            ("open", 1, _YOUNG_STAMP, BlockedSearch([5], True), False),
            ("open", 1, _AT_LIMIT_STAMP, BlockedSearch([5], True), False),
            ("open", 1, _OLD_STAMP, BlockedSearch([5], True), True),
            ("open", 1, _YOUNG_STAMP, BlockedSearch([], True), True),
            ("open", 0, _YOUNG_STAMP, BlockedSearch([5], True), True),
            ("open", 0, _YOUNG_STAMP, BlockedSearch([5], False), True),
            ("open", 0, _YOUNG_STAMP, BlockedSearch([], True), False),
            ("open", 1, _YOUNG_STAMP, BlockedSearch([], False), False),
            ("open", 1, _OLD_STAMP, BlockedSearch([], False), True),
            ("open", 1, _YOUNG_STAMP, BlockedSearch([9], False), False),
            ("open", 1, _OLD_STAMP, BlockedSearch([9], False), True),
            ("open", 1, None, BlockedSearch([5], True), True),
            ("open", 1, "garbage", BlockedSearch([5], True), True),
            ("closed", 1, _YOUNG_STAMP, BlockedSearch([], True), False),
        ],
        ids=[
            "unchanged",
            "at-limit",
            "age-limit",
            "unblocked",
            "newly-blocked",
            "newly-blocked-incomplete",
            "not-blocked",
            "failed-young",
            "failed-expired",
            "truncated-or-incomplete-young",
            "truncated-or-incomplete-expired",
            "missing-stamp",
            "unparseable-stamp",
            "closed",
        ],
    )
    def test_rule(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        state: str,
        blocked_by_open: int,
        stamp: str | None,
        search: BlockedSearch,
        read: bool,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            f"{_MODULE}.search_blocked_numbers", lambda *_a, **_k: search
        )
        manager = Mock()
        manager.find_issue.return_value = _issue(5, blocked_by_open=blocked_by_open)
        cache_data: CacheData = {
            "last_checked": None,
            "issues": {"5": _issue(5, state=state, blocked_by_open=blocked_by_open)},
            "cached_at": {} if stamp is None else {"5": stamp},
        }

        result = reread_blocked_issues(manager, _REPO, cache_data, set(), _NOW)

        if read:
            manager.find_issue.assert_called_once_with(5)
            assert result == {"5"}
        else:
            manager.find_issue.assert_not_called()
            assert result == set()

    def test_skip_keys_respected_for_newly_blocked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            f"{_MODULE}.search_blocked_numbers",
            lambda *_a, **_k: BlockedSearch([5], True),
        )
        manager = Mock()
        cache_data: CacheData = {
            "last_checked": None,
            "issues": {"5": _issue(5, blocked_by_open=0)},
            "cached_at": {"5": _YOUNG_STAMP},
        }

        assert reread_blocked_issues(manager, _REPO, cache_data, {"5"}, _NOW) == set()

        manager.find_issue.assert_not_called()
