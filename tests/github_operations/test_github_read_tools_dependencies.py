"""Tests for the dependency output of the issue view, list and sub-issue tools."""

from collections.abc import Generator
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from github import GithubException

from mcp_workspace.github_operations.issues.issue_prs import IssuePRs
from mcp_workspace.github_operations.issues.types import DependencyRef, IssueData
from tests.conftest import ToolMap

from ._github_read_tools_helpers import make_issue
from .search_helpers import FakeSearchResults, make_search_items

_MANAGER = "mcp_workspace.github_operations.issues.IssueManager"
_ADVANCED = "mcp_workspace.github_operations.search.search_issues_advanced"
_ISSUE_PRS_LOOKUP = "mcp_workspace.github_operations.issues.issue_prs.query_issue_prs"


@pytest.fixture(autouse=True)
def issue_prs_lookup() -> Generator[MagicMock, None, None]:
    """Stub the issue-PR lookup, so request assertions see dependency calls only."""
    with patch(_ISSUE_PRS_LOOKUP, return_value=IssuePRs()) as lookup:
        yield lookup


def _issue(
    blocked_by_total: int | None = None,
    blocking_total: int | None = None,
    blocked_by_open: int | None = None,
) -> IssueData:
    issue = make_issue()
    issue["blocked_by_open"] = blocked_by_open
    issue["blocked_by_total"] = blocked_by_total
    issue["blocking_total"] = blocking_total
    return issue


def _manager(mock_manager_cls: MagicMock, issue: IssueData) -> MagicMock:
    mock_mgr = MagicMock()
    mock_mgr.get_issue.return_value = issue
    mock_mgr.get_comments.return_value = []
    mock_mgr._get_repository.return_value.full_name = "owner/repo"
    mock_manager_cls.return_value = mock_mgr
    return mock_mgr


def _rate_limit() -> GithubException:
    return GithubException(
        403,
        {"message": "API rate limit exceeded"},
        {"x-ratelimit-remaining": "0", "x-ratelimit-resource": "core"},
    )


@pytest.mark.parametrize("total", [0, None])
@patch(_MANAGER)
def test_view_without_links_makes_no_request(
    mock_manager_cls: MagicMock, tools: ToolMap, total: int | None
) -> None:
    """Totals of 0 or None render no lines and cost no lookup."""
    mock_mgr = _manager(mock_manager_cls, _issue(total, total, total))

    result = tools["github_issue_view"](number=42)

    assert "Blocked by:" not in result
    assert "Blocking:" not in result
    mock_mgr.list_dependencies.assert_not_called()
    mock_mgr._get_repository.assert_not_called()


