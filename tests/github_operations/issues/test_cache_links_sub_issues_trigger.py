"""Tests for when a read child triggers a re-list of its parent's sub-issues."""

from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.issues import IssueData
from mcp_workspace.github_operations.issues._cache_io import _save_cache_file
from mcp_workspace.github_operations.issues.cache_links import (
    update_cache_links,
    update_cached_issue,
)

from ._sub_issue_cache_helpers import (
    _LATER,
    _RECENT,
    _REPO,
    _issue,
    _listed_parent,
    _listed_parents,
    _parent,
    _ref,
    _ref_data,
    _run,
    _seed,
    _sub_listed,
)

_PENDING = "sub_issues_relist_pending"


def _child(**fields: Any) -> IssueData:
    """Issue 2, a sub-issue of issue 1 unless ``parent`` says otherwise."""
    return _issue(2, **{"parent": _parent(1), **fields})


def _parent_listing(*refs: dict[str, Any]) -> IssueData:
    return _listed_parent(1, list(refs))


@pytest.mark.parametrize(
    ("child", "old", "parents", "force", "expected"),
    [
        pytest.param(
            _child(),
            _child(),
            [_parent_listing(_ref_data(2))],
            False,
            [],
            id="unchanged",
        ),
        pytest.param(
            _child(updated_at=_RECENT),
            _child(),
            [_parent_listing(_ref_data(2))],
            False,
            [1],
            id="updated-at-differs",
        ),
        pytest.param(
            _child(),
            _child(),
            [_parent_listing(_ref_data(2, "closed"))],
            False,
            [1],
            id="listed-state-differs",
        ),
        pytest.param(
            _child(),
            None,
            [_parent_listing()],
            False,
            [1],
            id="new-child-not-listed",
        ),
        pytest.param(
            _child(),
            None,
            [_parent_listing(_ref_data(2))],
            False,
            [],
            id="new-child-listed",
        ),
        pytest.param(
            _child(),
            _child(),
            [
                _issue(
                    1,
                    sub_total=1,
                    sub_completed=0,
                    sub_issues=None,
                    sub_issues_listed={"total": 1, "completed": 0},
                )
            ],
            False,
            [1],
            id="list-is-none",
        ),
        pytest.param(
            _child(),
            _child(),
            [_parent_listing(_ref_data(2, repo="other/lib"))],
            False,
            [1],
            id="same-number-other-repo",
        ),
        pytest.param(
            _child(),
            _child(),
            [_parent_listing(_ref_data(2, repo="Owner/Repo"))],
            False,
            [],
            id="listed-repo-case",
        ),
        pytest.param(
            _child(parent=_parent(1, repo="Owner/Repo")),
            _child(),
            [_parent_listing(_ref_data(2))],
            False,
            [],
            id="parent-repo-case",
        ),
        pytest.param(
            _child(parent=_parent(3)),
            _child(),
            [_parent_listing(_ref_data(2)), _listed_parent(3, [_ref_data(2)])],
            False,
            [1, 3],
            id="moved",
        ),
        pytest.param(
            _child(parent=None),
            _child(),
            [_parent_listing(_ref_data(2))],
            False,
            [1],
            id="unlinked",
        ),
        pytest.param(
            _child(),
            _child(),
            [
                _issue(
                    1,
                    sub_total=0,
                    sub_completed=0,
                    **_sub_listed(0, 0, [_ref_data(2)]),
                )
            ],
            True,
            [1],
            id="force",
        ),
    ],
)
def test_trigger(
    child: IssueData,
    old: IssueData | None,
    parents: list[IssueData],
    force: bool,
    expected: list[int],
) -> None:
    manager = Mock()
    manager.list_sub_issue_refs.return_value = []
    entries = {str(parent["number"]): parent for parent in parents}
    previous = dict(entries)
    if old is not None:
        previous["2"] = old
    cache_data = _seed({**entries, "2": child})

    update_cache_links(manager, _REPO, cache_data, {"2"}, previous, force=force)

    assert _listed_parents(manager) == expected


class TestPolls:
    """The trigger across polls that keep returning the same child."""

    def _poll_twice(self, manager: Mock, cache_file: Path, child: IssueData) -> None:
        manager._list_issues_no_error_handling.return_value = [child]
        _run(
            cache_file,
            manager,
            _seed({"1": _parent_listing(_ref_data(2)), "2": _child()}),
        )
        _run(cache_file, manager, None, now=_LATER)

    def test_label_change_lists_once(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager.list_sub_issue_refs.return_value = [_ref(2)]

        self._poll_twice(manager, tmp_path / "cache.json", _child(updated_at=_RECENT))

        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)

    def test_unchanged_child_not_listed(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager

        self._poll_twice(manager, tmp_path / "cache.json", _child())

        manager.list_sub_issue_refs.assert_not_called()

    def test_state_written_by_a_view_lists_parent(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        cache_file = tmp_path / "cache.json"
        seed = _seed({"1": _parent_listing(_ref_data(2)), "2": _child()})
        closed = _child(state="closed", updated_at=_RECENT)
        manager._list_issues_no_error_handling.return_value = [closed]
        manager.list_sub_issue_refs.return_value = [_ref(2, "closed")]
        _save_cache_file(cache_file, seed)
        with patch(
            "mcp_workspace.github_operations.issues.cache_links._get_cache_file_path",
            return_value=cache_file,
        ):
            assert update_cached_issue(_REPO, closed, seed["issues"])

        _run(cache_file, manager, None)

        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)

    def test_lagging_listing_lists_again(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        manager.list_sub_issue_refs.return_value = [_ref(2)]

        self._poll_twice(
            manager,
            tmp_path / "cache.json",
            _child(state="closed", updated_at=_RECENT),
        )

        assert _listed_parents(manager) == [1, 1]

    def test_failed_full_refresh_listing_retried(
        self, mock_cache_issue_manager: Mock, tmp_path: Path
    ) -> None:
        manager = mock_cache_issue_manager
        cache_file = tmp_path / "cache.json"
        parent = _parent_listing(_ref_data(2))
        manager._list_issues_no_error_handling.return_value = [
            _issue(1, sub_total=1, sub_completed=0),
            _child(),
        ]
        manager.list_sub_issue_refs.side_effect = GithubException(
            500, {"message": "server error"}, None
        )

        _, saved = _run(
            cache_file,
            manager,
            _seed({"1": parent, "2": _child()}),
            force_refresh=True,
        )

        assert saved["issues"]["1"][_PENDING] is True

        manager.reset_mock()
        manager._list_issues_no_error_handling.return_value = []
        manager.list_sub_issue_refs.side_effect = None
        manager.list_sub_issue_refs.return_value = [_ref(2)]
        _run(cache_file, manager, None, now=_LATER)

        manager.list_sub_issue_refs.assert_called_once_with("owner/repo", 1)
