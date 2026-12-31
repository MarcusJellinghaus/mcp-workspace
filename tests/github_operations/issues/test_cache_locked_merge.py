"""``get_all_cached_issues`` saves through the locked merge.

"Another process writes after the load" is simulated by a mocked API call:
it writes the cache file (``set_issue_labels_in_cache`` or a plain save)
before returning the API result. A lock held across that call would make the
write time out, so these tests also guard the no-lock-across-network rule.
"""

import contextlib
import io
import json
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO, cast
from unittest.mock import MagicMock, Mock, patch

import pytest

from mcp_workspace.constants import DUPLICATE_PROTECTION_SECONDS
from mcp_workspace.github_operations.base_manager import IssueIdentityMismatchError
from mcp_workspace.github_operations.caching._store import cache_file_path
from mcp_workspace.github_operations.issues import IssueData
from mcp_workspace.github_operations.issues._cache_io import _save_cache_file
from mcp_workspace.github_operations.issues.cache import (
    CACHE_SCHEMA_VERSION,
    get_all_cached_issues,
)
from mcp_workspace.github_operations.issues.cache_dependencies import (
    search_blocked_numbers,
)
from mcp_workspace.github_operations.issues.cache_labels import (
    set_issue_labels_in_cache,
)
from mcp_workspace.github_operations.issues.cache_links import refresh_issue_in_cache
from mcp_workspace.github_operations.issues.types import DependencyRef
from mcp_workspace.utils.file_lock import FileLockTimeout
from mcp_workspace.utils.repo_identifier import RepoIdentifier
from mcp_workspace.utils.timezone_utils import format_for_cache

_REPO = RepoIdentifier.from_full_name("owner/repo")
_NUMBER = 7
_KEY = str(_NUMBER)
_NOW = datetime(2025, 12, 31, 12, 0, 0, tzinfo=UTC)
_CACHE_LOCK_TARGET = "mcp_workspace.github_operations.caching._store.cache_lock"
_NOW_TARGET = "mcp_workspace.github_operations.issues.cache.now_utc"

