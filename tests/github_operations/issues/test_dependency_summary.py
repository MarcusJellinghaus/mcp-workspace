"""Unit tests for dependency_summary and the raw-payload link helpers."""

from typing import Any
from unittest.mock import MagicMock

import pytest
from github.Issue import Issue

from mcp_workspace.github_operations.issues.types import (
    DependencySummary,
    SubIssuesPayloadCounts,
    dependency_summary,
    parent_from_issue_api_url,
    sub_issues_payload_counts,
)


def _issue(attrs: dict[str, Any]) -> tuple[Issue, MagicMock]:
    requester = MagicMock()
    return Issue(requester, {}, attrs), requester


def _lazy_issue(attrs: dict[str, Any]) -> tuple[Issue, MagicMock]:
    requester = MagicMock()
    return Issue(requester, {}, attrs, completed=False), requester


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


class TestSubIssuesPayloadCounts:
    """Test suite for sub_issues_payload_counts."""

    def test_reads_counts_without_request(self) -> None:
        """Test that the counts come from the raw payload, with no lazy GET."""
        issue, requester = _lazy_issue(
            {
                "number": 5,
                "url": "https://api.github.com/repos/o/r/issues/5",
                "sub_issues_summary": {
                    "total": 4,
                    "completed": 1,
                    "percent_completed": 25,
                },
            }
        )

        result = sub_issues_payload_counts(issue)

        assert result == SubIssuesPayloadCounts(4, 1)
        assert result.total == 4
        assert result.completed == 1
        requester.requestJsonAndCheck.assert_not_called()
        requester.requestJson.assert_not_called()

    def test_missing_key_without_request(self) -> None:
        """Test that a lazy issue without the key yields None and no GET."""
        issue, requester = _lazy_issue(
            {"number": 5, "url": "https://api.github.com/repos/o/r/issues/5"}
        )

        assert sub_issues_payload_counts(issue) == SubIssuesPayloadCounts(None, None)
        requester.requestJsonAndCheck.assert_not_called()
        requester.requestJson.assert_not_called()

    @pytest.mark.parametrize(
        "summary", [None, [1, 2], "x", 3], ids=["none", "list", "str", "int"]
    )
    def test_non_dict_summary_is_unknown(self, summary: object) -> None:
        """Test that a non-dict summary yields all None."""
        issue, _ = _issue({"number": 5, "sub_issues_summary": summary})

        assert sub_issues_payload_counts(issue) == SubIssuesPayloadCounts(None, None)

    @pytest.mark.parametrize("bad", [True, "2", 2.0], ids=["bool", "str", "float"])
    def test_non_int_count_is_none(self, bad: object) -> None:
        """Test that a non-int count maps to None and the other is kept."""
        issue, _ = _issue(
            {"number": 5, "sub_issues_summary": {"total": bad, "completed": 0}}
        )

        assert sub_issues_payload_counts(issue) == SubIssuesPayloadCounts(None, 0)

    def test_magic_mock_issue_is_unknown(self) -> None:
        """Test that a MagicMock _rawData yields all None."""
        assert sub_issues_payload_counts(MagicMock()) == SubIssuesPayloadCounts(
            None, None
        )


class TestParentFromIssueApiUrl:
    """Test suite for parent_from_issue_api_url."""

    @pytest.mark.parametrize(
        "url",
        [
            "https://api.github.com/repos/o/r/issues/5",
            "https://ghe.example.com/api/v3/repos/o/r/issues/5",
            "https://api.github.com/repos/o/r/issues/5/",
        ],
        ids=["github_com", "ghe", "trailing_slash"],
    )
    def test_parses_repo_and_number(self, url: str) -> None:
        """Test that a valid issue API URL yields its repo and number."""
        assert parent_from_issue_api_url(url) == {"repo": "o/r", "number": 5}

    @pytest.mark.parametrize(
        "url",
        [
            None,
            5,
            MagicMock(),
            "https://api.github.com/repos/o/r/pulls/5",
            "https://api.github.com/repos/o/r/issues/abc",
            "https://api.github.com/repos/o/r/issues/0",
            "https://api.github.com/repos/o/r/issues/²",
            "issues/5",
            "",
        ],
        ids=[
            "none",
            "int",
            "mock",
            "wrong_segment",
            "non_digit",
            "zero",
            "non_ascii_digit",
            "too_short",
            "empty",
        ],
    )
    def test_invalid_is_none(self, url: object) -> None:
        """Test that anything but a valid issue API URL yields None."""
        assert parent_from_issue_api_url(url) is None
