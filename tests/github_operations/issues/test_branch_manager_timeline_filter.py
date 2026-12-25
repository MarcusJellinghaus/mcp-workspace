"""Unit tests for the timeline-PR filter of resolve_branch_for_issue()."""

# pylint: disable=protected-access  # Tests need to access protected members for mocking

from typing import Any
from unittest.mock import Mock

import pytest
from github import GithubException

from mcp_workspace.github_operations.caching.errors import GitHubRateLimitError
from mcp_workspace.github_operations.issues import (
    BranchLookup,
    BranchLookupError,
    IssueBranchManager,
)

_THIS_REPO = "test-owner/test-repo"


def _pr_node(
    number: int, state: str, head: str, repo: str = _THIS_REPO
) -> dict[str, Any]:
    return {
        "__typename": "CrossReferencedEvent",
        "source": {
            "number": number,
            "state": state,
            "isDraft": False,
            "headRefName": head,
            "repository": {"nameWithOwner": repo},
        },
    }


def _closing(number: int, repo: str = _THIS_REPO) -> dict[str, Any]:
    return {"number": number, "repository": {"nameWithOwner": repo}}


def _timeline(
    nodes: list[dict[str, Any]], closing: tuple[dict[str, Any] | None, ...] = ()
) -> dict[str, Any]:
    return {
        "data": {
            "repository": {
                "issue": {
                    "timelineItems": {"nodes": nodes},
                    "closedByPullRequestsReferences": {"nodes": list(closing)},
                }
            }
        }
    }


def _setup(manager: IssueBranchManager, timeline: Any) -> Mock:
    """Wire a mock repo, no linked branches and a timeline response into manager."""
    mock_repo = Mock()
    mock_repo.owner.login = "test-owner"
    mock_repo.name = "test-repo"
    manager._repository = mock_repo
    manager._fetch_linked_branches = Mock(return_value=[])  # type: ignore[method-assign]
    manager._github_client._Github__requester = Mock()  # type: ignore[attr-defined]
    manager._github_client._Github__requester.requestJsonAndCheck = Mock(  # type: ignore[attr-defined]
        return_value=({}, timeline)
    )
    manager._pattern_lookup = Mock(return_value=BranchLookup("not_found"))  # type: ignore[method-assign]
    return mock_repo


def _resolve(manager: IssueBranchManager) -> BranchLookup:
    return manager.resolve_branch_for_issue(123, "test-owner", "test-repo")


class TestTimelineFilter:
    """Only PRs whose branch belongs to the issue, or that close it, count."""

    def test_epic_pr_only_mentioning_issue_is_ignored(
        self, mock_manager: IssueBranchManager
    ) -> None:
        """An open epic PR that only mentions the issue falls through to the pattern."""
        mock_repo = _setup(
            mock_manager, _timeline([_pr_node(7, "OPEN", "epic/session-restart")])
        )

        assert _resolve(mock_manager) == BranchLookup("not_found")
        mock_manager._pattern_lookup.assert_called_once_with(123, mock_repo)  # type: ignore[attr-defined]

    def test_epic_pr_and_issue_pr_finds_issue_pr(
        self, mock_manager: IssueBranchManager
    ) -> None:
        """An open epic PR next to an open issue PR is not ambiguous."""
        _setup(
            mock_manager,
            _timeline(
                [
                    _pr_node(7, "OPEN", "epic/session-restart"),
                    _pr_node(8, "OPEN", "123-x"),
                ]
            ),
        )

        assert _resolve(mock_manager) == BranchLookup("found", "123-x")

    def test_hand_named_closing_pr_is_found(
        self, mock_manager: IssueBranchManager
    ) -> None:
        """A PR on a hand-named branch counts when it closes the issue."""
        _setup(
            mock_manager,
            _timeline([_pr_node(9, "OPEN", "fix-thing")], closing=(_closing(9),)),
        )

        assert _resolve(mock_manager) == BranchLookup("found", "fix-thing")

    def test_branch_match_wins_over_closing_pr(
        self, mock_manager: IssueBranchManager
    ) -> None:
        """With a branch match, closing-only PRs are not considered."""
        _setup(
            mock_manager,
            _timeline(
                [_pr_node(9, "OPEN", "fix-thing"), _pr_node(10, "OPEN", "123-x")],
                closing=(_closing(9),),
            ),
        )

        assert _resolve(mock_manager) == BranchLookup("found", "123-x")

    def test_pr_from_other_repository_is_ignored(
        self, mock_manager: IssueBranchManager
    ) -> None:
        """A same-named PR from another repository does not count."""
        _setup(
            mock_manager, _timeline([_pr_node(8, "OPEN", "123-x", repo="other/repo")])
        )

        assert _resolve(mock_manager) == BranchLookup("not_found")

    def test_repository_compared_case_insensitively(
        self, mock_manager: IssueBranchManager
    ) -> None:
        """The repository name matches regardless of case."""
        _setup(
            mock_manager,
            _timeline([_pr_node(8, "OPEN", "123-x", repo="Test-Owner/Test-Repo")]),
        )

        assert _resolve(mock_manager) == BranchLookup("found", "123-x")

    def test_closed_epic_pr_is_not_probed(
        self, mock_manager: IssueBranchManager
    ) -> None:
        """A closed epic PR gets no branch probe."""
        mock_repo = _setup(
            mock_manager, _timeline([_pr_node(7, "CLOSED", "epic/session-restart")])
        )
        mock_repo.get_branch = Mock(return_value=Mock())

        assert _resolve(mock_manager) == BranchLookup("not_found")
        mock_repo.get_branch.assert_not_called()

    def test_closed_issue_pr_is_found(self, mock_manager: IssueBranchManager) -> None:
        """A closed PR whose branch belongs to the issue is found as before."""
        mock_repo = _setup(mock_manager, _timeline([_pr_node(8, "CLOSED", "123-x")]))
        mock_repo.get_branch = Mock(return_value=Mock())

        assert _resolve(mock_manager) == BranchLookup("found", "123-x")
        mock_repo.get_branch.assert_called_once_with("123-x")

    def test_closing_entry_from_other_repository_does_not_count(
        self, mock_manager: IssueBranchManager
    ) -> None:
        """A closing PR of another repository with the same number does not count."""
        _setup(
            mock_manager,
            _timeline(
                [_pr_node(9, "OPEN", "fix-thing")],
                closing=(_closing(9, repo="other/repo"),),
            ),
        )

        assert _resolve(mock_manager) == BranchLookup("not_found")


