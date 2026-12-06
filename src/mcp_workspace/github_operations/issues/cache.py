"""Issue cache module for GitHub operations.

This module provides caching functionality for GitHub issues to improve performance
and reduce API calls. Its main entry point is get_all_cached_issues().

Cache file I/O (CacheData, load, save, path, metrics) lives in ``_cache_io``;
label updates to cached issues live in ``cache_labels``; the re-read of issues
cached as blocked, or reported as newly blocked by an ``is:blocked`` search,
lives in ``cache_dependencies``.
"""

import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from mcp_workspace.constants import DUPLICATE_PROTECTION_SECONDS, SINCE_OVERLAP_MINUTES
from mcp_workspace.utils.repo_identifier import RepoIdentifier
from mcp_workspace.utils.timezone_utils import (
    format_for_cache,
    is_within_duration,
    now_utc,
    parse_iso_timestamp,
)

from ..base_manager import IssueIdentityMismatchError
from ..caching.errors import GitHubRateLimitError, to_rate_limit_error
from ._cache_io import (
    CacheData,
    _get_cache_file_path,
    _load_cache_file,
    _log_cache_metrics,
    merge_into_cache_file,
)
from .cache_dependencies import reread_blocked_issues, reread_newly_blocked_issues
from .cache_links import carry_over_links, keep_cached_parents, update_cache_links
from .types import IssueData, IssueParentData

if TYPE_CHECKING:
    from .manager import IssueManager

logger = logging.getLogger(__name__)

# Cache-schema version written on every save. A stored version that is lower,
# missing or not an int gets one full refresh (get_all_cached_issues clears the
# parsed last_full_refresh), so every entry gains the current IssueData keys.
# Version 3 adds the link fields (blocked_by, sub_issues, parent and counts).
# Old installs still writing version 2 to the same cache file force a full
# refresh, with link calls, on every poll, so hub and agents update together.
CACHE_SCHEMA_VERSION: int = 3


def _log_stale_cache_entries(
    cached_issues: dict[str, IssueData], fresh_issues: dict[str, IssueData]
) -> None:
    """Log detailed staleness information when cached data differs from fresh data.

    Args:
        cached_issues: Issues from cache (issue_number -> IssueData)
        fresh_issues: Fresh issues from API (issue_number -> IssueData)
    """
    # Check for state/label changes in existing issues
    for issue_num, cached_issue in cached_issues.items():
        if issue_num in fresh_issues:
            fresh_issue = fresh_issues[issue_num]

            # Check state changes
            if cached_issue.get("state") != fresh_issue.get("state"):
                logger.info(
                    f"Issue #{issue_num}: cached state '{cached_issue.get('state')}' != "
                    f"actual '{fresh_issue.get('state')}'"
                )

            # Check label changes
            cached_labels = set(cached_issue.get("labels", []))
            fresh_labels = set(fresh_issue.get("labels", []))
            if cached_labels != fresh_labels:
                logger.info(
                    f"Issue #{issue_num}: cached labels {sorted(cached_labels)} != "
                    f"actual {sorted(fresh_labels)}"
                )
        else:
            # Issue not in fresh_issues (could be closed, not truly deleted)
            if cached_issue.get("state") == "open":
                logger.info(f"Issue #{issue_num}: no longer exists in repository")


def _needs_fetch(
    cache_data: CacheData,
    key: str,
    now: datetime,
    cache_refresh_minutes: int,
    force_refresh: bool,
) -> bool:
    """Decide whether an additional issue must be fetched individually.

    Args:
        cache_data: Current cache data
        key: Issue number as string
        now: Current UTC timestamp
        cache_refresh_minutes: Maximum age of a cached entry in minutes
        force_refresh: A forced refresh bypasses the cache

    Returns:
        True when ``force_refresh`` is set, the issue is not cached, or its
        ``cached_at`` stamp is missing, unparseable or older than
        ``cache_refresh_minutes``.
    """
    if force_refresh or key not in cache_data["issues"]:
        return True
    cached_at_str = cache_data.get("cached_at", {}).get(key)
    if not cached_at_str:
        return True
    try:
        cached_at = parse_iso_timestamp(cached_at_str)
    except ValueError:
        return True
    return (now - cached_at) > timedelta(minutes=cache_refresh_minutes)


