"""Branch status for a remote target, collected from GitHub only.

A remote target is a branch that is not checked out: another branch of the
workspace repository, or any branch of a reference project. Nothing here
reads the local checkout; the task tracker is reported as ``NOT_CHECKED``.
``branch_status`` must not import this module.
"""

import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

from mcp_workspace import config
from mcp_workspace.checks.branch_status import (
    BranchStatusReport,
    _collect_github_label,
    _collect_issue_context,
    _collect_pr_section,
    _malformed_base,
    _marked_comment_context,
    create_empty_report,
)
from mcp_workspace.checks.branch_status_ci import _collect_ci_status
from mcp_workspace.checks.branch_status_recommendations import (
    _LINKED_BRANCH_BLOCKS_KEY,
    _generate_recommendations,
)
from mcp_workspace.checks.branch_status_rendering import (
    CIStatus,
    linked_branch_blocks,
)
from mcp_workspace.checks.branch_status_target import BranchStatusTarget
from mcp_workspace.github_operations import (
    BaseGitHubManager,
    CIResultsManager,
    PullRequestManager,
)
from mcp_workspace.github_operations.base_manager import BranchHead
from mcp_workspace.github_operations.issues import IssueData, IssueManager
from mcp_workspace.workflows.task_tracker import TaskTrackerStatus

logger = logging.getLogger(__name__)

__all__ = ["branch_head_or_none", "collect_remote_branch_status"]

_TASKS_REASON = "remote target"


def branch_head_or_none(manager: BaseGitHubManager, branch: str) -> BranchHead | None:
    """Return the branch head on GitHub, or None on any error (logged at debug)."""
    try:
        return manager.get_branch_head(branch)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("Branch head lookup failed for %s", branch, exc_info=True)
        return None


def _default_branch_or_none(pr_manager: PullRequestManager) -> str | None:
    """Return the repository's default branch from GitHub, or None on any error."""
    try:
        return pr_manager.get_default_branch() or None
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("Default branch lookup failed", exc_info=True)
        return None


def _pr_base_or_none(pr_manager: PullRequestManager, branch: str) -> str | None:
    """Return the base branch of the branch's open PR, or None."""
    try:
        prs = pr_manager.find_pull_request_by_head(branch)
        if prs:
            return prs[0].get("base_branch") or None
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("PR base lookup failed", exc_info=True)
    return None


def _remote_rebase_status(
    pr_manager: PullRequestManager, base: str, branch: str
) -> tuple[bool | None, str]:
    """Compare the branch with its base on GitHub.

    Returns:
        ``(needs_rebase, reason)`` worded like the local check;
        ``(None, "Error comparing …")`` when the comparison fails.
    """
    try:
        behind = pr_manager.get_behind_by(base, branch)
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.debug("GitHub compare failed", exc_info=True)
        return None, f"Error comparing with {base} on GitHub: {e}"
    if behind <= 0:
        return False, "up-to-date"
    if behind == 1:
        return True, "1 commit behind"
    return True, f"{behind} commits behind"


def _base_and_rebase(
    pr_manager: PullRequestManager,
    branch: str,
    issue_data: IssueData | None,
    default_branch: str | None,
    pr_base: str | None = None,
) -> tuple[str, str | None, int | None, bool | None, str]:
    """Determine the base branch and the rebase state.

    Order: a malformed issue section (surfaced, never replaced), the issue's
    Base Branch section, ``pr_base`` (the base of a PR target) or else the
    base of the branch's open PR, the default branch. A given ``pr_base``
    skips the lookup by head branch, which could return another PR.

    Returns:
        Tuple of (base label, detected base or None, malformed issue number
        or None, rebase_needed, rebase_reason).
    """
    malformed = _malformed_base(issue_data)
    if malformed is not None:
        label, issue_number = malformed
        reason = f"base branch malformed in issue #{issue_number}"
        return label, None, issue_number, None, reason

    base = (
        (issue_data.get("base_branch") if issue_data else None)
        or pr_base
        or _pr_base_or_none(pr_manager, branch)
        or default_branch
    )
    if not base:
        return "unknown", None, None, None, "base branch unknown"
    rebase_needed, reason = _remote_rebase_status(pr_manager, base, branch)
    return base, base, None, rebase_needed, reason


def _fallback_report(target: BranchStatusTarget) -> BranchStatusReport:
    """Return the placeholder report for a failed remote collection."""
    return replace(
        create_empty_report(ci_status=CIStatus.UNKNOWN),
        branch_name=target.branch,
        remote=True,
        target_label=target.label,
        tasks_status=TaskTrackerStatus.NOT_CHECKED,
        tasks_reason=_TASKS_REASON,
    )


