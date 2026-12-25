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
from ..trust import bot_login, normalize_author_association
from .branch_naming import branch_belongs_to_issue
from .issue_prs import IssuePRs, _only_issue_not_found, _parse
from .types import DependencyRef

if TYPE_CHECKING:
    from ..base_manager import BaseGitHubManager

logger = logging.getLogger(__name__)

__all__ = [
    "IssueLinks",
    "SubIssueRow",
    "query_issue_links",
    "query_sub_issue_rows",
]


class IssueLinks(NamedTuple):
    """An issue's PRs, linked branches and blockers; None = lookup failed."""

    issue_prs: IssuePRs | None = None
    linked_branches: list[str] | None = None
    blocked_by: list[DependencyRef] | None = None
    blocking: list[DependencyRef] | None = None
    rate_limited: bool = False


class SubIssueRow(NamedTuple):
    """One sub-issue with its author and blockers, from ``query_sub_issue_rows``."""

    number: int
    title: str
    state: str
    """Lower case, e.g. "open"."""
    repo: str
    """"owner/repo" of the sub-issue, case preserved."""
    login: str | None
    """Author login in allowlist form (``name[bot]`` for an App); None for a ghost."""
    association: str | None
    blocked_by_open: int
    """Open blockers per ``issueDependenciesSummary``; 0 when the summary is absent."""
    blockers: list[DependencyRef] | None
    """The readable blockers, oldest first; None when the list is null."""


_DEPENDENCY_NODES = "nodes { number state repository { nameWithOwner } }"
_DEPENDENCY_ORDER = "orderBy: {field: DEPENDENCY_ADDED_AT, direction: ASC}"

# Shared by the closing PRs and the timeline PRs, so both parse alike.
_PR_FIELDS = (
    "number state isDraft baseRefName repository { nameWithOwner } "
    "author { __typename login } authorAssociation createdAt mergedAt closedAt"
)

