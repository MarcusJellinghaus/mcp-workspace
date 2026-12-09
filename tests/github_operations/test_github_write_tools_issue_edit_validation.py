"""Tests for the pre-write guards of the ``github_issue_edit`` tool.

Every case here is rejected or resolved before ``edit_issue`` writes anything,
so a caller mistake surfaces as a plain ``Error:``, never a partial write.
"""

from unittest.mock import MagicMock, patch

from github import GithubException

from mcp_workspace.github_operations.issues.types import IssueData
from tests.conftest import ToolMap


def _make_issue(
    number: int = 42,
    title: str = "Test issue",
    body: str = "Issue body text",
    state: str = "open",
    labels: list[str] | None = None,
    assignees: list[str] | None = None,
) -> IssueData:
    """Create an IssueData for testing."""
    return IssueData(
        number=number,
        title=title,
        body=body,
        state=state,
        labels=labels or [],
        assignees=assignees or [],
        user="alice",
        created_at="2024-01-01T00:00:00",
        updated_at="2024-01-02T00:00:00",
        url="https://github.com/test/repo/issues/42",
        locked=False,
        author_association="OWNER",
    )


def _label(name: str) -> dict[str, str]:
    """Create a LabelData-shaped dict for testing."""
    return {"name": name, "color": "d73a4a", "description": "", "url": ""}


def _make_manager(
    issue: IssueData | None = None,
    available_labels: list[dict[str, str]] | None = None,
    login: str = "marcus",
) -> MagicMock:
    """Create a mocked IssueManager with the calls the tool makes."""
    mock_mgr = MagicMock()
    mock_mgr.edit_issue.return_value = issue if issue is not None else _make_issue()
    mock_mgr.get_available_labels.return_value = available_labels or []
    mock_mgr.github_token = "test-token"
    mock_mgr._github_client.get_user.return_value.login = login
    return mock_mgr


# =============================================================================
# Label guards
# =============================================================================


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_rejects_status_label_on_add_side(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A status-* label cannot be added through this tool."""
    mock_mgr = _make_manager()
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, add_labels=["status-04:in-progress"])

    assert result.startswith("Error:")
    assert "status-04:in-progress" in result
    assert "github_issue_set_status" in result
    mock_mgr.edit_issue.assert_not_called()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_rejects_status_label_on_remove_side(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """Removing a status-* label would leave zero — also rejected."""
    mock_mgr = _make_manager()
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](
        number=42, remove_labels=["status-04:in-progress"]
    )

    assert result.startswith("Error:")
    assert "status-04:in-progress" in result
    assert "github_issue_set_status" in result
    mock_mgr.edit_issue.assert_not_called()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_rejects_differently_cased_status_label(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """The remove side has no known-label check, so the guard must ignore case."""
    mock_mgr = _make_manager()
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](
        number=42, remove_labels=["Status-04:in-progress"]
    )

    assert result.startswith("Error:")
    assert "github_issue_set_status" in result
    mock_mgr.edit_issue.assert_not_called()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_accepts_differently_cased_label(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """GitHub label names are case-insensitive, so 'Bug' is a valid add."""
    mock_mgr = _make_manager(
        issue=_make_issue(labels=["bug"]), available_labels=[_label("bug")]
    )
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, add_labels=["Bug"])

    assert result.startswith("Updated issue #42")
    assert mock_mgr.edit_issue.call_args.kwargs["add_labels"] == ["Bug"]


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_rejects_unknown_add_label(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A typo in an added label is rejected rather than creating the label."""
    mock_mgr = _make_manager(available_labels=[_label("bug")])
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, add_labels=["bugg"])

    assert result == "Error: unknown label(s): bugg"
    mock_mgr.edit_issue.assert_not_called()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_label_lookup_failure_is_not_unknown_label(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A failed label lookup reports the API error, never 'unknown label'."""
    mock_mgr = _make_manager()
    mock_mgr.get_available_labels.side_effect = GithubException(
        500, {"message": "Internal Server Error"}, None
    )
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, add_labels=["bug"])

    assert result.startswith("Error:")
    assert "500" in result
    assert "unknown label" not in result
    mock_mgr.edit_issue.assert_not_called()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_remove_only_skips_label_lookup(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """With an empty add side there is nothing to validate — no API call."""
    mock_mgr = _make_manager(issue=_make_issue(labels=[]))
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, remove_labels=["wontfix"])

    assert result.startswith("Updated issue #42")
    mock_mgr.get_available_labels.assert_not_called()


# =============================================================================
# Assignees and pre-write validation
# =============================================================================


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_resolves_me_assignee(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """'@me' is resolved to the authenticated login before the write."""
    mock_mgr = _make_manager(issue=_make_issue(assignees=["marcus"]), login="marcus")
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, add_assignees=["@me"])

    assert result.startswith("Updated issue #42")
    assert mock_mgr.edit_issue.call_args.kwargs["add_assignees"] == ["marcus"]


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_resolves_me_on_remove_side(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """'@me' is resolved before the unassign, as on the add side."""
    mock_mgr = _make_manager(login="marcus")
    mock_manager_cls.return_value = mock_mgr

    tools["github_issue_edit"](number=42, remove_assignees=["@me"])

    assert mock_mgr.edit_issue.call_args.kwargs["remove_assignees"] == ["marcus"]


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_rejects_me_added_and_own_login_removed(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """The overlap check runs after '@me' is resolved, case-insensitively."""
    mock_mgr = _make_manager(login="marcus")
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](
        number=42, add_assignees=["@me"], remove_assignees=["Marcus"]
    )

    assert result.startswith("Error:")
    mock_mgr.edit_issue.assert_not_called()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_rejects_bad_state_before_writing(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """An invalid state is caught before any API call, so it is a plain error."""
    mock_mgr = _make_manager()
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, state="bogus")

    assert result.startswith("Error:")
    assert "Warning" not in result
    mock_mgr.edit_issue.assert_not_called()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_rejects_invalid_number_before_writing(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """An invalid issue number is caught before any API call."""
    mock_mgr = _make_manager()
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=0, title="New title")

    assert result.startswith("Error:")
    assert "Warning" not in result
    mock_mgr.edit_issue.assert_not_called()


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_rejects_empty_title_before_writing(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """GitHub rejects an empty title, so catch it before anything is written.

    Reaching the API would turn a caller mistake into a partial-write warning.
    """
    mock_mgr = _make_manager()
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, title="   ")

    assert result == "Error: Issue title cannot be empty"
    mock_mgr.edit_issue.assert_not_called()
