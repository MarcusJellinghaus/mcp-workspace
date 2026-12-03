"""Re-read of cached issues that are blocked by an open issue.

Adding or removing a dependency link, and closing a blocker, don't move the
blocked issue's ``updated_at``. The incremental ``since`` refresh therefore
never sees those changes, so each incremental refresh re-reads every open
cached issue that still has an open blocker.
"""

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from mcp_workspace.utils.timezone_utils import format_for_cache

from ..base_manager import IssueIdentityMismatchError
from ..caching.errors import to_rate_limit_error
from ._cache_io import CacheData

if TYPE_CHECKING:
    from .manager import IssueManager

logger = logging.getLogger(__name__)


def reread_blocked_issues(
    issue_manager: "IssueManager",
    cache_data: CacheData,
    skip_keys: set[str],
    now: datetime,
) -> None:
    """Re-read open cached issues with an open blocker; updates cache_data in place.

    Each re-read issue is stored and stamped in ``cached_at`` with ``now``.
    A transferred issue (``IssueIdentityMismatchError``) is dropped; a deleted
    one (``number == 0``) or any other failure keeps the cached entry and its
    old stamp; a rate limit is re-raised as ``GitHubRateLimitError``.
    ``updates_covered_through`` is never touched: the data cursor comes only
    from the incremental list.

    Args:
        issue_manager: IssueManager for GitHub API calls
        cache_data: Cache data after the incremental merge (modified in place)
        skip_keys: Issue keys already read this call (incremental list,
            additional issues)
        now: Current UTC timestamp
    """
    issues = cache_data["issues"]
    keys = [
        key
        for key, issue in issues.items()
        if key not in skip_keys
        and issue.get("state") == "open"
        and (issue.get("blocked_by_open") or 0) > 0
    ]
    if not keys:
        return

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
            logger.warning(
                f"Failed to re-read blocked issue #{key}: {e}, using cached version"
            )
            continue

        if issue["number"] == 0:
            logger.warning(
                f"Re-read of blocked issue #{key} returned no issue, "
                "using cached version"
            )
            continue
        issues[key] = issue
        cached_at[key] = now_str
