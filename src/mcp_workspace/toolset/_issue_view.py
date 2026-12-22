"""Orchestration of the github_issue_view tool.

Requests per view: the issue, one GraphQL query for its links, and the
comments only when the issue has any; plus the repository GET the first time
per process and the base-branch trust lookup where it applies. After the first
connection failure no further request is sent.
"""

import logging
import secrets
from typing import TYPE_CHECKING

from mcp_workspace.toolset._context import WorkspaceContext
from mcp_workspace.toolset._github_common import (
    allowlist_for,
    github_read_error,
    issue_manager,
    repo_full_name,
    tool_error,
)
from mcp_workspace.toolset._github_write_helpers import check_body_target, save_body

if TYPE_CHECKING:
    # Type-only: does not execute, so PyGithub stays off the startup import path
    from mcp_workspace.github_operations.issues import IssueManager
    from mcp_workspace.github_operations.issues.graphql_reads import IssueLinks
    from mcp_workspace.github_operations.issues.types import IssueData

logger = logging.getLogger(__name__)


def view_issue(  # pylint: disable=too-many-arguments,too-many-locals
    ctx: WorkspaceContext,
    number: int,
    *,
    include_comments: bool,
    max_lines: int,
    reference_name: str | None,
    include_linked_branches: bool,
    body_file: str | None,
) -> str:
    """Body of github_issue_view.

    Args:
        ctx: Context holding the project directory and reference projects.
        number: Issue number to view.
        include_comments: Include the issue's comments.
        max_lines: Maximum output lines.
        reference_name: Optional reference project name.
        include_linked_branches: Render the "Linked branches" line.
        body_file: Workspace path to write the raw body to, or None.

    Returns:
        Formatted issue detail text, or error message string.
    """
    # Lazy imports: keep PyGithub off the server startup import path
    from mcp_workspace.github_operations._client import enable_connection_stop
    from mcp_workspace.github_operations.formatters import format_issue_view
    from mcp_workspace.github_operations.issues import graphql_reads
    from mcp_workspace.github_operations.issues.cache_links import (
        update_cached_issue,
    )

    try:
        # Checked before any GitHub call, so a refused path costs no request
        target = check_body_target(ctx, body_file) if body_file is not None else None
        manager = issue_manager(ctx, reference_name)
        try:
            # pylint: disable-next=protected-access
            stop = enable_connection_stop(manager._github_client)
            baseline = _cache_baseline(manager)
            issue, comments = manager.get_issue_for_view(number, include_comments)
        except Exception as e:  # pylint: disable=broad-exception-caught
            return github_read_error(e, manager, number)
        # After a connection failure (even a swallowed one) nothing more is sent
        links = (
            graphql_reads.IssueLinks()
            if stop.failed
            else graphql_reads.query_issue_links(manager, number)
        )
        issue_prs = links.issue_prs
        # Another repo's PR has no association, so it forces the allowlist read
        pr_associations = [pr.association for pr in issue_prs.prs] if issue_prs else []
        trusted = allowlist_for(
            [issue.get("author_association")]
            + [c["author_association"] for c in comments]
            + pr_associations
        )
        blocked_by, blocking = _dependency_texts(manager, issue, links)
        # Written only after every fetch, so an API error leaves no file behind
        body_note = save_body(*target, issue["body"]) if target else None
        text = format_issue_view(
            issue,
            comments,
            max_lines,
            trusted=trusted,
            fence_id=secrets.token_hex(8),
            linked_branches=(
                links.linked_branches if include_linked_branches else None
            ),
            include_linked_branches=include_linked_branches,
            body_note=body_note,
            issue_prs=issue_prs,
            blocked_by=blocked_by,
            blocking=blocking,
        )
        # A swallowed failure in the base-branch trust lookup leaves an empty
        # base branch in the issue, which must not reach the cache
        if not stop.failed and baseline is not None:
            update_cached_issue(manager.repo_identifier, issue, baseline)
        return text
    except Exception as e:
        return tool_error(e)


def _dependency_texts(
    manager: "IssueManager", issue: "IssueData", links: "IssueLinks"
) -> tuple[str | None, str | None]:
    """Values of the Blocked by / Blocking lines; None omits a line.

    A line is shown only when the issue payload's total is positive. The
    repository is resolved only then; it is cached on the manager, so this
    costs no request.

    Args:
        manager: Manager the issue was read with.
        issue: The issue being viewed.
        links: The issue's links from ``query_issue_links``.

    Returns:
        (blocked_by_text, blocking_text).
    """
    # Lazy import: keeps PyGithub off the server startup import path
    from mcp_workspace.github_operations.formatters import format_dependency_text

    pairs = [
        (links.blocked_by, issue.get("blocked_by_total")),
        (links.blocking, issue.get("blocking_total")),
    ]
    if not any(total and total > 0 for _, total in pairs):
        return None, None
    repo = repo_full_name(manager) or manager.repo_identifier.full_name
    texts = [
        (
            format_dependency_text(refs, total, repo, skipped=links.rate_limited)
            if total and total > 0
            else None
        )
        for refs, total in pairs
    ]
    return texts[0], texts[1]


def _cache_baseline(manager: "IssueManager") -> "dict[str, IssueData] | None":
    """read_cached_issues for the manager's repository; None on any failure.

    Args:
        manager: Manager whose repository's cache is read.

    Returns:
        The cached entries as on disk before the load, or None.
    """
    # Lazy import: keeps PyGithub off the server startup import path
    from mcp_workspace.github_operations.issues.cache_links import read_cached_issues

    try:
        return read_cached_issues(manager.repo_identifier)
    except Exception:  # pylint: disable=broad-exception-caught  # never fail a view
        logger.debug("Cache baseline read failed", exc_info=True)
        return None
