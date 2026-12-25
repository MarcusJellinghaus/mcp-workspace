"""Branch naming utilities for GitHub issues."""

import re
from typing import Any, TypedDict


class BranchCreationResult(TypedDict):
    """TypedDict for branch creation result.

    Represents the result of a branch creation operation with all relevant fields.
    """

    success: bool
    branch_name: str
    error: str | None
    existing_branches: list[str]


def branch_belongs_to_issue(branch: str, issue_number: int) -> bool:
    """Tell whether a branch name belongs to an issue.

    Args:
        branch: Branch name, e.g. ``"feature/1994-x"``.
        issue_number: The issue number.

    Returns:
        True when the name starts with ``"<N>-"``/``"<N>_"``, optionally
        after a ``"prefix/"``.
    """
    return re.search(r"(^|/)" + str(issue_number) + r"[-_]", branch) is not None


def _same_repo(item: Any, this_repo: str) -> bool:
    """Tell whether a GraphQL PR item comes from ``this_repo``.

    Args:
        item: A PR object with ``repository { nameWithOwner }``.
        this_repo: ``owner/name`` to compare with, case-insensitively.

    Returns:
        False when the item has no readable repository.
    """
    repository = item.get("repository") if isinstance(item, dict) else None
    name = repository.get("nameWithOwner") if isinstance(repository, dict) else None
    return isinstance(name, str) and name.lower() == this_repo.lower()


def issue_timeline_prs(
    issue_data: dict[str, Any], issue_number: int, this_repo: str
) -> list[dict[str, Any]]:
    """Timeline nodes of the PRs that count for the issue.

    Only PRs from ``this_repo`` count: those whose head branch belongs to the
    issue or, if there are none, those that close the issue. A PR that only
    mentions the issue (e.g. an epic PR) is dropped. Missing or null
    connections read as empty; a PR without a readable repository is dropped.

    Args:
        issue_data: The ``issue`` object of the timeline query response.
        issue_number: The issue the PRs must belong to.
        this_repo: ``owner/name`` of the issue's repository.

    Returns:
        Timeline nodes in the shape of ``timelineItems.nodes``.
    """
    nodes = (issue_data.get("timelineItems") or {}).get("nodes") or []
    same_repo: list[dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        if node.get("__typename") != "CrossReferencedEvent":
            continue
        source = node.get("source")
        if not isinstance(source, dict):
            continue
        if "state" not in source or "headRefName" not in source:
            continue
        if _same_repo(source, this_repo):
            same_repo.append(node)

    closing_nodes = (issue_data.get("closedByPullRequestsReferences") or {}).get(
        "nodes"
    ) or []
    closing = {pr.get("number") for pr in closing_nodes if _same_repo(pr, this_repo)}

    by_branch = [
        node
        for node in same_repo
        if isinstance(node["source"]["headRefName"], str)
        and branch_belongs_to_issue(node["source"]["headRefName"], issue_number)
    ]
    return by_branch or [
        node for node in same_repo if node["source"].get("number") in closing
    ]


def generate_branch_name_from_issue(
    issue_number: int, issue_title: str, max_length: int = 200
) -> str:
    """Generate sanitized branch name matching GitHub's native rules.

    Args:
        issue_number: Issue number (e.g., 123)
        issue_title: Raw issue title (e.g., "Add New Feature - Part 1")
        max_length: Max branch name length in characters (default 200)

    Returns:
        Sanitized branch name (e.g., "123-add-new-feature---part-1")
    """
    # Step 1: Protect " - " separator with placeholder (GitHub-specific rule)
    # Use lowercase placeholder to avoid case conversion issues
    PROTECTED_SEPARATOR = "\x00sep\x00"
    sanitized = issue_title.replace(" - ", PROTECTED_SEPARATOR)

    # Step 2: Convert to lowercase
    sanitized = sanitized.lower()

    # Step 3: Replace non-alphanumeric (except dash and placeholder) with dash
    sanitized = re.sub(r"[^a-z0-9-\x00]+", "-", sanitized)

    # Step 4: Collapse multiple consecutive dashes to single dash
    sanitized = re.sub(r"-{2,}", "-", sanitized)

    # Step 5: Restore protected separators as "---"
    sanitized = sanitized.replace(PROTECTED_SEPARATOR, "---")

    # Step 6: Strip leading/trailing dashes
    sanitized = sanitized.strip("-")

    # Step 7: Truncate to max_length if needed
    branch_prefix = f"{issue_number}-"
    # An empty title leaves just the issue number
    full_branch_name = f"{branch_prefix}{sanitized}" if sanitized else str(issue_number)

    if len(full_branch_name) > max_length:
        # Keep issue number prefix and truncate title
        available_for_title = max_length - len(branch_prefix)
        if available_for_title > 0:
            truncated_title = sanitized[:available_for_title].rstrip("-")
            full_branch_name = f"{branch_prefix}{truncated_title}"
        else:
            # If even the prefix is too long, just return the issue number
            full_branch_name = str(issue_number)

    return full_branch_name
