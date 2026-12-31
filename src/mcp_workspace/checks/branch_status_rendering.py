"""Rendering helpers for :class:`BranchStatusReport`.

Holds the human/LLM formatting functions and the small header helpers
(review gate, wait line) split out of :mod:`branch_status` to keep that
module under the file-size limit. This module is also the canonical home of
``CIStatus``, ``WaitContext`` and ``GITHUB_TOKEN_HINT``, which the rendering
logic keys off of; :mod:`branch_status` imports them from here for its own
use.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from mcp_workspace.github_operations.ci_log_parser import truncate_ci_details
from mcp_workspace.workflows.task_tracker import TaskTrackerStatus

if TYPE_CHECKING:
    from mcp_workspace.checks.branch_status import BranchStatusReport

GITHUB_TOKEN_HINT = "no GitHub token; set GITHUB_TOKEN or add to config.toml"  # noqa: S105 -- user-facing hint text, not a credential

MAX_CHECK_NAMES = 10


def format_check_names(names: Sequence[str]) -> str:
    """Join check names, capped at ``MAX_CHECK_NAMES`` plus ``… and N more``.

    Args:
        names: Non-green check names, in display order.

    Returns:
        The comma-separated names, with a count suffix when some were cut.
    """
    shown = ", ".join(names[:MAX_CHECK_NAMES])
    extra = len(names) - MAX_CHECK_NAMES
    return f"{shown}, … and {extra} more" if extra > 0 else shown


class CIStatus(StrEnum):
    """CI pipeline status."""

    PASSED = "PASSED"
    FAILED = "FAILED"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    PENDING = "PENDING"
    UNAVAILABLE = "UNAVAILABLE"  # auth/token missing — CI truth unknown
    UNKNOWN = "UNKNOWN"  # status undeterminable (collection failed); not token-specific


class LinkedBranchStatus(StrEnum):
    """Whether the issue's linked branch matches the current branch."""

    OK = "OK"  # exactly one linked branch, equals current
    LINKED_VIA_PR = "LINKED_VIA_PR"  # no linked branch, but a closing PR matches
    MISMATCH = "MISMATCH"  # exactly one linked branch, differs
    AMBIGUOUS = "AMBIGUOUS"  # more than one linked branch
    NOT_LINKED = "NOT_LINKED"  # queried fine, no linked branch
    UNKNOWN = "UNKNOWN"  # lookup could not be completed
    # branch name yields no issue number, or a PR target without exactly one
    # closing issue
    NOT_CHECKED = "NOT_CHECKED"


def linked_branch_blocks(status: LinkedBranchStatus) -> bool:
    """Return True when the state must block the merge verdict.

    Args:
        status: The collected linked-branch state.

    Returns:
        True for every state other than ``OK``, ``NOT_CHECKED`` and
        ``LINKED_VIA_PR``.
    """
    return status not in (
        LinkedBranchStatus.OK,
        LinkedBranchStatus.NOT_CHECKED,
        LinkedBranchStatus.LINKED_VIA_PR,
    )


@dataclass(frozen=True)
class WaitContext:
    """Describes how long the orchestrator waited on CI/PR polling."""

    pr_elapsed: float | None = None
    pr_timeout: int = 0
    ci_elapsed: float | None = None
    ci_timeout: int = 0