def _fetch_additional_issues(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    issue_manager: "IssueManager",
    additional_issue_numbers: list[int],
    repo_name: str,
    cache_data: CacheData,
    now: datetime,
    cache_refresh_minutes: int,
    force_refresh: bool,
) -> set[str]:
    """Fetch specific issues by number via individual API calls, when needed.

    An issue is fetched only when ``_needs_fetch`` says so (forced refresh, not
    cached, or ``cached_at`` missing/unparseable/stale). Fetched issues are
    written into ``cache_data["issues"]`` and stamped in ``cache_data["cached_at"]``
    with ``now``, in place. A failed fetch keeps any cached copy and its old stamp.

    Args:
        issue_manager: IssueManager for GitHub API calls
        additional_issue_numbers: List of issue numbers to fetch
        repo_name: Repository name for logging
        cache_data: Current cache data (modified in place)
        now: Current UTC timestamp
        cache_refresh_minutes: Maximum age of a cached entry in minutes
        force_refresh: Fetch every issue regardless of cache state

    Returns:
        Set of issue keys (issue number as string) actually fetched and written.
    """
    fetched: set[str] = set()
    now_str = format_for_cache(now)
    cached_at = cache_data.setdefault("cached_at", {})

    for issue_num in additional_issue_numbers:
        issue_key = str(issue_num)
        if not _needs_fetch(
            cache_data, issue_key, now, cache_refresh_minutes, force_refresh
        ):
            continue

        try:
            issue = issue_manager.get_issue(issue_num)
        except Exception as e:  # pylint: disable=broad-exception-caught  # TODO: narrow exception type
            if (rl := to_rate_limit_error(e)) is not None:
                raise rl from e
            if issue_key in cache_data["issues"]:
                logger.warning(
                    f"Failed to fetch issue #{issue_num}: {e}, using cached version"
                )
            else:
                logger.warning(f"Failed to fetch issue #{issue_num}: {e}")
            continue

        if issue["number"] != 0:  # Valid issue
            if issue_key in cache_data["issues"]:
                logger.debug(f"Refreshed issue #{issue_num} in cache for {repo_name}")
            else:
                logger.debug(f"Fetched additional issue #{issue_num} for {repo_name}")
            cache_data["issues"][issue_key] = carry_over_links(
                issue, cache_data["issues"].get(issue_key)
            )
            cached_at[issue_key] = now_str
            fetched.add(issue_key)

    return fetched


def _put_back_session_issues(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    issue_manager: "IssueManager",
    additional_issue_numbers: list[int],
    cache_data: CacheData,
    fresh_dict: dict[str, IssueData],
    issues_snapshot: dict[str, IssueData],
    cached_at_snapshot: dict[str, str],
    fetched_keys: set[str],
    now: datetime,
) -> set[str]:
    """Put back cached session issues a full refresh cleared, if they still exist.

    Session issues missing from the ``state=open`` list are closed, deleted or
    transferred. Each is re-fetched once to tell them apart, except keys
    already fetched this call (put back with their new stamp). A confirmed
    issue is stored and stamped with ``now``; a deleted (``number == 0``) or
    transferred (``IssueIdentityMismatchError``) one is left out. Any other
    failure keeps the cached copy and its old stamp.

    Args:
        issue_manager: IssueManager for GitHub API calls
        additional_issue_numbers: Session issue numbers
        cache_data: Cache data after the full refresh (modified in place)
        fresh_dict: Issues returned by the full refresh, keyed by number
        issues_snapshot: Cached issues from before the full refresh
        cached_at_snapshot: ``cached_at`` stamps from before the full refresh
        fetched_keys: Keys fetched individually in step 2 of this call
        now: Current UTC timestamp

    Returns:
        The keys re-fetched and stored by this call.
    """
    stored: set[str] = set()
    now_str = format_for_cache(now)
    cached_at = cache_data.setdefault("cached_at", {})
    for issue_num in additional_issue_numbers:
        issue_key = str(issue_num)
        if issue_key in fresh_dict or issue_key not in issues_snapshot:
            continue
        if issue_key not in fetched_keys:
            try:
                issue = issue_manager.get_issue(issue_num)
            except IssueIdentityMismatchError as e:
                logger.info(f"Issue #{issue_num} dropped from cache: {e}")
                continue
            except Exception as e:  # pylint: disable=broad-exception-caught  # keep cached copy on any other failure
                if (rl := to_rate_limit_error(e)) is not None:
                    raise rl from e
                logger.warning(
                    f"Failed to re-check issue #{issue_num}: {e}, using cached version"
                )
            else:
                if issue["number"] == 0:
                    logger.info(f"Issue #{issue_num}: no longer exists in repository")
                    continue
                cache_data["issues"][issue_key] = carry_over_links(
                    issue, issues_snapshot[issue_key]
                )
                cached_at[issue_key] = now_str
                stored.add(issue_key)
                continue
        cache_data["issues"][issue_key] = issues_snapshot[issue_key]
        if issue_key in cached_at_snapshot:
            cached_at[issue_key] = cached_at_snapshot[issue_key]
    return stored