@patch(_MANAGER)
def test_view_with_keys_missing_makes_no_request(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """An IssueData without the dependency keys renders no lines."""
    mock_mgr = _manager(mock_manager_cls, make_issue())

    result = tools["github_issue_view"](number=42)

    assert "Blocked by:" not in result
    assert "Blocking:" not in result
    mock_mgr.list_dependencies.assert_not_called()
    mock_mgr._get_repository.assert_not_called()


@patch(_MANAGER)
def test_view_renders_refs_with_states(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Open, closed and cross-repo blockers render with their states."""
    mock_mgr = _manager(mock_manager_cls, _issue(3, 0, 1))
    mock_mgr.list_dependencies.return_value = [
        DependencyRef("owner/repo", 12, "open"),
        DependencyRef("Owner/Repo", 13, "closed"),
        DependencyRef("other/proj", 7, "closed"),
    ]

    result = tools["github_issue_view"](number=42)

    assert "Blocked by: #12 (open), #13 (closed), other/proj#7 (closed)" in result
    assert "Blocking:" not in result
    mock_mgr.list_dependencies.assert_called_once_with("owner/repo", 42, "blocked_by")


@patch(_MANAGER)
def test_view_partial_and_empty_lists(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Fewer readable links than the total → suffix; none readable → count."""
    mock_mgr = _manager(mock_manager_cls, _issue(2, 2, 1))
    mock_mgr.list_dependencies.side_effect = [
        [DependencyRef("owner/repo", 12, "open")],
        [],
    ]

    result = tools["github_issue_view"](number=42)

    assert "Blocked by: #12 (open) (+1 not readable)" in result
    assert "Blocking: none readable (2 total)" in result


@patch(_MANAGER)
def test_view_lookup_failure_renders_unknown(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A non-rate-limit failure renders unknown; the view still renders."""
    mock_mgr = _manager(mock_manager_cls, _issue(1, 1, 1))
    mock_mgr.list_dependencies.side_effect = [
        GithubException(404, {"message": "Not Found"}, None),
        [DependencyRef("owner/repo", 50, "open")],
    ]

    result = tools["github_issue_view"](number=42)

    assert "Test issue" in result
    assert "Blocked by: unknown (lookup failed)" in result
    assert "Blocking: #50 (open)" in result
    assert mock_mgr.list_dependencies.call_count == 2


@patch(_MANAGER)
def test_view_rate_limit_skips_further_lookups(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """The first rate limit marks that lookup failed and skips the next one."""
    mock_mgr = _manager(mock_manager_cls, _issue(2, 3, 1))
    mock_mgr.list_dependencies.side_effect = _rate_limit()

    result = tools["github_issue_view"](number=42)

    assert "Test issue" in result
    assert "Blocked by: unknown (lookup failed)" in result
    assert "Blocking: 3 total" in result
    mock_mgr.list_dependencies.assert_called_once_with("owner/repo", 42, "blocked_by")


@patch(_MANAGER)
def test_view_only_blocking_runs_one_lookup(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Only a positive blocking total triggers only the blocking lookup."""
    mock_mgr = _manager(mock_manager_cls, _issue(0, 1, 0))
    mock_mgr.list_dependencies.return_value = [DependencyRef("owner/repo", 9, "open")]

    result = tools["github_issue_view"](number=42)

    assert "Blocked by:" not in result
    assert "Blocking: #9 (open)" in result
    mock_mgr.list_dependencies.assert_called_once_with("owner/repo", 42, "blocking")


@patch(_MANAGER)
def test_view_repo_unresolved_falls_back_to_identifier(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """An unresolvable repository falls back to the configured identifier."""
    mock_mgr = _manager(mock_manager_cls, _issue(1, 0, 1))
    mock_mgr._get_repository.return_value = None
    mock_mgr.repo_identifier.full_name = "conf/repo"
    mock_mgr.list_dependencies.return_value = [DependencyRef("conf/repo", 4, "open")]

    result = tools["github_issue_view"](number=42)

    assert "Blocked by: #4 (open)" in result
    mock_mgr.list_dependencies.assert_called_once_with("conf/repo", 42, "blocked_by")


def _list_manager(mock_manager_cls: MagicMock, issues: list[IssueData]) -> MagicMock:
    mock_mgr = MagicMock()
    mock_mgr.list_issues.return_value = issues
    mock_mgr._get_repository.return_value.full_name = "o/r"
    mock_manager_cls.return_value = mock_mgr
    return mock_mgr


@pytest.mark.parametrize("blocked", [True, False])
@patch(_MANAGER)
def test_list_forwards_blocked(
    mock_manager_cls: MagicMock, tools: ToolMap, blocked: bool
) -> None:
    """The blocked filter reaches list_issues unchanged."""
    mock_mgr = _list_manager(mock_manager_cls, [_issue()])

    tools["github_issue_list"](blocked=blocked)

    assert mock_mgr.list_issues.call_args.kwargs["blocked"] is blocked


@patch(_MANAGER)
def test_list_default_forwards_blocked_none(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Without the parameter, list_issues receives blocked=None."""
    mock_mgr = _list_manager(mock_manager_cls, [_issue()])

    tools["github_issue_list"]()

    assert "blocked" in mock_mgr.list_issues.call_args.kwargs
    assert mock_mgr.list_issues.call_args.kwargs["blocked"] is None


@patch(_MANAGER)
def test_list_marker_precedes_untrusted_prefix(
    mock_manager_cls: MagicMock, monkeypatch: pytest.MonkeyPatch, tools: ToolMap
) -> None:
    """An issue with open blockers shows the marker before the untrusted prefix."""
    monkeypatch.setattr(
        "mcp_workspace.config.get_trusted_commenters",
        MagicMock(return_value=frozenset()),
    )
    issue = _issue(blocked_by_total=3, blocking_total=0, blocked_by_open=2)
    issue["number"] = 12
    issue["title"] = "Title"
    issue["user"] = "x"
    issue["author_association"] = "NONE"
    _list_manager(mock_manager_cls, [issue])

    result = tools["github_issue_list"]()

    assert result == "#12 [open] [blocked by 2 open] [untrusted @x] Title  bug"


@pytest.mark.parametrize(
    ("open_count", "total"),
    [(0, 2), (None, None)],
    ids=["closed-blocker-only", "no-summary"],
)
@patch(_MANAGER)
def test_list_no_marker_without_open_blockers(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
    open_count: int | None,
    total: int | None,
) -> None:
    """Closed blockers only, or a PR / null summary, render no marker."""
    issue = _issue(blocked_by_total=total, blocking_total=total)
    issue["blocked_by_open"] = open_count
    _list_manager(mock_manager_cls, [issue])

    result = tools["github_issue_list"]()

    assert result == "#42 [open] Test issue  bug"


@pytest.mark.parametrize(
    ("blocked", "expected"),
    [
        (True, "No blocked issues found in o/r."),
        (False, "No unblocked issues found in o/r."),
        (None, "No issues found in o/r."),
    ],
)
@patch(_MANAGER)
def test_list_empty_result_names_filter(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
    blocked: bool | None,
    expected: str,
) -> None:
    """The empty-result text names the blocked filter when it is set."""
    _list_manager(mock_manager_cls, [])

    result = tools["github_issue_list"](blocked=blocked)

    assert result == expected


def _child(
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


def _sub_manager(mock_manager_cls: MagicMock, children: list[MagicMock]) -> MagicMock:
    mock_mgr = MagicMock()
    mock_mgr.list_sub_issues.return_value = children
    mock_mgr._get_repository.return_value.full_name = "owner/repo"
    mock_manager_cls.return_value = mock_mgr
    return mock_mgr


@pytest.mark.parametrize("blocked_by", [None, 0])
@patch(_MANAGER)
def test_subissue_unblocked_child_has_no_marker(
    mock_manager_cls: MagicMock, tools: ToolMap, blocked_by: int | None
) -> None:
    """No summary, or no open blockers → no marker and no lookup."""
    mock_mgr = _sub_manager(mock_manager_cls, [_child(12, blocked_by=blocked_by)])

    result = tools["github_subissue_list"](parent_number=3)

    assert result == "#12  open  Title"
    mock_mgr.list_dependencies.assert_not_called()
    mock_mgr._get_repository.assert_not_called()


@patch(_MANAGER)
def test_subissue_open_blocker_renders_ref(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """An open child with an open blocker shows the blocker's ref."""
    mock_mgr = _sub_manager(mock_manager_cls, [_child(12, blocked_by=1)])
    mock_mgr.list_dependencies.return_value = [DependencyRef("owner/repo", 3, "open")]

    result = tools["github_subissue_list"](parent_number=3)

    assert result == "#12  open  [blocked by #3]  Title"
    mock_mgr.list_dependencies.assert_called_once_with("owner/repo", 12, "blocked_by")


@patch(_MANAGER)
def test_subissue_closed_blocker_is_filtered(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A closed blocker (summary lagging) is dropped; the count is the fallback."""
    mock_mgr = _sub_manager(mock_manager_cls, [_child(12, blocked_by=1)])
    mock_mgr.list_dependencies.return_value = [DependencyRef("owner/repo", 3, "closed")]

    result = tools["github_subissue_list"](parent_number=3)

    assert result == "#12  open  [blocked by 1 open]  Title"


@patch(_MANAGER)
def test_subissue_cross_repo_child_uses_its_repo(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A cross-repo child's blockers are read from its own repo."""
    child = _child(12, blocked_by=1, repo_url="https://api.github.com/repos/other/proj")
    mock_mgr = _sub_manager(mock_manager_cls, [child])
    mock_mgr.list_dependencies.return_value = [DependencyRef("other/proj", 5, "open")]

    result = tools["github_subissue_list"](parent_number=3)

    assert result == "#12  open  [blocked by other/proj#5]  Title"
    mock_mgr.list_dependencies.assert_called_once_with("other/proj", 12, "blocked_by")


@patch(_MANAGER)
def test_subissue_several_blockers_partly_readable(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Several blockers join with commas; unreadable ones are counted."""
    mock_mgr = _sub_manager(mock_manager_cls, [_child(12, blocked_by=3)])
    mock_mgr.list_dependencies.return_value = [
        DependencyRef("owner/repo", 3, "open"),
        DependencyRef("other/proj", 5, "open"),
    ]

    result = tools["github_subissue_list"](parent_number=3)

    assert result == (
        "#12  open  [blocked by #3, other/proj#5 (+1 not readable)]  Title"
    )


@patch(_MANAGER)
def test_subissue_closed_child_has_no_marker(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A closed child gets no marker even with open blockers."""
    mock_mgr = _sub_manager(mock_manager_cls, [_child(12, "closed", blocked_by=2)])

    result = tools["github_subissue_list"](parent_number=3)

    assert result == "#12  closed  Title"
    mock_mgr.list_dependencies.assert_not_called()


@patch(_MANAGER)
def test_subissue_lookup_error_falls_back_to_count(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A failed lookup renders the count; later children still look up."""
    mock_mgr = _sub_manager(
        mock_manager_cls,
        [_child(12, blocked_by=2), _child(13, title="Other", blocked_by=1)],
    )
    mock_mgr.list_dependencies.side_effect = [
        GithubException(404, {"message": "Not Found"}, None),
        [DependencyRef("owner/repo", 4, "open")],
    ]

    result = tools["github_subissue_list"](parent_number=3)

    assert result.splitlines() == [
        "#12  open  [blocked by 2 open]  Title",
        "#13  open  [blocked by #4]  Other",
    ]


@patch(_MANAGER)
def test_subissue_rate_limit_stops_lookups(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """After the first rate limit, later blocked children render counts only."""
    mock_mgr = _sub_manager(
        mock_manager_cls,
        [_child(12, blocked_by=2), _child(13, title="Other", blocked_by=1)],
    )
    mock_mgr.list_dependencies.side_effect = _rate_limit()

    result = tools["github_subissue_list"](parent_number=3)

    assert result.splitlines() == [
        "#12  open  [blocked by 2 open]  Title",
        "#13  open  [blocked by 1 open]  Other",
    ]
    mock_mgr.list_dependencies.assert_called_once()


@patch(_MANAGER)
def test_subissue_repository_url_error_affects_only_its_row(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """A non-rate-limit failure reading repository_url keeps later lookups."""
    broken = _child(12, blocked_by=2)
    type(broken).repository_url = PropertyMock(
        side_effect=GithubException(500, {"message": "Server Error"}, None)
    )
    mock_mgr = _sub_manager(
        mock_manager_cls, [broken, _child(13, title="Other", blocked_by=1)]
    )
    mock_mgr.list_dependencies.return_value = [DependencyRef("owner/repo", 4, "open")]

    result = tools["github_subissue_list"](parent_number=3)

    assert result.splitlines() == [
        "#12  open  [blocked by 2 open]  Title",
        "#13  open  [blocked by #4]  Other",
    ]
    mock_mgr.list_dependencies.assert_called_once_with("owner/repo", 13, "blocked_by")


@patch(_MANAGER)
def test_subissue_marker_precedes_untrusted_prefix(
    mock_manager_cls: MagicMock, monkeypatch: pytest.MonkeyPatch, tools: ToolMap
) -> None:
    """The marker sits before the untrusted prefix."""
    monkeypatch.setattr(
        "mcp_workspace.config.get_trusted_commenters",
        MagicMock(return_value=frozenset()),
    )
    child = _child(12, blocked_by=1, login="x", association="NONE")
    mock_mgr = _sub_manager(mock_manager_cls, [child])
    mock_mgr.list_dependencies.return_value = [DependencyRef("owner/repo", 3, "open")]

    result = tools["github_subissue_list"](parent_number=3)

    assert result == "#12  open  [blocked by #3]  [untrusted @x] Title"


def _search_manager(mock_manager_cls: MagicMock) -> MagicMock:
    mock_mgr = MagicMock()
    mock_mgr._get_repository.return_value.full_name = "o/r"
    mock_mgr._github_client.search_issues.return_value = FakeSearchResults(
        make_search_items(2)
    )
    mock_manager_cls.return_value = mock_mgr
    return mock_mgr


@patch(_ADVANCED)
@patch(_MANAGER)
def test_search_dependency_query_uses_advanced_transport(
    mock_manager_cls: MagicMock, mock_advanced: MagicMock, tools: ToolMap
) -> None:
    """A dependency qualifier goes to the advanced transport, wrapped."""
    mock_mgr = _search_manager(mock_manager_cls)
    mock_advanced.return_value = FakeSearchResults(make_search_items(1))

    result = tools["github_search"](
        query="is:blocked OR is:blocking", sort="updated", order="desc"
    )

    assert "#1" in result
    mock_advanced.assert_called_once_with(
        mock_mgr._github_client,
        "repo:o/r is:issue (is:blocked OR is:blocking)",
        "updated",
        "desc",
    )
    mock_mgr._github_client.search_issues.assert_not_called()


@patch(_ADVANCED)
@patch(_MANAGER)
def test_search_plain_query_keeps_plain_transport(
    mock_manager_cls: MagicMock, mock_advanced: MagicMock, tools: ToolMap
) -> None:
    """A query without dependency qualifiers uses search_issues unchanged."""
    mock_mgr = _search_manager(mock_manager_cls)

    result = tools["github_search"](query="bug", sort="created")

    assert "#2" in result
    mock_mgr._github_client.search_issues.assert_called_once_with(
        query="repo:o/r is:issue bug", sort="created"
    )
    mock_advanced.assert_not_called()


@patch(_ADVANCED)
@patch(_MANAGER)
def test_search_dependency_query_invalid_sort_makes_no_request(
    mock_manager_cls: MagicMock, mock_advanced: MagicMock, tools: ToolMap
) -> None:
    """An invalid sort on the advanced path is an error before any request."""
    mock_mgr = _search_manager(mock_manager_cls)

    result = tools["github_search"](query="is:blocked", sort="bogus")

    assert result.startswith("Error:")
    assert "Invalid sort: bogus" in result
    mock_advanced.assert_not_called()
    mock_mgr._github_client.search_issues.assert_not_called()
    mock_mgr._get_repository.assert_not_called()
