"""Tests for the cache's link step: blocked-by lists per cached issue."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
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
from mcp_workspace.github_operations.issues.cache_dependencies import BlockedSearch
from mcp_workspace.github_operations.issues.cache_links import (
    LinkAction,
    LinkKind,
    apply_link,
    link_action,
    ref_data,
)
from mcp_workspace.github_operations.issues.types import DependencyRef
from mcp_workspace.utils.repo_identifier import RepoIdentifier
from tests.github_operations.conftest import make_retry_error

_LINKS_LOGGER = "mcp_workspace.github_operations.issues.cache_links"
_IO_LOGGER = "mcp_workspace.github_operations.issues._cache_io"
_NOW = datetime(2025, 12, 31, 12, 0, 0, tzinfo=UTC)
_NOW_STR = "2025-12-31T12:00:00+00:00"
_OLD_STAMP = "2025-12-31T11:00:00+00:00"
_UPDATED_AT = "2025-12-31T09:00:00Z"
_RECENT = "2025-12-31T11:30:00Z"

_REFS = [
    DependencyRef("owner/repo", 3, "open"),
    DependencyRef("other/lib", 9, "closed"),
]
_REFS_DATA: list[dict[str, Any]] = [
    {"repo_full_name": "owner/repo", "number": 3, "state": "open"},
    {"repo_full_name": "other/lib", "number": 9, "state": "closed"},
]
_OLD_LIST: list[dict[str, Any]] = [
    {"repo_full_name": "owner/repo", "number": 4, "state": "open"}
]


def _issue(
    number: int,
    open_: int | None = 0,
    total: int | None = 0,
    *,
    state: str = "open",
    updated_at: str = _UPDATED_AT,
    **links: Any,
) -> IssueData:
    """Build an IssueData with blocked-by counts and optional link fields."""
    issue: dict[str, Any] = {
        "number": number,
        "state": state,
        "labels": [],
        "updated_at": updated_at,
        "url": f"https://github.com/owner/repo/issues/{number}",
        "title": f"Issue {number}",
        "body": "",
        "assignees": [],
        "user": "testuser",
        "created_at": "2025-12-31T08:00:00Z",
        "locked": False,
        "author_association": "OWNER",
        "blocked_by_open": open_,
        "blocked_by_total": total,
        "blocking_total": 0,
        **links,
    }
    return cast(IssueData, issue)


def _listed(open_: int, total: int, refs: list[dict[str, Any]]) -> dict[str, Any]:
    """Link fields of an issue listed at the given counts."""
    return {"blocked_by": refs, "blocked_by_listed": {"open": open_, "total": total}}


def _seed(issues: dict[str, IssueData]) -> CacheData:
    """Cache seed that stays on the incremental path under ``_NOW``."""
    return {
        "last_checked": "2025-12-31T11:58:00+00:00",
        "last_full_refresh": "2025-12-31T10:00:00+00:00",
        "updates_covered_through": "2025-12-31T11:00:00+00:00",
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
        )
    with cache_file.open("r") as f:
        saved: dict[str, Any] = json.load(f)
    return result, saved


def _reads(manager: Mock, *issues: IssueData) -> None:
    """Make both issue reads return the given issues by number."""
    by_number = {issue["number"]: issue for issue in issues}
    manager.find_issue.side_effect = lambda n: by_number[n]
    manager.get_issue.side_effect = lambda n: by_number[n]


_SUB_AFTER_TRIGGER: dict[str, Any] = {
    "sub_issues_total": 0,
    "sub_issues_completed": 0,
    "sub_issues": _OLD_LIST,
    "sub_issues_listed": {"total": 0, "completed": 0},
}


class TestLinkAction:
    """The gate rules of link_action, in order."""

    @pytest.mark.parametrize(
        ("entry", "kind", "force", "triggered", "expected"),
        [
            (_issue(1, 1, 1, state="closed"), "blocked_by", False, False, "keep"),
            (_issue(1, 1, 1, state="closed"), "blocked_by", True, True, "keep"),
            (_issue(1, None, None), "blocked_by", False, True, "list"),
            (
                _issue(1, None, None, **_listed(1, 1, _OLD_LIST)),
                "blocked_by",
                True,
                False,
                "keep",
            ),  # fmt: skip
            (
                _issue(1, 0, 0, **_listed(1, 1, _OLD_LIST)),
                "blocked_by",
                False,
                False,
                "clear",
            ),  # fmt: skip
            (
                _issue(1, 0, 0, blocked_by_listed={"open": 1, "total": 1}),
                "blocked_by",
                False,
                False,
                "clear",
            ),  # fmt: skip
            (_issue(1, 0, 0), "blocked_by", False, False, "keep"),
            (_issue(1, 0, 0), "blocked_by", True, False, "keep"),
            (
                _issue(1, 0, 0, **_listed(1, 1, _OLD_LIST)),
                "blocked_by",
                True,
                False,
                "clear",
            ),  # fmt: skip
            (
                _issue(1, 1, 1, **_listed(1, 1, _OLD_LIST)),
                "blocked_by",
                False,
                False,
                "keep",
            ),  # fmt: skip
            (
                _issue(1, 1, 2, **_listed(1, 1, _OLD_LIST)),
                "blocked_by",
                False,
                False,
                "list",
            ),  # fmt: skip
            (_issue(1, 1, 1), "blocked_by", False, False, "list"),
            (
                _issue(1, 1, 1, **_listed(1, 1, _OLD_LIST)),
                "blocked_by",
                True,
                False,
                "list",
            ),  # fmt: skip
            (_issue(1, **_SUB_AFTER_TRIGGER), "sub_issues", False, False, "keep"),
            (_issue(1, **_SUB_AFTER_TRIGGER), "sub_issues", False, True, "list"),
            (
                _issue(1, sub_issues_total=2, sub_issues_completed=1),
                "sub_issues",
                False,
                False,
                "list",
            ),  # fmt: skip
        ],
        ids=[
            "closed",
            "closed-forced-triggered",
            "triggered-overrides-none",
            "none-total-forced",
            "zero-with-list",
            "zero-with-stored-counts-only",
            "zero-without-fields",
            "zero-without-fields-forced",
            "zero-forced-with-list",
            "counts-equal",
            "counts-differ",
            "never-listed",
            "counts-equal-forced",
            "triggered-relist-survives-zero-payload",
            "sub-issues-triggered",
            "sub-issues-never-listed",
        ],
    )
    def test_rules(
        self,
        entry: IssueData,
        kind: LinkKind,
        force: bool,
        triggered: bool,
        expected: LinkAction,
    ) -> None:
        assert link_action(entry, kind, force=force, triggered=triggered) == expected


class TestApplyLink:
    """Direct tests of apply_link."""

    def test_list_returns_new_dict(self) -> None:
        manager = Mock()
        manager.list_dependencies.return_value = _REFS
        entry = _issue(5, 2, 2, **_listed(1, 1, _OLD_LIST))

        result = apply_link(manager, "owner/repo", entry, "blocked_by", "list")

        manager.list_dependencies.assert_called_once_with("owner/repo", 5, "blocked_by")
        assert result is not entry
        assert result.get("blocked_by") == _REFS_DATA
        assert result.get("blocked_by_listed") == {"open": 2, "total": 2}
        assert entry.get("blocked_by") == _OLD_LIST

    def test_clear_drops_fields_without_call(self) -> None:
        manager = Mock()
        entry = _issue(5, 0, 0, **_listed(1, 1, _OLD_LIST))

        result = apply_link(manager, "owner/repo", entry, "blocked_by", "clear")

        manager.list_dependencies.assert_not_called()
        assert "blocked_by" not in result
        assert "blocked_by_listed" not in result
        assert "blocked_by" in entry

    def test_failure_returns_entry_itself(self) -> None:
        manager = Mock()
        manager.list_dependencies.side_effect = GithubException(500, "boom", None)
        entry = _issue(5, 2, 2, **_listed(1, 1, _OLD_LIST))

        assert apply_link(manager, "owner/repo", entry, "blocked_by", "list") is entry

    def test_raw_rate_limit_converted(self) -> None:
        manager = Mock()
        original = make_retry_error(429)
        manager.list_dependencies.side_effect = original

        with pytest.raises(GitHubRateLimitError) as info:
            apply_link(manager, "owner/repo", _issue(5, 1, 1), "blocked_by", "list")

        assert info.value.__cause__ is original

    def test_unsupported_kind_raises(self) -> None:
        with pytest.raises(ValueError):
            apply_link(
                Mock(), "owner/repo", _issue(5), cast(LinkKind, "blocking"), "list"
            )

    def test_ref_data(self) -> None:
        assert ref_data(_REFS[1]) == _REFS_DATA[1]


class TestLinksThroughCache:
    """get_all_cached_issues keeps the blocked-by lists current."""

    def test_incremental_issue_with_changed_counts_listed(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [
            _issue(5, 2, 2, updated_at=_RECENT)
        ]
        manager.list_dependencies.return_value = _REFS

        result, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed({"5": _issue(5, 1, 1, **_listed(1, 1, _OLD_LIST))}),
        )

        manager.list_dependencies.assert_called_once_with("owner/repo", 5, "blocked_by")
        assert saved["issues"]["5"]["blocked_by"] == _REFS_DATA
        assert saved["issues"]["5"]["blocked_by_listed"] == {"open": 2, "total": 2}
        assert saved["cached_at"]["5"] == _NOW_STR
        assert result[0].get("blocked_by") == _REFS_DATA

    def test_listing_never_changes_cached_at(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        """An entry listed without being re-read keeps its old stamp."""
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = []
        manager.list_dependencies.return_value = _REFS

        _, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed({"6": _issue(6, 0, 2, **_listed(0, 1, _OLD_LIST))}),
        )

        manager.list_dependencies.assert_called_once_with("owner/repo", 6, "blocked_by")
        assert saved["issues"]["6"]["blocked_by"] == _REFS_DATA
        assert saved["cached_at"]["6"] == _OLD_STAMP

    def test_newly_blocked_issue_listed(
        self,
        mock_cache_issue_manager: Mock,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            "mcp_workspace.github_operations.issues.cache_dependencies"
            ".search_blocked_numbers",
            lambda *_a, **_k: BlockedSearch([7], True),
        )
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = []
        _reads(manager, _issue(7, 1, 1))
        manager.list_dependencies.return_value = _REFS

        _, saved = _run(tmp_path / "cache.json", manager, _seed({"7": _issue(7, 0, 0)}))

        manager.list_dependencies.assert_called_once_with("owner/repo", 7, "blocked_by")
        assert saved["issues"]["7"]["blocked_by"] == _REFS_DATA
        assert saved["issues"]["7"]["blocked_by_listed"] == {"open": 1, "total": 1}

    def test_blocked_issue_with_new_counts_relisted(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = []
        _reads(manager, _issue(7, 2, 2))
        manager.list_dependencies.return_value = _REFS

        _, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed({"7": _issue(7, 1, 1, **_listed(1, 1, _OLD_LIST))}),
        )

        manager.list_dependencies.assert_called_once_with("owner/repo", 7, "blocked_by")
        assert saved["issues"]["7"]["blocked_by"] == _REFS_DATA
        assert saved["issues"]["7"]["blocked_by_listed"] == {"open": 2, "total": 2}

    def test_unchanged_counts_cost_no_call(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        """#7 is re-read with equal counts; #8 is not re-read at all."""
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = []
        _reads(manager, _issue(7, 1, 1))
        closed_ref = [{"repo_full_name": "owner/repo", "number": 4, "state": "closed"}]

        _, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed(
                {
                    "7": _issue(7, 1, 1, **_listed(1, 1, _OLD_LIST)),
                    "8": _issue(8, 0, 1, **_listed(0, 1, closed_ref)),
                }
            ),
        )

        manager.get_issue.assert_called_once_with(7)
        manager.list_dependencies.assert_not_called()
        assert saved["issues"]["7"]["blocked_by"] == _OLD_LIST
        assert saved["issues"]["8"]["blocked_by"] == closed_ref

    def test_count_zero_clears_without_call(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = []
        _reads(manager, _issue(7, 0, 0))

        _, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed({"7": _issue(7, 1, 1, **_listed(1, 1, _OLD_LIST))}),
        )

        manager.list_dependencies.assert_not_called()
        assert "blocked_by" not in saved["issues"]["7"]
        assert "blocked_by_listed" not in saved["issues"]["7"]

    def test_unknown_total_keeps_list_without_call(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = []
        _reads(manager, _issue(7, None, None))

        _, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed({"7": _issue(7, 1, 1, **_listed(1, 1, _OLD_LIST))}),
        )

        manager.list_dependencies.assert_not_called()
        assert saved["issues"]["7"]["blocked_by"] == _OLD_LIST
        assert saved["issues"]["7"]["blocked_by_listed"] == {"open": 1, "total": 1}

    def test_closed_issue_not_listed(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [
            _issue(7, 1, 1, state="closed", updated_at=_RECENT)
        ]

        _run(tmp_path / "cache.json", manager, _seed({"7": _issue(7, 0, 0)}))

        manager.list_dependencies.assert_not_called()

    def test_full_refresh_relists_equal_counts(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [_issue(7, 1, 1)]
        manager.list_dependencies.return_value = _REFS

        _, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed({"7": _issue(7, 1, 1, **_listed(1, 1, _OLD_LIST))}),
            force_refresh=True,
        )

        manager.list_dependencies.assert_called_once_with("owner/repo", 7, "blocked_by")
        assert saved["issues"]["7"]["blocked_by"] == _REFS_DATA

    def test_listing_failure_keeps_old_list_and_retries(
        self,
        mock_cache_issue_manager: Mock,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [
            _issue(7, 2, 2, updated_at=_RECENT)
        ]
        manager.list_dependencies.side_effect = GithubException(
            500, {"message": "server error"}, None
        )
        cache_file = tmp_path / "cache.json"

        with caplog.at_level(logging.WARNING, logger=_LINKS_LOGGER):
            _, saved = _run(
                cache_file,
                manager,
                _seed({"7": _issue(7, 1, 1, **_listed(1, 1, _OLD_LIST))}),
            )

        assert any("#7" in r.getMessage() for r in caplog.records)
        entry = saved["issues"]["7"]
        assert entry["blocked_by_open"] == 2
        assert entry["blocked_by"] == _OLD_LIST
        assert entry["blocked_by_listed"] == {"open": 1, "total": 1}
        assert saved["last_checked"] == _NOW_STR

        manager._list_issues_no_error_handling.return_value = []
        _reads(manager, _issue(7, 2, 2))
        _run(cache_file, manager, _seed(saved["issues"]))

        assert manager.list_dependencies.call_count == 2

    @pytest.mark.parametrize("force_refresh", [False, True], ids=["incr", "full"])
    @pytest.mark.parametrize(
        "error",
        [GitHubRateLimitError("rate limit"), make_retry_error(429)],
        ids=["converted", "raw"],
    )
    def test_rate_limit_stops_step_and_saves(
        self,
        error: Exception,
        force_refresh: bool,
        mock_cache_issue_manager: Mock,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [
            _issue(1, 2, 2, updated_at=_RECENT),
            _issue(2, 2, 2, updated_at=_RECENT),
        ]

        def lister(_repo: str, number: int, _kind: str) -> list[DependencyRef]:
            if number == 2:
                raise error
            return _REFS

        manager.list_dependencies.side_effect = lister

        with caplog.at_level(logging.WARNING, logger=_LINKS_LOGGER):
            result, saved = _run(
                tmp_path / "cache.json",
                manager,
                _seed(
                    {
                        "1": _issue(1, 1, 1, **_listed(1, 1, _OLD_LIST)),
                        "2": _issue(2, 1, 1, **_listed(1, 1, _OLD_LIST)),
                    }
                ),
                force_refresh=force_refresh,
            )

        assert len(result) == 2
        assert saved["issues"]["1"]["blocked_by"] == _REFS_DATA
        assert saved["issues"]["2"]["blocked_by"] == _OLD_LIST
        assert saved["issues"]["2"]["blocked_by_listed"] == {"open": 1, "total": 1}
        assert saved["last_checked"] == _NOW_STR
        assert any("Rate limit" in r.getMessage() for r in caplog.records)

    def test_metrics_logged(
        self,
        mock_cache_issue_manager: Mock,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [
            _issue(5, 2, 2, updated_at=_RECENT)
        ]
        manager.list_dependencies.return_value = _REFS

        with caplog.at_level(logging.DEBUG, logger=_IO_LOGGER):
            _run(
                tmp_path / "cache.json",
                manager,
                _seed({"5": _issue(5, 1, 1, **_listed(1, 1, _OLD_LIST))}),
            )

        assert "Cache links for repo: calls=1" in caplog.messages
