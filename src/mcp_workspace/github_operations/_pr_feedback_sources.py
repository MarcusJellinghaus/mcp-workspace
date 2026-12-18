"""Private helpers for PR feedback sources (review threads, comments, alerts).

Extracted from `pr_manager.py` to keep that module under the file-size threshold.
These functions are used by `PullRequestManager.get_pr_feedback()` and by the PR
cache (`caching/pull_requests.py`); they should not be called from outside the
`github_operations` package.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

from github.GithubException import GithubException, UnknownObjectException
from github.Requester import Requester

from ._diagnostics import format_rate_limit_error
from .trust import bot_login, normalize_author_association

if TYPE_CHECKING:
    from .pr_manager import PullRequestManager
    from .pr_types import (
        AlertData,
        ApprovalData,
        ChangesRequestedData,
        CommentedReviewData,
        ConversationCommentData,
        ReviewThreadData,
    )

logger = logging.getLogger(__name__)

# reviewThreads GraphQL retry config — handles GitHub's eventual-consistency
# flake where a brand-new PR node is not yet visible. GitHub answers HTTP 200
# with a null `pullRequest` for that case, so the retry keys on usability
# ("nothing usable came back and no error is permanent"), not on a status
# code that PyGithub only synthesises. An error is permanent when its type is
# listed below, or when the response has `errors` and no `data` key — GraphQL
# rejected the query at validation. `"data": null` (a timeout) is still
# retried. Genuine HTTP failures raise out of
# `requestJsonAndCheck` and are not retried here; `build_github_client`'s
# `GithubRetry` already covers 403/5xx.
_REVIEW_DATA_MAX_ATTEMPTS = 3
_REVIEW_DATA_RETRY_BASE_DELAY_SECONDS = 1.0
_PERMANENT_GRAPHQL_ERROR_TYPES = frozenset(
    {"FORBIDDEN", "INSUFFICIENT_SCOPES", "RATE_LIMITED"}
)

# Follow-up reviewThreads pages run until hasNextPage is False or this cap is
# reached; hitting the cap while pages remain is reported as a fail-closed
# error rather than silently truncating the thread list.
_MAX_REVIEW_THREAD_PAGES = 10


def _has_permanent_error(result: dict[str, Any]) -> bool:
    """Return True when the response carries an error that retrying cannot fix.

    Two rules: the body has `errors` and no `data` key (GraphQL rejected the
    query at validation), or any `errors` entry names a permanently-failing
    type. A missing `data` key is the marker rather than a missing `type`,
    because the not-found flake has no `type` either but does return `data`.

    Reads the raw `errors` list rather than going through
    `extract_graphql_errors`: the parser is shaped for display, so the
    classifier stays independent of it.

    Returns:
        True if the retry loop should give up immediately.
    """
    errors = result.get("errors")
    if not isinstance(errors, list):
        return False
    if "data" not in result:
        return True
    return any(
        isinstance(entry, dict) and entry.get("type") in _PERMANENT_GRAPHQL_ERROR_TYPES
        for entry in errors
    )


def _build_graphql_exception(
    requester: Requester, headers: dict[str, Any], result: dict[str, Any]
) -> GithubException | None:
    """Return the exception PyGithub's `graphql_query` would have raised, or None.

    Keys on the raw `errors` list rather than on `extract_graphql_errors`
    output: the parser drops entries carrying neither a usable `type` nor a
    usable `message`, which would turn a multi-error body into a lone
    `NOT_FOUND` and flip the exception class that callers observe.

    Returns:
        `UnknownObjectException` for a single `NOT_FOUND` entry, the exception
        `Requester.createException` builds for status 400 otherwise, or None
        when the body carries no errors.
    """
    errors = result.get("errors")
    if not errors:
        return None
    if (
        isinstance(errors, list)
        and len(errors) == 1
        and isinstance(errors[0], dict)
        and errors[0].get("type") == "NOT_FOUND"
    ):
        return UnknownObjectException(404, result, headers, errors[0].get("message"))
    return requester.createException(400, headers, result)


def _request_review_page(
    requester: Requester, query: str, variables: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any] | None, GithubException | None]:
    """Run one GraphQL request under the existing retry/permanent-error policy.

    Returns:
        (headers, pr_data, error) — pr_data is the repository.pullRequest
        payload, or None; error is what graphql_query would have raised, or
        None. Recovered pr_data is returned alongside error, never instead of it.
    """
    # Pre-initialised so they are never possibly-unbound after the loop.
    headers: dict[str, Any] = {}
    result: dict[str, Any] = {}
    pr_data: dict[str, Any] | None = None
    for attempt in range(_REVIEW_DATA_MAX_ATTEMPTS):
        # Outside any try: a genuine HTTP failure must propagate unretried.
        headers, result = requester.requestJsonAndCheck(
            "POST",
            requester.graphql_url,
            input={"query": query, "variables": variables},
        )
        # `or {}` at every level: a partial response nulls exactly the field
        # that errored, and `.get(key, {})` would return None for it.
        pr_data = ((result.get("data") or {}).get("repository") or {}).get(
            "pullRequest"
        )
        if pr_data is not None:
            break
        if _has_permanent_error(result):
            break
        if attempt == _REVIEW_DATA_MAX_ATTEMPTS - 1:
            break
        time.sleep(_REVIEW_DATA_RETRY_BASE_DELAY_SECONDS * 2**attempt)

    error = _build_graphql_exception(requester, headers, result)
    if error is None and pr_data is None:
        # Status 200 is the truth here: GitHub answered successfully and simply
        # did not return the node. Fabricating a 400 would repeat the bug.
        error = GithubException(
            200, {"errors": [{"message": "pullRequest not returned"}]}, headers
        )
    return headers, pr_data, error


def _parse_submitted_at(raw: str | None) -> str | None:
    """Normalize a GraphQL submittedAt value to isoformat, or None on absence/bad input.

    Returns:
        The isoformat string, or None if `raw` is None or unparseable.
    """
    if raw is None:
        return None
    try:
        return datetime.fromisoformat(raw).isoformat()
    except ValueError:
        logger.debug("unparseable submittedAt: %r", raw)
        return None


def _author_login(node: dict[str, Any]) -> str:
    """Return a GraphQL node's author login, ``<slug>[bot]`` for bots.

    Returns:
        The login, ``""`` for a null author (ghost user).
    """
    author = node.get("author") or {}
    return bot_login(author.get("login") or "", author.get("__typename"))


def _review_entry(node: dict[str, Any]) -> ChangesRequestedData:
    """Build the review dict shared by change requests and commented reviews.

    Returns:
        A dict with author/body/submitted_at/author_association.
    """
    return {
        "author": _author_login(node),
        "body": node.get("body") or "",
        "submitted_at": _parse_submitted_at(node.get("submittedAt")),
        "author_association": normalize_author_association(
            node.get("authorAssociation")
        ),
    }


def _parse_changes_requested(pr_data: dict[str, Any]) -> list[ChangesRequestedData]:
    """Build standing CHANGES_REQUESTED entries from latestOpinionatedReviews nodes.

    Returns:
        One entry per CHANGES_REQUESTED node, each with author/body/submitted_at.
    """
    nodes = (pr_data.get("latestOpinionatedReviews") or {}).get("nodes") or []
    return [
        _review_entry(node)
        for node in nodes
        if node is not None and node.get("state") == "CHANGES_REQUESTED"
    ]


def _parse_commented_reviews(pr_data: dict[str, Any]) -> list[CommentedReviewData]:
    """Build COMMENTED review entries from `reviews` nodes, in API order.

    Every reply in a review thread creates a COMMENTED review with an empty
    body; those carry nothing of their own and are dropped.

    Returns:
        One entry per non-null node whose body is non-empty after strip();
        ``[]`` when `reviews` is missing or null.
    """
    nodes = (pr_data.get("reviews") or {}).get("nodes") or []
    return [
        _review_entry(node)
        for node in nodes
        if node is not None and (node.get("body") or "").strip()
    ]


def _parse_approvals(pr_data: dict[str, Any]) -> list[ApprovalData] | None:
    """Build standing APPROVED entries from latestOpinionatedReviews nodes.

    Returns None, not ``[]``, when ``latestOpinionatedReviews`` is null or
    missing (e.g. a partial reply whose error nulled the field): an empty list
    would read as "not approved" when the approval state is unknown.

    Returns:
        One entry per APPROVED node, each with author/submitted_at/
        author_association; None when the reviews were not returned.
    """
    reviews = pr_data.get("latestOpinionatedReviews")
    if reviews is None:
        return None
    result: list[ApprovalData] = []
    for node in reviews.get("nodes") or []:
        if node is None or node.get("state") != "APPROVED":
            continue
        result.append(
            {
                "author": _author_login(node),
                "submitted_at": _parse_submitted_at(node.get("submittedAt")),
                "author_association": normalize_author_association(
                    node.get("authorAssociation")
                ),
            }
        )
    return result


def _parse_thread_nodes(
    pr_data: dict[str, Any],
) -> tuple[list[ReviewThreadData], int]:
    """Parse one page's reviewThreads.nodes into (unresolved_threads, resolved_count).

    Each thread carries the association of its first comment (the opener).

    Returns:
        Tuple of (unresolved_threads, resolved_count) for this page only —
        callers accumulate across pages.
    """
    unresolved_threads: list[ReviewThreadData] = []
    resolved_count = 0
    thread_nodes = (pr_data.get("reviewThreads") or {}).get("nodes") or []
    for thread in thread_nodes:
        # `nodes` elements are nullable: a per-node error nulls that element
        # only, so skipping it keeps the sibling threads and the error reason
        # instead of raising AttributeError out of this function.
        if thread is None:
            continue
        if thread.get("isResolved"):
            resolved_count += 1
            continue
        comment_nodes = (thread.get("comments") or {}).get("nodes") or []
        first = next((c for c in comment_nodes if c is not None), None)
        if first is None:
            continue
        author = _author_login(first)
        unresolved_threads.append(
            {
                "path": first.get("path") or "",
                "line": first.get("line"),
                "author": author,
                "body": first.get("body") or "",
                "diff_hunk": first.get("diffHunk") or "",
                "comment_id": first.get("databaseId"),
                "thread_id": thread.get("id"),
                "author_association": normalize_author_association(
                    first.get("authorAssociation")
                ),
            }
        )
    return unresolved_threads, resolved_count


def fetch_review_data(
    manager: PullRequestManager, pr_number: int
) -> tuple[
    list[ReviewThreadData],
    int,
    list[ChangesRequestedData],
    list[CommentedReviewData],
    list[ApprovalData] | None,
    GithubException | None,
]:
    """Fetch paginated review threads + standing CHANGES_REQUESTED/APPROVED reviews + COMMENTED reviews via tolerant GraphQL calls.

    Calls `requestJsonAndCheck` directly rather than `graphql_query`, so `data`
    and `errors` arrive together and partial results survive instead of being
    discarded with the exception. Retries while nothing usable came back and no
    error is permanent; a response with errors and no `data` is not retried.

    One query template is reused for every page via `_request_review_page`.
    The first page passes `includeReviews: True, cursor: None`; follow-up
    pages (while `reviewThreads.pageInfo.hasNextPage` is true and the page
    count stays under `_MAX_REVIEW_THREAD_PAGES`) pass `includeReviews: False`
    and the previous page's `endCursor`, so reviews are parsed once from the
    first page only. Each page's threads are parsed via `_parse_thread_nodes`
    and accumulated.

    Returns:
        Tuple of (unresolved_threads, resolved_count, changes_requested_reviews,
        commented_reviews, approvals, error), where `error` is the
        `GithubException` `graphql_query` would have raised, one synthesized
        for a truncated page cap, or None. `commented_reviews` holds the
        COMMENTED reviews with a non-empty body from the first page of
        `reviews` only (the newest 100). `approvals` comes from the first page
        only and is None (unknown) when that page returned no `pullRequest` or
        no `latestOpinionatedReviews`. `threads`/`resolved_count` reflect every
        page successfully parsed before `error` arose (if any); recovered data
        is returned alongside the error, never instead of it.

    Raises:
        GithubException: Propagated from the first page's `requestJsonAndCheck`
            call on a genuine HTTP failure. Errors on follow-up pages, and a
            page cap reached while pages remain, are returned as the 6th tuple
            element instead of raised.
        ValueError: If the repository is not accessible. `_get_repository`
            swallows the underlying failure, so there is no status to report —
            but returning an empty result would render an unreachable
            repository or an invalid token as "Reviews: clean", the same
            fail-open this function avoids for a null `pullRequest`.
    """  # noqa: DOC502  # GithubException propagates from requestJsonAndCheck
    repo = manager._get_repository()  # pylint: disable=protected-access
    if repo is None:
        raise ValueError("Repository not accessible")

    owner, repo_name = repo.owner.login, repo.name

    query = """
    query($owner: String!, $repo: String!, $prNumber: Int!, $cursor: String, $includeReviews: Boolean!) {
      repository(owner: $owner, name: $repo) {
        pullRequest(number: $prNumber) {
          reviewThreads(first: 100, after: $cursor) {
            pageInfo { hasNextPage endCursor }
            nodes {
              id
              isResolved
              comments(first: 5) {
                nodes { author { __typename login } authorAssociation body path line diffHunk databaseId }
              }
            }
          }
          latestOpinionatedReviews(first: 100) @include(if: $includeReviews) {
            nodes { state author { __typename login } authorAssociation body submittedAt }
          }
          reviews(states: [COMMENTED], last: 100) @include(if: $includeReviews) {
            nodes { author { __typename login } authorAssociation body submittedAt }
          }
        }
      }
    }
    """

    requester = manager._github_client._Github__requester  # type: ignore[attr-defined]  # pylint: disable=protected-access  # no public GraphQL API in PyGithub

    variables: dict[str, Any] = {
        "owner": owner,
        "repo": repo_name,
        "prNumber": pr_number,
        "cursor": None,
        "includeReviews": True,
    }
    headers, pr_data, error = _request_review_page(requester, query, variables)
    if pr_data is None:
        return ([], 0, [], [], None, error)

    changes_requested = _parse_changes_requested(pr_data)
    commented_reviews = _parse_commented_reviews(pr_data)
    approvals = _parse_approvals(pr_data)
    unresolved_threads, resolved_count = _parse_thread_nodes(pr_data)
    page_info = (pr_data.get("reviewThreads") or {}).get("pageInfo") or {}
    pages = 1

    try:
        while (
            error is None
            and page_info.get("hasNextPage")
            and pages < _MAX_REVIEW_THREAD_PAGES
        ):
            variables = {
                "owner": owner,
                "repo": repo_name,
                "prNumber": pr_number,
                "cursor": page_info.get("endCursor"),
                "includeReviews": False,
            }
            headers, pr_data, error = _request_review_page(requester, query, variables)
            if pr_data is None:
                break
            more_threads, more_resolved = _parse_thread_nodes(pr_data)
            unresolved_threads += more_threads
            resolved_count += more_resolved
            page_info = (pr_data.get("reviewThreads") or {}).get("pageInfo") or {}
            pages += 1
    except GithubException as e:
        error = e

    if (
        pages >= _MAX_REVIEW_THREAD_PAGES
        and page_info.get("hasNextPage")
        and error is None
    ):
        error = GithubException(
            200,
            {
                "errors": [
                    {
                        "message": (
                            f"reviewThreads truncated after "
                            f"{_MAX_REVIEW_THREAD_PAGES} pages"
                        )
                    }
                ]
            },
            headers,
        )

    # `error` is returned alongside recovered data, never instead of it: any
    # GraphQL error keeps `threads` flagged so a hidden blocking thread cannot
    # be reported as clean.
    return (
        unresolved_threads,
        resolved_count,
        changes_requested,
        commented_reviews,
        approvals,
        error,
    )


def fetch_conversation_comments(
    manager: PullRequestManager, pr_number: int
) -> list[ConversationCommentData]:
    """Fetch top-level PR conversation comments via REST.

    Returns:
        List of dicts with ``author``, ``body``, ``id``, ``created_at`` and
        ``author_association`` keys; empty list when the repository is
        unavailable.

    Raises:
        IssueIdentityMismatchError: If GitHub returns an issue from another
            repository (the issue was transferred) or with a different number.
    """  # noqa: DOC502  # IssueIdentityMismatchError comes from _get_issue_checked
    repo = manager._get_repository()  # pylint: disable=protected-access
    if repo is None:
        return []

    # pylint: disable-next=protected-access
    issue = manager._get_issue_checked(repo, pr_number)
    comments = issue.get_comments()
    return [
        {
            "author": c.user.login if c.user else "",
            "body": c.body or "",
            "id": c.id,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "author_association": normalize_author_association(c.author_association),
        }
        for c in comments
    ]


def fetch_code_scanning_alerts(
    manager: PullRequestManager, pr_number: int
) -> list[AlertData]:
    """Fetch open code-scanning alerts for the PR via REST (first page only).

    Returns:
        list[AlertData] of open alerts (first page only); [] when the
        repository is unavailable or there are no alerts.

    Raises:
        GithubException: Any API error (caller classifies).
    """  # noqa: DOC502  # GithubException propagates from requestJsonAndCheck
    repo = manager._get_repository()  # pylint: disable=protected-access
    if repo is None:
        return []

    owner, repo_name = repo.owner.login, repo.name

    _, data = manager._github_client._Github__requester.requestJsonAndCheck(  # type: ignore[attr-defined]  # pylint: disable=protected-access  # no public alerts API in PyGithub
        "GET",
        f"/repos/{owner}/{repo_name}/code-scanning/alerts",
        parameters={"pr": pr_number, "state": "open", "per_page": 100},
    )

    alerts: list[AlertData] = []
    for alert in data or []:
        instance = alert.get("most_recent_instance") or {}
        location = instance.get("location") or {}
        rule = alert.get("rule") or {}
        alerts.append(
            {
                "number": alert["number"],
                "rule_id": rule.get("id") or "",
                "rule_description": rule.get("description") or "",
                "message": (instance.get("message") or {}).get("text") or "",
                "path": location.get("path") or "",
                "line": location.get("start_line"),
            }
        )
    return alerts


def alert_skip_status(exc: BaseException) -> int | None:
    """Return 403/404 when a code-scanning alerts error means "not checked", else None.

    A skip is status 403/404 that is not a rate limit (token lacks
    security_events:read, code scanning disabled, or no analysis exists).
    Pure: callers decide whether to route or raise.
    """
    status: int | None = getattr(exc, "status", None)
    if status in (403, 404) and format_rate_limit_error(exc) is None:
        return status
    return None
