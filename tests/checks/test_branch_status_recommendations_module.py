"""Tests for the branch_status_recommendations module and its re-exports.

Existing tests import and patch the recommendation names on
``mcp_workspace.checks.branch_status``; they must stay the very same objects
as the ones defined in ``branch_status_recommendations``.
"""

from mcp_workspace.checks import branch_status, branch_status_recommendations
from mcp_workspace.checks.branch_status_rendering import CIStatus


class TestReExports:
    """branch_status re-exports the recommendation names unchanged."""

    def test_generate_recommendations_is_same_object(self) -> None:
        assert (
            branch_status._generate_recommendations
            is branch_status_recommendations._generate_recommendations
        )

    def test_apply_pr_merge_override_is_same_object(self) -> None:
        assert (
            branch_status._apply_pr_merge_override
            is branch_status_recommendations._apply_pr_merge_override
        )

    def test_linked_branch_blocks_key_is_same_object(self) -> None:
        assert (
            branch_status._LINKED_BRANCH_BLOCKS_KEY
            is branch_status_recommendations._LINKED_BRANCH_BLOCKS_KEY
        )


def test_generate_recommendations_ready_to_merge() -> None:
    result = branch_status_recommendations._generate_recommendations(
        {"ci_status": CIStatus.PASSED, "rebase_needed": False}
    )

    assert result == ["Ready to merge"]
