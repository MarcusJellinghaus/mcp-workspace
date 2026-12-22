"""Tests for update_cached_issue / read_cached_issues: the cache after a view."""

import copy
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

import pytest

from mcp_workspace.github_operations.issues import CacheData, IssueData
from mcp_workspace.github_operations.issues._cache_io import (
    _get_cache_file_path,
    _save_cache_file,
)
from mcp_workspace.github_operations.issues.cache_links import (
    read_cached_issues,
    update_cached_issue,
)
from mcp_workspace.utils.file_lock import FileLockTimeout
from mcp_workspace.utils.repo_identifier import RepoIdentifier

_REPO = RepoIdentifier.from_full_name("test/repo")
_NOW = datetime(2026, 1, 2, 12, 0, 0, tzinfo=UTC)
_NOW_STR = "2026-01-02T12:00:00+00:00"
_OLD_STAMP = "2025-12-31T10:30:00+00:00"
_LINKS = "mcp_workspace.github_operations.issues.cache_links"
_CACHE_LOCK = "mcp_workspace.github_operations.caching._store.cache_lock"

_LINK_VALUES: dict[str, Any] = {
    "parent": {"repo": "test/repo", "number": 7},
    "blocked_by": [{"repo_full_name": "test/repo", "number": 5, "state": "open"}],
    "blocked_by_listed": {"open": 1, "total": 1},
    "sub_issues": [{"repo_full_name": "test/repo", "number": 9, "state": "open"}],
    "sub_issues_listed": {"total": 1, "completed": 0},
}


@pytest.fixture(autouse=True)
def _clock() -> Iterator[None]:
    """Fix the clock cache_links stamps entries with."""
    with patch(f"{_LINKS}.now_utc", return_value=_NOW):
        yield


@pytest.fixture
def cache_file() -> Path:
    """The real cache path, inside the ``cache_dir`` fixture's tmp dir."""
    return _get_cache_file_path(_REPO)


def _seed(path: Path, data: CacheData) -> None:
    assert _save_cache_file(path, data) is True


def _read(path: Path) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def _fresh(sample_issue: IssueData, **fields: Any) -> IssueData:
    """A freshly read issue: newer updated_at, new title and body."""
    issue: dict[str, Any] = {
        **sample_issue,
        "updated_at": "2026-01-02T11:00:00Z",
        "title": "New title",
        "body": "New body",
        **fields,
    }
    return cast(IssueData, issue)


