"""Tests for the generic JSON cache store and get_issue_cache_last_checked."""

from __future__ import annotations

import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from mcp_workspace.github_operations.caching import _store
from mcp_workspace.github_operations.caching._store import (
    PROBLEM_MAX_AGE,
    _save_cache_file,
    cache_file_path,
    cache_lock,
    load_json,
    new_expiry,
    run_locked,
)
from mcp_workspace.github_operations.issues import (
    _get_cache_file_path,
    get_issue_cache_last_checked,
)
from mcp_workspace.github_operations.issues import _save_cache_file as reexported
from mcp_workspace.utils.file_lock import FileLockTimeout, file_lock
from mcp_workspace.utils.repo_identifier import RepoIdentifier
from mcp_workspace.utils.timezone_utils import parse_iso_timestamp

_REPO = RepoIdentifier("o", "r")
_NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


class TestNewExpiry:
    """Tests for new_expiry."""

    def test_max_age_jitter_range(self) -> None:
        for _ in range(50):
            expires = parse_iso_timestamp(new_expiry(_NOW, timedelta(hours=24)))
            assert _NOW + timedelta(hours=18) <= expires <= _NOW + timedelta(hours=24)

    def test_default_jitter_range(self) -> None:
        for _ in range(50):
            expires = parse_iso_timestamp(new_expiry(_NOW))
            assert _NOW + timedelta(hours=4.5) <= expires <= _NOW + timedelta(hours=6)

    def test_problem_max_age_jitter_range(self) -> None:
        for _ in range(50):
            expires = parse_iso_timestamp(new_expiry(_NOW, PROBLEM_MAX_AGE))
            low = _NOW + timedelta(minutes=7.5)
            assert low <= expires <= _NOW + timedelta(minutes=10)


class TestCacheFilePath:
    """Tests for cache_file_path."""

    def test_path_layout(self, cache_dir: Path) -> None:
        path = cache_file_path(_REPO, "prs")
        assert path == (
            cache_dir / "coordinator_cache" / f"{_REPO.cache_safe_name}.prs.json"
        )

    def test_issues_suffix_matches_issue_cache(self) -> None:
        assert _get_cache_file_path(_REPO) == cache_file_path(_REPO, "issues")


class TestLoadJson:
    """Tests for load_json."""

    def test_missing_file(self, tmp_path: Path) -> None:
        assert load_json(tmp_path / "missing.json") == {}

    def test_invalid_json(self, tmp_path: Path) -> None:
        path = tmp_path / "bad.json"
        path.write_text("not json", encoding="utf-8")
        assert load_json(path) == {}

    def test_non_dict(self, tmp_path: Path) -> None:
        path = tmp_path / "list.json"
        path.write_text("[1, 2]", encoding="utf-8")
        assert load_json(path) == {}

    @pytest.mark.parametrize("data", [{"version": 2, "a": 1}, {"a": 1}])
    def test_version_mismatch_or_missing(
        self, tmp_path: Path, data: dict[str, Any]
    ) -> None:
        path = tmp_path / "v.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        assert load_json(path, expected_version=1) == {}

    def test_matching_version(self, tmp_path: Path) -> None:
        path = tmp_path / "v.json"
        data = {"version": 1, "a": 1}
        path.write_text(json.dumps(data), encoding="utf-8")
        assert load_json(path, expected_version=1) == data

    def test_no_expected_version(self, tmp_path: Path) -> None:
        path = tmp_path / "v.json"
        data = {"version": 7, "a": 1}
        path.write_text(json.dumps(data), encoding="utf-8")
        assert load_json(path) == data


