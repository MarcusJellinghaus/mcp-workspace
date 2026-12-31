"""Tests for the repository-aware issue branch candidates lookup."""

from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from github import GithubException

from mcp_workspace.checks.branch_status_target import (
    TargetResolutionError,
    resolve_branch_status_target,
)
from mcp_workspace.github_operations.caching.errors import GitHubRateLimitError
from mcp_workspace.github_operations.issues import IssueBranchManager
from mcp_workspace.github_operations.issues.branch_manager import BranchLookupError
from mcp_workspace.github_operations.issues.issue_branch_candidates import (
    ISSUE_BRANCH_CANDIDATES_QUERY,
    ClosingPRNode,
    IssueBranchCandidates,
    LinkedBranchNode,
    parse_issue_branch_candidates,
)
from mcp_workspace.github_operations.issues.linked_branches_mixin import (
    ClosingPRRef,
)

REPO_ID = "R_target"


def _linked(name: str | None, repo_id: str | None = REPO_ID) -> dict[str, Any]:
    if name is None:
        return {"ref": None}
    repository = {"id": repo_id} if repo_id is not None else None
    return {"ref": {"name": name, "repository": repository}}


def _pr(  # pylint: disable=too-many-arguments
    number: int,
    head: str,
    *,
    state: str = "OPEN",
    head_exists: bool = True,
    head_repo_id: str | None = REPO_ID,
) -> dict[str, Any]:
    return {
        "number": number,
        "state": state,
        "headRefName": head,
        "headRef": {"name": head} if head_exists else None,
        "headRepository": {"id": head_repo_id} if head_repo_id is not None else None,
    }


def _issue(linked: list[Any], prs: list[Any]) -> dict[str, Any]:
    return {
        "linkedBranches": {"nodes": linked},
        "closedByPullRequestsReferences": {"nodes": prs},
    }


class TestParseIssueBranchCandidates:
    """The parser keeps readable nodes and names unreadable ones."""

    def test_linked_branch_with_ref_and_repository(self) -> None:
        result = parse_issue_branch_candidates(
            REPO_ID, _issue([_linked("456-x", "R_other")], [])
        )
        assert result == IssueBranchCandidates(
            REPO_ID, (LinkedBranchNode("456-x", "R_other"),), (), ()
        )

    def test_linked_branch_with_null_ref(self) -> None:
        result = parse_issue_branch_candidates(REPO_ID, _issue([_linked(None)], []))
        assert result.linked == (LinkedBranchNode(None, None),)
        assert result.unreadable == ()

    def test_closing_pr_fields(self) -> None:
        result = parse_issue_branch_candidates(
            REPO_ID,
            _issue(
                [],
                [
                    _pr(12, "456-x"),
                    _pr(13, "gone", head_exists=False),
                    _pr(14, "fork", head_repo_id=None, state="MERGED"),
                ],
            ),
        )
        assert result.closing_prs == (
            ClosingPRNode(12, "OPEN", "456-x", True, REPO_ID),
            ClosingPRNode(13, "OPEN", "gone", False, REPO_ID),
            ClosingPRNode(14, "MERGED", "fork", True, None),
        )
        assert result.unreadable == ()

    def test_none_nodes_are_unreadable(self) -> None:
        result = parse_issue_branch_candidates(
            REPO_ID,
            _issue([_linked("a"), None], [None, _pr(7, "b")]),
        )
        assert result.linked == (LinkedBranchNode("a", REPO_ID),)
        assert result.closing_prs == (ClosingPRNode(7, "OPEN", "b", True, REPO_ID),)
        assert result.unreadable == ("linked branch 2", "closing PR 1")

    def test_pr_without_head_ref_name_is_unreadable(self) -> None:
        node = _pr(7, "b")
        del node["headRefName"]
        result = parse_issue_branch_candidates(REPO_ID, _issue([], [node]))
        assert result.closing_prs == ()
        assert result.unreadable == ("closing PR 1",)

    def test_pr_without_state_is_unreadable(self) -> None:
        node = _pr(7, "b")
        del node["state"]
        result = parse_issue_branch_candidates(REPO_ID, _issue([], [node]))
        assert result.unreadable == ("closing PR 1",)

    def test_pr_with_non_string_state_is_unreadable(self) -> None:
        node = _pr(7, "b")
        node["state"] = 3
        result = parse_issue_branch_candidates(REPO_ID, _issue([], [node]))
        assert result.unreadable == ("closing PR 1",)

    @pytest.mark.parametrize(
        "issue",
        [
            {"linkedBranches": None, "closedByPullRequestsReferences": {}},
            {"linkedBranches": {"nodes": None}},
            {"linkedBranches": "x", "closedByPullRequestsReferences": None},
        ],
    )
    def test_unreadable_connections_are_named(self, issue: dict[str, Any]) -> None:
        result = parse_issue_branch_candidates(REPO_ID, issue)
        assert result == IssueBranchCandidates(
            REPO_ID, (), (), ("linked branches", "closing PRs"), True
        )

    def test_unreadable_pr_connection_keeps_linked_readable(self) -> None:
        result = parse_issue_branch_candidates(
            REPO_ID,
            {"linkedBranches": {"nodes": []}, "closedByPullRequestsReferences": None},
        )
        assert result == IssueBranchCandidates(REPO_ID, (), (), ("closing PRs",))
        assert result.linked_unreadable is False


