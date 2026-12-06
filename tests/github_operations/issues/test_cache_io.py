"""Tests for issue cache functionality — file I/O and metrics.

Split from the original test_issue_cache.py by whole test class.
"""

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from mcp_workspace.github_operations.caching._store import _REPLACE_ATTEMPTS
from mcp_workspace.github_operations.issues import (
    CacheData,
    IssueData,
)
from mcp_workspace.github_operations.issues._cache_io import (
    _get_cache_file_path,
    _load_cache_file,
    _log_cache_metrics,
    _save_cache_file,
    merge_into_cache_file,
)
from mcp_workspace.github_operations.issues.cache import (
    _log_stale_cache_entries,
)
from mcp_workspace.utils.repo_identifier import RepoIdentifier


class TestCacheMetricsLogging:
    """Tests for _log_cache_metrics function."""

    def test_log_cache_metrics_hit(self, caplog: pytest.LogCaptureFixture) -> None:
        """Test cache hit metrics logging."""
        caplog.set_level(
            logging.DEBUG, logger="mcp_workspace.github_operations.issues._cache_io"
        )

        _log_cache_metrics("hit", "test-repo", age_minutes=15, issue_count=5)

        assert "Cache hit for test-repo: age=15m, issues=5" in caplog.text

    def test_log_cache_metrics_miss(self, caplog: pytest.LogCaptureFixture) -> None:
        """Test cache miss metrics logging."""
        caplog.set_level(
            logging.DEBUG, logger="mcp_workspace.github_operations.issues._cache_io"
        )

        _log_cache_metrics("miss", "test-repo", reason="no_cache")

        assert "Cache miss for test-repo: reason='no_cache'" in caplog.text

    def test_log_cache_metrics_refresh(self, caplog: pytest.LogCaptureFixture) -> None:
        """Test cache refresh metrics logging."""
        caplog.set_level(
            logging.DEBUG, logger="mcp_workspace.github_operations.issues._cache_io"
        )

        _log_cache_metrics("refresh", "test-repo", refresh_type="full", issue_count=10)

        assert "Cache refresh for test-repo: type=full, new_issues=10" in caplog.text

    def test_log_cache_metrics_save(self, caplog: pytest.LogCaptureFixture) -> None:
        """Test cache save metrics logging."""
        caplog.set_level(
            logging.DEBUG, logger="mcp_workspace.github_operations.issues._cache_io"
        )

        _log_cache_metrics("save", "test-repo", total_issues=25)

        assert "Cache save for test-repo: total_issues=25" in caplog.text


class TestCacheFilePath:
    """Tests for _get_cache_file_path function."""

    def test_get_cache_file_path_basic(self, cache_dir: Path) -> None:
        """Test basic cache file path generation."""
        repo_identifier = RepoIdentifier.from_full_name("owner/repo")
        path = _get_cache_file_path(repo_identifier)

        expected_dir = cache_dir / "coordinator_cache"
        expected_file = expected_dir / "github_com_owner_repo.issues.json"

        assert path == expected_file

    def test_get_cache_file_path_complex_names(self) -> None:
        """Test cache file path with complex repository names."""
        test_cases = [
            ("anthropics/claude-code", "github_com_anthropics_claude-code.issues.json"),
            ("user/repo-with-dashes", "github_com_user_repo-with-dashes.issues.json"),
            (
                "org/very.long.repo.name",
                "github_com_org_very.long.repo.name.issues.json",
            ),
        ]

        for full_name, expected_filename in test_cases:
            repo_identifier = RepoIdentifier.from_full_name(full_name)
            path = _get_cache_file_path(repo_identifier)
            assert path.name == expected_filename


