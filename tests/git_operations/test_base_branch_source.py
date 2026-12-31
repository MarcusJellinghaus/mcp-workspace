"""Tests for detect_base_branch_with_source and BaseBranchSource."""

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock, Mock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.git_operations.base_branch import (
    BaseBranchSource,
    _fetch_issue_data,
    detect_base_branch,
    detect_base_branch_with_source,
)
from mcp_workspace.github_operations.issues.types import IssueData
from tests.github_operations._issue_test_helpers import make_issue_manager

_MODULE = "mcp_workspace.git_operations.base_branch"


def _issue(
    number: int = 123,
    base_branch: str | None = None,
    base_branch_error: str | None = None,
) -> IssueData:
    """Build IssueData with optional base branch fields."""
    data = IssueData(
        number=number,
        title="test",
        body="",
        state="open",
        labels=[],
        assignees=[],
        user=None,
        created_at=None,
        updated_at=None,
        url="",
        locked=False,
        author_association="OWNER",
    )
    if base_branch is not None:
        data["base_branch"] = base_branch
    if base_branch_error is not None:
        data["base_branch_error"] = base_branch_error
    return data


def _pr_manager(base: str | None) -> MagicMock:
    """Build a PR manager mock returning one PR with ``base`` (or none)."""
    manager = MagicMock()
    manager.find_pull_request_by_head.return_value = (
        [{"base_branch": base, "number": 7}] if base else []
    )
    return manager


@pytest.fixture(name="git_mocks")
def _git_mocks() -> Iterator[dict[str, MagicMock]]:
    """Patch git queries used by detection; merge-base and default fail by default."""
    with (
        patch(f"{_MODULE}.get_current_branch_name") as current,
        patch(f"{_MODULE}.detect_parent_branch_via_merge_base") as merge_base,
        patch(f"{_MODULE}.get_default_branch_name") as default,
        patch(f"{_MODULE}.remote_branch_exists") as remote_exists,
    ):
        current.return_value = "123-feature"
        merge_base.return_value = None
        default.return_value = None
        remote_exists.return_value = False
        yield {
            "current": current,
            "merge_base": merge_base,
            "default": default,
        }


class TestDetectBaseBranchWithSource:
    """Each detection source is tagged correctly."""

    def test_issue_source(self, git_mocks: dict[str, MagicMock]) -> None:
        """Issue data with base_branch → ISSUE."""
        result = detect_base_branch_with_source(
            Path("/repo"), issue_data=_issue(base_branch="develop")
        )
        assert result == ("develop", BaseBranchSource.ISSUE)
        git_mocks["merge_base"].assert_not_called()

    def test_pr_source(self, git_mocks: dict[str, MagicMock]) -> None:
        """Open PR base → PR."""
        result = detect_base_branch_with_source(
            Path("/repo"), pr_manager=_pr_manager("from-pr")
        )
        assert result == ("from-pr", BaseBranchSource.PR)
        git_mocks["merge_base"].assert_not_called()

    def test_merge_base_source(self, git_mocks: dict[str, MagicMock]) -> None:
        """Merge-base winner → MERGE_BASE."""
        git_mocks["merge_base"].return_value = "develop"
        result = detect_base_branch_with_source(Path("/repo"))
        assert result == ("develop", BaseBranchSource.MERGE_BASE)

    def test_default_source(self, git_mocks: dict[str, MagicMock]) -> None:
        """Default branch fallback → DEFAULT."""
        git_mocks["default"].return_value = "main"
        result = detect_base_branch_with_source(Path("/repo"))
        assert result == ("main", BaseBranchSource.DEFAULT)

    def test_all_fail_returns_none(self, git_mocks: dict[str, MagicMock]) -> None:
        """Nothing detected → None."""
        assert detect_base_branch_with_source(Path("/repo")) is None

    def test_detached_head_returns_none(self, git_mocks: dict[str, MagicMock]) -> None:
        """No current branch → None."""
        git_mocks["current"].return_value = None
        git_mocks["default"].return_value = "main"
        assert detect_base_branch_with_source(Path("/repo")) is None

    def test_enum_values(self) -> None:
        """Enum values match the documented strings."""
        assert [s.value for s in BaseBranchSource] == [
            "issue",
            "pr",
            "merge_base",
            "default",
        ]


