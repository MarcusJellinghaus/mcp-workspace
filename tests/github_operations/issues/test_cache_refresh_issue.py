"""Tests for refresh_issue_in_cache: one cached issue re-read and written."""

import copy
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from unittest.mock import Mock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations import GitHubRateLimitError
from mcp_workspace.github_operations.base_manager import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues import CacheData, IssueData
from mcp_workspace.github_operations.issues._cache_io import _save_cache_file
from mcp_workspace.github_operations.issues.cache import (
    CACHE_SCHEMA_VERSION,
    get_all_cached_issues,
)
from mcp_workspace.github_operations.issues.cache_dependencies import BlockedSearch
from mcp_workspace.github_operations.issues.cache_links import refresh_issue_in_cache
from mcp_workspace.github_operations.issues.types import (
    DependencyRef,
    IssueParentData,
)
from mcp_workspace.utils.file_lock import FileLockTimeout
from mcp_workspace.utils.repo_identifier import RepoIdentifier
from tests.github_operations.conftest import make_retry_error

_REPO = RepoIdentifier.from_full_name("owner/repo")
_NOW = datetime(2025, 12, 31, 12, 0, 0, tzinfo=UTC)
_LATER = datetime(2025, 12, 31, 12, 5, 0, tzinfo=UTC)
_NOW_STR = "2025-12-31T12:00:00+00:00"
_OLD_STAMP = "2025-12-31T11:00:00+00:00"
_LAST_CHECKED = "2025-12-31T11:58:00+00:00"
_FULL_REFRESH = "2025-12-31T10:00:00+00:00"
_COVERED = "2025-12-31T11:00:00+00:00"
_PENDING = "sub_issues_relist_pending"
_LINKS = "mcp_workspace.github_operations.issues.cache_links"
_CACHE_LOCK = "mcp_workspace.github_operations.caching._store.cache_lock"


def _parent(number: int, repo: str = "owner/repo") -> IssueParentData:
    return IssueParentData(repo=repo, number=number)


def _ref(number: int, state: str = "open", repo: str = "owner/repo") -> DependencyRef:
    return DependencyRef(repo, number, state)


def _ref_data(
    number: int, state: str = "open", repo: str = "owner/repo"
) -> dict[str, Any]:
    return {"repo_full_name": repo, "number": number, "state": state}


def _issue(  # pylint: disable=too-many-arguments
    number: int,
    *,
    state: str = "open",
    title: str | None = None,
    sub_total: int | None = None,
    sub_completed: int | None = None,
    parent: IssueParentData | None = None,
    blocked_open: int | None = 0,
    blocked_total: int | None = 0,
    **links: Any,
) -> IssueData:
    """Build an IssueData with counts, parent and optional link fields."""
    issue: dict[str, Any] = {
        "number": number,
        "state": state,
        "labels": [],
        "updated_at": "2025-12-31T09:00:00Z",
        "url": f"https://github.com/owner/repo/issues/{number}",
        "title": title or f"Issue {number}",
        "body": "",
        "assignees": [],
        "user": "testuser",
        "created_at": "2025-12-31T08:00:00Z",
        "locked": False,
        "author_association": "OWNER",
        "blocked_by_open": blocked_open,
        "blocked_by_total": blocked_total,
        "blocking_total": 0,
        "sub_issues_total": sub_total,
        "sub_issues_completed": sub_completed,
        "parent": parent,
        **links,
    }
    return cast(IssueData, issue)


# Link fields of an issue blocked by #5, listed at counts {1, 1}.
_BLOCKED_LISTED: dict[str, Any] = {
    "blocked_by": [_ref_data(5)],
    "blocked_by_listed": {"open": 1, "total": 1},
}


def _listed_parent(
    number: int, refs: list[dict[str, Any]] | None = None, **fields: Any
) -> IssueData:
    """A parent with payload counts {1, 0}, listed at those counts."""
    return _issue(
        number,
        sub_total=1,
        sub_completed=0,
        sub_issues=refs or [],
        sub_issues_listed={"total": 1, "completed": 0},
        **fields,
    )