# last_checked per path: inside the duplicate protection window, or outside it
# (the list call then runs and fails).
_DUPLICATE_PROTECTED = _NOW - timedelta(seconds=DUPLICATE_PROTECTION_SECONDS // 2)
_API_FAILURE = _NOW - timedelta(minutes=10)
_PATHS = pytest.mark.parametrize(
    "last_checked",
    [_DUPLICATE_PROTECTED, _API_FAILURE],
    ids=["duplicate-protected", "api-failure"],
)


def _issue(title: str, labels: list[str]) -> IssueData:
    return {
        "number": _NUMBER,
        "state": "closed",
        "labels": labels,
        "assignees": [],
        "user": "testuser",
        "created_at": "2025-12-30T08:00:00Z",
        "locked": False,
        "author_association": "OWNER",
        "title": title,
        "body": "",
        "url": f"https://github.com/owner/repo/issues/{_NUMBER}",
        "updated_at": "2025-12-31T09:00:00Z",
    }


def _seed(last_checked: datetime) -> Path:
    """Cache issue ``_NUMBER`` with an expired stamp; a full refresh is not due."""
    path = cache_file_path(_REPO, "issues")
    data: dict[str, Any] = {
        "last_checked": format_for_cache(last_checked),
        "last_full_refresh": format_for_cache(_NOW - timedelta(minutes=30)),
        "updates_covered_through": format_for_cache(_NOW - timedelta(minutes=20)),
        "version": CACHE_SCHEMA_VERSION,
        "cached_at": {_KEY: format_for_cache(_NOW - timedelta(days=2))},
        "issues": {_KEY: _issue("cached title", ["old-label"])},
    }
    assert _save_cache_file(path, data)
    return path


def _manager(get_issue: Callable[[int], IssueData]) -> Mock:
    manager = Mock()
    manager.find_issue.side_effect = get_issue
    manager.get_issue.side_effect = get_issue
    manager._list_issues_no_error_handling.side_effect = RuntimeError("API down")
    return manager


def _api_issue(_number: int) -> IssueData:
    return _issue("api title", ["api-label"])


def _write_label_then_api_issue(number: int) -> IssueData:
    set_issue_labels_in_cache(_REPO, number, ["disk-label"])
    return _api_issue(number)


def _run(manager: Mock) -> list[IssueData]:
    with patch(_NOW_TARGET, return_value=_NOW):
        return get_all_cached_issues(_REPO, manager, additional_issues=[_NUMBER])


def _saved_entry(path: Path) -> dict[str, Any]:
    entry: dict[str, Any] = json.loads(path.read_text())["issues"][_KEY]
    return entry


class TestSaveFetchedKeepingParents:
    """The step-2 save skips the link step and merges under the lock."""

    @_PATHS
    def test_label_written_after_load_wins(self, last_checked: datetime) -> None:
        path = _seed(last_checked)
        manager = _manager(_write_label_then_api_issue)

        _run(manager)

        manager.find_issue.assert_called_once_with(_NUMBER)
        entry = _saved_entry(path)
        assert entry["labels"] == ["disk-label"]
        assert entry["title"] == "api title"

    @_PATHS
    def test_no_write_after_load_takes_api_labels(self, last_checked: datetime) -> None:
        path = _seed(last_checked)
        manager = _manager(_api_issue)

        _run(manager)

        manager.find_issue.assert_called_once_with(_NUMBER)
        entry = _saved_entry(path)
        assert entry["labels"] == ["api-label"]
        assert entry["title"] == "api title"

    @_PATHS
    def test_lock_failure_returns_data_unsaved(
        self, last_checked: datetime, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.WARNING)
        path = _seed(last_checked)
        before = path.read_bytes()
        manager = _manager(_api_issue)

        with patch(_CACHE_LOCK_TARGET, side_effect=FileLockTimeout("held")):
            result = _run(manager)

        manager.find_issue.assert_called_once_with(_NUMBER)
        assert [(i["title"], i["labels"]) for i in result] == [
            ("api title", ["api-label"])
        ]
        assert path.read_bytes() == before
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert any("save skipped" in msg for msg in warnings)


# --- Step 6 of a full or incremental refresh: the locked merge ---------------

_CACHE_DEPS = "mcp_workspace.github_operations.issues.cache_dependencies"
_SEED_STAMP = format_for_cache(_NOW - timedelta(hours=1))
_PARENT_REF = {"repo": "owner/repo", "number": 10}


def _entry(
    number: int, title: str = "api title", labels: list[str] | None = None, **extra: Any
) -> IssueData:
    """An open issue ``number``; ``extra`` overrides or adds fields."""
    issue: dict[str, Any] = {
        **_issue(title, ["api-label"] if labels is None else labels),
        "number": number,
        "state": "open",
        "url": f"https://github.com/owner/repo/issues/{number}",
        **extra,
    }
    return cast(IssueData, issue)


def _seed_cache(issues: dict[str, IssueData]) -> Path:
    """Cache ``issues`` so the next poll at ``_NOW`` is incremental."""
    path = cache_file_path(_REPO, "issues")
    data: dict[str, Any] = {
        "last_checked": format_for_cache(_API_FAILURE),
        "last_full_refresh": format_for_cache(_NOW - timedelta(minutes=30)),
        "updates_covered_through": format_for_cache(_NOW - timedelta(minutes=20)),
        "version": CACHE_SCHEMA_VERSION,
        "cached_at": dict.fromkeys(issues, _SEED_STAMP),
        "issues": issues,
    }
    assert _save_cache_file(path, data)
    return path


def _disk() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(cache_file_path(_REPO, "issues").read_text())
    return data


def _write_disk(change: Callable[[dict[str, Any]], None]) -> None:
    """Another process's write: reload, change, save."""
    data = _disk()
    change(data)
    assert _save_cache_file(cache_file_path(_REPO, "issues"), data)


def _insert(number: int) -> None:
    def change(data: dict[str, Any]) -> None:
        data["issues"][str(number)] = _entry(number, "inserted")
        data["cached_at"][str(number)] = _SEED_STAMP

    _write_disk(change)


def _poll_manager(
    listed: list[IssueData], during_list: Callable[[], None] | None = None
) -> Mock:
    """A manager whose issue list runs ``during_list`` before returning."""

    def list_issues(**_kwargs: Any) -> list[IssueData]:
        if during_list is not None:
            during_list()
        return listed

    manager = Mock()
    manager._list_issues_no_error_handling.side_effect = list_issues
    manager.list_dependencies.return_value = []
    manager.list_sub_issue_refs.return_value = []
    return manager


def _poll(
    manager: Mock,
    *,
    force_refresh: bool = False,
    additional_issues: list[int] | None = None,
) -> list[IssueData]:
    with patch(_NOW_TARGET, return_value=_NOW):
        return get_all_cached_issues(
            _REPO,
            manager,
            force_refresh=force_refresh,
            additional_issues=additional_issues,
        )


class TestRefreshMerge:
    """A poll merges into the file; other processes' writes survive."""

    def test_label_written_meanwhile_for_unfetched_issue_survives(self) -> None:
        _seed_cache({"1": _entry(1, "one", ["a"]), "2": _entry(2, "two", ["b"])})
        manager = _poll_manager(
            [_entry(2, "two new")],
            lambda: set_issue_labels_in_cache(_REPO, 1, ["disk"]),
        )

        _poll(manager)

        issues = _disk()["issues"]
        assert issues["1"]["labels"] == ["disk"]
        assert issues["2"]["title"] == "two new"

    def test_fetched_issue_changed_meanwhile_keeps_disk_labels(self) -> None:
        _seed_cache({"1": _entry(1, "one", ["a"])})
        manager = _poll_manager(
            [_entry(1, "one new", ["api"])],
            lambda: set_issue_labels_in_cache(_REPO, 1, ["disk"]),
        )

        _poll(manager)

        data = _disk()
        assert data["issues"]["1"]["labels"] == ["disk"]
        assert data["issues"]["1"]["title"] == "one new"
        assert data["cached_at"]["1"] == format_for_cache(_NOW)

    def test_transferred_blocked_issue_is_removed_with_its_stamp(self) -> None:
        _seed_cache(
            {"1": _entry(1), "3": _entry(3, blocked_by_open=1, blocked_by_total=1)}
        )
        manager = _poll_manager([])
        manager.get_issue.side_effect = IssueIdentityMismatchError("transferred")

        _poll(manager)

        manager.get_issue.assert_called_once_with(3)
        data = _disk()
        assert set(data["issues"]) == {"1"}
        assert set(data["cached_at"]) == {"1"}

    def test_full_refresh_keeps_inserted_issue_and_removes_closed(self) -> None:
        _seed_cache({"1": _entry(1), "2": _entry(2)})
        manager = _poll_manager([_entry(1, "one new")], lambda: _insert(9))

        _poll(manager, force_refresh=True)

        data = _disk()
        assert set(data["issues"]) == {"1", "9"}
        assert set(data["cached_at"]) == {"1", "9"}
        assert data["issues"]["1"]["title"] == "one new"
        assert data["last_full_refresh"] == format_for_cache(_NOW)

    def test_full_refresh_restored_session_issue_counts_as_fetched(self) -> None:
        _seed_cache(
            {"1": _entry(1), "5": _entry(5, "cached five", ["a"], state="closed")}
        )

        def change(data: dict[str, Any]) -> None:
            data["issues"]["5"] = {
                **data["issues"]["5"],
                "title": "other",
                "labels": ["disk"],
            }

        manager = _poll_manager([_entry(1)], lambda: _write_disk(change))
        manager.find_issue.side_effect = RuntimeError("boom")

        _poll(manager, force_refresh=True, additional_issues=[5])

        manager.find_issue.assert_called_once_with(5)
        data = _disk()
        assert data["issues"]["5"]["title"] == "cached five"
        assert data["issues"]["5"]["labels"] == ["disk"]
        assert data["cached_at"]["5"] == _SEED_STAMP

    def test_link_only_parent_keeps_disk_labels_and_stamp(self) -> None:
        listed = {"total": 1, "completed": 0}
        parent = _entry(
            10,
            "parent",
            ["p"],
            sub_issues_total=1,
            sub_issues_completed=0,
            sub_issues=[],
            sub_issues_listed=listed,
        )
        _seed_cache({"10": parent, "11": _entry(11, "child", parent=_PARENT_REF)})
        manager = _poll_manager(
            [_entry(11, "child new", parent=_PARENT_REF)],
            lambda: set_issue_labels_in_cache(_REPO, 10, ["disk"]),
        )
        manager.list_sub_issue_refs.return_value = [
            DependencyRef("owner/repo", 11, "open")
        ]

        _poll(manager)

        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 10)
        data = _disk()
        saved = data["issues"]["10"]
        assert saved["labels"] == ["disk"]
        assert saved["title"] == "parent"
        assert saved["sub_issues"] == [
            {"repo_full_name": "owner/repo", "number": 11, "state": "open"}
        ]
        assert saved["sub_issues_listed"] == listed
        assert data["cached_at"]["10"] == _SEED_STAMP

    def test_metadata_merge_on_incremental_refresh(self) -> None:
        _seed_cache({"1": _entry(1)})
        newer = format_for_cache(_NOW + timedelta(minutes=1))
        updated = _NOW - timedelta(minutes=5)

        def change(data: dict[str, Any]) -> None:
            data["last_checked"] = newer
            data["updates_covered_through"] = newer
            data["version"] = CACHE_SCHEMA_VERSION + 1

        manager = _poll_manager(
            [_entry(1, updated_at=format_for_cache(updated))],
            lambda: _write_disk(change),
        )

        _poll(manager)

        data = _disk()
        assert data["last_checked"] == newer
        assert data["updates_covered_through"] == format_for_cache(updated)
        assert data["version"] == CACHE_SCHEMA_VERSION

    def test_full_refresh_keeps_newer_last_full_refresh_on_disk(self) -> None:
        _seed_cache({"1": _entry(1)})
        newer = format_for_cache(_NOW + timedelta(minutes=1))

        def change(data: dict[str, Any]) -> None:
            data["last_full_refresh"] = newer

        manager = _poll_manager([_entry(1)], lambda: _write_disk(change))

        _poll(manager, force_refresh=True)

        assert _disk()["last_full_refresh"] == newer

    def test_returns_this_calls_data_when_disk_holds_more(self) -> None:
        _seed_cache({"1": _entry(1), "2": _entry(2)})
        manager = _poll_manager([_entry(2, "two new")], lambda: _insert(9))

        result = _poll(manager)

        assert sorted(i["number"] for i in result) == [1, 2]
        assert set(_disk()["issues"]) == {"1", "2", "9"}

    def test_lock_failure_returns_fresh_data_unsaved(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.WARNING)
        path = _seed_cache({"1": _entry(1, "one", ["a"])})
        before = path.read_bytes()
        manager = _poll_manager([_entry(1, "one new")])

        with patch(_CACHE_LOCK_TARGET, side_effect=FileLockTimeout("held")):
            result = _poll(manager)

        assert [i["title"] for i in result] == ["one new"]
        assert path.read_bytes() == before
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert any("save skipped" in msg for msg in warnings)
        assert not any("API fetch failed" in msg for msg in warnings)


