"""Tests for `async_poll_branch_status` with a ``target``.

A remote target never touches the local checkout: no current-branch lookup,
no ``remote_branch_exists`` gate; the wait helpers get target-repo managers
and a remote head-SHA callable. A local target takes the unchanged path and
only adds ``target=`` to ``collect_branch_status``.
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


@pytest.fixture
def project_dir() -> Path:
    """Dummy project directory path."""
    return Path("/tmp/fake-project")


def _remote_target(repo_url: str | None = _REPO_URL) -> BranchStatusTarget:
    return BranchStatusTarget(
        branch="42-feature",
        issue_number=42,
        repo_url=repo_url,
        remote=True,
        label="owner/ref-repo#42",
    )


def _local_target() -> BranchStatusTarget:
    return BranchStatusTarget(
        branch="feature/x",
        issue_number=7,
        repo_url=None,
        remote=False,
        label="owner/repo#7",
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


def _no_local_git() -> tuple[MagicMock, MagicMock]:
    boom = AssertionError("local git must not be consulted for a remote target")
    return MagicMock(side_effect=boom), MagicMock(side_effect=boom)


class TestRemoteTarget:
    """Remote targets bypass the local checkout entirely."""

    @pytest.mark.asyncio
    async def test_no_local_git_and_remote_collector_used(
        self, project_dir: Path
    ) -> None:
        from mcp_workspace.checks.branch_status_polling import async_poll_branch_status

        target = _remote_target()
        current, remote_exists = _no_local_git()
        with (
            patch(f"{_MOD}.get_current_branch_name", current),
            patch(f"{_MOD}.remote_branch_exists", remote_exists),
            patch(f"{_MOD}.collect_branch_status") as mock_local_collect,
            patch(
                f"{_MOD}.collect_remote_branch_status", return_value=_remote_report()
            ) as mock_remote_collect,
            patch(f"{_MOD}._wait_for_ci", new_callable=AsyncMock) as mock_wait_ci,
            patch(f"{_MOD}._wait_for_pr", new_callable=AsyncMock) as mock_wait_pr,
        ):
            result = await async_poll_branch_status(
                project_dir, max_log_lines=123, target=target
            )

        current.assert_not_called()
        remote_exists.assert_not_called()
        mock_local_collect.assert_not_called()
        mock_wait_ci.assert_not_called()
        mock_wait_pr.assert_not_called()
        mock_remote_collect.assert_called_once_with(project_dir, target, 123)
        assert result.startswith("Target:")

    @pytest.mark.asyncio
    async def test_waits_with_target_managers_and_head_sha(
        self, project_dir: Path
    ) -> None:
        from mcp_workspace.checks.branch_status_polling import async_poll_branch_status

        target = _remote_target()
        current, remote_exists = _no_local_git()
        ci_mgr = MagicMock(name="ci_mgr")
        pr_mgr = MagicMock(name="pr_mgr")
        mock_report = MagicMock(spec=BranchStatusReport)
        mock_report.format_for_llm.return_value = "captured"
        with (
            patch(f"{_MOD}.get_current_branch_name", current),
            patch(f"{_MOD}.remote_branch_exists", remote_exists),
            patch(f"{_MOD}.collect_remote_branch_status", return_value=mock_report),
            patch(f"{_MOD}.CIResultsManager", return_value=ci_mgr) as mock_ci_cls,
            patch(f"{_MOD}.PullRequestManager", return_value=pr_mgr) as mock_pr_cls,
            patch(
                f"{_MOD}.branch_head_or_none",
                return_value=BranchHead(sha="abc1234def", committed_at=None),
            ) as mock_head,
            patch(
                f"{_MOD}._wait_for_ci", new_callable=AsyncMock, return_value=5.0
            ) as mock_wait_ci,
            patch(
                f"{_MOD}._wait_for_pr", new_callable=AsyncMock, return_value=2.0
            ) as mock_wait_pr,
        ):
            result = await async_poll_branch_status(
                project_dir, ci_timeout=30, fail_on_reviews=True, target=target
            )
            ci_args = mock_wait_ci.await_args
            assert ci_args is not None
            assert ci_args.kwargs["head_sha"]() == "abc1234def"

        mock_head.assert_called_with(pr_mgr, "42-feature")
        assert result == "captured"
        current.assert_not_called()
        remote_exists.assert_not_called()
        mock_ci_cls.assert_called_once_with(repo_url=_REPO_URL)
        mock_pr_cls.assert_called_once_with(repo_url=_REPO_URL)

        assert ci_args.args == (project_dir, "42-feature", 30)
        assert ci_args.kwargs["ci_manager"] is ci_mgr

        pr_args = mock_wait_pr.await_args
        assert pr_args is not None
        assert pr_args.args == (project_dir, "42-feature", 0)
        assert pr_args.kwargs == {"pr_manager": pr_mgr}

        kwargs = mock_report.format_for_llm.call_args.kwargs
        wait_ctx = kwargs["wait_context"]
        assert isinstance(wait_ctx, WaitContext)
        assert wait_ctx.ci_elapsed == 5.0
        assert wait_ctx.pr_elapsed is None
        assert kwargs["fail_on_reviews"] is True

    @pytest.mark.asyncio
    async def test_head_sha_none_when_head_unreadable(self, project_dir: Path) -> None:
        from mcp_workspace.checks.branch_status_polling import async_poll_branch_status

        with (
            patch(
                f"{_MOD}.collect_remote_branch_status", return_value=_remote_report()
            ),
            patch(f"{_MOD}.CIResultsManager"),
            patch(f"{_MOD}.PullRequestManager"),
            patch(f"{_MOD}.branch_head_or_none", return_value=None),
            patch(f"{_MOD}._wait_for_ci", new_callable=AsyncMock) as mock_wait_ci,
            patch(f"{_MOD}._wait_for_pr", new_callable=AsyncMock),
        ):
            await async_poll_branch_status(
                project_dir, ci_timeout=30, target=_remote_target()
            )
            ci_args = mock_wait_ci.await_args
            assert ci_args is not None
            assert ci_args.kwargs["head_sha"]() is None

    @pytest.mark.asyncio
    async def test_workspace_remote_target_builds_managers_from_project_dir(
        self, project_dir: Path
    ) -> None:
        from mcp_workspace.checks.branch_status_polling import async_poll_branch_status

        with (
            patch(
                f"{_MOD}.collect_remote_branch_status", return_value=_remote_report()
            ),
            patch(f"{_MOD}.CIResultsManager") as mock_ci_cls,
            patch(f"{_MOD}.PullRequestManager") as mock_pr_cls,
            patch(f"{_MOD}._wait_for_ci", new_callable=AsyncMock),
            patch(f"{_MOD}._wait_for_pr", new_callable=AsyncMock),
        ):
            await async_poll_branch_status(
                project_dir, pr_timeout=30, target=_remote_target(repo_url=None)
            )

        mock_ci_cls.assert_called_once_with(project_dir=project_dir)
        mock_pr_cls.assert_called_once_with(project_dir=project_dir)

    @pytest.mark.asyncio
    async def test_manager_construction_failure_skips_waiting(
        self, project_dir: Path
    ) -> None:
        from mcp_workspace.checks.branch_status_polling import async_poll_branch_status

        target = _remote_target()
        with (
            patch(
                f"{_MOD}.collect_remote_branch_status", return_value=_remote_report()
            ) as mock_remote_collect,
            patch(f"{_MOD}.CIResultsManager", side_effect=ValueError("no token")),
            patch(f"{_MOD}.PullRequestManager"),
            patch(f"{_MOD}._wait_for_ci", new_callable=AsyncMock) as mock_wait_ci,
            patch(f"{_MOD}._wait_for_pr", new_callable=AsyncMock) as mock_wait_pr,
        ):
            result = await async_poll_branch_status(
                project_dir, ci_timeout=30, pr_timeout=30, target=target
            )

        mock_wait_ci.assert_not_called()
        mock_wait_pr.assert_not_called()
        mock_remote_collect.assert_called_once_with(project_dir, target, 300)
        assert result.startswith("Target:")


class TestLocalTarget:
    """Local targets take the unchanged path and forward ``target=``."""

    @pytest.mark.asyncio
    async def test_local_target_forwarded_to_collect(self, project_dir: Path) -> None:
        from mcp_workspace.checks.branch_status_polling import async_poll_branch_status

        target = _local_target()
        with (
            patch(f"{_MOD}.get_current_branch_name", return_value="feature/x"),
            patch(f"{_MOD}.remote_branch_exists", return_value=True),
            patch(
                f"{_MOD}.collect_branch_status", return_value=_local_report()
            ) as mock_collect,
            patch(f"{_MOD}.collect_remote_branch_status") as mock_remote_collect,
            patch(f"{_MOD}._wait_for_ci", new_callable=AsyncMock) as mock_wait_ci,
            patch(f"{_MOD}._wait_for_pr", new_callable=AsyncMock) as mock_wait_pr,
        ):
            await async_poll_branch_status(
                project_dir, ci_timeout=30, pr_timeout=60, target=target
            )

        mock_remote_collect.assert_not_called()
        mock_collect.assert_called_once_with(project_dir, 300, target=target)
        mock_wait_ci.assert_awaited_once_with(project_dir, "feature/x", 30)
        mock_wait_pr.assert_awaited_once_with(project_dir, "feature/x", 60)

    @pytest.mark.asyncio
    async def test_local_target_forwarded_without_branch(
        self, project_dir: Path
    ) -> None:
        from mcp_workspace.checks.branch_status_polling import async_poll_branch_status

        target = _local_target()
        with (
            patch(f"{_MOD}.get_current_branch_name", return_value=None),
            patch(
                f"{_MOD}.collect_branch_status", return_value=_local_report()
            ) as mock_collect,
        ):
            await async_poll_branch_status(project_dir, target=target)

        mock_collect.assert_called_once_with(project_dir, 300, target=target)

    @pytest.mark.asyncio
    async def test_no_target_calls_collect_without_target_keyword(
        self, project_dir: Path
    ) -> None:
        from mcp_workspace.checks.branch_status_polling import async_poll_branch_status

        with (
            patch(f"{_MOD}.get_current_branch_name", return_value="feature/x"),
            patch(
                f"{_MOD}.collect_branch_status", return_value=_local_report()
            ) as mock_collect,
            patch(f"{_MOD}.collect_remote_branch_status") as mock_remote_collect,
        ):
            await async_poll_branch_status(project_dir)

        mock_remote_collect.assert_not_called()
        mock_collect.assert_called_once_with(project_dir, 300)