def _setup(manager: IssueBranchManager, response: Any) -> Mock:
    """Point the manager at a fake repository and requester; return the requester."""
    repo = Mock()
    repo.owner.login = "owner"
    repo.name = "repo"
    requester = Mock()
    requester.graphql_url = "https://api.github.com/graphql"
    if isinstance(response, BaseException):
        requester.requestJsonAndCheck.side_effect = response
    else:
        requester.requestJsonAndCheck.return_value = ({}, response)
    manager._github_client._Github__requester = requester  # type: ignore[attr-defined]
    manager._get_repository = Mock(return_value=repo)  # type: ignore[method-assign]
    return requester


def _response(issue: Any, repo_id: str | None = REPO_ID) -> dict[str, Any]:
    node = None if issue is None else {"__typename": "Issue", **issue}
    return {"data": {"repository": {"id": repo_id, "issueOrPullRequest": node}}}


class TestGetIssueBranchCandidates:
    """The manager method fetches, raises on failures, and keeps partial data."""

    def test_sends_query_via_request_json_and_check(
        self, mock_manager: IssueBranchManager
    ) -> None:
        requester = _setup(mock_manager, _response(_issue([_linked("456-x")], [])))

        result = mock_manager.get_issue_branch_candidates(456)

        assert isinstance(result, IssueBranchCandidates)
        assert result.linked == (LinkedBranchNode("456-x", REPO_ID),)
        assert result.repository_id == REPO_ID
        requester.requestJsonAndCheck.assert_called_once_with(
            "POST",
            "https://api.github.com/graphql",
            input={
                "query": ISSUE_BRANCH_CANDIDATES_QUERY,
                "variables": {"owner": "owner", "repo": "repo", "issueNumber": 456},
            },
        )

    def test_partial_response_keeps_readable_parts(
        self, mock_manager: IssueBranchManager
    ) -> None:
        response = _response(_issue([_linked("456-x")], [None]))
        response["errors"] = [
            {"type": "FORBIDDEN", "path": ["repository", "issue", "x", "nodes", 0]}
        ]
        _setup(mock_manager, response)

        result = mock_manager.get_issue_branch_candidates(456)

        assert isinstance(result, IssueBranchCandidates)
        assert result.linked == (LinkedBranchNode("456-x", REPO_ID),)
        assert result.unreadable == ("closing PR 1",)

    def test_rate_limited_body_raises(self, mock_manager: IssueBranchManager) -> None:
        _setup(
            mock_manager,
            {"data": None, "errors": [{"type": "RATE_LIMITED", "message": "x"}]},
        )
        with pytest.raises(GitHubRateLimitError):
            mock_manager.get_issue_branch_candidates(456)

    def test_null_issue_raises_branch_lookup_error(
        self, mock_manager: IssueBranchManager
    ) -> None:
        _setup(mock_manager, _response(None))
        with pytest.raises(BranchLookupError, match="no issue or pull request #456"):
            mock_manager.get_issue_branch_candidates(456)

    def test_null_repository_raises_branch_lookup_error(
        self, mock_manager: IssueBranchManager
    ) -> None:
        _setup(mock_manager, {"data": {"repository": None}})
        with pytest.raises(BranchLookupError, match="no issue or pull request #456"):
            mock_manager.get_issue_branch_candidates(456)

    def test_unreadable_pull_request_raises_branch_lookup_error(
        self, mock_manager: IssueBranchManager, tmp_path: Path
    ) -> None:
        node = {"__typename": "PullRequest", **_pr(456, "456-x")}
        _setup(
            mock_manager,
            {"data": {"repository": {"id": REPO_ID, "issueOrPullRequest": node}}},
        )
        with pytest.raises(BranchLookupError, match="could not read PR #456"):
            mock_manager.get_issue_branch_candidates(456)

        with patch(
            "mcp_workspace.checks.branch_status_target.IssueBranchManager",
            return_value=mock_manager,
        ):
            with pytest.raises(TargetResolutionError) as exc_info:
                resolve_branch_status_target(tmp_path, 456, current_branch=None)
        assert str(exc_info.value) == ("could not resolve #456: could not read PR #456")

    def test_no_repository_raises_branch_lookup_error(
        self, mock_manager: IssueBranchManager
    ) -> None:
        _setup(mock_manager, _response(_issue([], [])))
        mock_manager._get_repository = Mock(return_value=None)  # type: ignore[method-assign]
        mock_manager._last_repository_error = "GitHub API error 404: Not Found"
        with pytest.raises(BranchLookupError, match="404"):
            mock_manager.get_issue_branch_candidates(456)

    def test_no_repository_without_recorded_error(
        self, mock_manager: IssueBranchManager
    ) -> None:
        _setup(mock_manager, _response(_issue([], [])))
        mock_manager._get_repository = Mock(return_value=None)  # type: ignore[method-assign]
        with pytest.raises(BranchLookupError, match="Failed to get repository"):
            mock_manager.get_issue_branch_candidates(456)

    def test_github_exception_propagates(
        self, mock_manager: IssueBranchManager
    ) -> None:
        _setup(mock_manager, GithubException(502, {"message": "bad gateway"}, None))
        with pytest.raises(GithubException):
            mock_manager.get_issue_branch_candidates(456)

    def test_invalid_issue_number_raises_value_error(
        self, mock_manager: IssueBranchManager
    ) -> None:
        requester = _setup(mock_manager, _response(_issue([], [])))
        with pytest.raises(ValueError):
            mock_manager.get_issue_branch_candidates(0)
        requester.requestJsonAndCheck.assert_not_called()


def test_get_linked_branch_and_closing_prs_or_none_unchanged(
    mock_manager: IssueBranchManager,
) -> None:
    """The existing lookup still returns (list[str], list[ClosingPRRef])."""
    repo = Mock()
    repo.owner.login = "owner"
    repo.name = "repo"
    requester = Mock()
    requester.graphql_query.return_value = (
        {},
        {
            "data": {
                "repository": {
                    "issue": {
                        "linkedBranches": {"nodes": [{"ref": {"name": "456-x"}}]},
                        "closedByPullRequestsReferences": {
                            "nodes": [{"number": 9, "headRefName": "456-x"}]
                        },
                    }
                }
            }
        },
    )
    mock_manager._github_client._Github__requester = requester  # type: ignore[attr-defined]
    with patch.object(mock_manager, "_get_repository", return_value=repo):
        result = mock_manager.get_linked_branch_and_closing_prs_or_none(456)

    assert result == (["456-x"], [ClosingPRRef(9, "456-x")])
