"""Tests for the ETag helper of the disk caches."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import Mock

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations.caching.etag import (
    EtagEntry,
    conditional_get,
    load_section,
    merge_section,
)
from mcp_workspace.traffic_log import make_token_id
from mcp_workspace.utils.timezone_utils import format_for_cache, parse_iso_timestamp

_URL = "https://api.github.com/repos/o/r/things"
_KEY = f"{_URL}?per_page=100"
_NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)


def _entry(data: Any = None, etag: Any = '"a"', owner: str = "t") -> EtagEntry:
    return EtagEntry(etag=etag, token_id=make_token_id(owner), data=data)


def _convert(_headers: dict[str, Any], raw: Any) -> tuple[Any, bool] | None:
    if not isinstance(raw, dict) or "items" not in raw:
        return None
    return raw["items"], True


def _requester(*answers: Any) -> Mock:
    requester = Mock()
    requester.requestJsonAndCheck.side_effect = list(answers)
    return requester


def _ok(items: Any, etag: str = '"a"') -> tuple[dict[str, str], dict[str, Any]]:
    return {"etag": etag}, {"items": items}


def _get(
    requester: Any,
    stored: Mapping[str, Any],
    updates: dict[str, EtagEntry | None],
    *,
    credential: object = "t",
    convert: Any = _convert,
) -> Any:
    return conditional_get(
        requester,
        credential,
        _URL,
        {"per_page": 100},
        stored=stored,
        updates=updates,
        valid=lambda data: isinstance(data, list),
        convert=convert,
    )


def _sent_headers(requester: Mock, call: int = -1) -> Any:
    return requester.requestJsonAndCheck.call_args_list[call].kwargs["headers"]


def test_first_call_sends_no_header_and_stores() -> None:
    requester = _requester(_ok([1]))
    updates: dict[str, EtagEntry | None] = {}

    assert _get(requester, {}, updates) == [1]

    assert _sent_headers(requester) is None
    assert requester.requestJsonAndCheck.call_args.args == (
        "GET",
        _URL,
        {"per_page": 100},
    )
    assert updates == {_KEY: _entry([1])}


def test_304_returns_stored_data() -> None:
    requester = _requester(({}, None))
    updates: dict[str, EtagEntry | None] = {}
    stored = {_KEY: _entry([1])}

    data = _get(requester, stored, updates)

    assert data == [1]
    assert _sent_headers(requester) == {"If-None-Match": '"a"'}
    assert updates == {_KEY: stored[_KEY]}
    data.append(2)
    assert stored[_KEY]["data"] == [1]


def test_stored_data_is_a_copy_of_the_returned_data() -> None:
    updates: dict[str, EtagEntry | None] = {}

    data = _get(_requester(_ok([1])), {}, updates)
    data.append(2)

    assert updates == {_KEY: _entry([1])}


def test_200_with_new_etag_replaces() -> None:
    requester = _requester(_ok([2], 'W/"b"'))
    updates: dict[str, EtagEntry | None] = {}

    assert _get(requester, {_KEY: _entry([1])}, updates) == [2]
    assert updates == {_KEY: _entry([2], 'W/"b"')}


def test_empty_list_is_data() -> None:
    updates: dict[str, EtagEntry | None] = {}

    assert _get(_requester(({}, None)), {_KEY: _entry([])}, updates) == []


@pytest.mark.parametrize("token", [None, Mock()])
def test_non_str_token_sends_nothing(token: object) -> None:
    requester = _requester()
    updates: dict[str, EtagEntry | None] = {}

    assert _get(requester, {_KEY: _entry([1])}, updates, credential=token) is None

    requester.requestJsonAndCheck.assert_not_called()
    assert not updates


def test_entry_of_another_token_is_ignored() -> None:
    requester = _requester(_ok([2], '"b"'))
    updates: dict[str, EtagEntry | None] = {}

    assert _get(requester, {_KEY: _entry([1], owner="other")}, updates) == [2]

    assert _sent_headers(requester) is None
    assert updates == {_KEY: _entry([2], '"b"')}


@pytest.mark.parametrize(
    "broken",
    [
        _entry([1], etag=5),
        _entry([1], etag='"a\r\n"'),
        _entry([1], etag="a"),
        _entry("not a list"),
        "not a dict",
    ],
    ids=["non-str", "line-break", "unquoted", "invalid-data", "non-dict"],
)
def test_broken_entry_is_removed(broken: Any) -> None:
    requester = _requester()
    updates: dict[str, EtagEntry | None] = {}

    assert _get(requester, {_KEY: broken}, updates) is None

    requester.requestJsonAndCheck.assert_not_called()
    assert updates == {_KEY: None}


@pytest.mark.parametrize(
    "answer",
    [({"etag": '"b"'}, {"other": 1}), ({}, None), Mock(), ({}, {}, {})],
    ids=["bad-shape", "empty-without-etag", "mock", "three-tuple"],
)
def test_unexpected_answer_gives_none(answer: Any) -> None:
    updates: dict[str, EtagEntry | None] = {}

    assert _get(_requester(answer), {}, updates) is None
    assert updates == {_KEY: None}


def test_not_storable_removes() -> None:
    updates: dict[str, EtagEntry | None] = {}

    data = _get(
        _requester(_ok([1])),
        {},
        updates,
        convert=lambda _headers, raw: (raw["items"], False),
    )

    assert data == [1]
    assert updates == {_KEY: None}


@pytest.mark.parametrize("headers", [{}, {"etag": "unquoted"}])
def test_missing_or_bad_response_etag_removes(headers: dict[str, str]) -> None:
    updates: dict[str, EtagEntry | None] = {}

    assert _get(_requester((headers, {"items": [1]})), {}, updates) == [1]
    assert updates == {_KEY: None}


def test_github_exception_propagates() -> None:
    updates: dict[str, EtagEntry | None] = {}

    with pytest.raises(GithubException):
        _get(_requester(GithubException(500, {}, {})), {}, updates)

    assert not updates


def test_fresh_header_dict_per_request() -> None:
    requester = _requester(({}, None), ({}, None))
    stored = {_KEY: _entry([1])}

    _get(requester, stored, {})
    _get(requester, stored, {})

    assert _sent_headers(requester, 0) is not _sent_headers(requester, 1)


def test_load_section_keeps_unexpired_dicts() -> None:
    fresh = {"expires_at": format_for_cache(_NOW + timedelta(hours=1))}
    old = {"expires_at": format_for_cache(_NOW - timedelta(seconds=1))}
    section = {"a": fresh, "b": old, "c": {}, "d": "x"}

    assert load_section(section, _NOW) == {"a": fresh}
    assert not load_section(None, _NOW)
    assert not load_section(["a"], _NOW)


def test_merge_section_merges_per_url() -> None:
    later = format_for_cache(_NOW + timedelta(hours=1))
    disk = {
        "kept": {"expires_at": later},
        "removed": {"expires_at": later},
        "expired": {"expires_at": format_for_cache(_NOW - timedelta(seconds=1))},
    }
    revalidated = EtagEntry(etag='"a"', token_id="x", data=[], expires_at=later)

    merged = merge_section(
        disk,
        {"removed": None, "new": _entry([1]), "same": revalidated, "gone": None},
        _NOW,
    )

    assert set(merged) == {"kept", "new", "same"}
    assert merged["same"]["expires_at"] == later
    assert parse_iso_timestamp(merged["new"]["expires_at"]) > _NOW
