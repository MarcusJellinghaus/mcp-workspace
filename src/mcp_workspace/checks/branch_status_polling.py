"""Async polling helpers for ``check_branch_status``.

Provides the deadline-aware ``_wait_for_ci`` / ``_wait_for_pr`` primitives
and the ``poll_branch_status`` orchestrator that runs them in parallel
before delegating to ``collect_branch_status`` (or, for a remote target,
``collect_remote_branch_status``); it returns the report and wait context.
``async_poll_branch_status`` formats them for the LLM.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from mcp_workspace.checks.branch_status import (
    BranchStatusReport,
    collect_branch_status,
)
from mcp_workspace.checks.branch_status_ci import _is_stale_ci_run
from mcp_workspace.checks.branch_status_remote import (
    branch_head_or_none,
    collect_remote_branch_status,
)
from mcp_workspace.checks.branch_status_rendering import WaitContext
from mcp_workspace.checks.branch_status_target import BranchStatusTarget
from mcp_workspace.git_operations.branch_queries import (
    get_current_branch_name,
    remote_branch_exists,
)
from mcp_workspace.github_operations.ci_results_manager import CIResultsManager
from mcp_workspace.github_operations.pr_manager import PullRequestManager

logger = logging.getLogger(__name__)

_CI_POLL_INTERVAL = 15
_PR_POLL_INTERVAL = 20
_MAX_CONSECUTIVE_ERRORS = 3


@dataclass(frozen=True)
class BranchStatusPollResult:
    """Report and wait context from `poll_branch_status`.

    ``wait_context`` is ``None`` when no wait ran: no timeout > 0 was requested;
    no current branch (detached HEAD, not a git repo, read error); the local
    remote gate skipped it (the report then carries the "Push branch to
    remote…" recommendation); or, for a remote target, the CI/PR managers
    could not be built.
    """

    report: BranchStatusReport
    wait_context: WaitContext | None


async def _run_is_stale(
    project_dir: Path,
    branch_name: str,
    run_sha: str | None,
    head_sha: Callable[[], str | None] | None,
) -> bool:
    """Return True when the run predates the branch head.

    With ``head_sha`` the remote head decides; without it, local refs decide.

    Raises:
        RuntimeError: ``head_sha`` returned ``None``; the caller counts it
            as a poll error.
    """
    if head_sha is None:
        return await asyncio.to_thread(
            _is_stale_ci_run, project_dir, branch_name, run_sha
        )
    head = await asyncio.to_thread(head_sha)
    if head is None:
        raise RuntimeError(f"head of branch {branch_name} could not be read")
    # A run without a commit SHA cannot be matched to the head: keep waiting.
    return run_sha != head


async def _wait_for_ci(
    project_dir: Path,
    branch_name: str,
    timeout: int,
    *,
    ci_manager: CIResultsManager | None = None,
    head_sha: Callable[[], str | None] | None = None,
) -> float:
    """Poll CI status until terminal (success/failure) or timeout.

    Args:
        project_dir: Project directory; the CI manager is built from it
            when ``ci_manager`` is not given.
        branch_name: Branch whose latest CI run is polled.
        timeout: Seconds to poll before giving up.
        ci_manager: Manager to query instead of one built from
            ``project_dir`` (e.g. for another repository).
        head_sha: Returns the branch head SHA on the remote. When given,
            a terminal run for another commit keeps polling and an
            unreadable head (``None``) counts as a poll error; local refs
            are not consulted.

    Returns:
        Elapsed seconds spent polling.
    """
    logger.info("Waiting for CI on branch=%s (timeout=%ds)", branch_name, timeout)
    if ci_manager is None:
        ci_manager = CIResultsManager(project_dir=project_dir)
    start = time.monotonic()
    deadline = start + timeout
    errors = 0
    while True:
        if time.monotonic() >= deadline:
            return time.monotonic() - start
        try:
            result = await asyncio.to_thread(
                ci_manager.get_latest_ci_status, branch_name
            )
            run = result.get("run") if isinstance(result, dict) else None
            if run and run.get("conclusion") in ("success", "failure"):
                stale = await _run_is_stale(
                    project_dir, branch_name, run.get("commit_sha"), head_sha
                )
                if not stale:
                    logger.info("CI reached terminal state for branch=%s", branch_name)
                    return time.monotonic() - start
            errors = 0
        except Exception as exc:  # pylint: disable=broad-exception-caught
            errors += 1
            logger.warning("CI poll error for branch=%s: %s", branch_name, exc)
            if errors >= _MAX_CONSECUTIVE_ERRORS:
                return time.monotonic() - start
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return time.monotonic() - start
        await asyncio.sleep(min(_CI_POLL_INTERVAL, remaining))


async def _wait_for_pr(
    project_dir: Path,
    branch_name: str,
    timeout: int,
    *,
    pr_manager: PullRequestManager | None = None,
) -> float:
    """Poll for PR existence until found or timeout.

    Args:
        project_dir: Project directory; the PR manager is built from it
            when ``pr_manager`` is not given.
        branch_name: Head branch of the PR to wait for.
        timeout: Seconds to poll before giving up.
        pr_manager: Manager to query instead of one built from
            ``project_dir`` (e.g. for another repository).

    Returns:
        Elapsed seconds spent polling.
    """
    logger.info("Waiting for PR on branch=%s (timeout=%ds)", branch_name, timeout)
    if pr_manager is None:
        pr_manager = PullRequestManager(project_dir)
    start = time.monotonic()
    deadline = start + timeout
    errors = 0
    while True:
        if time.monotonic() >= deadline:
            return time.monotonic() - start
        try:
            result = await asyncio.to_thread(
                pr_manager.find_pull_request_by_head, branch_name
            )
            errors = 0
            if result:
                logger.info("PR found for branch=%s", branch_name)
                return time.monotonic() - start
        except Exception as exc:  # pylint: disable=broad-exception-caught
            errors += 1
            logger.warning("PR poll error for branch=%s: %s", branch_name, exc)
            if errors >= _MAX_CONSECUTIVE_ERRORS:
                return time.monotonic() - start
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return time.monotonic() - start
        await asyncio.sleep(min(_PR_POLL_INTERVAL, remaining))


async def _wait_both(
    project_dir: Path,
    branch: str,
    ci_timeout: int,
    pr_timeout: int,
    ci_kwargs: dict[str, Any],
    pr_kwargs: dict[str, Any],
) -> WaitContext:
    """Run ``_wait_for_ci`` and ``_wait_for_pr`` in parallel.

    The keyword dicts are passed through as given; empty dicts keep the
    helpers' calls to ``(project_dir, branch, timeout)``.

    Returns:
        The wait context; a side with timeout 0 has elapsed ``None``.
    """
    ci_elapsed, pr_elapsed = await asyncio.gather(
        _wait_for_ci(project_dir, branch, ci_timeout, **ci_kwargs),
        _wait_for_pr(project_dir, branch, pr_timeout, **pr_kwargs),
    )
    return WaitContext(
        ci_elapsed=ci_elapsed if ci_timeout > 0 else None,
        ci_timeout=ci_timeout,
        pr_elapsed=pr_elapsed if pr_timeout > 0 else None,
        pr_timeout=pr_timeout,
    )


async def _poll_remote(
    project_dir: Path,
    target: BranchStatusTarget,
    max_log_lines: int,
    ci_timeout: int,
    pr_timeout: int,
) -> BranchStatusPollResult:
    """Wait for and collect the status of a remote target from GitHub only.

    No local git is consulted: the managers are built for the target's
    repository and CI staleness is judged against the branch head on GitHub.
    When the managers cannot be built, waiting is skipped and the report is
    collected anyway.

    Returns:
        The remote report and the wait context (``None`` when no wait ran).
    """
    wait_ctx: WaitContext | None = None
    if ci_timeout > 0 or pr_timeout > 0:
        kwargs = target.manager_kwargs(project_dir)
        try:
            ci_mgr = CIResultsManager(**kwargs)
            pr_mgr = PullRequestManager(**kwargs)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.warning(
                "Cannot wait for CI/PR on %s, skipping: %s", target.label, exc
            )
        else:

            def head_sha() -> str | None:
                head = branch_head_or_none(pr_mgr, target.branch)
                return head.sha if head is not None else None

            wait_ctx = await _wait_both(
                project_dir,
                target.branch,
                ci_timeout,
                pr_timeout,
                {"ci_manager": ci_mgr, "head_sha": head_sha},
                {"pr_manager": pr_mgr},
            )

    report = await asyncio.to_thread(
        collect_remote_branch_status, project_dir, target, max_log_lines
    )
    return BranchStatusPollResult(report, wait_ctx)


async def poll_branch_status(
    project_dir: Path,
    max_log_lines: int = 300,
    ci_timeout: int = 0,
    pr_timeout: int = 0,
    *,
    target: BranchStatusTarget | None = None,
) -> BranchStatusPollResult:
    """Collect branch status, optionally polling for CI/PR in parallel.

    Args:
        project_dir: Path to the project directory.
        max_log_lines: Maximum CI log lines to include in the report.
        ci_timeout: Seconds to poll for CI completion (0 disables polling).
        pr_timeout: Seconds to poll for PR existence (0 disables polling).
        target: The resolved issue branch. A remote target is collected from
            GitHub only, without reading the local checkout; a local target
            is forwarded to ``collect_branch_status``.

    Returns:
        The report and the wait context (``None`` when no wait ran).
    """
    if target is not None and target.remote:
        return await _poll_remote(
            project_dir, target, max_log_lines, ci_timeout, pr_timeout
        )

    collect_kwargs: dict[str, Any] = {} if target is None else {"target": target}
    branch = await asyncio.to_thread(get_current_branch_name, project_dir)

    wait_ctx: WaitContext | None = None
    skip_msg: str | None = None
    if branch is not None and (ci_timeout > 0 or pr_timeout > 0):
        if await asyncio.to_thread(remote_branch_exists, project_dir, branch):
            wait_ctx = await _wait_both(
                project_dir, branch, ci_timeout, pr_timeout, {}, {}
            )
        else:
            skip_msg = "Push branch to remote before waiting for PR or CI"

    report = await asyncio.to_thread(
        collect_branch_status, project_dir, max_log_lines, **collect_kwargs
    )

    if skip_msg:
        report = replace(report, recommendations=[skip_msg, *report.recommendations])

    return BranchStatusPollResult(report, wait_ctx)


async def async_poll_branch_status(
    project_dir: Path,
    max_log_lines: int = 300,
    ci_timeout: int = 0,
    pr_timeout: int = 0,
    fail_on_reviews: bool = False,
    *,
    target: BranchStatusTarget | None = None,
) -> str:
    """Collect branch status, optionally polling for CI/PR in parallel.

    Args:
        project_dir: Path to the project directory.
        max_log_lines: Maximum CI log lines to include in the report.
        ci_timeout: Seconds to poll for CI completion (0 disables polling).
        pr_timeout: Seconds to poll for PR existence (0 disables polling).
        fail_on_reviews: Resolved bool controlling the review-gate header in
            the formatted report (already resolved by the caller).
        target: The resolved issue branch. A remote target is collected from
            GitHub only, without reading the local checkout; a local target
            is forwarded to ``collect_branch_status``.

    Returns:
        The report formatted via `format_for_llm()`.
    """
    result = await poll_branch_status(
        project_dir, max_log_lines, ci_timeout, pr_timeout, target=target
    )
    return result.report.format_for_llm(
        max_lines=max_log_lines,
        wait_context=result.wait_context,
        fail_on_reviews=fail_on_reviews,
    )
