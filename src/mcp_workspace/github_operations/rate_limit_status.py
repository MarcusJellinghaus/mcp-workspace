"""Process-wide record of the GitHub rate-limit budget.

Every GitHub client in the process reports the ``x-ratelimit-*`` headers of its
responses here. Records are kept per ``(api host, resource)`` — ``core``,
``search``, ``graphql``, … — and per window. The token is not part of the key.

One token can have two open windows of one resource at once: GitHub runs two
``core`` and two ``graphql`` counters with resets minutes apart, and the
endpoint decides which one a request counts against. Both are kept, and the
status reports the one with the least budget left.

A record is correct as of its ``observed_at``: the budget belongs to the token
and is shared with every other process using it, so it may have dropped since.

Recording never raises: malformed or missing headers are ignored.
"""

import logging
import math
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
# Per key a non-empty list of windows: either all open, or one expired window.
_records: dict[tuple[str, str], list[RateLimitStatus]] = {}


def _now() -> datetime:
    """Return the current UTC time (a seam for tests)."""
    return datetime.now(UTC)


def _live(windows: list[RateLimitStatus], now: datetime) -> list[RateLimitStatus]:
    """Return the open windows, or the latest one if all have expired.

    A window has expired when ``reset_at <= now``. ``windows`` must not be
    empty; neither is the result.
    """
    open_ = [w for w in windows if w.reset_at > now]
    return open_ or [max(windows, key=lambda w: w.reset_at)]


def _rank(status: RateLimitStatus) -> tuple[float, float]:
    """Order windows by budget left, for ``min()``.

    A window with ``limit <= 0`` ranks last.

    Returns:
        ``(remaining / limit, -reset)``: the lowest ratio first, then the
        later reset.
    """
    ratio = status.remaining / status.limit if status.limit > 0 else math.inf
    return (ratio, -status.reset_at.timestamp())


def _merge(
    windows: list[RateLimitStatus], new: RateLimitStatus, now: datetime
) -> list[RateLimitStatus]:
    """Combine the stored windows of one resource with a new observation.

    Responses can arrive out of order, and GitHub's reset time can drift.
    A response joins the stored window whose reset is closest to its own, if
    that is at most ``RESET_TOLERANCE`` away; otherwise it is a new window.
    Within one window the response with the lower ``remaining`` is kept whole,
    ``reset_at`` included, so every field comes from one response; a tie goes
    to the new one. When the old record is kept, only ``observed_at`` moves
    forward.

    Expiry guard, both ways: when exactly one of the two has expired, the open
    one is kept, whatever the ``remaining``; if that is the stored window, only
    ``observed_at`` moves. Otherwise the low counter would be lost, or the
    budget would look reset too early.

    Expired windows are then dropped (see ``_live``).

    Returns:
        The windows to store for the resource.
    """
    rest = list(windows)
    near = [
        i
        for i, w in enumerate(windows)
        if abs(w.reset_at - new.reset_at) <= RESET_TOLERANCE
    ]
    if near:
        closest = min(near, key=lambda i: abs(windows[i].reset_at - new.reset_at))
        old = rest.pop(closest)
        old_open = old.reset_at > now
        if old_open != (new.reset_at > now):
            keep_old = old_open
        else:
            keep_old = new.remaining > old.remaining
        if keep_old:
            new = old._replace(observed_at=new.observed_at)
    return _live([*rest, new], now)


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
            now = _now()
            new = RateLimitStatus(limit, remaining, used, reset_at, now)
            _records[key] = _merge(_records.get(key, []), new, now)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("Ignoring malformed rate-limit headers", exc_info=True)


def get_rate_limit_status(
    api_host: str = "api.github.com",
) -> Mapping[str, RateLimitStatus]:
    """Return the last seen budget per resource for ``api_host``.

    Per resource, the open window with the lowest ``remaining / limit``; on a
    tie, the one with the later reset; the latest window if all have expired.
    Expiry is judged by the local clock. Reading never changes the record.

    The result is a new mapping; changing it does not change the record.
    Empty until a response from ``api_host`` has been recorded.
    """
    with _lock:
        now = _now()
        return {
            res: min(_live(windows, now), key=_rank)
            for (h, res), windows in _records.items()
            if h == api_host
        }


def clear_rate_limit_status() -> None:
    """Forget every record (for tests)."""
    with _lock:
        _records.clear()
