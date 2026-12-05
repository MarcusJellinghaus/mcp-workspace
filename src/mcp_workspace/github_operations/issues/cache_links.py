"""Link fields of cached issues: blocked-by lists and sub-issue lists.

An issue read from the API carries only the payload counts, never the
``blocked_by`` / ``sub_issues`` lists or the counts they were listed at.
``carry_over_links`` keeps those fields when a cache writer replaces an entry.
``update_cache_links`` is the poll's link step: ``link_action`` decides per
entry and kind whether to list, clear or keep, ``apply_link`` does it.

A parent's sub-issue counts lag, so a re-read child (its current and its
previously cached ``parent``) triggers a re-list of the parent. A triggered
re-list that fails or is cut off by a rate limit leaves the
``sub_issues_relist_pending`` marker on the parent; the next poll lists it.

This module must never import ``cache`` or ``cache_dependencies``: both
import it.
"""

import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal, cast

from mcp_workspace.utils.repo_identifier import RepoIdentifier

from ..caching.errors import GitHubRateLimitError, to_rate_limit_error
from ._cache_io import CacheData, _log_cache_metrics
from .types import DependencyRef, IssueData, IssueParentData, IssueRefData

if TYPE_CHECKING:
    from .manager import IssueManager

logger = logging.getLogger(__name__)

LinkKind = Literal["blocked_by", "sub_issues"]
LinkAction = Literal["list", "clear", "keep"]

# Link kinds the poll's link step maintains, in this order per entry.
_KINDS: tuple[LinkKind, ...] = ("blocked_by", "sub_issues")

_PENDING = "sub_issues_relist_pending"

# Cached-only fields an API read never returns; every entry writer keeps them.
LINK_FIELDS: tuple[str, ...] = (
    "blocked_by",
    "sub_issues",
    "blocked_by_listed",
    "sub_issues_listed",
    _PENDING,
)


def carry_over_links(new: IssueData, previous: IssueData | None) -> IssueData:
    """Return new with the previous entry's link fields; never mutates either.

    A field ``new`` already holds keeps its own value.

    Args:
        new: The entry about to be written
        previous: The cached entry it replaces, or None

    Returns:
        ``new`` itself when there is nothing to carry, else a new dict.
    """
    if not previous:
        return new
    prev: Mapping[str, object] = previous
    current: Mapping[str, object] = new
    carried = {
        field: prev[field]
        for field in LINK_FIELDS
        if field in prev and field not in current
    }
    if not carried:
        return new
    return cast(IssueData, {**current, **carried})


def ref_data(ref: DependencyRef) -> IssueRefData:
    """Convert a listed DependencyRef into its cached form.

    Args:
        ref: The listed link

    Returns:
        The ``IssueRefData`` dict stored in the cache.
    """
    return IssueRefData(
        repo_full_name=ref.repo_full_name, number=ref.number, state=ref.state
    )


def _payload_counts(entry: IssueData, kind: LinkKind) -> dict[str, int | None]:
    """Return the entry's payload counts for ``kind``, as stored at listing time."""
    if kind == "blocked_by":
        return {
            "open": entry.get("blocked_by_open"),
            "total": entry.get("blocked_by_total"),
        }
    return {
        "total": entry.get("sub_issues_total"),
        "completed": entry.get("sub_issues_completed"),
    }


def link_action(
    entry: IssueData, kind: LinkKind, *, force: bool, triggered: bool = False
) -> LinkAction:
    """Decide whether the entry's ``kind`` list is listed, cleared or kept.

    The first matching rule wins:
    1. entry not open → keep
    2. ``triggered``, or for sub-issues the ``sub_issues_relist_pending``
       marker → list; overrides both count gates
    3. payload total unknown (None) → keep; unknown is not zero
    4. not ``force`` and payload counts equal the stored ones → keep. Runs
       before the zero clear, so a list a triggered re-list found while the
       payload still said 0 survives later untriggered polls.
    5. total 0 → clear when the entry holds the list or stored counts
    6. otherwise (``force``, or counts differ) → list

    Args:
        entry: The cached entry
        kind: Which link list
        force: Re-list even when the counts equal the stored ones
        triggered: An outside event requires a re-list

    Returns:
        "list", "clear" or "keep".
    """
    if entry.get("state") != "open":
        return "keep"
    if triggered or (kind == "sub_issues" and entry.get(_PENDING)):
        return "list"
    counts = _payload_counts(entry, kind)
    if counts["total"] is None:
        return "keep"
    listed_field = f"{kind}_listed"
    fields: Mapping[str, object] = entry
    if not force and counts == fields.get(listed_field):
        return "keep"
    if counts["total"] == 0:
        return "clear" if (kind in fields or listed_field in fields) else "keep"
    return "list"