class TestTimelineRequestErrors:
    """Errors of the timeline request: closing-list errors are tolerated."""

    def test_errored_closing_list_is_tolerated(
        self, mock_manager: IssueBranchManager
    ) -> None:
        """A closing-PR node the token can't read does not fail the lookup."""
        body = _timeline([_pr_node(8, "OPEN", "123-x")], closing=(None,))
        body["errors"] = [
            {
                "type": "FORBIDDEN",
                "path": [
                    "repository",
                    "issue",
                    "closedByPullRequestsReferences",
                    "nodes",
                    0,
                ],
            }
        ]
        _setup(mock_manager, body)

        assert _resolve(mock_manager) == BranchLookup("found", "123-x")

    def test_null_closing_list_reads_as_no_closing_prs(
        self, mock_manager: IssueBranchManager
    ) -> None:
        """A null closing list with its error reads as "no closing PRs"."""
        body = _timeline([_pr_node(9, "OPEN", "fix-thing")])
        body["data"]["repository"]["issue"]["closedByPullRequestsReferences"] = None
        body["errors"] = [
            {
                "type": "FORBIDDEN",
                "path": ["repository", "issue", "closedByPullRequestsReferences"],
            }
        ]
        _setup(mock_manager, body)

        assert _resolve(mock_manager) == BranchLookup("not_found")

    @pytest.mark.parametrize(
        "error",
        [
            {"type": "FORBIDDEN", "path": ["repository", "issue", "timelineItems"]},
            {"type": "SERVICE_UNAVAILABLE", "message": "no path"},
        ],
    )
    def test_other_errors_raise(
        self, mock_manager: IssueBranchManager, error: dict[str, Any]
    ) -> None:
        """Any other errors entry raises BranchLookupError."""
        body = _timeline([_pr_node(8, "OPEN", "123-x")])
        body["errors"] = [error]
        _setup(mock_manager, body)

        with pytest.raises(BranchLookupError):
            _resolve(mock_manager)

    def test_rate_limited_body_raises(self, mock_manager: IssueBranchManager) -> None:
        """A RATE_LIMITED body raises the rate-limit error."""
        _setup(
            mock_manager,
            {
                "data": None,
                "errors": [{"type": "RATE_LIMITED", "message": "rate limit"}],
            },
        )

        with pytest.raises(GitHubRateLimitError):
            _resolve(mock_manager)

    def test_request_exception_propagates(
        self, mock_manager: IssueBranchManager
    ) -> None:
        """A GithubException from the request propagates."""
        _setup(mock_manager, _timeline([]))
        mock_manager._github_client._Github__requester.requestJsonAndCheck = Mock(  # type: ignore[attr-defined]
            side_effect=GithubException(502, {"message": "Bad Gateway"}, None)
        )

        with pytest.raises(GithubException):
            _resolve(mock_manager)