def _seed(cache_file: Path, issues: dict[str, IssueData]) -> CacheData:
    """Save a cache with every entry stamped ``_OLD_STAMP``; return it."""
    data: CacheData = {
        "last_checked": _LAST_CHECKED,
        "last_full_refresh": _FULL_REFRESH,
        "updates_covered_through": _COVERED,
        "cached_at": dict.fromkeys(issues, _OLD_STAMP),
        "version": CACHE_SCHEMA_VERSION,
        "issues": issues,
    }
    _save_cache_file(cache_file, data)
    return data


def _saved(cache_file: Path) -> dict[str, Any]:
    with cache_file.open("r") as f:
        result: dict[str, Any] = json.load(f)
    return result


@pytest.fixture
def cache_file(tmp_path: Path) -> Iterator[Path]:
    """Cache file path and clock patched into cache_links."""
    path = tmp_path / "cache.json"
    with (
        patch(f"{_LINKS}._get_cache_file_path", return_value=path),
        patch(f"{_LINKS}.now_utc", return_value=_NOW),
    ):
        yield path


@pytest.fixture
def manager() -> Mock:
    """Manager mock; listings return nothing unless a test says otherwise."""
    mock = Mock()
    mock.list_dependencies.return_value = []
    mock.list_sub_issue_refs.return_value = []
    return mock


def _refresh(manager: Mock, read: IssueData | Exception, number: int) -> Any:
    if isinstance(read, Exception):
        manager._get_issue_no_error_handling.side_effect = read
    else:
        manager._get_issue_no_error_handling.return_value = read
    return refresh_issue_in_cache(_REPO, manager, number)


def _listed_parents(manager: Mock) -> list[int]:
    return sorted(c.args[1] for c in manager.list_sub_issue_refs.call_args_list)


class TestWrite:
    """Only the refreshed entry and its stamp change."""

    def test_updates_entry_and_stamp(self, cache_file: Path, manager: Mock) -> None:
        _seed(cache_file, {"1": _issue(1), "2": _issue(2)})

        result = _refresh(manager, _issue(1, title="New title"), 1)

        saved = _saved(cache_file)
        assert result is not None and result["title"] == "New title"
        assert saved["issues"]["1"]["title"] == "New title"
        assert saved["cached_at"] == {"1": _NOW_STR, "2": _OLD_STAMP}
        assert saved["issues"]["2"] == _issue(2)
        assert saved["last_checked"] == _LAST_CHECKED
        assert saved["updates_covered_through"] == _COVERED
        assert saved["last_full_refresh"] == _FULL_REFRESH
        assert saved["version"] == CACHE_SCHEMA_VERSION
        manager.list_dependencies.assert_not_called()
        manager.list_sub_issue_refs.assert_not_called()

    def test_uncached_issue_inserted(self, cache_file: Path, manager: Mock) -> None:
        _seed(cache_file, {"2": _issue(2)})

        _refresh(manager, _issue(1), 1)

        saved = _saved(cache_file)
        assert saved["issues"]["1"] == _issue(1)
        assert saved["cached_at"]["1"] == _NOW_STR


