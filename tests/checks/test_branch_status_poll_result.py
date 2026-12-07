"""Tests for `poll_branch_status`, the data-returning polling entry point.

Each test asserts on the returned `BranchStatusPollResult`: the collected
report (with the remote-gate recommendation when applicable) and the wait
context, which is ``None`` whenever no wait ran.
"""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mcp_workspace.checks.branch_status import BranchStatusReport
from mcp_workspace.checks.branch_status_rendering import CIStatus, WaitContext
from mcp_workspace.checks.branch_status_target import BranchStatusTarget
from mcp_workspace.github_operations.base_manager import BranchHead
from mcp_workspace.workflows.task_tracker import TaskTrackerStatus

_MOD = "mcp_workspace.checks.branch_status_polling"
_REPO_URL = "https://github.com/owner/ref-repo"
_SKIP_MSG = "Push branch to remote before waiting for PR or CI"


@pytest.fixture
def project_dir() -> Path:
    """Dummy project directory path."""
    return Path("/tmp/fake-project")


def _remote_target() -> BranchStatusTarget:
    return BranchStatusTarget(
        branch="42-feature",
        issue_number=42,
        repo_url=_REPO_URL,
        remote=True,
        label="owner/ref-repo#42",
    )


def _local_report() -> BranchStatusReport:
    return BranchStatusReport(
        branch_name="feature/x",
        base_branch="main",
        ci_status=CIStatus.PASSED,
        ci_details=None,
        rebase_needed=False,
        rebase_reason="up to date",
        tasks_status=TaskTrackerStatus.COMPLETE,
        tasks_reason="all done",
        tasks_is_blocking=False,
        current_github_label="status-ready",
        recommendations=["Ready to merge"],
    )


def _remote_report() -> BranchStatusReport:
    return BranchStatusReport(
        branch_name="42-feature",
        base_branch="main",
        ci_status=CIStatus.PASSED,
        ci_details=None,
        rebase_needed=False,
        rebase_reason="up-to-date",
        tasks_status=TaskTrackerStatus.NOT_CHECKED,
        tasks_reason="remote target",
        tasks_is_blocking=False,
        current_github_label="status-ready",
        recommendations=["GitHub checks clean — task tracker not checked"],
        remote=True,
        target_label="owner/ref-repo#42",
    )


class TestPollBranchStatusLocal:
    """Local path: current-branch read, remote gate, waits, collection."""

    @pytest.mark.asyncio
    async def test_no_wait_returns_collected_report(self, project_dir: Path) -> None:
        from mcp_workspace.checks.branch_status_polling import poll_branch_status

        report = _local_report()
        with (
            patch(f"{_MOD}.get_current_branch_name", return_value="feature/x"),
            patch(f"{_MOD}.remote_branch_exists") as mock_remote,
            patch(f"{_MOD}.collect_branch_status", return_value=report),
            patch(f"{_MOD}._wait_for_ci", new_callable=AsyncMock) as mock_wait_ci,
            patch(f"{_MOD}._wait_for_pr", new_callable=AsyncMock) as mock_wait_pr,
        ):
            result = await poll_branch_status(project_dir)

        assert result.report is report
        assert result.wait_context is None
        mock_remote.assert_not_called()
        mock_wait_ci.assert_not_called()
        mock_wait_pr.assert_not_called()

    @pytest.mark.asyncio
    async def test_remote_gate_skip_adds_recommendation(
        self, project_dir: Path
    ) -> None:
        from mcp_workspace.checks.branch_status_polling import poll_branch_status

        report = _local_report()
        with (
            patch(f"{_MOD}.get_current_branch_name", return_value="feature/x"),
            patch(f"{_MOD}.remote_branch_exists", return_value=False),
            patch(f"{_MOD}.collect_branch_status", return_value=report),
            patch(f"{_MOD}._wait_for_ci", new_callable=AsyncMock) as mock_wait_ci,
            patch(f"{_MOD}._wait_for_pr", new_callable=AsyncMock) as mock_wait_pr,
        ):
            result = await poll_branch_status(
                project_dir, ci_timeout=30, pr_timeout=120
            )

        assert result.wait_context is None
        assert result.report.recommendations == [_SKIP_MSG, *report.recommendations]
        mock_wait_ci.assert_not_called()
        mock_wait_pr.assert_not_called()

    @pytest.mark.asyncio
    async def test_both_waits_build_wait_context(self, project_dir: Path) -> None:
        from mcp_workspace.checks.branch_status_polling import poll_branch_status

        report = _local_report()
        with (
            patch(f"{_MOD}.get_current_branch_name", return_value="feature/x"),
            patch(f"{_MOD}.remote_branch_exists", return_value=True),
            patch(f"{_MOD}.collect_branch_status", return_value=report),
            patch(f"{_MOD}._wait_for_ci", new_callable=AsyncMock, return_value=12.3),
            patch(f"{_MOD}._wait_for_pr", new_callable=AsyncMock, return_value=7.7),
        ):
            result = await poll_branch_status(project_dir, ci_timeout=30, pr_timeout=30)

        assert result.report is report
        assert result.wait_context == WaitContext(
            ci_elapsed=12.3, ci_timeout=30, pr_elapsed=7.7, pr_timeout=30
        )

    @pytest.mark.asyncio
    async def test_no_current_branch_skips_waiting(self, project_dir: Path) -> None:
        from mcp_workspace.checks.branch_status_polling import poll_branch_status

        report = _local_report()
        with (
            patch(f"{_MOD}.get_current_branch_name", return_value=None),
            patch(f"{_MOD}.remote_branch_exists") as mock_remote,
            patch(f"{_MOD}.collect_branch_status", return_value=report),
            patch(f"{_MOD}._wait_for_ci", new_callable=AsyncMock) as mock_wait_ci,
            patch(f"{_MOD}._wait_for_pr", new_callable=AsyncMock) as mock_wait_pr,
        ):
            result = await poll_branch_status(project_dir, ci_timeout=30)

        assert result.wait_context is None
        assert result.report is report
        mock_remote.assert_not_called()
        mock_wait_ci.assert_not_called()
        mock_wait_pr.assert_not_called()


