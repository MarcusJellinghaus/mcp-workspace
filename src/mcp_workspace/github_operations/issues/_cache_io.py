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
from typing import Any, NotRequired, TypedDict

from mcp_workspace.utils.repo_identifier import RepoIdentifier
from mcp_workspace.utils.timezone_utils import parse_iso_timestamp

from ..caching._store import _save_cache_file, load_json
from ..caching._store import cache_file_path as _store_cache_file_path
from .types import IssueData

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
    """

    last_checked: str | None
    last_full_refresh: NotRequired[str | None]
    updates_covered_through: NotRequired[str | None]
    cached_at: NotRequired[dict[str, str]]
    version: NotRequired[int | None]
    issues: dict[str, IssueData]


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
        ``updates_covered_through``, ``cached_at``, ``version`` and ``issues``.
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
    return {
        "last_checked": data.get("last_checked"),
        "last_full_refresh": data.get("last_full_refresh"),
        "updates_covered_through": data.get("updates_covered_through"),
        "cached_at": data.get("cached_at", {}),
        "version": data.get("version"),
        "issues": data["issues"],
    }


def merge_into_cache_file(
    cache_file_path: Path,
    issues: Mapping[str, IssueData | None],
    cached_at: Mapping[str, str],
) -> bool:
    """Reload the cache file, merge entries and stamps, save.

    The single write point for partial cache updates (MW2 adds its lock here).
    Reloads first because another process may have rewritten the file since it
    was read. Never touches ``last_checked``, ``updates_covered_through``,
    ``last_full_refresh`` or ``version``: bumping ``last_checked`` would extend
    the duplicate protection window forever.

    Args:
        cache_file_path: Path to the cache file
        issues: Entries to write, keyed by issue number as string. ``None``
            drops the entry and its ``cached_at`` stamp.
        cached_at: Stamps to write. An entry given without a stamp keeps the
            stamp already on disk.

    Returns:
        The result of ``_save_cache_file``; False when both mappings are empty
        (no file I/O at all).
    """
    if not issues and not cached_at:
        return False
    on_disk = _load_cache_file(cache_file_path)
    stamps = on_disk.setdefault("cached_at", {})
    for key, issue in issues.items():
        if issue is None:
            on_disk["issues"].pop(key, None)
            stamps.pop(key, None)
        else:
            on_disk["issues"][key] = issue
    stamps.update(cached_at)
    return _save_cache_file(cache_file_path, on_disk)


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
