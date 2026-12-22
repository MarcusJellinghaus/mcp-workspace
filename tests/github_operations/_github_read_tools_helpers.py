"""Shared helpers for the GitHub read-only MCP tool tests."""

from unittest.mock import MagicMock

from github import GithubException

from mcp_workspace.github_operations.issues.types import CommentData, IssueData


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
        labels=labels or ["bug"],
        assignees=assignees or ["alice"],
        user="alice",
        created_at="2024-01-01T00:00:00",
        updated_at="2024-01-02T00:00:00",
        url="https://github.com/test/repo/issues/42",
        locked=False,
        author_association="OWNER",
    )


def make_comment(
    comment_id: int = 1,
    body: str = "A comment",
    user: str = "bob",
    author_association: str | None = "OWNER",
) -> CommentData:
    """Create a CommentData for testing."""
    return CommentData(
        id=comment_id,
        body=body,
        user=user,
        created_at="2024-01-03T00:00:00",
        updated_at=None,
        url="https://github.com/test/repo/issues/42#issuecomment-1",
        author_association=author_association,
    )


QUERY_ISSUE_LINKS = (
    "mcp_workspace.github_operations.issues.graphql_reads.query_issue_links"
)


def view_manager(
    mock_manager_cls: MagicMock,
    issue: IssueData,
    comments: list[CommentData] | None = None,
) -> MagicMock:
    """Wire a mock IssueManager whose ``get_issue_for_view`` returns the issue."""
    mock_mgr = MagicMock()
    mock_mgr.get_issue_for_view.return_value = (issue, comments or [])
    mock_manager_cls.return_value = mock_mgr
    return mock_mgr


def mock_pull(
    number: int = 10,
    title: str = "Fix bug",
    body: str = "PR body text",
    state: str = "open",
    draft: bool = False,
    merged: bool = False,
    head_branch: str = "feature",
    base_branch: str = "main",
) -> MagicMock:
    """Create a mock PR object resembling PyGithub PullRequest."""
    pr = MagicMock()
    pr.number = number
    pr.title = title
    pr.body = body
    pr.state = state
    pr.draft = draft
    pr.merged = merged
    pr.head.ref = head_branch
    pr.base.ref = base_branch
    pr.user.login = "alice"
    pr.author_association = "OWNER"
    pr.get_reviews.return_value = []
    pr.get_review_comments.return_value = []
    return pr


def make_child(
    number: int,
    state: str = "open",
    title: str = "Title",
    *,
    blocked_by: int | None = None,
    repo_url: str = "https://api.github.com/repos/owner/repo",
    login: str = "owner",
    association: str = "OWNER",
) -> MagicMock:
    """Build a mock sub-issue; ``blocked_by=None`` omits the summary."""
    child = MagicMock()
    child.number = number
    child.state = state
    child.title = title
    child.user.login = login
    child.author_association = association
    child.repository_url = repo_url
    raw: dict[str, object] = {}
    if blocked_by is not None:
        raw["issue_dependencies_summary"] = {
            "blocked_by": blocked_by,
            "total_blocked_by": blocked_by,
            "total_blocking": 0,
        }
    child._rawData = raw
    return child


def make_sub_manager(
    mock_manager_cls: MagicMock, children: list[MagicMock]
) -> MagicMock:
    """Wire a mock IssueManager whose ``list_sub_issues`` returns ``children``."""
    mock_mgr = MagicMock()
    mock_mgr.list_sub_issues.return_value = children
    mock_mgr._get_repository.return_value.full_name = "owner/repo"
    mock_manager_cls.return_value = mock_mgr
    return mock_mgr


def rate_limit_error() -> GithubException:
    """Build a GithubException that reads as an exhausted core rate limit."""
    return GithubException(
        403,
        {"message": "API rate limit exceeded"},
        {"x-ratelimit-remaining": "0", "x-ratelimit-resource": "core"},
    )