class TestUpdateCachedIssue:
    """update_cached_issue writes only over an existing, not newer entry."""

    def test_existing_older_entry_is_overwritten(
        self,
        cache_file: Path,
        sample_cache_data: CacheData,
        sample_issue: IssueData,
    ) -> None:
        sample_cache_data["cached_at"] = {"123": _OLD_STAMP}
        _seed(cache_file, sample_cache_data)
        loaded = read_cached_issues(_REPO)

        assert update_cached_issue(_REPO, _fresh(sample_issue), loaded) is True

        data = _read(cache_file)
        entry = data["issues"]["123"]
        assert entry["title"] == "New title"
        assert entry["body"] == "New body"
        assert entry["updated_at"] == "2026-01-02T11:00:00Z"
        assert data["cached_at"]["123"] == _NOW_STR
        for field in (
            "last_checked",
            "last_full_refresh",
            "updates_covered_through",
            "version",
        ):
            assert data[field] == sample_cache_data[field]

    def test_equal_updated_at_is_written(
        self,
        cache_file: Path,
        sample_cache_data: CacheData,
        sample_issue: IssueData,
    ) -> None:
        _seed(cache_file, sample_cache_data)
        loaded = read_cached_issues(_REPO)
        issue = _fresh(sample_issue, updated_at=sample_issue["updated_at"])

        assert update_cached_issue(_REPO, issue, loaded) is True
        assert _read(cache_file)["issues"]["123"]["title"] == "New title"

    def test_missing_entry_is_not_inserted(
        self,
        cache_file: Path,
        sample_cache_data: CacheData,
        sample_issue: IssueData,
    ) -> None:
        sample_cache_data["issues"] = {}
        _seed(cache_file, sample_cache_data)
        before = cache_file.read_bytes()

        assert update_cached_issue(_REPO, _fresh(sample_issue), {}) is False
        assert cache_file.read_bytes() == before

    def test_missing_file_is_not_created(
        self, cache_file: Path, sample_issue: IssueData
    ) -> None:
        assert update_cached_issue(_REPO, _fresh(sample_issue), {}) is False
        assert not cache_file.exists()

    def test_newer_disk_entry_is_kept(
        self,
        cache_file: Path,
        sample_cache_data: CacheData,
        sample_issue: IssueData,
    ) -> None:
        sample_cache_data["issues"]["123"]["updated_at"] = "2026-01-03T00:00:00Z"
        _seed(cache_file, sample_cache_data)
        loaded = read_cached_issues(_REPO)
        before = cache_file.read_bytes()

        assert update_cached_issue(_REPO, _fresh(sample_issue), loaded) is False
        assert cache_file.read_bytes() == before

    @pytest.mark.parametrize("side", ["disk", "issue"])
    def test_unparseable_timestamp_skips(
        self,
        side: str,
        cache_file: Path,
        sample_cache_data: CacheData,
        sample_issue: IssueData,
    ) -> None:
        issue = _fresh(sample_issue)
        if side == "disk":
            sample_cache_data["issues"]["123"]["updated_at"] = "not a time"
        else:
            issue["updated_at"] = "not a time"
        _seed(cache_file, sample_cache_data)
        loaded = read_cached_issues(_REPO)
        before = cache_file.read_bytes()

        assert update_cached_issue(_REPO, issue, loaded) is False
        assert cache_file.read_bytes() == before

    def test_cached_parent_and_links_are_kept(
        self,
        cache_file: Path,
        sample_cache_data: CacheData,
        sample_issue: IssueData,
    ) -> None:
        disk_entry: dict[str, Any] = sample_cache_data["issues"]["123"]  # type: ignore[assignment]
        disk_entry.update(copy.deepcopy(_LINK_VALUES))
        _seed(cache_file, sample_cache_data)
        loaded = read_cached_issues(_REPO)
        issue = _fresh(sample_issue, parent={"repo": "test/repo", "number": 8})

        assert update_cached_issue(_REPO, issue, loaded) is True

        entry = _read(cache_file)["issues"]["123"]
        for field, value in _LINK_VALUES.items():
            assert entry[field] == value
        assert entry["title"] == "New title"

    def test_disk_changed_since_baseline_keeps_disk_labels(
        self,
        cache_file: Path,
        sample_cache_data: CacheData,
        sample_issue: IssueData,
    ) -> None:
        _seed(cache_file, sample_cache_data)
        loaded = read_cached_issues(_REPO)
        changed = copy.deepcopy(sample_cache_data)
        changed["issues"]["123"]["labels"] = ["status-03:planning"]
        _seed(cache_file, changed)
        issue = _fresh(sample_issue, labels=["status-02:awaiting-planning"])

        assert update_cached_issue(_REPO, issue, loaded) is True

        entry = _read(cache_file)["issues"]["123"]
        assert entry["labels"] == ["status-03:planning"]
        assert entry["title"] == "New title"

    def test_unchanged_disk_takes_issue_labels(
        self,
        cache_file: Path,
        sample_cache_data: CacheData,
        sample_issue: IssueData,
    ) -> None:
        _seed(cache_file, sample_cache_data)
        loaded = read_cached_issues(_REPO)
        issue = _fresh(sample_issue, labels=["status-04:plan-review"])

        assert update_cached_issue(_REPO, issue, loaded) is True
        assert _read(cache_file)["issues"]["123"]["labels"] == ["status-04:plan-review"]

    def test_lock_failure_returns_false(
        self,
        cache_file: Path,
        sample_cache_data: CacheData,
        sample_issue: IssueData,
    ) -> None:
        _seed(cache_file, sample_cache_data)
        loaded = read_cached_issues(_REPO)
        before = cache_file.read_bytes()

        with patch(_CACHE_LOCK, side_effect=FileLockTimeout("held")):
            assert update_cached_issue(_REPO, _fresh(sample_issue), loaded) is False

        assert cache_file.read_bytes() == before

    def test_unexpected_error_returns_false(
        self,
        cache_file: Path,
        sample_cache_data: CacheData,
        sample_issue: IssueData,
    ) -> None:
        _seed(cache_file, sample_cache_data)
        loaded = read_cached_issues(_REPO)

        with patch(f"{_LINKS}._load_cache_file", side_effect=RuntimeError("boom")):
            assert update_cached_issue(_REPO, _fresh(sample_issue), loaded) is False

    def test_unreadable_file_returns_false(
        self, cache_file: Path, sample_issue: IssueData
    ) -> None:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text("{not json", encoding="utf-8")

        assert update_cached_issue(_REPO, _fresh(sample_issue), {}) is False
        assert cache_file.read_text(encoding="utf-8") == "{not json"


class TestReadCachedIssues:
    """read_cached_issues returns the entries as on disk."""

    def test_missing_file_returns_empty(self) -> None:
        assert not read_cached_issues(_REPO)

    def test_returns_entries(
        self, cache_file: Path, sample_cache_data: CacheData
    ) -> None:
        _seed(cache_file, sample_cache_data)
        assert read_cached_issues(_REPO) == sample_cache_data["issues"]