def format_report_for_human(
    report: BranchStatusReport,
    wait_context: WaitContext | None = None,
    fail_on_reviews: bool = False,
) -> str:
    """Format report for human consumption.

    Args:
        report: The branch status report to render.
        wait_context: Optional polling context; renders a ``Wait:`` line
            between ``Base Branch:`` and the report header.
        fail_on_reviews: When True, render a three-state ``Review Gate:``
            header near the top of the report.

    Returns:
        Formatted string with status icons and recommendations.
    """
    # Determine status icons
    ci_icon_map: dict[CIStatus, str] = {
        CIStatus.UNAVAILABLE: "\U0001f512",
        CIStatus.UNKNOWN: "❓",
        CIStatus.PASSED: "✅",
        CIStatus.FAILED: "❌",
        CIStatus.PENDING: "⏳",
        CIStatus.NOT_CONFIGURED: "⚙️",
    }
    ci_icon = ci_icon_map.get(report.ci_status, "❓")

    if report.rebase_needed is None:
        rebase_icon, rebase_status_text = "❓", "UNKNOWN"
    elif report.rebase_needed:
        rebase_icon, rebase_status_text = "⚠️", "BEHIND"
    else:
        rebase_icon, rebase_status_text = "✅", "UP TO DATE"

    tasks_icon_map = {
        TaskTrackerStatus.COMPLETE: "✅",
        TaskTrackerStatus.INCOMPLETE: "❌",
        TaskTrackerStatus.ERROR: "⚠️",
        TaskTrackerStatus.NOT_CHECKED: "⏭️",
    }
    if report.tasks_status == TaskTrackerStatus.N_A:
        tasks_icon = "⚠️" if report.tasks_is_blocking else "➖"
    else:
        tasks_icon = tasks_icon_map.get(report.tasks_status, "❓")
    tasks_status_text = report.tasks_status.value

    # Build the report sections - Branch info first
    lines: list[str] = [
        f"Branch: {report.branch_name}",
        f"Base Branch: {report.base_branch}",
    ]
    wait_line = _format_wait_line(report, wait_context)
    if wait_line is not None:
        lines.append(wait_line)
    lines.extend(
        [
            "",
            "Branch Status Report",
            "",
        ]
    )

    header = _review_gate_header(report, fail_on_reviews)
    if header is not None:
        lines.append(header)

    # PR section (only when pr_found is not None)
    if report.pr_found is not None:
        if report.pr_found:
            lines.append(f"PR: ✅ #{report.pr_number} ({report.pr_url})")
            if report.pr_mergeable is True:
                lines.append("Merge Status: ✅ Mergeable (squash-merge safe)")
            elif report.pr_mergeable is False:
                lines.append("Merge Status: ❌ Not mergeable (has conflicts)")
            else:
                lines.append("Merge Status: ⏳ Pending")
            if report.pr_mergeable_state is not None:
                lines.append(f"Mergeable State: {report.pr_mergeable_state}")
                non_green_line = _format_non_green_checks_line(report)
                if non_green_line is not None:
                    lines.append(non_green_line)
            if report.pr_feedback_text is not None:
                lines.append("")
                lines.append(report.pr_feedback_text)
        else:
            lines.append("PR: ❌ No PR found")
        lines.append("")

    ci_line = f"CI Status: {ci_icon} {report.ci_status.value}"
    if report.ci_status == CIStatus.UNAVAILABLE:
        ci_line += f" — {GITHUB_TOKEN_HINT}"  # em dash
    lines.append(ci_line)

    # Add CI details if they exist
    if report.ci_details:
        lines.extend(
            [
                "",
                "CI Error Details:",
                report.ci_details,
            ]
        )

    lines.extend(
        [
            "",
            f"Rebase Status: {rebase_icon} {rebase_status_text}",
            f"- {report.rebase_reason}",
            "",
            f"Task Tracker: {tasks_icon} {tasks_status_text} ({report.tasks_reason})",
            "",
            f"GitHub Status: {report.current_github_label}",
        ]
    )

    linked_branch_line = _format_linked_branch_line(report)
    if linked_branch_line is not None:
        lines.append(linked_branch_line)

    lines.extend(_format_last_marked_comment_lines(report))

    lines.extend(
        [
            "",
            "Recommendations:",
        ]
    )

    # Add recommendations
    for recommendation in report.recommendations:
        lines.append(f"- {recommendation}")

    return "\n".join(lines)


def format_report_for_llm(
    report: BranchStatusReport,
    max_lines: int = 300,
    wait_context: WaitContext | None = None,
    fail_on_reviews: bool = False,
) -> str:
    """Format report for LLM consumption with truncation.

    Args:
        report: The branch status report to render.
        max_lines: Maximum number of lines for CI error details.
        wait_context: Optional polling context; renders a ``Wait:`` line
            directly below the ``Branch Status:`` summary line.
        fail_on_reviews: When True, render a three-state ``Review Gate:``
            header directly below the status summary line.

    Returns:
        Compact formatted string optimized for LLM context windows.
    """
    # Convert rebase_needed to status string
    if report.rebase_needed is None:
        rebase_status = "UNKNOWN"
    elif report.rebase_needed:
        rebase_status = "BEHIND"
    else:
        rebase_status = "UP_TO_DATE"

    # Build status summary line
    status_summary = (
        f"Branch Status: CI={report.ci_status.value}, Rebase={rebase_status}, "
        f"Tasks={report.tasks_status.value} ({report.tasks_reason})"
    )
    if report.ci_status == CIStatus.UNAVAILABLE:
        status_summary += f" ({GITHUB_TOKEN_HINT})"
    if report.pr_found is True:
        mergeable_str = (
            str(report.pr_mergeable) if report.pr_mergeable is not None else "None"
        )
        status_summary += f", PR=#{report.pr_number}, Mergeable={mergeable_str}"
        if report.pr_mergeable_state is not None:
            status_summary += f", Mergeable_State={report.pr_mergeable_state}"
    elif report.pr_found is False:
        status_summary += ", PR=NOT_FOUND"
    recommendations_text = ", ".join(report.recommendations)

    # Branch info on first line; a remote target is named above it
    lines: list[str] = []
    if report.remote:
        lines.append(
            f"Target: {report.target_label or 'unknown'} → {report.branch_name} "
            "(remote — not checked out)"
        )
    lines.extend(
        [
            f"Branch: {report.branch_name} | Base: {report.base_branch}",
            status_summary,
        ]
    )
    header = _review_gate_header(report, fail_on_reviews)
    if header is not None:
        lines.append(header)
    wait_line = _format_wait_line(report, wait_context)
    if wait_line is not None:
        lines.append(wait_line)
    non_green_line = _format_non_green_checks_line(report)
    if non_green_line is not None:
        lines.append(non_green_line)
    lines.append(f"GitHub Label: {report.current_github_label}")
    linked_branch_line = _format_linked_branch_line(report)
    if linked_branch_line is not None:
        lines.append(linked_branch_line)
    lines.extend(_format_last_marked_comment_lines(report))
    lines.append(f"Recommendations: {recommendations_text}")

    if report.pr_feedback_text is not None:
        lines.append("")
        lines.append(report.pr_feedback_text)

    # Add CI details if they exist, with truncation and footer
    if report.ci_details:
        truncated_details = truncate_ci_details(report.ci_details, max_lines)
        lines.extend(
            [
                "",
                "CI Errors:",
                truncated_details,
                "",
                "---",
                f"Summary: {status_summary} | Action: {recommendations_text}",
            ]
        )

    return "\n".join(lines)


