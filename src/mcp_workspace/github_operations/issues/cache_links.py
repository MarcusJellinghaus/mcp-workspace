"""Link fields of cached issues: blocked-by lists and sub-issue lists.

An issue read from the API carries only the payload counts, never the
``blocked_by`` / ``sub_issues`` lists or the counts they were listed at.
``carry_over_links`` keeps those fields when a cache writer replaces an entry.
``update_cache_links`` is the poll's link step: ``link_action`` decides per
entry and kind whether to list, clear or keep, ``apply_link`` does it.

A parent's sub-issue counts lag, so a re-read child triggers a re-list of its
parent when the cached list can be stale: the child moved (old and new parent),
its ``updated_at`` changed, the parent's cached list lacks it at its state, or
the poll is a full refresh. Reading alone is no reason: every poll returns the
last changed issue again. ``updated_at`` is compared because activity on one
child refreshes the whole list; the cached list is compared because
``update_cached_issue`` and saves that skip the link step store a child's new
state without listing the parent. A triggered re-list that fails or is cut off
by a rate limit leaves the ``sub_issues_relist_pending`` marker on the parent;
the next poll lists it.

``refresh_issue_in_cache`` re-reads one issue and writes only its entry and
the sub-issue refs of its old and new parent, through the same gate.
``update_cached_issue`` writes an issue the caller already read over its
existing entry, without any listing call.

This module must never import ``cache`` or ``cache_dependencies``: both
import it.
"""

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from github.GithubException import GithubException

from mcp_workspace.utils.repo_identifier import RepoIdentifier
from mcp_workspace.utils.timezone_utils import format_for_cache, now_utc

from ..base_manager import IssueIdentityMismatchError
from ..caching._store import run_locked
from ..caching.errors import (
    GitHubRateLimitError,
    rate_limit_guard,
    to_rate_limit_error,
)
from ._cache_io import (
    CacheData,
    _get_cache_file_path,
    _load_cache_file,
    _log_cache_metrics,
    _parsed_timestamp,
    _save_cache_file,
    merge_into_cache_file,
)
from .types import (
    LINK_FIELDS,
    DependencyRef,
    IssueData,
    IssueParentData,
    IssueRefData,
)

if TYPE_CHECKING:
    from .manager import IssueManager

logger = logging.getLogger(__name__)

LinkKind = Literal["blocked_by", "sub_issues"]
LinkAction = Literal["list", "clear", "keep"]

# Link kinds the poll's link step maintains, in this order per entry.
_KINDS: tuple[LinkKind, ...] = ("blocked_by", "sub_issues")

_PENDING = "sub_issues_relist_pending"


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
    4. payload counts equal the stored ones, and either not ``force`` or
       total 0 → keep. Runs before the zero clear, so a list a triggered
       re-list found while the payload still said 0 survives later polls,
       forced ones included (full refresh, ``refresh_issue_in_cache``).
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
    if counts == fields.get(listed_field) and (not force or counts["total"] == 0):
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


def _cached_parent_key(
    parent: IssueParentData | None,
    issues: Mapping[str, IssueData],
    repo_full_name: str,
) -> str | None:
    """Return the cache key of a same-repo, cached parent, else None."""
    if not parent or parent["repo"].lower() != repo_full_name.lower():
        return None
    key = str(parent["number"])
    return key if key in issues else None


def _is_listed(parent: IssueData, repo_full_name: str, child: IssueData) -> bool:
    """Return True when the parent's cached list has the child at its state."""
    repo = repo_full_name.lower()
    return any(
        ref["repo_full_name"].lower() == repo
        and ref["number"] == child["number"]
        and ref["state"] == child["state"]
        for ref in parent.get("sub_issues") or []
    )


def _parents_to_relist(
    cache_data: CacheData,
    repo_full_name: str,
    reread_keys: set[str],
    previous: Mapping[str, IssueData],
    *,
    force: bool,
) -> set[str]:
    """Return the keys of cached parents whose sub-issue list can be stale.

    A child whose ``parent`` changed marks the old and the new parent. It
    marks its current parent also when ``force`` is set, its ``updated_at``
    changed, or the parent's cached list lacks it at its state. Both of the
    latter are needed: activity on one child refreshes the whole list, and
    ``update_cached_issue`` / ``_save_fetched_keeping_parents`` store a child's
    new state without listing the parent. A child with no previous entry counts
    as neither moved nor updated. Parents in another repo or not cached are
    skipped; ``link_action`` skips closed ones.

    Args:
        cache_data: Cache data after this poll's reads
        repo_full_name: "owner/repo" of the cache
        reread_keys: Keys read from the API in this poll
        previous: The entries as cached before this poll
        force: The poll is a full refresh

    Returns:
        The parent keys to re-list.
    """
    issues = cache_data["issues"]
    marked: set[str] = set()
    for key in reread_keys & issues.keys():
        child, old = issues[key], previous.get(key)
        parent = _cached_parent_key(child.get("parent"), issues, repo_full_name)
        old_parent = (
            _cached_parent_key(old.get("parent"), issues, repo_full_name)
            if old is not None
            else parent
        )
        moved = old_parent != parent
        if moved and old_parent:
            marked.add(old_parent)
        if parent and (
            force
            or moved
            or (old is not None and old.get("updated_at") != child.get("updated_at"))
            or not _is_listed(issues[parent], repo_full_name, child)
        ):
            marked.add(parent)
    return marked