def _is_full_refresh_due(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    force_refresh: bool,
    last_checked: datetime | None,
    last_full_refresh: datetime | None,
    updates_covered_through: datetime | None,
    now: datetime,
    cache_refresh_minutes: int,
) -> bool:
    """Return True when the next refresh must be a full ``state=open`` refresh.

    A missing ``updates_covered_through`` (old-shape cache) self-heals via one
    full refresh.

    Args:
        force_refresh: Whether a full refresh is forced
        last_checked: Last cache check timestamp (or None)
        last_full_refresh: Last full refresh timestamp (or None)
        updates_covered_through: Parsed data cursor (or None)
        now: Current UTC timestamp
        cache_refresh_minutes: Full refresh threshold in minutes

    Returns:
        Whether a full refresh is due.
    """
    return bool(
        force_refresh
        or not last_checked
        or not last_full_refresh
        or not updates_covered_through
        or (now - last_full_refresh) > timedelta(minutes=cache_refresh_minutes)
    )


def _fetch_and_merge_issues(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    issue_manager: "IssueManager",
    cache_data: CacheData,
    repo_name: str,
    force_refresh: bool,
    last_checked: datetime | None,
    now: datetime,
    cache_refresh_minutes: int,
    last_full_refresh: datetime | None = None,
    updates_covered_through: datetime | None = None,
) -> tuple[list[IssueData], bool, datetime | None]:
    """Fetch fresh issues and merge into cache.

    Splits the wall-clock poll time (``last_checked``) from the data cursor
    (``updates_covered_through``). Incremental refreshes use the cursor minus a
    fixed ``SINCE_OVERLAP_MINUTES`` margin as the ``since`` floor, and the
    returned ``new_cursor`` is the honest high-water mark (max ``updated_at``
    actually observed in the incremental list), never wall-clock ``now``.

    Args:
        issue_manager: IssueManager for GitHub API calls
        cache_data: Current cache data (will be modified)
        repo_name: Repository name for logging
        force_refresh: Whether to force full refresh
        last_checked: Last cache check timestamp (or None)
        now: Current UTC timestamp
        cache_refresh_minutes: Full refresh threshold in minutes
        last_full_refresh: Last full refresh timestamp (or None)
        updates_covered_through: Parsed data cursor (max observed ``updated_at``)
            used as the ``since`` floor, or None for old-shape caches (which
            triggers a self-healing full refresh).

    Returns:
        Tuple of (fresh issues fetched from API, whether a full refresh was
        performed, new data cursor). ``new_cursor`` is ``now`` on full refresh,
        the max ``updated_at`` over the incremental list on incremental refresh,
        or None when the incremental list is empty (so the caller leaves the
        stored cursor unchanged).
    """
    is_full_refresh = _is_full_refresh_due(
        force_refresh,
        last_checked,
        last_full_refresh,
        updates_covered_through,
        now,
        cache_refresh_minutes,
    )

    # Fetch issues using appropriate method. _is_full_refresh_due is already True
    # when either timestamp is missing; the explicit checks narrow them below.
    if is_full_refresh or last_checked is None or updates_covered_through is None:
        refresh_type = "force" if force_refresh else "full"
        logger.debug(f"Full refresh for {repo_name} (type={refresh_type})")
        fresh_issues = issue_manager._list_issues_no_error_handling(
            state="open", include_pull_requests=False
        )
        _log_cache_metrics(
            "refresh",
            repo_name,
            refresh_type=refresh_type,
            issue_count=len(fresh_issues),
        )

        # Log staleness if we had cached data
        if cache_data["issues"]:
            fresh_dict = {str(issue["number"]): issue for issue in fresh_issues}
            _log_stale_cache_entries(cache_data["issues"], fresh_dict)

        # Clear cache on full refresh to remove closed issues. Rebuild the
        # cached_at sidecar from scratch too, dropping stale entries for issues
        # no longer returned (re-stamped from fresh_dict in get_all_cached_issues).
        cache_data["issues"] = {}
        cache_data["cached_at"] = {}

        # A full, unfiltered enumeration is a complete observation.
        new_cursor: datetime | None = now
    else:
        # Re-scan a short trailing window to absorb GitHub's since-index lag.
        since = updates_covered_through - timedelta(minutes=SINCE_OVERLAP_MINUTES)
        cache_age_minutes = int((now - last_checked).total_seconds() / 60)
        logger.debug(
            f"Incremental refresh for {repo_name} since {since} "
            f"(cursor={updates_covered_through}, overlap={SINCE_OVERLAP_MINUTES}m, "
            f"last_checked_age={cache_age_minutes}m)"
        )
        fresh_issues = issue_manager._list_issues_no_error_handling(
            state="all", include_pull_requests=False, since=since
        )
        _log_cache_metrics(
            "refresh",
            repo_name,
            refresh_type="incremental",
            issue_count=len(fresh_issues),
        )

        # Advance the cursor from the max updated_at actually observed, not
        # wall-clock now. None values are filtered; an empty list leaves the
        # cursor unchanged (an empty response is exactly the lag hiding a write).
        stamps = [
            parse_iso_timestamp(updated)
            for issue in fresh_issues
            if (updated := issue.get("updated_at"))
        ]
        new_cursor = max(stamps) if stamps else None
        min_stamp = min(stamps) if stamps else None
        max_stamp = max(stamps) if stamps else None
        gap = new_cursor - updates_covered_through if new_cursor is not None else None
        logger.debug(
            f"Incremental result for {repo_name}: count={len(fresh_issues)}, "
            f"updated_at min={min_stamp} max={max_stamp}, "
            f"cursor {updates_covered_through} -> {new_cursor} (gap={gap}), "
            f"numbers={[issue['number'] for issue in fresh_issues]}"
        )

    return fresh_issues, is_full_refresh, new_cursor