class _FlagLock:
    """Stands in for ``cache_lock``; records whether it is held."""

    def __init__(self) -> None:
        self.held = False
        self.entered = 0

    @contextlib.contextmanager
    def __call__(self, _path: Path) -> Iterator[BinaryIO]:
        self.entered += 1
        self.held = True
        try:
            yield io.BytesIO()
        finally:
            self.held = False


class TestNoNetworkWhileLocked:
    """No API call runs while the cache lock is held."""

    def test_api_calls_run_outside_the_cache_lock(self) -> None:
        lock = _FlagLock()
        violations: list[str] = []

        def unlocked(name: str, result: Any) -> Callable[..., Any]:
            # Records instead of asserting: callers catch broad exceptions.
            def call(*_args: Any, **_kwargs: Any) -> Any:
                if lock.held:
                    violations.append(name)
                return result

            return call

        child = _entry(11, parent=_PARENT_REF, blocked_by_open=0, blocked_by_total=1)
        parent = _entry(
            10,
            sub_issues_total=1,
            sub_issues_completed=0,
            sub_issues=[],
            sub_issues_listed={"total": 1, "completed": 0},
        )
        _seed_cache({"10": parent, "11": child})
        manager = Mock()
        manager._list_issues_no_error_handling.side_effect = unlocked("list", [child])
        manager.find_issue.side_effect = unlocked("find_issue", _entry(20))
        manager.list_dependencies.side_effect = unlocked("list_dependencies", [])
        manager.list_sub_issue_refs.side_effect = unlocked(
            "list_sub_issue_refs", [DependencyRef("owner/repo", 11, "open")]
        )
        manager._get_issue_no_error_handling.side_effect = unlocked(
            "_get_issue_no_error_handling", child
        )
        empty_search = MagicMock(totalCount=0)
        empty_search.__iter__.return_value = iter([])

        with (
            patch(_CACHE_LOCK_TARGET, lock),
            patch(f"{_CACHE_DEPS}.search_blocked_numbers", search_blocked_numbers),
            patch(
                f"{_CACHE_DEPS}.search_issues_advanced",
                side_effect=unlocked("search_issues_advanced", empty_search),
            ) as search,
        ):
            _poll(manager, additional_issues=[20])
            refresh_issue_in_cache(_REPO, manager, 11)

        assert not violations
        assert lock.entered >= 1
        for called in (
            manager._list_issues_no_error_handling,
            manager.find_issue,
            manager.list_dependencies,
            manager.list_sub_issue_refs,
            manager._get_issue_no_error_handling,
            search,
        ):
            assert called.called
