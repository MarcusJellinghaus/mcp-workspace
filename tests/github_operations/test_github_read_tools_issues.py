"""Tests for the GitHub issue read-only tools in toolset/github_read.py."""

from collections.abc import Generator
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.github_operations import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues.graphql_reads import IssueLinks
from mcp_workspace.github_operations.issues.issue_prs import IssuePR, IssuePRs
from mcp_workspace.github_operations.issues.types import IssueData
from tests.conftest import ToolMap

from ._github_read_tools_helpers import QUERY_ISSUE_LINKS, view_manager
from ._github_read_tools_helpers import make_comment as _make_comment
from ._github_read_tools_helpers import make_issue as _make_issue

_MANAGER = "mcp_workspace.github_operations.issues.IssueManager"


@pytest.fixture(autouse=True)
def links_lookup() -> Generator[MagicMock, None, None]:
    """Stub the issue-links query; tests set its return value when needed."""
    with patch(QUERY_ISSUE_LINKS, return_value=IssueLinks(IssuePRs(), [])) as lookup:
        yield lookup


def _not_found() -> GithubException:
    """The error GitHub returns for a missing issue."""
    return GithubException(404, {"message": "Not Found"}, None)


REPO_UNREACHABLE = (
    "Failed to get repository (tried https://gitlab.com/api/v3): "
    "network error: ConnectionError"
)


def _failing_manager(mock_manager_cls: MagicMock, exc: Exception) -> MagicMock:
    mock_mgr = MagicMock()
    mock_mgr.get_issue_for_view.side_effect = exc
    mock_mgr.repo_identifier.full_name = "owner/repo"
    mock_manager_cls.return_value = mock_mgr
    return mock_mgr


# =============================================================================
# github_issue_view tests
# =============================================================================


@patch(_MANAGER)
def test_github_issue_view_basic(
    mock_manager_cls: MagicMock, links_lookup: MagicMock, tools: ToolMap
) -> None:
    """Returns formatted text with title, state, body."""
    mock_mgr = view_manager(mock_manager_cls, _make_issue())

    result = tools["github_issue_view"](number=42)

    assert "#42" in result
    assert "Test issue" in result
    assert "open" in result
    assert "Issue body text" in result
    mock_mgr.get_issue_for_view.assert_called_once_with(42, True)
    links_lookup.assert_called_once_with(mock_mgr, 42)
    mock_mgr.list_dependencies.assert_not_called()


