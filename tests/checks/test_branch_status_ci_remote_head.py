"""Tests for the manager and head-SHA overrides of the CI and wait helpers.

Covers `_collect_ci_status`, `_wait_for_ci` and `_wait_for_pr` when a
caller supplies its own manager and a remote head-SHA callable. The
module-level manager classes are patched to raise, so any fallback
construction from ``project_dir`` fails the test.
"""

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mcp_workspace.checks.branch_status_ci import _collect_ci_status
from mcp_workspace.checks.branch_status_polling import _wait_for_ci, _wait_for_pr
from mcp_workspace.checks.branch_status_rendering import CIStatus

_CI_MODULE = "mcp_workspace.checks.branch_status_ci"
_POLL_MODULE = "mcp_workspace.checks.branch_status_polling"


@pytest.fixture
def project_dir() -> Path:
    """Dummy project directory path."""
    return Path("/tmp/fake-project")


def _ci_manager(run: dict[str, object]) -> MagicMock:
    manager = MagicMock()
    manager.get_latest_ci_status.return_value = {"run": run, "jobs": []}
    return manager


class TestCollectCIStatusRemoteHead:
    """`_collect_ci_status` with `ci_manager` and `head_sha`."""

    @pytest.fixture(autouse=True)
    def mock_stale(self) -> Iterator[MagicMock]:
        """Token present; manager construction and local staleness forbidden."""
        with (
            patch(f"{_CI_MODULE}.get_github_token", return_value="tok"),
            patch(
                f"{_CI_MODULE}.CIResultsManager",
                side_effect=AssertionError("CIResultsManager constructed"),
            ),
            patch(f"{_CI_MODULE}._is_stale_ci_run", return_value=False) as mock_stale,
        ):
            yield mock_stale

    def test_given_manager_is_used(
        self, project_dir: Path, mock_stale: MagicMock
    ) -> None:
        manager = _ci_manager(
            {"conclusion": "success", "status": "completed", "commit_sha": "abc"}
        )
        status, details, failing = _collect_ci_status(
            project_dir, "feature/x", 300, ci_manager=manager
        )
        assert status == CIStatus.PASSED
        assert details is None
        assert failing == []
        manager.get_latest_ci_status.assert_called_once_with("feature/x")
        mock_stale.assert_called_once_with(project_dir, "feature/x", "abc")

    def test_matching_head_passes(
        self, project_dir: Path, mock_stale: MagicMock
    ) -> None:
        manager = _ci_manager(
            {"conclusion": "success", "status": "completed", "commit_sha": "abc"}
        )
        status, _, _ = _collect_ci_status(
            project_dir, "feature/x", 300, ci_manager=manager, head_sha=lambda: "abc"
        )
        assert status == CIStatus.PASSED
        mock_stale.assert_not_called()

    def test_different_head_is_pending(
        self, project_dir: Path, mock_stale: MagicMock
    ) -> None:
        manager = _ci_manager(
            {"conclusion": "success", "status": "completed", "commit_sha": "old"}
        )
        status, details, failing = _collect_ci_status(
            project_dir, "feature/x", 300, ci_manager=manager, head_sha=lambda: "new"
        )
        assert (status, details, failing) == (CIStatus.PENDING, None, [])
        mock_stale.assert_not_called()

    def test_unreadable_head_is_unknown(
        self, project_dir: Path, mock_stale: MagicMock
    ) -> None:
        manager = _ci_manager(
            {"conclusion": "success", "status": "completed", "commit_sha": "abc"}
        )
        status, details, failing = _collect_ci_status(
            project_dir, "feature/x", 300, ci_manager=manager, head_sha=lambda: None
        )
        assert (status, details, failing) == (CIStatus.UNKNOWN, None, [])
        mock_stale.assert_not_called()

    @pytest.mark.parametrize("run_sha", [None, ""])
    def test_run_without_commit_sha_is_pending(
        self, project_dir: Path, mock_stale: MagicMock, run_sha: str | None
    ) -> None:
        manager = _ci_manager(
            {"conclusion": "success", "status": "completed", "commit_sha": run_sha}
        )
        status, details, failing = _collect_ci_status(
            project_dir, "feature/x", 300, ci_manager=manager, head_sha=lambda: "abc"
        )
        assert (status, details, failing) == (CIStatus.PENDING, None, [])
        mock_stale.assert_not_called()


