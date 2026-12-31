"""Tests for issue → branch resolution of check_branch_status targets."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from github import GithubException

from mcp_workspace.checks.branch_status_rendering import LinkedBranchStatus
from mcp_workspace.checks.branch_status_target import (
    BranchStatusTarget,
    TargetResolutionError,
    resolve_branch_status_target,
    select_branch,
)
from mcp_workspace.github_operations.caching.errors import GitHubRateLimitError
from mcp_workspace.github_operations.issues import BranchLookupError, ClosingPRRef
from mcp_workspace.github_operations.issues.issue_branch_candidates import (
    ClosingPRNode,
    IssueBranchCandidates,
    LinkedBranchNode,
    PullRequestCandidate,
    parse_issue_branch_candidates,
    parse_issue_or_pull_request,
    parse_pull_request_candidate,
)

REPO_ID = "R_target"
OTHER_ID = "R_other"
_PATCH = "mcp_workspace.checks.branch_status_target.IssueBranchManager"


def _candidates(
    linked: tuple[LinkedBranchNode, ...] = (),
    closing_prs: tuple[ClosingPRNode, ...] = (),
    unreadable: tuple[str, ...] = (),
) -> IssueBranchCandidates:
    return IssueBranchCandidates(
        repository_id=REPO_ID,
        linked=linked,
        closing_prs=closing_prs,
        unreadable=unreadable,
    )


def _linked(name: str | None, repository_id: str | None = REPO_ID) -> LinkedBranchNode:
    return LinkedBranchNode(name=name, repository_id=repository_id)


def _pr(
    number: int,
    head: str,
    *,
    state: str = "OPEN",
    head_exists: bool = True,
    head_repository_id: str | None = REPO_ID,
) -> ClosingPRNode:
    return ClosingPRNode(
        number=number,
        state=state,
        head_ref_name=head,
        head_exists=head_exists,
        head_repository_id=head_repository_id,
    )


class TestSelectBranch:
    """The strict rule: one linked branch, else one open in-repo closing PR."""

    def test_one_linked_branch(self) -> None:
        assert select_branch(7, _candidates(linked=(_linked("7-a"),))) == (
            "7-a",
            None,
        )

    def test_linked_branch_wins_over_closing_prs(self) -> None:
        candidates = _candidates(
            linked=(_linked("7-a"),), closing_prs=(_pr(1, "x"), _pr(2, "y"))
        )
        assert select_branch(7, candidates) == ("7-a", None)

    def test_two_linked_branches_error_lists_both(self) -> None:
        candidates = _candidates(linked=(_linked("a"), _linked("b")))
        with pytest.raises(TargetResolutionError) as exc_info:
            select_branch(7, candidates)
        assert str(exc_info.value) == "Issue #7 has several linked branches: 'a', 'b'"

    def test_linked_in_other_repo_falls_back_to_open_pr(self) -> None:
        candidates = _candidates(
            linked=(_linked("foreign", OTHER_ID),), closing_prs=(_pr(12, "7-pr"),)
        )
        assert select_branch(7, candidates) == ("7-pr", ClosingPRRef(12, "7-pr"))

    def test_fork_pr_with_main_head_is_ignored(self) -> None:
        candidates = _candidates(
            closing_prs=(_pr(3, "main", head_repository_id=OTHER_ID),)
        )
        with pytest.raises(TargetResolutionError) as exc_info:
            select_branch(7, candidates)
        assert str(exc_info.value) == (
            "Issue #7 has no linked branch and no open PR that closes it; "
            "ignored: PR #3 'main' (other repository)"
        )

    def test_each_ignored_candidate_listed_with_reason(self) -> None:
        candidates = _candidates(
            linked=(_linked(None, None), _linked("gone", OTHER_ID)),
            closing_prs=(
                _pr(4, "fork-branch", head_repository_id=None),
                _pr(5, "merged-branch", state="MERGED"),
                _pr(6, "closed-branch", state="CLOSED"),
                _pr(8, "deleted-branch", head_exists=False),
            ),
            unreadable=("closing PR 5",),
        )
        with pytest.raises(TargetResolutionError) as exc_info:
            select_branch(7, candidates)
        assert str(exc_info.value) == (
            "Issue #7 has no linked branch and no open PR that closes it; "
            "ignored: closing PR 5 (unreadable); "
            "linked branch (branch deleted); "
            "linked branch 'gone' (other repository); "
            "PR #4 'fork-branch' (deleted fork); "
            "PR #5 'merged-branch' (merged); "
            "PR #6 'closed-branch' (closed); "
            "PR #8 'deleted-branch' (branch deleted)"
        )

    def test_linked_branch_without_repository_is_unreadable(self) -> None:
        candidates = _candidates(linked=(_linked("x", None),))
        with pytest.raises(TargetResolutionError) as exc_info:
            select_branch(7, candidates)
        message = str(exc_info.value)
        assert "linked branch 'x' (unreadable)" in message
        assert "other repository" not in message

    def test_linked_branch_resolves_with_unreadable_closing_pr(self) -> None:
        candidates = _candidates(linked=(_linked("7-a"),), unreadable=("closing PR 1",))
        assert select_branch(7, candidates) == ("7-a", None)

    def test_two_open_in_repo_prs_error_lists_both(self) -> None:
        candidates = _candidates(closing_prs=(_pr(1, "a"), _pr(2, "b")))
        with pytest.raises(TargetResolutionError) as exc_info:
            select_branch(7, candidates)
        assert str(exc_info.value) == (
            "Issue #7 has several open PRs that close it: #1 'a', #2 'b'"
        )

    def test_nothing(self) -> None:
        with pytest.raises(TargetResolutionError) as exc_info:
            select_branch(7, _candidates())
        assert str(exc_info.value) == (
            "Issue #7 has no linked branch and no open PR that closes it"
        )

    @pytest.mark.parametrize("linked_connection", [None, {}, {"nodes": None}])
    def test_unreadable_linked_connection_does_not_fall_back_to_pr(
        self, linked_connection: object
    ) -> None:
        issue = {
            "linkedBranches": linked_connection,
            "closedByPullRequestsReferences": {
                "nodes": [
                    {
                        "number": 3,
                        "state": "OPEN",
                        "headRefName": "7-pr",
                        "headRef": {"name": "7-pr"},
                        "headRepository": {"id": REPO_ID},
                    }
                ]
            },
        }
        candidates = parse_issue_branch_candidates(REPO_ID, issue)
        with pytest.raises(TargetResolutionError) as exc_info:
            select_branch(7, candidates)
        assert str(exc_info.value) == (
            "Issue #7: its linked branches could not be read, so no closing PR "
            "is used; ignored: linked branches (unreadable)"
        )

    @pytest.mark.parametrize("pr_connection", [None, {}, {"nodes": "x"}])
    def test_unreadable_pr_connection_named_in_error(
        self, pr_connection: object
    ) -> None:
        issue = {
            "linkedBranches": {"nodes": []},
            "closedByPullRequestsReferences": pr_connection,
        }
        candidates = parse_issue_branch_candidates(REPO_ID, issue)
        with pytest.raises(TargetResolutionError) as exc_info:
            select_branch(7, candidates)
        assert str(exc_info.value) == (
            "Issue #7 has no linked branch and no open PR that closes it; "
            "ignored: closing PRs (unreadable)"
        )


def _manager(candidates: IssueBranchCandidates) -> MagicMock:
    manager = MagicMock()
    manager.get_issue_branch_candidates.return_value = candidates
    manager.repo_identifier.full_name = "owner/repo"
    return manager


class TestResolveBranchStatusTarget:
    """Resolver: manager construction, remote flag, label and error mapping."""

    def test_current_branch_in_workspace_is_local(self, tmp_path: Path) -> None:
        manager = _manager(_candidates(linked=(_linked("7-a"),)))
        with patch(_PATCH, return_value=manager) as cls:
            target = resolve_branch_status_target(tmp_path, 7, current_branch="7-a")
        cls.assert_called_once_with(project_dir=tmp_path)
        manager.get_issue_branch_candidates.assert_called_once_with(7)
        assert target == BranchStatusTarget(
            branch="7-a",
            issue_number=7,
            repo_url=None,
            remote=False,
            label="owner/repo#7",
        )

    @pytest.mark.parametrize("current_branch", ["main", None])
    def test_other_branch_is_remote(
        self, tmp_path: Path, current_branch: str | None
    ) -> None:
        manager = _manager(_candidates(linked=(_linked("7-a"),)))
        with patch(_PATCH, return_value=manager):
            target = resolve_branch_status_target(
                tmp_path, 7, current_branch=current_branch
            )
        assert target.remote is True

    def test_repo_url_is_always_remote(self, tmp_path: Path) -> None:
        url = "https://github.com/owner/repo"
        manager = _manager(_candidates(closing_prs=(_pr(12, "7-a"),)))
        with patch(_PATCH, return_value=manager) as cls:
            target = resolve_branch_status_target(
                tmp_path, 7, current_branch="7-a", repo_url=url
            )
        cls.assert_called_once_with(repo_url=url)
        assert target.remote is True
        assert target.repo_url == url
        assert target.closing_pr == ClosingPRRef(12, "7-a")
        assert target.manager_kwargs(tmp_path) == {"repo_url": url}
        assert target.linked_branch_fields() == (
            LinkedBranchStatus.LINKED_VIA_PR,
            (),
            7,
            ClosingPRRef(12, "7-a"),
        )

    def test_workspace_target_outputs(self, tmp_path: Path) -> None:
        manager = _manager(_candidates(linked=(_linked("7-a"),)))
        with patch(_PATCH, return_value=manager):
            target = resolve_branch_status_target(tmp_path, 7, current_branch="7-a")
        assert target.manager_kwargs(tmp_path) == {"project_dir": tmp_path}
        assert target.linked_branch_fields() == (
            LinkedBranchStatus.OK,
            ("7-a",),
            7,
            None,
        )

    def test_lookup_error_becomes_resolution_error(self, tmp_path: Path) -> None:
        manager = _manager(_candidates())
        manager.get_issue_branch_candidates.side_effect = BranchLookupError(
            "Issue #7 not found"
        )
        with patch(_PATCH, return_value=manager):
            with pytest.raises(TargetResolutionError) as exc_info:
                resolve_branch_status_target(tmp_path, 7, current_branch=None)
        assert str(exc_info.value).startswith("could not resolve #7")
        assert "Issue #7 not found" in str(exc_info.value)

    def test_manager_construction_error_becomes_resolution_error(
        self, tmp_path: Path
    ) -> None:
        with patch(_PATCH, side_effect=ValueError("no token")):
            with pytest.raises(TargetResolutionError) as exc_info:
                resolve_branch_status_target(tmp_path, 7, current_branch=None)
        assert str(exc_info.value) == "could not resolve #7: no token"

    def test_rate_limit_error_propagates(self, tmp_path: Path) -> None:
        manager = _manager(_candidates())
        error = GitHubRateLimitError("GitHub `graphql` rate limit exhausted")
        manager.get_issue_branch_candidates.side_effect = error
        with patch(_PATCH, return_value=manager):
            with pytest.raises(GitHubRateLimitError) as exc_info:
                resolve_branch_status_target(tmp_path, 7, current_branch=None)
        assert exc_info.value is error

    def test_rate_limit_github_exception_converted(self, tmp_path: Path) -> None:
        manager = _manager(_candidates())
        manager.get_issue_branch_candidates.side_effect = GithubException(
            403, {"message": "API rate limit exceeded"}, {"X-RateLimit-Remaining": "0"}
        )
        with patch(_PATCH, return_value=manager):
            with pytest.raises(GitHubRateLimitError):
                resolve_branch_status_target(tmp_path, 7, current_branch=None)

    def test_select_branch_error_passes_through(self, tmp_path: Path) -> None:
        manager = _manager(_candidates())
        with patch(_PATCH, return_value=manager):
            with pytest.raises(TargetResolutionError) as exc_info:
                resolve_branch_status_target(tmp_path, 7, current_branch=None)
        assert str(exc_info.value) == (
            "Issue #7 has no linked branch and no open PR that closes it"
        )


class TestLinkedBranchFields:
    """The report's linked-branch fields follow from how the target resolved."""

    @pytest.mark.parametrize(
        ("closing_pr", "is_pr", "expected"),
        [
            (
                ClosingPRRef(12, "7-a"),
                True,
                (LinkedBranchStatus.LINKED_VIA_PR, (), 7, ClosingPRRef(12, "7-a")),
            ),
            (None, True, (LinkedBranchStatus.NOT_CHECKED, (), None, None)),
            (None, False, (LinkedBranchStatus.OK, ("7-a",), 7, None)),
        ],
    )
    def test_fields(
        self,
        closing_pr: ClosingPRRef | None,
        is_pr: bool,
        expected: tuple[object, ...],
    ) -> None:
        pull_request = PullRequestCandidate(
            repository_id=REPO_ID,
            pr=_pr(12, "7-a"),
            base_branch="main",
            closing_issue=None,
        )
        target = BranchStatusTarget(
            branch="7-a",
            issue_number=7,
            repo_url=None,
            remote=False,
            label="owner/repo#12",
            closing_pr=closing_pr,
            pull_request=pull_request if is_pr else None,
        )

        assert target.linked_branch_fields() == expected


