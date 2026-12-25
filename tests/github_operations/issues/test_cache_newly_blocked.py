"""Tests for the cache re-read of issues that became blocked.

Adding a "blocked by" link doesn't move the blocked issue's ``updated_at``, so
an incremental refresh finds such issues with one ``is:blocked`` search.
"""

import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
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
from mcp_workspace.github_operations.issues.cache_dependencies import (
    BlockedSearch,
    blocked_search_query,
    reread_newly_blocked_issues,
)
from mcp_workspace.github_operations.issues.cache_dependencies import (
    search_blocked_numbers as real_search,
)
from mcp_workspace.utils.repo_identifier import RepoIdentifier
from tests.github_operations.conftest import make_retry_error

_MODULE = "mcp_workspace.github_operations.issues.cache_dependencies"
_REPO = RepoIdentifier("owner", "repo")
_NOW = datetime(2025, 12, 31, 12, 0, 0, tzinfo=UTC)
_NOW_STR = "2025-12-31T12:00:00+00:00"
_OLD_STAMP = "2025-12-31T11:00:00+00:00"
_COVERED_THROUGH = "2025-12-31T11:00:00+00:00"
_UPDATED_AT = "2025-12-31T09:00:00Z"


def _issue(
    number: int,
    blocked_by_open: int | None = 0,
    updated_at: str = _UPDATED_AT,
) -> IssueData:
    """Build an open IssueData with dependency counts."""
    return IssueData(
        number=number,
        state="open",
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
        get_all_cached_issues(_REPO, manager, force_refresh=force_refresh)
    with cache_file.open("r") as f:
        saved: dict[str, Any] = json.load(f)
    return saved


def _item(number: int, repo: str = "owner/repo", is_pr: bool = False) -> Any:
    """A search result carrying only what search_blocked_numbers reads."""
    raw: dict[str, Any] = {"number": number}
    if is_pr:
        raw["pull_request"] = {"url": f"https://api.github.com/repos/{repo}/pulls/1"}
    return SimpleNamespace(
        number=number,
        repository_url=f"https://api.github.com/repos/{repo}",
        _rawData=raw,
    )


class _Results:
    """Stand-in for PaginatedList: page metadata is known only after iterating."""

    def __init__(
        self,
        items: list[Any],
        total: int,
        error: Exception | None = None,
        incomplete: bool = False,
    ) -> None:
        self._items = items
        self._total = total
        self._error = error
        self._incomplete = incomplete
        self._iterated = False

    def __iter__(self) -> Iterator[Any]:
        if self._error is not None:
            raise self._error
        self._iterated = True
        return iter(self._items)

    @property
    def totalCount(self) -> int:  # pylint: disable=invalid-name  # PyGithub name
        assert self._iterated, "totalCount read before iterating"
        return self._total

    @property
    def incomplete_results(self) -> bool:
        assert self._iterated, "incomplete_results read before iterating"
        return self._incomplete


def _rate_limit() -> GithubException:
    return GithubException(
        403, {"message": "API rate limit exceeded"}, {"X-RateLimit-Remaining": "0"}
    )


class TestSearchBlockedNumbers:
    """The real search_blocked_numbers, with the transport mocked."""

    def test_query_text(self) -> None:
        assert blocked_search_query(_REPO) == (
            "repo:owner/repo is:issue (is:blocked) is:open"
        )

    def test_sends_query_with_one_page_of_100(self) -> None:
        manager = Mock()
        with patch(
            f"{_MODULE}.search_issues_advanced", return_value=_Results([_item(7)], 1)
        ) as search:
            assert real_search(manager, _REPO) == BlockedSearch([7], True)

        search.assert_called_once_with(
            manager._github_client,
            "repo:owner/repo is:issue (is:blocked) is:open",
            None,
            None,
            per_page=100,
        )

    def test_drops_other_repo_and_pull_requests(self) -> None:
        items = [
            _item(1),
            _item(2, repo="other/repo"),
            _item(3, is_pr=True),
            _item(4, repo="OWNER/Repo"),
        ]
        with patch(
            f"{_MODULE}.search_issues_advanced", return_value=_Results(items, 4)
        ):
            assert real_search(Mock(), _REPO) == BlockedSearch([1, 4], True)

    def test_more_than_100_incomplete_with_warning(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        items = [_item(n) for n in range(1, 101)]
        with (
            patch(
                f"{_MODULE}.search_issues_advanced",
                return_value=_Results(items, 150),
            ),
            caplog.at_level(logging.WARNING, logger=_MODULE),
        ):
            result = real_search(Mock(), _REPO)

        assert len(result.numbers) == 100
        assert result.complete is False
        assert any("150" in r.getMessage() for r in caplog.records)

    def test_incomplete_results_flag_with_warning(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with (
            patch(
                f"{_MODULE}.search_issues_advanced",
                return_value=_Results([_item(7)], 1, incomplete=True),
            ),
            caplog.at_level(logging.WARNING, logger=_MODULE),
        ):
            assert real_search(Mock(), _REPO) == BlockedSearch([7], False)

        assert any(r.levelno == logging.WARNING for r in caplog.records)

    def test_server_error_returns_empty_with_warning(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        error = GithubException(500, {"message": "server error"}, None)
        with (
            patch(
                f"{_MODULE}.search_issues_advanced",
                return_value=_Results([], 0, error=error),
            ),
            caplog.at_level(logging.WARNING, logger=_MODULE),
        ):
            assert real_search(Mock(), _REPO) == BlockedSearch([], False)

        assert any("search failed" in r.getMessage() for r in caplog.records)

    @pytest.mark.parametrize(
        "error",
        [_rate_limit(), make_retry_error(403)],
        ids=["github-exception", "retry-error"],
    )
    def test_rate_limit_returns_empty_with_warning(
        self, error: Exception, caplog: pytest.LogCaptureFixture
    ) -> None:
        with (
            patch(f"{_MODULE}.search_issues_advanced", side_effect=error),
            caplog.at_level(logging.WARNING, logger=_MODULE),
        ):
            assert real_search(Mock(), _REPO) == BlockedSearch([], False)

        assert any("search rate limit" in r.getMessage() for r in caplog.records)


class TestNewlyBlockedThroughCache:
    """get_all_cached_issues re-reads cached issues the search reports as blocked."""

    @pytest.fixture(autouse=True)
    def _search_returns_7(self, monkeypatch: pytest.MonkeyPatch) -> Mock:
        search = Mock(return_value=BlockedSearch([7], True))
        monkeypatch.setattr(f"{_MODULE}.search_blocked_numbers", search)
        return search

    @pytest.mark.parametrize("blocked_by_open", [0, None], ids=["zero", "missing"])
    def test_cached_unblocked_issue_is_reread(
        self,
        blocked_by_open: int | None,
        mock_cache_issue_manager: Mock,
        tmp_path: Path,
    ) -> None:
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []
        mock_cache_issue_manager.get_issue.return_value = _issue(7, blocked_by_open=1)

        saved = _run(
            tmp_path / "cache.json",
            mock_cache_issue_manager,
            _seed({"7": _issue(7, blocked_by_open=blocked_by_open)}),
        )

        mock_cache_issue_manager.get_issue.assert_called_once_with(7)
        assert saved["issues"]["7"]["blocked_by_open"] == 1
        assert saved["cached_at"]["7"] == _NOW_STR
        assert saved["updates_covered_through"] == _COVERED_THROUGH

    def test_uncached_issue_not_read(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []

        saved = _run(tmp_path / "cache.json", mock_cache_issue_manager, _seed({}))

        mock_cache_issue_manager.get_issue.assert_not_called()
        assert "7" not in saved["issues"]

    def test_issue_in_incremental_list_not_read(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = [
            _issue(7, blocked_by_open=0, updated_at="2025-12-31T11:30:00Z")
        ]

        _run(
            tmp_path / "cache.json",
            mock_cache_issue_manager,
            _seed({"7": _issue(7, blocked_by_open=0)}),
        )

        mock_cache_issue_manager.get_issue.assert_not_called()

    def test_issue_reread_as_blocked_not_read_twice(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        """The blocked re-read finds #7 unblocked; the search still lists it."""
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []
        mock_cache_issue_manager.get_issue.return_value = _issue(7, blocked_by_open=0)

        _run(
            tmp_path / "cache.json",
            mock_cache_issue_manager,
            _seed({"7": _issue(7, blocked_by_open=1)}),
        )

        mock_cache_issue_manager.get_issue.assert_called_once_with(7)

    def test_core_rate_limit_propagates(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = []
        original = _rate_limit()
        mock_cache_issue_manager.get_issue.side_effect = original

        with pytest.raises(GitHubRateLimitError) as info:
            _run(
                tmp_path / "cache.json",
                mock_cache_issue_manager,
                _seed({"7": _issue(7, blocked_by_open=0)}),
            )

        assert info.value.__cause__ is original

    def test_no_search_on_full_refresh(
        self,
        _search_returns_7: Mock,
        mock_cache_issue_manager: Mock,
        tmp_path: Path,
    ) -> None:
        mock_cache_issue_manager._list_issues_no_error_handling.return_value = [
            _issue(7, blocked_by_open=0)
        ]

        _run(
            tmp_path / "cache.json",
            mock_cache_issue_manager,
            _seed({"7": _issue(7, blocked_by_open=0)}),
            force_refresh=True,
        )

        _search_returns_7.assert_not_called()
        mock_cache_issue_manager.get_issue.assert_not_called()


class TestRereadNewlyBlockedIssues:
    """Direct tests of reread_newly_blocked_issues."""

    def test_duplicate_numbers_read_once_and_keys_returned(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            f"{_MODULE}.search_blocked_numbers",
            lambda *_a, **_k: BlockedSearch([7, 8, 7], True),
        )
        manager = Mock()
        manager.get_issue.side_effect = lambda n: _issue(n, blocked_by_open=1)
        cache_data = _seed({"7": _issue(7), "8": _issue(8, blocked_by_open=2)})

        result = reread_newly_blocked_issues(manager, _REPO, cache_data, set(), _NOW)

        assert result == {"7"}
        manager.get_issue.assert_called_once_with(7)
        assert cache_data.get("cached_at", {})["7"] == _NOW_STR
        assert cache_data.get("cached_at", {})["8"] == _OLD_STAMP

    def test_skip_keys_respected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            f"{_MODULE}.search_blocked_numbers",
            lambda *_a, **_k: BlockedSearch([7], True),
        )
        manager = Mock()
        cache_data = _seed({"7": _issue(7)})

        result = reread_newly_blocked_issues(manager, _REPO, cache_data, {"7"}, _NOW)

        assert result == set()
        manager.get_issue.assert_not_called()
