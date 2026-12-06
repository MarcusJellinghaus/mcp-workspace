"""``get_all_cached_issues`` saves through the locked merge.

"Another process writes after the load" is simulated by the mocked
``get_issue``: it sets the cached labels through ``set_issue_labels_in_cache``
before returning the API issue.
"""

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest

from mcp_workspace.constants import DUPLICATE_PROTECTION_SECONDS
from mcp_workspace.github_operations.caching._store import cache_file_path
from mcp_workspace.github_operations.issues import IssueData
from mcp_workspace.github_operations.issues._cache_io import _save_cache_file
from mcp_workspace.github_operations.issues.cache import (
    CACHE_SCHEMA_VERSION,
    get_all_cached_issues,
)
from mcp_workspace.github_operations.issues.cache_labels import (
    set_issue_labels_in_cache,
)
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

        manager.get_issue.assert_called_once_with(_NUMBER)
        entry = _saved_entry(path)
        assert entry["labels"] == ["disk-label"]
        assert entry["title"] == "api title"

    @_PATHS
    def test_no_write_after_load_takes_api_labels(self, last_checked: datetime) -> None:
        path = _seed(last_checked)
        manager = _manager(_api_issue)

        _run(manager)

        manager.get_issue.assert_called_once_with(_NUMBER)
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

        manager.get_issue.assert_called_once_with(_NUMBER)
        assert [(i["title"], i["labels"]) for i in result] == [
            ("api title", ["api-label"])
        ]
        assert path.read_bytes() == before
        warnings = [
            r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
        ]
        assert any("save skipped" in msg for msg in warnings)