def _review_gate_header(
    report: BranchStatusReport,
    fail_on_reviews: bool,
) -> str | None:
    """Build the three-state ``Review Gate: ...`` header line.

    Pure function of ``report.ci_status``,
    ``report.pr_feedback_blocks_merge``, ``report.pr_feedback_undeterminable``,
    ``report.base_branch_error``, ``report.linked_branch_status`` and the flag.
    No token lookup — an undeterminable review state yields the UNKNOWN verdict
    and takes precedence over the blocked/clean states. This happens when the
    CI status is undeterminable (``UNAVAILABLE`` for a missing token,
    ``UNKNOWN`` for a collection failure) or when a blocking-relevant
    PR-feedback section was unavailable.

    A malformed Base Branch section is checked after those UNKNOWN causes and
    before the linked branch: without a base there is no rebase verdict.

    A blocking linked-branch state is checked after those UNKNOWN causes, so a
    linked-branch ``UNKNOWN`` renders BLOCKED rather than UNKNOWN — every
    non-OK linked-branch state blocks.

    The parenthetical is truthful about the cause: ``(no token)`` only for the
    genuine missing-token case (``ci_status == UNAVAILABLE``); every other
    UNKNOWN cause renders ``(undeterminable)`` since a token may well be
    present.

    Returns:
        One of the fixed header strings, or None when the gate is off.
    """
    if not fail_on_reviews:
        return None
    if report.ci_status == CIStatus.UNAVAILABLE:
        return "Review Gate: UNKNOWN (no token)"
    if report.ci_status == CIStatus.UNKNOWN or report.pr_feedback_undeterminable:
        return "Review Gate: UNKNOWN (undeterminable)"
    if report.base_branch_error:
        return "Review Gate: BLOCKED (base branch)"
    if linked_branch_blocks(report.linked_branch_status):
        return "Review Gate: BLOCKED (linked branch)"
    if report.pr_feedback_blocks_merge:
        return "Review Gate: BLOCKED (reviews)"
    return "Review Gate: clean"


