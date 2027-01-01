"""Tests for collect_branch_status with a resolved local target."""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any, NamedTuple
from unittest.mock import MagicMock, patch

from mcp_workspace.checks.branch_status import (
    BranchStatusReport,
    collect_branch_status,
)
from mcp_workspace.checks.branch_status_rendering import (
    CIStatus,
    LinkedBranchStatus,
    linked_branch_blocks,
)
from mcp_workspace.checks.branch_status_target import BranchStatusTarget
from mcp_workspace.github_operations.issues import ClosingPRRef
from mcp_workspace.github_operations.issues.issue_branch_candidates import (
    ClosingPRNode,
    PullRequestCandidate,
)
from mcp_workspace.workflows.task_tracker import TaskTrackerStatus

_MOD = "mcp_workspace.checks.branch_status"
_BRANCH = "456-foo"
_PROJECT = Path("/tmp")


class _Mocks(NamedTuple):
    issue_manager: MagicMock
    pr_manager: MagicMock
    extract: MagicMock
    linked: MagicMock
    detect: MagicMock
    rebase: MagicMock


@contextmanager
def _patched(real_pr_info: bool = False) -> Iterator[_Mocks]:
    """Patch every collector input of collect_branch_status.

    ``real_pr_info`` leaves the PR lookup unpatched, so it reads the mocked
    PR manager.
    """
    pr_manager = MagicMock()
    issue_manager = MagicMock()
    issue_manager.find_issue.return_value = {"number": 123, "labels": []}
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
            patch(f"{_MOD}.PullRequestManager", return_value=pr_manager)
        )
        detect = stack.enter_context(
            patch(f"{_MOD}.detect_base_branch", return_value="main")
        )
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
        rebase = stack.enter_context(
            patch(f"{_MOD}._collect_rebase_status", return_value=(False, "ok"))
        )
        stack.enter_context(
            patch(
                f"{_MOD}._collect_task_status",
                return_value=(TaskTrackerStatus.N_A, "none", False),
            )
        )
        if not real_pr_info:
            stack.enter_context(
                patch(
                    f"{_MOD}._collect_pr_info",
                    return_value=(None, None, False, None, None),
                )
            )
        stack.enter_context(
            patch(f"{_MOD}.collect_pr_feedback", return_value=(None, False, False))
        )
        stack.enter_context(
            patch(f"{_MOD}.get_default_branch_name", return_value="main")
        )
        stack.enter_context(patch(f"{_MOD}.get_head_commit_info", return_value=None))
        yield _Mocks(issue_manager, pr_manager, extract, linked, detect, rebase)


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

        mocks.issue_manager.find_issue.assert_called_once_with(123)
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
        mocks.issue_manager.find_issue.assert_called_once_with(456)
        assert report.linked_branch_issue_number == 456


_PR_BASE = "release"


def _pr_target(
    issue_number: int | None = 123, closing_pr: ClosingPRRef | None = None
) -> BranchStatusTarget:
    return BranchStatusTarget(
        branch=_BRANCH,
        issue_number=issue_number,
        repo_url=None,
        remote=False,
        label="o/r#9",
        closing_pr=closing_pr,
        pull_request=PullRequestCandidate(
            repository_id="R_target",
            pr=ClosingPRNode(9, "OPEN", _BRANCH, True, "R_target"),
            base_branch=_PR_BASE,
            closing_issue=None if closing_pr is None else issue_number,
        ),
    )


def _pr_data(number: int, state: str = "open") -> dict[str, Any]:
    return {
        "number": number,
        "url": f"https://github.com/o/r/pull/{number}",
        "state": state,
        "mergeable": None,
        "mergeable_state": None,
        "base_branch": _PR_BASE,
    }


def _collect_pr_target(
    target: BranchStatusTarget,
    pr_data: dict[str, Any] | None = None,
    issue_data: dict[str, Any] | None = None,
) -> tuple[BranchStatusReport, _Mocks]:
    """Collect with the real PR lookup; only the PR manager is mocked."""
    with _patched(real_pr_info=True) as mocks:
        mocks.pr_manager.get_pull_request.return_value = (
            _pr_data(9) if pr_data is None else pr_data
        )
        mocks.pr_manager.find_pull_request_by_head.return_value = [
            _pr_data(8),
            _pr_data(9),
        ]
        if issue_data is not None:
            mocks.issue_manager.find_issue.return_value = issue_data
        report = collect_branch_status(_PROJECT, target=target)
    return report, mocks


class TestPullRequestTarget:
    """A PR target reports exactly the asked-for PR and takes its base."""

    def test_asked_for_pr_and_its_base(self) -> None:
        report, mocks = _collect_pr_target(_pr_target())

        assert report.pr_number == 9
        assert report.pr_found is True
        assert report.base_branch == _PR_BASE
        mocks.pr_manager.get_pull_request.assert_called_once_with(9)
        mocks.pr_manager.find_pull_request_by_head.assert_not_called()
        mocks.detect.assert_not_called()
        mocks.rebase.assert_called_once_with(_PROJECT, _PR_BASE)

    def test_issue_base_section_wins(self) -> None:
        issue_data = {"number": 123, "labels": [], "base_branch": "dev"}

        report, mocks = _collect_pr_target(_pr_target(), issue_data=issue_data)

        assert report.base_branch == "dev"
        mocks.detect.assert_not_called()
        mocks.rebase.assert_called_once_with(_PROJECT, "dev")

    def test_closed_pr_is_not_found(self) -> None:
        report, _ = _collect_pr_target(_pr_target(), pr_data=_pr_data(9, "closed"))

        assert report.pr_found is False
        assert report.pr_number is None
        assert "PR=NOT_FOUND" in report.format_for_llm()

    def test_failed_lookup_is_undeterminable(self) -> None:
        report, _ = _collect_pr_target(_pr_target(), pr_data={})

        assert report.pr_found is None
        assert "Review Gate: UNKNOWN" in report.format_for_llm(fail_on_reviews=True)

    def test_no_issue_number_reads_no_issue(self) -> None:
        report, mocks = _collect_pr_target(_pr_target(issue_number=None))

        mocks.issue_manager.find_issue.assert_not_called()
        mocks.issue_manager.get_comments.assert_not_called()
        mocks.extract.assert_not_called()
        assert report.current_github_label == "unknown"

    def test_not_checked_has_no_line_and_does_not_block(self) -> None:
        report, mocks = _collect_pr_target(_pr_target())

        assert report.linked_branch_status == LinkedBranchStatus.NOT_CHECKED
        assert report.linked_branch_issue_number is None
        assert report.linked_branches == ()
        assert "Linked Branch:" not in report.format_for_llm()
        assert not linked_branch_blocks(report.linked_branch_status)
        mocks.linked.assert_not_called()

    def test_closing_pr_is_linked_via_pr(self) -> None:
        report, _ = _collect_pr_target(_pr_target(closing_pr=ClosingPRRef(9, _BRANCH)))

        assert report.linked_branch_status == LinkedBranchStatus.LINKED_VIA_PR
        assert report.linked_branch_issue_number == 123
        assert "OK via PR" in report.format_for_llm()
