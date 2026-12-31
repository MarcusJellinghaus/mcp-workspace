"""Tests for the ``github_issue_edit`` tool in toolset/github_write.py.

``edit_issue`` has no transaction, so failure can reach the tool through two
channels — the empty-``IssueData`` sentinel and a re-raised exception. Both must
end on the warn-and-report path rather than as a bare ``Error:`` after a write
that partially landed.
"""

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, Mock, patch

import pytest
from github import GithubException

from mcp_workspace.github_operations.base_manager import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues import IssueManager
from mcp_workspace.github_operations.issues.types import (
    IssueData,
    create_empty_issue_data,
)
from tests.conftest import ToolMap
from tests.github_operations._issue_edit_tool_helpers import (
    make_issue,
    make_label,
    make_manager,
)
from tests.github_operations._issue_test_helpers import make_issue_manager
from tests.github_operations.conftest import make_retry_error


def _recording_edit_issue(
    writes: list[str],
    result: IssueData | None = None,
    error: Exception | None = None,
) -> Callable[..., IssueData]:
    """Build an ``edit_issue`` side effect that logs writes like the real one.

    The real ``edit_issue`` appends to ``attempted_writes`` before issuing each
    write call, so a mock standing in for a mid-sequence failure must do the
    same — that log is how the tool tells a failed opening fetch from a write
    that may already have landed.

    Args:
        writes: Entries the stand-in records before failing or returning.
        result: IssueData to return; defaults to the empty sentinel.
        error: Exception to raise instead of returning, if any.

    Returns:
        A callable suitable for ``mock_mgr.edit_issue.side_effect``.
    """

    def _side_effect(_number: int, **kwargs: Any) -> IssueData:
        attempted = kwargs.get("attempted_writes")
        if attempted is not None:
            attempted.extend(writes)
        if error is not None:
            raise error
        return result if result is not None else create_empty_issue_data()

    return _side_effect


def _line_starting(result: str, prefix: str) -> str:
    """Return the single result line starting with prefix."""
    matches = [line for line in result.splitlines() if line.startswith(prefix)]
    assert len(matches) == 1, f"expected one {prefix!r} line in:\n{result}"
    return matches[0]


