"""Re-read of cached issues whose blocked state may have changed.

Adding or removing a dependency link, and closing a blocker, don't move the
blocked issue's ``updated_at``, so the incremental ``since`` refresh never
sees those changes. Each incremental refresh therefore runs one ``is:blocked``
search and compares it with the cache (``reread_blocked_issues``). A cached
issue counts as blocked when it is open with ``blocked_by_open > 0``.

- Cached as not blocked, listed by the search: re-read (newly blocked).
- Cached as blocked, not listed by a complete search: re-read (a blocker was
  closed or the link removed).
- Cached as blocked otherwise (listed, or the search is not complete): re-read
  only when its ``cached_at`` is missing, unparseable or older than
  ``BLOCKED_REREAD_MAX_AGE_MINUTES``.
- Cached as not blocked, not listed: no read.

A search is not complete when it failed (including a search rate limit),
returned more than one page of 100, or GitHub reported ``incomplete_results``;
a number missing from it then proves nothing, so only the age limit applies.

Accepted trade-off: adding or closing one of several blockers doesn't change
the search result, so ``blocked_by_open`` and the blocker list of an issue
that stays blocked can be stale up to the age limit.
"""

import logging
from datetime import datetime, timedelta
from itertools import islice
from typing import TYPE_CHECKING, NamedTuple

from mcp_workspace.constants import BLOCKED_REREAD_MAX_AGE_MINUTES
from mcp_workspace.utils.repo_identifier import RepoIdentifier
from mcp_workspace.utils.timezone_utils import format_for_cache, parse_iso_timestamp

from ..base_manager import IssueIdentityMismatchError, repo_full_name_from_api_url
from ..caching.errors import to_rate_limit_error
from ..search import SearchSpec, search_issues_advanced
from ._cache_io import CacheData
from .cache_links import carry_over_links

if TYPE_CHECKING:
    from .manager import IssueManager

logger = logging.getLogger(__name__)

# One search page; GitHub's maximum page size.
_SEARCH_LIMIT = 100


class BlockedSearch(NamedTuple):
    """Result of the is:blocked search.

    ``complete`` is False when the search failed, returned more than one page,
    or GitHub reported ``incomplete_results``: a number missing from
    ``numbers`` then proves nothing.
    """

    numbers: list[int]
    complete: bool


def _reread_keys(
    issue_manager: "IssueManager",
    cache_data: CacheData,
    keys: list[str],
    now: datetime,
) -> set[str]:
    """Re-read the given cached issues; updates cache_data in place.

    Each re-read issue is stored and stamped in ``cached_at`` with ``now``.
    A transferred issue (``IssueIdentityMismatchError``) is dropped; a deleted
    one (``number == 0``) or any other failure keeps the cached entry and its
    old stamp; a rate limit is re-raised as ``GitHubRateLimitError``.
    ``updates_covered_through`` is never touched: the data cursor comes only
    from the incremental list.

    Args:
        issue_manager: IssueManager for GitHub API calls
        cache_data: Cache data after the incremental merge (modified in place)
        keys: Issue keys to re-read
        now: Current UTC timestamp

    Returns:
        The keys whose re-read issue was stored.
    """
    stored: set[str] = set()
    if not keys:
        return stored

    issues = cache_data["issues"]
    now_str = format_for_cache(now)
    cached_at = cache_data.setdefault("cached_at", {})
    for key in keys:
        try:
            issue = issue_manager.get_issue(int(key))
        except IssueIdentityMismatchError as e:
            logger.info(f"Issue #{key} dropped from cache: {e}")
            issues.pop(key, None)
            cached_at.pop(key, None)
            continue
        except Exception as e:  # pylint: disable=broad-exception-caught  # keep cached copy on any other failure
            if (rl := to_rate_limit_error(e)) is not None:
                raise rl from e
            logger.warning(f"Failed to re-read issue #{key}: {e}, using cached version")
            continue

        if issue["number"] == 0:
            logger.warning(
                f"Re-read of issue #{key} returned no issue, using cached version"
            )
            continue
        issues[key] = carry_over_links(issue, issues.get(key))
        cached_at[key] = now_str
        stored.add(key)
    return stored


def _expired(cache_data: CacheData, key: str, now: datetime) -> bool:
    """True when the key's cached_at is missing, unparseable or older than the limit.

    Args:
        cache_data: Cache data holding the ``cached_at`` sidecar
        key: Issue key to check
        now: Current UTC timestamp

    Returns:
        True when the entry is due for a re-read.
    """
    stamp = cache_data.get("cached_at", {}).get(key)
    if not stamp:
        return True
    try:
        cached = parse_iso_timestamp(stamp)
    except ValueError:
        return True
    return now - cached > timedelta(minutes=BLOCKED_REREAD_MAX_AGE_MINUTES)