class TestWaitForCIRemoteHead:
    """`_wait_for_ci` with `ci_manager` and `head_sha`."""

    @pytest.mark.asyncio
    async def test_unreadable_head_counts_as_errors(self, project_dir: Path) -> None:
        manager = _ci_manager({"conclusion": "success", "commit_sha": "abc"})
        head_sha = MagicMock(return_value=None)
        with (
            patch(
                f"{_POLL_MODULE}.CIResultsManager",
                side_effect=AssertionError("CIResultsManager constructed"),
            ),
            patch(f"{_POLL_MODULE}._is_stale_ci_run") as mock_stale,
            patch(f"{_POLL_MODULE}.asyncio.sleep", new_callable=AsyncMock),
        ):
            elapsed = await _wait_for_ci(
                project_dir,
                "feature/x",
                timeout=600,
                ci_manager=manager,
                head_sha=head_sha,
            )
        assert isinstance(elapsed, float)
        assert manager.get_latest_ci_status.call_count == 3
        assert head_sha.call_count == 3
        mock_stale.assert_not_called()

    @pytest.mark.asyncio
    async def test_matching_head_returns_on_first_poll(self, project_dir: Path) -> None:
        manager = _ci_manager({"conclusion": "success", "commit_sha": "abc"})
        with (
            patch(
                f"{_POLL_MODULE}.CIResultsManager",
                side_effect=AssertionError("CIResultsManager constructed"),
            ),
            patch(f"{_POLL_MODULE}._is_stale_ci_run") as mock_stale,
            patch(
                f"{_POLL_MODULE}.asyncio.sleep", new_callable=AsyncMock
            ) as mock_sleep,
        ):
            await _wait_for_ci(
                project_dir,
                "feature/x",
                timeout=600,
                ci_manager=manager,
                head_sha=lambda: "abc",
            )
        assert manager.get_latest_ci_status.call_count == 1
        mock_sleep.assert_not_called()
        mock_stale.assert_not_called()

    @pytest.mark.asyncio
    async def test_stale_head_keeps_polling(self, project_dir: Path) -> None:
        manager = MagicMock()
        manager.get_latest_ci_status.side_effect = [
            {"run": {"conclusion": "success", "commit_sha": "old"}},
            {"run": {"conclusion": "success", "commit_sha": "new"}},
        ]
        with (
            patch(
                f"{_POLL_MODULE}.CIResultsManager",
                side_effect=AssertionError("CIResultsManager constructed"),
            ),
            patch(f"{_POLL_MODULE}.asyncio.sleep", new_callable=AsyncMock),
        ):
            await _wait_for_ci(
                project_dir,
                "feature/x",
                timeout=600,
                ci_manager=manager,
                head_sha=lambda: "new",
            )
        assert manager.get_latest_ci_status.call_count == 2

    @pytest.mark.asyncio
    async def test_run_without_commit_sha_keeps_polling(
        self, project_dir: Path
    ) -> None:
        manager = MagicMock()
        manager.get_latest_ci_status.side_effect = [
            {"run": {"conclusion": "success", "commit_sha": ""}},
            {"run": {"conclusion": "success"}},
            {"run": {"conclusion": "success", "commit_sha": "abc"}},
        ]
        with (
            patch(
                f"{_POLL_MODULE}.CIResultsManager",
                side_effect=AssertionError("CIResultsManager constructed"),
            ),
            patch(
                f"{_POLL_MODULE}.asyncio.sleep", new_callable=AsyncMock
            ) as mock_sleep,
        ):
            await _wait_for_ci(
                project_dir,
                "feature/x",
                timeout=600,
                ci_manager=manager,
                head_sha=lambda: "abc",
            )
        assert manager.get_latest_ci_status.call_count == 3
        assert mock_sleep.await_count == 2


class TestWaitForPRManager:
    """`_wait_for_pr` with `pr_manager`."""

    @pytest.mark.asyncio
    async def test_given_manager_is_used(self, project_dir: Path) -> None:
        manager = MagicMock()
        manager.find_pull_request_by_head.return_value = [{"number": 7}]
        with (
            patch(
                f"{_POLL_MODULE}.PullRequestManager",
                side_effect=AssertionError("PullRequestManager constructed"),
            ),
            patch(f"{_POLL_MODULE}.asyncio.sleep", new_callable=AsyncMock),
        ):
            await _wait_for_pr(project_dir, "feature/x", timeout=60, pr_manager=manager)
        manager.find_pull_request_by_head.assert_called_once_with("feature/x")