# =============================================================================
# Success path
# =============================================================================


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_happy_path(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Reports the resulting issue, labels and assignees in three lines."""
    mock_manager_cls.return_value = make_manager(
        issue=make_issue(labels=["bug", "enhancement"], assignees=["alice"]),
        available_labels=[make_label("bug"), make_label("enhancement")],
    )

    result = tools["github_issue_edit"](number=42, title="New title")

    assert result.splitlines() == [
        "Updated issue #42 — https://github.com/test/repo/issues/42 (state: open)",
        "Labels: bug, enhancement",
        "Assignees: alice",
    ]


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_empty_collections_render_none(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """Empty label and assignee sets render as '(none)', not as blanks."""
    mock_manager_cls.return_value = make_manager(issue=make_issue())

    result = tools["github_issue_edit"](number=42, body="New body")

    assert "Labels: (none)" in result
    assert "Assignees: (none)" in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_forwards_arguments(
    mock_manager_cls: MagicMock, tools: ToolMap
) -> None:
    """Every requested argument reaches edit_issue."""
    mock_mgr = make_manager(
        issue=make_issue(state="closed", labels=["bug"], assignees=["alice"]),
        available_labels=[make_label("bug")],
    )
    mock_manager_cls.return_value = mock_mgr

    tools["github_issue_edit"](
        number=42,
        title="New title",
        body="New body",
        add_labels=["bug"],
        remove_labels=["wontfix"],
        add_assignees=["alice"],
        remove_assignees=["bob"],
        state="closed",
    )

    args, kwargs = mock_mgr.edit_issue.call_args
    assert args[0] == 42
    assert kwargs["title"] == "New title"
    assert kwargs["body"] == "New body"
    assert kwargs["add_labels"] == ["bug"]
    assert kwargs["remove_labels"] == ["wontfix"]
    assert kwargs["add_assignees"] == ["alice"]
    assert kwargs["remove_assignees"] == ["bob"]
    assert kwargs["state"] == "closed"


# =============================================================================
# Partial writes — both failure channels
# =============================================================================


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_sentinel_channel_warns_and_reports(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A swallowed API error still reports the resulting state behind a warning."""
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(["scalars"])
    mock_mgr.find_issue.return_value = make_issue(title="New title")
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, title="New title")

    assert result.startswith("Warning:")
    assert (
        "Updated issue #42 — https://github.com/test/repo/issues/42 (state: open)"
        in result
    )
    mock_mgr.find_issue.assert_called_once_with(42)


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_exception_channel_warns_and_reports(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A re-raised 403 mid-sequence is a partial write, never a bare error."""
    mock_mgr = make_manager(available_labels=[make_label("bug")])
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(
        ["scalars", "add_labels"],
        error=GithubException(
            403, {"message": "Resource not accessible by integration"}, None
        ),
    )
    # The title landed before the label add was rejected
    mock_mgr.find_issue.return_value = make_issue(title="New title", labels=[])
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](
        number=42, title="New title", add_labels=["bug"]
    )

    assert result.startswith("Warning:")
    assert not result.startswith("Error:")
    assert "403" in result.splitlines()[0]
    assert _line_starting(result, "Applied:") == "Applied: title"
    assert _line_starting(result, "Not applied:") == "Not applied: add_labels"
    assert (
        "Updated issue #42 — https://github.com/test/repo/issues/42 (state: open)"
        in result
    )


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_value_error_channel_warns_and_reports(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """An IssueIdentityMismatchError from the closing refetch is a partial write."""
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(
        ["scalars"],
        error=IssueIdentityMismatchError(
            "Issue #42 belongs to other/repo, not test/repo"
        ),
    )
    mock_mgr.find_issue.return_value = make_issue(title="New title")
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, title="New title")

    assert result.startswith("Warning:")
    assert "other/repo" in result
    assert _line_starting(result, "Applied:") == "Applied: title"
    assert (
        "Updated issue #42 — https://github.com/test/repo/issues/42 (state: open)"
        in result
    )


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_rate_limit_names_bucket_and_reset(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A rate-limited repo lookup is reported as a rate limit, not as no access."""
    reset = int(time.time()) + 600
    manager = IssueManager(repo_url="https://github.com/test/repo", github_token="t")
    client = Mock()
    client.get_repo.side_effect = GithubException(
        403,
        {"message": "API rate limit exceeded"},
        {
            "x-ratelimit-remaining": "0",
            "x-ratelimit-resource": "core",
            "x-ratelimit-reset": str(reset),
        },
    )
    manager._cached_github_client = client
    mock_manager_cls.return_value = manager

    result = tools["github_issue_edit"](number=42, title="New title")

    hhmm = f"{datetime.fromtimestamp(reset, tz=UTC):%H:%M}"
    assert "`core`" in result
    assert hhmm in result
    assert "Could not access repository" not in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_retry_error_mid_sequence_warns_and_reports(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """Exhausted retries after a write landed is a partial write, not a crash."""
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(
        ["scalars"], error=make_retry_error(403)
    )
    mock_mgr.find_issue.return_value = make_issue(title="New title")
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, title="New title")

    assert result.startswith("Warning: edit partially failed")
    assert "retries exhausted" in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_reports_only_requested_arguments(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """Arguments the caller never passed appear in neither Applied nor Not applied."""
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(["scalars"])
    mock_mgr.find_issue.return_value = make_issue(title="New title")
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, title="New title")

    assert _line_starting(result, "Applied:") == "Applied: title"
    assert _line_starting(result, "Not applied:") == "Not applied: (none)"
    assert "add_labels" not in result
    assert "remove_labels" not in result
    assert "add_assignees" not in result
    assert "remove_assignees" not in result
    assert "body" not in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_case_differing_label_counts_as_applied(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A label that landed under the repository's casing is Applied, not missing.

    _check_labels accepts "Bug" for the repository's "bug", and GitHub attaches
    "bug", so an exact-match comparison against the refetched set would report a
    change that did land as "Not applied".
    """
    mock_mgr = make_manager(available_labels=[make_label("bug"), make_label("wontfix")])
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(
        ["add_labels", "remove_labels"]
    )
    mock_mgr.find_issue.return_value = make_issue(labels=["bug"])
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](
        number=42, add_labels=["Bug"], remove_labels=["WontFix"]
    )

    assert _line_starting(result, "Applied:") == "Applied: add_labels, remove_labels"
    assert _line_starting(result, "Not applied:") == "Not applied: (none)"


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_case_differing_assignee_counts_as_applied(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """An assignee that landed under GitHub's canonical casing is Applied.

    GitHub matches logins case-insensitively and the refetch returns the
    canonical spelling, so an exact-match comparison would report an assignment
    that did land as "Not applied".
    """
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(["add_assignees"])
    mock_mgr.find_issue.return_value = make_issue(assignees=["MarcusJellinghaus"])
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, add_assignees=["marcusjellinghaus"])

    assert _line_starting(result, "Applied:") == "Applied: add_assignees"
    assert _line_starting(result, "Not applied:") == "Not applied: (none)"


@pytest.mark.parametrize(
    ("refetched_assignees", "applied_line", "not_applied_line"),
    [
        ([], "Applied: remove_assignees", "Not applied: (none)"),
        (["Alice"], "Applied: (none)", "Not applied: remove_assignees"),
    ],
)
@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_reports_assignee_removal(
    mock_manager_cls: MagicMock,
    refetched_assignees: list[str],
    applied_line: str,
    not_applied_line: str,
    tools: ToolMap,
) -> None:
    """A removal is applied only when no requested login is still assigned."""
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(["remove_assignees"])
    mock_mgr.find_issue.return_value = make_issue(assignees=refetched_assignees)
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, remove_assignees=["alice"])

    assert _line_starting(result, "Applied:") == applied_line
    assert _line_starting(result, "Not applied:") == not_applied_line


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_body_differing_only_in_line_endings_is_applied(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A body GitHub stored with normalised newlines still counts as Applied."""
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(["scalars"])
    mock_mgr.find_issue.return_value = make_issue(body="line one\nline two\n")
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, body="line one\r\nline two\r\n")

    assert _line_starting(result, "Applied:") == "Applied: body"
    assert _line_starting(result, "Not applied:") == "Not applied: (none)"


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_title_differing_only_in_whitespace_is_applied(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A title stored without its surrounding whitespace still counts as Applied.

    edit_issue strips the title before writing it, exactly as create_issue
    does, so a byte-for-byte comparison against the request would report a
    title edit that landed as "Not applied".
    """
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(["scalars"])
    mock_mgr.find_issue.return_value = make_issue(title="New title")
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, title="  New title  ")

    assert _line_starting(result, "Applied:") == "Applied: title"
    assert _line_starting(result, "Not applied:") == "Not applied: (none)"


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_failure_before_any_write_does_not_claim_an_update(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """No write was logged, so the readable issue is current state, not an update.

    The opening fetch failed, so nothing can have been applied: calling this a
    partial failure or reporting the issue as "Updated" would both be false.
    """
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue([])
    mock_mgr.find_issue.return_value = make_issue(title="Old title", labels=["bug"])
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, title="New title")

    assert result.startswith("Error: edit of issue #42 failed")
    assert "no changes were made" in result
    assert "Warning" not in result
    assert "Updated issue" not in result
    assert "Applied:" not in result
    # The resulting state is still reported, just not as an update
    assert "Issue #42 — https://github.com/test/repo/issues/42 (state: open)" in result
    assert "Labels: bug" in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_unreadable_issue_reports_not_found(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """No write was logged and the issue is unreadable: the opening fetch 404ed.

    Saying "edit failed" would imply a partial write that cannot have happened,
    because edit_issue never issued a write call.
    """
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue([])
    mock_mgr.find_issue.return_value = None
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, title="New title")

    assert result.startswith("Error: issue #42 not found or not accessible")
    assert result.endswith("no changes were made")
    assert "Warning" not in result


@pytest.mark.parametrize(
    ("status", "expected", "read_errors"),
    [
        (
            404,
            "Error: issue #42 not found or not accessible "
            "(swallowed API error) - no changes were made",
            0,
        ),
        (
            500,
            "Error: issue #42 could not be read (swallowed API error): 500 {} "
            "- no changes were made",
            1,
        ),
    ],
)
def test_github_issue_edit_missing_issue_differs_from_failed_read(
    status: int,
    expected: str,
    read_errors: int,
    tools: ToolMap,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Through a real IssueManager, only a 404 is reported as "not found"."""
    manager = make_issue_manager()
    manager._repository.get_issue.side_effect = GithubException(status, {})

    with patch(
        "mcp_workspace.toolset.github_write.issue_manager", return_value=manager
    ):
        result = tools["github_issue_edit"](number=42, title="New title")

    assert result == expected
    logged = [
        record
        for record in caplog.records
        if record.levelno == logging.ERROR
        and record.getMessage().startswith("find_issue FAILED")
    ]
    assert len(logged) == read_errors


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_swallowed_mid_sequence_failure_is_indeterminate(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A logged write plus an unreadable refetch must not claim nothing changed.

    The scalar edit went out before the swallowed failure, so the tool cannot
    know whether it landed — it names the writes it issued instead of asserting
    an outcome it has no evidence for.
    """
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(["scalars", "add_labels"])
    mock_mgr.get_available_labels.return_value = [make_label("bug")]
    # The refetch is swallowed too, so the resulting state cannot be read
    mock_mgr.find_issue.return_value = None
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](
        number=42, title="New title", add_labels=["bug"]
    )

    assert result.startswith("Error:")
    assert "no changes were made" not in result
    assert "may or may not have been applied: scalars, add_labels" in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_raised_failure_keeps_partial_write_wording(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A re-raised error can arrive after a write landed, so stay non-committal."""
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(
        ["scalars"],
        error=GithubException(
            403, {"message": "Resource not accessible by integration"}, None
        ),
    )
    mock_mgr.find_issue.return_value = None
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, title="New title")

    assert result.startswith("Error:")
    assert "could not be re-read" in result
    assert "no changes were made" not in result
    assert "may or may not have been applied: scalars" in result


@patch("mcp_workspace.github_operations.issues.IssueManager")
def test_github_issue_edit_failed_refetch_names_both_failures(
    mock_manager_cls: MagicMock,
    tools: ToolMap,
) -> None:
    """A raising refetch is reported alongside the original failure reason."""
    mock_mgr = make_manager()
    mock_mgr.edit_issue.side_effect = _recording_edit_issue(
        ["scalars"],
        error=GithubException(
            403, {"message": "Resource not accessible by integration"}, None
        ),
    )
    mock_mgr.find_issue.side_effect = GithubException(
        500, {"message": "Internal Server Error"}, None
    )
    mock_manager_cls.return_value = mock_mgr

    result = tools["github_issue_edit"](number=42, title="New title")

    assert result.startswith("Error:")
    assert "Warning" not in result
    assert "403" in result
    assert "500" in result
    assert "may or may not have been applied: scalars" in result
