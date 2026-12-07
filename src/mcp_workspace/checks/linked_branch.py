"""Public linked-branch check for an explicit issue number.

Same semantics as ``check_branch_status`` called without ``issue``: the data
is name-only, so closing PRs are matched by head branch name and may include
merged and fork PRs. The repository-aware ``issue=N`` path can differ.
"""

import logging
from dataclasses import dataclass

from mcp_workspace.checks.branch_status_rendering import LinkedBranchStatus
from mcp_workspace.github_operations.issues import ClosingPRRef, IssueBranchManager

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LinkedBranchCheck:
    """Result of :func:`check_linked_branch`.

    Attributes:
        state: The linked-branch state.
        linked_branches: Branch names linked to the issue.
        closing_prs: All open PRs that would close the issue.
        matching_closing_pr: First closing PR headed by the checked branch.
        closing_pr_candidate: Closing PR behind a LINKED_VIA_PR or a
            single-PR MISMATCH state; otherwise None.
    """

    state: LinkedBranchStatus
    linked_branches: tuple[str, ...]
    closing_prs: tuple[ClosingPRRef, ...]
    matching_closing_pr: ClosingPRRef | None
    closing_pr_candidate: ClosingPRRef | None


_UNKNOWN = LinkedBranchCheck(LinkedBranchStatus.UNKNOWN, (), (), None, None)


def check_linked_branch(
    manager: IssueBranchManager, issue_number: int, branch_name: str
) -> LinkedBranchCheck:
    """Compare an issue's linked branches and closing PRs against a branch.

    A linked branch (``linkedBranches``) always wins over a closing PR, even
    if stale or ambiguous: closing PRs decide the state only when no branch
    is linked. Then an open PR that would close the issue (``Closes #N``)
    and whose head is ``branch_name`` counts as a valid link.

    ``closing_pr_candidate`` is set only for LINKED_VIA_PR and for a MISMATCH
    sourced from exactly one non-matching closing PR. ``matching_closing_pr``
    is the first closing PR headed by ``branch_name``, independent of the
    state.

    Never raises: a failed or raising lookup yields UNKNOWN with empty
    tuples and None PR fields. Never returns NOT_CHECKED.

    Args:
        manager: Manager used for the linked-branch lookup.
        issue_number: The issue to check.
        branch_name: The branch expected to be linked.

    Returns:
        The linked-branch check result.
    """
    try:
        result = manager.get_linked_branch_and_closing_prs_or_none(issue_number)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("Linked branch lookup failed", exc_info=True)
        result = None

    if result is None:
        return _UNKNOWN
    branches, prs = result
    matching = next((pr for pr in prs if pr.head_ref_name == branch_name), None)

    candidate: ClosingPRRef | None = None
    if len(branches) > 1:
        state = LinkedBranchStatus.AMBIGUOUS
    elif branches:
        state = (
            LinkedBranchStatus.OK
            if branches[0] == branch_name
            else LinkedBranchStatus.MISMATCH
        )
    elif matching is not None:
        state = LinkedBranchStatus.LINKED_VIA_PR
        candidate = matching
    elif not prs:
        state = LinkedBranchStatus.NOT_LINKED
    else:
        state = LinkedBranchStatus.MISMATCH
        candidate = prs[0] if len(prs) == 1 else None

    return LinkedBranchCheck(state, tuple(branches), tuple(prs), matching, candidate)
