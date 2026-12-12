"""Tests for github_subissue_list(order="work")."""

from collections.abc import Callable
from unittest.mock import MagicMock, patch

import pytest

from mcp_workspace.github_operations.issues.types import DependencyRef
from tests.conftest import ToolMap

from ._github_read_tools_helpers import make_child, make_sub_manager, rate_limit_error

_MANAGER = "mcp_workspace.github_operations.issues.IssueManager"


def _blockers(
    refs: dict[int, list[DependencyRef]],
) -> Callable[[str, int, str], list[DependencyRef]]:
    """Answer each child's blocked_by lookup from ``refs``."""

    def lookup(_repo: str, number: int, _kind: str) -> list[DependencyRef]:
        return refs[number]

    return lookup


def _chain_children() -> list[MagicMock]:
    """#1 → #2 → #3 in epic order #3, #2, #1, plus an unrelated #4."""
    return [
        make_child(3, blocked_by=1),
        make_child(2, blocked_by=1),
        make_child(1),
        make_child(4),
    ]


_CHAIN_REFS = {
    3: [DependencyRef("owner/repo", 2, "open")],
    2: [DependencyRef("owner/repo", 1, "open")],
}


@patch(_MANAGER)
def test_work_order_ranks_rows_and_marks_chain(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Unblocked rows come first, by issues waiting behind; the chain is critical."""
    mock_mgr = make_sub_manager(mock_manager_cls, _chain_children())
    mock_mgr.list_dependencies.side_effect = _blockers(_CHAIN_REFS)

    result = tools["github_subissue_list"](parent_number=9, order="work")

    assert result == (
        "#1  open  [blocks 2] [path 3] [critical]  Title\n"
        "#4  open  Title\n"
        "#2  open  [blocked by #1] [blocks 1] [path 2] [critical]  Title\n"
        "#3  open  [blocked by #2] [critical]  Title\n"
        "critical path: #1 → #2 → #3"
    )


@patch(_MANAGER)
def test_work_order_closed_child_after_open_rows(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A closed child follows the open rows, without markers."""
    make_sub_manager(mock_manager_cls, [make_child(5, "closed"), make_child(6)])

    result = tools["github_subissue_list"](parent_number=9, order="work")

    assert result == "#6  open  Title\n#5  closed  Title"


@patch(_MANAGER)
def test_work_order_external_blocker(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """An open blocker outside the epic sorts the child as blocked."""
    mock_mgr = make_sub_manager(
        mock_manager_cls, [make_child(1, blocked_by=1), make_child(2)]
    )
    mock_mgr.list_dependencies.side_effect = _blockers(
        {1: [DependencyRef("other/proj", 9, "open")]}
    )

    result = tools["github_subissue_list"](parent_number=9, order="work")

    assert result == "#2  open  Title\n#1  open  [blocked by other/proj#9]  Title"


@patch(_MANAGER)
def test_work_order_blocker_repo_case_matches_child(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A blocker ref in different case still links to the child inside the set."""
    mock_mgr = make_sub_manager(
        mock_manager_cls, [make_child(1), make_child(2, blocked_by=1)]
    )
    mock_mgr.list_dependencies.side_effect = _blockers(
        {2: [DependencyRef("Owner/Repo", 1, "open")]}
    )

    result = tools["github_subissue_list"](parent_number=9, order="work")

    assert result.splitlines()[0] == "#1  open  [blocks 1] [path 2] [critical]  Title"
    assert result.endswith("critical path: #1 → #2")


@patch(_MANAGER)
def test_work_order_cross_repo_child_on_critical_chain(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A child from another repo keeps its own key and renders as owner/repo#N.

    other-owner/other-repo#1 shares its number with owner/repo#1; keyed by
    repository_url, both stay separate nodes of the chain #1 → other#1 → #2.
    """
    other_url = "https://api.github.com/repos/other-owner/other-repo"
    mock_mgr = make_sub_manager(
        mock_manager_cls,
        [
            make_child(2, blocked_by=1),
            make_child(1, title="Other", blocked_by=1, repo_url=other_url),
            make_child(1),
        ],
    )
    refs = {
        ("owner/repo", 2): [DependencyRef("other-owner/other-repo", 1, "open")],
        ("other-owner/other-repo", 1): [DependencyRef("owner/repo", 1, "open")],
    }
    mock_mgr.list_dependencies.side_effect = lambda repo, number, _kind: refs[
        (repo, number)
    ]

    result = tools["github_subissue_list"](parent_number=9, order="work")

    assert result == (
        "#1  open  [blocks 2] [path 3] [critical]  Title\n"
        "#1  open  [blocked by #1] [blocks 1] [path 2] [critical]  Other\n"
        "#2  open  [blocked by other-owner/other-repo#1] [critical]  Title\n"
        "critical path: #1 → other-owner/other-repo#1 → #2"
    )


@patch(_MANAGER)
def test_work_order_max_results_cuts_rows_only(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """max_results limits rows; the critical path still prints; 100 are fetched."""
    mock_mgr = make_sub_manager(mock_manager_cls, _chain_children())
    mock_mgr.list_dependencies.side_effect = _blockers(_CHAIN_REFS)

    result = tools["github_subissue_list"](parent_number=9, order="work", max_results=1)

    assert result == (
        "#1  open  [blocks 2] [path 3] [critical]  Title\ncritical path: #1 → #2 → #3"
    )
    mock_mgr.list_sub_issues.assert_called_once_with(9, max_results=100)


@patch(_MANAGER)
def test_work_order_max_results_cuts_closed_first(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Closed rows are cut before open ones."""
    make_sub_manager(mock_manager_cls, [make_child(1, "closed"), make_child(2)])

    result = tools["github_subissue_list"](parent_number=9, order="work", max_results=1)

    assert result == "#2  open  Title"


@patch(_MANAGER)
def test_work_order_rate_limit_degrades(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """After a rate limit, blocked children still sort as blocked."""
    mock_mgr = make_sub_manager(
        mock_manager_cls,
        [make_child(1, blocked_by=1), make_child(2, blocked_by=2), make_child(3)],
    )
    mock_mgr.list_dependencies.side_effect = rate_limit_error()

    result = tools["github_subissue_list"](parent_number=9, order="work")

    assert result.splitlines() == [
        "#3  open  Title",
        "#1  open  [blocked by 1 open]  Title",
        "#2  open  [blocked by 2 open]  Title",
        "degraded (rate limit)",
    ]
    mock_mgr.list_dependencies.assert_called_once()


@patch(_MANAGER)
def test_work_order_cycle(mock_manager_cls: MagicMock, tools: ToolMap) -> None:
    """Two children blocking each other are both marked as a cycle."""
    mock_mgr = make_sub_manager(
        mock_manager_cls, [make_child(1, blocked_by=1), make_child(2, blocked_by=1)]
    )
    mock_mgr.list_dependencies.side_effect = _blockers(
        {
            1: [DependencyRef("owner/repo", 2, "open")],
            2: [DependencyRef("owner/repo", 1, "open")],
        }
    )

    result = tools["github_subissue_list"](parent_number=9, order="work")

    assert result == (
        "#1  open  [blocked by #2] [cycle]  Title\n"
        "#2  open  [blocked by #1] [cycle]  Title"
    )


@patch(_MANAGER)
def test_work_order_untrusted_prefix_after_markers(
    mock_manager_cls: MagicMock, monkeypatch: pytest.MonkeyPatch, tools: ToolMap
) -> None:
    """The untrusted prefix sits after all markers, directly before the title."""
    monkeypatch.setattr(
        "mcp_workspace.config.get_trusted_commenters",
        MagicMock(return_value=frozenset()),
    )
    mock_mgr = make_sub_manager(
        mock_manager_cls,
        [make_child(1, login="x", association="NONE"), make_child(2, blocked_by=1)],
    )
    mock_mgr.list_dependencies.side_effect = _blockers(
        {2: [DependencyRef("owner/repo", 1, "open")]}
    )

    result = tools["github_subissue_list"](parent_number=9, order="work")

    assert result == (
        "#1  open  [blocks 1] [path 2] [critical]  [untrusted @x] Title\n"
        "#2  open  [blocked by #1] [critical]  Title\n"
        "critical path: #1 → #2"
    )


@patch(_MANAGER)
def test_epic_order_unchanged(mock_manager_cls: MagicMock, tools: ToolMap) -> None:
    """order="epic" keeps the sub-issue order, markers and the fetch size."""
    mock_mgr = make_sub_manager(mock_manager_cls, _chain_children())
    mock_mgr.list_dependencies.side_effect = _blockers(_CHAIN_REFS)

    result = tools["github_subissue_list"](parent_number=9, order="epic")

    assert result == (
        "#3  open  [blocked by #2]  Title\n"
        "#2  open  [blocked by #1]  Title\n"
        "#1  open  Title\n"
        "#4  open  Title"
    )
    mock_mgr.list_sub_issues.assert_called_once_with(9, max_results=30)
