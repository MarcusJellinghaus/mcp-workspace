"""Tests for collect_remote_branch_status — a remote target read from GitHub only."""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple
from unittest.mock import MagicMock, patch

import pytest

from mcp_workspace.checks.branch_status import BranchStatusReport
from mcp_workspace.checks.branch_status_remote import (
    branch_head_or_none,
    collect_remote_branch_status,
)
from mcp_workspace.checks.branch_status_rendering import CIStatus, LinkedBranchStatus
from mcp_workspace.checks.branch_status_target import BranchStatusTarget
from mcp_workspace.github_operations.base_manager import BranchHead
from mcp_workspace.github_operations.issues import ClosingPRRef
from mcp_workspace.github_operations.issues.issue_branch_candidates import (
    ClosingPRNode,
    PullRequestCandidate,
)
from mcp_workspace.workflows.task_tracker import TaskTrackerStatus

_MOD = "mcp_workspace.checks.branch_status_remote"
_BS = "mcp_workspace.checks.branch_status"
_BRANCH = "77-feature"
_SHA = "abcdef1234567890"
_HEAD_DATE = datetime(2026, 5, 2, 12, 0, tzinfo=UTC)
_PROJECT = Path("/tmp")
_REPO_URL = "https://github.com/o/ref"


class _Mocks(NamedTuple):
    issue_cls: MagicMock
    pr_cls: MagicMock
    ci_cls: MagicMock
    issue: MagicMock
    pr: MagicMock
    ci: MagicMock


def _target(
    repo_url: str | None = _REPO_URL, closing_pr: ClosingPRRef | None = None
) -> BranchStatusTarget:
    return BranchStatusTarget(
        branch=_BRANCH,
        issue_number=77,
        repo_url=repo_url,
        remote=True,
        label="o/ref#77",
        closing_pr=closing_pr,
    )


def _ci_status(run_sha: str = _SHA, conclusion: str = "success") -> dict[str, Any]:
    return {
        "run": {"commit_sha": run_sha, "conclusion": conclusion, "status": "done"},
        "jobs": [],
    }


@contextmanager
def _patched(
    issue_data: dict[str, Any] | None = None,
    comments: list[Any] | None = None,
) -> Iterator[_Mocks]:
    """Patch managers and forbid every local git read."""
    issue = MagicMock()
    issue.find_issue.return_value = issue_data or {"number": 77, "labels": []}
    issue.get_comments.return_value = comments or []
    pr = MagicMock()
    pr.get_branch_head.return_value = BranchHead(_SHA, _HEAD_DATE)
    pr.get_default_branch.return_value = "main"
    pr.find_pull_request_by_head.return_value = []
    pr.get_behind_by.return_value = 0
    ci = MagicMock()
    ci.get_latest_ci_status.return_value = _ci_status()
    git_forbidden = AssertionError("no local git call allowed")
    with ExitStack() as stack:
        issue_cls = stack.enter_context(
            patch(f"{_MOD}.IssueManager", return_value=issue)
        )
        pr_cls = stack.enter_context(
            patch(f"{_MOD}.PullRequestManager", return_value=pr)
        )
        ci_cls = stack.enter_context(patch(f"{_MOD}.CIResultsManager", return_value=ci))
        stack.enter_context(
            patch(f"{_MOD}.config.get_trusted_commenters", return_value=frozenset())
        )
        stack.enter_context(
            patch(
                "mcp_workspace.checks.branch_status_ci.get_github_token",
                return_value="tok",
            )
        )
        for name in ("get_head_commit_info", "needs_rebase", "get_default_branch_name"):
            stack.enter_context(patch(f"{_BS}.{name}", side_effect=git_forbidden))
        for name in ("get_latest_commit_sha", "get_remote_branch_commit_sha"):
            stack.enter_context(
                patch(
                    f"mcp_workspace.checks.branch_status_ci.{name}",
                    side_effect=git_forbidden,
                )
            )
        stack.enter_context(
            patch(f"{_BS}.collect_pr_feedback", return_value=(None, False, False))
        )
        yield _Mocks(issue_cls, pr_cls, ci_cls, issue, pr, ci)


