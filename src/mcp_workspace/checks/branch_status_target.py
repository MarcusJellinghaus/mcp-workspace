"""Strict issue or PR → branch resolution for check_branch_status targets.

The branch comes from GitHub. For an issue it is never taken from a branch
name: its one linked branch in the target repository, else its one open closing
PR whose head lives in the target repository; anything else is an error that
lists the candidates. For a pull request number it is the head of that open PR,
which must live in the target repository. Repositories are compared by GraphQL
node id, so a fork PR whose head is ``main`` never resolves to the target's
``main``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mcp_workspace.checks.branch_status_rendering import LinkedBranchStatus
from mcp_workspace.git_operations.branch_queries import (
    extract_issue_number_from_branch,
)
from mcp_workspace.github_operations.caching.errors import (
    GitHubRateLimitError,
    to_rate_limit_error,
)
from mcp_workspace.github_operations.issues import ClosingPRRef, IssueBranchManager
from mcp_workspace.github_operations.issues.issue_branch_candidates import (
    ClosingPRNode,
    IssueBranchCandidates,
    PullRequestCandidate,
)

__all__ = [
    "BranchStatusTarget",
    "TargetResolutionError",
    "resolve_branch_status_target",
    "select_branch",
]


class TargetResolutionError(Exception):
    """No branch can be resolved; the message says why, or lists the candidates."""


def _manager_kwargs(project_dir: Path, repo_url: str | None) -> dict[str, Any]:
    """Return manager constructor kwargs for the target repository."""
    if repo_url is not None:
        return {"repo_url": repo_url}
    return {"project_dir": project_dir}


@dataclass(frozen=True)
class BranchStatusTarget:
    """The resolved branch of an issue or PR, and where to check it."""

    branch: str
    issue_number: int | None  # None: no issue to read
    repo_url: str | None  # None: workspace repository (managers from project_dir)
    remote: bool
    label: str  # "owner/repo#N"
    closing_pr: ClosingPRRef | None = None  # set when resolved via a closing PR
    pull_request: PullRequestCandidate | None = None  # None: not a PR target

    def manager_kwargs(self, project_dir: Path) -> dict[str, Any]:
        """Return ``{"repo_url": …}`` for a reference project, else ``{"project_dir": …}``."""
        return _manager_kwargs(project_dir, self.repo_url)

    def linked_branch_fields(
        self,
    ) -> tuple[LinkedBranchStatus, tuple[str, ...], int | None, ClosingPRRef | None]:
        """Return the report's linked-branch fields as given by the resolution.

        Returns:
            ``(LINKED_VIA_PR, (), N, closing_pr)`` when resolved via a closing
            PR; else ``(NOT_CHECKED, (), None, None)`` for a PR target, even
            with an issue number, and ``(OK, (branch,), N, None)`` otherwise.
        """
        if self.closing_pr is not None:
            return (
                LinkedBranchStatus.LINKED_VIA_PR,
                (),
                self.issue_number,
                self.closing_pr,
            )
        if self.pull_request is not None:
            return LinkedBranchStatus.NOT_CHECKED, (), None, None
        return LinkedBranchStatus.OK, (self.branch,), self.issue_number, None


def _closing_pr_ignore_reason(pr: ClosingPRNode, repository_id: str) -> str | None:
    """Return why a closing PR cannot be the target, or None when it can."""
    if pr.state != "OPEN":
        return pr.state.lower()
    if pr.head_repository_id is None:
        return "deleted fork"
    if pr.head_repository_id != repository_id:
        return "other repository"
    if not pr.head_exists:
        return "branch deleted"
    return None


def select_branch(
    issue_number: int, candidates: IssueBranchCandidates
) -> tuple[str, ClosingPRRef | None]:
    """Pick the issue's branch from its candidates.

    Args:
        issue_number: The issue, for the error messages.
        candidates: The issue's linked branches and closing PRs.

    Returns:
        ``(branch, None)`` for the one linked branch in the target repository,
        else ``(head, ClosingPRRef)`` for the one open closing PR with an
        existing head in the target repository.

    Raises:
        TargetResolutionError: If several candidates qualify, or none does,
            or the linked branches are unreadable and none of them qualifies;
            the message names them, and the ignored ones with their reason.
    """
    ignored = [f"{label} (unreadable)" for label in candidates.unreadable]

    linked: list[str] = []
    for node in candidates.linked:
        if node.name is None:
            ignored.append("linked branch (branch deleted)")
        elif node.repository_id is None:
            ignored.append(f"linked branch '{node.name}' (unreadable)")
        elif node.repository_id != candidates.repository_id:
            ignored.append(f"linked branch '{node.name}' (other repository)")
        else:
            linked.append(node.name)

    if len(linked) == 1:
        return linked[0], None
    if len(linked) > 1:
        names = ", ".join(f"'{name}'" for name in linked)
        raise TargetResolutionError(
            f"Issue #{issue_number} has several linked branches: {names}"
        )
    if candidates.linked_unreadable:
        # A closing PR must not stand in for a linked branch that may exist.
        raise TargetResolutionError(
            f"Issue #{issue_number}: its linked branches could not be read, "
            "so no closing PR is used; ignored: " + "; ".join(ignored)
        )

    prs: list[ClosingPRNode] = []
    for pr in candidates.closing_prs:
        reason = _closing_pr_ignore_reason(pr, candidates.repository_id)
        if reason is None:
            prs.append(pr)
        else:
            ignored.append(f"PR #{pr.number} '{pr.head_ref_name}' ({reason})")

    if len(prs) == 1:
        pr = prs[0]
        return pr.head_ref_name, ClosingPRRef(pr.number, pr.head_ref_name)
    if len(prs) > 1:
        listed = ", ".join(f"#{pr.number} '{pr.head_ref_name}'" for pr in prs)
        raise TargetResolutionError(
            f"Issue #{issue_number} has several open PRs that close it: {listed}"
        )

    message = (
        f"Issue #{issue_number} has no linked branch and no open PR that closes it"
    )
    if ignored:
        message += "; ignored: " + "; ".join(ignored)
    raise TargetResolutionError(message)


def _select_pull_request(
    number: int, candidate: PullRequestCandidate
) -> tuple[int | None, ClosingPRRef | None]:
    """Pick the issue that goes with a requested pull request.

    Args:
        number: The requested PR number, for the error messages.
        candidate: The pull request.

    Returns:
        ``(issue, ClosingPRRef)`` for the one issue the PR closes; else the
        number in the head branch name, or None, and no closing PR.

    Raises:
        TargetResolutionError: If the PR is not open, or its head is not a
            branch of the target repository.
    """
    pr = candidate.pr
    reason = _closing_pr_ignore_reason(pr, candidate.repository_id)
    # The state comes first: a merged PR is reported as merged, not by its head.
    if pr.state != "OPEN":
        raise TargetResolutionError(f"PR #{number} is {reason}")
    if reason is not None:
        raise TargetResolutionError(
            f"PR #{number} '{pr.head_ref_name}' cannot be checked ({reason})"
        )
    if candidate.closing_issue is not None:
        return candidate.closing_issue, ClosingPRRef(number, pr.head_ref_name)
    return extract_issue_number_from_branch(pr.head_ref_name), None


def resolve_branch_status_target(
    project_dir: Path,
    issue_number: int,
    *,
    current_branch: str | None,
    repo_url: str | None = None,
) -> BranchStatusTarget:
    """Resolve the branch of an issue or pull request on GitHub.

    Args:
        project_dir: Workspace directory; builds the managers when
            ``repo_url`` is None.
        issue_number: The issue or pull request whose branch to check.
        current_branch: The workspace's checked-out branch, None if unknown.
        repo_url: Reference-project repository URL, None for the workspace.

    Returns:
        The target; ``remote`` is False only for the workspace repository's
        checked-out branch.

    Raises:
        GitHubRateLimitError: If GitHub reports a rate limit.
        TargetResolutionError: If the lookup fails, no single branch of the
            issue qualifies, or the pull request cannot be checked.
    """
    try:
        manager = IssueBranchManager(**_manager_kwargs(project_dir, repo_url))
        candidates = manager.get_issue_branch_candidates(issue_number)
        label = f"{manager.repo_identifier.full_name}#{issue_number}"
    except GitHubRateLimitError:
        raise
    except Exception as exc:  # pylint: disable=broad-exception-caught
        if (rate_limit := to_rate_limit_error(exc)) is not None:
            raise rate_limit from exc
        raise TargetResolutionError(
            f"could not resolve #{issue_number}: {exc}"
        ) from exc

    pull_request: PullRequestCandidate | None = None
    target_issue: int | None = issue_number
    if isinstance(candidates, PullRequestCandidate):
        pull_request = candidates
        branch = candidates.pr.head_ref_name
        target_issue, closing_pr = _select_pull_request(issue_number, candidates)
    else:
        branch, closing_pr = select_branch(issue_number, candidates)
    return BranchStatusTarget(
        branch=branch,
        issue_number=target_issue,
        repo_url=repo_url,
        remote=repo_url is not None or branch != current_branch,
        label=label,
        closing_pr=closing_pr,
        pull_request=pull_request,
    )
