"""Generic JSON load/save and file paths for the disk caches.

Shape-agnostic: each cache validates and merges its own data.
"""

import contextlib
import json
import logging
import os
import random
import tempfile
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from mcp_coder_utils.user_app_data import get_user_app_data_dir

from mcp_workspace.utils.file_lock import file_lock
from mcp_workspace.utils.repo_identifier import RepoIdentifier
from mcp_workspace.utils.timezone_utils import format_for_cache, parse_iso_timestamp

logger = logging.getLogger(__name__)

CACHE_DIR_PARTS = ("mcp_coder", "coordinator_cache")

# Safety-net maximum age of a cache entry; fingerprints decide validity first.
MAX_AGE = timedelta(hours=6)
# Results whose change the fingerprint can't see: open alerts, unresolved threads,
# `blocked`, `unstable`, `draft`.
PROBLEM_MAX_AGE = timedelta(minutes=10)

# Lock wait for one cache reload-merge-save; read at call time so tests can shorten it.
CACHE_LOCK_TIMEOUT_SECONDS: float = 5.0

# os.replace attempts in _save_cache_file and the delay between them.
_REPLACE_ATTEMPTS: int = 5
_REPLACE_RETRY_DELAY_SECONDS: float = 0.05


def new_expiry(now: datetime, max_age: timedelta = MAX_AGE) -> str:
    """Return an ``expires_at`` string jittered within the last quarter of max_age.

    The jitter spreads rechecks of entries written in the same run over
    later runs.
    """
    jitter = random.uniform(0.75, 1.0)  # noqa: S311 -- not security  # nosec B311
    return format_for_cache(now + max_age * jitter)


def is_expired(entry: Mapping[str, Any], now: datetime) -> bool:
    """Return True if the entry's ``expires_at`` is past, missing or unparseable."""
    expires_at = entry.get("expires_at")
    if not isinstance(expires_at, str):
        return True
    try:
        return parse_iso_timestamp(expires_at) <= now
    except ValueError:
        return True


def cache_file_path(repo_identifier: RepoIdentifier, suffix: str) -> Path:
    """Get the cache file path for a repository and cache kind.

    Args:
        repo_identifier: Repository identifier with owner and repo name
        suffix: Cache kind, e.g. ``"issues"``, ``"prs"`` or ``"branches"``

    Returns:
        ``<app-data>/mcp_coder/coordinator_cache/<cache_safe_name>.<suffix>.json``
    """
    app_name, subdir = CACHE_DIR_PARTS
    cache_dir = get_user_app_data_dir(app_name) / subdir
    return cache_dir / f"{repo_identifier.cache_safe_name}.{suffix}.json"


def cache_lock(cache_path: Path) -> contextlib.AbstractContextManager[BinaryIO]:
    """Lock ``<cache file>.lock`` for one reload-merge-save of ``cache_path``.

    The lock is a sidecar file because locking the data file itself conflicts
    with ``os.replace`` on Windows. OS locks die with their process, so a killed
    holder leaves no stale lock. The lock file is never deleted. Not re-entrant:
    never nest two cache locks.

    Entering the block raises ``FileLockTimeout`` when the lock is still held
    after ``CACHE_LOCK_TIMEOUT_SECONDS``, or a plain ``OSError`` when the lock
    file can't be opened.

    Args:
        cache_path: The cache data file.

    Returns:
        A context manager holding the lock for its ``with`` block.
    """
    return file_lock(
        cache_path.with_name(cache_path.name + ".lock"), CACHE_LOCK_TIMEOUT_SECONDS
    )


def run_locked(cache_path: Path, update: Callable[[], bool]) -> bool:
    """Run ``update`` (reload → modify → save) under ``cache_lock(cache_path)``.

    The single lock-failure path for every cache site: a lock that can't be
    taken (``FileLockTimeout`` or another ``OSError``) logs a warning and skips
    the save. ``update`` only loads and saves through helpers that never raise
    ``OSError``; any exception it raises propagates.

    Args:
        cache_path: The cache data file.
        update: Reloads the file, applies the change, saves; returns its success.

    Returns:
        ``update``'s result, or False when the lock can't be taken.
    """
    try:
        with cache_lock(cache_path):
            return update()
    except OSError as e:
        logger.warning(f"Cache lock for {cache_path} unavailable ({e!r}); save skipped")
        return False


def load_json(path: Path, expected_version: int | None = None) -> dict[str, Any]:
    """Load a JSON object from a cache file. Never raises.

    Args:
        path: Path to the cache file
        expected_version: If given, data whose ``version`` differs (or is
            missing) is treated as empty

    Returns:
        The loaded dict, or ``{}`` for a missing, corrupt, non-object or
        version-mismatched file.
    """
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as e:
        logger.warning(f"Cache load error for {path}: {e}, starting fresh")
        return {}
    if not isinstance(data, dict):
        return {}
    if expected_version is not None and data.get("version") != expected_version:
        logger.debug(
            f"Cache version mismatch for {path}: "
            f"{data.get('version')!r} != {expected_version}, starting fresh"
        )
        return {}
    return data


def _save_cache_file(cache_file_path: Path, cache_data: Mapping[str, Any]) -> bool:
    """Save cache data to file using atomic write.

    Each save writes to its own unique temp file in the target directory, so
    concurrent writers never share a temp path. The final ``os.replace`` is
    retried a few short times, on every platform: readers never lock, and an
    open reader on Windows makes the replace fail briefly. Callers hold the
    cache lock. The temp file is removed on every failure path.

    Args:
        cache_file_path: Path to cache file
        cache_data: CacheData to save

    Returns:
        True if successful, False otherwise
    """
    temp_path: str | None = None
    try:
        # Ensure directory exists
        cache_file_path.parent.mkdir(parents=True, exist_ok=True)

        # Atomic write: write to unique temp file, then rename
        fd, temp_path = tempfile.mkstemp(
            dir=cache_file_path.parent,
            prefix=cache_file_path.name + ".",
            suffix=".tmp",
        )
        with os.fdopen(fd, "w") as f:
            json.dump(cache_data, f, indent=2)

        for _ in range(_REPLACE_ATTEMPTS - 1):
            try:
                os.replace(temp_path, cache_file_path)  # Atomic rename
                return True
            except OSError:
                time.sleep(_REPLACE_RETRY_DELAY_SECONDS)
        # Last attempt: its failure falls through to the outer handler
        os.replace(temp_path, cache_file_path)
        return True

    except OSError as e:
        logger.warning(f"Cache save error for {cache_file_path}: {e}")
        return False

    finally:
        if temp_path is not None:
            with contextlib.suppress(OSError):
                Path(temp_path).unlink(missing_ok=True)
