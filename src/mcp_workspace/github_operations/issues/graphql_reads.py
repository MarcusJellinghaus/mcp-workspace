"""Combined GraphQL reads for the issue tools.

Each query fetches in one request what would otherwise take one REST or
GraphQL request per part. Requests go through ``requestJsonAndCheck`` rather
than ``graphql_query``, because the latter raises on any ``errors`` key and a
partial answer must still yield its readable parts. Every part is parsed on
its own: a null part becomes ``None`` ("unknown (lookup failed)"), and an
answer without ``data`` leaves every part ``None``.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, NamedTuple

from .._diagnostics import format_rate_limit_error
from ..caching.errors import graphql_rate_limit_error
from .issue_prs import IssuePRs, _only_issue_not_found, _parse
from .types import DependencyRef

if TYPE_CHECKING:
    from ..base_manager import BaseGitHubManager

logger = logging.getLogger(__name__)

__all__ = ["IssueLinks", "query_issue_links"]


class IssueLinks(NamedTuple):
    """An issue's PRs, linked branches and blockers; None = lookup failed."""

    issue_prs: IssuePRs | None = None
    linked_branches: list[str] | None = None
    blocked_by: list[DependencyRef] | None = None
    blocking: list[DependencyRef] | None = None
    rate_limited: bool = False


_DEPENDENCY_NODES = "nodes { number state repository { nameWithOwner } }"
_DEPENDENCY_ORDER = "orderBy: {field: DEPENDENCY_ADDED_AT, direction: ASC}"

_ISSUE_LINKS_QUERY = f"""
query($owner: String!, $repo: String!, $issueNumber: Int!) {{
  repository(owner: $owner, name: $repo) {{
    issue(number: $issueNumber) {{
      closed
      stateReason
      closedByPullRequestsReferences(first: 100, includeClosedPrs: true) {{
        nodes {{
          number
          state
          isDraft
          baseRefName
          repository {{ nameWithOwner }}
          author {{ __typename login }}
          authorAssociation
          createdAt
          mergedAt
          closedAt
        }}
      }}
      timelineItems(itemTypes: [CLOSED_EVENT], last: 1) {{
        nodes {{
          ... on ClosedEvent {{
            closer {{
              __typename
              ... on PullRequest {{ number repository {{ nameWithOwner }} }}
              ... on Commit {{ abbreviatedOid repository {{ nameWithOwner }} }}
            }}
          }}
        }}
      }}
      linkedBranches(first: 100) {{ nodes {{ ref {{ name }} }} }}
      blockedBy(first: 100, {_DEPENDENCY_ORDER}) {{ {_DEPENDENCY_NODES} }}
      blocking(first: 100, {_DEPENDENCY_ORDER}) {{ {_DEPENDENCY_NODES} }}
    }}
  }}
}}
"""


def _post_graphql(
    manager: BaseGitHubManager, query: str, variables: dict[str, Any]
) -> dict[str, Any]:
    """Return the answer body of a POST via requestJsonAndCheck.

    ``requestJsonAndCheck`` does not raise on an ``errors`` key, so a partial
    answer keeps its data.
    """
    requester = manager._github_client._Github__requester  # type: ignore[attr-defined]  # pylint: disable=protected-access  # no public GraphQL API in PyGithub
    _, result = requester.requestJsonAndCheck(
        "POST",
        requester.graphql_url,
        input={"query": query, "variables": variables},
    )
    return result if isinstance(result, dict) else {}


def _nodes(connection: Any) -> list[dict[str, Any]]:
    """Return the non-null nodes of a GraphQL connection."""
    nodes = connection.get("nodes") or []
    return [node for node in nodes if isinstance(node, dict)]


def _dependency_refs(connection: Any) -> list[DependencyRef] | None:
    """Return the refs of a blockedBy/blocking connection; None when it is null."""
    if not isinstance(connection, dict):
        return None
    refs: list[DependencyRef] = []
    for node in _nodes(connection):
        name = (node.get("repository") or {}).get("nameWithOwner")
        if not name or node.get("number") is None:
            continue
        refs.append(
            DependencyRef(name, int(node["number"]), str(node.get("state")).lower())
        )
    return refs


def _branch_names(connection: Any) -> list[str] | None:
    """Return the names of an issue's linked branches; None when the list is null."""
    if not isinstance(connection, dict):
        return None
    names: list[str] = []
    for node in _nodes(connection):
        name = (node.get("ref") or {}).get("name")
        if name:
            names.append(str(name))
    return names


def query_issue_links(manager: BaseGitHubManager, issue_number: int) -> IssueLinks:
    """One GraphQL request for PRs, closer, linked branches and both blocker directions.

    Args:
        manager: Manager providing repository access and the GitHub client.
        issue_number: Issue to look up.

    Returns:
        IssueLinks with every readable part filled. ``IssueLinks()`` when the
        request failed or the answer has no data; ``issue_prs == IssuePRs()``
        with the other parts None when the number is not an issue (e.g. a PR
        number); ``rate_limited=True`` on a rate limit. Never raises.
    """
    try:
        repo = manager._get_repository()  # pylint: disable=protected-access
        if repo is None:
            return IssueLinks()
        this_repo = repo.full_name
        variables = {
            "owner": repo.owner.login,
            "repo": repo.name,
            "issueNumber": issue_number,
        }
        result = _post_graphql(manager, _ISSUE_LINKS_QUERY, variables)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        logger.debug(
            "Issue links lookup failed for issue #%s", issue_number, exc_info=True
        )
        return IssueLinks(rate_limited=format_rate_limit_error(exc) is not None)
    if graphql_rate_limit_error(result) is not None:
        return IssueLinks(rate_limited=True)
    try:
        return _links_from_result(result, this_repo)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug(
            "Issue links answer unreadable for issue #%s", issue_number, exc_info=True
        )
        return IssueLinks()


def _links_from_result(result: dict[str, Any], this_repo: str) -> IssueLinks:
    """Return the IssueLinks of a ``_ISSUE_LINKS_QUERY`` answer."""
    repository = (result.get("data") or {}).get("repository")
    if not isinstance(repository, dict):
        return IssueLinks()
    issue = repository.get("issue")
    if not isinstance(issue, dict):
        # GitHub reports a PR number as a null issue, with or without error.
        if _only_issue_not_found(result.get("errors") or []):
            return IssueLinks(issue_prs=IssuePRs())
        return IssueLinks()
    return IssueLinks(
        issue_prs=_parse(issue, this_repo),
        linked_branches=_branch_names(issue.get("linkedBranches")),
        blocked_by=_dependency_refs(issue.get("blockedBy")),
        blocking=_dependency_refs(issue.get("blocking")),
    )
