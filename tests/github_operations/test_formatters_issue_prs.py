"""Tests for the PR and Closed lines of format_issue_view."""

import pytest

from mcp_workspace.github_operations.formatters import format_issue_view
from mcp_workspace.github_operations.issues.issue_prs import IssuePR, IssuePRs
from mcp_workspace.github_operations.issues.types import CommentData, IssueData

NO_LOGINS: frozenset[str] = frozenset()
FID = "0" * 16


def _make_issue(
    number: int = 42,
    state: str = "open",
    user: str | None = "testuser",
    author_association: str | None = "OWNER",
) -> IssueData:
    """Create a test IssueData dict."""
    return IssueData(
        number=number,
        title="Test issue",
        body="Issue body text",
        state=state,
        labels=[],
        assignees=[],
        user=user,
        created_at="2024-01-01T00:00:00Z",
        updated_at="2024-01-02T00:00:00Z",
        url=f"https://github.com/owner/repo/issues/{number}",
        locked=False,
        author_association=author_association,
    )


def _make_pr(
    ref: str = "#12",
    state: str = "open",
    is_draft: bool = False,
    base: str = "main",
    author: str = "alice",
    association: str | None = "OWNER",
) -> IssuePR:
    """Create a test IssuePR."""
    return IssuePR(
        ref=ref,
        state=state,
        is_draft=is_draft,
        base=base,
        author=author,
        association=association,
    )


def _render(
    issue_prs: IssuePRs | None,
    *,
    issue: IssueData | None = None,
    comments: list[CommentData] | None = None,
    trusted: frozenset[str] = NO_LOGINS,
    include_linked_branches: bool = False,
) -> list[str]:
    """Render an issue view with ``issue_prs`` and return its lines."""
    return format_issue_view(
        issue or _make_issue(),
        comments or [],
        trusted=trusted,
        fence_id=FID,
        linked_branches=["42-x"],
        include_linked_branches=include_linked_branches,
        issue_prs=issue_prs,
    ).splitlines()


@pytest.mark.parametrize(
    ("pr", "expected"),
    [
        (_make_pr(ref="#12"), "PR: #12 open → main"),
        (_make_pr(ref="#13", is_draft=True), "PR: #13 open (draft) → main"),
        (_make_pr(ref="#14", state="merged"), "PR: #14 merged → main"),
        (_make_pr(ref="#15", state="closed"), "PR: #15 closed → main"),
        (
            _make_pr(ref="o/r#3", state="merged", base="dev"),
            "PR: o/r#3 merged → dev",
        ),
    ],
)
def test_pr_line_forms(pr: IssuePR, expected: str) -> None:
    """Each PR renders as one ``PR:`` line with state and base."""
    assert expected in _render(IssuePRs(prs=(pr,)))


def test_draft_flag_ignored_unless_open() -> None:
    """A merged PR that was a draft is shown as merged, not draft."""
    lines = _render(IssuePRs(prs=(_make_pr(state="merged", is_draft=True),)))
    assert "PR: #12 merged → main" in lines


@pytest.mark.parametrize(
    ("state_reason", "closer", "expected"),
    [
        ("COMPLETED", "PR #14", "Closed: completed by PR #14"),
        ("COMPLETED", "commit abc1234", "Closed: completed by commit abc1234"),
        ("COMPLETED", "PR o/r#3", "Closed: completed by PR o/r#3"),
        (
            "COMPLETED",
            "commit o/r@abc1234",
            "Closed: completed by commit o/r@abc1234",
        ),
        ("COMPLETED", None, "Closed: completed"),
        ("NOT_PLANNED", None, "Closed: not planned"),
        ("DUPLICATE", None, "Closed: duplicate"),
        (None, None, "Closed"),
        ("REOPENED", None, "Closed"),
    ],
)
def test_closed_line_forms(
    state_reason: str | None, closer: str | None, expected: str
) -> None:
    """A closed issue renders exactly one ``Closed`` line."""
    lines = _render(
        IssuePRs(closed=True, state_reason=state_reason, closer=closer),
        issue=_make_issue(state="closed"),
    )
    closed_lines = [line for line in lines if line.startswith("Closed")]
    assert closed_lines == [expected]


