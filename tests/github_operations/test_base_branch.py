"""Tests for the manager-building base-branch detection in github_operations.

The real low-level detector in ``git_operations.base_branch`` runs; only the
manager classes and git helpers are mocked.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from mcp_workspace.git_operations.base_branch import BaseBranchSource
from mcp_workspace.github_operations.base_branch import (
    detect_base_branch,
    detect_base_branch_with_source,
)
from mcp_workspace.github_operations.issues.types import IssueData

_MODULE = "mcp_workspace.github_operations.base_branch"
_LOW_LEVEL = "mcp_workspace.git_operations.base_branch"
PROJECT_DIR = Path("/repo")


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


def _prs(base: str | None) -> list[dict[str, Any]]:
    """PR lookup result: one PR with ``base``, or none."""
    return [{"base_branch": base, "number": 7}] if base else []


@pytest.fixture(name="mocks")
def _mocks() -> Iterator[dict[str, MagicMock]]:
    """Patch managers and git helpers; every source but the issue/PR is empty."""
    with (
        patch(f"{_MODULE}.get_current_branch_name") as current,
        patch(f"{_MODULE}.PullRequestManager") as pr_cls,
        patch(f"{_MODULE}.IssueManager") as issue_cls,
        patch(f"{_LOW_LEVEL}.detect_parent_branch_via_merge_base") as merge_base,
        patch(f"{_LOW_LEVEL}.get_default_branch_name") as default,
        patch(f"{_LOW_LEVEL}.remote_branch_exists") as remote_exists,
    ):
        current.return_value = "123-feature"
        pr_cls.return_value.find_pull_request_by_head.return_value = []
        issue_cls.return_value.find_issue.return_value = _issue()
        merge_base.return_value = None
        default.return_value = None
        remote_exists.return_value = False
        yield {
            "current": current,
            "pr_cls": pr_cls,
            "issue_cls": issue_cls,
            "merge_base": merge_base,
            "default": default,
        }


@pytest.mark.parametrize(
    ("issue_base", "pr_base", "merge_base", "default", "expected"),
    [
        (
            "feature/v2",
            "from-pr",
            "develop",
            "main",
            ("feature/v2", BaseBranchSource.ISSUE),
        ),
        (None, "from-pr", "develop", "main", ("from-pr", BaseBranchSource.PR)),
        (None, None, "develop", "main", ("develop", BaseBranchSource.MERGE_BASE)),
        (None, None, None, "main", ("main", BaseBranchSource.DEFAULT)),
        (None, None, None, None, None),
    ],
    ids=["issue", "pr", "merge_base", "default", "nothing"],
)
def test_detection_order(
    mocks: dict[str, MagicMock],
    issue_base: str | None,
    pr_base: str | None,
    merge_base: str | None,
    default: str | None,
    expected: tuple[str, BaseBranchSource] | None,
) -> None:
    """Issue → PR → merge-base → default, with the branch auto-detected."""
    mocks["issue_cls"].return_value.find_issue.return_value = _issue(
        base_branch=issue_base
    )
    mocks["pr_cls"].return_value.find_pull_request_by_head.return_value = _prs(pr_base)
    mocks["merge_base"].return_value = merge_base
    mocks["default"].return_value = default

    assert detect_base_branch_with_source(PROJECT_DIR) == expected

    mocks["current"].assert_called_once_with(PROJECT_DIR)
    mocks["pr_cls"].assert_called_once_with(PROJECT_DIR)
    mocks["issue_cls"].assert_called_once_with(project_dir=PROJECT_DIR)
    mocks["issue_cls"].return_value.find_issue.assert_called_once_with(123)


@pytest.mark.parametrize(
    ("pr_fails", "issue_fails", "merge_base", "expected"),
    [
        (True, False, None, ("feature/v2", BaseBranchSource.ISSUE)),
        (False, True, None, ("from-pr", BaseBranchSource.PR)),
        (True, True, "develop", ("develop", BaseBranchSource.MERGE_BASE)),
        (True, True, None, ("main", BaseBranchSource.DEFAULT)),
    ],
    ids=["pr_fails", "issue_fails", "both_fail_merge_base", "both_fail_default"],
)
def test_manager_failure_does_not_cancel_other(
    mocks: dict[str, MagicMock],
    pr_fails: bool,
    issue_fails: bool,
    merge_base: str | None,
    expected: tuple[str, BaseBranchSource],
) -> None:
    """A manager that can't be built is skipped; the other one still runs."""
    mocks["issue_cls"].return_value.find_issue.return_value = _issue(
        base_branch="feature/v2"
    )
    mocks["pr_cls"].return_value.find_pull_request_by_head.return_value = _prs(
        "from-pr"
    )
    if pr_fails:
        mocks["pr_cls"].side_effect = ValueError("no token")
    if issue_fails:
        mocks["issue_cls"].side_effect = ValueError("no token")
    mocks["merge_base"].return_value = merge_base
    mocks["default"].return_value = "main"

    assert detect_base_branch_with_source(PROJECT_DIR) == expected


