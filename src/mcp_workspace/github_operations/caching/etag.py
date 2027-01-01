"""Conditional GET requests (ETag) and the stored entries behind them.

A request sends the ETag of the last answer; GitHub answers 304 without
counting it against the rate limit when nothing changed, and the stored data
is used again. An entry is ``{etag, token_id, data, expires_at}``, keyed by
the exact URL including its query string. ``data`` is the converted form,
never the raw answer.

This module imports nothing from ``pull_requests``, and nothing from
``issues`` at runtime, to stay free of import cycles.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Mapping, MutableMapping
from datetime import datetime
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict, cast

from github.PaginatedList import PaginatedList
from github.Requester import Requester

from mcp_workspace.traffic_log import make_token_id

from ._store import is_expired, new_expiry

if TYPE_CHECKING:
    from ..issues._cache_io import CacheData
    from ..issues.manager import IssueManager
    from ..issues.types import IssueData


class EtagEntry(TypedDict):
    """Stored answer of one URL."""

    etag: str
    token_id: str
    data: Any
    expires_at: NotRequired[str]


# (response headers, raw JSON) -> (data, storable), or None for a wrong shape
Convert = Callable[[dict[str, Any], Any], tuple[Any, bool] | None]

# An entity tag; anything else must not reach a request header.
_ETAG = re.compile(r'(W/)?"[\x21\x23-\x7e\x80-\xff]*"')


def _is_etag(value: object) -> bool:
    return isinstance(value, str) and _ETAG.fullmatch(value) is not None


def conditional_get(
    requester: Any,
    token: object,
    url: str,
    parameters: dict[str, Any] | None,
    *,
    stored: Mapping[str, Any],
    updates: MutableMapping[str, EtagEntry | None],
    valid: Callable[[Any], bool],
    convert: Convert,
) -> Any:
    """GET ``url``, conditionally if an entry for it is stored.

    Args:
        requester: PyGithub requester of the repository.
        token: GitHub token; entries are only used with the token that made them.
        url: Request URL without the query string of ``parameters``.
        parameters: Query parameters, or None.
        stored: Loaded entries by URL.
        updates: Receives the entry to keep or replace for this URL, or None to
            remove it.
        valid: Whether stored data can be used.
        convert: Turns the answer into ``(data, storable)``, or None for a
            wrong shape.

    Returns:
        The data, from the answer or the stored entry, or None when the caller
        has to use its unconditional call. Test with ``is None``: empty data is
        a valid answer.

    Raises:
        GithubException: For an error status, including rate limits.
    """  # noqa: DOC502  # raised by the requester
    if not isinstance(token, str):
        return None
    key = Requester.add_parameters_to_url(url, parameters or {})
    token_id = make_token_id(token)
    entry = stored.get(key)
    if entry is not None:
        if not isinstance(entry, dict):
            updates[key] = None
            return None
        if entry.get("token_id") != token_id:
            entry = None
        elif not (_is_etag(entry.get("etag")) and valid(entry.get("data"))):
            updates[key] = None
            return None

    # A new dict per request: the requester adds the authorization to it.
    headers = None if entry is None else {"If-None-Match": entry["etag"]}
    answer = requester.requestJsonAndCheck("GET", url, parameters, headers=headers)
    # Not a (headers, data) pair: e.g. a stand-in repository object.
    if not isinstance(answer, tuple) or len(answer) != 2:
        updates[key] = None
        return None
    response_headers, raw = answer
    # A 304 has no body.
    if entry is not None and raw is None:
        updates[key] = cast(EtagEntry, entry)
        return copy.deepcopy(entry.get("data"))

    result = None if raw is None else convert(response_headers, raw)
    if result is None:
        updates[key] = None
        return None
    data, storable = result
    etag = response_headers.get("etag")
    updates[key] = (
        EtagEntry(etag=etag, token_id=token_id, data=copy.deepcopy(data))
        if storable and _is_etag(etag)
        else None
    )
    return data


def _next_url(link: object) -> str | None:
    """Return the ``rel="next"`` URL of a ``link`` response header, else None."""
    if not isinstance(link, str):
        return None
    match = re.search(r'<([^>]*)>; rel="next"', link)
    return match.group(1) if match else None


def page_converter(
    requester: Any,
    content_class: type[Any],
    parse: Callable[[list[Any]], list[Any]],
    per_page: int,
) -> Convert:
    """Return the converter of a list answer whose items have a ``number``.

    Further pages are read from the next-page link through a ``PaginatedList``,
    which sends no ``If-None-Match``.

    Args:
        requester: PyGithub requester of the repository.
        content_class: PyGithub class of one item.
        parse: Turns the PyGithub objects of all pages into the data.
        per_page: Page size of the request.

    Returns:
        A converter giving ``(data, storable)``, storable only if the first
        page holds the whole list, or None for another shape.
    """

    def convert(headers: dict[str, Any], raw: Any) -> tuple[Any, bool] | None:
        if not isinstance(raw, list) or not all(
            isinstance(item, dict) and isinstance(item.get("number"), int)
            for item in raw
        ):
            return None
        items = [content_class(requester, headers, item) for item in raw]
        next_url = _next_url(headers.get("link"))
        if next_url:
            items += list(PaginatedList(content_class, requester, next_url))
        # The ETag covers page 1 only, so a longer list must not be stored.
        return parse(items), next_url is None and len(raw) < per_page

    return convert


def list_issues_since(
    issue_manager: IssueManager, cache_data: CacheData, since: datetime
) -> list[IssueData]:
    """List the issues updated since ``since``, conditionally if possible.

    Without a string token, or when the conditional request is unusable, the
    manager's unconditional call is made.

    Args:
        issue_manager: IssueManager for GitHub API calls
        cache_data: Issue cache data; ``list_etag`` is replaced in place
        since: Only issues updated after this time

    Returns:
        The issues of all states, without pull requests.
    """
    updates: dict[str, EtagEntry | None] = {}
    issues: list[IssueData] | None = None
    if isinstance(getattr(issue_manager, "github_token", None), str):
        # pylint: disable-next=protected-access
        issues = issue_manager._list_issues_with_etag(
            since, cache_data.get("list_etag", {}), updates
        )
    entries = {url: entry for url, entry in updates.items() if entry is not None}
    if entries:
        cache_data["list_etag"] = entries
    else:
        cache_data.pop("list_etag", None)
    if issues is None:
        # pylint: disable-next=protected-access
        issues = issue_manager._list_issues_no_error_handling(
            state="all", include_pull_requests=False, since=since
        )
    return issues


def load_section(value: object, now: datetime) -> dict[str, Any]:
    """Return the entries of a loaded section that are dicts and not expired.

    Args:
        value: The section as read from disk, of any type.
        now: Current time.

    Returns:
        Entries by URL; ``{}`` if ``value`` is not a dict.
    """
    if not isinstance(value, dict):
        return {}
    return {
        url: entry
        for url, entry in value.items()
        if isinstance(entry, dict) and not is_expired(entry, now)
    }


def merge_section(
    disk: object, updates: Mapping[str, EtagEntry | None], now: datetime
) -> dict[str, Any]:
    """Apply a run's updates to the section on disk, URL by URL.

    A new entry gets an expiry; a revalidated one keeps its old expiry, so a
    stored answer is fetched in full again at some point.

    Args:
        disk: The section currently on disk, of any type.
        updates: Entries to set, or None to remove a URL.
        now: Current time.

    Returns:
        The section to save.
    """
    merged = load_section(disk, now)
    for url, entry in updates.items():
        if entry is None:
            merged.pop(url, None)
        else:
            merged[url] = {"expires_at": new_expiry(now), **entry}
    return merged