def blocked_search_query(repo_identifier: RepoIdentifier) -> str:
    """Return the search query for the repository's open, blocked issues.

    The single place this query is built, so the cache and its integration
    test can't drift apart.

    Args:
        repo_identifier: Repository to search

    Returns:
        ``repo:<owner>/<repo> is:issue (is:blocked) is:open``
    """
    return SearchSpec.from_arguments("is:blocked", state="open").to_query(
        repo_identifier.full_name
    )


def search_blocked_numbers(
    issue_manager: "IssueManager", repo_identifier: RepoIdentifier
) -> BlockedSearch:
    """Return the numbers of open issues in this repo that have an open blocker.

    One advanced search, one page of 100. A failure, including a search rate
    limit, logs a warning and returns ``BlockedSearch([], False)``: raising a
    rate limit here would stop the caller's whole run for a best-effort step.
    A page with more than 100 results, or one GitHub marks
    ``incomplete_results: true``, logs a warning and returns the listed
    numbers with ``complete=False``.

    Args:
        issue_manager: IssueManager whose client sends the search
        repo_identifier: Repository to search

    Returns:
        ``BlockedSearch``: ``numbers`` holds the issue numbers in this
        repository, pull requests excluded; ``complete`` False means a number
        missing from ``numbers`` proves nothing.
    """
    query = blocked_search_query(repo_identifier)
    client = issue_manager._github_client  # pylint: disable=protected-access
    try:
        results = search_issues_advanced(
            client, query, None, None, per_page=_SEARCH_LIMIT
        )
        items = list(islice(results, _SEARCH_LIMIT))
        # totalCount and incomplete_results come from the page already fetched
        # only after iterating; read earlier, they send a request of their own.
        total = results.totalCount
        # ``is True``: PyGithub returns None when the key is absent.
        incomplete = results.incomplete_results is True
    except Exception as e:  # pylint: disable=broad-exception-caught  # best-effort step, never fails the refresh
        reason = (
            "search rate limit"
            if to_rate_limit_error(e) is not None
            else "search failed"
        )
        logger.warning(
            f"Blocked-issue {reason} for {repo_identifier.full_name}: {e}; "
            "only the age limit applies to cached blocked issues"
        )
        return BlockedSearch([], False)

    complete = total <= _SEARCH_LIMIT and not incomplete
    if not complete:
        logger.warning(
            f"Blocked-issue search for {repo_identifier.full_name} not complete "
            f"({total} results, page limit {_SEARCH_LIMIT}, "
            f"incomplete_results={incomplete}); only the age limit applies to "
            "cached blocked issues it doesn't list"
        )
    full_name = repo_identifier.full_name.lower()
    # pull_request is read from _rawData: the attribute is completed lazily and
    # could send a GET per item.
    numbers = [
        item.number
        for item in items
        if repo_full_name_from_api_url(item.repository_url).lower() == full_name
        and not item._rawData.get(  # pylint: disable=protected-access
            "pull_request"
        )
    ]
    return BlockedSearch(numbers, complete)


def reread_blocked_issues(
    issue_manager: "IssueManager",
    repo_identifier: RepoIdentifier,
    cache_data: CacheData,
    skip_keys: set[str],
    now: datetime,
) -> set[str]:
    """Re-read cached issues whose blocked state may have changed; in place.

    Runs the is:blocked search once and applies the rule in the module
    docstring to every cached issue not in ``skip_keys``. Iterating the cache,
    not the search numbers, reads each key at most once and never reads an
    uncached issue. Failure handling as in ``_reread_keys``.

    Args:
        issue_manager: IssueManager for GitHub API calls
        repo_identifier: Repository the cache belongs to
        cache_data: Cache data after the incremental merge (modified in place)
        skip_keys: Issue keys already read this call (incremental list,
            additional issues)
        now: Current UTC timestamp

    Returns:
        The keys whose re-read issue was stored.
    """
    search = search_blocked_numbers(issue_manager, repo_identifier)
    listed = {str(n) for n in search.numbers}
    keys: list[str] = []
    for key, issue in cache_data["issues"].items():
        if key in skip_keys:
            continue
        if issue.get("state") == "open" and (issue.get("blocked_by_open") or 0) > 0:
            if _expired(cache_data, key, now) or (
                search.complete and key not in listed
            ):
                keys.append(key)
        elif key in listed:
            keys.append(key)
    return _reread_keys(issue_manager, cache_data, keys, now)
