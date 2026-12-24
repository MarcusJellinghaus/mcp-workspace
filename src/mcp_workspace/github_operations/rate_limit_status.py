"""Process-wide record of the GitHub rate-limit budget.

Every GitHub client in the process reports the ``x-ratelimit-*`` headers of its
responses here. Records are kept per ``(api host, resource)`` — ``core``,
``search``, ``graphql``, … The token is not part of the key.

A record is correct as of its ``observed_at``: the budget belongs to the token
and is shared with every other process using it, so it may have dropped since.

Recording never raises: malformed or missing headers are ignored.
"""

import logging
import threading
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

logger = logging.getLogger(__name__)

# Resets this far apart still belong to one window: GitHub's X-RateLimit-Reset
# can drift by a second between responses. Same value as RESET_TOLERANCE in
# tools/traffic_log_report.py; not shared, the report tool runs without the
# package installed.
RESET_TOLERANCE = timedelta(seconds=5)


class RateLimitStatus(NamedTuple):
    """Rate-limit budget of one resource, as last reported by GitHub."""

    limit: int
    remaining: int
    used: int
    reset_at: datetime  # UTC-aware
    observed_at: datetime  # UTC-aware


_lock = threading.Lock()
_records: dict[tuple[str, str], RateLimitStatus] = {}


def _now() -> datetime:
    """Return the current UTC time (a seam for tests)."""
    return datetime.now(UTC)


def _merge(old: RateLimitStatus | None, new: RateLimitStatus) -> RateLimitStatus:
    """Combine the stored record with a new observation.

    Responses can arrive out of order, and GitHub's reset time can drift.
    Resets at most ``RESET_TOLERANCE`` apart are one window. A reset beyond it
    later is a new window and wins; one beyond it earlier is stale and is
    ignored. Within one window the response with the lower ``remaining`` is
    kept whole, ``reset_at`` included, so every field comes from one response;
    a tie goes to the new one. When the old record is kept, only
    ``observed_at`` moves forward.

    Returns:
        The record to store for the resource.
    """
    if old is None or new.reset_at - old.reset_at > RESET_TOLERANCE:
        return new
    if old.reset_at - new.reset_at > RESET_TOLERANCE:
        return old
    if new.remaining <= old.remaining:
        return new
    return old._replace(observed_at=new.observed_at)


def record_rate_limit(host: str | None, headers: Mapping[str, Any] | None) -> None:
    """Record the ``x-ratelimit-*`` headers of a response from ``host``.

    Header names are matched case-insensitively. A response without
    ``x-ratelimit-resource`` or with missing or malformed values is ignored.
    Never raises.
    """
    try:
        if not host or not headers:
            return
        lowered = {str(k).lower(): v for k, v in headers.items()}
        resource = lowered.get("x-ratelimit-resource")
        if not resource:
            return
        limit = int(float(lowered["x-ratelimit-limit"]))
        remaining = int(float(lowered["x-ratelimit-remaining"]))
        reset = int(float(lowered["x-ratelimit-reset"]))
        raw_used = lowered.get("x-ratelimit-used")
        used = int(float(raw_used)) if raw_used is not None else limit - remaining
        reset_at = datetime.fromtimestamp(reset, UTC)
        key = (host, str(resource))
        with _lock:
            # _now() inside the lock: observed_at never goes backwards.
            new = RateLimitStatus(limit, remaining, used, reset_at, _now())
            _records[key] = _merge(_records.get(key), new)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("Ignoring malformed rate-limit headers", exc_info=True)


def get_rate_limit_status(
    api_host: str = "api.github.com",
) -> Mapping[str, RateLimitStatus]:
    """Return the last seen budget per resource for ``api_host``.

    The result is a new mapping; changing it does not change the record.
    Empty until a response from ``api_host`` has been recorded.
    """
    with _lock:
        return {res: s for (h, res), s in _records.items() if h == api_host}


def clear_rate_limit_status() -> None:
    """Forget every record (for tests)."""
    with _lock:
        _records.clear()