def _closes(number: int, repository_id: str = REPO_ID) -> dict[str, object]:
    return {"number": number, "repository": {"id": repository_id}}


def _pr_node(**overrides: object) -> dict[str, object]:
    node: dict[str, object] = {
        "number": 12,
        "state": "OPEN",
        "headRefName": "7-a",
        "headRef": {"name": "7-a"},
        "headRepository": {"id": REPO_ID},
        "baseRefName": "main",
        "closingIssuesReferences": {"nodes": [_closes(7)]},
    }
    node.update(overrides)
    return node


class TestParsePullRequestCandidate:
    """Parsing of a requested pull request node."""

    def test_all_fields_parsed(self) -> None:
        assert parse_pull_request_candidate(
            REPO_ID, _pr_node()
        ) == PullRequestCandidate(
            repository_id=REPO_ID,
            pr=_pr(12, "7-a"),
            base_branch="main",
            closing_issue=7,
        )

    @pytest.mark.parametrize(
        ("refs", "expected"),
        [
            ([_closes(7)], 7),
            ([_closes(7), _closes(8)], None),
            ([], None),
            ([_closes(7, OTHER_ID)], None),
            ([_closes(7, OTHER_ID), _closes(8)], 8),
            ([_closes(7), None], None),
            ([_closes(7), {"number": 8, "repository": None}], None),
            ([_closes(7), {"number": True, "repository": {"id": REPO_ID}}], None),
            ([_closes(7), {"repository": {"id": REPO_ID}}], None),
        ],
    )
    def test_closing_issue(self, refs: list[object], expected: int | None) -> None:
        node = _pr_node(closingIssuesReferences={"nodes": refs})
        candidate = parse_pull_request_candidate(REPO_ID, node)
        assert candidate is not None
        assert candidate.closing_issue == expected

    @pytest.mark.parametrize("connection", [None, {}, {"nodes": None}])
    def test_unreadable_closing_issue_list(self, connection: object) -> None:
        node = _pr_node(closingIssuesReferences=connection)
        candidate = parse_pull_request_candidate(REPO_ID, node)
        assert candidate is not None
        assert candidate.closing_issue is None

    @pytest.mark.parametrize("field", ["number", "state", "headRefName", "baseRefName"])
    def test_missing_required_field(self, field: str) -> None:
        node = _pr_node()
        del node[field]
        assert parse_pull_request_candidate(REPO_ID, node) is None