class TestOwnLinks:
    """The issue's own lists are listed whenever their count is non-zero."""

    def test_blocked_by_forced_although_counts_match(
        self, cache_file: Path, manager: Mock
    ) -> None:
        _seed(
            cache_file,
            {"1": _issue(1, blocked_open=1, blocked_total=1, **_BLOCKED_LISTED)},
        )
        manager.list_dependencies.return_value = [_ref(6)]

        result = _refresh(manager, _issue(1, blocked_open=1, blocked_total=1), 1)

        manager.list_dependencies.assert_called_once_with("owner/repo", 1, "blocked_by")
        saved = _saved(cache_file)["issues"]["1"]
        assert saved["blocked_by"] == [_ref_data(6)]
        assert saved["blocked_by_listed"] == {"open": 1, "total": 1}
        assert result is not None and result.get("blocked_by") == [_ref_data(6)]

    def test_zero_count_clears_without_call(
        self, cache_file: Path, manager: Mock
    ) -> None:
        _seed(
            cache_file,
            {"1": _issue(1, blocked_open=1, blocked_total=1, **_BLOCKED_LISTED)},
        )

        _refresh(manager, _issue(1), 1)

        manager.list_dependencies.assert_not_called()
        saved = _saved(cache_file)["issues"]["1"]
        assert "blocked_by" not in saved
        assert "blocked_by_listed" not in saved

    def test_closed_issue_lists_nothing(self, cache_file: Path, manager: Mock) -> None:
        _seed(cache_file, {})

        _refresh(
            manager,
            _issue(
                1,
                state="closed",
                blocked_open=1,
                blocked_total=1,
                sub_total=2,
                sub_completed=1,
            ),
            1,
        )

        manager.list_dependencies.assert_not_called()
        manager.list_sub_issue_refs.assert_not_called()

    def test_sub_issues_listed(self, cache_file: Path, manager: Mock) -> None:
        _seed(cache_file, {})
        manager.list_sub_issue_refs.return_value = [_ref(2, "closed"), _ref(3)]

        _refresh(manager, _issue(1, sub_total=2, sub_completed=1), 1)

        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)
        saved = _saved(cache_file)["issues"]["1"]
        assert saved["sub_issues"] == [_ref_data(2, "closed"), _ref_data(3)]
        assert saved["sub_issues_listed"] == {"total": 2, "completed": 1}

    @pytest.mark.parametrize(
        ("stored", "expected"),
        [
            ({"total": 0, "completed": 0}, [_ref_data(2)]),
            ({"total": 1, "completed": 0}, None),
        ],
        ids=["stored-equal-kept", "stored-differ-cleared"],
    )
    def test_zero_payload_sub_issues(
        self,
        stored: dict[str, int],
        expected: list[dict[str, Any]] | None,
        cache_file: Path,
        manager: Mock,
    ) -> None:
        _seed(
            cache_file,
            {
                "1": _issue(
                    1,
                    sub_total=0,
                    sub_completed=0,
                    sub_issues=[_ref_data(2)],
                    sub_issues_listed=stored,
                )
            },
        )

        _refresh(manager, _issue(1, sub_total=0, sub_completed=0), 1)

        manager.list_sub_issue_refs.assert_not_called()
        saved = _saved(cache_file)["issues"]["1"]
        assert saved.get("sub_issues") == expected
        assert saved.get("sub_issues_listed") == (stored if expected else None)


class TestParentRelist:
    """A refreshed child re-lists its old and new parent."""

    def test_parent_relisted_despite_zero_payload(
        self, cache_file: Path, manager: Mock
    ) -> None:
        _seed(
            cache_file,
            {"1": _issue(1, sub_total=0, sub_completed=0), "2": _issue(2)},
        )
        manager.list_sub_issue_refs.return_value = [_ref(2)]

        _refresh(manager, _issue(2, parent=_parent(1)), 2)

        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)
        saved = _saved(cache_file)
        assert saved["issues"]["1"]["sub_issues"] == [_ref_data(2)]
        assert saved["cached_at"]["1"] == _OLD_STAMP
        assert saved["cached_at"]["2"] == _NOW_STR

    @pytest.mark.parametrize(
        ("child_parent", "parent_state", "parent_cached"),
        [
            (_parent(1), "closed", True),
            (_parent(1), "open", False),
            (_parent(1, repo="other/lib"), "open", True),
        ],
        ids=["closed", "not-cached", "other-repo"],
    )
    def test_skipped_parents(
        self,
        child_parent: IssueParentData,
        parent_state: str,
        parent_cached: bool,
        cache_file: Path,
        manager: Mock,
    ) -> None:
        issues = {"2": _issue(2, parent=child_parent)}
        if parent_cached:
            issues["1"] = _listed_parent(1, state=parent_state)
        _seed(cache_file, issues)

        _refresh(manager, _issue(2, parent=child_parent), 2)

        manager.list_sub_issue_refs.assert_not_called()
        assert _PENDING not in _saved(cache_file)["issues"].get("1", {})

    @pytest.mark.parametrize(
        ("new_parent", "expected"),
        [(_parent(3), [1, 3]), (None, [1]), (_parent(1), [1])],
        ids=["re-parented", "unlinked", "unchanged"],
    )
    def test_changed_parent_relists_old_and_new(
        self,
        new_parent: IssueParentData | None,
        expected: list[int],
        cache_file: Path,
        manager: Mock,
    ) -> None:
        _seed(
            cache_file,
            {
                "1": _listed_parent(1, [_ref_data(2)]),
                "3": _listed_parent(3),
                "2": _issue(2, parent=_parent(1)),
            },
        )
        refs = {1: [], 3: [_ref(2)]} if new_parent == _parent(3) else {1: [_ref(2)]}
        manager.list_sub_issue_refs.side_effect = lambda _repo, n: refs[n]

        _refresh(manager, _issue(2, parent=new_parent), 2)

        assert _listed_parents(manager) == expected
        saved = _saved(cache_file)
        for number in expected:
            assert saved["issues"][str(number)]["sub_issues"] == [
                _ref_data(r.number) for r in refs[number]
            ]
            assert saved["cached_at"][str(number)] == _OLD_STAMP
        assert saved["issues"]["2"]["parent"] == new_parent


