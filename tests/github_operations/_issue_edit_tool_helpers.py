"""Shared builders for the ``github_issue_edit`` tool tests."""

from unittest.mock import MagicMock

from mcp_workspace.github_operations.issues.types import IssueData


def make_issue(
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


def make_label(name: str) -> dict[str, str]:
    """Create a LabelData-shaped dict for testing."""
    return {"name": name, "color": "d73a4a", "description": "", "url": ""}


def make_manager(
    issue: IssueData | None = None,
    available_labels: list[dict[str, str]] | None = None,
    login: str = "marcus",
) -> MagicMock:
    """Create a mocked IssueManager with the calls the tool makes."""
    mock_mgr = MagicMock()
    mock_mgr.edit_issue.return_value = issue if issue is not None else make_issue()
    mock_mgr.get_available_labels.return_value = available_labels or []
    mock_mgr.github_token = "test-token"
    mock_mgr._github_client.get_user.return_value.login = login
    return mock_mgr