def _pull_request(
    pr: ClosingPRNode, closing_issue: int | None = None
) -> PullRequestCandidate:
    return PullRequestCandidate(
        repository_id=REPO_ID,
        pr=pr,
        base_branch="develop",
        closing_issue=closing_issue,
    )


def _resolve_pr(
    tmp_path: Path,
    candidate: PullRequestCandidate,
    *,
    current_branch: str | None = "main",
    repo_url: str | None = None,
) -> BranchStatusTarget:
    """Resolve PR #12 against a manager that returns ``candidate``."""
    manager = MagicMock()
    manager.get_issue_branch_candidates.return_value = candidate
    manager.repo_identifier.full_name = "owner/repo"
    with patch(_PATCH, return_value=manager):
        return resolve_branch_status_target(
            tmp_path, 12, current_branch=current_branch, repo_url=repo_url
        )


class TestResolvePullRequestTarget:
    """A requested PR resolves to its head branch."""

    def test_open_pr(self, tmp_path: Path) -> None:
        candidate = _pull_request(_pr(12, "7-a"), closing_issue=9)

        target = _resolve_pr(tmp_path, candidate)

        assert target == BranchStatusTarget(
            branch="7-a",
            issue_number=9,
            repo_url=None,
            remote=True,
            label="owner/repo#12",
            closing_pr=ClosingPRRef(12, "7-a"),
            pull_request=candidate,
        )
        assert target.manager_kwargs(tmp_path) == {"project_dir": tmp_path}

    def test_checked_out_head_is_local(self, tmp_path: Path) -> None:
        candidate = _pull_request(_pr(12, "7-a"))
        target = _resolve_pr(tmp_path, candidate, current_branch="7-a")
        assert target.remote is False

    def test_repo_url_is_always_remote(self, tmp_path: Path) -> None:
        url = "https://github.com/owner/repo"
        candidate = _pull_request(_pr(12, "7-a"))

        target = _resolve_pr(tmp_path, candidate, current_branch="7-a", repo_url=url)

        assert target.remote is True
        assert target.manager_kwargs(tmp_path) == {"repo_url": url}

    @pytest.mark.parametrize(("head", "issue_number"), [("7-a", 7), ("feature", None)])
    def test_without_closing_issue(
        self, tmp_path: Path, head: str, issue_number: int | None
    ) -> None:
        target = _resolve_pr(tmp_path, _pull_request(_pr(12, head)))
        assert target.issue_number == issue_number
        assert target.closing_pr is None

    @pytest.mark.parametrize("state", ["CLOSED", "MERGED"])
    @pytest.mark.parametrize("head_repository_id", [REPO_ID, OTHER_ID])
    def test_not_open(
        self, tmp_path: Path, state: str, head_repository_id: str
    ) -> None:
        pr = _pr(12, "7-a", state=state, head_repository_id=head_repository_id)
        with pytest.raises(TargetResolutionError) as exc_info:
            _resolve_pr(tmp_path, _pull_request(pr))
        assert str(exc_info.value) == f"PR #12 is {state.lower()}"

    @pytest.mark.parametrize(
        ("pr", "reason"),
        [
            (_pr(12, "main", head_repository_id=OTHER_ID), "other repository"),
            (_pr(12, "main", head_repository_id=None), "deleted fork"),
            (_pr(12, "main", head_exists=False), "branch deleted"),
        ],
    )
    def test_head_cannot_be_checked(
        self, tmp_path: Path, pr: ClosingPRNode, reason: str
    ) -> None:
        with pytest.raises(TargetResolutionError) as exc_info:
            _resolve_pr(tmp_path, _pull_request(pr))
        assert str(exc_info.value) == f"PR #12 'main' cannot be checked ({reason})"

    def test_unknown_number(self, tmp_path: Path) -> None:
        manager = MagicMock()
        manager.get_issue_branch_candidates.side_effect = BranchLookupError(
            "no issue or pull request #7"
        )
        with patch(_PATCH, return_value=manager):
            with pytest.raises(TargetResolutionError) as exc_info:
                resolve_branch_status_target(tmp_path, 7, current_branch=None)
        assert str(exc_info.value) == (
            "could not resolve #7: no issue or pull request #7"
        )


class TestParseIssueOrPullRequest:
    """``__typename`` selects the parser."""

    def test_pull_request(self) -> None:
        node = _pr_node(__typename="PullRequest")
        assert parse_issue_or_pull_request(
            REPO_ID, node
        ) == parse_pull_request_candidate(REPO_ID, node)

    def test_issue(self) -> None:
        node: dict[str, object] = {
            "__typename": "Issue",
            "linkedBranches": {"nodes": []},
            "closedByPullRequestsReferences": {"nodes": []},
        }
        assert parse_issue_or_pull_request(REPO_ID, node) == _candidates()