def collect_remote_branch_status(  # pylint: disable=too-many-locals
    project_dir: Path, target: BranchStatusTarget, max_log_lines: int = 300
) -> BranchStatusReport:
    """Collect the branch status of a remote target from GitHub.

    Args:
        project_dir: Workspace directory; builds the managers when the
            target is the workspace repository.
        target: The resolved branch and its repository.
        max_log_lines: Maximum CI log lines to include.

    Returns:
        A report with ``remote=True`` and the task tracker ``NOT_CHECKED``;
        the fallback report when the collection fails.
    """
    try:
        kwargs = target.manager_kwargs(project_dir)
        issue_manager = IssueManager(**kwargs)
        pr_manager = PullRequestManager(**kwargs)
        ci_manager = CIResultsManager(**kwargs)
        branch = target.branch
        trusted = config.get_trusted_commenters()

        head = branch_head_or_none(pr_manager, branch)
        issue_data, last_marked_comment = (
            _collect_issue_context(issue_manager, target.issue_number, trusted)
            if target.issue_number is not None
            else (None, None)
        )
        default_branch = _default_branch_or_none(pr_manager)

        marked_created_at, head_short_sha, head_committed_at, marked_stale = (
            _marked_comment_context(
                project_dir,
                last_marked_comment,
                head_info=lambda: (
                    (head.sha[:7], head.committed_at)
                    if head is not None and head.committed_at is not None
                    else None
                ),
            )
            if last_marked_comment is not None
            else (None, None, None, False)
        )

        pull_request = target.pull_request
        base_branch, base_branch_result, base_error_issue, rebase_needed, reason = (
            _base_and_rebase(
                pr_manager,
                branch,
                issue_data,
                default_branch,
                pr_base=pull_request.base_branch if pull_request else None,
            )
        )

        linked_status, linked_branches, linked_issue, closing_pr = (
            target.linked_branch_fields()
        )

        ci_status, ci_details, ci_failing_job_names = _collect_ci_status(
            project_dir,
            branch,
            max_log_lines,
            ci_manager=ci_manager,
            head_sha=lambda: head.sha if head is not None else None,
        )

        pr = _collect_pr_section(
            pr_manager,
            branch,
            ci_status,
            rebase_needed,
            reason,
            trusted,
            pr_number=pull_request.pr.number if pull_request else None,
        )

        report_data: dict[str, Any] = {
            "ci_status": ci_status,
            "ci_details": ci_details,
            "ci_failing_job_names": ci_failing_job_names,
            "rebase_needed": pr.rebase_needed,
            "base_branch": base_branch_result,
            "base_branch_error_issue": base_error_issue,
            "tasks_status": TaskTrackerStatus.NOT_CHECKED,
            "tasks_reason": _TASKS_REASON,
            "tasks_is_blocking": False,
            "pr_mergeable": pr.pr_mergeable,
            "pr_mergeable_state": pr.pr_mergeable_state,
            "non_green_checks": pr.non_green_checks,
            "non_green_checks_error": pr.non_green_checks_error,
            "pr_feedback_blocks_merge": pr.pr_feedback_blocks_merge,
            "is_default_branch": branch == default_branch,
            "default_branch_name": default_branch,
            _LINKED_BRANCH_BLOCKS_KEY: linked_branch_blocks(linked_status),
            "remote": True,
        }

        return BranchStatusReport(
            branch_name=branch,
            base_branch=base_branch,
            ci_status=ci_status,
            ci_details=ci_details,
            rebase_needed=pr.rebase_needed,
            rebase_reason=pr.rebase_reason,
            tasks_status=TaskTrackerStatus.NOT_CHECKED,
            tasks_reason=_TASKS_REASON,
            tasks_is_blocking=False,
            current_github_label=_collect_github_label(issue_data),
            recommendations=_generate_recommendations(report_data),
            pr_number=pr.pr_number,
            pr_url=pr.pr_url,
            pr_found=pr.pr_found,
            pr_mergeable=pr.pr_mergeable,
            pr_mergeable_state=pr.pr_mergeable_state,
            pr_feedback_text=pr.pr_feedback_text,
            pr_feedback_blocks_merge=pr.pr_feedback_blocks_merge,
            pr_feedback_undeterminable=pr.pr_feedback_undeterminable,
            linked_branch_status=linked_status,
            linked_branches=linked_branches,
            linked_branch_issue_number=linked_issue,
            last_marked_comment=last_marked_comment,
            marked_comment_created_at=marked_created_at,
            head_short_sha=head_short_sha,
            head_committed_at=head_committed_at,
            marked_comment_stale=marked_stale,
            closing_pr_candidate=closing_pr,
            base_branch_error=(
                issue_data.get("base_branch_error") if issue_data else None
            ),
            non_green_checks=pr.non_green_checks,
            non_green_checks_error=pr.non_green_checks_error,
            remote=True,
            target_label=target.label,
        )
    except Exception as e:  # pylint: disable=broad-exception-caught
        logger.error(f"Error collecting remote branch status: {e}")
        return _fallback_report(target)
