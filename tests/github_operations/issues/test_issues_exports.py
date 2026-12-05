"""Exports of the mcp_workspace.github_operations.issues package."""

from mcp_workspace.github_operations import issues


def test_refresh_and_ref_types_exported() -> None:
    """refresh_issue_in_cache and IssueRefData are importable and in __all__."""
    # pylint: disable-next=import-outside-toplevel
    from mcp_workspace.github_operations.issues import (
        IssueRefData,
        refresh_issue_in_cache,
    )

    assert callable(refresh_issue_in_cache)
    assert IssueRefData.__name__ == "IssueRefData"
    assert "refresh_issue_in_cache" in issues.__all__
    assert "IssueRefData" in issues.__all__