def test_save_round_trips_through_load_json(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "x.prs.json"
    data = {"version": 1, "entries": {"1": {"fp": ["a"]}}}
    assert _save_cache_file(path, data) is True
    assert load_json(path, expected_version=1) == data


class TestCacheLock:
    """Tests for cache_lock and run_locked."""

    _CACHE_LOCK = "mcp_workspace.github_operations.caching._store.cache_lock"

    def test_sidecar_lock_file_created_and_kept(self, tmp_path: Path) -> None:
        path = tmp_path / "x.issues.json"
        sidecar = tmp_path / "x.issues.json.lock"
        with cache_lock(path):
            assert sidecar.exists()
        assert sidecar.exists()
        assert not path.exists()

    def test_released_after_with_block(self, tmp_path: Path) -> None:
        path = tmp_path / "x.issues.json"
        with cache_lock(path):
            pass
        with cache_lock(path):
            pass

    def test_timeout_while_held_by_other_thread(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(_store, "CACHE_LOCK_TIMEOUT_SECONDS", 0.05)
        path = tmp_path / "x.issues.json"
        held = threading.Event()
        release = threading.Event()

        def holder() -> None:
            with cache_lock(path):
                held.set()
                release.wait(2)

        thread = threading.Thread(target=holder)
        thread.start()
        try:
            assert held.wait(2)
            with pytest.raises(FileLockTimeout):
                with cache_lock(path):
                    pass
        finally:
            release.set()
            thread.join(2)

    def test_run_locked_returns_result_and_holds_lock(self, tmp_path: Path) -> None:
        path = tmp_path / "x.issues.json"
        sidecar = tmp_path / "x.issues.json.lock"
        outcome: dict[str, BaseException | None] = {}

        def try_lock() -> None:
            try:
                with file_lock(sidecar, 0):
                    outcome["error"] = None
            except OSError as e:
                outcome["error"] = e

        def update() -> bool:
            thread = threading.Thread(target=try_lock)
            thread.start()
            thread.join(2)
            return True

        assert run_locked(path, update) is True
        assert isinstance(outcome["error"], FileLockTimeout)

    def test_run_locked_returns_false_result(self, tmp_path: Path) -> None:
        assert run_locked(tmp_path / "x.issues.json", lambda: False) is False

    @pytest.mark.parametrize(
        "error", [FileLockTimeout("held"), OSError("denied")], ids=["timeout", "os"]
    )
    def test_run_locked_lock_failure(
        self,
        tmp_path: Path,
        error: OSError,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.WARNING, logger=_store.__name__)
        update = MagicMock(return_value=True)
        with patch(self._CACHE_LOCK, side_effect=error):
            result = run_locked(tmp_path / "x.issues.json", update)
        assert result is False
        update.assert_not_called()
        assert "save skipped" in caplog.text

    def test_run_locked_propagates_update_errors(self, tmp_path: Path) -> None:
        def update() -> bool:
            raise ValueError("boom")

        with pytest.raises(ValueError, match="boom"):
            run_locked(tmp_path / "x.issues.json", update)


class TestGetIssueCacheLastChecked:
    """Tests for get_issue_cache_last_checked."""

    def _write(self, content: str) -> None:
        path = cache_file_path(_REPO, "issues")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def test_returns_aware_datetime(self) -> None:
        self._write(
            json.dumps({"last_checked": "2026-01-02T03:04:05+00:00", "issues": {}})
        )
        result = get_issue_cache_last_checked(_REPO)
        assert result == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
        assert result is not None and result.tzinfo is not None

    def test_z_suffix_parsed(self) -> None:
        self._write(json.dumps({"last_checked": "2026-01-02T03:04:05Z", "issues": {}}))
        assert get_issue_cache_last_checked(_REPO) == datetime(
            2026, 1, 2, 3, 4, 5, tzinfo=UTC
        )

    def test_missing_file(self) -> None:
        assert get_issue_cache_last_checked(_REPO) is None

    def test_missing_key(self) -> None:
        self._write(json.dumps({"issues": {}}))
        assert get_issue_cache_last_checked(_REPO) is None

    @pytest.mark.parametrize(
        "content",
        [
            "garbage",
            json.dumps({"last_checked": "not-a-date", "issues": {}}),
            json.dumps({"last_checked": 12345, "issues": {}}),
        ],
    )
    def test_garbage(self, content: str) -> None:
        self._write(content)
        assert get_issue_cache_last_checked(_REPO) is None


def test_underscore_exports_still_importable() -> None:
    assert reexported is _save_cache_file