def apply_link(
    manager: "IssueManager",
    repo_full_name: str,
    entry: IssueData,
    kind: LinkKind,
    action: LinkAction,
) -> IssueData:
    """Apply ``action`` to the entry's ``kind`` list.

    Args:
        manager: IssueManager for the listing call
        repo_full_name: "owner/repo" of the entry
        entry: The cached entry; never mutated
        kind: Which link list
        action: Result of ``link_action``

    Returns:
        A new dict for "list" / "clear"; the entry itself for "keep" and when
        a listing fails with anything but a rate limit (old list and stored
        counts kept, so the next poll retries). A sub-issue "list" or "clear"
        drops the ``sub_issues_relist_pending`` marker.

    Raises:
        GitHubRateLimitError: The listing hit a rate limit (raw ones converted).
        ValueError: ``kind`` is not a supported link kind.
    """
    if action == "keep":
        return entry
    if kind not in _KINDS:
        raise ValueError(f"Unsupported link kind: {kind!r}")
    listed_field = f"{kind}_listed"
    # A successful listing or a clear settles any pending sub-issue re-list.
    settled = {_PENDING} if kind == "sub_issues" else set()
    if action == "clear":
        dropped = {kind, listed_field} | settled
        return cast(IssueData, {k: v for k, v in entry.items() if k not in dropped})
    number = entry["number"]
    try:
        listed = (
            manager.list_sub_issue_refs(repo_full_name, number)
            if kind == "sub_issues"
            else manager.list_dependencies(repo_full_name, number, kind)
        )
        refs = [ref_data(ref) for ref in listed]
    except GitHubRateLimitError:
        raise
    except Exception as e:  # pylint: disable=broad-exception-caught  # keep old list
        if (rl := to_rate_limit_error(e)) is not None:
            raise rl from e
        logger.warning(
            f"Listing {kind} of issue #{entry['number']} in {repo_full_name} "
            f"failed: {e}; keeping the cached list"
        )
        return entry
    updated: dict[str, Any] = {k: v for k, v in entry.items() if k not in settled}
    updated[kind] = refs
    updated[listed_field] = _payload_counts(entry, kind)
    return cast(IssueData, updated)


def _parents_to_relist(
    cache_data: CacheData,
    repo_full_name: str,
    reread_keys: set[str],
    prev_parents: Mapping[str, IssueParentData | None],
) -> set[str]:
    """Return the keys of cached parents a re-read child triggers a re-list for.

    A child marks both its current ``parent`` and the one cached before this
    poll, so re-parenting and unlinking re-list the old parent too. Parents in
    another repo or not cached are skipped; ``link_action`` skips closed ones.

    Args:
        cache_data: Cache data after this poll's reads
        repo_full_name: "owner/repo" of the cache
        reread_keys: Keys read from the API in this poll
        prev_parents: Each key's ``parent`` as cached before this poll

    Returns:
        The parent keys to re-list.
    """
    issues = cache_data["issues"]
    repo = repo_full_name.lower()
    marked: set[str] = set()
    for key in reread_keys & issues.keys():
        for parent in (issues[key].get("parent"), prev_parents.get(key)):
            if not parent or parent["repo"].lower() != repo:
                continue
            parent_key = str(parent["number"])
            if parent_key in issues:
                marked.add(parent_key)
    return marked


def keep_cached_parents(
    entries: Mapping[str, IssueData],
    prev_parents: Mapping[str, IssueParentData | None],
) -> dict[str, IssueData]:
    """Return entries with each previously cached key's parent reset.

    Never mutates an entry. For saves that skip the link step: the file
    keeps the old ``parent``, so the next poll that re-reads the child still
    sees the change against its ``prev_parents`` and re-lists the old and the
    new parent.

    Args:
        entries: Entries to write, keyed by issue number as string
        prev_parents: Each key's ``parent`` as cached before this poll

    Returns:
        A new mapping; a key in ``prev_parents`` maps to a new dict holding
        the cached ``parent`` (``None`` included), any other key to its entry.
    """
    return {
        key: (
            cast(IssueData, {**entry, "parent": prev_parents[key]})
            if key in prev_parents
            else entry
        )
        for key, entry in entries.items()
    }


def update_cache_links(
    manager: "IssueManager",
    repo_identifier: RepoIdentifier,
    cache_data: CacheData,
    reread_keys: set[str],
    prev_parents: Mapping[str, IssueParentData | None],
    *,
    force: bool,
) -> int:
    """List, clear or keep the link lists of every cached entry, in place.

    Entries are replaced by new dicts, never written into. Parents of
    re-read children get a triggered sub-issue re-list; one that fails, or is
    not reached because a rate limit stopped the step, gets the
    ``sub_issues_relist_pending`` marker so the next poll lists it.

    Never raises a rate limit: the caller would discard the whole refresh.
    A rate limit stops the step with a warning; lists done so far stay.

    Args:
        manager: IssueManager for the listing calls
        repo_identifier: The cached repository
        cache_data: Cache data whose entries are updated in place
        reread_keys: Keys read from the API in this poll
        prev_parents: Each key's ``parent`` as cached before this poll
        force: Re-list every open entry with a non-zero count (full refresh)

    Returns:
        The number of listing calls made.
    """
    repo_full_name = repo_identifier.full_name
    issues = cache_data["issues"]
    triggered = _parents_to_relist(
        cache_data, repo_full_name, reread_keys, prev_parents
    )
    sub_issues_listed: set[str] = set()
    calls = 0
    try:
        for key in list(issues):
            for kind in _KINDS:
                entry = issues[key]
                is_triggered = kind == "sub_issues" and key in triggered
                action = link_action(entry, kind, force=force, triggered=is_triggered)
                if action == "list":
                    calls += 1
                result = apply_link(manager, repo_full_name, entry, kind, action)
                if kind == "sub_issues" and action == "list":
                    if result is not entry:
                        sub_issues_listed.add(key)
                    elif is_triggered:
                        # apply_link returns the entry itself only on failure
                        result = cast(IssueData, {**entry, _PENDING: True})
                issues[key] = result
    except GitHubRateLimitError as e:
        logger.warning(
            f"Rate limit while listing issue links for {repo_full_name}: {e}; "
            "the remaining lists are kept until the next poll"
        )
        for key in triggered - sub_issues_listed:
            entry = issues[key]
            if entry.get("state") == "open" and not entry.get(_PENDING):
                issues[key] = cast(IssueData, {**entry, _PENDING: True})
    _log_cache_metrics("links", repo_identifier.repo_name, calls=calls)
    return calls
