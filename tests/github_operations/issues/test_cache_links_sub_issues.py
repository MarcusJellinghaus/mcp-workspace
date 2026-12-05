"""Tests for the cache's sub-issue lists, child trigger and re-parenting."""

import copy
import json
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
from mcp_workspace.github_operations.issues.cache_links import (
    keep_cached_parents,
    link_action,
    update_cache_links,
)
from mcp_workspace.github_operations.issues.types import (
    DependencyRef,
    IssueParentData,
)
from mcp_workspace.utils.repo_identifier import RepoIdentifier

_REPO = RepoIdentifier.from_full_name("owner/repo")
_NOW = datetime(2025, 12, 31, 12, 0, 0, tzinfo=UTC)
_LATER = datetime(2025, 12, 31, 12, 5, 0, tzinfo=UTC)
_NOW_STR = "2025-12-31T12:00:00+00:00"
_OLD_STAMP = "2025-12-31T11:00:00+00:00"
_STALE_STAMP = "2025-12-29T11:00:00+00:00"
_UPDATED_AT = "2025-12-31T09:00:00Z"
_RECENT = "2025-12-31T11:30:00Z"
_PENDING = "sub_issues_relist_pending"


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
    updated_at: str = _UPDATED_AT,
    sub_total: int | None = None,
    sub_completed: int | None = None,
    parent: IssueParentData | None = None,
    blocked_open: int | None = 0,
    blocked_total: int | None = 0,
    **links: Any,
) -> IssueData:
    """Build an IssueData with sub-issue counts, parent and optional links."""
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
        "blocked_by_open": blocked_open,
        "blocked_by_total": blocked_total,
        "blocking_total": 0,
        "sub_issues_total": sub_total,
        "sub_issues_completed": sub_completed,
        "parent": parent,
        **links,
    }
    return cast(IssueData, issue)


def _sub_listed(
    total: int, completed: int, refs: list[dict[str, Any]]
) -> dict[str, Any]:
    """Link fields of a parent listed at the given sub-issue counts."""
    return {
        "sub_issues": refs,
        "sub_issues_listed": {"total": total, "completed": completed},
    }


def _listed_parent(
    number: int, refs: list[dict[str, Any]] | None = None, **fields: Any
) -> IssueData:
    """A parent with payload counts {1, 0}, listed at those counts."""
    return _issue(
        number, sub_total=1, sub_completed=0, **_sub_listed(1, 0, refs or []), **fields
    )


def _seed(
    issues: dict[str, IssueData],
    *,
    last_checked: str = "2025-12-31T11:58:00+00:00",
    cached_at: dict[str, str] | None = None,
) -> CacheData:
    """Cache seed that stays on the incremental path under ``_NOW``."""
    stamps = dict.fromkeys(issues, _OLD_STAMP)
    stamps.update(cached_at or {})
    return {
        "last_checked": last_checked,
        "last_full_refresh": "2025-12-31T10:00:00+00:00",
        "updates_covered_through": "2025-12-31T11:00:00+00:00",
        "cached_at": stamps,
        "version": CACHE_SCHEMA_VERSION,
        "issues": issues,
    }


def _run(
    cache_file: Path,
    manager: Mock,
    seed: CacheData | None,
    *,
    now: datetime = _NOW,
    force_refresh: bool = False,
    additional_issues: list[int] | None = None,
) -> tuple[list[IssueData], dict[str, Any]]:
    """Save the seed (None: reuse the file), run a poll at ``now``.

    Returns:
        The returned issues and the saved JSON.
    """
    if seed is not None:
        _save_cache_file(cache_file, seed)
    with (
        patch(
            "mcp_workspace.github_operations.issues.cache._get_cache_file_path",
            return_value=cache_file,
        ),
        patch(
            "mcp_workspace.github_operations.issues.cache.now_utc",
            return_value=now,
        ),
    ):
        result = get_all_cached_issues(
            _REPO,
            manager,
            force_refresh=force_refresh,
            additional_issues=additional_issues,
        )
    with cache_file.open("r") as f:
        saved: dict[str, Any] = json.load(f)
    return result, saved


def _reads(manager: Mock, *issues: IssueData) -> None:
    """Make ``get_issue`` return the given issues by number."""
    by_number = {issue["number"]: issue for issue in issues}
    manager.get_issue.side_effect = lambda n: by_number[n]


def _sub_refs_by_number(manager: Mock, refs: dict[int, list[DependencyRef]]) -> None:
    """Make ``list_sub_issue_refs`` return the given refs per parent number."""
    manager.list_sub_issue_refs.side_effect = lambda _repo, n: refs[n]


def _listed_parents(manager: Mock) -> list[int]:
    return sorted(c.args[1] for c in manager.list_sub_issue_refs.call_args_list)


@pytest.fixture(autouse=True)
def _no_blocked_search(monkeypatch: pytest.MonkeyPatch) -> None:
    """The is:blocked search reports nothing unless a test says otherwise."""
    monkeypatch.setattr(
        "mcp_workspace.github_operations.issues.cache_dependencies"
        ".search_blocked_numbers",
        lambda *_a, **_k: [],
    )


