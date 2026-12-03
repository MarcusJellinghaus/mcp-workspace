"""Tests for the dependency formatter helpers and their view/list wiring."""

import pytest

from mcp_workspace.github_operations.formatters import (
    format_blocked_marker,
    format_dependency_ref,
    format_dependency_text,
    format_issue_list,
    format_issue_view,
    render_refs,
)
from mcp_workspace.github_operations.issues.types import DependencyRef, IssueData

NO_LOGINS: frozenset[str] = frozenset()
FID = "0" * 16
BASE = "owner/repo"


def _make_issue(
    number: int = 12,
    title: str = "Title",
    user: str | None = "x",
    author_association: str | None = "OWNER",
    blocked_by_open: int | None = None,
) -> IssueData:
    """Create a test IssueData dict; blocked_by_open is set only when given."""
    issue = IssueData(
        number=number,
        title=title,
        body="Body",
        state="open",
        labels=[],
        assignees=[],
        user=user,
        created_at=None,
        updated_at=None,
        url=f"https://github.com/owner/repo/issues/{number}",
        locked=False,
        author_association=author_association,
    )
    if blocked_by_open is not None:
        issue["blocked_by_open"] = blocked_by_open
    return issue


class TestFormatDependencyRef:
    """format_dependency_ref renders refs relative to the base repo."""

    def test_same_repo_different_case(self) -> None:
        """A ref in the base repo, compared case-insensitively, is #N."""
        ref = DependencyRef("Owner/Repo", 12, "open")
        assert format_dependency_ref(ref, BASE) == "#12"

    def test_other_repo(self) -> None:
        """A ref in another repo carries its full name."""
        ref = DependencyRef("owner/other", 7, "closed")
        assert format_dependency_ref(ref, BASE) == "owner/other#7"


class TestRenderRefs:
    """render_refs joins refs and reports unreadable ones."""

    def test_no_refs_returns_none(self) -> None:
        """An empty ref list renders nothing."""
        assert render_refs([], BASE, 2, with_state=True) is None

    def test_without_state(self) -> None:
        """with_state=False omits the state suffix."""
        refs = [DependencyRef(BASE, 3, "open"), DependencyRef("a/b", 5, "open")]
        assert render_refs(refs, BASE, 2, with_state=False) == "#3, a/b#5"

    def test_expected_none_no_suffix(self) -> None:
        """An unknown expected count adds no suffix."""
        refs = [DependencyRef(BASE, 3, "open")]
        assert render_refs(refs, BASE, None, with_state=True) == "#3 (open)"


class TestFormatDependencyText:
    """format_dependency_text renders the view line's value."""

    def test_two_refs_with_states(self) -> None:
        """Each ref carries its state."""
        refs = [
            DependencyRef(BASE, 12, "open"),
            DependencyRef("MarcusJellinghaus/mcp_coder", 7, "closed"),
        ]
        assert (
            format_dependency_text(refs, 2, BASE)
            == "#12 (open), MarcusJellinghaus/mcp_coder#7 (closed)"
        )

    def test_none_readable(self) -> None:
        """No readable refs falls back to the total."""
        assert format_dependency_text([], 2, BASE) == "none readable (2 total)"

    def test_partial_not_readable(self) -> None:
        """Fewer refs than the total reports the missing count."""
        refs = [DependencyRef(BASE, 12, "open")]
        assert format_dependency_text(refs, 2, BASE) == "#12 (open) (+1 not readable)"

    @pytest.mark.parametrize("total", [1, 0])
    def test_no_suffix_when_k_not_positive(self, total: int) -> None:
        """As many or more refs than the total adds no suffix."""
        refs = [DependencyRef(BASE, 12, "open")]
        assert format_dependency_text(refs, total, BASE) == "#12 (open)"

    def test_lookup_failed(self) -> None:
        """refs=None means the lookup failed."""
        assert format_dependency_text(None, 2, BASE) == "unknown (lookup failed)"

    def test_skipped(self) -> None:
        """A skipped lookup renders only the total."""
        assert format_dependency_text(None, 3, BASE, skipped=True) == "3 total"


class TestFormatBlockedMarker:
    """format_blocked_marker renders the sub-issue row marker."""

    def test_open_refs_only(self) -> None:
        """Closed blockers are filtered out."""
        refs = [
            DependencyRef(BASE, 3, "open"),
            DependencyRef(BASE, 4, "closed"),
            DependencyRef("owner/other", 5, "open"),
        ]
        assert format_blocked_marker(2, refs, BASE) == "[blocked by #3, owner/other#5]"

    def test_fallback_refs_none(self) -> None:
        """A failed lookup falls back to the count."""
        assert format_blocked_marker(2, None, BASE) == "[blocked by 2 open]"

    def test_fallback_none_open(self) -> None:
        """No open refs falls back to the count."""
        refs = [DependencyRef(BASE, 4, "closed")]
        assert format_blocked_marker(2, refs, BASE) == "[blocked by 2 open]"

    def test_partial(self) -> None:
        """Fewer open refs than the open count reports the missing count."""
        refs = [DependencyRef(BASE, 3, "open")]
        assert (
            format_blocked_marker(2, refs, BASE) == "[blocked by #3 (+1 not readable)]"
        )


