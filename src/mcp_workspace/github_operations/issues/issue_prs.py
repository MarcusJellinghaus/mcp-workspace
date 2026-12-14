"""Look up an issue's pull requests and how it was closed.

One GraphQL request returns the PRs linked to the issue as closing it (open,
merged and closed) and the closer of its last ClosedEvent. The request goes
through ``requestJsonAndCheck`` rather than ``graphql_query``, because the
latter raises on any ``errors`` key and a partial response (an unreadable
closing PR or closer) must still yield the readable parts.

``IssuePRs()`` means "no data, no line"; ``None`` means "lookup failed".
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, NamedTuple

from ..trust import bot_login, normalize_author_association

if TYPE_CHECKING:
    from ..base_manager import BaseGitHubManager

logger = logging.getLogger(__name__)

__all__ = ["IssuePR", "IssuePRs", "query_issue_prs"]


class IssuePR(NamedTuple):
    """One pull request linked to an issue as closing it.

    created_at / merged_at / closed_at are GraphQL's raw ISO 8601 strings
    with "Z" (e.g. "2026-12-01T10:20:30Z"); merged_at / closed_at are None
    unless the PR is merged / closed, and any of them is None when the
    response lacks the key.
    """

    ref: str  # "#12" or "owner/repo#12"
    state: str  # "open" | "merged" | "closed"
    is_draft: bool
    base: str  # baseRefName
    author: str  # bot_login(...) form, "" for ghost
    association: str | None  # None for a PR in another repo
    created_at: str | None = None
    merged_at: str | None = None
    closed_at: str | None = None


class IssuePRs(NamedTuple):
    """An issue's PRs and how it was closed; IssuePRs() means no data."""

    prs: tuple[IssuePR, ...] = ()
    closed: bool = False
    # Raw GraphQL value: COMPLETED, NOT_PLANNED, DUPLICATE, ...
    state_reason: str | None = None
    # "PR #14", "PR o/r#3", "commit abc1234", "commit o/r@abc1234"
    closer: str | None = None


_ISSUE_PRS_QUERY = """
query($owner: String!, $repo: String!, $issueNumber: Int!) {
  repository(owner: $owner, name: $repo) {
    issue(number: $issueNumber) {
      closed
      stateReason
      closedByPullRequestsReferences(first: 100, includeClosedPrs: true) {
        nodes {
          number
          state
          isDraft
          baseRefName
          repository { nameWithOwner }
          author { __typename login }
          authorAssociation
          createdAt
          mergedAt
          closedAt
        }
      }
      timelineItems(itemTypes: [CLOSED_EVENT], last: 1) {
        nodes {
          ... on ClosedEvent {
            closer {
              __typename
              ... on PullRequest { number repository { nameWithOwner } }
              ... on Commit { abbreviatedOid repository { nameWithOwner } }
            }
          }
        }
      }
    }
  }
}
"""


def _other_repo(name: str, this_repo: str) -> str | None:
    """Return ``name`` when it is not this repo (case-insensitive), else None."""
    return name if name.lower() != this_repo.lower() else None


def _parse_closer(issue: dict[str, Any], this_repo: str) -> str | None:
    """Return the short reference of the last ClosedEvent's closer, or None."""
    nodes = (issue.get("timelineItems") or {}).get("nodes") or []
    if not nodes:
        return None
    closer = (nodes[-1] or {}).get("closer") or {}
    name = (closer.get("repository") or {}).get("nameWithOwner")
    if not name:
        return None
    other = _other_repo(name, this_repo)
    typename = closer.get("__typename")
    if typename == "PullRequest":
        return f"PR {other}#{closer['number']}" if other else f"PR #{closer['number']}"
    if typename == "Commit":
        sha = str(closer.get("abbreviatedOid") or "")[:7]
        if not sha:
            return None
        return f"commit {other}@{sha}" if other else f"commit {sha}"
    return None


def _parse(issue: dict[str, Any], this_repo: str) -> IssuePRs:
    """Build IssuePRs from a GraphQL issue node.

    Args:
        issue: The ``repository.issue`` node of ``_ISSUE_PRS_QUERY``.
        this_repo: ``owner/name`` of the queried repository.

    Returns:
        This repo's PRs by number, then other repos' PRs by name and number;
        PR nodes without a readable repository are skipped. Other repos' PRs
        carry no association, as it is relative to their own repo.
    """
    keyed: list[tuple[tuple[bool, str, int], IssuePR]] = []
    nodes = (issue.get("closedByPullRequestsReferences") or {}).get("nodes") or []
    for node in nodes:
        if not node:
            continue
        name = (node.get("repository") or {}).get("nameWithOwner")
        if not name:
            continue
        other = _other_repo(name, this_repo)
        number = int(node["number"])
        author = node.get("author") or {}
        pr = IssuePR(
            ref=f"{other}#{number}" if other else f"#{number}",
            state=str(node["state"]).lower(),
            is_draft=bool(node.get("isDraft")),
            base=str(node.get("baseRefName") or ""),
            author=bot_login(author.get("login") or "", author.get("__typename")),
            association=(
                None
                if other
                else normalize_author_association(node.get("authorAssociation"))
            ),
            created_at=node.get("createdAt"),
            merged_at=node.get("mergedAt"),
            closed_at=node.get("closedAt"),
        )
        keyed.append(((other is not None, (other or "").lower(), number), pr))
    keyed.sort(key=lambda item: item[0])
    return IssuePRs(
        prs=tuple(pr for _, pr in keyed),
        closed=bool(issue.get("closed")),
        state_reason=issue.get("stateReason"),
        closer=_parse_closer(issue, this_repo),
    )


def _only_issue_not_found(errors: list[Any]) -> bool:
    """Return True when every error is NOT_FOUND at ``repository.issue``."""
    return all(
        isinstance(error, dict)
        and error.get("type") == "NOT_FOUND"
        and error.get("path") == ["repository", "issue"]
        for error in errors
    )


def query_issue_prs(manager: BaseGitHubManager, issue_number: int) -> IssuePRs | None:
    """Return an issue's PRs and how it was closed.

    Args:
        manager: Manager providing repository access and the GitHub client.
        issue_number: Issue to look up.

    Returns:
        IssuePRs on success (``IssuePRs()`` when the number is not an issue,
        e.g. a PR number), or None when the lookup failed. Never raises.
    """
    try:
        repo = manager._get_repository()  # pylint: disable=protected-access
        if repo is None:
            return None
        requester = manager._github_client._Github__requester  # type: ignore[attr-defined]  # pylint: disable=protected-access  # no public GraphQL API in PyGithub
        variables = {
            "owner": repo.owner.login,
            "repo": repo.name,
            "issueNumber": issue_number,
        }
        _, result = requester.requestJsonAndCheck(
            "POST",
            requester.graphql_url,
            input={"query": _ISSUE_PRS_QUERY, "variables": variables},
        )
        repository = (result.get("data") or {}).get("repository")
        if repository is None:
            return None
        issue = repository.get("issue")
        if issue is None:
            # GitHub reports a PR number as a null issue, with or without error.
            if _only_issue_not_found(result.get("errors") or []):
                return IssuePRs()
            return None
        return _parse(issue, repo.full_name)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug(
            "Issue PR lookup failed for issue #%s", issue_number, exc_info=True
        )
        return None