@pytest.mark.parametrize(
    ("current_branch", "issue_data", "expected"),
    [
        (
            "123-feature",
            _issue(base_branch="feature/v2"),
            ("feature/v2", BaseBranchSource.ISSUE),
        ),
        ("feature-x", None, ("from-pr", BaseBranchSource.PR)),
    ],
    ids=["issue_data_given", "branch_without_issue_number"],
)
def test_issue_manager_not_built(
    mocks: dict[str, MagicMock],
    current_branch: str,
    issue_data: IssueData | None,
    expected: tuple[str, BaseBranchSource],
) -> None:
    """No IssueManager when issue_data is given or the branch has no number."""
    mocks["pr_cls"].return_value.find_pull_request_by_head.return_value = _prs(
        "from-pr"
    )

    result = detect_base_branch_with_source(
        PROJECT_DIR, current_branch=current_branch, issue_data=issue_data
    )

    assert result == expected
    mocks["issue_cls"].assert_not_called()
    mocks["current"].assert_not_called()


def test_detached_head_returns_none(mocks: dict[str, MagicMock]) -> None:
    """No current branch → None, and no manager is built."""
    mocks["current"].return_value = None
    mocks["default"].return_value = "main"

    assert detect_base_branch_with_source(PROJECT_DIR) is None

    mocks["pr_cls"].assert_not_called()
    mocks["issue_cls"].assert_not_called()


@pytest.mark.parametrize(
    ("fetched", "issue_data"),
    [
        (_issue(base_branch="feature/v2", base_branch_error="malformed"), None),
        (None, _issue(base_branch_error="malformed")),
    ],
    ids=["fetched_issue", "passed_issue_data"],
)
def test_malformed_base_branch_falls_back(
    mocks: dict[str, MagicMock],
    fetched: IssueData | None,
    issue_data: IssueData | None,
) -> None:
    """A malformed Base Branch section is skipped; the PR base answers."""
    if fetched is not None:
        mocks["issue_cls"].return_value.find_issue.return_value = fetched
    mocks["pr_cls"].return_value.find_pull_request_by_head.return_value = _prs(
        "from-pr"
    )
    mocks["default"].return_value = "main"

    result = detect_base_branch_with_source(PROJECT_DIR, issue_data=issue_data)

    assert result == ("from-pr", BaseBranchSource.PR)


@pytest.mark.parametrize(
    ("default", "expected"),
    [("main", "main"), (None, None)],
    ids=["found", "nothing"],
)
def test_detect_base_branch_returns_name_only(
    mocks: dict[str, MagicMock], default: str | None, expected: str | None
) -> None:
    """detect_base_branch strips the source and passes None through."""
    mocks["default"].return_value = default

    assert detect_base_branch(PROJECT_DIR) == expected
