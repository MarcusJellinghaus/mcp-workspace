"""Tests for mcp_workspace.constants module."""

from mcp_workspace.constants import (
    BLOCKED_REREAD_MAX_AGE_MINUTES,
    DUPLICATE_PROTECTION_SECONDS,
)


def test_duplicate_protection_seconds_is_positive_int() -> None:
    assert isinstance(DUPLICATE_PROTECTION_SECONDS, int)
    assert DUPLICATE_PROTECTION_SECONDS > 0


def test_duplicate_protection_seconds_value() -> None:
    assert DUPLICATE_PROTECTION_SECONDS == 60


def test_blocked_reread_max_age_minutes_value() -> None:
    assert BLOCKED_REREAD_MAX_AGE_MINUTES == 15