def _collect(
    mocks_setup: Any = None, target: BranchStatusTarget | None = None, **kwargs: Any
) -> tuple[BranchStatusReport, _Mocks]:
    with _patched(**kwargs) as mocks:
        if mocks_setup is not None:
            mocks_setup(mocks)
        report = collect_remote_branch_status(_PROJECT, target or _target())
    return report, mocks


def _open_pr(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "number": 5,
        "url": "https://github.com/o/ref/pull/5",
        "mergeable": None,
        "mergeable_state": None,
        "base_branch": "release",
    }
    data.update(overrides)
    return data


class TestManagers:
    """Managers come from the target's repository."""

    def test_reference_target_uses_repo_url(self) -> None:
        _, mocks = _collect()

        for cls in (mocks.issue_cls, mocks.pr_cls, mocks.ci_cls):
            cls.assert_called_once_with(repo_url=_REPO_URL)

    def test_workspace_target_uses_project_dir(self) -> None:
        _, mocks = _collect(target=_target(repo_url=None))

        for cls in (mocks.issue_cls, mocks.pr_cls, mocks.ci_cls):
            cls.assert_called_once_with(project_dir=_PROJECT)

    def test_branch_head_or_none_absorbs_errors(self) -> None:
        manager = MagicMock()
        manager.get_branch_head.side_effect = RuntimeError("boom")

        assert branch_head_or_none(manager, _BRANCH) is None


class TestIssueRead:
    """A target without an issue number reads no issue."""

    def test_no_issue_number_reads_no_issue(self) -> None:
        report, mocks = _collect(target=replace(_target(), issue_number=None))

        mocks.issue.find_issue.assert_not_called()
        mocks.issue.get_comments.assert_not_called()
        assert report.current_github_label == "unknown"
        assert report.ci_status == CIStatus.PASSED


class TestBaseBranch:
    """Base: issue section → PR base → default branch → unknown."""

    def test_from_issue_section(self) -> None:
        def setup(m: _Mocks) -> None:
            m.pr.find_pull_request_by_head.return_value = [_open_pr()]

        report, mocks = _collect(
            setup, issue_data={"number": 77, "labels": [], "base_branch": "dev"}
        )

        assert report.base_branch == "dev"
        mocks.pr.get_behind_by.assert_called_once_with("dev", _BRANCH)

    def test_from_pr_base(self) -> None:
        def setup(m: _Mocks) -> None:
            m.pr.find_pull_request_by_head.return_value = [_open_pr()]

        report, mocks = _collect(setup)

        assert report.base_branch == "release"
        mocks.pr.get_behind_by.assert_called_once_with("release", _BRANCH)

    def test_from_default_branch(self) -> None:
        report, mocks = _collect()

        assert report.base_branch == "main"
        mocks.pr.get_behind_by.assert_called_once_with("main", _BRANCH)

    def test_nothing_gives_unknown(self) -> None:
        def setup(m: _Mocks) -> None:
            m.pr.get_default_branch.side_effect = ValueError("no repo")

        report, mocks = _collect(setup)

        assert report.base_branch == "unknown"
        assert report.rebase_needed is None
        assert report.rebase_reason == "base branch unknown"
        mocks.pr.get_behind_by.assert_not_called()
        assert not any("clean" in r for r in report.recommendations)

    def test_malformed_section(self) -> None:
        issue_data = {
            "number": 77,
            "labels": [],
            "body": "### Base Branch\n\nfoo\nbar\n",
            "base_branch_error": "multiple lines",
        }

        report, mocks = _collect(issue_data=issue_data)

        assert report.base_branch.startswith("MALFORMED (issue #77: ")
        assert report.rebase_needed is None
        assert report.rebase_reason == "base branch malformed in issue #77"
        mocks.pr.get_behind_by.assert_not_called()
        assert "Fix the ### Base Branch section in issue #77" in report.recommendations


