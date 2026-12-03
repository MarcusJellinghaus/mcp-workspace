"""Unit tests for dependency_summary."""

from typing import Any
from unittest.mock import MagicMock

import pytest
from github.Issue import Issue

from mcp_workspace.github_operations.issues.types import (
    DependencySummary,
    dependency_summary,
)


def _issue(attrs: dict[str, Any]) -> tuple[Issue, MagicMock]:
    requester = MagicMock()
    return Issue(requester, {}, attrs), requester


class TestDependencySummary:
    """Test suite for dependency_summary."""

    def test_reads_counts_without_request(self) -> None:
        """Test that the counts come from the raw payload, with no lazy GET."""
        issue, requester = _issue(
            {
                "number": 5,
                "url": "https://api.github.com/repos/o/r/issues/5",
                "issue_dependencies_summary": {
                    "blocked_by": 1,
                    "blocking": 0,
                    "total_blocked_by": 2,
                    "total_blocking": 3,
                },
            }
        )

        result = dependency_summary(issue)

        assert result == DependencySummary(1, 2, 3)
        assert result.blocked_by_open == 1
        assert result.blocked_by_total == 2
        assert result.blocking_total == 3
        requester.requestJsonAndCheck.assert_not_called()
        requester.requestJson.assert_not_called()

    @pytest.mark.parametrize(
        "attrs",
        [
            {"number": 5, "issue_dependencies_summary": None},
            {"number": 5},
            {"number": 5, "issue_dependencies_summary": [1, 2]},
            {"number": 5, "issue_dependencies_summary": "x"},
        ],
        ids=["none", "absent", "list", "str"],
    )
    def test_missing_or_malformed_summary_is_unknown(
        self, attrs: dict[str, Any]
    ) -> None:
        """Test that a missing or non-dict summary yields all None."""
        issue, requester = _issue(attrs)

        assert dependency_summary(issue) == DependencySummary(None, None, None)
        requester.requestJsonAndCheck.assert_not_called()

    @pytest.mark.parametrize("bad", [True, "2", 2.0], ids=["bool", "str", "float"])
    def test_non_int_count_is_none(self, bad: object) -> None:
        """Test that a non-int count maps to None and the others are kept."""
        issue, _ = _issue(
            {
                "number": 5,
                "issue_dependencies_summary": {
                    "blocked_by": bad,
                    "total_blocked_by": 4,
                    "total_blocking": 0,
                },
            }
        )

        assert dependency_summary(issue) == DependencySummary(None, 4, 0)

    def test_magic_mock_issue_is_unknown(self) -> None:
        """Test that an issue without a dict payload yields all None."""
        assert dependency_summary(MagicMock()) == DependencySummary(None, None, None)