class TestCacheFileOperations:
    """Tests for cache file load/save operations."""

    def test_load_cache_file_nonexistent(self) -> None:
        """Test loading non-existent cache file returns empty structure."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "nonexistent.json"
            result = _load_cache_file(cache_path)

            assert result == {
                "last_checked": None,
                "last_full_refresh": None,
                "updates_covered_through": None,
                "cached_at": {},
                "version": None,
                "issues": {},
            }

    def test_load_cache_file_valid(self, sample_cache_data: CacheData) -> None:
        """Test loading valid cache file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "cache.json"
            cache_path.write_text(json.dumps(sample_cache_data))

            result = _load_cache_file(cache_path)
            # cached_at is surfaced with a safe default when absent;
            # updates_covered_through and version round-trip from the fixture.
            expected: CacheData = {**sample_cache_data, "cached_at": {}}
            assert result == expected

    def test_load_cache_file_invalid_json(self) -> None:
        """Test loading corrupted JSON file returns empty structure."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "invalid.json"
            cache_path.write_text("invalid json content")

            result = _load_cache_file(cache_path)
            assert result == {
                "last_checked": None,
                "last_full_refresh": None,
                "updates_covered_through": None,
                "cached_at": {},
                "version": None,
                "issues": {},
            }

    def test_load_cache_file_invalid_structure(self) -> None:
        """Test loading file with invalid structure returns empty structure."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "invalid_structure.json"
            cache_path.write_text('{"wrong_key": "value"}')

            result = _load_cache_file(cache_path)
            assert result == {
                "last_checked": None,
                "last_full_refresh": None,
                "updates_covered_through": None,
                "cached_at": {},
                "version": None,
                "issues": {},
            }

    def test_save_cache_file_success(self, sample_cache_data: CacheData) -> None:
        """Test successful cache file save with atomic write."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "subdir" / "cache.json"

            result = _save_cache_file(cache_path, sample_cache_data)
            assert result is True

            # Verify file was created and data is correct
            assert cache_path.exists()
            saved_data = json.loads(cache_path.read_text())
            assert saved_data == sample_cache_data

    def test_save_cache_file_creates_directory(
        self, sample_cache_data: CacheData
    ) -> None:
        """Test cache file save creates parent directories."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = Path(tmpdir) / "deep" / "nested" / "dirs" / "cache.json"

            result = _save_cache_file(cache_path, sample_cache_data)
            assert result is True
            assert cache_path.exists()

    def test_save_cache_file_permission_error(
        self, sample_cache_data: CacheData, tmp_path: Path
    ) -> None:
        """Test cache file save handles temp-file creation errors gracefully."""
        cache_path = tmp_path / "cache.json"
        with patch(
            "mcp_workspace.github_operations.caching._store.tempfile.mkstemp",
            side_effect=PermissionError("Access denied"),
        ):
            result = _save_cache_file(cache_path, sample_cache_data)
        assert result is False
        assert not cache_path.exists()


