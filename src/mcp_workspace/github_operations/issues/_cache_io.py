"""Cache file I/O helpers for the issue cache.

This module provides:
- CacheData TypedDict for cache structure
- Cache file operations (load, save, get path)
- Cache metrics logging

Generic JSON load/save and paths live in ``caching._store``.
"""

import logging
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, NotRequired, TypedDict, cast

from mcp_workspace.utils.repo_identifier import RepoIdentifier
from mcp_workspace.utils.timezone_utils import parse_iso_timestamp

from ..caching._store import _save_cache_file, load_json, run_locked
from ..caching._store import cache_file_path as _store_cache_file_path
from .types import LINK_FIELDS, IssueData

__all__ = [
    "CacheData",
    "_get_cache_file_path",
    "_load_cache_file",
    "_log_cache_metrics",
    "_save_cache_file",
    "get_issue_cache_last_checked",
    "merge_into_cache_file",
]

logger = logging.getLogger(__name__)


class CacheData(TypedDict):
    """Type definition for coordinator issue cache structure.

    Attributes:
        last_checked: ISO 8601 timestamp of last cache refresh, or None if never checked
        last_full_refresh: ISO 8601 timestamp of last successful full refresh, or None
        updates_covered_through: ISO 8601 data cursor (max observed issue
            ``updated_at``) used as the ``since`` floor for incremental refreshes,
            or None if never set (old-shape caches). Distinct from
            ``last_checked`` (wall-clock poll time).
        cached_at: Sidecar map ``{issue_number: ISO 8601 timestamp}`` recording
            when each cached entry was last written. Cache-level metadata, never
            a field on IssueData.
        version: Cache-schema version for safe migrations, or None if unset.
        issues: Dictionary mapping issue number (as string) to IssueData
        list_etag: Stored answer of the last incremental issue list,
            ``{url: EtagEntry}``; absent if none is stored.
    """

    last_checked: str | None
    last_full_refresh: NotRequired[str | None]
    updates_covered_through: NotRequired[str | None]
    cached_at: NotRequired[dict[str, str]]
    version: NotRequired[int | None]
    issues: dict[str, IssueData]
    list_etag: NotRequired[dict[str, Any]]


def _load_cache_file(cache_file_path: Path) -> CacheData:
    """Load cache file or return empty cache structure.

    Surfaces the schema fields with safe defaults on every return path, so
    callers always receive a fully-shaped ``CacheData``. Old-shape files (no
    ``updates_covered_through`` / ``version``) load with those set to None and
    ``cached_at`` defaulting to an empty dict, which is the precondition for the
    self-healing full refresh.

    Args:
        cache_file_path: Path to cache file

    Returns:
        CacheData with ``last_checked``, ``last_full_refresh``,
        ``updates_covered_through``, ``cached_at``, ``version`` and ``issues``,
        plus ``list_etag`` when the file holds a dict there.
        Returns an empty structure (new fields defaulted) on missing files,
        invalid structure or load errors.
    """
    empty: CacheData = {
        "last_checked": None,
        "last_full_refresh": None,
        "updates_covered_through": None,
        "cached_at": {},
        "version": None,
        "issues": {},
    }
    if not cache_file_path.exists():
        return empty

    # load_json logs corrupt files itself and returns {} for them
    data = load_json(cache_file_path)

    # Validate structure
    if "issues" not in data:
        logger.warning(f"Invalid cache structure in {cache_file_path}, recreating")
        return empty

    # Return as CacheData since we validated the structure
    loaded: CacheData = {
        "last_checked": data.get("last_checked"),
        "last_full_refresh": data.get("last_full_refresh"),
        "updates_covered_through": data.get("updates_covered_through"),
        "cached_at": data.get("cached_at", {}),
        "version": data.get("version"),
        "issues": data["issues"],
    }
    if isinstance(data.get("list_etag"), dict):
        loaded["list_etag"] = data["list_etag"]
    return loaded


def _parsed_timestamp(value: Any) -> datetime | None:
    """Return the parsed ISO timestamp; None when not a string or unparseable."""
    if not isinstance(value, str):
        return None
    try:
        return parse_iso_timestamp(value)
    except ValueError:
        return None


def _newer(disk: Any, mine: Any) -> Any:
    """Return the later of two ISO timestamps; a missing or unparseable one loses.

    A tie, or both unusable, returns ``mine``.
    """
    disk_at = _parsed_timestamp(disk)
    mine_at = _parsed_timestamp(mine)
    if disk_at is None:
        return mine
    if mine_at is None or disk_at > mine_at:
        return disk
    return mine


def _link_fields_only(disk_entry: IssueData, entry: IssueData) -> IssueData:
    """Return the disk entry with only its link fields taken from ``entry``.

    A link field ``entry`` holds is set; one it lacks is dropped.
    """
    mine: Mapping[str, Any] = entry
    merged = {k: v for k, v in disk_entry.items() if k not in LINK_FIELDS}
    merged.update({f: mine[f] for f in LINK_FIELDS if f in mine})
    return cast(IssueData, merged)


