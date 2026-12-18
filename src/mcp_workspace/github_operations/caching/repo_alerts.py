"""Disk cache for a repository's open security alerts.

Shared by the hub and the coordinator of mcp_coder: one entry per repo holding
the first page of open Dependabot, secret-scanning and code-scanning (default
branch) alerts. A valid, unexpired entry is returned without a request;
``force=True`` is a forced update that reads GitHub and replaces the entry, not
a bypass that leaves it alone.

All three kinds are read first, outside the lock; the whole entry is then
written under the cache lock. A busy lock skips the write and the fresh result
is still returned. A 403/404 on one kind is part of the result (``unavailable``);
a rate limit raises ``GitHubRateLimitError`` and any other error propagates —
errors store nothing. An inaccessible repository is reported, not stored.

Only whitelisted fields are read from the payloads: secret-scanning alerts
carry the secret itself, so no raw payload is ever logged or stored.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any, TypedDict

from github.GithubException import GithubException
from github.Repository import Repository

from mcp_workspace.utils.timezone_utils import format_for_cache, utc_now

from .._pr_feedback_sources import alert_skip_status
from ._store import (
    PROBLEM_MAX_AGE,
    _save_cache_file,
    cache_file_path,
    is_expired,
    load_json,
    new_expiry,
    run_locked,
)
from .errors import rate_limit_guard

if TYPE_CHECKING:
    # Type-only: see the import-cycle note in caching/__init__.py.
    from ..base_manager import BaseGitHubManager

__all__ = [
    "REPO_ALERTS_CACHE_VERSION",
    "RepoAlertItem",
    "RepoAlertKind",
    "RepoAlerts",
    "get_repo_alerts",
]

REPO_ALERTS_CACHE_VERSION = 2

_SUFFIX = "alerts"

# Items kept per kind; ``count`` still covers the whole first page.
_MAX_ITEMS = 5

_KINDS = ("dependabot", "secret_scanning", "code_scanning")

_NOT_ACCESSIBLE = "repository not accessible"


class RepoAlertItem(TypedDict):
    """One open alert, reduced to the fields safe to show and store."""

    severity: str | None
    title: str
    url: str


class RepoAlertKind(TypedDict):
    """Open alerts of one kind, from the first page of results."""

    count: int  # open alerts on the first page (max 100)
    truncated: bool  # another page exists (Link rel="next")
    items: list[RepoAlertItem]  # first _MAX_ITEMS
    unavailable: str | None  # "<status>: <GitHub message>"; None when read
    # per severity over the whole first page; non-empty str severities only
    severity_counts: dict[str, int]


class RepoAlerts(TypedDict):
    """Open security alerts of a repository."""

    dependabot: RepoAlertKind
    secret_scanning: RepoAlertKind
    code_scanning: RepoAlertKind
    fetched_at: str  # ISO UTC of the GitHub read


def _str(value: Any) -> str:
    """Return ``value`` if it is a str, else ``""``."""
    return value if isinstance(value, str) else ""


def _dict(value: Any) -> dict[str, Any]:
    """Return ``value`` if it is a dict, else ``{}``."""
    return value if isinstance(value, dict) else {}


def _dependabot_item(alert: dict[str, Any]) -> RepoAlertItem:
    advisory = _dict(alert.get("security_advisory"))
    return {
        "severity": advisory.get("severity"),
        "title": _str(advisory.get("summary")),
        "url": _str(alert.get("html_url")),
    }


def _secret_item(alert: dict[str, Any]) -> RepoAlertItem:
    return {
        "severity": None,
        "title": _str(alert.get("secret_type_display_name")),
        "url": _str(alert.get("html_url")),
    }


def _code_item(alert: dict[str, Any]) -> RepoAlertItem:
    rule = _dict(alert.get("rule"))
    return {
        "severity": rule.get("security_severity_level") or rule.get("severity"),
        "title": _str(rule.get("description")),
        "url": _str(alert.get("html_url")),
    }


def _unavailable(reason: str) -> RepoAlertKind:
    return {
        "count": 0,
        "truncated": False,
        "items": [],
        "unavailable": reason,
        "severity_counts": {},
    }


def _read_kind(
    repo: Repository,
    path: str,
    params: dict[str, Any],
    to_item: Callable[[dict[str, Any]], RepoAlertItem],
) -> RepoAlertKind:
    """Read the first page of open alerts of one kind.

    Returns:
        The kind's alerts, or an ``unavailable`` kind on a 403/404 that is not
        a rate limit.

    Raises:
        GithubException: Any other API error, rate limits included.
    """  # noqa: DOC502  # other errors propagate from requestJsonAndCheck
    try:
        headers, data = repo.requester.requestJsonAndCheck(
            "GET",
            f"{repo.url}/{path}",
            parameters={"state": "open", "per_page": 100, **params},
        )
    except Exception as e:
        status = alert_skip_status(e)
        if status is None:
            raise
        error_data = e.data if isinstance(e, GithubException) else None
        message = (
            error_data.get("message") if isinstance(error_data, dict) else None
        ) or str(e)
        return _unavailable(f"{status}: {message}")

    link = next((v for k, v in (headers or {}).items() if k.lower() == "link"), None)
    alerts = [a for a in data or [] if isinstance(a, dict)]
    mapped = [to_item(a) for a in alerts]
    severities = [item["severity"] for item in mapped]
    # A plain dict, not a Counter, so a fresh result equals the reloaded JSON.
    counts = dict(Counter(s for s in severities if isinstance(s, str) and s))
    return {
        "count": len(alerts),
        "truncated": isinstance(link, str) and 'rel="next"' in link,
        "items": mapped[:_MAX_ITEMS],
        "unavailable": None,
        "severity_counts": counts,
    }


def _fetch(repo: Repository) -> RepoAlerts:
    """Read all three kinds of open alerts.

    Returns:
        The three kinds, stamped with the read time.
    """
    return {
        "dependabot": _read_kind(repo, "dependabot/alerts", {}, _dependabot_item),
        "secret_scanning": _read_kind(
            repo, "secret-scanning/alerts", {"hide_secret": "true"}, _secret_item
        ),
        "code_scanning": _read_kind(
            repo, "code-scanning/alerts", {"ref": repo.default_branch}, _code_item
        ),
        "fetched_at": format_for_cache(utc_now()),
    }


def _valid(data: dict[str, Any], now: datetime) -> RepoAlerts | None:
    """Return the stored alerts if the entry is unexpired and well-formed, else None."""
    if is_expired(data, now):
        return None
    alerts = data.get("alerts")
    if not isinstance(alerts, dict) or not isinstance(alerts.get("fetched_at"), str):
        return None
    if not all(isinstance(alerts.get(kind), dict) for kind in _KINDS):
        return None
    result: RepoAlerts = alerts  # type: ignore[assignment]  # shape checked above
    return result


def get_repo_alerts(manager: BaseGitHubManager, force: bool = False) -> RepoAlerts:
    """Return the repository's open security alerts, from the cache when valid.

    Args:
        manager: Manager of the repository; only ``repo_identifier`` and
            ``_get_repository()`` are used.
        force: Read GitHub and replace the entry even when it is still valid.

    Returns:
        Open Dependabot, secret-scanning and code-scanning alerts.

    Raises:
        GitHubRateLimitError: If a request hit a rate limit.
        GithubException: Any other API error except a 403/404 on one kind.
    """  # noqa: DOC502  # raised inside rate_limit_guard / _read_kind
    path = cache_file_path(manager.repo_identifier, _SUFFIX)
    now = utc_now()
    if not force:
        cached = _valid(load_json(path, REPO_ALERTS_CACHE_VERSION), now)
        if cached is not None:
            return cached

    # The guard also covers _get_repository, which lets rate limits through.
    with rate_limit_guard():
        repo = manager._get_repository()  # pylint: disable=protected-access
        if repo is None:
            return {
                "dependabot": _unavailable(_NOT_ACCESSIBLE),
                "secret_scanning": _unavailable(_NOT_ACCESSIBLE),
                "code_scanning": _unavailable(_NOT_ACCESSIBLE),
                "fetched_at": format_for_cache(now),
            }
        alerts = _fetch(repo)

    run_locked(
        path,
        lambda: _save_cache_file(
            path,
            {
                "version": REPO_ALERTS_CACHE_VERSION,
                "expires_at": new_expiry(now, PROBLEM_MAX_AGE),
                "alerts": alerts,
            },
        ),
    )
    return alerts