_PR_BASE = "develop"


def _pr_target(issue_number: int | None = 77) -> BranchStatusTarget:
    return replace(
        _target(),
        issue_number=issue_number,
        label="o/ref#9",
        pull_request=PullRequestCandidate(
            repository_id="R_target",
            pr=ClosingPRNode(9, "OPEN", _BRANCH, True, "R_target"),
            base_branch=_PR_BASE,
            closing_issue=None,
        ),
    )


def _collect_pr_target(
    target: BranchStatusTarget | None = None,
    pr_data: dict[str, Any] | None = None,
    issue_data: dict[str, Any] | None = None,
) -> tuple[BranchStatusReport, _Mocks]:
    """Collect a PR target; the lookup by head would return another PR."""

    def setup(m: _Mocks) -> None:
        m.pr.get_pull_request.return_value = (
            _open_pr(number=9, state="open", base_branch=_PR_BASE)
            if pr_data is None
            else pr_data
        )
        m.pr.find_pull_request_by_head.return_value = [_open_pr()]

    return _collect(setup, target=target or _pr_target(), issue_data=issue_data)


class TestPullRequestTarget:
    """A PR target reports exactly the asked-for PR and compares its base."""

    def test_asked_for_pr_and_its_base(self) -> None:
        report, mocks = _collect_pr_target()

        assert report.pr_number == 9
        assert report.pr_found is True
        assert report.base_branch == _PR_BASE
        mocks.pr.get_pull_request.assert_called_once_with(9)
        mocks.pr.find_pull_request_by_head.assert_not_called()
        mocks.pr.get_behind_by.assert_called_once_with(_PR_BASE, _BRANCH)
        text = report.format_for_llm()
        assert text.splitlines()[0].startswith(f"Target: o/ref#9 → {_BRANCH}")

    def test_issue_base_section_wins(self) -> None:
        issue_data = {"number": 77, "labels": [], "base_branch": "dev"}

        report, mocks = _collect_pr_target(issue_data=issue_data)

        assert report.base_branch == "dev"
        mocks.pr.get_behind_by.assert_called_once_with("dev", _BRANCH)

    def test_merged_during_wait_is_not_found(self) -> None:
        pr_data = _open_pr(number=9, state="closed")

        report, _ = _collect_pr_target(pr_data=pr_data)

        assert report.pr_found is False
        assert report.pr_number is None
        assert "PR=NOT_FOUND" in report.format_for_llm()

    def test_failed_lookup_is_undeterminable(self) -> None:
        report, _ = _collect_pr_target(pr_data={})

        assert report.pr_found is None
        assert "Review Gate: UNKNOWN" in report.format_for_llm(fail_on_reviews=True)

    def test_no_issue_number(self) -> None:
        report, mocks = _collect_pr_target(target=_pr_target(issue_number=None))

        mocks.issue.find_issue.assert_not_called()
        assert report.base_branch == _PR_BASE
        assert report.current_github_label == "unknown"
        assert report.linked_branch_status == LinkedBranchStatus.NOT_CHECKED
        assert "Linked Branch:" not in report.format_for_llm()


class TestRebase:
    """Rebase state from the GitHub compare."""

    @pytest.mark.parametrize(
        ("behind", "needed", "reason"),
        [
            (0, False, "up-to-date"),
            (1, True, "1 commit behind"),
            (3, True, "3 commits behind"),
        ],
    )
    def test_behind_by(self, behind: int, needed: bool, reason: str) -> None:
        def setup(m: _Mocks) -> None:
            m.pr.get_behind_by.return_value = behind

        report, _ = _collect(setup)

        assert report.rebase_needed is needed
        assert report.rebase_reason == reason

    def test_compare_error_is_unknown(self) -> None:
        def setup(m: _Mocks) -> None:
            m.pr.get_behind_by.side_effect = RuntimeError("404")

        report, _ = _collect(setup)

        assert report.rebase_needed is None
        assert report.rebase_reason == "Error comparing with main on GitHub: 404"

    def test_behind_but_pr_mergeable_is_overridden(self) -> None:
        def setup(m: _Mocks) -> None:
            m.pr.get_behind_by.return_value = 2
            m.pr.find_pull_request_by_head.return_value = [
                _open_pr(mergeable=True, mergeable_state="clean")
            ]

        report, _ = _collect(setup)

        assert report.rebase_needed is False
        assert "squash-merge safe" in report.rebase_reason


