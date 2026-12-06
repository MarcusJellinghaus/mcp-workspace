"""Tests for collect_branch_status with a resolved local target."""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import NamedTuple
from unittest.mock import MagicMock, patch

from mcp_workspace.checks.branch_status import (
    BranchStatusReport,
    collect_branch_status,
)
from mcp_workspace.checks.branch_status_rendering import CIStatus, LinkedBranchStatus
from mcp_workspace.checks.branch_status_target import BranchStatusTarget
from mcp_workspace.github_operations.issues import ClosingPRRef
from mcp_workspace.workflows.task_tracker import TaskTrackerStatus

_MOD = "mcp_workspace.checks.branch_status"
_BRANCH = "456-foo"
_PROJECT = Path("/tmp")


class _Mocks(NamedTuple):
    issue_manager: MagicMock
    extract: MagicMock
    linked: MagicMock


@contextmanager
def _patched() -> Iterator[_Mocks]:
    """Patch every collector input of collect_branch_status."""
    issue_manager = MagicMock()
    issue_manager.get_issue.return_value = {"number": 123, "labels": []}
    issue_manager.get_comments.return_value = []
    with ExitStack() as stack:
        stack.enter_context(
            patch(f"{_MOD}.get_current_branch_name", return_value=_BRANCH)
        )
        extract = stack.enter_context(
            patch(f"{_MOD}.extract_issue_number_from_branch", return_value=456)
        )
        stack.enter_context(patch(f"{_MOD}.IssueManager", return_value=issue_manager))
        stack.enter_context(
            patch(f"{_MOD}.PullRequestManager", return_value=MagicMock())
        )
        stack.enter_context(patch(f"{_MOD}.detect_base_branch", return_value="main"))
        linked = stack.enter_context(
            patch(
                f"{_MOD}._collect_linked_branch_status",
                return_value=(LinkedBranchStatus.OK, (_BRANCH,), 456, None),
            )
        )
        stack.enter_context(
            patch(
                f"{_MOD}._collect_ci_status",
                return_value=(CIStatus.PASSED, None, []),
            )
        )
        stack.enter_context(
            patch(f"{_MOD}._collect_rebase_status", return_value=(False, "ok"))
        )
        stack.enter_context(
            patch(
                f"{_MOD}._collect_task_status",
                return_value=(TaskTrackerStatus.N_A, "none", False),
            )
        )
        stack.enter_context(
            patch(
                f"{_MOD}._collect_pr_info",
                return_value=(None, None, False, None, None),
            )
        )
        stack.enter_context(
            patch(f"{_MOD}.get_default_branch_name", return_value="main")
        )
        stack.enter_context(patch(f"{_MOD}.get_head_commit_info", return_value=None))
        yield _Mocks(issue_manager, extract, linked)


def _target(closing_pr: ClosingPRRef | None = None) -> BranchStatusTarget:
    return BranchStatusTarget(
        branch=_BRANCH,
        issue_number=123,
        repo_url=None,
        remote=False,
        label="o/r#123",
        closing_pr=closing_pr,
    )


def _collect(target: BranchStatusTarget | None) -> tuple[BranchStatusReport, _Mocks]:
    with _patched() as mocks:
        report = collect_branch_status(_PROJECT, target=target)
    return report, mocks


class TestLocalTarget:
    """A local target supplies the issue number and the linked-branch state."""

    def test_issue_number_comes_from_target(self) -> None:
        _, mocks = _collect(_target())

        mocks.issue_manager.get_issue.assert_called_once_with(123)
        mocks.issue_manager.get_comments.assert_called_once_with(123)
        mocks.extract.assert_not_called()
        mocks.linked.assert_not_called()

    def test_closing_pr_target_is_linked_via_pr(self) -> None:
        closing_pr = ClosingPRRef(9, _BRANCH)

        report, _ = _collect(_target(closing_pr))

        assert report.linked_branch_status == LinkedBranchStatus.LINKED_VIA_PR
        assert report.closing_pr_candidate == closing_pr
        assert report.linked_branch_issue_number == 123
        assert report.linked_branches == ()

    def test_linked_branch_target_is_ok(self) -> None:
        report, _ = _collect(_target())

        assert report.linked_branch_status == LinkedBranchStatus.OK
        assert report.linked_branches == (_BRANCH,)
        assert report.linked_branch_issue_number == 123
        assert report.closing_pr_candidate is None

    def test_report_stays_local(self) -> None:
        report, _ = _collect(_target())

        assert report.branch_name == _BRANCH
        assert report.remote is False
        assert report.target_label is None
        assert "Target:" not in report.format_for_llm()


class TestNoTarget:
    """target=None keeps the branch-name path."""

    def test_linked_branch_status_from_branch_name(self) -> None:
        report, mocks = _collect(None)

        mocks.linked.assert_called_once_with(_PROJECT, _BRANCH)
        mocks.extract.assert_called_once_with(_BRANCH)
        mocks.issue_manager.get_issue.assert_called_once_with(456)
        assert report.linked_branch_issue_number == 456
