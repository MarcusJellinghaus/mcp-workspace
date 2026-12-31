"""Tests for the collection helpers shared by the local and remote collectors."""

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, Mock, patch

import pytest
from github.GithubException import GithubException

from mcp_workspace.checks import branch_status
from mcp_workspace.checks.branch_status_rendering import CIStatus
from mcp_workspace.github_operations import IssueIdentityMismatchError
from mcp_workspace.github_operations.issues import CommentData, IssueData
from tests.github_operations._issue_test_helpers import make_issue_manager

_PREFIX = "mcp_workspace.checks.branch_status"
_TRUSTED: frozenset[str] = frozenset()


def _comment(body: str, created_at: str | None = "2026-01-01T10:00:00Z") -> CommentData:
    return CommentData(
        id=1,
        body=body,
        user="owner",
        created_at=created_at,
        updated_at=created_at,
        url="https://github.com/o/r/issues/7#issuecomment-1",
        author_association="OWNER",
    )


def _issue(**overrides: Any) -> IssueData:
    data: dict[str, Any] = {
        "number": 7,
        "title": "t",
        "body": "",
        "state": "open",
        "labels": [],
        "assignees": [],
        "user": "owner",
        "created_at": None,
        "updated_at": None,
        "url": "https://github.com/o/r/issues/7",
        "locked": False,
        "author_association": "OWNER",
    }
    data.update(overrides)
    return cast(IssueData, data)


class TestCollectIssueContext:
    """_collect_issue_context fetches the issue and its last trusted ❌ comment."""

    def test_returns_issue_and_latest_trusted_marked_comment(self) -> None:
        issue = _issue()
        marked = _comment("## ❌ Failed")
        untrusted = CommentData(
            id=2,
            body="❌ injected",
            user="stranger",
            created_at="2026-01-02T10:00:00Z",
            updated_at=None,
            url="u",
            author_association="NONE",
        )
        manager = MagicMock()
        manager.find_issue.return_value = issue
        manager.get_comments.return_value = [marked, untrusted]

        result = branch_status._collect_issue_context(manager, 7, _TRUSTED)

        assert result == (issue, marked)
        manager.find_issue.assert_called_once_with(7)
        manager.get_comments.assert_called_once_with(7)

    def test_find_issue_exception_keeps_comment(self) -> None:
        marked = _comment("❌ broke")
        manager = MagicMock()
        manager.find_issue.side_effect = RuntimeError("boom")
        manager.get_comments.return_value = [marked]

        assert branch_status._collect_issue_context(manager, 7, _TRUSTED) == (
            None,
            marked,
        )

    def test_identity_mismatch_logs_warning(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        manager = MagicMock()
        manager.find_issue.side_effect = IssueIdentityMismatchError("moved issue")
        manager.get_comments.return_value = []

        with caplog.at_level(logging.WARNING, logger=_PREFIX):
            result = branch_status._collect_issue_context(manager, 7, _TRUSTED)

        assert result == (None, None)
        assert any(
            r.levelno == logging.WARNING and "moved issue" in r.getMessage()
            for r in caplog.records
        )

    def test_missing_issue_is_dropped(self) -> None:
        manager = MagicMock()
        manager.find_issue.return_value = None
        manager.get_comments.return_value = []

        assert branch_status._collect_issue_context(manager, 7, _TRUSTED) == (
            None,
            None,
        )

    @pytest.mark.parametrize("status", [404, 500])
    def test_real_manager_unreadable_issue(self, status: int) -> None:
        manager = make_issue_manager()
        cast(Mock, manager._repository).get_issue.side_effect = GithubException(
            status, {"message": "x"}, {}
        )

        assert branch_status._collect_issue_context(manager, 7, _TRUSTED) == (
            None,
            None,
        )


class TestMalformedBase:
    """_malformed_base renders the MALFORMED base label for a broken section."""

    def test_none_without_issue(self) -> None:
        assert branch_status._malformed_base(None) is None

    def test_none_without_error(self) -> None:
        assert branch_status._malformed_base(_issue(base_branch_error=None)) is None

    def test_malformed_body(self) -> None:
        issue = _issue(
            body="### Base Branch\n\na b\n",
            base_branch=None,
            base_branch_error="invalid ref",
        )

        assert branch_status._malformed_base(issue) == (
            "MALFORMED (issue #7: 'a b')",
            7,
        )


class TestCollectPRSection:
    """_collect_pr_section bundles PR info, merge override and feedback."""

    def test_no_pr_manager(self) -> None:
        section = branch_status._collect_pr_section(
            None, "feat", CIStatus.PASSED, False, "Up to date", _TRUSTED
        )

        assert section.pr_found is None
        assert section.pr_number is None
        assert section.pr_feedback_text is None
        assert section.pr_feedback_blocks_merge is False
        assert section.pr_feedback_undeterminable is True
        assert section.rebase_needed is False
        assert section.rebase_reason == "Up to date"

    def test_mergeable_pr_overrides_behind(self) -> None:
        pr_manager = MagicMock()
        pr_manager.find_pull_request_by_head.return_value = [
            {
                "number": 5,
                "url": "https://github.com/o/r/pull/5",
                "mergeable": True,
                "mergeable_state": "clean",
            }
        ]

        with patch(
            f"{_PREFIX}.collect_pr_feedback", return_value=("fb", False, False)
        ) as feedback:
            section = branch_status._collect_pr_section(
                pr_manager, "feat", CIStatus.PASSED, True, "Behind", _TRUSTED
            )

        feedback.assert_called_once_with(pr_manager, 5, _TRUSTED)
        assert section.pr_number == 5
        assert section.pr_url == "https://github.com/o/r/pull/5"
        assert section.pr_found is True
        assert section.pr_mergeable is True
        assert section.pr_mergeable_state == "clean"
        assert section.rebase_needed is False
        assert section.rebase_reason == (
            "Behind base branch but PR is mergeable (squash-merge safe)"
        )
        assert section.pr_feedback_text == "fb"
        assert section.pr_feedback_undeterminable is False


class TestMarkedCommentContext:
    """_marked_comment_context takes an optional head_info callable."""

    def test_head_info_used_instead_of_local_head(self) -> None:
        head_time = datetime(2026, 1, 2, tzinfo=UTC)
        with patch(
            f"{_PREFIX}.get_head_commit_info",
            side_effect=AssertionError("local head must not be read"),
        ):
            result = branch_status._marked_comment_context(
                Path("/tmp"),
                _comment("❌ x"),
                head_info=lambda: ("abc1234", head_time),
            )

        created_at, head_short_sha, head_committed_at, stale = result
        assert created_at == datetime(2026, 1, 1, 10, tzinfo=UTC)
        assert head_short_sha == "abc1234"
        assert head_committed_at == head_time
        assert stale is True

    def test_head_info_none(self) -> None:
        with patch(
            f"{_PREFIX}.get_head_commit_info",
            side_effect=AssertionError("local head must not be read"),
        ):
            result = branch_status._marked_comment_context(
                Path("/tmp"), _comment("❌ x"), head_info=lambda: None
            )

        _, head_short_sha, head_committed_at, stale = result
        assert head_short_sha is None
        assert head_committed_at is None
        assert stale is False