def merge_into_cache_file(  # pylint: disable=too-many-arguments
    cache_file_path: Path,
    issues: Mapping[str, IssueData | None],
    cached_at: Mapping[str, str],
    *,
    loaded: Mapping[str, IssueData],
    link_only: Mapping[str, IssueData] | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> bool:
    """Reload the cache file under the cache lock, merge, save.

    The single locked merge for the issue cache. Reloads first because another
    process may have rewritten the file since ``loaded`` was read. Per key:

    - ``issues[k]`` is an entry → this call's entry. When the disk entry
      differs from ``loaded[k]`` (a key on disk but absent from ``loaded``
      counts as changed), another process wrote it since the load, so its
      ``labels`` win.
    - ``issues[k]`` is None → the entry and its ``cached_at`` stamp are dropped.
    - ``link_only[k]`` → the disk entry, with only the ``LINK_FIELDS`` taken
      from this call (set when present, deleted otherwise). Skipped when the
      key is gone from disk.
    - any other key → as on disk.

    The stamps in ``cached_at`` are written; all others stay as on disk.

    Without ``metadata``, ``last_checked``, ``last_full_refresh``,
    ``updates_covered_through`` and ``version`` stay as on disk: bumping
    ``last_checked`` would extend the duplicate protection window. With it,
    ``last_checked`` and ``last_full_refresh`` keep the newer of disk and
    ``metadata``; ``updates_covered_through``, ``version`` and ``list_etag``
    come from ``metadata`` (``list_etag`` is removed if ``metadata`` has none),
    so the stored list always matches the cursor saved with it. Without
    ``metadata``, ``list_etag`` stays as on disk. No other ``metadata`` key is
    read.

    Args:
        cache_file_path: Path to the cache file
        issues: Entries to write, keyed by issue number as string. ``None``
            drops the entry and its ``cached_at`` stamp.
        cached_at: Stamps to write. An entry given without a stamp keeps the
            stamp already on disk.
        loaded: The entries as this caller loaded them; the conflict baseline.
        link_only: Entries whose link fields alone are written.
        metadata: Cache-level fields to merge, or None to leave them as on disk.

    Returns:
        True when saved. False when there is nothing to write (no file I/O at
        all), the save failed, or the lock could not be taken (a warning is
        logged and nothing is written).
    """
    if not issues and not cached_at and not link_only and metadata is None:
        return False

    def update() -> bool:
        on_disk = _load_cache_file(cache_file_path)
        disk_issues = on_disk["issues"]
        stamps = on_disk.setdefault("cached_at", {})
        for key, issue in issues.items():
            if issue is None:
                disk_issues.pop(key, None)
                stamps.pop(key, None)
            elif key in disk_issues and disk_issues[key] != loaded.get(key):
                disk_labels = disk_issues[key].get("labels", [])
                disk_issues[key] = cast(IssueData, {**issue, "labels": disk_labels})
            else:
                disk_issues[key] = issue
        for key, entry in (link_only or {}).items():
            if key in disk_issues:
                disk_issues[key] = _link_fields_only(disk_issues[key], entry)
        stamps.update(cached_at)
        if metadata is not None:
            on_disk["last_checked"] = _newer(
                on_disk.get("last_checked"), metadata.get("last_checked")
            )
            on_disk["last_full_refresh"] = _newer(
                on_disk.get("last_full_refresh"), metadata.get("last_full_refresh")
            )
            on_disk["updates_covered_through"] = metadata.get("updates_covered_through")
            on_disk["version"] = metadata.get("version")
            if "list_etag" in metadata:
                on_disk["list_etag"] = metadata["list_etag"]
            else:
                on_disk.pop("list_etag", None)
        return _save_cache_file(cache_file_path, on_disk)

    return run_locked(cache_file_path, update)


def _log_cache_metrics(action: str, repo_name: str, **kwargs: Any) -> None:
    """Log detailed cache performance metrics at DEBUG level.

    Args:
        action: Cache action ('hit', 'miss', 'refresh', 'save', 'links')
        repo_name: Repository name for logging context
        **kwargs: Additional metrics (age_minutes, issue_count, reason, etc.)
    """
    if action == "hit":
        age_minutes = kwargs.get("age_minutes", 0)
        issue_count = kwargs.get("issue_count", 0)
        logger.debug(
            f"Cache hit for {repo_name}: age={age_minutes}m, issues={issue_count}"
        )
    elif action == "miss":
        reason = kwargs.get("reason", "unknown")
        logger.debug(f"Cache miss for {repo_name}: reason='{reason}'")
    elif action == "refresh":
        refresh_type = kwargs.get("refresh_type", "unknown")
        issue_count = kwargs.get("issue_count", 0)
        logger.debug(
            f"Cache refresh for {repo_name}: type={refresh_type}, new_issues={issue_count}"
        )
    elif action == "save":
        total_issues = kwargs.get("total_issues", 0)
        logger.debug(f"Cache save for {repo_name}: total_issues={total_issues}")
    elif action == "links":
        calls = kwargs.get("calls", 0)
        logger.debug(f"Cache links for {repo_name}: calls={calls}")


def _get_cache_file_path(repo_identifier: RepoIdentifier) -> Path:
    """Get cache file path using RepoIdentifier.

    Args:
        repo_identifier: Repository identifier with owner and repo name

    Returns:
        Path to cache file
    """
    return _store_cache_file_path(repo_identifier, "issues")


def get_issue_cache_last_checked(repo_identifier: RepoIdentifier) -> datetime | None:
    """Get when the issue cache was last refreshed.

    Args:
        repo_identifier: Repository identifier with owner and repo name

    Returns:
        Timezone-aware ``last_checked`` of the issue cache, or None if the
        file or key is missing or the value is unparseable.
    """
    last_checked = _load_cache_file(_get_cache_file_path(repo_identifier))[
        "last_checked"
    ]
    if not isinstance(last_checked, str):
        return None
    try:
        return parse_iso_timestamp(last_checked)
    except ValueError:
        return None
