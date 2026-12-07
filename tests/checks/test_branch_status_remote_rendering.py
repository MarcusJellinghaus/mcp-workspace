"""Tests for the remote-target report fields, rendering and recommendation.

Remote reports (``report.remote``) describe a branch that is not checked out:
they carry a ``Target:`` first line in the LLM output, "branch" wording
instead of "current branch"/"HEAD", and never claim ``Ready to merge``.
Non-remote output stays unchanged.
"""

from datetime import UTC, datetime
from typing import Any

from mcp_workspace.checks.branch_status import BranchStatusReport
from mcp_workspace.checks.branch_status_recommendations import (
    _generate_recommendations,
)
from mcp_workspace.checks.branch_status_rendering import CIStatus, LinkedBranchStatus
from mcp_workspace.github_operations.issues import ClosingPRRef, CommentData
from mcp_workspace.workflows.task_tracker import TaskTrackerStatus

_TARGET_LINE = "Target: o/r#5 → 5-x (remote — not checked out)"


def _report(**overrides: Any) -> BranchStatusReport:
    fields: dict[str, Any] = {
        "branch_name": "5-x",
        "base_branch": "main",
        "ci_status": CIStatus.PASSED,
        "ci_details": None,
        "rebase_needed": False,
        "rebase_reason": "Up to date",
        "tasks_status": TaskTrackerStatus.NOT_CHECKED,
        "tasks_reason": "remote target",
        "tasks_is_blocking": False,
        "current_github_label": "status-07:code-review",
        "recommendations": ["GitHub checks clean — task tracker not checked"],
        "remote": True,
        "target_label": "o/r#5",
    }
    fields.update(overrides)
    return BranchStatusReport(**fields)


def _comment() -> CommentData:
    return CommentData(
        id=1,
        body="❌ something failed",
        user="bot",
        created_at="2026-01-02T03:04:05Z",
        updated_at=None,
        url="https://example.invalid/c/1",
        author_association="OWNER",
    )


class TestReportFields:
    """The new report fields default to the non-remote case."""

    def test_defaults(self) -> None:
        report = _report()
        default = BranchStatusReport(
            **{
                k: v
                for k, v in report.__dict__.items()
                if k not in ("remote", "target_label")
            }
        )

        assert default.remote is False
        assert default.target_label is None

    def test_not_checked_member(self) -> None:
        assert TaskTrackerStatus.NOT_CHECKED.value == "NOT_CHECKED"


class TestTargetLine:
    """``Target:`` line appears first in remote LLM output only."""

    def test_remote_first_line_is_target(self) -> None:
        lines = _report().format_for_llm().splitlines()

        assert lines[0] == _TARGET_LINE
        assert lines[1] == "Branch: 5-x | Base: main"

    def test_remote_summary_shows_tasks_not_checked(self) -> None:
        output = _report().format_for_llm()

        assert "Tasks=NOT_CHECKED (remote target)" in output

    def test_remote_without_label_renders_unknown(self) -> None:
        lines = _report(target_label=None).format_for_llm().splitlines()

        assert lines[0] == "Target: unknown → 5-x (remote — not checked out)"

    def test_non_remote_has_no_target_line(self) -> None:
        output = _report(remote=False, target_label=None).format_for_llm()

        assert "Target:" not in output
        assert output.splitlines()[0] == "Branch: 5-x | Base: main"

    def test_non_remote_with_label_has_no_target_line(self) -> None:
        output = _report(remote=False).format_for_llm()

        assert "Target:" not in output

    def test_human_output_has_no_target_line(self) -> None:
        output = _report().format_for_human()

        assert "Target:" not in output

    def test_human_task_line_shows_skip_icon(self) -> None:
        output = _report().format_for_human()

        assert "Task Tracker: ⏭️ NOT_CHECKED (remote target)" in output


class TestLinkedViaPrWording:
    """LINKED_VIA_PR says "branch" in remote mode, "current branch" otherwise."""

    @staticmethod
    def _linked(remote: bool) -> BranchStatusReport:
        return _report(
            remote=remote,
            linked_branch_status=LinkedBranchStatus.LINKED_VIA_PR,
            linked_branch_issue_number=5,
            closing_pr_candidate=ClosingPRRef(number=7, head_ref_name="5-x"),
        )

    def test_remote_says_branch(self) -> None:
        output = self._linked(remote=True).format_for_llm()

        assert "PR branch matches branch '5-x'" in output
        assert "current branch" not in output

    def test_non_remote_says_current_branch(self) -> None:
        output = self._linked(remote=False).format_for_llm()

        assert "PR branch matches current branch '5-x'" in output


class TestMarkedCommentHead:
    """The marked-comment header names the branch head in remote mode."""

    def test_remote_known_head(self) -> None:
        report = _report(
            last_marked_comment=_comment(),
            head_short_sha="abc1234",
            head_committed_at=datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC),
        )

        output = report.format_for_llm()

        assert "branch head abc1234 committed 2026-01-01 12:00:00 UTC" in output
        assert "HEAD" not in output

    def test_remote_unknown_head(self) -> None:
        report = _report(last_marked_comment=_comment())

        output = report.format_for_llm()

        assert "branch head unknown" in output
        assert "HEAD" not in output

    def test_non_remote_known_head(self) -> None:
        report = _report(
            remote=False,
            last_marked_comment=_comment(),
            head_short_sha="abc1234",
            head_committed_at=datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC),
        )

        output = report.format_for_llm()

        assert "HEAD abc1234 committed 2026-01-01 12:00:00 UTC" in output
        assert "branch head" not in output

    def test_non_remote_unknown_head(self) -> None:
        output = _report(remote=False, last_marked_comment=_comment()).format_for_llm()

        assert "HEAD unknown" in output
        assert "branch head" not in output


class TestRemoteRecommendations:
    """Remote mode never recommends ``Ready to merge``."""

    @staticmethod
    def _data(**overrides: Any) -> dict[str, Any]:
        data: dict[str, Any] = {
            "ci_status": CIStatus.PASSED,
            "rebase_needed": False,
            "tasks_status": TaskTrackerStatus.NOT_CHECKED,
            "tasks_reason": "remote target",
            "tasks_is_blocking": False,
            "remote": True,
        }
        data.update(overrides)
        return data

    def test_clean_remote(self) -> None:
        assert _generate_recommendations(self._data()) == [
            "GitHub checks clean — task tracker not checked"
        ]

    def test_clean_remote_mergeable(self) -> None:
        assert _generate_recommendations(self._data(pr_mergeable=True)) == [
            "GitHub checks clean — task tracker not checked"
        ]

    def test_rebase_unknown_no_clean(self) -> None:
        result = _generate_recommendations(self._data(rebase_needed=None))

        assert "GitHub checks clean — task tracker not checked" not in result
        assert not any(r.startswith("Ready to merge") for r in result)

    def test_rebase_needed_recommends_rebase(self) -> None:
        result = _generate_recommendations(
            self._data(rebase_needed=True, base_branch="main")
        )

        assert "Rebase onto origin/main" in result
        assert "GitHub checks clean — task tracker not checked" not in result

    def test_non_remote_unchanged(self) -> None:
        assert _generate_recommendations(self._data(remote=False)) == ["Ready to merge"]
