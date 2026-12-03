"""Tests for the GitHub issue read-only tools in toolset/github_read.py."""

from collections.abc import Generator
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from mcp_workspace.github_operations import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues.issue_prs import IssuePR, IssuePRs
from mcp_workspace.github_operations.issues.types import IssueData
from tests.conftest import ToolMap

from ._github_read_tools_helpers import make_comment as _make_comment
from ._github_read_tools_helpers import make_issue as _make_issue

ISSUE_PRS_LOOKUP = "mcp_workspace.github_operations.issues.issue_prs.query_issue_prs"


@pytest.fixture(autouse=True)
def issue_prs_lookup() -> Generator[MagicMock, None, None]:
    """Stub the issue-PR lookup; tests set its return value when needed."""
    with patch(ISSUE_PRS_LOOKUP, return_value=IssuePRs()) as lookup:
        yield lookup


def _not_found_issue() -> IssueData:
    """The empty IssueData returned for a missing issue."""
    return IssueData(
        number=0,
        title="",
        body="",
        state="",
        labels=[],
        assignees=[],
        user=None,
        created_at=None,
        updated_at=None,
        url="",
        locked=False,
        author_association="OWNER",
    )


# =============================================================================
# github_issue_view tests
# =============================================================================


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_basic(mock_manager_cls: MagicMock, tools: ToolMap) -> None:
    """Returns formatted text with title, state, body."""
    issue = _make_issue()
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = issue
    mock_mgr.get_comments.return_value = []
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_view"](number=42)

    assert "#42" in result
    assert "Test issue" in result
    assert "open" in result
    assert "Issue body text" in result
    mock_mgr.get_issue.assert_called_once_with(42)


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_with_comments(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Comments included when include_comments=True."""
    issue = _make_issue()
    comments = [_make_comment(body="Great work!")]
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = issue
    mock_mgr.get_comments.return_value = comments
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_view"](number=42, include_comments=True)

    assert "Great work!" in result
    assert "Comments" in result
    mock_mgr.get_comments.assert_called_once_with(42)


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_without_comments(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """No comments when include_comments=False."""
    issue = _make_issue()
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = issue
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_view"](number=42, include_comments=False)

    assert "Test issue" in result
    mock_mgr.get_comments.assert_not_called()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_not_found(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Returns error text when issue number=0 (empty IssueData)."""
    empty_issue = IssueData(
        number=0,
        title="",
        body="",
        state="",
        labels=[],
        assignees=[],
        user=None,
        created_at=None,
        updated_at=None,
        url="",
        locked=False,
        author_association="OWNER",
    )
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = empty_issue
    mock_mgr._get_repository.return_value.full_name = "owner/repo"
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_view"](number=999)

    assert result == "Error: Issue #999 not found in owner/repo"


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_not_found_repo_unreachable(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """An inaccessible repository names the API base URL, not a missing issue."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = IssueData(
        number=0,
        title="",
        body="",
        state="",
        labels=[],
        assignees=[],
        user=None,
        created_at=None,
        updated_at=None,
        url="",
        locked=False,
        author_association="OWNER",
    )
    mock_mgr._get_repository.return_value = None
    mock_mgr.repo_identifier.api_base_url = "https://gitlab.com/api/v3"
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_view"](number=999)

    assert (
        result == "Error: Could not access repository (tried https://gitlab.com/api/v3)"
    )


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_transferred(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A transferred issue renders the transfer target with one Error: prefix."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue.side_effect = IssueIdentityMismatchError(
        "Issue #72 was transferred to MarcusJellinghaus/mcp-workspace#220 "
        "— https://github.com/MarcusJellinghaus/mcp-workspace/issues/220"
    )
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_view"](number=72)

    assert result == (
        "Error: Issue #72 was transferred to "
        "MarcusJellinghaus/mcp-workspace#220 "
        "— https://github.com/MarcusJellinghaus/mcp-workspace/issues/220"
    )


@patch("mcp_workspace.github_operations.issues.IssueBranchManager")
@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_linked_branches_off(
    mock_manager_cls: MagicMock, mock_branch_cls: MagicMock, tools: ToolMap
) -> None:
    """By default no lookup is made and no Linked branches line is rendered."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _make_issue()
    mock_mgr.get_comments.return_value = []
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_view"](number=42)

    mock_branch_cls.assert_not_called()
    assert "Linked branches" not in result


@patch("mcp_workspace.github_operations.issues.IssueBranchManager")
@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_linked_branches_on(
    mock_manager_cls: MagicMock,
    mock_branch_cls: MagicMock,
    project_dir: Path,
    tools: ToolMap,
) -> None:
    """The flag looks up linked branches in the workspace repo and renders them."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _make_issue()
    mock_mgr.get_comments.return_value = []
    mock_manager_cls.return_value = mock_mgr
    mock_branch_mgr = mock_branch_cls.return_value
    mock_branch_mgr.get_linked_branches_or_none.return_value = ["42-fix"]

    result = tools["github_issue_view"](number=42, include_linked_branches=True)

    assert "Linked branches: 42-fix" in result
    assert mock_branch_cls.call_args.kwargs == {"project_dir": project_dir}
    mock_branch_mgr.get_linked_branches_or_none.assert_called_once_with(42)


@pytest.mark.parametrize(
    "failure",
    ["lookup_raises", "lookup_returns_none", "constructor_raises"],
)
@patch("mcp_workspace.github_operations.issues.IssueBranchManager")
@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_linked_branches_failure(
    mock_manager_cls: MagicMock,
    mock_branch_cls: MagicMock,
    failure: str,
    tools: ToolMap,
) -> None:
    """A failed lookup renders an unknown line instead of failing the view."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _make_issue()
    mock_mgr.get_comments.return_value = []
    mock_manager_cls.return_value = mock_mgr
    lookup = mock_branch_cls.return_value.get_linked_branches_or_none
    if failure == "lookup_raises":
        lookup.side_effect = RuntimeError("GraphQL down")
    elif failure == "lookup_returns_none":
        lookup.return_value = None
    else:
        mock_branch_cls.side_effect = ValueError("no token")

    result = tools["github_issue_view"](number=42, include_linked_branches=True)

    assert result.startswith("# #42")
    assert "Linked branches: unknown (lookup failed)" in result
    assert "Error:" not in result


@patch("mcp_workspace.github_operations.issues.IssueBranchManager")
@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_not_found_skips_linked_branches(
    mock_manager_cls: MagicMock, mock_branch_cls: MagicMock, tools: ToolMap
) -> None:
    """A missing issue returns the not-found error without a branch lookup."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = IssueData(
        number=0,
        title="",
        body="",
        state="",
        labels=[],
        assignees=[],
        user=None,
        created_at=None,
        updated_at=None,
        url="",
        locked=False,
        author_association="OWNER",
    )
    mock_mgr._get_repository.return_value.full_name = "owner/repo"
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_view"](number=999, include_linked_branches=True)

    assert result == "Error: Issue #999 not found in owner/repo"
    mock_branch_cls.assert_not_called()


def _untrusted_issue() -> IssueData:
    """An issue written by an outside contributor."""
    issue = _make_issue()
    issue["user"] = "mallory"
    issue["author_association"] = "NONE"
    return issue


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_fence_id_differs_per_call(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Each call fences with a fresh random id."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _untrusted_issue()
    mock_mgr.get_comments.return_value = []
    mock_manager_cls.return_value = mock_mgr

    with patch("secrets.token_hex", side_effect=["a" * 16, "b" * 16]) as token_hex:
        first = tools["github_issue_view"](number=42)
        second = tools["github_issue_view"](number=42)

    assert token_hex.call_args_list[0].args == (8,)
    assert f'</untrusted id="{"a" * 16}">' in first
    assert f'</untrusted id="{"b" * 16}">' in second


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_real_fence_ids_differ(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Unpatched, two calls produce different fence ids."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _untrusted_issue()
    mock_mgr.get_comments.return_value = []
    mock_manager_cls.return_value = mock_mgr

    first = tools["github_issue_view"](number=42)
    second = tools["github_issue_view"](number=42)

    assert "</untrusted id=" in first
    assert first != second


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_allowlist_not_read_when_all_trusted(
    mock_manager_cls: MagicMock, monkeypatch: pytest.MonkeyPatch, tools: ToolMap
) -> None:
    """Every author is OWNER, so the allowlist is never read."""
    allowlist = MagicMock(return_value=frozenset())
    monkeypatch.setattr("mcp_workspace.config.get_trusted_commenters", allowlist)
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _make_issue()
    mock_mgr.get_comments.return_value = [_make_comment()]
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_view"](number=42)

    allowlist.assert_not_called()
    assert "<untrusted" not in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_allowlist_read_once_when_untrusted(
    mock_manager_cls: MagicMock, monkeypatch: pytest.MonkeyPatch, tools: ToolMap
) -> None:
    """An untrusted role triggers one allowlist read, which is applied."""
    allowlist = MagicMock(return_value=frozenset({"carol"}))
    monkeypatch.setattr("mcp_workspace.config.get_trusted_commenters", allowlist)
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _make_issue()
    mock_mgr.get_comments.return_value = [
        _make_comment(user="carol", author_association="NONE", body="allowed"),
        _make_comment(user="dave", author_association="NONE", body="fenced"),
    ]
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_view"](number=42)

    allowlist.assert_called_once_with()
    assert result.count("<untrusted ") == 1
    assert 'author="@dave"' in result
    assert "**carol** (2024-01-03T00:00:00):\nallowed" in result


@patch("mcp_workspace.github_operations.issues.IssueBranchManager")
@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_issue_prs_rendered(
    mock_manager_cls: MagicMock,
    mock_branch_cls: MagicMock,
    issue_prs_lookup: MagicMock,
    tools: ToolMap,
) -> None:
    """The PR and Closed lines come from one lookup on the existing manager."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _make_issue()
    mock_mgr.get_comments.return_value = []
    mock_manager_cls.return_value = mock_mgr
    issue_prs_lookup.return_value = IssuePRs(
        (IssuePR("#7", "merged", False, "main", "bob", "OWNER"),),
        True,
        "COMPLETED",
        "PR #7",
    )

    result = tools["github_issue_view"](number=42)

    assert "PR: #7 merged → main" in result
    assert "Closed: completed by PR #7" in result
    issue_prs_lookup.assert_called_once_with(mock_mgr, 42)
    mock_branch_cls.assert_not_called()


@pytest.mark.parametrize("failure", ["raises", "returns_none"])
@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_issue_prs_failure(
    mock_manager_cls: MagicMock,
    issue_prs_lookup: MagicMock,
    failure: str,
    tools: ToolMap,
) -> None:
    """A failed PR lookup renders an unknown line instead of failing the view."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _make_issue()
    mock_mgr.get_comments.return_value = []
    mock_manager_cls.return_value = mock_mgr
    if failure == "raises":
        issue_prs_lookup.side_effect = RuntimeError("GraphQL down")
    else:
        issue_prs_lookup.return_value = None

    result = tools["github_issue_view"](number=42)

    assert result.startswith("# #42")
    assert "PR: unknown (lookup failed)" in result
    assert "Error:" not in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_not_found_skips_issue_prs(
    mock_manager_cls: MagicMock, issue_prs_lookup: MagicMock, tools: ToolMap
) -> None:
    """A missing issue returns the not-found error without a PR lookup."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _not_found_issue()
    mock_mgr._get_repository.return_value.full_name = "owner/repo"
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_view"](number=999)

    assert result == "Error: Issue #999 not found in owner/repo"
    issue_prs_lookup.assert_not_called()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_issue_prs_allowlist(
    mock_manager_cls: MagicMock,
    issue_prs_lookup: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    tools: ToolMap,
) -> None:
    """PR authors join the allowlist check; another repo's PR needs the list."""
    allowlist = MagicMock(return_value=frozenset({"carol"}))
    monkeypatch.setattr("mcp_workspace.config.get_trusted_commenters", allowlist)
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _make_issue()
    mock_mgr.get_comments.return_value = [_make_comment()]
    mock_manager_cls.return_value = mock_mgr
    issue_prs_lookup.return_value = IssuePRs(
        (
            IssuePR("#8", "open", False, "main", "dave", "NONE"),
            IssuePR("o/r#3", "merged", False, "main", "carol", None),
        )
    )

    result = tools["github_issue_view"](number=42)

    allowlist.assert_called_once_with()
    assert "PR: o/r#3 merged → main" in result
    assert "PR: [untrusted @dave] #8 open → main" in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_issue_prs_all_trusted_skips_allowlist(
    mock_manager_cls: MagicMock,
    issue_prs_lookup: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    tools: ToolMap,
) -> None:
    """An OWNER PR next to OWNER issue and comments never reads the allowlist."""
    allowlist = MagicMock(return_value=frozenset())
    monkeypatch.setattr("mcp_workspace.config.get_trusted_commenters", allowlist)
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = _make_issue()
    mock_mgr.get_comments.return_value = [_make_comment()]
    mock_manager_cls.return_value = mock_mgr
    issue_prs_lookup.return_value = IssuePRs(
        (IssuePR("#9", "open", False, "main", "bob", "OWNER"),)
    )

    result = tools["github_issue_view"](number=42)

    allowlist.assert_not_called()
    assert "PR: #9 open → main" in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_view_error(mock_manager_cls: MagicMock, tools: ToolMap) -> None:
    """Returns 'Error: ...' on exception."""
    mock_manager_cls.side_effect = RuntimeError("connection failed")

    result = tools["github_issue_view"](number=42)

    assert result == "Error: connection failed"


# =============================================================================
# github_issue_list tests
# =============================================================================


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_list_basic(mock_manager_cls: MagicMock, tools: ToolMap) -> None:
    """Returns compact summary lines."""
    issues = [
        _make_issue(number=1, title="First"),
        _make_issue(number=2, title="Second"),
    ]
    mock_mgr = MagicMock()
    mock_mgr.list_issues.return_value = issues
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"]()

    assert "#1" in result
    assert "First" in result
    assert "#2" in result
    assert "Second" in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_list_empty(mock_manager_cls: MagicMock, tools: ToolMap) -> None:
    """An empty result names the repository that was searched."""
    mock_mgr = MagicMock()
    mock_mgr.list_issues.return_value = []
    mock_mgr._get_repository.return_value.full_name = "owner/repo"
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"]()

    assert result == "No issues found in owner/repo."


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_list_empty_repo_unreachable(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """An inaccessible repository names the API base URL, not an empty result."""
    mock_mgr = MagicMock()
    mock_mgr.list_issues.return_value = []
    mock_mgr._get_repository.return_value = None
    mock_mgr.repo_identifier.api_base_url = "https://gitlab.com/api/v3"
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"]()

    assert (
        result == "Error: Could not access repository (tried https://gitlab.com/api/v3)"
    )


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_list_with_filters(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Verifies labels/assignee/since passed through to manager."""
    mock_mgr = MagicMock()
    mock_mgr.list_issues.return_value = []
    mock_manager_cls.return_value = mock_mgr

    tools["github_issue_list"](
        state="closed",
        labels=["bug", "urgent"],
        assignee="alice",
        since="2024-06-01T00:00:00",
        max_results=10,
    )

    mock_mgr.list_issues.assert_called_once_with(
        state="closed",
        labels=["bug", "urgent"],
        assignee="alice",
        since=datetime.fromisoformat("2024-06-01T00:00:00"),
        max_results=11,
        blocked=None,
    )


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_list_notice_when_more_exist(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """The surplus over-fetched item triggers the truncation notice."""
    issues = [_make_issue(number=i, title=f"Issue {i}") for i in range(4)]
    mock_mgr = MagicMock()
    mock_mgr.list_issues.return_value = issues
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"](max_results=3)

    assert "showing 3 of 4+ results" in result
    issue_lines = [line for line in result.splitlines() if line.startswith("#")]
    assert len(issue_lines) == 3


@pytest.mark.parametrize("max_results", [0, -1])
@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_list_non_positive_max_results(
    mock_manager_cls: MagicMock, max_results: int, tools: ToolMap
) -> None:
    """A zero or negative cap lists nothing and never reports a negative count."""
    mock_mgr = MagicMock()
    mock_mgr.list_issues.return_value = [_make_issue(number=1, title="First")]
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"](max_results=max_results)

    assert mock_mgr.list_issues.call_args.kwargs["max_results"] == 1
    # The over-fetch found an issue, so the notice must not claim none exist.
    assert "No issues found." not in result
    assert result == (
        "... showing 0 of 1+ results "
        "— raise max_results or narrow with state/labels/assignee/since/blocked."
    )


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_list_untrusted_prefix(
    mock_manager_cls: MagicMock, monkeypatch: pytest.MonkeyPatch, tools: ToolMap
) -> None:
    """An untrusted issue is prefixed end to end; the allowlist is applied."""
    allowlist = MagicMock(return_value=frozenset({"carol"}))
    monkeypatch.setattr("mcp_workspace.config.get_trusted_commenters", allowlist)
    untrusted = _make_issue(number=412, title="Fix login", labels=["x"])
    untrusted["user"] = "abc"
    untrusted["author_association"] = "NONE"
    allowlisted = _make_issue(number=5, title="Carol's", labels=["x"])
    allowlisted["user"] = "carol"
    allowlisted["author_association"] = "NONE"
    mock_mgr = MagicMock()
    mock_mgr.list_issues.return_value = [untrusted, allowlisted, _make_issue(7, "Ok")]
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"]()

    assert result.splitlines() == [
        "#412 [open] [untrusted @abc] Fix login  x",
        "#5 [open] Carol's  x",
        "#7 [open] Ok  bug",
    ]
    allowlist.assert_called_once_with()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_list_all_trusted_skips_allowlist(
    mock_manager_cls: MagicMock, monkeypatch: pytest.MonkeyPatch, tools: ToolMap
) -> None:
    """Every author is OWNER, so the allowlist is never read."""
    allowlist = MagicMock(return_value=frozenset())
    monkeypatch.setattr("mcp_workspace.config.get_trusted_commenters", allowlist)
    mock_mgr = MagicMock()
    mock_mgr.list_issues.return_value = [_make_issue(number=1, title="First")]
    mock_manager_cls.return_value = mock_mgr

    assert tools["github_issue_list"]() == "#1 [open] First  bug"
    allowlist.assert_not_called()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_list_error(mock_manager_cls: MagicMock, tools: ToolMap) -> None:
    """Returns 'Error: ...' on exception."""
    mock_manager_cls.side_effect = RuntimeError("API down")

    result = tools["github_issue_list"]()

    assert result == "Error: API down"
