"""Tests for the cache's sub-issue re-parenting and pending re-lists."""

import copy
from pathlib import Path
from unittest.mock import Mock

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations import GitHubRateLimitError
from mcp_workspace.github_operations.issues import CacheData
from mcp_workspace.github_operations.issues.cache_links import (
    keep_cached_parents,
    update_cache_links,
)

from ._sub_issue_cache_helpers import (
    _LATER,
    _NOW_STR,
    _RECENT,
    _REPO,
    _STALE_STAMP,
    _issue,
    _listed_parent,
    _listed_parents,
    _parent,
    _reads,
    _ref,
    _ref_data,
    _run,
    _seed,
    _sub_listed,
    _sub_refs_by_number,
)

_PENDING = "sub_issues_relist_pending"


class TestReparentingOnSkippedLinkStep:
    """Saves that skip the link step keep the cached parent in the file."""

    def _seed(self, last_checked: str) -> CacheData:
        return _seed(
            {
                "1": _listed_parent(1, [_ref_data(2)]),
                "3": _issue(3, sub_total=0, sub_completed=0),
                "2": _issue(2, parent=_parent(1)),
            },
            last_checked=last_checked,
            cached_at={"2": _STALE_STAMP},
        )

    def test_duplicate_protected_then_incremental(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        cache_file = tmp_path / "cache.json"
        _reads(manager, _issue(2, parent=_parent(3)))

        result, saved = _run(
            cache_file,
            manager,
            self._seed("2025-12-31T11:59:40+00:00"),
            additional_issues=[2],
        )

        manager._list_issues_no_error_handling.assert_not_called()
        manager.list_sub_issue_refs.assert_not_called()
        assert saved["issues"]["2"]["parent"] == _parent(1)
        assert saved["cached_at"]["2"] == _NOW_STR
        returned = {issue["number"]: issue for issue in result}
        assert returned[2].get("parent") == _parent(3)

        manager._list_issues_no_error_handling.return_value = [
            _issue(2, parent=_parent(3), updated_at=_RECENT)
        ]
        _sub_refs_by_number(manager, {1: [], 3: [_ref(2)]})
        _, saved = _run(cache_file, manager, None, now=_LATER)

        assert _listed_parents(manager) == [1, 3]
        assert saved["issues"]["1"]["sub_issues"] == []
        assert saved["issues"]["3"]["sub_issues"] == [_ref_data(2)]
        assert saved["issues"]["2"]["parent"] == _parent(3)

    def test_stale_fallback_keeps_cached_parent(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.side_effect = GithubException(
            500, {"message": "server error"}, None
        )
        _reads(manager, _issue(2, parent=_parent(3)))

        result, saved = _run(
            tmp_path / "cache.json",
            manager,
            self._seed("2025-12-31T11:58:00+00:00"),
            additional_issues=[2],
        )

        manager.list_sub_issue_refs.assert_not_called()
        assert saved["issues"]["2"]["parent"] == _parent(1)
        assert saved["cached_at"]["2"] == _NOW_STR
        returned = {issue["number"]: issue for issue in result}
        assert returned[2].get("parent") == _parent(3)


class TestKeepCachedParents:
    """Unit tests of keep_cached_parents."""

    def test_cached_key_gets_old_parent(self) -> None:
        entries = {"2": _issue(2, parent=_parent(3)), "4": _issue(4, parent=_parent(3))}
        before = copy.deepcopy(entries)

        result = keep_cached_parents(entries, {"2": _parent(1), "4": None})

        assert result["2"].get("parent") == _parent(1)
        assert result["4"].get("parent") is None
        assert entries == before

    def test_uncached_key_keeps_fetched_parent(self) -> None:
        entry = _issue(5, parent=_parent(3))

        result = keep_cached_parents({"5": entry}, {"2": _parent(1)})

        assert result["5"] is entry
        assert result["5"].get("parent") == _parent(3)


class TestPendingRelist:
    """A failed or skipped triggered re-list is retried at the next poll."""

    @pytest.mark.parametrize("failure", ["error", "rate_limit"])
    def test_retried_next_poll(
        self, failure: str, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        cache_file = tmp_path / "cache.json"
        old = [_ref_data(2), _ref_data(3)]
        manager._list_issues_no_error_handling.return_value = [
            _issue(2, state="closed", parent=_parent(1), updated_at=_RECENT)
        ]
        if failure == "rate_limit":
            manager.list_dependencies.side_effect = GitHubRateLimitError("limit")
        else:
            manager.list_dependencies.return_value = []
        manager.list_sub_issue_refs.side_effect = GithubException(
            500, {"message": "server error"}, None
        )

        _, saved = _run(
            cache_file,
            manager,
            _seed(
                {
                    # blocked_by_open 0: listed (no stored counts), never re-read
                    "5": _issue(5, blocked_open=0, blocked_total=1),
                    "1": _issue(
                        1, sub_total=2, sub_completed=0, **_sub_listed(2, 0, old)
                    ),
                    "2": _issue(2, parent=_parent(1)),
                }
            ),
        )

        if failure == "rate_limit":
            manager.list_sub_issue_refs.assert_not_called()
        else:
            manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)
        entry = saved["issues"]["1"]
        assert entry["sub_issues"] == old
        assert entry["sub_issues_listed"] == {"total": 2, "completed": 0}
        assert entry[_PENDING] is True

        manager._list_issues_no_error_handling.return_value = []
        manager.list_dependencies.side_effect = None
        manager.list_dependencies.return_value = []
        manager.list_sub_issue_refs.side_effect = None
        manager.list_sub_issue_refs.return_value = [_ref(2, "closed"), _ref(3)]
        _, saved = _run(cache_file, manager, None, now=_LATER)

        assert manager.list_sub_issue_refs.call_args.args == ("owner/repo", 1)
        entry = saved["issues"]["1"]
        assert entry["sub_issues"] == [_ref_data(2, "closed"), _ref_data(3)]
        assert _PENDING not in entry


class TestUpdateCacheLinksDirect:
    """update_cache_links called directly."""

    @pytest.mark.parametrize("failing", ["blocked_by", "sub_issues"])
    def test_kinds_independent(self, failing: str) -> None:
        manager = Mock()
        error = GithubException(500, {"message": "server error"}, None)
        if failing == "blocked_by":
            manager.list_dependencies.side_effect = error
            manager.list_sub_issue_refs.return_value = [_ref(7)]
        else:
            manager.list_dependencies.return_value = [_ref(8)]
            manager.list_sub_issue_refs.side_effect = error
        entry = _issue(
            1,
            blocked_open=1,
            blocked_total=2,
            blocked_by_listed={"open": 1, "total": 1},
            sub_total=2,
            sub_completed=1,
            **_sub_listed(1, 0, []),
        )
        cache_data = _seed({"1": entry})

        update_cache_links(manager, _REPO, cache_data, set(), {}, force=False)

        result = cache_data["issues"]["1"]
        if failing == "blocked_by":
            assert result.get("blocked_by_listed") == {"open": 1, "total": 1}
            assert result.get("sub_issues_listed") == {"total": 2, "completed": 1}
        else:
            assert result.get("blocked_by_listed") == {"open": 1, "total": 2}
            assert result.get("sub_issues_listed") == {"total": 1, "completed": 0}
            assert _PENDING not in result

    def test_no_mutation(self) -> None:
        manager = Mock()
        manager.list_dependencies.return_value = [_ref(8)]
        manager.list_sub_issue_refs.return_value = [_ref(2)]
        cache_data = _seed(
            {
                "1": _listed_parent(1),
                "2": _issue(2, parent=_parent(1)),
                "4": _issue(4, blocked_open=1, blocked_total=1),
                "5": _issue(
                    5,
                    blocked_by=[_ref_data(8)],
                    blocked_by_listed={"open": 1, "total": 1},
                ),
            }
        )
        snapshot = dict(cache_data["issues"])
        before = copy.deepcopy(snapshot)

        calls = update_cache_links(
            manager, _REPO, cache_data, {"2"}, snapshot, force=False
        )

        assert calls == 2
        assert snapshot == before
        for key in ("1", "4", "5"):
            assert cache_data["issues"][key] is not snapshot[key]
        assert cache_data["issues"]["2"] is snapshot["2"]
        assert "blocked_by" not in cache_data["issues"]["5"]
        assert cache_data["issues"]["1"].get("sub_issues") == [_ref_data(2)]

    def test_rate_limit_marks_unreached_triggered_parents(self) -> None:
        manager = Mock()
        manager.list_dependencies.side_effect = GitHubRateLimitError("limit")
        cache_data = _seed(
            {
                "4": _issue(4, blocked_open=1, blocked_total=1),
                "1": _listed_parent(1),
                "6": _issue(6, state="closed", sub_total=1, sub_completed=0),
                "2": _issue(2, parent=_parent(1)),
                "3": _issue(3, parent=_parent(6)),
            }
        )

        previous = dict(cache_data["issues"])

        update_cache_links(
            manager, _REPO, cache_data, {"2", "3"}, previous, force=False
        )

        manager.list_sub_issue_refs.assert_not_called()
        assert cache_data["issues"]["1"].get(_PENDING) is True
        assert _PENDING not in cache_data["issues"]["6"]