class TestSubIssueGate:
    """The sub-issue rows of link_action, including the pending marker."""

    @pytest.mark.parametrize(
        ("entry", "expected"),
        [
            (_listed_parent(1, sub_issues_relist_pending=True), "list"),
            (
                _listed_parent(1, state="closed", sub_issues_relist_pending=True),
                "keep",
            ),
            (_listed_parent(1), "keep"),
        ],
        ids=["pending-counts-equal", "pending-closed", "counts-equal"],
    )
    def test_rules(self, entry: IssueData, expected: str) -> None:
        assert link_action(entry, "sub_issues", force=False) == expected

    def test_pending_does_not_affect_blocked_by(self) -> None:
        entry = _issue(
            1,
            blocked_open=1,
            blocked_total=1,
            blocked_by_listed={"open": 1, "total": 1},
            sub_issues_relist_pending=True,
        )

        assert link_action(entry, "blocked_by", force=False) == "keep"


class TestSubIssueLists:
    """get_all_cached_issues keeps the sub-issue lists current."""

    def test_parent_with_changed_counts_listed(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [
            _issue(1, sub_total=2, sub_completed=1, updated_at=_RECENT)
        ]
        manager.list_sub_issue_refs.return_value = [
            _ref(2, "closed"),
            _ref(9, repo="other/lib"),
        ]

        _, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed({"1": _listed_parent(1)}),
        )

        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)
        entry = saved["issues"]["1"]
        assert entry["sub_issues"] == [
            _ref_data(2, "closed"),
            _ref_data(9, repo="other/lib"),
        ]
        assert entry["sub_issues_listed"] == {"total": 2, "completed": 1}

    def test_unchanged_counts_cost_no_call(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = []
        old = [_ref_data(2)]

        _, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed({"1": _listed_parent(1, old)}),
        )

        manager.list_sub_issue_refs.assert_not_called()
        assert saved["issues"]["1"]["sub_issues"] == old

    def test_closed_child_relists_parent_for_progress(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [
            _issue(2, state="closed", parent=_parent(1), updated_at=_RECENT)
        ]
        manager.list_sub_issue_refs.return_value = [_ref(2, "closed"), _ref(3)]

        _, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed(
                {
                    "1": _issue(
                        1,
                        sub_total=2,
                        sub_completed=0,
                        **_sub_listed(2, 0, [_ref_data(2), _ref_data(3)]),
                    ),
                    "2": _issue(2, parent=_parent(1)),
                }
            ),
        )

        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)
        refs = saved["issues"]["1"]["sub_issues"]
        assert refs == [_ref_data(2, "closed"), _ref_data(3)]
        assert sum(r["state"] == "closed" for r in refs) == 1
        assert saved["cached_at"]["1"] == _OLD_STAMP

    def test_trigger_overrides_zero_payload_and_list_survives(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        cache_file = tmp_path / "cache.json"
        manager._list_issues_no_error_handling.return_value = [
            _issue(2, parent=_parent(1), updated_at=_RECENT)
        ]
        manager.list_sub_issue_refs.return_value = [_ref(2)]

        _, saved = _run(
            cache_file,
            manager,
            _seed({"1": _issue(1, sub_total=0, sub_completed=0), "2": _issue(2)}),
        )

        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)
        assert saved["issues"]["1"]["sub_issues"] == [_ref_data(2)]
        assert saved["issues"]["1"]["sub_issues_listed"] == {
            "total": 0,
            "completed": 0,
        }

        manager._list_issues_no_error_handling.return_value = []
        _, saved = _run(cache_file, manager, None, now=_LATER)

        assert manager.list_sub_issue_refs.call_count == 1
        assert saved["issues"]["1"]["sub_issues_total"] == 0
        assert saved["issues"]["1"]["sub_issues"] == [_ref_data(2)]
        assert saved["issues"]["1"]["sub_issues_listed"] == {
            "total": 0,
            "completed": 0,
        }

    @pytest.mark.parametrize(
        ("stored", "expected"),
        [
            ({"total": 0, "completed": 0}, [_ref_data(2)]),
            ({"total": 1, "completed": 0}, None),
        ],
        ids=["stored-equal-kept", "stored-differ-cleared"],
    )
    def test_full_refresh_with_zero_payload(
        self,
        stored: dict[str, int],
        expected: list[dict[str, Any]] | None,
        mock_cache_issue_manager: Mock,
        tmp_path: Path,
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [
            _issue(1, sub_total=0, sub_completed=0, updated_at=_RECENT)
        ]

        _, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed(
                {
                    "1": _issue(
                        1,
                        sub_total=0,
                        sub_completed=0,
                        sub_issues=[_ref_data(2)],
                        sub_issues_listed=stored,
                    )
                }
            ),
            force_refresh=True,
        )

        manager.list_sub_issue_refs.assert_not_called()
        entry = saved["issues"]["1"]
        assert entry.get("sub_issues") == expected
        assert entry.get("sub_issues_listed") == (stored if expected else None)

    @pytest.mark.parametrize(
        ("new_parent", "expected"),
        [(_parent(3), [1, 3]), (None, [1])],
        ids=["re-parented", "unlinked"],
    )
    def test_changed_parent_relists_old_and_new(
        self,
        new_parent: IssueParentData | None,
        expected: list[int],
        mock_cache_issue_manager: Mock,
        tmp_path: Path,
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [
            _issue(2, parent=new_parent, updated_at=_RECENT)
        ]
        manager.list_sub_issue_refs.return_value = []

        _run(
            tmp_path / "cache.json",
            manager,
            _seed(
                {
                    "1": _listed_parent(1),
                    "3": _listed_parent(3),
                    "2": _issue(2, parent=_parent(1)),
                }
            ),
        )

        assert _listed_parents(manager) == expected

    @pytest.mark.parametrize(
        ("child_parent", "parent_state"),
        [
            (_parent(1, repo="other/lib"), "open"),
            (_parent(9), "open"),
            (_parent(1), "closed"),
        ],
        ids=["other-repo", "not-cached", "closed-parent"],
    )
    def test_skipped_parents(
        self,
        child_parent: IssueParentData,
        parent_state: str,
        mock_cache_issue_manager: Mock,
        tmp_path: Path,
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [
            _issue(2, parent=child_parent, updated_at=_RECENT)
        ]

        _run(
            tmp_path / "cache.json",
            manager,
            _seed(
                {
                    "1": _listed_parent(1, state=parent_state),
                    "2": _issue(2, parent=child_parent),
                }
            ),
        )

        manager.list_sub_issue_refs.assert_not_called()


class TestRereadKeysTrigger:
    """Every way a child is read in a poll triggers its parent."""

    def test_blocked_reread_triggers_parent(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = []
        child = _issue(
            2,
            parent=_parent(1),
            blocked_open=1,
            blocked_total=1,
            blocked_by=[_ref_data(5)],
            blocked_by_listed={"open": 1, "total": 1},
        )
        _reads(manager, child)
        manager.list_sub_issue_refs.return_value = [_ref(2)]

        _run(
            tmp_path / "cache.json",
            manager,
            _seed({"1": _listed_parent(1), "2": child}),
        )

        manager.get_issue.assert_called_once_with(2)
        manager.list_dependencies.assert_not_called()
        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)

    def test_newly_blocked_reread_triggers_parent(
        self,
        mock_cache_issue_manager: Mock,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            "mcp_workspace.github_operations.issues.cache_dependencies"
            ".search_blocked_numbers",
            lambda *_a, **_k: [2],
        )
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = []
        _reads(manager, _issue(2, parent=_parent(1), blocked_open=1, blocked_total=1))
        manager.list_dependencies.return_value = []
        manager.list_sub_issue_refs.return_value = [_ref(2)]

        _run(
            tmp_path / "cache.json",
            manager,
            _seed({"1": _listed_parent(1), "2": _issue(2, parent=_parent(1))}),
        )

        manager.get_issue.assert_called_once_with(2)
        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)

    def test_put_back_session_issue_triggers_parent(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        """Payload 0 with nothing stored: only the trigger lists, even forced."""
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = [
            _issue(1, sub_total=0, sub_completed=0)
        ]
        _reads(manager, _issue(2, state="closed", parent=_parent(1)))
        manager.list_sub_issue_refs.return_value = [_ref(2, "closed")]

        _, saved = _run(
            tmp_path / "cache.json",
            manager,
            _seed(
                {
                    "1": _issue(1, sub_total=0, sub_completed=0),
                    "2": _issue(2, state="closed", parent=_parent(1)),
                }
            ),
            force_refresh=True,
            additional_issues=[2],
        )

        manager.get_issue.assert_called_once_with(2)
        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)
        assert saved["issues"]["1"]["sub_issues"] == [_ref_data(2, "closed")]

    def test_additional_issue_reparented_relists_old_parent(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager._list_issues_no_error_handling.return_value = []
        _reads(manager, _issue(2, parent=_parent(3)))
        manager.list_sub_issue_refs.return_value = []

        _run(
            tmp_path / "cache.json",
            manager,
            _seed(
                {
                    "1": _listed_parent(1),
                    "3": _listed_parent(3),
                    "2": _issue(2, parent=_parent(1)),
                },
                cached_at={"2": _STALE_STAMP},
            ),
            additional_issues=[2],
        )

        manager.get_issue.assert_called_once_with(2)
        assert _listed_parents(manager) == [1, 3]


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
            manager, _REPO, cache_data, {"2"}, {"2": _parent(1)}, force=False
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

        update_cache_links(manager, _REPO, cache_data, {"2", "3"}, {}, force=False)

        manager.list_sub_issue_refs.assert_not_called()
        assert cache_data["issues"]["1"].get(_PENDING) is True
        assert _PENDING not in cache_data["issues"]["6"]
