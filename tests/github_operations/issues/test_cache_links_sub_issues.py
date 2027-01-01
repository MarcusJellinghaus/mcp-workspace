"""Tests for the cache's sub-issue lists and child trigger."""

from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from mcp_workspace.github_operations.issues import IssueData
from mcp_workspace.github_operations.issues.cache_dependencies import BlockedSearch
from mcp_workspace.github_operations.issues.cache_links import link_action
from mcp_workspace.github_operations.issues.types import IssueParentData

from ._sub_issue_cache_helpers import (
    _LATER,
    _NOW_STR,
    _OLD_STAMP,
    _RECENT,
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

        manager.find_issue.assert_called_once_with(2)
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
            lambda *_a, **_k: BlockedSearch([2], True),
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

        manager.find_issue.assert_called_once_with(2)
        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)

    def test_two_refreshes_in_a_row(
        self,
        mock_cache_issue_manager: Mock,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Expired blocked children are read once; young and listed, not again."""
        search = Mock(return_value=BlockedSearch([2, 3], True))
        monkeypatch.setattr(
            "mcp_workspace.github_operations.issues.cache_dependencies"
            ".search_blocked_numbers",
            search,
        )
        manager = mock_cache_issue_manager
        cache_file = tmp_path / "cache.json"
        manager._list_issues_no_error_handling.return_value = []
        children = [
            _issue(
                n,
                parent=_parent(1),
                blocked_open=1,
                blocked_total=1,
                blocked_by=[_ref_data(5)],
                blocked_by_listed={"open": 1, "total": 1},
            )
            for n in (2, 3)
        ]
        _reads(manager, *children)
        manager.list_sub_issue_refs.return_value = [_ref(2), _ref(3)]
        parent = _issue(
            1,
            sub_total=2,
            sub_completed=0,
            **_sub_listed(2, 0, [_ref_data(2), _ref_data(3)]),
        )

        _, saved = _run(
            cache_file,
            manager,
            _seed({"1": parent, "2": children[0], "3": children[1]}),
        )

        assert sorted(c.args[0] for c in manager.find_issue.call_args_list) == [2, 3]
        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)
        assert saved["cached_at"]["2"] == _NOW_STR
        assert saved["cached_at"]["3"] == _NOW_STR

        manager.reset_mock()
        search.reset_mock()
        _run(cache_file, manager, None, now=_LATER)

        search.assert_called_once()
        manager.find_issue.assert_not_called()
        manager.list_sub_issue_refs.assert_not_called()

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

        manager.find_issue.assert_called_once_with(2)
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

        manager.find_issue.assert_called_once_with(2)
        assert _listed_parents(manager) == [1, 3]