def _format_linked_branch_line(report: BranchStatusReport) -> str | None:
    """Build the ``Linked Branch: ...`` line, or None when nothing to render.

    The wording never claims the linked branch lives in this repository: the
    GraphQL query selects only ``ref { name }``, so a fork-hosted branch comes
    back as a bare name. ``UNKNOWN`` stays neutral ("could not determine")
    because a branch numbered for a nonexistent issue reaches it through the
    GraphQL-null path.

    The issue number is read from the report rather than re-derived from the
    branch name, so every state other than ``NOT_CHECKED`` renders a line —
    ``Review Gate: BLOCKED (linked branch)`` can never appear without its
    reason.

    Returns:
        The formatted ``Linked Branch: ...`` line, or None when the state was
        not checked.
    """
    status = report.linked_branch_status
    if status == LinkedBranchStatus.NOT_CHECKED:
        return None

    current = report.branch_name
    issue = (
        f"issue #{report.linked_branch_issue_number}"
        if report.linked_branch_issue_number is not None
        else "the issue"
    )
    if status == LinkedBranchStatus.OK:
        text = f"OK ('{current}')"
    elif (
        status == LinkedBranchStatus.LINKED_VIA_PR
        and report.closing_pr_candidate is not None
    ):
        pr = report.closing_pr_candidate
        branch_word = "branch" if report.remote else "current branch"
        text = (
            f"OK via PR #{pr.number} — PR branch matches {branch_word} '{current}' "
            f"(closes {issue}; no branch linked in the Development panel)"
        )
    elif status == LinkedBranchStatus.MISMATCH and report.linked_branches:
        linked = report.linked_branches[0]
        text = (
            f"MISMATCH — {issue} links '{linked}', "
            f"not current branch '{current}' — relink in the Development panel"
        )
    elif status == LinkedBranchStatus.MISMATCH and report.closing_pr_candidate:
        pr = report.closing_pr_candidate
        text = (
            f"MISMATCH — PR #{pr.number} points at branch '{pr.head_ref_name}', "
            f"not current branch '{current}' — point the PR at '{current}' or "
            "open a new PR from this branch"
        )
    elif status == LinkedBranchStatus.MISMATCH:
        text = (
            "MISMATCH — no linked branch and no open closing PR matches "
            f"current branch '{current}' — link '{current}' in the Development "
            "panel, or open a PR from it with 'Closes #N'"
        )
    elif status == LinkedBranchStatus.AMBIGUOUS:
        names = ", ".join(f"'{name}'" for name in report.linked_branches)
        text = (
            f"AMBIGUOUS — {issue} links "
            f"{len(report.linked_branches)} branches ({names}) — unlink the "
            "extra branches in the Development panel so exactly one remains"
        )
    elif status == LinkedBranchStatus.NOT_LINKED:
        closes_clause = (
            f", or open a PR with 'Closes #{report.linked_branch_issue_number}'"
            if report.linked_branch_issue_number is not None
            else ""
        )
        text = (
            f"NOT_LINKED — {issue} links no branch and no open PR closes it — "
            f"link '{current}' in the Development panel{closes_clause}"
        )
    else:
        text = f"UNKNOWN — could not determine the linked branch for {issue}"
    return f"Linked Branch: {text}"


def _format_non_green_checks_line(report: BranchStatusReport) -> str | None:
    """Build the ``Non-green checks: ...`` line, or None when nothing to render.

    Returns:
        The lookup error when it failed, the capped names when some were
        found, else None (lookup not run, or ran and found nothing).
    """
    if report.non_green_checks_error:
        return f"Non-green checks: lookup failed — {report.non_green_checks_error}"
    if report.non_green_checks:
        return f"Non-green checks: {format_check_names(report.non_green_checks)}"
    return None


def _format_utc(dt: datetime | None, fallback: str) -> str:
    """Format a UTC datetime for display.

    Returns:
        ``dt`` formatted as ``YYYY-MM-DD HH:MM:SS UTC`` when set, else fallback.
    """
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC") if dt else fallback


def _format_last_marked_comment_lines(report: BranchStatusReport) -> list[str]:
    """Build the header + full body block, or [] when there is no comment.

    Returns:
        [] when report.last_marked_comment is None, else a blank line, a
        ``Last ❌ issue comment (...)`` header naming author, post time and
        HEAD (``branch head`` for a remote target, which is not checked out),
        then the full multi-line comment body.
    """
    comment = report.last_marked_comment
    if comment is None:
        return []
    created = _format_utc(report.marked_comment_created_at, "unknown time")
    head_word = "branch head" if report.remote else "HEAD"
    if report.head_short_sha:
        committed = _format_utc(report.head_committed_at, "unknown time")
        head = f"{head_word} {report.head_short_sha} committed {committed}"
    else:
        head = f"{head_word} unknown"
    stale = " — may be outdated" if report.marked_comment_stale else ""
    user = comment["user"] or "unknown user"
    return [
        "",
        f"Last ❌ issue comment (by {user}, {created}; {head}{stale}):",
        comment["body"],
    ]


def _format_wait_line(
    report: BranchStatusReport,
    wait_context: WaitContext | None,
) -> str | None:
    """Build the ``Wait: ...`` line for the report.

    Returns:
        The formatted ``Wait: ...`` line, or None when nothing to render.
    """
    if wait_context is None:
        return None
    parts: list[str] = []
    if wait_context.ci_timeout > 0 and wait_context.ci_elapsed is not None:
        if report.ci_status == CIStatus.PASSED:
            ci_state = "ok"
        elif report.ci_status == CIStatus.FAILED:
            ci_state = "fail"
        else:
            ci_state = "pending"
        parts.append(f"ci={int(round(wait_context.ci_elapsed))}s {ci_state}")
    if wait_context.pr_timeout > 0 and wait_context.pr_elapsed is not None:
        pr_state = "ok" if report.pr_found else "missing"
        parts.append(f"pr={int(round(wait_context.pr_elapsed))}s {pr_state}")
    if not parts:
        return None
    return f"Wait: {', '.join(parts)}"
