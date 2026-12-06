"""Rules of the locked merge in ``merge_into_cache_file``."""

import contextlib
import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

import pytest

from mcp_workspace.github_operations.issues import IssueData
from mcp_workspace.github_operations.issues._cache_io import merge_into_cache_file
from mcp_workspace.utils.file_lock import FileLockTimeout

_CACHE_LOCK_TARGET = "mcp_workspace.github_operations.caching._store.cache_lock"
_SAVE_TARGET = "mcp_workspace.github_operations.issues._cache_io._save_cache_file"
_DISK_STAMP = "2026-01-01T08:00:00Z"
_NEW_STAMP = "2026-01-02T00:00:00Z"
_METADATA: dict[str, Any] = {
    "last_checked": "2026-01-01T10:00:00Z",
    "last_full_refresh": "2026-01-01T09:00:00Z",
    "updates_covered_through": "2026-01-01T09:30:00Z",
    "version": 3,
}


def _issue(
    number: int, title: str = "Test", labels: list[str] | None = None, **extra: Any
) -> IssueData:
    """Build a minimal IssueData entry."""
    return cast(
        IssueData,
        {
            "number": number,
            "state": "open",
            "labels": labels if labels is not None else [],
            "assignees": [],
            "user": "testuser",
            "created_at": "2025-12-31T08:00:00Z",
            "locked": False,
            "author_association": "OWNER",
            "title": title,
            "body": "",
            "url": f"http://test.com/{number}",
            "updated_at": "2025-12-31T08:00:00Z",
            **extra,
        },
    )


def _write_on_disk(
    path: Path, issues: dict[str, IssueData], **metadata: Any
) -> dict[str, IssueData]:
    """Write a cache file as another process would have left it; return its issues."""
    data: dict[str, Any] = {
        **_METADATA,
        **metadata,
        "cached_at": dict.fromkeys(issues, _DISK_STAMP),
        "issues": issues,
    }
    path.write_text(json.dumps(data))
    return issues


