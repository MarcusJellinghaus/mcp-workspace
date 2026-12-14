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


def test_issue_prs_exported() -> None:
    """IssuePR, IssuePRs and query_issue_prs are importable and in __all__."""
    # pylint: disable-next=import-outside-toplevel
    from mcp_workspace.github_operations.issues import (
        IssuePR,
        IssuePRs,
        query_issue_prs,
    )

    assert callable(query_issue_prs)
    assert IssuePR.__name__ == "IssuePR"
    assert IssuePRs.__name__ == "IssuePRs"
    for name in ("IssuePR", "IssuePRs", "query_issue_prs"):
        assert name in issues.__all__