class TestPollBranchStatusRemote:
    """Remote target: GitHub-only waits and collection."""

    @pytest.mark.asyncio
    async def test_remote_target_returns_report_and_wait_context(
        self, project_dir: Path
    ) -> None:
        from mcp_workspace.checks.branch_status_polling import poll_branch_status

        target = _remote_target()
        report = _remote_report()
        with (
            patch(f"{_MOD}.get_current_branch_name") as mock_current,
            patch(
                f"{_MOD}.collect_remote_branch_status", return_value=report
            ) as mock_remote_collect,
            patch(f"{_MOD}.CIResultsManager", return_value=MagicMock()),
            patch(f"{_MOD}.PullRequestManager", return_value=MagicMock()),
            patch(
                f"{_MOD}.branch_head_or_none",
                return_value=BranchHead(sha="abc1234def", committed_at=None),
            ),
            patch(f"{_MOD}._wait_for_ci", new_callable=AsyncMock, return_value=5.0),
            patch(f"{_MOD}._wait_for_pr", new_callable=AsyncMock, return_value=0.0),
        ):
            result = await poll_branch_status(project_dir, ci_timeout=30, target=target)

        assert result.report is report
        mock_remote_collect.assert_called_once_with(project_dir, target, 300)
        assert result.wait_context == WaitContext(
            ci_elapsed=5.0, ci_timeout=30, pr_elapsed=None, pr_timeout=0
        )
        mock_current.assert_not_called()

    @pytest.mark.asyncio
    async def test_manager_failure_returns_no_wait_context(
        self, project_dir: Path
    ) -> None:
        from mcp_workspace.checks.branch_status_polling import poll_branch_status

        target = _remote_target()
        report = _remote_report()
        with (
            patch(f"{_MOD}.collect_remote_branch_status", return_value=report),
            patch(f"{_MOD}.CIResultsManager", side_effect=RuntimeError("no token")),
            patch(f"{_MOD}.PullRequestManager"),
            patch(f"{_MOD}._wait_for_ci", new_callable=AsyncMock) as mock_wait_ci,
            patch(f"{_MOD}._wait_for_pr", new_callable=AsyncMock) as mock_wait_pr,
        ):
            result = await poll_branch_status(project_dir, ci_timeout=30, target=target)

        assert result.wait_context is None
        assert result.report is report
        mock_wait_ci.assert_not_called()
        mock_wait_pr.assert_not_called()