class TestCI:
    """CI staleness is judged against the branch head on GitHub."""

    def test_run_on_head_passes(self) -> None:
        report, mocks = _collect()

        assert report.ci_status == CIStatus.PASSED
        mocks.ci.get_latest_ci_status.assert_called_once_with(_BRANCH)

    def test_run_on_other_commit_is_pending(self) -> None:
        def setup(m: _Mocks) -> None:
            m.ci.get_latest_ci_status.return_value = _ci_status(run_sha="0000000")

        report, _ = _collect(setup)

        assert report.ci_status == CIStatus.PENDING

    def test_unreadable_head_is_unknown(self) -> None:
        def setup(m: _Mocks) -> None:
            m.pr.get_branch_head.side_effect = RuntimeError("gone")

        report, _ = _collect(setup)

        assert report.ci_status == CIStatus.UNKNOWN


class TestMarkedComment:
    """The marked comment is compared with the branch head commit."""

    def test_older_comment_is_stale(self) -> None:
        comment = {
            "body": "❌ broken",
            "user": "owner",
            "author_association": "OWNER",
            "created_at": "2026-05-01T12:00:00Z",
            "url": "https://github.com/o/ref/issues/77#c1",
        }
        with patch(f"{_BS}.find_latest_marked_comment", return_value=comment):
            report, _ = _collect(comments=[comment])

        assert report.marked_comment_stale is True
        assert report.head_short_sha == _SHA[:7]
        assert report.head_committed_at == _HEAD_DATE
        assert f"branch head {_SHA[:7]}" in report.format_for_llm()


class TestCleanAndRendering:
    """A clean remote branch is never Ready to merge."""

    def test_clean_case(self) -> None:
        report, _ = _collect()

        assert report.recommendations == [
            "GitHub checks clean — task tracker not checked"
        ]
        assert not any("Ready to merge" in r for r in report.recommendations)
        assert report.tasks_status == TaskTrackerStatus.NOT_CHECKED
        assert report.tasks_is_blocking is False
        assert report.remote is True
        assert report.target_label == "o/ref#77"
        text = report.format_for_llm()
        assert "Tasks=NOT_CHECKED (remote target)" in text
        assert text.splitlines()[0].startswith(f"Target: o/ref#77 → {_BRANCH}")

    def test_linked_branch_row(self) -> None:
        report, _ = _collect()

        assert report.linked_branch_status == LinkedBranchStatus.OK
        assert report.linked_branches == (_BRANCH,)
        assert report.linked_branch_issue_number == 77

    def test_linked_via_pr(self) -> None:
        closing_pr = ClosingPRRef(5, _BRANCH)

        report, _ = _collect(target=_target(closing_pr=closing_pr))

        assert report.linked_branch_status == LinkedBranchStatus.LINKED_VIA_PR
        assert report.closing_pr_candidate == closing_pr


class TestFallback:
    """A failure while building managers gives the remote fallback report."""

    def test_manager_construction_raises(self) -> None:
        with _patched() as mocks:
            mocks.issue_cls.side_effect = ValueError("no token")
            report = collect_remote_branch_status(_PROJECT, _target())

        assert report.branch_name == _BRANCH
        assert report.remote is True
        assert report.target_label == "o/ref#77"
        assert report.tasks_status == TaskTrackerStatus.NOT_CHECKED
        assert report.tasks_reason == "remote target"
        assert report.ci_status == CIStatus.UNKNOWN
        assert report.format_for_llm().startswith("Target: o/ref#77")
