"""Branch status recommendations and the PR merge override.

Turns collected branch-status data into prioritized recommendation strings.
``branch_status`` re-imports ``_generate_recommendations``,
``_apply_pr_merge_override`` and ``_LINKED_BRANCH_BLOCKS_KEY`` under the same
names, because its tests import and patch them there.
"""

from typing import Any

from mcp_workspace.checks.branch_status_rendering import GITHUB_TOKEN_HINT, CIStatus
from mcp_workspace.checks.branch_status_unstable import _merge_state_recommendation
from mcp_workspace.workflows.task_tracker import TaskTrackerStatus

# Written by collect_branch_status, read by _generate_recommendations. Named
# once so the two sides cannot drift.
_LINKED_BRANCH_BLOCKS_KEY = "linked_branch_blocks"

_BLOCKING_MERGE_STATES: frozenset[str] = frozenset({"unstable", "blocked", "dirty"})


def _apply_pr_merge_override(
    rebase_needed: bool | None,
    rebase_reason: str,
    pr_mergeable: bool | None,
) -> tuple[bool | None, str]:
    """Override rebase status when PR is mergeable on GitHub.

    When the branch is behind but GitHub confirms the PR is mergeable
    (e.g. squash-merge), the local rebase check is overridden. An UNKNOWN
    (``None``) rebase state passes through unchanged.

    Args:
        rebase_needed: Whether local git says rebase is needed; ``None`` if
            the rebase check was skipped.
        rebase_reason: Human-readable reason from local check.
        pr_mergeable: GitHub's mergeable status (True/False/None).

    Returns:
        Tuple of (rebase_needed, rebase_reason), possibly overridden.
    """
    if not rebase_needed:
        return (rebase_needed, rebase_reason)
    if pr_mergeable is True:
        return (False, "Behind base branch but PR is mergeable (squash-merge safe)")
    return (rebase_needed, rebase_reason)


def _generate_recommendations(report_data: dict[str, Any]) -> list[str]:
    """Generate actionable recommendations based on status.

    Returns:
        List of recommendation strings prioritized by importance.
    """
    recommendations: list[str] = []

    ci_status = report_data.get("ci_status")
    rebase_needed = report_data.get("rebase_needed", False)
    tasks_status = report_data.get("tasks_status", TaskTrackerStatus.N_A)
    tasks_reason = report_data.get("tasks_reason", "")
    tasks_is_blocking = report_data.get("tasks_is_blocking", False)
    tasks_ok = not tasks_is_blocking
    is_default_branch = report_data.get("is_default_branch", False)
    default_branch_name = report_data.get("default_branch_name") or "main"
    pr_mergeable = report_data.get("pr_mergeable")
    pr_blocks = report_data.get("pr_feedback_blocks_merge", False)
    ci_failing_job_names = report_data.get("ci_failing_job_names", [])
    pr_mergeable_state = report_data.get("pr_mergeable_state")
    merge_state_blocked = pr_mergeable_state in _BLOCKING_MERGE_STATES
    linked_branch_blocking = report_data.get(_LINKED_BRANCH_BLOCKS_KEY, False)
    base_branch_error_issue = report_data.get("base_branch_error_issue")

    if base_branch_error_issue is not None:
        recommendations.append(
            f"Fix the ### Base Branch section in issue #{base_branch_error_issue}"
        )

    if ci_status == CIStatus.FAILED:
        if ci_failing_job_names:
            recommendations.append(
                f"Fix failing job(s): {', '.join(ci_failing_job_names)}"
            )
        else:
            recommendations.append("Fix CI test failures")
        if report_data.get("ci_details"):
            recommendations.append("Check CI error details above")
    elif ci_status == CIStatus.PENDING:
        recommendations.append("Wait for CI to complete")
    elif ci_status == CIStatus.NOT_CONFIGURED:
        recommendations.append("Configure CI pipeline")
    elif ci_status == CIStatus.UNAVAILABLE:
        recommendations.append(f"Set a GitHub token ({GITHUB_TOKEN_HINT})")
    elif ci_status == CIStatus.UNKNOWN:
        recommendations.append("CI status could not be determined — retry")

    if tasks_status == TaskTrackerStatus.INCOMPLETE:
        recommendations.append(f"Complete remaining tasks ({tasks_reason})")
    elif tasks_status == TaskTrackerStatus.N_A and tasks_is_blocking:
        recommendations.append(f"Fix task tracker: {tasks_reason}")
    elif tasks_status == TaskTrackerStatus.ERROR:
        recommendations.append(f"Fix task tracker error: {tasks_reason}")

    if rebase_needed is True and tasks_ok and ci_status != CIStatus.FAILED:
        if is_default_branch:
            recommendations.append(f"Pull origin/{default_branch_name}")
        else:
            base = report_data.get("base_branch") or default_branch_name
            recommendations.append(f"Rebase onto origin/{base}")

    if pr_blocks:
        recommendations.append("Address review comments")
    if merge_state_blocked:
        recommendations.append(
            _merge_state_recommendation(
                str(pr_mergeable_state),
                report_data.get("non_green_checks"),
                report_data.get("non_green_checks_error"),
            )
        )

    ci_ok = ci_status in (CIStatus.PASSED, CIStatus.NOT_CONFIGURED)
    if (
        ci_ok
        and tasks_ok
        and not pr_blocks
        and not merge_state_blocked
        and rebase_needed is False
        and not linked_branch_blocking
        and base_branch_error_issue is None
    ):
        if report_data.get("remote", False):
            # Remote targets skip the task tracker, so the verdict stays partial.
            recommendations.append("GitHub checks clean — task tracker not checked")
        elif pr_mergeable is True:
            recommendations.append("Ready to merge (squash-merge safe)")
        else:
            recommendations.append("Ready to merge")

    if not recommendations:
        recommendations.append("Continue with current work")

    return recommendations