class TestFormatIssueViewDependencies:
    """format_issue_view renders Blocked by / Blocking lines."""

    def test_lines_after_linked_branches_in_order(self) -> None:
        """Both lines follow Linked branches, Blocked by first."""
        result = format_issue_view(
            _make_issue(),
            [],
            trusted=NO_LOGINS,
            fence_id=FID,
            linked_branches=["12-fix"],
            include_linked_branches=True,
            blocked_by="#3 (open)",
            blocking="2 total",
        )
        lines = result.splitlines()
        idx = lines.index("Linked branches: 12-fix")
        assert lines[idx + 1] == "Blocked by: #3 (open)"
        assert lines[idx + 2] == "Blocking: 2 total"

    def test_absent_when_none(self) -> None:
        """None omits both lines."""
        result = format_issue_view(_make_issue(), [], trusted=NO_LOGINS, fence_id=FID)
        assert "Blocked by:" not in result
        assert "Blocking:" not in result

    def test_only_blocking(self) -> None:
        """Each line is independent."""
        result = format_issue_view(
            _make_issue(), [], trusted=NO_LOGINS, fence_id=FID, blocking="1 total"
        )
        assert "Blocked by:" not in result
        assert "Blocking: 1 total" in result.splitlines()

    def test_untrusted_summary_stays_line_4(self) -> None:
        """The untrusted-summary line keeps its position."""
        issue = _make_issue(user="mallory", author_association="NONE")
        result = format_issue_view(
            issue,
            [],
            trusted=NO_LOGINS,
            fence_id=FID,
            include_linked_branches=True,
            linked_branches=[],
            blocked_by="#3 (open)",
            blocking="#4 (open)",
        )
        lines = result.splitlines()
        assert lines[3].startswith("Contains text from untrusted authors:")
        assert lines[4] == "Linked branches: none"
        assert lines[5] == "Blocked by: #3 (open)"
        assert lines[6] == "Blocking: #4 (open)"


class TestFormatIssueListDependencies:
    """format_issue_list renders the blocked marker and blocked texts."""

    def test_marker_before_untrusted_prefix(self) -> None:
        """The marker sits between the state and the untrusted prefix."""
        issue = _make_issue(author_association="NONE", blocked_by_open=2)
        result = format_issue_list([issue], trusted=NO_LOGINS)
        assert result == "#12 [open] [blocked by 2 open] [untrusted @x] Title"

    @pytest.mark.parametrize("count", [0, None])
    def test_no_marker_for_zero_or_none(self, count: int | None) -> None:
        """A zero or None count renders no marker."""
        issue = _make_issue()
        issue["blocked_by_open"] = count
        assert format_issue_list([issue], trusted=NO_LOGINS) == "#12 [open] Title"

    def test_no_marker_for_missing_key(self) -> None:
        """Stale cache entries without the key render no marker."""
        issue = _make_issue()
        assert "blocked_by_open" not in issue
        assert format_issue_list([issue], trusted=NO_LOGINS) == "#12 [open] Title"

    def test_title_with_marker_text_stays_in_title(self) -> None:
        """A forged marker in the title stays after the prefix, slot empty."""
        issue = _make_issue(title="[blocked by 2 open] Fake", author_association="NONE")
        result = format_issue_list([issue], trusted=NO_LOGINS)
        assert result == "#12 [open] [untrusted @x] [blocked by 2 open] Fake"

    def test_empty_blocked_true(self) -> None:
        """blocked=True names blocked issues in the empty text."""
        assert (
            format_issue_list([], repo_full_name=BASE, trusted=NO_LOGINS, blocked=True)
            == "No blocked issues found in owner/repo."
        )

    def test_empty_blocked_false(self) -> None:
        """blocked=False names unblocked issues in the empty text."""
        assert (
            format_issue_list([], trusted=NO_LOGINS, blocked=False)
            == "No unblocked issues found."
        )

    def test_empty_blocked_none_unchanged(self) -> None:
        """blocked=None keeps the generic empty text."""
        assert format_issue_list([], trusted=NO_LOGINS) == "No issues found."

    def test_hint_names_blocked(self) -> None:
        """The truncation hint lists blocked among the narrowing params."""
        issues = [_make_issue(number=i) for i in range(3)]
        result = format_issue_list(issues, max_results=2, trusted=NO_LOGINS)
        assert result.endswith(
            "— raise max_results or narrow with state/labels/assignee/since/blocked."
        )
