"""Work-order rows of ``github_subissue_list(order="work")``.

Builds the dependency graph from the sub-issues and their blocker lookups,
ranks it with the pure ``workflows.work_order`` algorithm and renders the
rows. Fetching and trust stay with the caller.
"""

import logging
from typing import TYPE_CHECKING, Any

from mcp_workspace.toolset._github_common import blocker_lookups, repo_full_name
from mcp_workspace.workflows.work_order import critical_chain, rank_work

if TYPE_CHECKING:
    # Type-only: does not execute, so PyGithub stays off the startup import path
    from mcp_workspace.github_operations.issues import IssueManager

logger = logging.getLogger(__name__)

IssueKey = tuple[str, int]
"""(lowercased "owner/repo", number): a child's repository_url and a
blocker ref's repo name match regardless of case."""

WORK_ORDER_FETCH = 100
"""Children fetched in work mode, so the ranking sees the whole epic."""


def _child_repo(child: Any, base: str) -> str:
    """Return the child's "owner/repo", case preserved; ``base`` when unreadable."""
    # Lazy import: keeps PyGithub off the server startup import path
    from mcp_workspace.github_operations.base_manager import (
        repo_full_name_from_api_url,
    )

    try:
        # repository_url, not .repository: the latter is a lazy GET
        return repo_full_name_from_api_url(child.repository_url)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("Reading repository_url failed", exc_info=True)
        return base


def work_order_rows(
    manager: "IssueManager",
    children: list[Any],
    prefixes: list[str],
    max_results: int,
) -> str:
    """Render the sub-issues in work order.

    Open rows come first in rank order, as
    ``#N  open  [blocked by …] [blocks N] [path P] [critical] [cycle]  <prefix>title``;
    closed rows follow in epic order. ``max_results`` cuts the rows only, so
    closed rows go first. A ``critical path:`` line and a
    ``degraded (rate limit)`` line follow the rows when they apply.

    Args:
        manager: Manager the sub-issues were read with.
        children: Sub-issues as returned by ``list_sub_issues``.
        prefixes: Trust prefix of each child, in the order of ``children``.
        max_results: Maximum number of rows.

    Returns:
        The newline-joined rows and trailing lines.
    """
    # Lazy imports: keep PyGithub off the server startup import path
    from mcp_workspace.github_operations.formatters import (
        format_blocked_marker,
        format_dependency_ref,
    )
    from mcp_workspace.github_operations.issues.types import DependencyRef

    lookups, rate_limited = blocker_lookups(manager, children)
    base = repo_full_name(manager) or manager.repo_identifier.full_name
    repos = [_child_repo(c, base) for c in children]
    keys: list[IssueKey] = [
        (repo.lower(), c.number) for repo, c in zip(repos, children, strict=True)
    ]

    # First occurrence wins, matching rank_work's deduplication
    first: dict[IssueKey, int] = {}
    for i, key in enumerate(keys):
        first.setdefault(key, i)
    is_open = {key: children[i].state == "open" for key, i in first.items()}

    edges: list[tuple[IssueKey, IssueKey]] = []
    extra: list[IssueKey] = []
    for i in first.values():
        if children[i].state != "open":
            continue
        lookup = lookups[i]
        if lookup.open_count > 0:
            extra.append(keys[i])
        for ref in lookup.refs or []:
            blocker = (ref.repo_full_name.lower(), ref.number)
            edges.append((blocker, keys[i]))
            is_open.setdefault(blocker, ref.state == "open")

    ranks = rank_work(keys, edges, is_open.__getitem__, extra_blocked=extra)
    chain = critical_chain(keys, edges, is_open.__getitem__)

    rows: list[str] = []
    for rank in ranks:
        i = first[rank.key]
        child, lookup = children[i], lookups[i]
        parts: list[str] = []
        if lookup.open_count > 0:
            parts.append(format_blocked_marker(lookup.open_count, lookup.refs, base))
        if rank.blocks_count > 0:
            parts += [f"[blocks {rank.blocks_count}]", f"[path {rank.path:g}]"]
        if rank.on_critical_path:
            parts.append("[critical]")
        if rank.in_cycle:
            parts.append("[cycle]")
        markers = " ".join(parts)
        rows.append(
            f"#{child.number}  open  {markers + '  ' if markers else ''}"
            f"{prefixes[i]}{child.title}"
        )
    rows += [
        f"#{children[i].number}  {children[i].state}  {prefixes[i]}{children[i].title}"
        for i in first.values()
        if children[i].state != "open"
    ]

    lines = rows[: max(0, max_results)]
    if chain:
        labels = [
            format_dependency_ref(
                DependencyRef(
                    repos[first[key]],
                    children[first[key]].number,
                    children[first[key]].state,
                ),
                base,
            )
            for key in chain
        ]
        lines.append("critical path: " + " → ".join(labels))
    if rate_limited:
        lines.append("degraded (rate limit)")
    return "\n".join(lines)