class TestReadFailures:
    """How a failed read changes the file."""

    @pytest.mark.parametrize(
        "error",
        [
            GithubException(404, {"message": "Not Found"}, None),
            GithubException(410, {"message": "Gone"}, None),
            IssueIdentityMismatchError("issue #1 was transferred"),
        ],
        ids=["404", "410", "transferred"],
    )
    def test_gone_issue_dropped(
        self, error: Exception, cache_file: Path, manager: Mock
    ) -> None:
        _seed(cache_file, {"1": _issue(1), "2": _issue(2)})

        result = _refresh(manager, error, 1)

        assert result is None
        saved = _saved(cache_file)
        assert "1" not in saved["issues"]
        assert saved["cached_at"] == {"2": _OLD_STAMP}

    @pytest.mark.parametrize(
        "error",
        [
            GithubException(500, {"message": "server error"}, None),
            ConnectionError("network down"),
            RuntimeError("Failed to get repository"),
        ],
        ids=["500", "network", "runtime"],
    )
    def test_other_errors_reraised(
        self, error: Exception, cache_file: Path, manager: Mock
    ) -> None:
        _seed(cache_file, {"1": _issue(1)})
        before = cache_file.read_bytes()

        with pytest.raises(type(error)):
            _refresh(manager, error, 1)

        assert cache_file.read_bytes() == before

    @pytest.mark.parametrize(
        "error",
        [GitHubRateLimitError("limit"), make_retry_error(429)],
        ids=["converted", "raw-retry-error"],
    )
    def test_rate_limit_on_read(
        self, error: Exception, cache_file: Path, manager: Mock
    ) -> None:
        _seed(cache_file, {"1": _issue(1)})
        before = cache_file.read_bytes()

        with pytest.raises(GitHubRateLimitError):
            _refresh(manager, error, 1)

        assert cache_file.read_bytes() == before

    def test_pull_request_reraised(self, cache_file: Path, manager: Mock) -> None:
        _seed(cache_file, {"1": _issue(1)})

        with pytest.raises(ValueError, match="pull request"):
            _refresh(manager, ValueError("#1 is a pull request, not an issue"), 1)

        assert _saved(cache_file)["issues"]["1"] == _issue(1)


class TestListingFailures:
    """A failed listing after the read still writes the issue."""

    def test_error_keeps_old_lists(self, cache_file: Path, manager: Mock) -> None:
        _seed(
            cache_file,
            {"1": _issue(1, blocked_open=1, blocked_total=1, **_BLOCKED_LISTED)},
        )
        manager.list_dependencies.side_effect = GithubException(
            500, {"message": "server error"}, None
        )

        _refresh(manager, _issue(1, title="New", blocked_open=2, blocked_total=2), 1)

        saved = _saved(cache_file)
        entry = saved["issues"]["1"]
        assert entry["title"] == "New"
        assert entry["blocked_by_total"] == 2
        assert entry["blocked_by"] == [_ref_data(5)]
        assert entry["blocked_by_listed"] == {"open": 1, "total": 1}
        assert saved["cached_at"]["1"] == _NOW_STR

    def test_rate_limit_saves_first(self, cache_file: Path, manager: Mock) -> None:
        _seed(
            cache_file,
            {
                "1": _listed_parent(1, [_ref_data(2)]),
                "2": _issue(
                    2,
                    parent=_parent(1),
                    blocked_open=1,
                    blocked_total=1,
                    **_BLOCKED_LISTED,
                ),
            },
        )
        manager.list_dependencies.side_effect = GitHubRateLimitError("limit")

        with pytest.raises(GitHubRateLimitError):
            _refresh(
                manager,
                _issue(
                    2, title="New", parent=_parent(1), blocked_open=2, blocked_total=2
                ),
                2,
            )

        manager.list_sub_issue_refs.assert_not_called()
        saved = _saved(cache_file)
        child = saved["issues"]["2"]
        assert child["title"] == "New"
        assert child["blocked_by"] == [_ref_data(5)]
        assert child["blocked_by_listed"] == {"open": 1, "total": 1}
        assert saved["cached_at"]["2"] == _NOW_STR
        parent = saved["issues"]["1"]
        assert parent[_PENDING] is True
        assert parent["sub_issues"] == [_ref_data(2)]
        assert saved["cached_at"]["1"] == _OLD_STAMP