def _saved(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(path.read_text())
    return result


@pytest.fixture
def path(tmp_path: Path) -> Path:
    """Cache file path."""
    return tmp_path / "x.issues.json"


class TestConflict:
    """Disk labels win for an entry changed on disk since the load."""

    def test_disk_entry_changed_since_load_keeps_disk_labels(self, path: Path) -> None:
        loaded = {"1": _issue(1, "old", ["loaded"])}
        _write_on_disk(path, {"1": _issue(1, "old", ["disk"])})

        merge_into_cache_file(
            path, {"1": _issue(1, "mine", ["mine"])}, {}, loaded=loaded
        )

        entry = _saved(path)["issues"]["1"]
        assert entry["labels"] == ["disk"]
        assert entry["title"] == "mine"

    def test_disk_entry_unchanged_takes_this_calls_labels(self, path: Path) -> None:
        loaded = _write_on_disk(path, {"1": _issue(1, "old", ["disk"])})

        merge_into_cache_file(
            path, {"1": _issue(1, "mine", ["mine"])}, {}, loaded=loaded
        )

        entry = _saved(path)["issues"]["1"]
        assert entry == _issue(1, "mine", ["mine"])

    def test_key_absent_from_loaded_counts_as_changed(self, path: Path) -> None:
        _write_on_disk(path, {"1": _issue(1, "old", ["disk"])})

        merge_into_cache_file(path, {"1": _issue(1, "mine", ["mine"])}, {}, loaded={})

        entry = _saved(path)["issues"]["1"]
        assert entry["labels"] == ["disk"]
        assert entry["title"] == "mine"

    def test_key_on_neither_side_takes_this_calls_entry(self, path: Path) -> None:
        loaded = _write_on_disk(path, {"1": _issue(1)})

        merge_into_cache_file(
            path, {"9": _issue(9, "mine", ["mine"])}, {}, loaded=loaded
        )

        assert _saved(path)["issues"]["9"] == _issue(9, "mine", ["mine"])


class TestRemovedAndUnnamed:
    """None drops an entry; keys not named stay as on disk."""

    def test_none_drops_entry_and_stamp_others_kept(self, path: Path) -> None:
        loaded = _write_on_disk(path, {"1": _issue(1, "one"), "2": _issue(2, "two")})

        merge_into_cache_file(path, {"1": None}, {}, loaded=loaded)

        saved = _saved(path)
        assert "1" not in saved["issues"]
        assert "1" not in saved["cached_at"]
        assert saved["issues"]["2"] == _issue(2, "two")
        assert saved["cached_at"]["2"] == _DISK_STAMP


class TestLinkOnly:
    """A link-only entry writes nothing but its link fields."""

    def test_only_link_fields_taken_from_this_call(self, path: Path) -> None:
        disk = _issue(
            1,
            "disk title",
            ["disk"],
            blocked_by=[{"repo_full_name": "o/r", "number": 5, "state": "open"}],
            blocked_by_listed={"open": 1, "total": 1},
            sub_issues_relist_pending=True,
        )
        loaded = _write_on_disk(path, {"1": disk})
        mine = _issue(
            1,
            "my title",
            ["mine"],
            sub_issues=[{"repo_full_name": "o/r", "number": 2, "state": "open"}],
            sub_issues_listed={"total": 1, "completed": 0},
        )

        merge_into_cache_file(path, {}, {}, loaded=loaded, link_only={"1": mine})

        saved = _saved(path)
        entry = saved["issues"]["1"]
        assert entry["title"] == "disk title"
        assert entry["labels"] == ["disk"]
        assert entry["sub_issues"] == mine.get("sub_issues")
        assert entry["sub_issues_listed"] == {"total": 1, "completed": 0}
        assert "blocked_by" not in entry
        assert "blocked_by_listed" not in entry
        assert "sub_issues_relist_pending" not in entry
        assert saved["cached_at"]["1"] == _DISK_STAMP

    def test_key_missing_on_disk_not_added(self, path: Path) -> None:
        loaded = _write_on_disk(path, {"1": _issue(1)})

        merge_into_cache_file(
            path,
            {},
            {},
            loaded=loaded,
            link_only={"9": _issue(9, sub_issues_relist_pending=True)},
        )

        saved = _saved(path)
        assert "9" not in saved["issues"]
        assert "9" not in saved["cached_at"]


class TestMetadata:
    """Timestamps keep the newer value; cursor and version come from this call."""

    def test_newer_disk_timestamps_kept(self, path: Path) -> None:
        loaded = _write_on_disk(path, {})
        mine = {
            "last_checked": "2026-01-01T07:00:00Z",
            "last_full_refresh": "2026-01-01T06:00:00Z",
            "updates_covered_through": "2026-01-01T05:00:00Z",
            "version": 4,
        }

        merge_into_cache_file(path, {}, {}, loaded=loaded, metadata=mine)

        saved = _saved(path)
        assert saved["last_checked"] == _METADATA["last_checked"]
        assert saved["last_full_refresh"] == _METADATA["last_full_refresh"]
        assert saved["updates_covered_through"] == "2026-01-01T05:00:00Z"
        assert saved["version"] == 4

    def test_newer_timestamps_from_this_call_win(self, path: Path) -> None:
        loaded = _write_on_disk(path, {})
        mine = {
            "last_checked": "2026-01-02T10:00:00+00:00",
            "last_full_refresh": "2026-01-02T09:00:00+00:00",
            "updates_covered_through": "2026-01-02T08:00:00+00:00",
            "version": 3,
        }

        merge_into_cache_file(path, {}, {}, loaded=loaded, metadata=mine)

        saved = _saved(path)
        for field, value in mine.items():
            assert saved[field] == value

    @pytest.mark.parametrize("disk_value", ["not a timestamp", None], ids=str)
    def test_unusable_disk_timestamp_loses(
        self, path: Path, disk_value: str | None
    ) -> None:
        loaded = _write_on_disk(
            path, {}, last_checked=disk_value, last_full_refresh=disk_value
        )
        mine = {**_METADATA, "last_checked": "2025-01-01T00:00:00Z"}

        merge_into_cache_file(path, {}, {}, loaded=loaded, metadata=mine)

        saved = _saved(path)
        assert saved["last_checked"] == "2025-01-01T00:00:00Z"
        assert saved["last_full_refresh"] == _METADATA["last_full_refresh"]

    def test_without_metadata_disk_values_stay(self, path: Path) -> None:
        loaded = _write_on_disk(path, {"1": _issue(1)})

        merge_into_cache_file(
            path, {"1": _issue(1, "mine")}, {"1": _NEW_STAMP}, loaded=loaded
        )

        saved = _saved(path)
        for field, value in _METADATA.items():
            assert saved[field] == value


class TestLock:
    """The merge saves under the cache lock and skips the save without it."""

    def test_save_runs_inside_lock(self, path: Path) -> None:
        loaded = _write_on_disk(path, {"1": _issue(1)})
        held = {"now": False}
        seen: list[bool] = []

        @contextlib.contextmanager
        def recording_lock(_path: Path) -> Iterator[None]:
            held["now"] = True
            try:
                yield
            finally:
                held["now"] = False

        def recording_save(_path: Path, _data: Any) -> bool:
            seen.append(held["now"])
            return True

        with (
            patch(_CACHE_LOCK_TARGET, side_effect=recording_lock),
            patch(_SAVE_TARGET, side_effect=recording_save),
        ):
            result = merge_into_cache_file(
                path, {"1": _issue(1, "mine")}, {}, loaded=loaded
            )

        assert result is True
        assert seen == [True]
        assert held["now"] is False

    def test_lock_failure_returns_false_and_leaves_file(
        self, path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.WARNING)
        loaded = _write_on_disk(path, {"1": _issue(1)})
        before = path.read_bytes()

        with patch(_CACHE_LOCK_TARGET, side_effect=FileLockTimeout("held")):
            result = merge_into_cache_file(
                path, {"1": _issue(1, "mine")}, {"1": _NEW_STAMP}, loaded=loaded
            )

        assert result is False
        assert path.read_bytes() == before
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert any("save skipped" in msg for msg in warnings)