class TestSaveCacheFileAtomicity:
    """Tests for unique temp files, cleanup and replace retry in _save_cache_file."""

    _REPLACE = "mcp_workspace.github_operations.caching._store.os.replace"
    _SLEEP = "mcp_workspace.github_operations.caching._store.time.sleep"

    def test_unique_temp_paths_in_target_directory(
        self, sample_cache_data: CacheData, tmp_path: Path
    ) -> None:
        """Two saves use different temp files next to the target."""
        cache_path = tmp_path / "x.issues.json"
        sources: list[str] = []
        real_replace = os.replace

        def recording_replace(src: str, dst: Any) -> None:
            sources.append(src)
            real_replace(src, dst)

        with patch(self._REPLACE, side_effect=recording_replace):
            assert _save_cache_file(cache_path, sample_cache_data) is True
            assert _save_cache_file(cache_path, sample_cache_data) is True

        assert len(sources) == 2
        assert sources[0] != sources[1]
        for src in sources:
            src_path = Path(src)
            assert src_path.parent == tmp_path
            assert src_path.name != "x.issues.tmp"
            assert src_path.name.endswith(".tmp")
        assert list(tmp_path.glob("*.tmp")) == []

    def test_write_failure_cleans_up_temp_file(
        self, sample_cache_data: CacheData, tmp_path: Path
    ) -> None:
        """A failing json.dump returns False and leaves no temp file."""
        cache_path = tmp_path / "x.issues.json"
        with patch(
            "mcp_workspace.github_operations.caching._store.json.dump",
            side_effect=OSError("disk full"),
        ):
            result = _save_cache_file(cache_path, sample_cache_data)

        assert result is False
        assert list(tmp_path.glob("*.tmp")) == []
        assert not cache_path.exists()

    def test_replace_fails_once_then_succeeds(
        self, sample_cache_data: CacheData, tmp_path: Path
    ) -> None:
        """One transient os.replace failure is retried after a sleep."""
        cache_path = tmp_path / "x.issues.json"
        real_replace = os.replace
        calls = {"n": 0}

        def flaky_replace(src: str, dst: Any) -> None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise PermissionError("locked")
            real_replace(src, dst)

        with (
            patch(self._REPLACE, side_effect=flaky_replace),
            patch(self._SLEEP) as mock_sleep,
        ):
            result = _save_cache_file(cache_path, sample_cache_data)

        assert result is True
        assert mock_sleep.call_count == 1
        assert json.loads(cache_path.read_text()) == sample_cache_data
        assert list(tmp_path.glob("*.tmp")) == []

    def test_replace_fails_every_attempt_returns_false(
        self,
        sample_cache_data: CacheData,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Failing every os.replace attempt returns False, logs a warning, cleans up."""
        caplog.set_level(
            logging.WARNING, logger="mcp_workspace.github_operations.issues.cache"
        )
        cache_path = tmp_path / "x.issues.json"

        with (
            patch(self._REPLACE, side_effect=PermissionError("locked")) as mock_rep,
            patch(self._SLEEP) as mock_sleep,
        ):
            result = _save_cache_file(cache_path, sample_cache_data)

        assert result is False
        assert mock_rep.call_count == _REPLACE_ATTEMPTS
        assert mock_sleep.call_count == _REPLACE_ATTEMPTS - 1
        assert "Cache save error" in caplog.text
        assert list(tmp_path.glob("*.tmp")) == []
        assert not cache_path.exists()


def _issue(number: int, title: str = "Test") -> IssueData:
    """Build a minimal IssueData entry."""
    return {
        "number": number,
        "state": "open",
        "labels": [],
        "assignees": [],
        "user": "testuser",
        "created_at": "2025-12-31T08:00:00Z",
        "locked": False,
        "author_association": "OWNER",
        "title": title,
        "body": "",
        "url": f"http://test.com/{number}",
        "updated_at": "2025-12-31T08:00:00Z",
    }


class TestMergeIntoCacheFile:
    """Tests for merge_into_cache_file."""

    _METADATA: dict[str, Any] = {
        "last_checked": "2026-01-01T10:00:00Z",
        "last_full_refresh": "2026-01-01T09:00:00Z",
        "updates_covered_through": "2026-01-01T09:30:00Z",
        "version": 3,
    }

    def _write_on_disk(self, path: Path) -> dict[str, IssueData]:
        """Write a cache file as another process would have left it.

        Returns the written issues, passed as ``loaded``: the merge sees no
        entry changed since the load.
        """
        data: dict[str, Any] = {
            **self._METADATA,
            "cached_at": {
                "1": "2026-01-01T08:00:00Z",
                "2": "2026-01-01T08:00:00Z",
                "3": "2026-01-01T08:00:00Z",
            },
            "issues": {
                "1": _issue(1, "on disk 1"),
                "2": _issue(2, "on disk 2"),
                "3": _issue(3, "on disk 3"),
            },
        }
        path.write_text(json.dumps(data))
        issues: dict[str, IssueData] = data["issues"]
        return issues

    def test_unnamed_entries_and_metadata_survive(self, tmp_path: Path) -> None:
        """Entries not named survive; metadata is left as on disk."""
        path = tmp_path / "x.issues.json"
        loaded = self._write_on_disk(path)

        result = merge_into_cache_file(
            path,
            {"1": _issue(1, "new 1")},
            {"1": "2026-01-02T00:00:00Z"},
            loaded=loaded,
        )

        assert result is True
        saved = json.loads(path.read_text())
        for key, value in self._METADATA.items():
            assert saved[key] == value
        assert saved["issues"]["2"]["title"] == "on disk 2"
        assert saved["issues"]["3"]["title"] == "on disk 3"
        assert saved["cached_at"]["2"] == "2026-01-01T08:00:00Z"
        assert saved["cached_at"]["3"] == "2026-01-01T08:00:00Z"

    def test_entry_with_stamp_is_written_and_stamped(self, tmp_path: Path) -> None:
        """An entry given with a stamp replaces the on-disk one and its stamp."""
        path = tmp_path / "x.issues.json"
        loaded = self._write_on_disk(path)

        merge_into_cache_file(
            path,
            {"1": _issue(1, "new 1"), "9": _issue(9, "new 9")},
            {"1": "2026-01-02T00:00:00Z", "9": "2026-01-02T00:00:00Z"},
            loaded=loaded,
        )

        saved = json.loads(path.read_text())
        assert saved["issues"]["1"]["title"] == "new 1"
        assert saved["issues"]["9"]["title"] == "new 9"
        assert saved["cached_at"]["1"] == "2026-01-02T00:00:00Z"
        assert saved["cached_at"]["9"] == "2026-01-02T00:00:00Z"

    def test_entry_without_stamp_keeps_on_disk_stamp(self, tmp_path: Path) -> None:
        """An entry given without a stamp keeps the stamp already on disk."""
        path = tmp_path / "x.issues.json"
        loaded = self._write_on_disk(path)

        merge_into_cache_file(path, {"2": _issue(2, "new 2")}, {}, loaded=loaded)

        saved = json.loads(path.read_text())
        assert saved["issues"]["2"]["title"] == "new 2"
        assert saved["cached_at"]["2"] == "2026-01-01T08:00:00Z"

    def test_none_drops_entry_and_stamp(self, tmp_path: Path) -> None:
        """None drops the entry and its stamp."""
        path = tmp_path / "x.issues.json"
        loaded = self._write_on_disk(path)

        merge_into_cache_file(path, {"3": None}, {}, loaded=loaded)

        saved = json.loads(path.read_text())
        assert "3" not in saved["issues"]
        assert "3" not in saved["cached_at"]
        assert set(saved["issues"]) == {"1", "2"}

    def test_empty_mappings_leave_file_unchanged(self, tmp_path: Path) -> None:
        """Empty mappings write nothing and return False."""
        path = tmp_path / "x.issues.json"
        loaded = self._write_on_disk(path)
        before = path.read_text()
        mtime = path.stat().st_mtime_ns

        with patch(
            "mcp_workspace.github_operations.issues._cache_io._save_cache_file"
        ) as mock_save:
            result = merge_into_cache_file(path, {}, {}, loaded=loaded)

        assert result is False
        mock_save.assert_not_called()
        assert path.read_text() == before
        assert path.stat().st_mtime_ns == mtime

    def test_empty_mappings_do_not_create_missing_file(self, tmp_path: Path) -> None:
        """A missing file is not created for empty mappings."""
        path = tmp_path / "missing.issues.json"

        assert merge_into_cache_file(path, {}, {}, loaded={}) is False
        assert not path.exists()


class TestStalenessLogging:
    """Tests for _log_stale_cache_entries function."""

    def test_log_stale_cache_entries_state_change(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test logging when issue state changes."""
        caplog.set_level(
            logging.INFO, logger="mcp_workspace.github_operations.issues.cache"
        )

        cached_issues: dict[str, IssueData] = {
            "123": {
                "number": 123,
                "state": "open",
                "labels": ["bug"],
                "assignees": [],
                "user": "testuser",
                "created_at": "2025-12-31T08:00:00Z",
                "locked": False,
                "author_association": "OWNER",
                "title": "Test",
                "body": "Test",
                "url": "http://test.com",
                "updated_at": "2025-12-31T08:00:00Z",
            }
        }
        fresh_issues: dict[str, IssueData] = {
            "123": {
                "number": 123,
                "state": "closed",
                "labels": ["bug"],
                "assignees": [],
                "user": "testuser",
                "created_at": "2025-12-31T08:00:00Z",
                "locked": False,
                "author_association": "OWNER",
                "title": "Test",
                "body": "Test",
                "url": "http://test.com",
                "updated_at": "2025-12-31T08:00:00Z",
            }
        }

        _log_stale_cache_entries(cached_issues, fresh_issues)

        assert "Issue #123: cached state 'open' != actual 'closed'" in caplog.text

    def test_log_stale_cache_entries_label_change(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test logging when issue labels change."""
        caplog.set_level(
            logging.INFO, logger="mcp_workspace.github_operations.issues.cache"
        )

        cached_issues: dict[str, IssueData] = {
            "123": {
                "number": 123,
                "state": "open",
                "labels": ["status-02:awaiting-planning"],
                "assignees": [],
                "user": "testuser",
                "created_at": "2025-12-31T08:00:00Z",
                "locked": False,
                "author_association": "OWNER",
                "title": "Test",
                "body": "Test",
                "url": "http://test.com",
                "updated_at": "2025-12-31T08:00:00Z",
            }
        }
        fresh_issues: dict[str, IssueData] = {
            "123": {
                "number": 123,
                "state": "open",
                "labels": ["status-03:planning"],
                "assignees": [],
                "user": "testuser",
                "created_at": "2025-12-31T08:00:00Z",
                "locked": False,
                "author_association": "OWNER",
                "title": "Test",
                "body": "Test",
                "url": "http://test.com",
                "updated_at": "2025-12-31T08:00:00Z",
            }
        }

        _log_stale_cache_entries(cached_issues, fresh_issues)

        assert "Issue #123: cached labels" in caplog.text
        assert "status-02:awaiting-planning" in caplog.text
        assert "status-03:planning" in caplog.text

    def test_log_stale_cache_entries_missing_issue(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test logging when cached issue no longer exists."""
        caplog.set_level(
            logging.INFO, logger="mcp_workspace.github_operations.issues.cache"
        )

        cached_issues: dict[str, IssueData] = {
            "123": {
                "number": 123,
                "state": "open",
                "labels": ["bug"],
                "assignees": [],
                "user": "testuser",
                "created_at": "2025-12-31T08:00:00Z",
                "locked": False,
                "author_association": "OWNER",
                "title": "Test",
                "body": "Test",
                "url": "http://test.com",
                "updated_at": "2025-12-31T08:00:00Z",
            }
        }
        fresh_issues: dict[str, IssueData] = {}

        _log_stale_cache_entries(cached_issues, fresh_issues)

        assert "Issue #123: no longer exists in repository" in caplog.text

    def test_log_stale_cache_entries_no_changes(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test no logging when no changes detected."""
        cached_issues: dict[str, IssueData] = {
            "123": {
                "number": 123,
                "state": "open",
                "labels": ["bug"],
                "assignees": [],
                "user": "testuser",
                "created_at": "2025-12-31T08:00:00Z",
                "locked": False,
                "author_association": "OWNER",
                "title": "Test",
                "body": "Test",
                "url": "http://test.com",
                "updated_at": "2025-12-31T08:00:00Z",
            }
        }
        fresh_issues: dict[str, IssueData] = {
            "123": {
                "number": 123,
                "state": "open",
                "labels": ["bug"],
                "assignees": [],
                "user": "testuser",
                "created_at": "2025-12-31T08:00:00Z",
                "locked": False,
                "author_association": "OWNER",
                "title": "Test",
                "body": "Test",
                "url": "http://test.com",
                "updated_at": "2025-12-31T08:00:00Z",
            }
        }

        _log_stale_cache_entries(cached_issues, fresh_issues)

        # Should not log anything for unchanged issues
        assert "Issue #123:" not in caplog.text