@patch(_MANAGER)
def test_github_issue_view_with_comments(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Comments included when include_comments=True."""
    comments = [_make_comment(body="Great work!")]
    mock_mgr = view_manager(mock_manager_cls, _make_issue(), comments)

    result = tools["github_issue_view"](number=42, include_comments=True)

    assert "Great work!" in result
    assert "Comments" in result
    mock_mgr.get_issue_for_view.assert_called_once_with(42, True)


@patch(_MANAGER)
def test_github_issue_view_without_comments(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """No comments when include_comments=False."""
    mock_mgr = view_manager(mock_manager_cls, _make_issue())

    result = tools["github_issue_view"](number=42, include_comments=False)

    assert "Test issue" in result
    mock_mgr.get_issue_for_view.assert_called_once_with(42, False)


@patch(_MANAGER)
def test_github_issue_view_not_found(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A 404 on the issue returns the not-found error."""
    _failing_manager(mock_manager_cls, _not_found())

    result = tools["github_issue_view"](number=999)

    assert result == "Error: Issue #999 not found in owner/repo"


@patch(_MANAGER)
def test_github_issue_view_not_found_repo_unreachable(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """An inaccessible repository names the API base URL, not a missing issue."""
    _failing_manager(mock_manager_cls, RuntimeError(REPO_UNREACHABLE))

    result = tools["github_issue_view"](number=999)

    assert result == f"Error: {REPO_UNREACHABLE}"


@patch(_MANAGER)
def test_github_issue_view_transferred(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A transferred issue renders the transfer target with one Error: prefix."""
    _failing_manager(
        mock_manager_cls,
        IssueIdentityMismatchError(
            "Issue #72 was transferred to MarcusJellinghaus/mcp-workspace#220 "
            "— https://github.com/MarcusJellinghaus/mcp-workspace/issues/220"
        ),
    )

    result = tools["github_issue_view"](number=72)

    assert result == (
        "Error: Issue #72 was transferred to "
        "MarcusJellinghaus/mcp-workspace#220 "
        "— https://github.com/MarcusJellinghaus/mcp-workspace/issues/220"
    )


@patch(_MANAGER)
def test_github_issue_view_linked_branches_off(
    mock_manager_cls: MagicMock, links_lookup: MagicMock, tools: ToolMap
) -> None:
    """By default no Linked branches line is rendered, even when the query has some."""
    view_manager(mock_manager_cls, _make_issue())
    links_lookup.return_value = IssueLinks(IssuePRs(), ["42-fix"])

    result = tools["github_issue_view"](number=42)

    assert "Linked branches" not in result


@patch(_MANAGER)
def test_github_issue_view_linked_branches_on(
    mock_manager_cls: MagicMock, links_lookup: MagicMock, tools: ToolMap
) -> None:
    """The flag renders the branches from the one links query."""
    mock_mgr = view_manager(mock_manager_cls, _make_issue())
    links_lookup.return_value = IssueLinks(IssuePRs(), ["42-fix"])

    result = tools["github_issue_view"](number=42, include_linked_branches=True)

    assert "Linked branches: 42-fix" in result
    links_lookup.assert_called_once_with(mock_mgr, 42)


@patch(_MANAGER)
def test_github_issue_view_linked_branches_failure(
    mock_manager_cls: MagicMock, links_lookup: MagicMock, tools: ToolMap
) -> None:
    """A failed links query renders an unknown line instead of failing the view."""
    view_manager(mock_manager_cls, _make_issue())
    links_lookup.return_value = IssueLinks()

    result = tools["github_issue_view"](number=42, include_linked_branches=True)

    assert result.startswith("# #42")
    assert "Linked branches: unknown (lookup failed)" in result
    assert "Error:" not in result


@patch(_MANAGER)
def test_github_issue_view_not_found_skips_links(
    mock_manager_cls: MagicMock, links_lookup: MagicMock, tools: ToolMap
) -> None:
    """A missing issue returns the not-found error without a links query."""
    _failing_manager(mock_manager_cls, _not_found())

    result = tools["github_issue_view"](number=999, include_linked_branches=True)

    assert result == "Error: Issue #999 not found in owner/repo"
    links_lookup.assert_not_called()


def _untrusted_issue() -> IssueData:
    """An issue written by an outside contributor."""
    issue = _make_issue()
    issue["user"] = "mallory"
    issue["author_association"] = "NONE"
    return issue


@patch(_MANAGER)
def test_github_issue_view_fence_id_differs_per_call(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Each call fences with a fresh random id."""
    view_manager(mock_manager_cls, _untrusted_issue())

    with patch("secrets.token_hex", side_effect=["a" * 16, "b" * 16]) as token_hex:
        first = tools["github_issue_view"](number=42)
        second = tools["github_issue_view"](number=42)

    assert token_hex.call_args_list[0].args == (8,)
    assert f'</untrusted id="{"a" * 16}">' in first
    assert f'</untrusted id="{"b" * 16}">' in second


@patch(_MANAGER)
def test_github_issue_view_real_fence_ids_differ(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Unpatched, two calls produce different fence ids."""
    view_manager(mock_manager_cls, _untrusted_issue())

    first = tools["github_issue_view"](number=42)
    second = tools["github_issue_view"](number=42)

    assert "</untrusted id=" in first
    assert first != second


@patch(_MANAGER)
def test_github_issue_view_allowlist_not_read_when_all_trusted(
    mock_manager_cls: MagicMock, monkeypatch: pytest.MonkeyPatch, tools: ToolMap
) -> None:
    """Every author is OWNER, so the allowlist is never read."""
    allowlist = MagicMock(return_value=frozenset())
    monkeypatch.setattr("mcp_workspace.config.get_trusted_commenters", allowlist)
    view_manager(mock_manager_cls, _make_issue(), [_make_comment()])

    result = tools["github_issue_view"](number=42)

    allowlist.assert_not_called()
    assert "<untrusted" not in result


@patch(_MANAGER)
def test_github_issue_view_allowlist_read_once_when_untrusted(
    mock_manager_cls: MagicMock, monkeypatch: pytest.MonkeyPatch, tools: ToolMap
) -> None:
    """An untrusted role triggers one allowlist read, which is applied."""
    allowlist = MagicMock(return_value=frozenset({"carol"}))
    monkeypatch.setattr("mcp_workspace.config.get_trusted_commenters", allowlist)
    view_manager(
        mock_manager_cls,
        _make_issue(),
        [
            _make_comment(user="carol", author_association="NONE", body="allowed"),
            _make_comment(user="dave", author_association="NONE", body="fenced"),
        ],
    )

    result = tools["github_issue_view"](number=42)

    allowlist.assert_called_once_with()
    assert result.count("<untrusted ") == 1
    assert 'author="@dave"' in result
    assert "**carol** (2024-01-03T00:00:00):\nallowed" in result


@patch(_MANAGER)
def test_github_issue_view_issue_prs_rendered(
    mock_manager_cls: MagicMock, links_lookup: MagicMock, tools: ToolMap
) -> None:
    """The PR and Closed lines come from one links query on the existing manager."""
    mock_mgr = view_manager(mock_manager_cls, _make_issue())
    links_lookup.return_value = IssueLinks(
        IssuePRs(
            (IssuePR("#7", "merged", False, "main", "bob", "OWNER"),),
            True,
            "COMPLETED",
            "PR #7",
        )
    )

    result = tools["github_issue_view"](number=42)

    assert "PR: #7 merged → main" in result
    assert "Closed: completed by PR #7" in result
    links_lookup.assert_called_once_with(mock_mgr, 42)


@patch(_MANAGER)
def test_github_issue_view_issue_prs_failure(
    mock_manager_cls: MagicMock, links_lookup: MagicMock, tools: ToolMap
) -> None:
    """A failed links query renders an unknown PR line instead of failing the view."""
    view_manager(mock_manager_cls, _make_issue())
    links_lookup.return_value = IssueLinks()

    result = tools["github_issue_view"](number=42)

    assert result.startswith("# #42")
    assert "PR: unknown (lookup failed)" in result
    assert "Error:" not in result


@patch(_MANAGER)
def test_github_issue_view_issue_prs_allowlist(
    mock_manager_cls: MagicMock,
    links_lookup: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    tools: ToolMap,
) -> None:
    """PR authors join the allowlist check; another repo's PR needs the list."""
    allowlist = MagicMock(return_value=frozenset({"carol"}))
    monkeypatch.setattr("mcp_workspace.config.get_trusted_commenters", allowlist)
    view_manager(mock_manager_cls, _make_issue(), [_make_comment()])
    links_lookup.return_value = IssueLinks(
        IssuePRs(
            (
                IssuePR("#8", "open", False, "main", "dave", "NONE"),
                IssuePR("o/r#3", "merged", False, "main", "carol", None),
            )
        )
    )

    result = tools["github_issue_view"](number=42)

    allowlist.assert_called_once_with()
    assert "PR: o/r#3 merged → main" in result
    assert "PR: [untrusted @dave] #8 open → main" in result


@patch(_MANAGER)
def test_github_issue_view_timeline_pr_untrusted(
    mock_manager_cls: MagicMock,
    links_lookup: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    tools: ToolMap,
) -> None:
    """A same-repo timeline PR by an outside author is marked untrusted."""
    monkeypatch.setattr(
        "mcp_workspace.config.get_trusted_commenters",
        MagicMock(return_value=frozenset()),
    )
    view_manager(mock_manager_cls, _make_issue())
    links_lookup.return_value = IssueLinks(
        IssuePRs(
            (IssuePR("#2001", "open", False, "epic/session-restart", "eve", "NONE"),)
        )
    )

    result = tools["github_issue_view"](number=42)

    assert "PR: [untrusted @eve] #2001 open → epic/session-restart" in result


@patch(_MANAGER)
def test_github_issue_view_issue_prs_all_trusted_skips_allowlist(
    mock_manager_cls: MagicMock,
    links_lookup: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    tools: ToolMap,
) -> None:
    """An OWNER PR next to OWNER issue and comments never reads the allowlist."""
    allowlist = MagicMock(return_value=frozenset())
    monkeypatch.setattr("mcp_workspace.config.get_trusted_commenters", allowlist)
    view_manager(mock_manager_cls, _make_issue(), [_make_comment()])
    links_lookup.return_value = IssueLinks(
        IssuePRs((IssuePR("#9", "open", False, "main", "bob", "OWNER"),))
    )

    result = tools["github_issue_view"](number=42)

    allowlist.assert_not_called()
    assert "PR: #9 open → main" in result


@patch(_MANAGER)
def test_github_issue_view_error(mock_manager_cls: MagicMock, tools: ToolMap) -> None:
    """Returns 'Error: ...' on exception."""
    mock_manager_cls.side_effect = RuntimeError("connection failed")

    result = tools["github_issue_view"](number=42)

    assert result == "Error: connection failed"


# =============================================================================
# github_issue_list tests
# =============================================================================


@patch(_MANAGER)
def test_github_issue_list_basic(mock_manager_cls: MagicMock, tools: ToolMap) -> None:
    """Returns compact summary lines."""
    issues = [
        _make_issue(number=1, title="First"),
        _make_issue(number=2, title="Second"),
    ]
    mock_mgr = MagicMock()
    mock_mgr._list_issues_no_error_handling.return_value = issues
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"]()

    assert "#1" in result
    assert "First" in result
    assert "#2" in result
    assert "Second" in result


@patch(_MANAGER)
def test_github_issue_list_empty(mock_manager_cls: MagicMock, tools: ToolMap) -> None:
    """An empty result names the repository that was searched."""
    mock_mgr = MagicMock()
    mock_mgr._list_issues_no_error_handling.return_value = []
    mock_mgr.repo_identifier.full_name = "owner/repo"
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"]()

    assert result == "No issues found in owner/repo."


@patch(_MANAGER)
def test_github_issue_list_empty_repo_unreachable(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """An inaccessible repository names the API base URL, not an empty result."""
    mock_mgr = MagicMock()
    mock_mgr._list_issues_no_error_handling.side_effect = RuntimeError(REPO_UNREACHABLE)
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"]()

    assert result == f"Error: {REPO_UNREACHABLE}"


@patch(_MANAGER)
def test_github_issue_list_with_filters(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Verifies labels/assignee/since passed through to manager."""
    mock_mgr = MagicMock()
    mock_mgr._list_issues_no_error_handling.return_value = []
    mock_manager_cls.return_value = mock_mgr

    tools["github_issue_list"](
        state="closed",
        labels=["bug", "urgent"],
        assignee="alice",
        since="2024-06-01T00:00:00",
        max_results=10,
    )

    mock_mgr._list_issues_no_error_handling.assert_called_once_with(
        state="closed",
        labels=["bug", "urgent"],
        assignee="alice",
        since=datetime.fromisoformat("2024-06-01T00:00:00"),
        max_results=11,
        blocked=None,
    )


@patch(_MANAGER)
def test_github_issue_list_notice_when_more_exist(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """The surplus over-fetched item triggers the truncation notice."""
    issues = [_make_issue(number=i, title=f"Issue {i}") for i in range(4)]
    mock_mgr = MagicMock()
    mock_mgr._list_issues_no_error_handling.return_value = issues
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"](max_results=3)

    assert "showing 3 of 4+ results" in result
    issue_lines = [line for line in result.splitlines() if line.startswith("#")]
    assert len(issue_lines) == 3


@pytest.mark.parametrize("max_results", [0, -1])
@patch(_MANAGER)
def test_github_issue_list_non_positive_max_results(
    mock_manager_cls: MagicMock, max_results: int, tools: ToolMap
) -> None:
    """A zero or negative cap lists nothing and never reports a negative count."""
    mock_mgr = MagicMock()
    mock_mgr._list_issues_no_error_handling.return_value = [
        _make_issue(number=1, title="First")
    ]
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"](max_results=max_results)

    assert mock_mgr._list_issues_no_error_handling.call_args.kwargs["max_results"] == 1
    # The over-fetch found an issue, so the notice must not claim none exist.
    assert "No issues found." not in result
    assert result == (
        "... showing 0 of 1+ results "
        "— raise max_results or narrow with state/labels/assignee/since/blocked."
    )


@patch(_MANAGER)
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
    mock_mgr._list_issues_no_error_handling.return_value = [
        untrusted,
        allowlisted,
        _make_issue(7, "Ok"),
    ]
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_list"]()

    assert result.splitlines() == [
        "#412 [open] [untrusted @abc] Fix login  x",
        "#5 [open] Carol's  x",
        "#7 [open] Ok  bug",
    ]
    allowlist.assert_called_once_with()


@patch(_MANAGER)
def test_github_issue_list_all_trusted_skips_allowlist(
    mock_manager_cls: MagicMock, monkeypatch: pytest.MonkeyPatch, tools: ToolMap
) -> None:
    """Every author is OWNER, so the allowlist is never read."""
    allowlist = MagicMock(return_value=frozenset())
    monkeypatch.setattr("mcp_workspace.config.get_trusted_commenters", allowlist)
    mock_mgr = MagicMock()
    mock_mgr._list_issues_no_error_handling.return_value = [
        _make_issue(number=1, title="First")
    ]
    mock_manager_cls.return_value = mock_mgr

    assert tools["github_issue_list"]() == "#1 [open] First  bug"
    allowlist.assert_not_called()


@patch(_MANAGER)
def test_github_issue_list_error(mock_manager_cls: MagicMock, tools: ToolMap) -> None:
    """Returns 'Error: ...' on exception."""
    mock_manager_cls.side_effect = RuntimeError("API down")

    result = tools["github_issue_list"]()

    assert result == "Error: API down"
