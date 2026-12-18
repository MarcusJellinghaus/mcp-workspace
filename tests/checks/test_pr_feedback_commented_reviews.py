"""Tests for `[review comment]` rendering of `PRFeedback["commented_reviews"]`."""

from unittest.mock import MagicMock

from mcp_workspace.checks.pr_feedback import (
    _FULL_TEXT_HINT,
    collect_pr_feedback,
    format_pr_feedback,
)
from mcp_workspace.github_operations.pr_types import CommentedReviewData, PRFeedback


def _feedback(*reviews: CommentedReviewData) -> PRFeedback:
    return {
        "unresolved_threads": [],
        "resolved_thread_count": 0,
        "changes_requested": [],
        "commented_reviews": list(reviews),
        "conversation_comments": [],
        "alerts": [],
        "unavailable": {},
        "skipped": {},
    }


def _review(
    body: str = "Consider a helper here.",
    author: str = "alice",
    submitted_at: str | None = "2026-01-02T03:04:05+00:00",
    author_association: str | None = "OWNER",
) -> CommentedReviewData:
    return CommentedReviewData(
        author=author,
        body=body,
        submitted_at=submitted_at,
        author_association=author_association,
    )


class TestFormatCommentedReviews:
    """`format_pr_feedback` renders commented reviews as `[review comment]`."""

    def test_trusted_review_rendered(self) -> None:
        result = format_pr_feedback(_feedback(_review()), frozenset())

        assert not result.startswith("Reviews: clean")
        assert (
            "[review comment] alice (2026-01-02T03:04:05+00:00):\n"
            "  Consider a helper here."
        ) in result

    def test_without_submitted_at_has_no_suffix(self) -> None:
        result = format_pr_feedback(_feedback(_review(submitted_at=None)), frozenset())

        assert "[review comment] alice:\n  Consider a helper here." in result

    def test_untrusted_review_withheld(self) -> None:
        result = format_pr_feedback(
            _feedback(_review(body="secret", author_association="NONE")), frozenset()
        )

        assert "secret" not in result
        assert "[review comment]" not in result
        assert "Withheld from untrusted authors: 1 review comment" in result

    def test_long_body_truncated_with_hint(self) -> None:
        body = "\n".join(f"line {i}" for i in range(30))

        result = format_pr_feedback(_feedback(_review(body=body)), frozenset())

        assert "line 29" not in result
        assert "(truncated: showing 10 of 30 lines)" in result
        assert _FULL_TEXT_HINT in result

    def test_rendered_before_conversation_comments(self) -> None:
        feedback = _feedback(_review())
        feedback["conversation_comments"] = [
            {
                "author": "bob",
                "body": "hi",
                "id": 1,
                "created_at": None,
                "author_association": "OWNER",
            }
        ]

        result = format_pr_feedback(feedback, frozenset())

        assert result.index("[review comment]") < result.index("[comment]")


class TestCollectCommentedReviews:
    """Commented reviews never block a merge."""

    def test_only_commented_review_does_not_block(self) -> None:
        manager = MagicMock()
        manager.get_pr_feedback.return_value = _feedback(_review())

        text, blocks_merge, undeterminable = collect_pr_feedback(
            manager, 1, frozenset()
        )

        assert text is not None
        assert "[review comment]" in text
        assert blocks_merge is False
        assert undeterminable is False
