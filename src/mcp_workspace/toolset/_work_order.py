"""Work-order rows of ``github_subissue_list(order="work")``.

Builds the dependency graph from the sub-issue rows and their blockers, ranks
it with the pure ``workflows.work_order`` algorithm and renders the rows.
Fetching and trust stay with the caller.
"""

from typing import TYPE_CHECKING

from mcp_workspace.workflows.work_order import critical_chain, rank_work

if TYPE_CHECKING:
    # Type-only: does not execute, so PyGithub stays off the startup import path
    from mcp_workspace.github_operations.issues.graphql_reads import SubIssueRow

IssueKey = tuple[str, int]
"""(lowercased "owner/repo", number): a row's repo and a blocker ref's repo
name match regardless of case."""

WORK_ORDER_FETCH = 100
"""Sub-issues fetched in work mode, so the ranking sees the whole epic."""


def work_order_rows(
    rows: "list[SubIssueRow]",
    prefixes: list[str],
    max_results: int,
    base: str,
) -> str:
    """Render the sub-issues in work order.

    Open rows come first in rank order, as
    ``#N  open  [blocked by …] [blocks N] [path P] [critical] [cycle]  <prefix>title``;
    closed rows follow in epic order. ``max_results`` cuts the rows only, so
    closed rows go first. A ``critical path:`` line follows the rows when a
    chain exists.

    Args:
        rows: Sub-issues as returned by ``list_sub_issue_rows``.
        prefixes: Trust prefix of each row, in the order of ``rows``.
        max_results: Maximum number of rows.
        base: "owner/repo" the tool reads; refs in it render as ``#N``.

    Returns:
        The newline-joined rows and trailing lines.
    """
    # Lazy imports: keep PyGithub off the server startup import path
    from mcp_workspace.github_operations.formatters import (
        format_blocked_marker,
        format_dependency_ref,
    )
    from mcp_workspace.github_operations.issues.types import DependencyRef

    keys: list[IssueKey] = [(row.repo.lower(), row.number) for row in rows]

    # First occurrence wins, matching rank_work's deduplication
    first: dict[IssueKey, int] = {}
    for i, key in enumerate(keys):
        first.setdefault(key, i)
    is_open = {key: rows[i].state == "open" for key, i in first.items()}

    edges: list[tuple[IssueKey, IssueKey]] = []
    extra: list[IssueKey] = []
    for i in first.values():
        row = rows[i]
        # Blockers count only while the summary reports open ones
        if row.state != "open" or row.blocked_by_open <= 0:
            continue
        extra.append(keys[i])
        for ref in row.blockers or []:
            blocker = (ref.repo_full_name.lower(), ref.number)
            edges.append((blocker, keys[i]))
            is_open.setdefault(blocker, ref.state == "open")

    ranks = rank_work(keys, edges, is_open.__getitem__, extra_blocked=extra)
    chain = critical_chain(keys, edges, is_open.__getitem__)

    lines: list[str] = []
    for rank in ranks:
        i = first[rank.key]
        row = rows[i]
        parts: list[str] = []
        if row.blocked_by_open > 0:
            parts.append(format_blocked_marker(row.blocked_by_open, row.blockers, base))
        if rank.blocks_count > 0:
            parts += [f"[blocks {rank.blocks_count}]", f"[path {rank.path:g}]"]
        if rank.on_critical_path:
            parts.append("[critical]")
        if rank.in_cycle:
            parts.append("[cycle]")
        markers = " ".join(parts)
        lines.append(
            f"#{row.number}  open  {markers + '  ' if markers else ''}"
            f"{prefixes[i]}{row.title}"
        )
    lines += [
        f"#{rows[i].number}  {rows[i].state}  {prefixes[i]}{rows[i].title}"
        for i in first.values()
        if rows[i].state != "open"
    ]

    lines = lines[: max(0, max_results)]
    if chain:
        labels = [
            format_dependency_ref(
                DependencyRef(
                    rows[first[key]].repo,
                    rows[first[key]].number,
                    rows[first[key]].state,
                ),
                base,
            )
            for key in chain
        ]
        lines.append("critical path: " + " → ".join(labels))
    return "\n".join(lines)
