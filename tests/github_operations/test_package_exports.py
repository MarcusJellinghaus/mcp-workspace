"""Package-level export tests for mcp_workspace.github_operations.

Pure import tests (no external resources) verifying the public API surface.
"""

import mcp_workspace.git_operations.base_branch as git_base_branch
import mcp_workspace.github_operations as github_operations
from mcp_workspace.github_operations import (
    IssueIdentityMismatchError,
    MergeResult,
    PullRequestData,
    RateLimitStatus,
    UpdateBranchResult,
    detect_base_branch,
    detect_base_branch_with_source,
    get_rate_limit_status,
    github_security_rows,
    verify_github_security,
)


def test_merge_result_and_pr_data_exported() -> None:
    """MergeResult, PullRequestData and UpdateBranchResult are importable and in __all__."""
    assert MergeResult is not None
    assert PullRequestData is not None
    assert UpdateBranchResult is not None
    assert "MergeResult" in github_operations.__all__
    assert "PullRequestData" in github_operations.__all__
    assert "UpdateBranchResult" in github_operations.__all__


def test_issue_identity_mismatch_error_exported() -> None:
    """IssueIdentityMismatchError is importable, a ValueError, and in __all__."""
    assert IssueIdentityMismatchError is not None
    assert issubclass(IssueIdentityMismatchError, ValueError)
    assert "IssueIdentityMismatchError" in github_operations.__all__


def test_github_security_rows_exported() -> None:
    """github_security_rows is importable and in __all__."""
    assert github_security_rows is not None
    assert "github_security_rows" in github_operations.__all__


def test_verify_github_security_exported() -> None:
    """verify_github_security is importable and in __all__."""
    assert verify_github_security is not None
    assert "verify_github_security" in github_operations.__all__


def test_rate_limit_status_exported() -> None:
    """get_rate_limit_status and RateLimitStatus are importable and in __all__."""
    assert get_rate_limit_status is not None
    assert RateLimitStatus is not None
    assert "get_rate_limit_status" in github_operations.__all__
    assert "RateLimitStatus" in github_operations.__all__


def test_detect_base_branch_exported() -> None:
    """Both detection functions are exported and are not the git_operations ones."""
    assert "detect_base_branch" in github_operations.__all__
    assert "detect_base_branch_with_source" in github_operations.__all__
    assert detect_base_branch is not git_base_branch.detect_base_branch
    assert (
        detect_base_branch_with_source
        is not git_base_branch.detect_base_branch_with_source
    )