def test_open_issue_has_no_closed_line() -> None:
    """``closed=False`` renders no ``Closed`` line, whatever the reason."""
    lines = _render(IssuePRs(closed=False, state_reason="COMPLETED", closer="PR #1"))
    assert not [line for line in lines if line.startswith("Closed")]


def test_order_after_summary_and_linked_branches() -> None:
    """PR lines keep their order, follow the header lines, Closed comes last."""
    issue_prs = IssuePRs(
        prs=(
            _make_pr(ref="#14", state="merged"),
            _make_pr(ref="#12"),
            _make_pr(ref="o/r#3", state="merged"),
        ),
        closed=True,
        state_reason="COMPLETED",
        closer="PR #14",
    )
    lines = _render(
        issue_prs,
        issue=_make_issue(state="closed", user="mallory", author_association="NONE"),
        include_linked_branches=True,
    )
    assert lines[2].startswith("State: closed")
    assert lines[3].startswith("Contains text from untrusted authors:")
    assert lines[4:9] == [
        "Linked branches: 42-x",
        "PR: #14 merged → main",
        "PR: #12 open → main",
        "PR: o/r#3 merged → main",
        "Closed: completed by PR #14",
    ]


@pytest.mark.parametrize(
    ("pr", "trusted", "expected"),
    [
        (
            _make_pr(ref="#16", author="mallory", association="NONE"),
            NO_LOGINS,
            "PR: [untrusted @mallory] #16 open → main",
        ),
        (
            _make_pr(ref="#16", author="mallory", association="NONE"),
            frozenset({"mallory"}),
            "PR: #16 open → main",
        ),
        (
            _make_pr(ref="o/r#3", author="alice", association=None),
            NO_LOGINS,
            "PR: [untrusted @alice] o/r#3 open → main",
        ),
        (
            _make_pr(ref="o/r#3", author="alice", association=None),
            frozenset({"alice"}),
            "PR: o/r#3 open → main",
        ),
        (
            _make_pr(ref="#17", author="", association="NONE"),
            NO_LOGINS,
            "PR: [untrusted @ghost] #17 open → main",
        ),
    ],
)
def test_untrusted_prefix(pr: IssuePR, trusted: frozenset[str], expected: str) -> None:
    """Untrusted PR authors are named after ``PR:``; trusted ones are not."""
    assert expected in _render(IssuePRs(prs=(pr,)), trusted=trusted)


def test_lookup_failed() -> None:
    """``None`` renders the failure line and no ``Closed`` line."""
    lines = _render(None, issue=_make_issue(state="closed"))
    assert "PR: unknown (lookup failed)" in lines
    assert not [line for line in lines if line.startswith("Closed")]


@pytest.mark.parametrize("include_linked_branches", [False, True])
def test_default_renders_nothing(include_linked_branches: bool) -> None:
    """Omitting ``issue_prs`` leaves the header lines unchanged."""
    lines = format_issue_view(
        _make_issue(state="closed"),
        [],
        trusted=NO_LOGINS,
        fence_id=FID,
        linked_branches=["42-x"],
        include_linked_branches=include_linked_branches,
    ).splitlines()
    assert lines[2].startswith("State: closed")
    if include_linked_branches:
        assert lines[3] == "Linked branches: 42-x"
    assert not [line for line in lines if line.startswith(("PR:", "Closed"))]


def test_empty_issue_prs_renders_nothing() -> None:
    """``IssuePRs()`` renders no ``PR:`` and no ``Closed`` line."""
    lines = _render(IssuePRs(), include_linked_branches=True)
    assert lines[3] == "Linked branches: 42-x"
    assert not [line for line in lines if line.startswith(("PR:", "Closed"))]