class TestIssueManager:
    """Fetching issue data through an issue_manager."""

    def test_fetches_issue_from_branch_number(
        self, git_mocks: dict[str, MagicMock]
    ) -> None:
        """Branch 123-x → find_issue(123) → ISSUE."""
        manager = MagicMock()
        manager.find_issue.return_value = _issue(base_branch="develop")
        result = detect_base_branch_with_source(
            Path("/repo"), current_branch="123-x", issue_manager=manager
        )
        assert result == ("develop", BaseBranchSource.ISSUE)
        manager.find_issue.assert_called_once_with(123)

    def test_base_branch_error_falls_through(
        self, git_mocks: dict[str, MagicMock]
    ) -> None:
        """Issue with base_branch_error is not trusted → next source."""
        manager = MagicMock()
        manager.find_issue.return_value = _issue(
            base_branch="develop", base_branch_error="malformed"
        )
        result = detect_base_branch_with_source(
            Path("/repo"),
            current_branch="123-x",
            pr_manager=_pr_manager("from-pr"),
            issue_manager=manager,
        )
        assert result == ("from-pr", BaseBranchSource.PR)

    def test_branch_without_number_skips_fetch(
        self, git_mocks: dict[str, MagicMock]
    ) -> None:
        """No issue number in branch → find_issue not called."""
        manager = MagicMock()
        result = detect_base_branch_with_source(
            Path("/repo"),
            current_branch="feature-x",
            pr_manager=_pr_manager("from-pr"),
            issue_manager=manager,
        )
        assert result == ("from-pr", BaseBranchSource.PR)
        manager.find_issue.assert_not_called()

    @pytest.mark.parametrize(
        ("status", "expected_levels"),
        [(404, []), (500, [logging.ERROR, logging.WARNING])],
        ids=["missing", "server-error"],
    )
    def test_failed_read_falls_through(
        self,
        git_mocks: dict[str, MagicMock],
        caplog: pytest.LogCaptureFixture,
        status: int,
        expected_levels: list[int],
    ) -> None:
        """Missing issue → silent; server error → logged. Both → next source."""
        manager = make_issue_manager()
        repo = cast(Mock, manager._repository)
        repo.get_issue.side_effect = GithubException(status, {"message": "x"})
        result = detect_base_branch_with_source(
            Path("/repo"),
            current_branch="123-x",
            pr_manager=_pr_manager("from-pr"),
            issue_manager=manager,
        )
        assert result == ("from-pr", BaseBranchSource.PR)
        repo.get_issue.assert_called_once_with(123)
        levels = [r.levelno for r in caplog.records if r.levelno >= logging.WARNING]
        assert levels == expected_levels

    def test_missing_issue_falls_through(self, git_mocks: dict[str, MagicMock]) -> None:
        """find_issue returning None → next source."""
        manager = MagicMock()
        manager.find_issue.return_value = None
        result = detect_base_branch_with_source(
            Path("/repo"),
            current_branch="123-x",
            pr_manager=_pr_manager("from-pr"),
            issue_manager=manager,
        )
        assert result == ("from-pr", BaseBranchSource.PR)

    def test_issue_data_given_skips_fetch(
        self, git_mocks: dict[str, MagicMock]
    ) -> None:
        """issue_data without base_branch plus issue_manager → no fetch."""
        manager = MagicMock()
        result = detect_base_branch_with_source(
            Path("/repo"),
            current_branch="123-x",
            issue_data=_issue(),
            pr_manager=_pr_manager("from-pr"),
            issue_manager=manager,
        )
        assert result == ("from-pr", BaseBranchSource.PR)
        manager.find_issue.assert_not_called()

    def test_fetch_issue_data_returns_issue(self) -> None:
        """_fetch_issue_data returns the trusted issue."""
        manager = MagicMock()
        issue = _issue(base_branch="develop")
        manager.find_issue.return_value = issue
        assert _fetch_issue_data(manager, "123-x") is issue


class TestDetectBaseBranchWrapper:
    """detect_base_branch returns only the name."""

    def test_returns_name_only(self, git_mocks: dict[str, MagicMock]) -> None:
        """Wrapper strips the source."""
        git_mocks["default"].return_value = "main"
        assert detect_base_branch(Path("/repo")) == "main"

    def test_returns_none_when_all_fail(self, git_mocks: dict[str, MagicMock]) -> None:
        """Wrapper passes through None."""
        assert detect_base_branch(Path("/repo")) is None

    def test_wrapper_uses_issue_manager(self, git_mocks: dict[str, MagicMock]) -> None:
        """Wrapper forwards issue_manager."""
        manager = MagicMock()
        manager.find_issue.return_value = _issue(base_branch="develop")
        assert (
            detect_base_branch(
                Path("/repo"), current_branch="123-x", issue_manager=manager
            )
            == "develop"
        )
