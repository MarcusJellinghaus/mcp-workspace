"""Repository-aware branch candidates of an issue.

One GraphQL request returns the target repository's node id, the issue's
linked branches with the repository each ref lives in, and the open closing
PRs with their head branch and head repository. The parser keeps whatever is
readable: an unreadable node is named in ``unreadable`` instead of failing
the whole lookup, so the caller decides whether a gap matters.
"""

from __future__ import annotations

from typing import Any, NamedTuple

__all__ = [
    "ISSUE_BRANCH_CANDIDATES_QUERY",
    "ClosingPRNode",
    "IssueBranchCandidates",
    "LinkedBranchNode",
    "parse_issue_branch_candidates",
]


class LinkedBranchNode(NamedTuple):
    """One linked branch of an issue."""

    name: str | None  # None: ref is null (branch deleted)
    repository_id: str | None  # Ref.repository.id


class ClosingPRNode(NamedTuple):
    """One open pull request that would close the issue."""

    number: int
    state: str  # "OPEN" | "MERGED" | "CLOSED"
    head_ref_name: str
    head_exists: bool  # headRef non-null
    head_repository_id: str | None  # None: deleted fork


class IssueBranchCandidates(NamedTuple):
    """An issue's linked branches and closing PRs, with repository node ids."""

    repository_id: str  # target repository node id
    linked: tuple[LinkedBranchNode, ...]
    closing_prs: tuple[ClosingPRNode, ...]
    unreadable: tuple[str, ...]  # e.g. "linked branch 2", "closing PRs"
    # The linkedBranches connection itself was unreadable: a closing PR must
    # not stand in for a linked branch that may exist.
    linked_unreadable: bool = False


ISSUE_BRANCH_CANDIDATES_QUERY = """
query($owner: String!, $repo: String!, $issueNumber: Int!) {
  repository(owner: $owner, name: $repo) {
    id
    issue(number: $issueNumber) {
      linkedBranches(first: 100) { nodes { ref { name repository { id } } } }
      closedByPullRequestsReferences(first: 100, includeClosedPrs: false) {
        nodes { number state headRefName headRef { name } headRepository { id } }
      }
    }
  }
}
"""


def _nodes(issue: dict[str, Any], key: str) -> list[Any] | None:
    """Return the ``nodes`` list of a connection, None when unreadable.

    A null, missing or non-dict connection, or one without a ``nodes`` list,
    is unreadable: it may hide candidates, so it is never read as empty.
    """
    connection = issue.get(key)
    if not isinstance(connection, dict):
        return None
    nodes = connection.get("nodes")
    return nodes if isinstance(nodes, list) else None


def _object_id(value: Any) -> str | None:
    """Return ``value["id"]`` when ``value`` is a dict with a string id."""
    if not isinstance(value, dict):
        return None
    node_id = value.get("id")
    return node_id if isinstance(node_id, str) else None


def _linked_branch(node: Any) -> LinkedBranchNode | None:
    """Parse a linkedBranches node.

    Returns:
        The branch (``name=None`` for a null ref), or None when unreadable.
    """
    if not isinstance(node, dict):
        return None
    ref = node.get("ref")
    if ref is None:
        return LinkedBranchNode(name=None, repository_id=None)
    if not isinstance(ref, dict):
        return None
    name = ref.get("name")
    if not isinstance(name, str):
        return None
    return LinkedBranchNode(name=name, repository_id=_object_id(ref.get("repository")))


def _closing_pr(node: Any) -> ClosingPRNode | None:
    """Parse a closedByPullRequestsReferences node.

    Returns:
        The PR, or None when ``number``, ``state`` or ``headRefName`` is
        missing or mistyped.
    """
    if not isinstance(node, dict):
        return None
    number = node.get("number")
    state = node.get("state")
    head_ref_name = node.get("headRefName")
    if (
        not isinstance(number, int)
        or isinstance(number, bool)
        or not isinstance(state, str)
        or not isinstance(head_ref_name, str)
    ):
        return None
    return ClosingPRNode(
        number=number,
        state=state,
        head_ref_name=head_ref_name,
        head_exists=node.get("headRef") is not None,
        head_repository_id=_object_id(node.get("headRepository")),
    )


def parse_issue_branch_candidates(
    repository_id: str, issue: dict[str, Any]
) -> IssueBranchCandidates:
    """Build IssueBranchCandidates from the ``repository.issue`` node.

    Args:
        repository_id: Node id of the queried repository.
        issue: The ``repository.issue`` node of ``ISSUE_BRANCH_CANDIDATES_QUERY``.

    Returns:
        The readable linked branches and closing PRs; every unreadable node
        is listed in ``unreadable`` by kind and 1-based position, an
        unreadable connection as ``"linked branches"`` / ``"closing PRs"``
        (the former also sets ``linked_unreadable``). Never raises on a
        readable ``issue`` dict.
    """
    unreadable: list[str] = []

    linked: list[LinkedBranchNode] = []
    linked_nodes = _nodes(issue, "linkedBranches")
    if linked_nodes is None:
        unreadable.append("linked branches")
    for index, node in enumerate(linked_nodes or [], start=1):
        branch = _linked_branch(node)
        if branch is None:
            unreadable.append(f"linked branch {index}")
        else:
            linked.append(branch)

    closing_prs: list[ClosingPRNode] = []
    pr_nodes = _nodes(issue, "closedByPullRequestsReferences")
    if pr_nodes is None:
        unreadable.append("closing PRs")
    for index, node in enumerate(pr_nodes or [], start=1):
        pr = _closing_pr(node)
        if pr is None:
            unreadable.append(f"closing PR {index}")
        else:
            closing_prs.append(pr)

    return IssueBranchCandidates(
        repository_id=repository_id,
        linked=tuple(linked),
        closing_prs=tuple(closing_prs),
        unreadable=tuple(unreadable),
        linked_unreadable=linked_nodes is None,
    )
