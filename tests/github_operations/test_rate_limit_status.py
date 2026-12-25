"""Tests for the process-wide rate-limit budget record."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import Mock

import pytest

from mcp_workspace.github_operations import rate_limit_status
from mcp_workspace.github_operations.rate_limit_status import (
    RateLimitStatus,
    clear_rate_limit_status,
    get_rate_limit_status,
    record_rate_limit,
)

HOST = "api.github.com"
RESET = 1_800_000_000
RESET_AT = datetime.fromtimestamp(RESET, UTC)
T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def _headers(
    resource: str | None = "core",
    limit: Any = "5000",
    remaining: Any = "4990",
    used: Any = "10",
    reset: Any = RESET,
) -> dict[str, Any]:
    """Build an ``x-ratelimit-*`` header set; ``None`` values are left out."""
    raw = {
        "x-ratelimit-resource": resource,
        "x-ratelimit-limit": limit,
        "x-ratelimit-remaining": remaining,
        "x-ratelimit-used": used,
        "x-ratelimit-reset": reset,
    }
    return {k: v for k, v in raw.items() if v is not None}


def _set_clock(monkeypatch: pytest.MonkeyPatch, start: datetime) -> list[datetime]:
    """Patch ``_now`` to return 20 values 1 s apart from ``start``, in order.

    Every write and every read takes one value.
    """
    times = [start + timedelta(seconds=i) for i in range(20)]
    it = iter(times)
    monkeypatch.setattr(rate_limit_status, "_now", lambda: next(it))
    return times


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[datetime]:
    """Control ``_now`` from ``T0``, before every reset the tests use."""
    return _set_clock(monkeypatch, T0)


def test_empty_before_any_record() -> None:
    assert not get_rate_limit_status()


def test_records_all_fields_utc_aware() -> None:
    record_rate_limit(HOST, _headers())

    status = get_rate_limit_status()["core"]
    assert status.limit == 5000
    assert status.remaining == 4990
    assert status.used == 10
    assert status.reset_at == datetime.fromtimestamp(RESET, UTC)
    assert status.reset_at.tzinfo is not None
    assert status.reset_at.utcoffset() == timedelta(0)
    assert status.observed_at.tzinfo is not None
    assert status.observed_at.utcoffset() == timedelta(0)


def test_header_names_case_insensitive_and_float_values() -> None:
    record_rate_limit(
        HOST,
        {
            "X-RateLimit-Resource": "core",
            "X-RateLimit-Limit": "5000.0",
            "X-RateLimit-Remaining": "4999",
            "X-RateLimit-Used": "1",
            "X-RateLimit-Reset": str(RESET),
        },
    )

    status = get_rate_limit_status()["core"]
    assert status.limit == 5000
    assert status.remaining == 4999


def test_used_derived_when_missing() -> None:
    record_rate_limit(HOST, _headers(used=None, remaining="4000"))

    assert get_rate_limit_status()["core"].used == 1000


@pytest.mark.parametrize(
    "host, headers",
    [
        (HOST, _headers(resource=None)),
        (HOST, None),
        (None, _headers()),
        (HOST, _headers(limit=None)),
        (HOST, _headers(remaining=None)),
        (HOST, _headers(reset=None)),
    ],
    ids=[
        "no-resource",
        "headers-none",
        "host-none",
        "no-limit",
        "no-remaining",
        "no-reset",
    ],
)
def test_no_record(host: str | None, headers: dict[str, Any] | None) -> None:
    record_rate_limit(host, headers)

    assert not get_rate_limit_status()


@pytest.mark.parametrize(
    "headers",
    [
        _headers(remaining="abc"),
        _headers(limit="nan"),
        _headers(reset="abc"),
        Mock(),
    ],
    ids=["remaining-abc", "limit-nan", "reset-abc", "mock-headers"],
)
def test_malformed_does_not_raise_or_record(headers: Any) -> None:
    record_rate_limit(HOST, headers)

    assert not get_rate_limit_status()


def test_per_resource() -> None:
    record_rate_limit(HOST, _headers(resource="core", remaining="4990"))
    core = get_rate_limit_status()["core"]

    record_rate_limit(HOST, _headers(resource="search", limit="30", remaining="29"))

    status = get_rate_limit_status()
    assert status["core"] == core
    assert status["search"].remaining == 29


def test_per_host() -> None:
    record_rate_limit("ghe.example.com", _headers())

    assert not get_rate_limit_status()
    assert get_rate_limit_status("ghe.example.com")["core"].remaining == 4990


def test_same_reset_higher_remaining_keeps_lower_but_newer_observed_at(
    clock: list[datetime],
) -> None:
    record_rate_limit(HOST, _headers(remaining="4900", used="100"))
    record_rate_limit(HOST, _headers(remaining="4950", used="50"))

    status = get_rate_limit_status()["core"]
    assert status.remaining == 4900
    assert status.used == 100
    assert status.observed_at == clock[1]


def test_same_reset_lower_remaining_replaces(clock: list[datetime]) -> None:
    record_rate_limit(HOST, _headers(remaining="4950", used="50"))
    record_rate_limit(HOST, _headers(remaining="4900", used="100"))

    status = get_rate_limit_status()["core"]
    assert status.remaining == 4900
    assert status.used == 100
    assert status.observed_at == clock[1]


def test_lower_open_window_wins_over_later_reset(clock: list[datetime]) -> None:
    record_rate_limit(HOST, _headers(remaining="10", used="4990"))
    record_rate_limit(HOST, _headers(remaining="4999", used="1", reset=RESET + 3600))

    status = get_rate_limit_status()["core"]
    assert status.remaining == 10
    assert status.reset_at == RESET_AT
    assert status.observed_at == clock[0]


def test_earlier_reset_wins_while_open(clock: list[datetime]) -> None:
    record_rate_limit(HOST, _headers(remaining="4999", used="1", reset=RESET + 3600))
    record_rate_limit(HOST, _headers(remaining="10", used="4990"))

    status = get_rate_limit_status()["core"]
    assert status.remaining == 10
    assert status.reset_at == RESET_AT
    assert status.observed_at == clock[1]


def _status(
    limit: int, remaining: int, offset: int, observed_at: datetime
) -> RateLimitStatus:
    """Build the record one response with reset ``RESET + offset`` stores."""
    return RateLimitStatus(
        limit,
        remaining,
        limit - remaining,
        datetime.fromtimestamp(RESET + offset, UTC),
        observed_at,
    )


BEFORE = -3600


@pytest.mark.parametrize(
    "resource, limit, first, second, start, expected",
    [
        ("core", 5000, (3988, 1), (0, 0), BEFORE, "second"),
        ("core", 5000, (0, 0), (3988, 1), BEFORE, "first-moved"),
        ("core", 5000, (0, 0), (4999, 3600), BEFORE, "first"),
        ("core", 5000, (0, 0), (4999, 3600), 0, "second"),
        ("search", 30, (0, 0), (30, 60), 0, "second"),
        ("core", 5000, (100, 0), (200, 5), BEFORE, "first-moved"),
        ("core", 5000, (100, 5), (200, 0), BEFORE, "first-moved"),
        ("core", 5000, (100, 0), (200, 6), BEFORE, "first"),
        ("core", 5000, (200, 6), (100, 0), BEFORE, "second"),
        ("core", 5000, (200, 6), (100, 0), 1, "first"),
        ("core", 5000, (100, 3), (50, 0), -1, "first-moved"),
        ("core", 5000, (50, 0), (100, 3), -1, "second"),
        ("core", 5000, (100, 0), (100, 1), BEFORE, "second"),
        ("core", 5000, (942, 0), (4221, 600), BEFORE, "first"),
        ("core", 5000, (4221, 600), (942, 0), BEFORE, "second"),
        ("core", 5000, (942, 0), (4221, 600), -1, "second"),
        ("core", 5000, (100, 0), (100, 600), BEFORE, "second"),
        ("core", 5000, (100, 600), (100, 0), BEFORE, "first"),
        ("core", 5000, (100, 0), (200, 600), 601, "second"),
        ("core", 5000, (200, 600), (100, 0), 601, "first"),
    ],
    ids=[
        "drift-earlier",
        "drift-later",
        "next-window",
        "next-window-after-reset",
        "search-rollover",
        "same-window-plus-5",
        "same-window-minus-5",
        "new-window-plus-6",
        "stale-minus-6",
        "stale-minus-6-expired",
        "expired-joins-open",
        "open-joins-expired",
        "tie-drift",
        "two-counters",
        "two-counters-reversed",
        "two-counters-after-reset",
        "same-ratio",
        "same-ratio-reversed",
        "all-expired",
        "all-expired-reversed",
    ],
)
def test_merge_window(
    monkeypatch: pytest.MonkeyPatch,
    resource: str,
    limit: int,
    first: tuple[int, int],
    second: tuple[int, int],
    start: int,
    expected: str,
) -> None:
    clock = _set_clock(monkeypatch, RESET_AT + timedelta(seconds=start))
    for remaining, offset in (first, second):
        record_rate_limit(
            HOST,
            _headers(
                resource=resource,
                limit=str(limit),
                remaining=str(remaining),
                used=str(limit - remaining),
                reset=RESET + offset,
            ),
        )

    expected_status = {
        "second": _status(limit, *second, clock[1]),
        "first-moved": _status(limit, *first, clock[1]),
        "first": _status(limit, *first, clock[0]),
    }[expected]
    assert get_rate_limit_status()[resource] == expected_status


def _record_core(remaining: int, offset: int, limit: int = 5000) -> None:
    """Record one ``core`` response with reset ``RESET + offset``."""
    record_rate_limit(
        HOST,
        _headers(
            limit=str(limit),
            remaining=str(remaining),
            used=str(limit - remaining),
            reset=RESET + offset,
        ),
    )


def test_expiry_on_read_keeps_record_pruned_on_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_clock(monkeypatch, RESET_AT - timedelta(seconds=2))
    _record_core(100, 0)
    _record_core(200, 600)

    status = get_rate_limit_status()["core"]
    assert status.reset_at == RESET_AT + timedelta(seconds=600)
    assert len(rate_limit_status._records[(HOST, "core")]) == 2

    _record_core(150, 600)
    assert len(rate_limit_status._records[(HOST, "core")]) == 1


def test_zero_limit_ranked_last(clock: list[datetime]) -> None:
    _record_core(0, 0, limit=0)
    _record_core(4999, 600)

    status = get_rate_limit_status()["core"]
    assert status.limit == 5000
    assert status.remaining == 4999


def test_response_joins_closest_window(clock: list[datetime]) -> None:
    _record_core(100, 0)
    _record_core(200, 6)
    _record_core(50, 2)

    windows = rate_limit_status._records[(HOST, "core")]
    assert {(w.remaining, int(w.reset_at.timestamp()) - RESET) for w in windows} == {
        (50, 2),
        (200, 6),
    }


def test_returned_mapping_is_a_copy() -> None:
    record_rate_limit(HOST, _headers())

    status = get_rate_limit_status()
    assert isinstance(status, dict)
    status.clear()

    assert "core" in get_rate_limit_status()


def test_clear_empties_record() -> None:
    record_rate_limit(HOST, _headers())

    clear_rate_limit_status()

    assert not get_rate_limit_status()


def test_status_is_named_tuple() -> None:
    status = RateLimitStatus(5000, 4990, 10, T0, T0)

    assert status._replace(remaining=1).remaining == 1
    assert tuple(status) == (5000, 4990, 10, T0, T0)