# ``timelineItems`` (CLOSED_EVENT) stays unaliased: ``_parse_closer`` reads it.
_ISSUE_LINKS_QUERY = f"""
query($owner: String!, $repo: String!, $issueNumber: Int!) {{
  repository(owner: $owner, name: $repo) {{
    issue(number: $issueNumber) {{
      closed
      stateReason
      closedByPullRequestsReferences(first: 100, includeClosedPrs: true) {{
        nodes {{ {_PR_FIELDS} }}
      }}
      prTimeline: timelineItems(itemTypes: [CROSS_REFERENCED_EVENT], first: 100) {{
        nodes {{
          ... on CrossReferencedEvent {{
            source {{ ... on PullRequest {{ {_PR_FIELDS} headRefName }} }}
          }}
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

# Sub-issue order is GraphQL's default, the same order REST lists them in.
_SUB_ISSUES_QUERY = f"""
query($owner: String!, $repo: String!, $issueNumber: Int!, $first: Int!) {{
  repository(owner: $owner, name: $repo) {{
    issue(number: $issueNumber) {{
      subIssues(first: $first) {{
        nodes {{
          number
          title
          state
          repository {{ nameWithOwner }}
          author {{ __typename login }}
          authorAssociation
          issueDependenciesSummary {{ blockedBy }}
          blockedBy(first: 100, {_DEPENDENCY_ORDER}) {{ {_DEPENDENCY_NODES} }}
        }}
      }}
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
        return _links_from_result(result, this_repo, issue_number)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug(
            "Issue links answer unreadable for issue #%s", issue_number, exc_info=True
        )
        return IssueLinks()


def _with_timeline_prs(
    issue: dict[str, Any], this_repo: str, issue_number: int
) -> dict[str, Any]:
    """The issue node with qualifying timeline PRs appended to its closing PRs.

    PRs into an epic branch close nothing, so only the timeline shows them.

    Args:
        issue: The ``repository.issue`` node; its closing-PR list is a dict.
        this_repo: ``owner/name`` of the queried repository.
        issue_number: The issue whose branch names qualify.

    Returns:
        A copy of ``issue`` whose closing PRs also hold every timeline PR
        from ``this_repo`` whose head branch belongs to the issue, each PR
        once. A null or missing ``prTimeline`` adds nothing.
    """
    closing = _nodes(issue["closedByPullRequestsReferences"])
    seen = {
        (
            str((node.get("repository") or {}).get("nameWithOwner")).lower(),
            int(number),
        )
        for node in closing
        if (number := node.get("number")) is not None
    }
    extra: list[dict[str, Any]] = []
    timeline = issue.get("prTimeline")
    for node in _nodes(timeline) if isinstance(timeline, dict) else []:
        source = node.get("source")
        if not isinstance(source, dict):
            continue
        repo = (source.get("repository") or {}).get("nameWithOwner")
        number = source.get("number")
        head = source.get("headRefName")
        if not repo or number is None or not head:
            continue
        key = (str(repo).lower(), int(number))
        if (
            key[0] == this_repo.lower()
            and branch_belongs_to_issue(str(head), issue_number)
            and key not in seen
        ):
            extra.append(source)
            seen.add(key)
    return {**issue, "closedByPullRequestsReferences": {"nodes": closing + extra}}


def _links_from_result(
    result: dict[str, Any], this_repo: str, issue_number: int
) -> IssueLinks:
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
    # _parse reads a null PR connection as "no PRs"; here it means the part
    # failed, so it must render "unknown (lookup failed)" like the others.
    prs_readable = isinstance(issue.get("closedByPullRequestsReferences"), dict)
    return IssueLinks(
        issue_prs=(
            _parse(_with_timeline_prs(issue, this_repo, issue_number), this_repo)
            if prs_readable
            else None
        ),
        linked_branches=_branch_names(issue.get("linkedBranches")),
        blocked_by=_dependency_refs(issue.get("blockedBy")),
        blocking=_dependency_refs(issue.get("blocking")),
    )


def query_sub_issue_rows(
    manager: BaseGitHubManager,
    owner: str,
    name: str,
    parent_number: int,
    first: int,
) -> list[SubIssueRow]:
    """One GraphQL request for an issue's sub-issues and their blockers.

    Args:
        manager: Manager whose GitHub client sends the request.
        owner: Owner of the parent's repository.
        name: Name of the parent's repository.
        parent_number: Parent issue number.
        first: Maximum number of sub-issues (GitHub allows up to 100).

    Returns:
        The sub-issues in epic order; null nodes are skipped.

    Raises:
        GitHubRateLimitError: The answer reports ``RATE_LIMITED``.
        ValueError: The answer holds no sub-issue data.
    """  # noqa: DOC502  # GithubException and requests errors propagate unchanged
    variables = {
        "owner": owner,
        "repo": name,
        "issueNumber": parent_number,
        "first": first,
    }
    result = _post_graphql(manager, _SUB_ISSUES_QUERY, variables)
    if (rate_limit := graphql_rate_limit_error(result)) is not None:
        raise rate_limit
    repository = (result.get("data") or {}).get("repository") or {}
    connection = (repository.get("issue") or {}).get("subIssues")
    if not isinstance(connection, dict):
        raise ValueError(f"sub-issues of #{parent_number} could not be read")
    fallback_repo = f"{owner}/{name}"
    return [
        _sub_issue_row(node, fallback_repo)
        for node in _nodes(connection)
        if node.get("number") is not None
    ]


def _sub_issue_row(node: dict[str, Any], fallback_repo: str) -> SubIssueRow:
    """Return the SubIssueRow of one ``subIssues`` node."""
    author = node.get("author")
    login = (
        bot_login(str(author["login"]), author.get("__typename"))
        if isinstance(author, dict) and author.get("login")
        else None
    )
    summary = node.get("issueDependenciesSummary") or {}
    return SubIssueRow(
        number=int(node["number"]),
        title=str(node.get("title") or ""),
        state=str(node.get("state")).lower(),
        repo=str((node.get("repository") or {}).get("nameWithOwner") or fallback_repo),
        login=login,
        association=normalize_author_association(node.get("authorAssociation")),
        blocked_by_open=int(summary.get("blockedBy") or 0),
        blockers=_dependency_refs(node.get("blockedBy")),
    )