class TestConcurrentWrite:
    """The write runs under the cache lock and keeps labels written since the load."""

    def test_labels_written_after_load_win(
        self, cache_file: Path, manager: Mock
    ) -> None:
        old = _seed(
            cache_file,
            {"1": _listed_parent(1), "2": _issue(2, parent=_parent(1))},
        )
        loaded_copy = copy.deepcopy(old)
        # Another process sets labels on both entries after this call loaded.
        for key in ("1", "2"):
            old["issues"][key] = cast(
                IssueData, {**old["issues"][key], "labels": ["disk-label"]}
            )
        _save_cache_file(cache_file, old)
        manager.list_sub_issue_refs.return_value = [_ref(2)]

        with patch(f"{_LINKS}._load_cache_file", return_value=loaded_copy):
            result = _refresh(
                manager,
                _issue(2, title="New", parent=_parent(1), labels=["api-label"]),
                2,
            )

        assert result is not None
        saved = _saved(cache_file)["issues"]
        assert saved["2"]["labels"] == ["disk-label"]
        assert saved["2"]["title"] == "New"
        assert saved["1"]["labels"] == ["disk-label"]
        assert saved["1"]["sub_issues"] == [_ref_data(2)]

    def test_lock_failure_returns_entry_unsaved(
        self, cache_file: Path, manager: Mock
    ) -> None:
        _seed(cache_file, {"1": _issue(1)})
        before = cache_file.read_bytes()

        with patch(_CACHE_LOCK, side_effect=FileLockTimeout("held")):
            result = _refresh(manager, _issue(1, title="New"), 1)

        assert result is not None and result["title"] == "New"
        assert cache_file.read_bytes() == before


class TestFailedParentRelistRetried:
    """A parent whose re-list failed is listed by the next poll."""

    def test_marker_then_poll(
        self, cache_file: Path, mock_cache_issue_manager: Mock
    ) -> None:
        manager = mock_cache_issue_manager
        _seed(
            cache_file,
            {
                "1": _listed_parent(1, [_ref_data(2)]),
                "3": _listed_parent(3),
                "2": _issue(2, parent=_parent(1)),
            },
        )

        def sub_refs(_repo: str, number: int) -> list[DependencyRef]:
            if number == 1:
                raise GithubException(500, {"message": "server error"}, None)
            return [_ref(2)]

        manager.list_sub_issue_refs.side_effect = sub_refs

        _refresh(manager, _issue(2, parent=_parent(3)), 2)

        saved = _saved(cache_file)
        old_parent = saved["issues"]["1"]
        assert old_parent["sub_issues"] == [_ref_data(2)]
        assert old_parent["sub_issues_listed"] == {"total": 1, "completed": 0}
        assert old_parent[_PENDING] is True
        assert saved["cached_at"]["1"] == _OLD_STAMP
        assert _PENDING not in saved["issues"]["3"]
        assert saved["issues"]["3"]["sub_issues"] == [_ref_data(2)]

        manager.list_sub_issue_refs.reset_mock()
        manager.list_sub_issue_refs.side_effect = None
        manager.list_sub_issue_refs.return_value = []
        manager._list_issues_no_error_handling.return_value = []
        with (
            patch(
                "mcp_workspace.github_operations.issues.cache._get_cache_file_path",
                return_value=cache_file,
            ),
            patch(
                "mcp_workspace.github_operations.issues.cache.now_utc",
                return_value=_LATER,
            ),
            patch(
                "mcp_workspace.github_operations.issues.cache_dependencies"
                ".search_blocked_numbers",
                return_value=BlockedSearch([], True),
            ),
        ):
            get_all_cached_issues(_REPO, manager)

        manager._get_issue_no_error_handling.assert_called_once_with(2)
        manager.find_issue.assert_not_called()
        manager.get_issue.assert_not_called()
        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)
        entry = _saved(cache_file)["issues"]["1"]
        assert entry["sub_issues"] == []
        assert _PENDING not in entry