def _save_fetched_keeping_parents(
    repo_identifier: RepoIdentifier,
    cache_data: CacheData,
    fetched_keys: set[str],
    prev_parents: Mapping[str, IssueParentData | None],
    loaded: Mapping[str, IssueData],
) -> None:
    """Write the step-2 entries for a save that skips the link step.

    The link step didn't run, so the file keeps each cached entry's old
    ``parent``; the next poll that re-reads the child still sees the change
    against ``prev_parents`` and re-lists the old and the new parent.
    ``cache_data`` itself keeps the fetched ``parent``. Runs under the cache
    lock; a label written by another process since the load wins.

    Args:
        repo_identifier: The cached repository
        cache_data: Cache data holding the fetched entries and stamps
        fetched_keys: Keys fetched individually in step 2
        prev_parents: Each key's ``parent`` as cached before this call
        loaded: The entries as loaded, before step 2; the conflict baseline
    """
    merge_into_cache_file(
        _get_cache_file_path(repo_identifier),
        keep_cached_parents(
            {k: cache_data["issues"][k] for k in fetched_keys}, prev_parents
        ),
        {k: cache_data["cached_at"][k] for k in fetched_keys},
        loaded=loaded,
    )


def get_all_cached_issues(  # pylint: disable=too-many-locals
    repo_identifier: RepoIdentifier,
    issue_manager: "IssueManager",
    force_refresh: bool = False,
    cache_refresh_minutes: int = 1440,
    additional_issues: list[int] | None = None,
) -> list[IssueData]:
    """Get all cached issues using cache for performance and duplicate protection.

    This function handles:
    - Cache loading and saving
    - Duplicate protection (skip if checked < 50 seconds ago)
    - Refresh strategy (full vs incremental based on age)
    - Fetching fresh issues from GitHub API
    - Merging fresh issues into cache

    Args:
        repo_identifier: RepoIdentifier for the repository
        issue_manager: IssueManager for GitHub API calls
        force_refresh: Bypass cache entirely
        cache_refresh_minutes: Full refresh threshold (default: 1440 = 24 hours)
        additional_issues: Extends the full refresh with known closed issues.
                          Full refresh uses state="open" so closed issues are never returned.
                          Pass session issue numbers here; each is fetched individually
                          (before the duplicate protection check) only when not cached,
                          its cached_at is missing/stale, or force_refresh is set. When a
                          full refresh runs, cached ones are not fetched up front; those
                          missing from the open list are re-checked once and put back,
                          unless deleted or transferred.

    Returns:
        List of ALL cached issues (unfiltered). Caller is responsible for filtering.
        Returns empty list if duplicate protection triggers.

    Raises:
        GitHubRateLimitError: If the GitHub API reports a rate limit during
            the fetch, whether raised as such or converted from the underlying
            API exception. Rate limits propagate instead of returning stale cache.

    Note:
        Other API failures return the stale cache; the caller (thin wrapper)
        should handle fallback to direct API fetch.
    """
    # Step 1: Load cache
    cache_data = _load_cache_file(_get_cache_file_path(repo_identifier))
    # Conflict baseline for the locked merge; entries are replaced, never mutated.
    loaded = dict(cache_data["issues"])
    repo_name = repo_identifier.repo_name
    # Taken before step 2 overwrites fetched entries; issues_snapshot is too
    # late for them. A changed parent re-lists the old parent too.
    prev_parents = {k: v.get("parent") for k, v in cache_data["issues"].items()}

    # Log cache metrics
    _log_cache_metrics(
        "miss" if not cache_data["last_checked"] else "hit",
        repo_name,
        reason="no_cache" if not cache_data["last_checked"] else "cache_found",
    )

    # Parse last_checked timestamp
    last_checked = None
    if cache_data["last_checked"]:
        try:
            last_checked = parse_iso_timestamp(cache_data["last_checked"])
        except ValueError as e:
            logger.debug(
                f"Invalid timestamp in cache: {cache_data['last_checked']}, error: {e}"
            )

    # Parse last_full_refresh timestamp
    last_full_refresh = None
    last_full_refresh_str = cache_data.get("last_full_refresh")
    if last_full_refresh_str:
        try:
            last_full_refresh = parse_iso_timestamp(last_full_refresh_str)
        except ValueError as e:
            logger.debug(
                f"Invalid last_full_refresh in cache: {last_full_refresh_str}, error: {e}"
            )

    # An outdated schema version forces one full refresh. Clearing the parsed
    # value makes both _is_full_refresh_due callers below agree on it.
    version = cache_data.get("version")
    if (
        not isinstance(version, int)
        or isinstance(version, bool)
        or version < CACHE_SCHEMA_VERSION
    ):
        logger.debug(
            f"Outdated cache schema version {version!r} (current "
            f"{CACHE_SCHEMA_VERSION}) for {repo_name}, forcing full refresh"
        )
        last_full_refresh = None

    # Parse updates_covered_through data cursor (like last_full_refresh). A
    # missing or malformed value stays None and self-heals via a full refresh.
    updates_covered_through = None
    updates_covered_through_str = cache_data.get("updates_covered_through")
    if updates_covered_through_str:
        try:
            updates_covered_through = parse_iso_timestamp(updates_covered_through_str)
        except ValueError as e:
            logger.debug(
                f"Invalid updates_covered_through in cache: "
                f"{updates_covered_through_str}, error: {e}"
            )

    now = now_utc()
    duplicate_protected = bool(
        not force_refresh
        and last_checked
        and is_within_duration(last_checked, DUPLICATE_PROTECTION_SECONDS, now)
    )
    full_refresh_will_run = not duplicate_protected and _is_full_refresh_due(
        force_refresh,
        last_checked,
        last_full_refresh,
        updates_covered_through,
        now,
        cache_refresh_minutes,
    )

    # Step 2: Fetch additional issues BEFORE duplicate protection check. When a
    # full refresh runs in this call, cached ones are left to step 5b: the open
    # list restamps open ones, and step 5b re-checks the rest once.
    fetched_keys: set[str] = set()
    if additional_issues:
        logger.debug(
            f"Checking {len(additional_issues)} additional issues for {repo_name}"
        )
        to_fetch = [
            n
            for n in additional_issues
            if not full_refresh_will_run or str(n) not in cache_data["issues"]
        ]
        fetched_keys = _fetch_additional_issues(
            issue_manager,
            to_fetch,
            repo_name,
            cache_data,
            now,
            cache_refresh_minutes,
            force_refresh,
        )
        if fetched_keys:
            logger.debug(
                f"Fetched {len(fetched_keys)} additional issues into cache for {repo_name}"
            )

    # Step 3: Check duplicate protection (50 second window)
    if duplicate_protected and last_checked is not None:
        age_seconds = int((now - last_checked).total_seconds())
        _log_cache_metrics(
            "hit",
            repo_name,
            age_minutes=0,
            reason=f"duplicate_protection_{age_seconds}s",
        )
        logger.debug(f"Skipping {repo_name} - checked {age_seconds}s ago")
        _save_fetched_keeping_parents(
            repo_identifier, cache_data, fetched_keys, prev_parents, loaded
        )
        return list(cache_data["issues"].values())

    # Save snapshots BEFORE fetch (in case full refresh clears cache_data["issues"]
    # and cached_at). Taken after step 2, so fetched keys carry the new stamp.
    issues_snapshot = dict(cache_data["issues"])
    cached_at_snapshot = dict(cache_data.get("cached_at", {}))

    try:
        # Step 4: Fetch and merge issues
        fresh_issues, was_full_refresh, new_cursor = _fetch_and_merge_issues(
            issue_manager,
            cache_data,
            repo_name,
            force_refresh,
            last_checked,
            now,
            cache_refresh_minutes,
            last_full_refresh,
            updates_covered_through,
        )

        # Step 5: Update cache with fresh data. The previous entry comes from
        # the snapshot: a full refresh has already cleared cache_data["issues"].
        fresh_dict = {str(issue["number"]): issue for issue in fresh_issues}
        for issue_key, issue in fresh_dict.items():
            cache_data["issues"][issue_key] = carry_over_links(
                issue, issues_snapshot.get(issue_key)
            )

        # Step 5b: Put back session issues the full refresh cleared (closed
        # session issues are never in the state=open list), dropping deleted or
        # transferred ones. Issues in fresh_dict keep the fresh version.
        # Note: additional issues are fetched by number, bypassing `since`, so
        # they must never feed the data cursor (new_cursor already excludes them).
        put_back_keys: set[str] = set()
        if was_full_refresh and additional_issues:
            put_back_keys = _put_back_session_issues(
                issue_manager,
                additional_issues,
                cache_data,
                fresh_dict,
                issues_snapshot,
                cached_at_snapshot,
                fetched_keys,
                now,
            )

        # Step 5b2: Re-read open issues cached as blocked, then cached issues
        # the is:blocked search reports as newly blocked; dependency changes
        # don't move updated_at, so the incremental list misses them. One skip
        # set keeps any issue from being read twice in this call.
        blocked_keys: set[str] = set()
        newly_blocked_keys: set[str] = set()
        if not was_full_refresh:
            skip = set(fresh_dict) | fetched_keys
            blocked_keys = reread_blocked_issues(issue_manager, cache_data, skip, now)
            skip |= blocked_keys
            newly_blocked_keys = reread_newly_blocked_issues(
                issue_manager, repo_identifier, cache_data, skip, now
            )

        # Step 5b3: Link lists. Runs on full and incremental refresh and never
        # changes cached_at. A full refresh re-lists every open issue with a
        # non-zero count, which catches a link swapped for another. Every
        # issue read in this call triggers a sub-issue re-list of its parent.
        reread_keys = (
            set(fresh_dict)
            | fetched_keys
            | put_back_keys
            | blocked_keys
            | newly_blocked_keys
        )
        before_links = dict(cache_data["issues"])
        update_cache_links(
            issue_manager,
            repo_identifier,
            cache_data,
            reread_keys,
            prev_parents,
            force=was_full_refresh,
        )

        # Step 5c: Stamp the cached_at sidecar for every issue in fresh_dict. On
        # full refresh cached_at was reset to {} in _fetch_and_merge_issues, so
        # this (with step 5b) rebuilds it from scratch.
        now_str = format_for_cache(now)
        cached_at = cache_data.setdefault("cached_at", {})
        for issue_key in fresh_dict:
            cached_at[issue_key] = now_str
        cache_data["version"] = CACHE_SCHEMA_VERSION

        cache_data["last_checked"] = format_for_cache(now)
        if new_cursor is not None:
            cache_data["updates_covered_through"] = format_for_cache(new_cursor)
        if was_full_refresh:
            cache_data["last_full_refresh"] = format_for_cache(now)

        # Step 6: Merge into the file under the cache lock, so writes other
        # processes made since the load survive. A full refresh cleared the
        # cache, so every remaining key was fetched or put back. Link-only
        # keys are those update_cache_links replaced. A lock failure returns
        # False here and never reaches the API-failure path below.
        issues = cache_data["issues"]
        fetched = set(issues) if was_full_refresh else reread_keys & issues.keys()
        link_only = {
            k for k, v in issues.items() if v is not before_links.get(k)
        } - fetched
        updates: dict[str, IssueData | None] = {k: issues[k] for k in fetched}
        updates.update(dict.fromkeys(issues_snapshot.keys() - issues.keys()))
        if merge_into_cache_file(
            _get_cache_file_path(repo_identifier),
            updates,
            {k: cached_at[k] for k in fetched if k in cached_at},
            loaded=loaded,
            link_only={k: issues[k] for k in link_only},
            metadata=cache_data,
        ):
            _log_cache_metrics("save", repo_name, total_issues=len(issues))
    except GitHubRateLimitError:
        # Already converted (e.g. step 5b); keep its original __cause__.
        raise
    except Exception as e:  # pylint: disable=broad-exception-caught
        if (rl := to_rate_limit_error(e)) is not None:
            raise rl from e
        logger.warning("API fetch failed for %s, returning stale cache", repo_name)
        cache_data["issues"] = issues_snapshot
        cache_data["cached_at"] = cached_at_snapshot
        _save_fetched_keeping_parents(
            repo_identifier, cache_data, fetched_keys, prev_parents, loaded
        )
        return list(cache_data["issues"].values())

    # Step 7: Return ALL cached issues (unfiltered)
    all_cached_issues = list(cache_data["issues"].values())
    _log_cache_metrics(
        "hit",
        repo_name,
        age_minutes=(
            int((now - last_checked).total_seconds() / 60) if last_checked else 0
        ),
        issue_count=len(all_cached_issues),
    )
    logger.debug(f"Cache returned {len(all_cached_issues)} issues for {repo_name}")
    return all_cached_issues