def keep_cached_parents(
    entries: Mapping[str, IssueData],
    prev_parents: Mapping[str, IssueParentData | None],
) -> dict[str, IssueData]:
    """Return entries with each previously cached key's parent reset.

    Never mutates an entry. For saves that skip the link step: the file
    keeps the old ``parent``, so the next poll that re-reads the child still
    sees the change against its previous entry and re-lists the old and the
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
    previous: Mapping[str, IssueData],
    *,
    force: bool,
) -> int:
    """List, clear or keep the link lists of every cached entry, in place.

    Entries are replaced by new dicts, never written into. A parent whose
    sub-issue list a re-read child shows to be possibly stale (see
    ``_parents_to_relist``: its ``updated_at`` and the cached list are both
    compared) gets a triggered re-list; one that fails, or is not reached
    because a rate limit stopped the step, gets the
    ``sub_issues_relist_pending`` marker so the next poll lists it.

    Never raises a rate limit: the caller would discard the whole refresh.
    A rate limit stops the step with a warning; lists done so far stay.

    Args:
        manager: IssueManager for the listing calls
        repo_identifier: The cached repository
        cache_data: Cache data whose entries are updated in place
        reread_keys: Keys read from the API in this poll
        previous: The entries as cached before this poll
        force: Re-list every open entry with a non-zero count (full refresh)

    Returns:
        The number of listing calls made.
    """
    repo_full_name = repo_identifier.full_name
    issues = cache_data["issues"]
    triggered = _parents_to_relist(
        cache_data, repo_full_name, reread_keys, previous, force=force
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


def _refresh_parent_keys(
    issues: Mapping[str, IssueData],
    repo_full_name: str,
    key: str,
    parents: tuple[IssueParentData | None, ...],
) -> list[str]:
    """Return the distinct cached same-repo parent keys, never ``key`` itself."""
    keys: list[str] = []
    for parent in parents:
        parent_key = _cached_parent_key(parent, issues, repo_full_name)
        if parent_key and parent_key != key and parent_key not in keys:
            keys.append(parent_key)
    return keys


def refresh_issue_in_cache(
    repo_identifier: RepoIdentifier, issue_manager: "IssueManager", number: int
) -> IssueData | None:
    """Re-read one issue; write only its entry and its parents' sub-issue refs.

    The issue's own link lists are re-listed whenever their count is non-zero
    (``force``). Its current parent, and its previously cached parent when that
    differs, get a triggered sub-issue re-list (same repo, cached, open);
    without the old parent's re-list, the new ``parent`` written here would
    hide the change from the next poll. A parent re-list that fails or is cut
    off by a rate limit leaves the ``sub_issues_relist_pending`` marker, so the
    next poll lists it. Parent entries keep their ``cached_at`` stamp.

    Never touches ``last_checked``, ``updates_covered_through``,
    ``last_full_refresh`` or ``version``. The write runs under the cache lock;
    a label another process wrote since the load wins, for the own entry and
    for the parents. A lock failure leaves the file unchanged and still
    returns the entry.

    Args:
        repo_identifier: The cached repository
        issue_manager: IssueManager for the read and the listing calls
        number: Issue number to refresh

    Returns:
        The written entry with its link fields, or None when the issue is
        gone (404 / 410) or was transferred, and its entry was dropped.

    Raises:
        GitHubRateLimitError: A rate limit on the read (nothing written) or
            on a listing (the entry is written first).
        GithubException: Any API error but 404 / 410 on the read, unchanged
            (network errors propagate unchanged too); nothing written.
        ValueError: The number is invalid or names a pull request.
        RuntimeError: The repository cannot be resolved.
    """  # noqa: DOC502  # ValueError / RuntimeError come from the issue read
    path = _get_cache_file_path(repo_identifier)
    cached = _load_cache_file(path)["issues"]
    key = str(number)
    repo_full_name = repo_identifier.full_name
    try:
        # Rate limits leave as GitHubRateLimitError; everything else unchanged.
        with rate_limit_guard():
            # pylint: disable-next=protected-access
            issue = issue_manager._get_issue_no_error_handling(number)
    # IssueIdentityMismatchError is a ValueError: caught here, so it is never
    # mistaken for the PR ValueError, which propagates unchanged.
    except IssueIdentityMismatchError as e:
        logger.info(f"Issue #{number} in {repo_full_name} was transferred: {e}")
        merge_into_cache_file(path, {key: None}, {}, loaded=cached)
        return None
    except GithubException as e:
        if e.status not in (404, 410):
            raise
        logger.info(f"Issue #{number} in {repo_full_name} is gone ({e.status})")
        merge_into_cache_file(path, {key: None}, {}, loaded=cached)
        return None

    previous = cached.get(key)
    entry = carry_over_links(issue, previous)
    updates: dict[str, IssueData | None] = {key: entry}
    new_parent = entry.get("parent")
    old_parent = previous.get("parent") if previous else None
    parent_keys = _refresh_parent_keys(
        cached,
        repo_full_name,
        key,
        (new_parent, old_parent if old_parent != new_parent else None),
    )
    done: set[str] = set()
    rate_limited: GitHubRateLimitError | None = None
    try:
        for kind in _KINDS:
            action = link_action(entry, kind, force=True)
            if action != "keep":
                entry = apply_link(issue_manager, repo_full_name, entry, kind, action)
                updates[key] = entry
        for parent_key in parent_keys:
            parent = cached[parent_key]
            action = link_action(parent, "sub_issues", force=True, triggered=True)
            if action == "keep":
                done.add(parent_key)
                continue
            result = apply_link(
                issue_manager, repo_full_name, parent, "sub_issues", action
            )
            # apply_link returns the entry itself only on a failed listing
            if result is not parent:
                updates[parent_key] = result
                done.add(parent_key)
    except GitHubRateLimitError as e:
        rate_limited = e
    for parent_key in parent_keys:
        parent = cached[parent_key]
        if parent_key not in done and parent.get("state") == "open":
            updates[parent_key] = cast(IssueData, {**parent, _PENDING: True})
    merge_into_cache_file(
        path, updates, {key: format_for_cache(now_utc())}, loaded=cached
    )
    if rate_limited is not None:
        raise rate_limited
    return entry


def read_cached_issues(repo_identifier: RepoIdentifier) -> dict[str, IssueData]:
    """Return the cached entries as on disk now; never raises.

    The baseline a caller reads before loading an issue from GitHub, passed to
    ``update_cached_issue`` as ``loaded``.

    Args:
        repo_identifier: The cached repository

    Returns:
        Entries keyed by issue number as string; empty when there is no file.
    """
    return _load_cache_file(_get_cache_file_path(repo_identifier))["issues"]


def _not_newer(disk_updated_at: Any, issue_updated_at: Any) -> bool:
    """Return True when the disk entry is not newer than the read issue.

    An unparseable timestamp on either side returns False, so nothing is written.
    """
    disk_at = _parsed_timestamp(disk_updated_at)
    issue_at = _parsed_timestamp(issue_updated_at)
    if disk_at is None or issue_at is None:
        return False
    return disk_at <= issue_at


def update_cached_issue(
    repo_identifier: RepoIdentifier, issue: IssueData, loaded: Mapping[str, IssueData]
) -> bool:
    """Write a freshly read issue over its existing cache entry; never raises.

    Skipped when the entry is missing (a removed entry must not come back) or
    its ``updated_at`` is newer than the issue's, or either is unparseable.
    The cached ``parent`` and link lists are kept: the poll compares the old
    and the new parent to notice moved sub-issues. When the disk entry differs
    from ``loaded`` (another process wrote it since the baseline), the disk
    labels win. Stamps ``cached_at``; ``last_checked`` and the other poll
    stamps stay as on disk.

    Args:
        repo_identifier: The cached repository
        issue: The issue as just read from GitHub
        loaded: The entries as read before the GitHub load; the conflict baseline

    Returns:
        True when saved; False when skipped or failed.
    """
    key = str(issue.get("number"))
    try:
        path = _get_cache_file_path(repo_identifier)
        return run_locked(path, lambda: _write_over_entry(path, key, issue, loaded))
    except Exception:  # pylint: disable=broad-exception-caught  # never fail a view
        logger.debug(f"Cache update for issue #{key} skipped", exc_info=True)
        return False


def _write_over_entry(
    path: Path, key: str, issue: IssueData, loaded: Mapping[str, IssueData]
) -> bool:
    """Reload, write ``issue`` over the existing entry, save; for ``run_locked``.

    Returns:
        True when saved; False when skipped or the save failed.
    """
    on_disk = _load_cache_file(path)
    disk = on_disk["issues"].get(key)
    if disk is None or not _not_newer(disk.get("updated_at"), issue.get("updated_at")):
        return False
    entry = keep_cached_parents(
        {key: carry_over_links(issue, disk)}, {key: disk.get("parent")}
    )[key]
    if disk != loaded.get(key):
        entry = cast(IssueData, {**entry, "labels": disk.get("labels", [])})
    on_disk["issues"][key] = entry
    on_disk.setdefault("cached_at", {})[key] = format_for_cache(now_utc())
    return _save_cache_file(path, on_disk)
